#!/usr/bin/env python3
"""Plan mode (`ansible-playbook playbooks/site.yml --check --diff`) is safe. Walking site.yml (its plays, every role and
task file they reach, every file under those roles' tasks/ and handlers/): every check_mode: false, on any module, is on the
reviewed read-only list; every command, shell, raw or script task is on it or guarded by `not ansible_check_mode` (two
listed `creates:` tasks aside); every "Would run: <task>" debug is gated on ansible_check_mode. With a fake docker, the
tenant role, the retirement of departed tenants and the secrets pre-flight run under --check without a mutating docker call
or an undefined variable, printing what would run, and the JSON report of a plan after a deploy is empty.
The fake-docker classes need root (or sudo -n); TENANT_STACK_TEST_REQUIRE_DOCKER=1 turns their skip into a failure."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "scripts/plan-report.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ts = _load("tenant_stack_test", "scripts/tenant-stack-test.py")
COMMAND = re.compile(r"^(ansible\.(builtin|legacy)\.)?(command|shell|raw|script)$")
INCLUDE_ROLE = re.compile(r"^(ansible\.(builtin|legacy)\.)?(include|import)_role$")
INCLUDE_TASKS = re.compile(r"^(ansible\.(builtin|legacy)\.)?(include|import)_tasks$")
R = "roles/{}/tasks/main.yml".format

# The only tasks a plan runs for real (check_mode: false), each reviewed as read-only; later tasks read their results.
READ_ONLY = {
    (R("base"), "Swap on"): "swapon --show lists active swap",
    (R("stack"), "Render policy without its tests block"): "on the controller: hujson2json.py prints JSON",
    (R("stack"), "Staging VM node, as headscale knows it"): "headscale nodes list",
    (R("stack"), "Images of the existing SSO containers"): "docker ps and docker inspect",
    (R("stack"), "Authelia configuration, on disk and as applied"): "cat and sha256sum",
    (R("stack"), "Does the running Caddy read the Caddyfile on disk?"): "sha256sum inside and outside the container",
    (R("stack"), "Headscale users"): "headscale users list",
    (R("stack"), "Probe the certificates"): "tls-check.py: TLS handshakes only",
    (R("stack"), "Every site presents a publicly trusted certificate"): "tls-check.py: TLS handshakes only",
    (R("stack"), "Headscale answers over HTTPS"): "curl GET",
    (R("stack"), "Egress addresses as seen from outside"): "curl GET to ipify",
    (R("stack"), "Caddy TLS/ACME log lines"): "compose ps and logs, a GET of Caddy's admin API",
    (R("stack"), "The portal answers on its public name"): "curl GET",
    (R("stack"), "The portal's discovery names its public issuer exactly"): "curl GET",
    ("roles/tenant/tasks/tenant.yml", "Adopted volumes, as Docker knows them"): "docker volume inspect",
    ("roles/tenant/tasks/tenant.yml", "Secret files, on disk and as applied"): "cat and sha256sum",
    (R("tailscale"), "Current tailscale state"): "tailscale status",
    (R("tailscale"), "Edge tailnet addresses"): "tailscale ip",
    (R("backup"), "Restore-test public key"): "age-keygen -y prints the public key",
    (R("backup"), "Backup host node, as headscale knows it"): "headscale nodes list",
    (R("pgbackrest_repo"), "Database host node, as headscale knows it"): "headscale nodes list",
    (R("deploy_key"), "Existing deploy keys"): "headscale preauthkeys list",
}
# Skipped in check mode, followed by "Would run: <name>".
MUTATING = {
    (R("base"), "Activate swap"),
    (R("stack"), "Build the Caddy image (needed to validate the Caddyfile)"),
    (R("stack"), "Back up before the digest change"),
    (R("stack"), "Stop Authelia before the digest change"),
    (R("stack"), "Create the SSO containers and their volumes"),
    (R("stack"), "Start lldap first"),
    (R("stack"), "Ensure lldap's SSO groups, its sso-sub attribute and Authelia's bind account"),
    (R("stack"), "Reconcile each sub between Authelia and lldap"),
    (R("stack"), "Restart Authelia"),
    (R("stack"), "Restart Caddy"),
    (R("stack"), "Create missing headscale users"),
    (R("stack"), "Restart Caddy to restart issuance"),
    ("roles/tenant/tasks/retire.yml", "Bring down tenants that left the registry"),
    ("roles/tenant/tasks/tenant.yml", "Create an adopted volume that is missing"),
    ("roles/tenant/tasks/tenant.yml", "Restart a service whose secret files changed"),
    (R("tailscale"), "Mint pre-auth key"),
    (R("tailscale"), "Tailscale up"),
    (R("deploy_key"), "Mint"),
    (R("deploy_key"), "Expire superseded deploy keys"),
}
# Read-only checks of a restart that check mode skips: skipped with it, no debug of their own.
AFTER_A_SKIPPED_RESTART = {
    (R("stack"), "Authelia answers after the restart"),
    (R("stack"), "Caddy now reads the Caddyfile on disk"),
    ("roles/tenant/tasks/tenant.yml", "The restarted service is up and healthy"),
}
# The command module never runs these in check mode and reports changed exactly when `creates` is missing.
CREATES = {(R("base"), "Swapfile"): "creates: /swapfile", (R("backup"), "Restore-test identity"): "creates: the key file"}
# Modules that read a result check mode leaves empty: skipped with what they depend on.
DEPENDENT_MODULES = {(R("deploy_key"), "Encrypt into the repo (recipients come from .sops.yaml)")}
# A failed run's guard on a result check mode leaves empty: the guard is skipped with the run.
GUARDS = {(R("stack"), "Stop on a failed lldap ensure"), (R("stack"), "Stop on a failed sub reconcile")}


def walk(tasks):
    for t in tasks or []:
        if isinstance(t, dict):
            yield t
            for key in ("block", "rescue", "always"):
                yield from walk(t.get(key))


def site_tasks(root):
    """[(file relative to root, task)] for every task site.yml can run: its plays' task lists, and every file under tasks/
    and handlers/ (any depth) of each role it reaches through roles:, include_role/import_role and role dependencies, plus
    task files included by path; with the problems found on the way (a role or task file that does not exist)."""
    site = root / "playbooks/site.yml"
    out, problems, roles, seen, queue = [], [], set(), set(), []

    def add_role(name):
        if name in roles:
            return
        roles.add(name)
        if not (root / "roles" / name).is_dir():
            problems.append(f"role {name} not found")
            return
        for sub in ("tasks", "handlers"):
            queue.extend(sorted((root / "roles" / name / sub).rglob("*.yml")))
        meta = root / "roles" / name / "meta/main.yml"
        for dep in ((yaml.safe_load(meta.read_text()) or {}).get("dependencies") or []) if meta.exists() else []:
            add_role(dep if isinstance(dep, str) else dep.get("role", dep.get("name")))

    def scan(f, tasks):
        for t in walk(tasks):
            out.append((str(f.relative_to(root)), t))
            for key, value in t.items():
                if INCLUDE_ROLE.match(key):
                    add_role(value if isinstance(value, str) else value["name"])
                elif INCLUDE_TASKS.match(key):
                    path = f.parent / (value if isinstance(value, str) else value.get("file"))
                    if path.exists():
                        queue.append(path)
                    else:
                        problems.append(f"{f.relative_to(root)}: included task file {path.name} not found")

    for play in yaml.safe_load(site.read_text()):
        for role in play.get("roles") or []:
            add_role(role if isinstance(role, str) else role.get("role", role.get("name")))
        scan(site, sum((play.get(k) or [] for k in ("pre_tasks", "tasks", "post_tasks", "handlers")), []))
    while queue:
        f = queue.pop(0).resolve()
        if f not in seen:
            seen.add(f)
            scan(f, yaml.safe_load(f.read_text()) or [])
    return out, problems


def command_of(t):
    return next((k for k in t if COMMAND.match(k)), None)


def whens(t):
    w = t.get("when", [])
    return w if isinstance(w, list) else [w]


def skipped_in_check_mode(t):
    return any(re.search(r"(^|\band )not ansible_check_mode$", str(w)) for w in whens(t))


def gated_on_check_mode(t):
    return any(re.search(r"(^|\band )ansible_check_mode$", str(w)) and not re.search(r"\bnot ansible_check_mode$", str(w))
               for w in whens(t))


def problems(root):
    """What keeps a plan from being safe: an unreviewed check_mode: false, a command that would run in check mode, a
    "Would run" debug that a deploy would run."""
    tasks, found = site_tasks(root)
    real = set()
    for f, t in tasks:
        key = (f, t.get("name"))
        if t.get("check_mode") is False:
            real.add(key)
            if key not in READ_ONLY:
                found.append(f"unreviewed check_mode: false: {key}")
        if command_of(t) and key not in READ_ONLY and not skipped_in_check_mode(t) and not (
                key in CREATES and "creates" in (t.get("args") or {})):
            found.append(f"command runs in check mode: {key}")
        if str(t.get("name", "")).startswith("Would run: ") and not gated_on_check_mode(t):
            found.append(f"not gated on ansible_check_mode: {key}")
    found += [f"reviewed read-only task missing or without check_mode: false: {key}" for key in READ_ONLY if key not in real]
    return found


def text(t):
    body = t[command_of(t)]
    return body if isinstance(body, str) else json.dumps(body)


class Classification(unittest.TestCase):
    def test_site_is_check_safe(self):
        self.assertEqual(problems(ROOT), [])

    def test_every_reviewed_entry_says_why(self):
        for key, why in {**READ_ONLY, **CREATES}.items():
            self.assertTrue(why.strip(), key)

    def test_the_walk_reaches_every_role_and_included_file(self):
        files = {f for f, _ in site_tasks(ROOT)[0]}
        for f in ("playbooks/site.yml", "roles/tenant/tasks/preflight.yml", "roles/tenant/tasks/retire.yml",
                  "roles/tenant/tasks/edge_root.yml", "roles/tenant/tasks/tenant.yml", "roles/stack/handlers/main.yml",
                  "roles/deploy_key/tasks/main.yml"):
            self.assertIn(f, files)
        self.assertNotIn(R("db_host"), files)  # not reached by site.yml

    def by_key(self):
        return {(f, t.get("name")): t for f, t in site_tasks(ROOT)[0]}

    def test_read_only_tasks_run_in_check_mode_and_only_read(self):
        tasks = self.by_key()
        for key in READ_ONLY:
            with self.subTest(key):
                t = tasks[key]
                self.assertIsNotNone(command_of(t))
                self.assertFalse(skipped_in_check_mode(t))
                self.assertEqual(t.get("changed_when"), False)
                body = text(t)
                self.assertNotRegex(body, r"\b(up|down|restart|stop|start|create|kill|rm|build|expire|reload|exec -T headscale "
                                          r"headscale \w+ (create|delete|expire|register|rename))\b")
                self.assertNotRegex(body, r"\b(tee|mv|cp|touch|mkdir|chmod|chown|install|dd)\b|curl[^|]* -(X|d)\b")
                for redirect in re.findall(r">(\S*)", body):  # output goes nowhere but the terminal or /dev/null
                    self.assertIn(redirect, ("/dev/null", "&1"), body)

    def test_mutating_tasks_are_skipped_and_say_what_would_run(self):
        tasks = self.by_key()
        for key in MUTATING:
            with self.subTest(key):
                t = tasks[key]
                self.assertTrue(skipped_in_check_mode(t), whens(t))
                self.assertNotIn("check_mode", t)
                debug = tasks[(key[0], f"Would run: {key[1]}")]
                self.assertEqual(set(debug) - {"name", "when", "changed_when", "loop", "loop_control"}, {"ansible.builtin.debug"})
                self.assertTrue(str(debug["ansible.builtin.debug"]["msg"]).startswith("would run: "))
                self.assertIs(debug["changed_when"], True)
                # The debug runs exactly when the task would have: the task's own condition, in check mode.
                want = [re.sub(r"(^|\band )not ansible_check_mode$", r"\1ansible_check_mode", str(w)) for w in whens(t)]
                self.assertEqual([str(w) for w in whens(debug)], want)
                self.assertEqual(debug.get("loop"), t.get("loop"))

    def test_checks_after_a_skipped_restart_dependent_modules_and_guards_are_skipped_too(self):
        tasks = self.by_key()
        for key in AFTER_A_SKIPPED_RESTART | DEPENDENT_MODULES | GUARDS:
            with self.subTest(key):
                self.assertTrue(skipped_in_check_mode(tasks[key]), whens(tasks[key]))

    def test_no_secret_reaches_a_would_run_line(self):
        for (f, name), t in self.by_key().items():
            if str(name).startswith("Would run: "):
                with self.subTest(name):
                    self.assertNotRegex(json.dumps(t), r"edge_secrets|_key\.stdout|_tenant_rendered|stdin")


class ClassificationBites(unittest.TestCase):
    """problems() on a copy of roles/ and playbooks/ with one unsafe edit each."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for d in ("roles", "playbooks"):
            shutil.copytree(ROOT / d, self.root / d, symlinks=True)
        self.assertEqual(problems(self.root), [])

    def append(self, rel, tasks):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        old = (yaml.safe_load(path.read_text()) or []) if path.exists() else []
        path.write_text(yaml.safe_dump(old + tasks, sort_keys=False))

    def test_a_new_role_in_site_with_an_unguarded_command(self):
        self.append("roles/extra/tasks/main.yml", [{"name": "Touch", "ansible.builtin.command": "touch /x"}])
        site = yaml.safe_load((self.root / "playbooks/site.yml").read_text())
        site[0]["roles"].append("extra")
        (self.root / "playbooks/site.yml").write_text(yaml.safe_dump(site, sort_keys=False))
        self.assertIn("command runs in check mode: ('roles/extra/tasks/main.yml', 'Touch')", problems(self.root))

    def test_a_task_file_in_a_subdirectory(self):
        self.append("roles/base/tasks/sub/more.yml", [{"name": "Touch", "shell": "touch /x"}])
        self.assertIn("command runs in check mode: ('roles/base/tasks/sub/more.yml', 'Touch')", problems(self.root))

    def test_a_legacy_command(self):
        self.append(R("base"), [{"name": "Touch", "ansible.legacy.command": "touch /x"}])
        self.assertIn(f"command runs in check mode: ('{R('base')}', 'Touch')", problems(self.root))

    def test_check_mode_false_on_any_module(self):
        self.append(R("base"), [{"name": "Post", "ansible.builtin.uri": {"url": "http://x", "method": "POST"}, "check_mode": False}])
        self.assertIn(f"unreviewed check_mode: false: ('{R('base')}', 'Post')", problems(self.root))

    def test_a_would_run_debug_a_deploy_would_run(self):
        self.append(R("base"), [{"name": "Would run: x", "ansible.builtin.debug": {"msg": "would run: x"}, "when": "not ansible_check_mode"}])
        self.assertIn(f"not gated on ansible_check_mode: ('{R('base')}', 'Would run: x')", problems(self.root))

    def test_a_reviewed_task_that_loses_check_mode_false(self):
        path = self.root / R("backup")
        path.write_text(path.read_text().replace("  check_mode: false\n", "", 1))
        self.assertTrue([p for p in problems(self.root) if p.startswith("reviewed read-only task missing")], problems(self.root))


# ---------- the tenant role, retirement and pre-flight under --check, with a fake docker ----------

FAKE_DOCKER = r'''#!/bin/bash
[ "$1" = --host ] && shift 2
echo "$*" >> "{log}"
case "$*" in
  "version --format {{{{ json . }}}}") echo '{{"Client":{{"Version":"28.5.1","ApiVersion":"1.51"}},"Server":{{"Version":"28.5.1","ApiVersion":"1.51"}}}}'; exit 0;;
  "compose version --format json") echo '{{"version":"v2.40.0"}}'; exit 0;;
  "volume inspect absent") echo "Error response from daemon: get absent: no such volume" >&2; exit 1;;
  "volume inspect "*) echo '[{{}}]'; exit 0;;
  "volume create "*) [ "{mode}" = deploy ] && exit 0;;
esac
if [ "$1" = compose ]; then
  case " $* " in
    *" ps --format json "*|*" images --format json "*) echo '[]'; exit 0;;
    *" up "*" --dry-run "*) exit 0;;
    *" up "*) [ "{mode}" = deploy ] && exit 0;;
  esac
fi
echo "fake docker: refused $*" >&2
exit 1
'''
MUTATING_CALL = re.compile(r"^(volume (create|rm)|(compose .*\b(up|restart|down|stop|start|create|rm|kill)\b(?!.*--dry-run)))")
UNDEFINED = re.compile(r"undefined|has no attribute|object has no element|is not defined", re.I)
JSON_ENV = {"ANSIBLE_STDOUT_CALLBACK": "ansible.posix.json"}


def tree(path):
    """{relative path: (mode, sha256)} of everything under path, as root sees it."""
    cmd, env = ts.as_root(["find", str(path), "-printf", "%P %m %y\\n"], {})
    out = {}
    for line in ts.run(*cmd, env=env, check=True).stdout.splitlines():
        rel, mode, kind = line.rsplit(" ", 2)
        digest = ""
        if kind == "f":
            cmd, env = ts.as_root(["cat", str(path / rel)], {})
            digest = hashlib.sha256(ts.run(*cmd, env=env, check=True).stdout.encode()).hexdigest()
        out[rel] = (mode, digest)
    return out


def report(output, allow=None):
    """plan-report.py on the callback JSON at the start of a run's output (stdout first, then stderr)."""
    data, _ = json.JSONDecoder().raw_decode(output)
    args = [sys.executable, str(REPORT)] + (["--allow", str(allow)] if allow else [])
    r = ts.run(*args, input=json.dumps(data))
    return r.returncode, r.stdout + r.stderr


@unittest.skipUnless(ts.REQUIRE or (ts.ansible_playbook() and ts.can_be_root()), "ansible-playbook and root (or sudo -n) are required")
class TenantInCheckMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.bin, cls.log, cls.edge = cls.dir / "bin", cls.dir / "docker.log", cls.dir / "edge"
        cls.bin.mkdir()
        cls.model = ts.standin_fixtures(cls.dir / "fixtures", registry_edit=lambda v: v["edge_tenants"][0].update(
            adopt_volumes={"data": "absent"}))
        cls.files_service = next(s["name"] for s in ts.tenant_of(cls.model, "ok-files")["services"] if s["files"])
        cls.fake("deploy")
        rc, out = ts.run_role(cls.dir / "work", cls.edge, cls.model, ts.FIXTURE_VALUES, env=cls.env())
        assert rc == 0, out  # a deploy through the fake: files written, hashes recorded

    @classmethod
    def tearDownClass(cls):
        ts.remove_tree(cls.dir)

    @classmethod
    def fake(cls, mode):
        (cls.bin / "docker").write_text(FAKE_DOCKER.format(log=cls.log, mode=mode))
        (cls.bin / "docker").chmod(0o755)
        cls.log.unlink(missing_ok=True)

    @classmethod
    def env(cls, extra=None):
        return {"PATH": f"{cls.bin}:{os.environ['PATH']}", **(extra or {})}

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def plan(self, json_output=False):
        self.fake("check")
        before = tree(self.edge)
        rc, out = ts.run_role(self.dir / "work", self.edge, self.model, ts.FIXTURE_VALUES,
                              env=self.env(JSON_ENV if json_output else None), args=["--check", "--diff"])
        self.assertEqual(tree(self.edge), before)  # nothing on disk changed
        mutating = [c for c in self.calls() if MUTATING_CALL.search(c)]
        self.assertEqual(mutating, [], self.calls())
        self.assertNotRegex(out, UNDEFINED)
        for value in ts.FIXTURE_LONG_VALUES:
            self.assertNotIn(value, out if not json_output else report(out)[1])
        return rc, out

    def applied(self, digest):
        path = self.edge / "tenants/ok-files" / f"{self.files_service}.files.applied.sha256"
        cmd, env = ts.as_root(["sh", "-c", f"cat '{path}'; printf '%s\\n' '{digest}' > '{path}'" if digest else f"cat '{path}'"], {})
        return ts.run(*cmd, env=env, check=True).stdout.strip()

    def test_a_plan_right_after_a_deploy_changes_nothing_but_the_missing_volume(self):
        rc, out = self.plan(json_output=True)
        self.assertEqual(rc, 0, out)
        rc, summary = report(out)
        self.assertEqual(rc, 1, summary)  # the fake docker never keeps a volume, so `absent` is missing again
        self.assertEqual([re.sub(r" \| [^|]*$", "", line) for line in re.findall(r"^CHANGED .*$", summary, re.M)],
                         ["CHANGED localhost | Tenants | tenant : Would run: Create an adopted volume that is missing"], summary)

    def test_skipped_mutations_say_what_would_run(self):
        was = self.applied("0" * 64)  # a failed play wrote the files but never restarted the service
        try:
            rc, out = self.plan()
        finally:
            self.applied(was)
        self.assertEqual(rc, 0, out)
        self.assertIn('"msg": "would run: docker volume create absent"', out)
        self.assertIn(f'"msg": "would run: docker compose -f {self.edge}/tenants/ok-files/compose.yml restart {self.files_service}"', out)
        self.assertEqual(len(re.findall(r"would run: docker compose", out)), 1, out)
        self.assertIn(ts.AFTER_TENANT, out)


@unittest.skipUnless(ts.REQUIRE or (ts.ansible_playbook() and ts.can_be_root()), "ansible-playbook and root (or sudo -n) are required")
class RetireInCheckMode(unittest.TestCase):
    """The retirement tests' fake docker; under --check nothing is called or removed, and the plan names the down."""
    setUp, calls, tenant_dir = ts.RetireDeparted.setUp, ts.RetireDeparted.calls, ts.RetireDeparted.tenant_dir

    def test_a_departed_tenant_is_named_and_nothing_is_stopped_or_removed(self):
        gone, partial, kept = self.tenant_dir("gone"), self.tenant_dir("partial", compose=False), self.tenant_dir("ok")
        rc, out = ts.run_retire(self.dir / "work", self.edge, ["ok"], {**self.env, "ANSIBLE_CALLBACK_RESULT_FORMAT": "json"},
                                args=["--check", "--diff"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.calls(), [])
        self.assertNotRegex(out, UNDEFINED)
        self.assertIn(f'"msg": "would run: docker compose -p gone -f {gone}/compose.yml down"', out)
        self.assertIn('"msg": "would run: docker compose -p partial down"', out)
        for d in (gone, partial, kept):
            self.assertTrue((d / f"{d.name}-api.env").exists(), d)


@unittest.skipUnless(ts.REQUIRE or (ts.ansible_playbook() and ts.can_be_root()), "ansible-playbook and root (or sudo -n) are required")
class PreflightInCheckMode(unittest.TestCase):
    """The pre-flight only reads, so --check decides exactly as a deploy does."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(ts.remove_tree, self.dir)
        self.model = ts.tenant_model.build(ts.mt.VARS, ts.FIXTURES)

    def test_usable_secrets_pass_and_unusable_ones_stop_the_plan(self):
        rc, out = ts.run_preflight(self.dir / "work", self.dir / "edge", self.model, ts.FIXTURE_VALUES, args=["--check", "--diff"])
        self.assertEqual(rc, 0, out)
        self.assertIn(ts.AFTER_PREFLIGHT, out)
        rc, out = ts.run_preflight(self.dir / "work", self.dir / "edge", self.model,
                                   {**ts.FIXTURE_VALUES, "ok_internal_api_token": "t" * 40 + "'"}, args=["--check", "--diff"])
        self.assertNotEqual(rc, 0, out)
        self.assertIn("Tenants new to this edge have unusable secrets: ok: ok_internal_api_token", out)
        self.assertNotIn("t" * 40, out)


if __name__ == "__main__":
    unittest.main()
