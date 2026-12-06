#!/usr/bin/env python3
"""Checks scripts/plan-report.py on ansible.posix.json callback output, hand-made and (with ansible-playbook) real, and the
committed plan-allow.txt."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from child_env import child_env, isolate, patched_environ  # noqa: E402

isolate()  # in-process production code starts its children under the allow-list

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "scripts/plan-report.py"
ALLOW = ROOT / "plan-allow.txt"
SECRET = "s3cr3t-" + "x" * 33
HOST, PLAY = "edge-01", "Configure the edge"  # the example instance's edge host
ANSIBLE_ENV = {"ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"), "ANSIBLE_COLLECTIONS_PATH": str(ROOT / "collections"),
               "ANSIBLE_LOCALHOST_WARNING": "false", "ANSIBLE_NOCOLOR": "1"}


def child(args, extra=None, **kw):
    return subprocess.run(args, capture_output=True, text=True, timeout=300, env=child_env(extra), **kw)


def result(changed=False, **kw):
    return {"changed": changed, **kw}


def task(name, path, hosts):
    return {"task": {"name": name, "id": "t", "path": path, "duration": {"start": "x"}}, "hosts": hosts}


def callback(tasks, stats=None):
    return {"plays": [{"play": {"name": PLAY, "id": "p", "path": "/r/playbooks/site.yml:2", "duration": {"start": "x"}},
                       "tasks": tasks}],
            "stats": stats if stats is not None else {HOST: {"changed": 0, "failures": 0, "ignored": 0, "ok": 3, "rescued": 0,
                                                             "skipped": 0, "unreachable": 0}},
            "custom_stats": {}, "global_custom_stats": {}}


CADDYFILE = task("stack : Caddyfile", "/home/runner/work/edge/edge/roles/stack/tasks/main.yml:255",
                 {HOST: result(True, diff=[{"before": "old route\n", "after": f"new route {SECRET}\n"}])})
SECRET_ENV = task("stack : Caddy secrets", "/home/runner/work/edge/edge/roles/stack/tasks/main.yml:61",
                  {HOST: result(True, _ansible_no_log=True, censored="the output has been hidden", content=f"TOKEN={SECRET}")})
UNCHANGED = task("base : Hostname", "/home/runner/work/edge/edge/roles/base/tasks/main.yml:2", {HOST: result(False)})
LOOPED = task("tenant : Env files", "/home/runner/work/edge/edge/roles/tenant/tasks/tenant.yml:33",
              {HOST: result(True, results=[result(True, item={"name": "a"}), result(False, item={"name": "b"})])})


def report(data, allow=None, raw=None):
    """The callback output goes in on standard input, so no secret-shaped test value is written to a file."""
    with tempfile.TemporaryDirectory() as d:
        args = [sys.executable, str(REPORT)]
        if allow is not None:
            (Path(d) / "allow.txt").write_text(allow)
            args += ["--allow", str(Path(d) / "allow.txt")]
        r = child(args, input=raw if raw is not None else json.dumps(data))
    return r.returncode, r.stdout + r.stderr


class Report(unittest.TestCase):
    def test_a_changed_task_is_named_and_exits_1(self):
        rc, out = report(callback([UNCHANGED, CADDYFILE]))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"CHANGED {HOST} | {PLAY} | stack : Caddyfile | roles/stack/tasks/main.yml:255", out)
        self.assertNotIn("base : Hostname", out)

    def test_an_allowed_task_exits_0(self):
        rc, out = report(callback([UNCHANGED, CADDYFILE]), allow="stack : Caddyfile  # reason for it\n")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"ALLOWED {HOST} | {PLAY} | stack : Caddyfile | roles/stack/tasks/main.yml:255", out)

    def test_no_change_exits_0(self):
        rc, out = report(callback([UNCHANGED]))
        self.assertEqual(rc, 0, out)
        self.assertIn("0 changed", out)

    def test_only_some_tasks_allowed_exits_1(self):
        rc, out = report(callback([CADDYFILE, LOOPED]), allow="stack : Caddyfile  # reason\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("CHANGED", out)
        self.assertEqual(len(re.findall(r"^(CHANGED|ALLOWED) ", out, re.M)), 2, out)  # a loop task is one line

    def test_no_result_content_is_ever_printed(self):
        """Neither a diff nor anything from a no_log result: only host, play, task name and path."""
        for allow in (None, "stack : Caddyfile # r\nstack : Caddy secrets # r\n"):
            with self.subTest(allow=allow):
                rc, out = report(callback([CADDYFILE, SECRET_ENV]), allow=allow)
                self.assertNotIn(SECRET, out)
                for leaked in ("route", "TOKEN", "censored", "hidden", "diff", "before", "after"):
                    self.assertNotIn(leaked, out)
                self.assertIn("stack : Caddy secrets", out)

    def test_task_names_match_exactly(self):
        for entry in ("stack : caddyfile", "stack: Caddyfile", "Caddyfile", "stack : Caddyfile*", "stack : Caddy"):
            with self.subTest(entry):
                rc, out = report(callback([CADDYFILE]), allow=f"{entry}  # reason\n")
                self.assertEqual(rc, 1, out)

    def test_an_entry_without_a_reason_is_refused(self):
        for line in ("stack : Caddyfile\n", "stack : Caddyfile #\n", "stack : Caddyfile #   \n", "# a comment\nstack : Caddyfile\n"):
            with self.subTest(repr(line)):
                rc, out = report(callback([CADDYFILE]), allow=line)
                self.assertEqual(rc, 2, out)
                self.assertRegex(out, r"allow-list line \d+: .*reason", out)

    def test_comments_and_blank_lines_are_not_entries(self):
        rc, out = report(callback([CADDYFILE]), allow="# header comment\n\n   \nstack : Caddyfile  # r\n")
        self.assertEqual(rc, 0, out)

    def test_a_stale_entry_is_reported_and_does_not_change_the_exit(self):
        for tasks, want in (([UNCHANGED], 0), ([CADDYFILE], 1)):
            with self.subTest(want=want):
                rc, out = report(callback(tasks), allow="stack : Gone  # was always changed\n")
                self.assertEqual(rc, want, out)
                self.assertIn("STALE stack : Gone (allow-list line 1)", out)

    def test_failed_or_unreachable_hosts_exit_2(self):
        for key in ("failures", "unreachable"):
            with self.subTest(key):
                stats = {HOST: {"changed": 0, "failures": 0, "ok": 1, "unreachable": 0, "rescued": 0, "skipped": 0, "ignored": 0}}
                stats[HOST][key] = 1
                rc, out = report(callback([UNCHANGED], stats=stats))
                self.assertEqual(rc, 2, out)
                self.assertIn("incomplete", out)
                self.assertNotRegex(out, r"\b0 changed\b")

    def test_a_rescued_failure_is_not_a_failed_plan(self):
        boom = task("tenant : Boom", "/r/roles/tenant/tasks/tenant.yml:9", {HOST: result(False, failed=True, msg=SECRET)})
        stats = {HOST: {"changed": 0, "failures": 0, "ok": 1, "unreachable": 0, "rescued": 1, "skipped": 0, "ignored": 0}}
        rc, out = report(callback([boom], stats=stats))
        self.assertEqual(rc, 0, out)
        self.assertNotIn(SECRET, out)

    def test_malformed_input_exits_2(self):
        for label, raw in (("empty", ""), ("not json", "PLAY [x] ****\n"), ("a list", "[]"),
                           ("no stats", json.dumps({"plays": []})), ("no plays", json.dumps({"stats": {HOST: {}}})),
                           ("no host ran", json.dumps(callback([], stats={}))),
                           ("a task without a name", json.dumps(callback([{"task": {"path": "x"}, "hosts": {HOST: result(True)}}]))),
                           ("a result that is not a mapping", json.dumps(callback([task("a : b", "x", {HOST: "changed"})]))),
                           ("trailing text", json.dumps(callback([UNCHANGED])) + "\nPLAY RECAP\n")):
            with self.subTest(label):
                rc, out = report(None, raw=raw)
                self.assertEqual(rc, 2, out)
                self.assertNotIn("Traceback", out)

    def test_a_missing_allow_list_file_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "plan.json").write_text(json.dumps(callback([UNCHANGED])))
            r = child([sys.executable, str(REPORT), "--allow", str(Path(d) / "nope.txt"), str(Path(d) / "plan.json")])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_reads_standard_input(self):
        r = child([sys.executable, str(REPORT)], input=json.dumps(callback([CADDYFILE])))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("stack : Caddyfile", r.stdout)


def ansible_playbook():
    found = shutil.which("ansible-playbook") or str(Path(sys.executable).parent / "ansible-playbook")
    return found if Path(found).exists() else None


@unittest.skipUnless(ansible_playbook(), "ansible-playbook is required")
class RealCallback(unittest.TestCase):
    """ansible-playbook --check --diff with the callback and variables the runbook names, piped to the report."""

    def test_check_mode_output_names_changed_tasks_and_hides_values(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "roles/demo/tasks").mkdir(parents=True)
            (d / "roles/demo/tasks/main.yml").write_text(yaml.safe_dump([
                {"name": "Secret file", "ansible.builtin.copy": {"dest": str(d / "out/s.env"), "content": f"TOKEN={SECRET}\n"},
                 "no_log": True},
                {"name": "Plain file", "ansible.builtin.copy": {"dest": str(d / "out/p.txt"), "content": f"plain {SECRET}\n"}},
                {"name": "Same file", "ansible.builtin.copy": {"dest": str(d / "out/same.txt"), "content": "same\n"}}]))
            (d / "out").mkdir()
            (d / "out/same.txt").write_text("same\n")
            (d / "play.yml").write_text(yaml.safe_dump([{"name": "Demo", "hosts": "localhost", "gather_facts": False,
                                                          "roles": ["demo"]}]))
            play = child([ansible_playbook(), "-i", "localhost,", "-c", "local", "-e",
                          f"ansible_python_interpreter={sys.executable}", "--check", "--diff", str(d / "play.yml")],
                         extra={**ANSIBLE_ENV, "ANSIBLE_STDOUT_CALLBACK": "ansible.posix.json", "ANSIBLE_ROLES_PATH": str(d / "roles")},
                         cwd=d)
            self.assertEqual(play.returncode, 0, play.stderr)
            self.assertIn(SECRET, play.stdout)  # the diff is in the callback output, so the report must not print it
            r = child([sys.executable, str(REPORT)], input=play.stdout)
            self.assertFalse((d / "out/p.txt").exists())
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        lines = [re.sub(r":\d+$", "", s) for s in re.findall(r"^CHANGED .*$", r.stdout, re.M)]
        self.assertEqual(lines, ["CHANGED localhost | Demo | demo : Secret file | roles/demo/tasks/main.yml",
                                 "CHANGED localhost | Demo | demo : Plain file | roles/demo/tasks/main.yml"], r.stdout)
        self.assertNotIn(SECRET, r.stdout + r.stderr)


class PlanStep(unittest.TestCase):
    """The deploy workflow's plan step on a task that is not check-safe: it is reported as would run, and nothing runs."""

    FAKE = """#!/usr/bin/env bash
# Stands in for ansible-playbook in the workflow's step: refuses anything but site.yml under --check --diff.
printf '%s\\n' "$@" > "$FAKE_ARGV"
case " $* " in *" --check "*) ;; *) exit 97 ;; esac
case " $* " in *" --diff "*) ;; *) exit 97 ;; esac
[ "$1" = playbooks/site.yml ] || exit 97
[ "$ANSIBLE_STDOUT_CALLBACK" = ansible.posix.json ] || exit 97
cat "$FAKE_OUTPUT"; exit "${FAKE_RC:-0}"
"""

    def step(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/platform-deploy.yml").read_text())
        (found,) = [s for s in doc["jobs"]["plan"]["steps"] if "ansible-playbook" in s.get("run", "")]
        return found

    def run_step(self, d, output, rc=0):
        d = Path(d)
        (d / "bin").mkdir(exist_ok=True)
        (d / "bin/ansible-playbook").write_text(self.FAKE)
        (d / "bin/ansible-playbook").chmod(0o755)
        (d / "callback.json").write_text(output)
        (d / "summary").write_text("")
        step = self.step()
        self.assertNotIn("${{", step["run"])
        self.assertEqual(step["shell"], "bash")
        env = child_env({"ANSIBLE_STDOUT_CALLBACK": step["env"]["ANSIBLE_STDOUT_CALLBACK"], "EDGE_IP": "100.64.0.1", "ROTATE": "false",
                         "FAKE_ARGV": str(d / "argv"), "FAKE_OUTPUT": str(d / "callback.json"), "FAKE_RC": str(rc),
                         "GITHUB_STEP_SUMMARY": str(d / "summary")})
        env["PATH"] = f"{d / 'bin'}:{Path(sys.executable).parent}:{env['PATH']}"
        # GitHub's `shell: bash` is `bash --noprofile --norc -eo pipefail {0}`.
        r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=300, check=False)
        return r, (d / "summary").read_text(), (d / "argv").read_text().split("\n")

    @unittest.skipUnless(ansible_playbook(), "ansible-playbook is required")
    def test_a_task_that_is_not_check_safe_is_reported_as_would_run_and_nothing_runs(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            marker = d / "ran"
            (d / "roles/demo/tasks").mkdir(parents=True)
            (d / "roles/demo/tasks/main.yml").write_text(yaml.safe_dump([  # the shape scripts/check-mode-test.py requires of a role
                {"name": "Restart the thing", "ansible.builtin.command": {"argv": ["touch", str(marker)]}, "when": "not ansible_check_mode"},
                {"name": "Would run: Restart the thing", "ansible.builtin.debug": {"msg": f"would run: touch {SECRET}"},
                 "when": "ansible_check_mode", "changed_when": True}]))
            (d / "play.yml").write_text(yaml.safe_dump([{"name": "Demo", "hosts": "localhost", "gather_facts": False, "roles": ["demo"]}]))
            play = child([ansible_playbook(), "-i", "localhost,", "-c", "local", "-e", f"ansible_python_interpreter={sys.executable}",
                          "--check", "--diff", str(d / "play.yml")],
                         extra={**ANSIBLE_ENV, "ANSIBLE_STDOUT_CALLBACK": "ansible.posix.json", "ANSIBLE_ROLES_PATH": str(d / "roles")}, cwd=d)
            self.assertEqual(play.returncode, 0, play.stderr)
            self.assertFalse(marker.exists())  # check mode ran the play and the command did not run
            r, summary, argv = self.run_step(d, play.stdout)
            self.assertFalse(marker.exists())
        self.assertEqual(argv[:3], ["playbooks/site.yml", "--check", "--diff"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)  # a task not on the allow-list would change: the step is red
        line = re.sub(r":\d+$", "", next(s for s in r.stdout.splitlines() if s.startswith("CHANGED ")))
        self.assertEqual(line, "CHANGED localhost | Demo | demo : Would run: Restart the thing | roles/demo/tasks/main.yml")
        self.assertEqual(summary, r.stdout)
        self.assertNotIn(SECRET, r.stdout + r.stderr + summary)
        self.assertNotIn("Restart the thing |", r.stdout.replace("Would run: Restart the thing |", ""))  # only as would run

    def test_a_play_that_fails_fails_the_step_whatever_the_report_says(self):
        clean = json.dumps(callback([UNCHANGED]))
        with tempfile.TemporaryDirectory() as d:
            r, summary, _ = self.run_step(d, clean)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(summary, r.stdout)
            r, _, _ = self.run_step(d, clean, rc=4)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            r, _, _ = self.run_step(d, "not json", rc=0)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


CANARY = "canary-" + "c4n4ry" * 6


class ChildEnvironment(unittest.TestCase):
    """A credential in the caller's environment reaches neither the report nor Ansible."""

    def setUp(self):
        patcher = patched_environ({"DIGITALOCEAN_TOKEN": CANARY, "CANARY_SECRET": CANARY})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_script_under_test(self):
        r = child([sys.executable, "-c", "import os; print(repr(os.environ.get('DIGITALOCEAN_TOKEN')), 'CANARY_SECRET' in os.environ)"])
        self.assertEqual(r.stdout.strip(), "'' False")

    @unittest.skipUnless(ansible_playbook(), "ansible-playbook is required")
    def test_ansible_playbook(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "play.yml").write_text(yaml.safe_dump([{"hosts": "localhost", "gather_facts": False, "tasks": [
                {"ansible.builtin.debug": {"msg": "<{{ lookup('ansible.builtin.env', 'DIGITALOCEAN_TOKEN') }}|"
                                                  "{{ lookup('ansible.builtin.env', 'CANARY_SECRET') }}>"}}]}]))
            r = child([ansible_playbook(), "-i", "localhost,", "-c", "local", "-e", f"ansible_python_interpreter={sys.executable}",
                       str(Path(d) / "play.yml")], extra=ANSIBLE_ENV, cwd=d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r'"?msg"?: "?<\|>"?\n')
        self.assertNotIn(CANARY, r.stdout + r.stderr)

class ChildEnvironmentRefuses(unittest.TestCase):
    def test_a_token_handed_in_by_the_caller(self):
        with patched_environ({"DIGITALOCEAN_TOKEN": CANARY, "OTHER_API_TOKEN": CANARY}):
            for extra in ({"DIGITALOCEAN_TOKEN": "x"}, {"DIGITALOCEAN_TOKEN": CANARY}, {"OTHER_API_TOKEN": CANARY}):
                with self.subTest(sorted(extra)):
                    with self.assertRaises(ValueError) as caught:
                        child_env(extra)
                    self.assertNotIn(CANARY, str(caught.exception))
            self.assertEqual(child_env({"DIGITALOCEAN_TOKEN": ""})["DIGITALOCEAN_TOKEN"], "")

class AllowList(unittest.TestCase):
    """The committed list: every entry has a reason and names a task that exists, as `<role> : <task name>`."""

    def entries(self):
        out = []
        for n, line in enumerate(ALLOW.read_text().splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                entry, _, reason = line.partition("#")
                out.append((n, entry.strip(), reason.strip()))
        return out

    def test_the_committed_list_parses(self):
        rc, out = report(callback([UNCHANGED]), allow=ALLOW.read_text())
        self.assertEqual(rc, 0, out)
        self.assertNotRegex(out, r"allow-list line \d+:")  # a refused line; stale ones read "(allow-list line N)"

    def test_every_entry_names_an_existing_task(self):
        for n, entry, reason in self.entries():
            with self.subTest(entry):
                self.assertTrue(reason, n)
                role, sep, name = entry.partition(" : ")
                self.assertEqual(sep, " : ", entry)
                names = []
                for f in sorted((ROOT / "roles" / role).glob("*/*.yml")):
                    names += [t.get("name") for t in walk(yaml.safe_load(f.read_text()) or [])]
                self.assertIn(name, names, entry)


def walk(tasks):
    for t in tasks:
        if isinstance(t, dict):
            yield t
            for key in ("block", "rescue", "always"):
                yield from walk(t.get(key) or [])


if __name__ == "__main__":
    unittest.main()
