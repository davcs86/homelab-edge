#!/usr/bin/env python3
"""The instance directory is resolved in one place: scripts/instance.py, its shell twin scripts/instance.sh and the
playbooks' group_vars; no other file spells a path into it, and all three resolve EDGE_INSTANCE_DIR alike."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import instance  # noqa: E402

# What a reader outside the resolver must not spell; docs and the instance's own files may.
FORBIDDEN = ("inventories/prod", "secrets/edge.sops.yaml", "group_vars/all/main.yml", "policy/policy.hujson",
             "instance/inventory", "instance/secrets", "instance/tenants", "instance/policy")
RESOLVERS = {"scripts/instance.py", "scripts/instance.sh", "playbooks/group_vars/all/instance.yml", "ansible.cfg",
             "scripts/instance-paths-test.py"}
# Shell variable -> resolver function; the Ansible variables are the subset a playbook or role reads.
SHELL = {"EDGE_INSTANCE_DIR": instance.instance_dir, "EDGE_INVENTORY_DIR": instance.inventory_dir,
         "ANSIBLE_INVENTORY": instance.inventory_file, "EDGE_VARS_DIR": instance.vars_dir, "EDGE_SECRETS_DIR": instance.secrets_dir,
         "EDGE_TENANTS_DIR": instance.tenants_dir, "EDGE_POLICY_FILE": instance.policy_file, "EDGE_CORE_VERSIONS": instance.core_versions,
         "EDGE_TENANT_VERSIONS": instance.tenant_versions, "EDGE_TENANT_VERSIONS_DOC": instance.tenant_versions_doc}
ANSIBLE = {"instance_dir": instance.instance_dir, "instance_vars_dir": instance.vars_dir, "instance_secrets_dir": instance.secrets_dir,
           "instance_tenants_dir": instance.tenants_dir, "instance_policy_file": instance.policy_file}


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def python_paths(env):
    code = "import json, instance; print(json.dumps({k: str(f()) for k, f in instance.__dict__.items() if k in %r}))" % (
        sorted({f.__name__ for f in SHELL.values()}),)
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "scripts", env=env, check=True, capture_output=True, text=True)
    return json.loads(r.stdout)


def shell_paths(env):
    script = f'. "{ROOT}/scripts/instance.sh" && ' + " && ".join(f'printf "%s=%s\\n" {k} "${k}"' for k in SHELL)
    r = subprocess.run(["bash", "-c", script], cwd="/", env=env, check=True, capture_output=True, text=True)
    return dict(line.split("=", 1) for line in r.stdout.splitlines())


def ansible_paths(env):
    msg = "{{ {%s} | to_json }}" % ", ".join(f"'{v}': {v}" for v in ANSIBLE)
    r = subprocess.run(["ansible", "localhost", "-c", "local", "--playbook-dir", str(ROOT / "playbooks"), "-m", "ansible.builtin.debug",
                        "-a", f"msg={msg}", "-o"], cwd=ROOT, env={**env, "ANSIBLE_LOCALHOST_WARNING": "false"},
                       check=True, capture_output=True, text=True)
    return json.loads(json.loads(r.stdout.split("=>", 1)[1])["msg"])


class Paths(unittest.TestCase):
    maxDiff = None

    def test_no_path_into_the_instance_outside_the_resolver(self):
        offenders = []
        for rel in tracked_files():
            if rel in RESOLVERS or rel.startswith(("instance/", "examples/", "docs/")) or rel.endswith(".md"):
                continue
            path = ROOT / rel
            if not path.is_file() or path.is_symlink():
                continue
            text = path.read_text(errors="replace")
            offenders += [f"{rel}: {p}" for p in FORBIDDEN if p in text]
        self.assertEqual(offenders, [])

    def test_resolver_honours_the_variable(self):
        with tempfile.TemporaryDirectory() as d:
            for value, want in ((None, ROOT / "instance"), ("", ROOT / "instance"), ("some/where", ROOT / "some/where"), (d, Path(d))):
                with self.subTest(value=value):
                    env = {k: v for k, v in os.environ.items() if k != "EDGE_INSTANCE_DIR"}
                    if value is not None:
                        env["EDGE_INSTANCE_DIR"] = value
                    self.assertEqual(python_paths(env)["instance_dir"], str(want.resolve()))

    def test_shell_and_python_agree(self):
        with tempfile.TemporaryDirectory() as d:
            rel = Path(tempfile.mkdtemp(dir=ROOT, prefix=".instance-paths-test-"))
            try:
                for value in (None, "", rel.name, d):
                    with self.subTest(value=value):
                        env = {k: v for k, v in os.environ.items() if k not in ("EDGE_INSTANCE_DIR", "ANSIBLE_INVENTORY")}
                        if value is not None:
                            env["EDGE_INSTANCE_DIR"] = value
                        py, sh = python_paths(env), shell_paths(env)
                        self.assertEqual({k: sh[k] for k in SHELL}, {k: py[f.__name__] for k, f in SHELL.items()})
                        self.assertEqual(ansible_paths(env), {k: py[f.__name__] for k, f in ANSIBLE.items()})
            finally:
                shutil.rmtree(rel)

    def test_the_shell_twin_refuses_a_missing_directory(self):
        env = {**os.environ, "EDGE_INSTANCE_DIR": "/nonexistent/instance"}
        r = subprocess.run(["bash", "-c", f'. "{ROOT}/scripts/instance.sh"'], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("/nonexistent/instance", r.stderr)

    def test_a_failed_resolution_leaves_the_callers_values_untouched(self):
        env = {**os.environ, "EDGE_INSTANCE_DIR": "/nonexistent/instance", "ANSIBLE_INVENTORY": "/caller/hosts.yml"}
        r = subprocess.run(["bash", "-c", f'. "{ROOT}/scripts/instance.sh" || printf "%s|%s" "$EDGE_INSTANCE_DIR" "$ANSIBLE_INVENTORY"'],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout, "/nonexistent/instance|/caller/hosts.yml")


if __name__ == "__main__":
    unittest.main()
