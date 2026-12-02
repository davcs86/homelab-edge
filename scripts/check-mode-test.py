#!/usr/bin/env python3
"""Plan mode (`ansible-playbook playbooks/site.yml --check --diff`) is safe: every command, shell, raw and script task that
site.yml reaches is classified as read-only (check_mode: false, provably read-only) or mutating (skipped in check mode,
with a "Would run: <task>" debug that reports changed exactly when the real task would run); and, with a fake docker,
the tenant role, the retirement of departed tenants and the secrets pre-flight run under --check without a mutating
docker call or an undefined variable, printing what would run, and the JSON report of a plan after a deploy is empty.
TENANT_STACK_TEST_REQUIRE_DOCKER=1 turns a skip for want of ansible-playbook or root into a failure."""
import hashlib
import importlib.util
import json
import os
import re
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
SITE_ROLES = ["base", "docker", "stack", "tenant", "tailscale", "monitoring", "backup", "pgbackrest_repo", "deploy_key"]
COMMANDS = {"ansible.builtin.command", "ansible.builtin.shell", "ansible.builtin.raw", "ansible.builtin.script"}

# Runs in check mode too (check_mode: false): it only reads, and later tasks read its result.
READ_ONLY = {
    ("base/tasks/main.yml", "Swap on"),
    ("stack/tasks/main.yml", "Render policy without its tests block"),
    ("stack/tasks/main.yml", "Staging VM node, as headscale knows it"),
    ("stack/tasks/main.yml", "Images of the existing SSO containers"),
    ("stack/tasks/main.yml", "Authelia configuration, on disk and as applied"),
    ("stack/tasks/main.yml", "Does the running Caddy read the Caddyfile on disk?"),
    ("stack/tasks/main.yml", "Headscale users"),
    ("stack/tasks/main.yml", "Probe the certificates"),
    ("stack/tasks/main.yml", "Every site presents a publicly trusted certificate"),
    ("stack/tasks/main.yml", "Headscale answers over HTTPS"),
    ("stack/tasks/main.yml", "Egress addresses as seen from outside"),
    ("stack/tasks/main.yml", "Caddy TLS/ACME log lines"),
    ("stack/tasks/main.yml", "The portal answers on its public name"),
    ("stack/tasks/main.yml", "The portal's discovery names its public issuer exactly"),
    ("tenant/tasks/tenant.yml", "Adopted volumes, as Docker knows them"),
    ("tenant/tasks/tenant.yml", "Secret files, on disk and as applied"),
    ("tailscale/tasks/main.yml", "Current tailscale state"),
    ("tailscale/tasks/main.yml", "Edge tailnet addresses"),
    ("backup/tasks/main.yml", "Restore-test public key"),
    ("backup/tasks/main.yml", "Backup host node, as headscale knows it"),
    ("pgbackrest_repo/tasks/main.yml", "Database host node, as headscale knows it"),
    ("deploy_key/tasks/main.yml", "Existing deploy keys"),
}
# Skipped in check mode, followed by "Would run: <name>".
MUTATING = {
    ("base/tasks/main.yml", "Activate swap"),
    ("stack/tasks/main.yml", "Build the Caddy image (needed to validate the Caddyfile)"),
    ("stack/tasks/main.yml", "Back up before the digest change"),
    ("stack/tasks/main.yml", "Stop Authelia before the digest change"),
    ("stack/tasks/main.yml", "Create the SSO containers and their volumes"),
    ("stack/tasks/main.yml", "Start lldap first"),
    ("stack/tasks/main.yml", "Ensure lldap's SSO groups, its sso-sub attribute and Authelia's bind account"),
    ("stack/tasks/main.yml", "Reconcile each sub between Authelia and lldap"),
    ("stack/tasks/main.yml", "Restart Authelia"),
    ("stack/tasks/main.yml", "Restart Caddy"),
    ("stack/tasks/main.yml", "Create missing headscale users"),
    ("stack/tasks/main.yml", "Restart Caddy to restart issuance"),
    ("tenant/tasks/retire.yml", "Bring down tenants that left the registry"),
    ("tenant/tasks/tenant.yml", "Create an adopted volume that is missing"),
    ("tenant/tasks/tenant.yml", "Restart a service whose secret files changed"),
    ("tailscale/tasks/main.yml", "Mint pre-auth key"),
    ("tailscale/tasks/main.yml", "Tailscale up"),
    ("deploy_key/tasks/main.yml", "Mint"),
    ("deploy_key/tasks/main.yml", "Expire superseded deploy keys"),
}
# Read-only checks of a restart that check mode skips: skipped with it, no debug of their own.
AFTER_A_SKIPPED_RESTART = {
    ("stack/tasks/main.yml", "Authelia answers after the restart"),
    ("stack/tasks/main.yml", "Caddy now reads the Caddyfile on disk"),
    ("tenant/tasks/tenant.yml", "The restarted service is up and healthy"),
}
# The command module never runs these in check mode and reports changed exactly when `creates` is missing.
CREATES = {("base/tasks/main.yml", "Swapfile"), ("backup/tasks/main.yml", "Restore-test identity")}
# Modules that read a result check mode leaves empty: skipped with what they depend on.
DEPENDENT_MODULES = {("deploy_key/tasks/main.yml", "Encrypt into the repo (recipients come from .sops.yaml)")}
# A failed run's guard on a result check mode leaves empty: the guard is skipped with the run.
GUARDS = {("stack/tasks/main.yml", "Stop on a failed lldap ensure"), ("stack/tasks/main.yml", "Stop on a failed sub reconcile")}


def walk(tasks):
    for t in tasks or []:
        yield t
        for key in ("block", "rescue", "always"):
            yield from walk(t.get(key))


def site_task_files():
    for role in SITE_ROLES:
        for f in sorted((ROOT / "roles" / role).glob("*/*.yml")):
            if f.parent.name in ("tasks", "handlers"):
                yield f


def tasks_of(path):
    return list(walk(yaml.safe_load(path.read_text())))


def whens(t):
    w = t.get("when", [])
    return w if isinstance(w, list) else [w]


def skipped_in_check_mode(t):
    return any(re.search(r"(^|\band )not ansible_check_mode$", str(w)) for w in whens(t))


def text(t):
    body = next(t[k] for k in COMMANDS if k in t)
    return body if isinstance(body, str) else json.dumps(body)


class Classification(unittest.TestCase):
    def test_every_command_task_site_reaches_is_classified(self):
        found = set()
        for f in site_task_files():
            for t in tasks_of(f):
                if COMMANDS & set(t):
                    key = (str(f.relative_to(ROOT / "roles")), t["name"])
                    if f.parent.name == "handlers":
                        with self.subTest(handler=key):
                            self.assertTrue(skipped_in_check_mode(t), key)
                    else:
                        found.add(key)
        self.assertEqual(found, READ_ONLY | MUTATING | AFTER_A_SKIPPED_RESTART | CREATES)

    def test_site_yml_itself_has_no_command_task(self):
        site = yaml.safe_load((ROOT / "playbooks/site.yml").read_text())[0]
        for t in walk(site["pre_tasks"] + site["post_tasks"]):
            self.assertFalse(COMMANDS & set(t), t.get("name"))

    def by_key(self):
        return {(str(f.relative_to(ROOT / "roles")), t.get("name")): t for f in site_task_files() for t in tasks_of(f)}

    def test_read_only_tasks_run_in_check_mode_and_only_read(self):
        tasks = self.by_key()
        for key in READ_ONLY:
            with self.subTest(key):
                t = tasks[key]
                self.assertIs(t.get("check_mode"), False)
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

    def test_creates_guards_the_check_aware_commands(self):
        tasks = self.by_key()
        for key in CREATES:
            self.assertIn("creates", tasks[key].get("args", {}), key)

    def test_no_secret_reaches_a_would_run_line(self):
        for (f, name), t in self.by_key().items():
            if str(name).startswith("Would run: "):
                with self.subTest(name):
                    self.assertNotRegex(json.dumps(t), r"edge_secrets|_key\.stdout|_tenant_rendered|stdin")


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
