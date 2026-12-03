#!/usr/bin/env python3
"""The instance directory is resolved in one place: scripts/instance.py, its shell twin scripts/instance.sh and the
playbooks' group_vars; no other file spells a path into it, and all three resolve EDGE_INSTANCE_DIR alike."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import instance  # noqa: E402
import tenant_test_vars  # noqa: E402
import scratch_checkout  # noqa: E402
from child_env import child_env  # noqa: E402

tenant_test_vars.require_example()

# A path into the instance, as a file outside the resolver could spell it, joined with / or as quoted components. Edge-side
# paths (/opt/edge/…, {{ edge_root }}/…) and the playbooks' own group_vars are not the instance's.
ON_EDGE = r"(?<!/opt/edge/)(?<!\}\}/)"
FORBIDDEN = {
    "old inventory": r"inventories/prod",
    "instance path": r"(?<![\w-])instance/(?:inventory|secrets|tenants|policy|docs|\.sops\.yaml)",
    "SOPS file": ON_EDGE + r"(?<![\w.}-])secrets/[\w-]+\.(?:sops\.yaml|md)",
    "climb into the instance": r"\.\./(?:secrets|tenants|policy|inventor|\.sops\.yaml)",
    "SOPS config": r"(?:[\"'`]|--config\s+)\.sops\.yaml",
    "manifest or registry": ON_EDGE + r"(?<![\w.}-])tenants/(?:[\w<>*{}.-]+/manifest\.yml|registry\.yml)",
    "policy": ON_EDGE + r"(?<![\w.}-])policy/[\w.-]+\.hujson",
    "inventory group_vars": r"(?<!playbooks/)group_vars/(?:all|apps)/[\w-]+\.ya?ml",
    "known_hosts": r"(?:inventory|prod)/known_hosts",
    # pathlib's / anywhere; a comma only inside a join(, joinpath( or Path( call, where it is a path and not a tuple of names
    "quoted components": r"[\"']instance[\"']\s*\)?\s*/"
                         r"|[\"'](?:inventories|secrets|policy)[\"']\s*\)?\s*/\s*[\"'][\w.-]+[\"']"
                         r"|(?:join|Path)\([^)]*[\"'](?:instance|inventories|secrets|policy|tenants)[\"']\s*,"
                         r"|joinpath\(\s*[\"'](?:instance|inventories|secrets|policy|tenants)[\"']"
                         r"|[\"']tenants[\"']\s*\)?\s*[/,][^\n]*[\"'](?:manifest|registry)\.yml[\"']"
                         # the repository's own tenants/, secrets/ or policy/ joined to its root (an edge path joins edge_root)
                         r"|\b(?:ROOT|root|repo_root)\s*/\s*[\"'](?:tenants|secrets|policy)[\"']",
}
# Markdown is prose; only its commands are checked: fenced code blocks, and inline code that starts with a command.
COMMAND = re.compile(r"^(?:sops|git|python3?|ansible(?:-playbook)?|scripts/|cd|test|awk|grep|cat)\b")
HISTORY = ("docs/superpowers/", "context-scrubber-findings.md", "docs/context-constitution-findings.md")
INSTANCES = (instance.DEFAULT, "examples/instance")  # the owner's and the example the platform's tests run on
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
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True, capture_output=True, env=child_env()).stdout
    return [p for p in out.decode().split("\0") if p]


# The one path into an instance a platform file may spell: the plaintext-secrets check's allowed test key.
TEST_KEY = "examples/instance/secrets/test-age-key.txt"


def forbidden(text):
    text = text.replace(TEST_KEY, "")
    return [f"{name}: {m.group(0)}" for name, pattern in FORBIDDEN.items() for m in re.finditer(pattern, text)]


SITE_MODEL_INPUT = "'edge_tenants': edge_tenants, 'edge_links': edge_links}) }}"  # site.yml hands the model its inputs
REGISTRY_KEY = (re.compile(r"^\s*(?:-\s+)?[\"']?edge_(?:tenants|links)[\"']?\s*:", re.M),  # a block key, quoted or not
                re.compile(r"[{,]\s*[\"']?edge_(?:tenants|links)[\"']?\s*:"))  # a key in a flow mapping or JSON
REGISTRY_ASSIGN = (re.compile(r"\bedge_(?:tenants|links)="),  # k=v, as set_fact or -e take it
                   re.compile(r"(?:\s-e\s*|--extra-vars[ =])[^\n]*\bedge_(?:tenants|links)\b"))  # -e on one line
EXTRA_FILE = re.compile(r"(?:\s-e\s*|--extra-vars[ =])[\"']?@")


def registry_definitions(rel, text):
    """edge_tenants or edge_links defined in a file. Python's dict literals are the model's inputs, not Ansible variables,
    so a .py file is checked only for the k=v and one-line -e forms (tenant_test_vars.py's -e @FILE holds only the model);
    site.yml's line handing the model its inputs is spared."""
    if rel == "playbooks/site.yml":
        text = "\n".join(ln for ln in text.splitlines() if ln.strip() != SITE_MODEL_INPUT)
    patterns = REGISTRY_ASSIGN if rel.endswith(".py") else REGISTRY_KEY + REGISTRY_ASSIGN
    hits = [m.group(0).strip() for rx in patterns for m in rx.finditer(text)]
    if not rel.endswith(".py") and EXTRA_FILE.search(text) and re.search(r"\bedge_(?:tenants|links)\b", text):
        hits.append("an -e @file beside a mention of edge_tenants or edge_links")
    return hits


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
    """A command as the repo root runs it: a path under an instance (instance/, examples/instance/) is the new layout."""
    return re.sub(r"(?<![\w./-])(?:examples/)?instance/\S*", "", cmd)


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
            if rel in RESOLVERS or rel.startswith((*(f"{d}/" for d in INSTANCES), "scripts/tenant-fixtures/", "docs/")) or rel.endswith(".md"):
                continue
            path = ROOT / rel
            if path.is_file() and not path.is_symlink():
                offenders += [f"{rel}: {hit}" for hit in forbidden(path.read_text(errors="replace"))]
        self.assertEqual(offenders, [])

    def test_only_the_registry_defines_edge_tenants_and_edge_links(self):
        """The registry reaches the plays through include_vars, which outranks inventory, role and play vars: any other
        definition would be silently overridden, or override it from -e. The fixture registry feeds the model in Python only."""
        allowed = {str(instance.registry_file(ROOT / d).relative_to(ROOT)) for d in INSTANCES} | {"scripts/instance-paths-test.py"}
        offenders = []
        for rel in tracked_files():
            if rel in allowed or rel.startswith(("scripts/tenant-fixtures/", "schemas/", "docs/")) or rel.endswith(".md"):
                continue
            path = ROOT / rel
            if path.is_file() and not path.is_symlink():
                offenders += [f"{rel}: {hit}" for hit in registry_definitions(rel, path.read_text(errors="replace"))]
        self.assertEqual(offenders, [])

    def test_the_registry_patterns_catch_each_form(self):
        for text in ("edge_tenants: []\n", "  - edge_links: x\n", "      edge_tenants: \"{{ x }}\"\n", '{"edge_tenants": []}\n',
                     "  \"edge_links\": []\n", "  ansible.builtin.set_fact: {edge_tenants: []}\n", "  vars: {edge_links: []}\n",
                     "  ansible.builtin.set_fact: edge_links=[]\n", "ansible-playbook site.yml -e '{\"edge_links\": []}'\n",
                     "jq -n '{edge_tenants: []}' > x.json\nansible-playbook site.yml -e @x.json\n"):
            with self.subTest(text):
                self.assertTrue(registry_definitions("roles/x/tasks/main.yml", text))
        site = (ROOT / "playbooks/site.yml").read_text()
        self.assertIn(SITE_MODEL_INPUT, site)
        self.assertEqual(registry_definitions("playbooks/site.yml", site), [])
        self.assertTrue(registry_definitions("roles/x/tasks/main.yml", "  " + SITE_MODEL_INPUT + "\n"))  # only site.yml's line
        self.assertEqual(registry_definitions("x.yml", "edge_tenant_model: \"{{ x }}\"\nansible-playbook p.yml -e @vars.json\n"), [])
        self.assertEqual(registry_definitions("scripts/x.py", 'build({"edge_tenants": [], "edge_links": []}, root)\n'), [])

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
                     "inventory/known_hosts", "instance/secrets/edge.sops.yaml", "../tenants/x",
                     '"$GITHUB_WORKSPACE/secrets/edge.sops.yaml"', "$ROOT/policy/policy.hujson",
                     'ROOT / "secrets" / "edge.sops.yaml"', 'os.path.join("instance", "tenants")', 'root / "tenants" / "registry.yml"',
                     'ROOT / "instance" / name', 'Path("tenants") / name / "manifest.yml"', 'root.joinpath("secrets", name)',
                     'shutil.copytree(root / "tenants", d / "tenants")', "homelab-edge/secrets/edge.sops.yaml",
                     "wt-edge/tenants/registry.yml", "my-edge/policy/policy.hujson"):
            with self.subTest(text):
                self.assertTrue(forbidden(text))
        for text in ("{{ edge_root }}/tenants/{{ t.name }}/compose.yml", "/opt/edge/tenants/ok/compose.yml", 'f"tenants/{name}"',
                     "playbooks/group_vars/all/versions.yml", "{{ inventory_dir }}/known_hosts", "*.sops.yaml",
                     "path_regex: secrets/.*\\.sops\\.yaml$", "{{ instance_secrets_dir }}/edge.sops.yaml",
                     'self.edge / "tenants" / name', '"$EDGE_SECRETS_DIR/edge.sops.yaml"', 'for section in ("secrets", "settings"):',
                     "/opt/edge/secrets/edge.sops.yaml", "{{ edge_root }}/secrets/backup.sops.yaml", "/opt/edge/policy/policy.hujson"):
            with self.subTest(text):
                self.assertFalse(forbidden(text))
        doc = "Run `sops set secrets/edge.sops.yaml x` or\n```\ncd x && sops set instance/secrets/edge.sops.yaml x\n```\n`secrets/` is prose\n"
        self.assertEqual([c for c in commands(doc) if forbidden(stale(c))], ["sops set secrets/edge.sops.yaml x"])

    def test_a_platform_suite_refuses_any_instance_but_the_example(self):
        for other in (ROOT / instance.DEFAULT, Path(tempfile.gettempdir())):
            with self.subTest(other):
                r = subprocess.run([sys.executable, str(ROOT / "scripts/gatus-config-test.py")], capture_output=True, text=True,
                                   env=child_env({"EDGE_INSTANCE_DIR": str(other)}))
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn("set EDGE_INSTANCE_DIR=examples/instance", r.stderr)
                self.assertNotIn("Ran ", r.stderr)
        suites = [p for p in sorted(ROOT.glob("scripts/*-test.py")) if re.search(r"^import (?:instance|tenant_test_vars)\b", p.read_text(), re.M)]
        self.assertEqual([str(p.relative_to(ROOT)) for p in suites if "\ntenant_test_vars.require_example()\n" not in p.read_text()], [])

    def test_resolver_honours_the_variable(self):
        with tempfile.TemporaryDirectory() as d:
            for value, want in ((None, ROOT / "instance"), ("", ROOT / "instance"), ("some/where", ROOT / "some/where"), (d, Path(d))):
                with self.subTest(value=value):
                    env = child_env()
                    if value is not None:
                        env["EDGE_INSTANCE_DIR"] = value
                    self.assertEqual(python_paths(env)["instance_dir"], str(want.resolve()))

    def test_shell_and_python_agree(self):
        with tempfile.TemporaryDirectory() as d:
            rel = Path(tempfile.mkdtemp(dir=ROOT, prefix=".instance-paths-test-"))
            try:
                for value in (None, "", rel.name, d):
                    with self.subTest(value=value):
                        env = child_env()
                        if value is not None:
                            env["EDGE_INSTANCE_DIR"] = value
                        py, sh = python_paths(env), shell_paths(env)
                        self.assertEqual({k: sh[k] for k in SHELL}, {k: py[f.__name__] for k, f in SHELL.items()})
                        self.assertEqual(ansible_paths(env), {k: py[f.__name__] for k, f in ANSIBLE.items()})
            finally:
                shutil.rmtree(rel)

    def test_the_shell_twin_refuses_a_missing_directory(self):
        env = child_env({"EDGE_INSTANCE_DIR": "/nonexistent/instance"})
        r = subprocess.run(["bash", "-c", f'. "{ROOT}/scripts/instance.sh"'], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("/nonexistent/instance", r.stderr)

    def test_a_failed_resolution_leaves_the_callers_values_untouched(self):
        env = child_env({"EDGE_INSTANCE_DIR": "/nonexistent/instance", "ANSIBLE_INVENTORY": "/caller/hosts.yml"})
        r = subprocess.run(["bash", "-c", f'. "{ROOT}/scripts/instance.sh" || printf "%s|%s" "$EDGE_INSTANCE_DIR" "$ANSIBLE_INVENTORY"'],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout, "/nonexistent/instance|/caller/hosts.yml")


# ---------- child environments ----------
SPAWN = {("subprocess", n) for n in ("run", "Popen", "call", "check_call", "check_output")}
# A suite's own helpers whose result is an allow-listed environment.
CLEAN_CALLS = {"child_env", "clean_env", "instance_env"}


def _spawns(call):
    f = call.func
    if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)):
        return False
    return (f.value.id, f.attr) in SPAWN or f.value.id == "os" and (f.attr in ("system", "popen") or f.attr.startswith(("exec", "spawn")))


class _Scope(ast.NodeVisitor):
    """Parents, functions by name, and every assignment, so an env= expression can be followed to where it is built."""

    def __init__(self, tree):
        self.parent, self.functions, self.assigned, self.calls = {}, {}, {}, []
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions.setdefault(node.name, []).append(node)
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Tuple) and isinstance(node.value, ast.Call):  # cmd, env = helper(...)
                        for i, e in enumerate(t.elts):
                            self.assigned.setdefault(ast.unparse(e), []).append((node, ("returned", node.value, i)))
                    else:
                        self.assigned.setdefault(ast.unparse(t), []).append((node, node.value))
            if isinstance(node, ast.Call):
                self.calls.append(node)

    def function_of(self, node):
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return None


def _clean(expr, scope, at, seen):
    """True when expr can only be an allow-listed environment (child_env or a literal mapping built on one)."""
    if isinstance(expr, tuple):  # element i of what a function of this module returns
        _, call, i = expr
        name = call.func.id if isinstance(call.func, ast.Name) else None
        returns = [r.value for fn in scope.functions.get(name, []) for r in ast.walk(fn) if isinstance(r, ast.Return)]
        return bool(returns) and all(isinstance(r, ast.Tuple) and (_clean(r.elts[i], scope, r, seen)
                                                                   or isinstance(r.elts[i], ast.Constant) and r.elts[i].value is None)
                                     for r in returns)
    if isinstance(expr, ast.Call):
        f = expr.func
        return isinstance(f, ast.Name) and f.id in CLEAN_CALLS or isinstance(f, ast.Attribute) and f.attr in ("env", *CLEAN_CALLS)
    if isinstance(expr, ast.Dict):
        return all(_clean(v, scope, at, seen) if k is None else "os.environ" not in ast.unparse(v)
                   for k, v in zip(expr.keys, expr.values))
    if isinstance(expr, ast.BoolOp):
        return all(_clean(v, scope, at, seen) or isinstance(v, ast.Constant) and v.value is None for v in expr.values)
    if isinstance(expr, (ast.Name, ast.Attribute)):
        key = ast.unparse(expr)
        if (key, at) in seen:
            return True
        seen = seen | {(key, at)}
        fn = scope.function_of(at)
        local = [(n, v) for n, v in scope.assigned.get(key, []) if isinstance(expr, ast.Attribute) or scope.function_of(n) is fn]
        if isinstance(expr, ast.Name) and fn is not None and key in [a.arg for a in fn.args.args + fn.args.kwonlyargs]:
            return _parameter_clean(fn, key, scope, seen) and all(_clean(v, scope, n, seen) for n, v in local)
        return bool(local) and all(_clean(v, scope, n, seen) for n, v in local)
    return False


def _parameter_clean(fn, name, scope, seen):
    """Every caller in the module passes a clean value for the parameter (or leaves its None default to `or child_env()`)."""
    args = [a.arg for a in fn.args.args]
    index = args.index(name) if name in args else None
    if index is not None and args and args[0] in ("self", "cls"):
        index -= 1
    for call in scope.calls:
        f = call.func
        if not (isinstance(f, ast.Name) and f.id == fn.name or isinstance(f, ast.Attribute) and f.attr == fn.name):
            continue
        given = next((k.value for k in call.keywords if k.arg == name), None)
        if given is None and index is not None and index < len(call.args) and not isinstance(call.args[index], ast.Starred):
            given = call.args[index]
        if given is not None and not _clean(given, scope, call, seen):
            return False
    return True


def unclean_children(text):
    """Child processes started without an allow-listed environment, as `line: call`."""
    tree = ast.parse(text)
    scope = _Scope(tree)
    out = []
    for call in scope.calls:
        if not _spawns(call):
            continue
        env = next((k.value for k in call.keywords if k.arg == "env"), None)
        if env is None and ast.unparse(call.func) in ("os.execve", "os.execvpe") and len(call.args) == 3:
            env = call.args[2]
        if env is None or not _clean(env, scope, call, frozenset()):
            out.append(f"{call.lineno}: {ast.unparse(call.func)}")
    out += [f"{n.lineno}: {ast.unparse(n)}" for n in ast.walk(tree)
            if isinstance(n, ast.Dict) and any(k is None and ast.unparse(v) == "os.environ" for k, v in zip(n.keys, n.values))
            or isinstance(n, ast.Call) and ast.unparse(n) in ("os.environ.copy()", "dict(os.environ)", "os.environ.items()")]
    return out


def child_suites():
    """Every Python test suite and the helpers that start children for them."""
    found = sorted({*ROOT.glob("scripts/*-test.py"), *ROOT.glob("tools/test_*.py"), ROOT / "scripts/scratch_checkout.py",
                    ROOT / "scripts/tenant_test_vars.py", ROOT / "scripts/example-secrets.py",
                    ROOT / "scripts/check_instance.py"})
    return [str(p.relative_to(ROOT)) for p in found]


def playbook(path, env, *args, cwd=ROOT):
    r = subprocess.run(["ansible-playbook", *args, str(path)], cwd=cwd, capture_output=True, text=True,
                       env={**env, "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0", "ANSIBLE_TIMEOUT": "3"})
    return r.returncode, r.stdout + r.stderr


def clean_env(**extra):
    return child_env(extra)


def plays_started(out):
    return re.findall(r"^PLAY \[(.*?)\]", out, re.M)


class ChildEnvironment(unittest.TestCase):
    """No credential of the caller reaches a child process the suites start; DIGITALOCEAN_TOKEN arrives empty."""

    CANARIES = {"DIGITALOCEAN_TOKEN": "canary-do", "GH_TOKEN": "canary-gh", "GITHUB_TOKEN": "canary-github"}
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.record = self.tmp / "env"
        (self.tmp / "bin").mkdir()
        fake = self.tmp / "bin/ansible-playbook"
        fake.write_text(f"#!/bin/sh\nenv > {self.record}\n")
        fake.chmod(0o755)
        self.patch = mock.patch.dict(os.environ, {**self.CANARIES, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}"})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)

    def seen(self):
        return dict(line.split("=", 1) for line in self.record.read_text().splitlines() if "=" in line)

    def assert_clean(self, env):
        """Reports variable names only: a failure must not print the child's environment."""
        leaked = sorted(k for k, v in env.items() if any(c in v for c in self.CANARIES.values()))
        self.assertEqual(leaked, [])
        self.assertTrue(env.get("DIGITALOCEAN_TOKEN") == "", "DIGITALOCEAN_TOKEN is not empty")
        self.assertEqual(sorted({"GH_TOKEN", "GITHUB_TOKEN"} & set(env)), [])

    def test_a_playbook_run_sees_no_credential_of_the_caller(self):
        playbook(ROOT / "playbooks/instance-check.yml", clean_env())
        self.assert_clean(self.seen())

    def test_the_scratch_checkout_hands_its_children_no_credential(self):
        co = scratch_checkout.Checkout(self.tmp / "co", outside=True)
        subprocess.run(["ansible-playbook"], env=co.env(), check=True)
        self.assert_clean(self.seen())

    def test_every_suite_takes_child_environments_from_the_allow_list(self):
        self.assertEqual([f"{rel}: {hit}" for rel in child_suites() for hit in unclean_children((ROOT / rel).read_text())], [])

    def test_the_guard_catches_each_form(self):
        bad = ("import subprocess\nsubprocess.run(['x'])\n",
               "import subprocess, os\nsubprocess.run(['x'], env=os.environ)\n",
               "import subprocess, os\nsubprocess.run(['x'], env={**os.environ, 'A': '1'})\n",
               "import subprocess, os\nsubprocess.Popen(['x'], env=dict(os.environ))\n",
               "import subprocess, os\ne = os.environ.copy()\nsubprocess.check_output(['x'], env=e)\n",
               "import os\nos.system('x')\n",
               "import os\nos.execve('x', ['x'], os.environ)\n",
               "import subprocess, os\ndef r(env):\n    subprocess.run(['x'], env=env)\nr({'A': os.environ['A']})\n",
               "import subprocess\ndef r(**kw):\n    subprocess.run(['x'], **kw)\nr(env=child_env())\n")
        for text in bad:
            with self.subTest(text):
                self.assertTrue(unclean_children(text))
        good = ("import subprocess\nsubprocess.run(['x'], env=child_env())\n",
                "import subprocess\nsubprocess.run(['x'], env=co.env(A='1'))\n",
                "import subprocess\ndef r(env=None):\n    subprocess.run(['x'], env=env or child_env())\nr()\nr(env=child_env({'A': '1'}))\n",
                "import subprocess\ne = child_env()\nsubprocess.run(['x'], env={**e, 'A': '1'})\n",
                "import subprocess\nsubprocess.run(['x'], env={'PATH': '/usr/bin'})\n")
        for text in good:
            with self.subTest(text):
                self.assertEqual(unclean_children(text), [])

    def test_child_env_reads_only_the_allow_listed_variables(self):
        tree = ast.parse((ROOT / "scripts/child_env.py").read_text())
        reads = sorted(ast.unparse(self.environ_use(n, tree)) for n in ast.walk(tree)
                       if isinstance(n, ast.Attribute) and ast.unparse(n) == "os.environ")
        self.assertEqual(reads, ["k in os.environ", "os.environ.get(a)", "os.environ.get(key)", "os.environ[k]",  # a: a named one
                                "set(os.environ)"])  # names only: rerun's check

    def test_every_shell_suite_that_starts_ansible_runs_under_the_allow_list(self):
        suites = sorted(ROOT.glob("scripts/*-test.sh")) + [p for p in [ROOT / "scripts/check-instance.sh"] if p.exists()]
        starts = [p for p in suites if re.search(r"^[^#]*\bansible(?:-playbook)?\s", p.read_text(), re.M)]
        self.assertEqual({ROOT / "scripts/caddy-routing-test.sh", ROOT / "scripts/check-instance.sh"} - set(starts), set())
        self.assertEqual([str(p.relative_to(ROOT)) for p in starts if 'child_env_reexec "$0" ' not in p.read_text()], [])

    def test_a_rerun_is_marked_by_an_argument_it_checks_and_removes_only_the_home_it_made(self):
        victim = self.tmp / "victim"
        victim.mkdir()
        sh, py = self.tmp / "probe.sh", self.tmp / "probe.py"
        sh.write_text(f'. "{ROOT}/scripts/child_env.sh"\nchild_env_reexec "$0" "$@"; shift\n'
                      'echo "args=$*"; echo "home=$HOME"; echo "names=$(compgen -e | sort | tr "\\n" " ")"\n')
        py.write_text(f"import os, sys\nsys.path.insert(0, {str(ROOT / 'scripts')!r})\nimport child_env\n"
                      "child_env.rerun(sys.argv)\nprint('args=' + ' '.join(sys.argv[1:]))\nprint('home=' + os.environ['HOME'])\n"
                      "print('names=' + ' '.join(sorted(os.environ)))\n")
        for probe in (["bash", str(sh)], [sys.executable, str(py)]):
            with self.subTest(probe[0]):
                caller = child_env({"EDGE_CHILD_HOME": str(victim), "PROBE_TOKEN": "canary-probe"})
                r = subprocess.run([*probe, "a", "b"], env=caller, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                out = dict(line.split("=", 1) for line in r.stdout.splitlines())
                self.assertEqual(out["args"], "a b")
                self.assertEqual(sorted({"PROBE_TOKEN", "EDGE_CHILD_HOME"} & set(out["names"].split())), [])
                self.assertNotEqual(out["home"], str(victim))
                self.assertFalse(Path(out["home"]).exists(), "the re-run's HOME outlives it")
                self.assertTrue(victim.is_dir(), "a directory the caller named was removed")
                forged = subprocess.run([*probe, "--child-env", "a"], env=caller, capture_output=True, text=True, timeout=60)
                self.assertEqual(forged.returncode, 2, forged.stdout + forged.stderr)
                self.assertIn("PROBE_TOKEN", forged.stderr)
                self.assertNotIn("canary-probe", forged.stdout + forged.stderr)
        self.assertEqual([str(p.relative_to(ROOT)) for p in sorted(ROOT.glob("scripts/*")) if p.is_file()
                          and p.name != "instance-paths-test.py" and "EDGE_CHILD_HOME" in p.read_text()], [])

    @staticmethod
    def environ_use(node, tree):
        """The smallest expression around an os.environ reference that says what it reads."""
        parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        use = parents[node]
        if isinstance(use, ast.Attribute):
            use = parents[use]
        return use


# The instance's hosts and groups, all pointing at a closed local port: no outcome of the check can reach a real host.
_GROUPS = yaml.safe_load(instance.inventory_file().read_text())["all"]["children"]
UNREACHABLE = {"all": {"vars": {"ansible_host": "127.0.0.1", "ansible_port": 1}, "children": {
    group: {"hosts": {h: None for h in body["hosts"]}} for group, body in _GROUPS.items()}}}
STAGING_APP = next(h for h in _GROUPS["apps"]["hosts"] if h.endswith("-staging"))  # as app-host.yml limits a run
WARNING = "[WARNING]"


class Plays(unittest.TestCase):
    """Every playbook loads the instance without a warning, and refuses an inventory that is not the instance's under any
    --limit and --tags, before any play reaches a host. Runs in a throwaway checkout whose inventories reach no real host."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.co = scratch_checkout.Checkout(cls.tmp, outside=False)
        instance.inventory_file(cls.co.inst).write_text(yaml.safe_dump(UNREACHABLE))
        cls.other = cls.tmp / "other"  # a second instance: only its inventory is needed for the check
        shutil.copytree(instance.inventory_dir(cls.co.inst), instance.inventory_dir(cls.other))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def run_in_checkout(self, name, env, *args):
        return playbook(self.co.root / "playbooks" / name, env, *args, cwd=self.co.root)

    def test_no_playbook_prints_a_warning(self):
        for path in PLAYBOOKS:
            with self.subTest(path.name):
                rc, out = playbook(path, clean_env(), "--syntax-check")
                self.assertEqual(rc, 0, out)
                self.assertEqual([ln for ln in out.splitlines() if WARNING in ln], [])

    def assert_refused(self, out, rc):
        self.assertNotEqual(rc, 0, out)
        self.assertIn("source scripts/instance.sh", out)
        self.assertEqual(plays_started(out), ["Check the instance"])  # the whole run stops, on every host

    def test_every_playbook_refuses_an_instance_whose_inventory_it_does_not_use(self):
        half = clean_env(EDGE_INSTANCE_DIR=str(self.other))  # the variable alone, scripts/instance.sh not sourced
        for path in PLAYBOOKS:
            with self.subTest(path.name):
                rc, out = self.run_in_checkout(path.name, half)
                self.assert_refused(out, rc)

    def test_the_refusal_holds_under_limit_and_tags(self):
        half = clean_env(EDGE_INSTANCE_DIR=str(self.other))
        cases = (("app.yml", "--limit", STAGING_APP),  # as .github/workflows/app-host.yml runs it
                 ("app.yml", "--limit", "apps"),  # two hosts: the failure stops both
                 ("site.yml", "--tags", "base"), ("db.yml", "--limit", "db", "--tags", "nothing-matches"))
        for name, *args in cases:
            with self.subTest(name=name, args=args):
                rc, out = self.run_in_checkout(name, half, *args)
                self.assert_refused(out, rc)

    def test_the_check_has_hosts_under_any_limit_and_tags(self):
        for name, *args in (("app.yml", "--limit", STAGING_APP), ("provision.yml",), ("site.yml", "--tags", "base")):
            with self.subTest(name=name, args=args):
                rc, out = self.run_in_checkout(name, clean_env(), *args, "--list-hosts", "--list-tasks")
                self.assertEqual(rc, 0, out)
                check = out.split("Check the instance", 1)[1].split("play #", 1)[0]
                self.assertNotIn("hosts (0)", check)
                self.assertIn("The inventory is the instance's", check)

    def test_provision_stops_before_the_api_without_a_token(self):
        # Belt and braces behind the allow-list: the token reaches the play empty, and do_infra asserts it first.
        rc, out = self.run_in_checkout("provision.yml", clean_env())
        self.assertNotEqual(rc, 0, out)
        self.assertIn("DIGITALOCEAN_TOKEN and deploy_ssh_public_key must be set", out)
        self.assertNotIn("List account SSH keys", out)

    def test_the_check_evaluates_no_host_connection_settings(self):
        # A public bootstrap before generated.yml exists: the edge's ansible_host cannot be templated, the check still runs.
        generated = instance.vars_dir(self.co.inst) / "generated.yml"
        saved = generated.read_text()
        generated.unlink()
        try:
            inventory = instance.inventory_file(self.co.inst)
            real = yaml.safe_load((instance.inventory_file()).read_text())
            hosts = inventory.read_text()
            inventory.write_text(yaml.safe_dump(real))  # the real connection settings, never connected to: the check opens none
            rc, out = self.run_in_checkout("instance-check.yml", clean_env(), "-e", "edge_connect=public", "--limit", "edge")
            self.assertEqual(rc, 0, out)
            rc, out = self.run_in_checkout("instance-check.yml", clean_env(EDGE_INSTANCE_DIR=str(self.other)), "-e", "edge_connect=public",
                                           "--limit", "edge")
            self.assertNotEqual(rc, 0, out)
            self.assertIn("source scripts/instance.sh", out)
            self.assertNotIn("is undefined", out)
        finally:
            generated.write_text(saved)
            inventory.write_text(hosts)

    def test_the_check_passes_for_the_default_a_resolved_instance_and_a_directory_source(self):
        resolved = {"EDGE_INSTANCE_DIR": str(self.other), "ANSIBLE_INVENTORY": str(instance.inventory_file(self.other))}
        cases = (("default", {}, ()), ("resolved", resolved, ()),
                 ("directory", {}, ("-i", str(instance.inventory_dir(self.co.inst)))),
                 ("limited", {}, ("--limit", STAGING_APP)))  # the host's port is closed: no connection
        for name, variables, args in cases:
            with self.subTest(name):
                rc, out = self.run_in_checkout("instance-check.yml", clean_env(**variables), *args)
                self.assertEqual(rc, 0, out)
                if name != "directory":  # a directory source makes Ansible try known_hosts as an inventory and warn
                    self.assertEqual([ln for ln in out.splitlines() if WARNING in ln], [])


if __name__ == "__main__":
    unittest.main()
