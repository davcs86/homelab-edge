#!/usr/bin/env python3
"""The instance directory is resolved in one place: scripts/instance.py, its shell twin scripts/instance.sh and the
playbooks' group_vars; no other file spells a path into it, and all three resolve EDGE_INSTANCE_DIR alike."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import instance  # noqa: E402

# A path into the instance, as a file outside the resolver could spell it. Edge-side paths ({{ edge_root }}/tenants/<n>/,
# /opt/edge/tenants/) and the playbooks' own group_vars are not the instance's, hence the look-behinds.
FORBIDDEN = {
    "old inventory": r"inventories/prod",
    "instance path": r"(?<![\w-])instance/(?:inventory|secrets|tenants|policy|docs|\.sops\.yaml)",
    "SOPS file": r"(?<![\w./}-])secrets/[\w-]+\.(?:sops\.yaml|md)",
    "climb into the instance": r"\.\./(?:secrets|tenants|policy|inventor|\.sops\.yaml)",
    "SOPS config": r"(?:[\"'`]|--config\s+)\.sops\.yaml",
    "manifest or registry": r"(?<![\w./}-])tenants/(?:[\w<>*{}.-]+/manifest\.yml|registry\.yml)",
    "policy": r"(?<![\w./}-])policy/[\w.-]+\.hujson",
    "inventory group_vars": r"(?<!playbooks/)group_vars/(?:all|apps)/[\w-]+\.ya?ml",
    "known_hosts": r"(?:inventory|prod)/known_hosts",
}
# Markdown is prose; only its commands are checked: fenced code blocks, and inline code that starts with a command.
COMMAND = re.compile(r"^(?:sops|git|python3?|ansible(?:-playbook)?|scripts/|cd|test|awk|grep|cat)\b")
HISTORY = ("docs/superpowers/", "context-scrubber-findings.md", "docs/context-constitution-findings.md")
RESOLVERS = {"scripts/instance.py", "scripts/instance.sh", "playbooks/group_vars/all/instance.yml", "ansible.cfg",
             "scripts/instance-paths-test.py"}
# Shell variable -> resolver function; the Ansible variables are the subset a playbook or role reads.
SHELL = {"EDGE_INSTANCE_DIR": instance.instance_dir, "EDGE_INVENTORY_DIR": instance.inventory_dir,
         "ANSIBLE_INVENTORY": instance.inventory_file, "EDGE_VARS_DIR": instance.vars_dir, "EDGE_SECRETS_DIR": instance.secrets_dir,
         "EDGE_SOPS_CONFIG": instance.sops_config,
         "EDGE_TENANTS_DIR": instance.tenants_dir, "EDGE_POLICY_FILE": instance.policy_file, "EDGE_CORE_VERSIONS": instance.core_versions,
         "EDGE_TENANT_VERSIONS": instance.tenant_versions, "EDGE_TENANT_VERSIONS_DOC": instance.tenant_versions_doc}
ANSIBLE = {"instance_dir": instance.instance_dir, "instance_inventory_dir": instance.inventory_dir, "instance_vars_dir": instance.vars_dir,
           "instance_secrets_dir": instance.secrets_dir, "instance_tenants_dir": instance.tenants_dir,
           "instance_policy_file": instance.policy_file}
PLAYBOOKS = sorted((ROOT / "playbooks").glob("*.yml"))


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def forbidden(text):
    return [f"{name}: {m.group(0)}" for name, pattern in FORBIDDEN.items() for m in re.finditer(pattern, text)]


def commands(markdown):
    """Fenced code lines, and inline code spans that start with a command."""
    out, fenced = [], False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif fenced:
            out.append(line.strip())
        else:
            out += [span for span in re.findall(r"`([^`]+)`", line) if COMMAND.match(span)]
    return out


def stale(cmd):
    """A command as the repo root runs it: a path under instance/ is the new layout and fine."""
    return re.sub(r"(?<![\w./-])instance/\S*", "", cmd)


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
            if path.is_file() and not path.is_symlink():
                offenders += [f"{rel}: {hit}" for hit in forbidden(path.read_text(errors="replace"))]
        self.assertEqual(offenders, [])

    def test_no_command_in_the_docs_names_a_path_the_move_broke(self):
        offenders = []
        for rel in tracked_files():
            if rel.endswith(".md") and not rel.startswith(HISTORY) and rel not in HISTORY:
                offenders += [f"{rel}: {cmd!r}" for cmd in commands((ROOT / rel).read_text()) if forbidden(stale(cmd))]
        self.assertEqual(offenders, [])

    def test_the_patterns_catch_each_form_and_spare_the_edge_side_ones(self):
        for text in ("inventories/prod/hosts.yml", "../secrets/edge.sops.yaml", "file: secrets/ci-authkey.sops.yaml",
                     "see `secrets/README.md`", '--config .sops.yaml', '"tenants/commsgun/manifest.yml"', "tenants/registry.yml",
                     "policy/policy.hujson", "group_vars/all/generated.yml", "group_vars/apps/main.yml",
                     "inventory/known_hosts", "instance/secrets/edge.sops.yaml", "../tenants/x"):
            with self.subTest(text):
                self.assertTrue(forbidden(text))
        for text in ("{{ edge_root }}/tenants/{{ t.name }}/compose.yml", "/opt/edge/tenants/ok/compose.yml", 'f"tenants/{name}"',
                     "playbooks/group_vars/all/versions.yml", "{{ inventory_dir }}/known_hosts", "*.sops.yaml",
                     "path_regex: secrets/.*\\.sops\\.yaml$", "{{ instance_secrets_dir }}/edge.sops.yaml"):
            with self.subTest(text):
                self.assertFalse(forbidden(text))
        doc = "Run `sops set secrets/edge.sops.yaml x` or\n```\ncd x && sops set instance/secrets/edge.sops.yaml x\n```\n`secrets/` is prose\n"
        self.assertEqual([c for c in commands(doc) if forbidden(stale(c))], ["sops set secrets/edge.sops.yaml x"])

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


def playbook(path, env, *args):
    r = subprocess.run(["ansible-playbook", *args, str(path)], cwd=ROOT, capture_output=True, text=True,
                       env={**env, "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0"})
    return r.returncode, r.stdout + r.stderr


def clean_env(**extra):
    return {**{k: v for k, v in os.environ.items() if k not in ("EDGE_INSTANCE_DIR", "ANSIBLE_INVENTORY")}, **extra}


class Plays(unittest.TestCase):
    """Every playbook loads the instance without a warning and refuses an inventory that is not the instance's."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.other = cls.tmp / "other"  # a second instance: only its inventory is needed for the check
        shutil.copytree(instance.inventory_dir(), instance.inventory_dir(cls.other))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_no_playbook_prints_a_warning(self):
        for path in PLAYBOOKS:
            with self.subTest(path.name):
                rc, out = playbook(path, clean_env(), "--syntax-check")
                self.assertEqual(rc, 0, out)
                self.assertEqual([ln for ln in out.splitlines() if "[WARNING]" in ln], [])

    def test_every_playbook_refuses_an_instance_whose_inventory_it_does_not_use(self):
        half = clean_env(EDGE_INSTANCE_DIR=str(self.other))  # the variable alone, scripts/instance.sh not sourced
        for path in PLAYBOOKS:
            with self.subTest(path.name):
                # --start-at-task: nothing before the check runs, and without the check nothing runs at all.
                rc, out = playbook(path, half, "--start-at-task", "The inventory is the instance's")
                self.assertNotEqual(rc, 0, out)
                self.assertIn("source scripts/instance.sh", out)
                self.assertEqual(re.findall(r"^PLAY \[(.*?)\]", out, re.M), ["Check the instance"])

    def test_the_check_passes_for_the_default_and_a_resolved_instance(self):
        resolved = clean_env(EDGE_INSTANCE_DIR=str(self.other), ANSIBLE_INVENTORY=str(instance.inventory_file(self.other)))
        for name, env in (("default", clean_env()), ("resolved", resolved)):
            with self.subTest(name):
                rc, out = playbook(ROOT / "playbooks/instance-check.yml", env)
                self.assertEqual(rc, 0, out)
                self.assertEqual([ln for ln in out.splitlines() if "[WARNING]" in ln], [])


if __name__ == "__main__":
    unittest.main()
