#!/usr/bin/env python3
"""Checks the workflows as callers and called: thin callers that pin one platform commit, called workflows that check out
the caller's tree and the platform's, the confirmation that precedes any secret, and where the composite actions look."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import instance  # noqa: E402
import tenant_test_vars  # noqa: E402
from child_env import child_env, isolate  # noqa: E402

isolate()  # in-process production code starts its children under the allow-list

tenant_test_vars.require_example()

ACTIONS = ROOT / ".github/actions"
WF = ROOT / ".github/workflows"
OWN = {"ci.yml", "app-host.yml", "db-host.yml"}  # the platform's own workflows: neither a caller nor called
CALLED = sorted(p.name for p in WF.glob("edge-*.yml"))
CALLERS = sorted(p.name for p in WF.glob("*.yml") if p.name not in OWN and p.name not in CALLED)
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
PLATFORM = {"repository": "${{ inputs.platform_repository || github.repository }}", "ref": "${{ inputs.platform_ref }}",
            "path": "platform", "persist-credentials": False}
CONFIRM = "The confirmation is the edge host's name"
SHA_A, SHA_B = "a" * 40, "b" * 40
MODES = ("tailnet", "plan", "provision", "bootstrap")
MODE_WORDS = "tailnet, plan, provision or bootstrap"
PLAN = "Plan - site.yml in check mode; the report names tasks, never values"
PLAN_GUARD = "A plan leaves the platform's tree and the instance unchanged"


def workflow(name):
    return yaml.safe_load((WF / name).read_text())


def reads_a_secret(name):
    """Whether the caller must pass its secrets: secrets.GITHUB_TOKEN is the workflow token, there without being passed."""
    return re.search(r"\bsecrets(\[|\.(?!GITHUB_TOKEN\b))", (WF / name).read_text()) is not None


def caller_text(uses, ref, repository=None):
    given = {"platform_ref": ref, **({"platform_repository": repository} if repository else {})}
    return yaml.safe_dump({"name": "x", "on": {"workflow_dispatch": None}, "jobs": {"x": {"uses": uses, "with": given}}})


def run_callers(directory):
    return subprocess.run([sys.executable, str(ROOT / "scripts/check_instance.py"), "callers", str(directory)], cwd=ROOT,
                          env=child_env(), capture_output=True, text=True, check=False)
INSTANCE_STEP = "Instance directory for the later steps (scripts/instance.sh)"


def action(name):
    return yaml.safe_load((ACTIONS / name / "action.yml").read_text())


def action_step(name, step):
    return next(s for s in action(name)["runs"]["steps"] if s.get("name") == step)


class Actions(unittest.TestCase):
    """A workflow that runs for another repository loads these from the platform's checkout, not from the workspace root."""

    def test_neither_action_reads_the_workspace_or_nests_a_local_action(self):
        for name in ("setup", "instance"):
            text = (ACTIONS / name / "action.yml").read_text()
            self.assertNotIn("GITHUB_WORKSPACE", text, name)
            self.assertNotIn("github.workspace", text, name)
            for s in action(name)["runs"]["steps"]:
                self.assertFalse(str(s.get("uses", "")).startswith("./"), (name, s))
                if "run" in s:
                    self.assertEqual(s.get("shell"), "bash", (name, s.get("name")))
                    self.assertNotIn("working-directory", s, (name, s.get("name")))

    def test_the_setup_action_repeats_the_instance_action(self):
        self.assertEqual(action_step("setup", INSTANCE_STEP), action_step("instance", INSTANCE_STEP))
        steps = [s.get("name", s.get("run", s.get("uses"))) for s in action("setup")["runs"]["steps"]]
        install = next(s for s in steps if "pip install" in s)
        self.assertEqual(install, 'cd "$GITHUB_ACTION_PATH/../../.." && pip install -r requirements.txt && scripts/install-collections.sh')
        self.assertLess(steps.index(install), steps.index(INSTANCE_STEP))

    def test_pins_are_read_from_the_actions_own_repository(self):
        for step in ("sops (pinned, checksum-verified)", "tailscale (pinned, checksum-verified)"):
            run = action_step("setup", step)["run"]
            self.assertIn('versions="$GITHUB_ACTION_PATH/../../../versions.yml"\n', run)
            self.assertEqual(run.count("versions.yml"), 1, step)

    def test_the_instance_lines_resolve_from_a_platform_inside_the_callers_checkout(self):
        """The caller's tree at the root, the platform beneath it in platform/: the instance is the caller's, by either spelling."""
        script = action_step("instance", INSTANCE_STEP)["run"]
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d).resolve() / "ws"
            for root in (ws, ws / "platform"):
                (root / "scripts").mkdir(parents=True)
                (root / ".github/actions/instance").mkdir(parents=True)
                shutil.copy(ROOT / "scripts/instance.sh", root / "scripts/instance.sh")
                instance.inventory_dir(root / instance.DEFAULT).mkdir(parents=True)
            for where, value, want in ((ws / "platform", f"../{instance.DEFAULT}", ws / instance.DEFAULT), (ws / "platform", "../.", ws),
                                       (ws / "platform", None, ws / "platform" / instance.DEFAULT), (ws, None, ws / instance.DEFAULT)):
                with self.subTest(where=where.name, value=value):
                    out = Path(d, "env")
                    out.write_text("")
                    env = child_env({"GITHUB_ACTION_PATH": str(where / ".github/actions/instance"), "GITHUB_ENV": str(out)})
                    if value is not None:
                        env["EDGE_INSTANCE_DIR"] = value
                    r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=ws, env=env,
                                       capture_output=True, text=True, check=False)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(out.read_text(), f"EDGE_INSTANCE_DIR={want}\nANSIBLE_INVENTORY={instance.inventory_file(want)}\n")


class Callers(unittest.TestCase):
    def test_callers_are_thin(self):
        """A caller holds triggers and one call: no step, no second job, nothing a config repository would have to keep in step."""
        self.assertEqual(CALLERS, ["bump-tenants.yml", "check-instance.yml", "deploy.yml", "init-secrets.yml", "node-admin.yml", "verify.yml"])
        for name in CALLERS:
            doc = workflow(name)
            with self.subTest(caller=name):
                self.assertLessEqual(set(doc), {"name", True, "run-name", "concurrency", "jobs"})
                (job,) = doc["jobs"].values()
                self.assertLessEqual(set(job), {"uses", "with", "secrets", "permissions"})
                self.assertEqual(job["uses"], f"./.github/workflows/edge-{name}")
                self.assertIn("permissions", job)
                self.assertEqual(job.get("secrets"), "inherit" if reads_a_secret(f"edge-{name}") else None)

    def test_the_callers_here_pin_their_own_commit(self):
        r = run_callers(WF)
        self.assertEqual((r.returncode, r.stdout), (0, f"{len(CALLERS) + 1} caller(s) at this repository@${{{{ github.sha }}}}\n"), r.stderr)
        for name in CALLERS:
            (job,) = workflow(name)["jobs"].values()
            self.assertEqual(job["with"]["platform_ref"], "${{ github.sha }}", name)
            self.assertNotIn("platform_repository", job["with"], name)
            self.assertEqual(job["with"]["instance_path"], instance.DEFAULT, name)

    def test_reusable_workflows_take_platform_ref(self):
        self.assertEqual(CALLED, [f"edge-{n}" for n in CALLERS])
        for name in CALLED:
            doc = workflow(name)
            with self.subTest(called=name):
                self.assertEqual(set(doc[True]), {"workflow_call"})
                inputs = doc[True]["workflow_call"]["inputs"]
                self.assertEqual(inputs["platform_ref"], {"description": inputs["platform_ref"]["description"], "type": "string", "required": True})
                self.assertEqual((inputs["platform_repository"]["type"], inputs["platform_repository"]["default"]), ("string", ""))
                self.assertEqual((inputs["instance_path"]["type"], inputs["instance_path"]["default"]), ("string", "."))
                self.assertNotIn("secrets", doc[True]["workflow_call"])
                text = (WF / name).read_text()
                for banned in ("github.workflow_sha", "github.workflow_ref", "github.action_ref", "GITHUB_WORKSPACE", "github.workspace"):
                    self.assertNotIn(banned, text)

    def test_two_trees_are_checked_out(self):
        """Every job: the caller's tree at the root, the platform at platform/ at platform_ref, run steps starting there."""
        for name in CALLED:
            for job_name, job in workflow(name)["jobs"].items():
                with self.subTest(called=name, job=job_name):
                    first, second = job["steps"][:2]
                    self.assertEqual(first["uses"], CHECKOUT)
                    self.assertLessEqual(set(first.get("with", {})), {"persist-credentials"})
                    self.assertEqual((second["uses"], second["with"]), (CHECKOUT, PLATFORM))
                    self.assertEqual([s.get("uses") for s in job["steps"]].count(CHECKOUT), 2)
                    self.assertEqual(job["defaults"], {"run": {"working-directory": "platform"}})
                    self.assertEqual(job["env"]["EDGE_INSTANCE_DIR"], "../${{ inputs.instance_path }}")
                    for s in job["steps"]:
                        self.assertNotIn("working-directory", s)
                        uses = str(s.get("uses", ""))
                        if uses.startswith("./"):
                            self.assertRegex(uses, r"^\./platform/\.github/actions/(setup|instance)$")
                            self.assertGreater(job["steps"].index(s), 1)

    def test_the_gate_still_covers_the_owners_instance(self):
        """CI's `instance` job is a call now; the one required check must still wait for it and fail with it."""
        ci = workflow("ci.yml")
        job = ci["jobs"]["instance"]
        self.assertEqual(set(job), {"permissions", "uses", "with"})
        self.assertEqual(job["uses"], "./.github/workflows/edge-check-instance.yml")
        self.assertEqual(job["with"], workflow("check-instance.yml")["jobs"]["check-instance"]["with"])
        gate = ci["jobs"]["ci-gate"]
        self.assertEqual(gate["name"], "CI Gate")
        self.assertIn("instance", gate["needs"])
        self.assertEqual(gate["if"], "always()")
        self.assertEqual(gate["steps"][-1]["if"], "contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')")
        self.assertEqual(set(workflow("check-instance.yml")[True]), {"workflow_dispatch"})
        check = workflow("edge-check-instance.yml")
        self.assertEqual(check["permissions"], {"contents": "read"})
        self.assertFalse(reads_a_secret("edge-check-instance.yml"))
        self.assertIn("--require-docker --require-rules", check["jobs"]["check"]["steps"][-1]["run"])


class Confirm(unittest.TestCase):
    """Review focus: a wrong or empty confirmation stops the run before any secret is used."""

    def test_deploy_confirms_before_any_secret(self):
        jobs = workflow("edge-deploy.yml")["jobs"]
        job = jobs["confirm"]
        self.assertEqual(list(jobs)[0], "confirm")
        self.assertNotIn("environment", job)
        self.assertNotIn("needs", job)
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertNotIn("secrets", yaml.safe_dump(job))
        self.assertEqual([s.get("name", s.get("uses")) for s in job["steps"]], [CHECKOUT, CHECKOUT, CONFIRM])
        self.assertTrue(all(s["with"]["persist-credentials"] is False for s in job["steps"][:2]))
        self.assertEqual(job["steps"][2]["env"], {"CONFIRM": "${{ inputs.confirm }}", "MODE": "${{ inputs.mode }}"})
        self.assertNotIn("${{", job["steps"][2]["run"])
        self.assertNotIn("if", job["steps"][2])
        for name, other in jobs.items():
            if name != "confirm":
                self.assertIn(other["needs"], ("confirm", ["confirm"]), name)
                self.assertNotIn("always()", str(other.get("if", "")), name)
                self.assertNotIn("cancelled()", str(other.get("if", "")), name)
                self.assertNotIn("failure()", str(other.get("if", "")), name)
        required = workflow("edge-deploy.yml")[True]["workflow_call"]["inputs"]["confirm"]
        self.assertEqual((required["type"], required["required"]), ("string", True))
        self.assertTrue(workflow("deploy.yml")[True]["workflow_dispatch"]["inputs"]["confirm"]["required"])

    def confirm(self, where, typed, mode="tailnet"):
        script = workflow("edge-deploy.yml")["jobs"]["confirm"]["steps"][2]["run"]
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=ROOT,
                              env=child_env({"EDGE_INSTANCE_DIR": str(where), "CONFIRM": typed, "MODE": mode}),
                              capture_output=True, text=True, check=False)

    def test_only_the_edge_hosts_name_passes(self):
        example = instance.instance_dir()
        hosts = yaml.safe_load(instance.inventory_file(example).read_text())["all"]["children"]
        (edge,) = hosts["edge"]["hosts"]
        other = next(iter(hosts["database"]["hosts"]))
        for mode in MODES:
            r = self.confirm(example, edge, mode)
            self.assertEqual((r.returncode, r.stdout), (0, ""), (mode, r.stderr))
        for typed in ("", " ", edge + " ", " " + edge, edge.upper(), edge[:-1], other, "yes", "*", f"{edge}\n{edge}"):
            with self.subTest(typed=typed):
                r = self.confirm(example, typed)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertEqual(r.stdout, "::error::confirm is not the edge host's name in the inventory; nothing ran.\n")
                self.assertNotIn(edge, r.stdout + r.stderr)
        r = self.confirm(example, edge, "destroy")
        self.assertEqual((r.returncode, r.stdout), (1, f"::error::mode is not {MODE_WORDS}; nothing ran.\n"), r.stderr)

    def test_an_inventory_without_exactly_one_edge_host_never_passes(self):
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d, "instance")
            shutil.copytree(instance.instance_dir(), copy)
            inventory = instance.inventory_file(copy)
            doc = yaml.safe_load(inventory.read_text())
            (edge,) = doc["all"]["children"]["edge"]["hosts"]
            doc["all"]["children"]["edge"]["hosts"]["edge-02"] = {}
            inventory.write_text(yaml.safe_dump(doc))
            for typed in (edge, "edge-02", ""):
                r = self.confirm(copy, typed)
                self.assertNotEqual(r.returncode, 0, typed)
                self.assertIn("more than one edge host", r.stderr)
            doc["all"]["children"]["edge"]["hosts"] = {}
            inventory.write_text(yaml.safe_dump(doc))
            self.assertNotEqual(self.confirm(copy, "").returncode, 0)
            inventory.unlink()
            self.assertNotEqual(self.confirm(copy, edge).returncode, 0)


class Plan(unittest.TestCase):
    """Mode plan cannot change the droplet or a repository: check mode only, no token that could, nothing committed."""

    def setUp(self):
        self.jobs = workflow("edge-deploy.yml")["jobs"]
        self.job = self.jobs["plan"]

    def test_plan_changes_nothing_by_construction(self):
        job = self.job
        self.assertEqual((job["needs"], job["if"]), ("confirm", "inputs.mode == 'plan'"))
        self.assertEqual(self.jobs["deploy"]["if"], "inputs.mode != 'plan'")
        self.assertEqual(set(self.jobs), {"confirm", "deploy", "plan"})
        self.assertEqual(job["permissions"], {"contents": "read"})
        self.assertEqual(job["environment"], "${{ inputs.environment }}")
        self.assertEqual(job["env"], {"EDGE_INSTANCE_DIR": "../${{ inputs.instance_path }}"})
        names = [s.get("name", s.get("uses")) for s in job["steps"]]
        self.assertEqual(names, [CHECKOUT, CHECKOUT, "./platform/.github/actions/setup", "Credentials (files only, never echoed)",
                                 "Join tailnet as ephemeral tag:deploy", PLAN, "Leave tailnet", PLAN_GUARD])
        self.assertTrue(all(s["with"]["persist-credentials"] is False for s in job["steps"][:2]))
        body = yaml.safe_dump(job)
        # The two secrets a check run needs: the SSH key to reach the edge, the SOPS key to read its variables and the tailnet key.
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", body)), {"DEPLOY_SSH_KEY", "SOPS_AGE_SSH_PRIVATE_KEY"})
        for banned in ("secrets[", "github.token", "GITHUB_TOKEN", "DIGITALOCEAN", "state_token", "x-access-token", "upload-artifact",
                       "GITHUB_OUTPUT\n", "provision.yml", "bootstrap-users.yml", "edge_connect"):
            self.assertNotIn(banned, body)
        runs = "\n".join(s.get("run", "") for s in job["steps"])
        self.assertNotRegex(runs, r"\bgit\b(?![^\n]*\bstatus --porcelain\b)")
        self.assertNotRegex(runs, r"\b(add|commit|push|curl|scp)\b")
        credentials = next(s for s in self.jobs["deploy"]["steps"] if s.get("name") == names[3])
        self.assertEqual(job["steps"][3], credentials)
        self.assertEqual(job["steps"][4], {"name": names[4], "id": "ts", "run": "scripts/runner-tailnet.sh up"})
        self.assertEqual(job["steps"][6], {"name": "Leave tailnet", "if": "always()", "run": "scripts/runner-tailnet.sh down"})

    def test_the_only_play_is_site_in_check_mode_and_its_output_goes_to_the_report(self):
        step = self.job["steps"][5]
        self.assertEqual(step["shell"], "bash")  # pipefail: a failed play fails the step whatever the report says
        self.assertNotIn("if", step)
        self.assertEqual(step["env"], {"ANSIBLE_STDOUT_CALLBACK": "ansible.posix.json", "EDGE_IP": "${{ steps.ts.outputs.edge_ip }}",
                                       "ROTATE": "${{ inputs.rotate_deploy_key }}"})
        self.assertEqual(step["run"], 'ansible-playbook playbooks/site.yml --check --diff -e "edge_tailnet_address=$EDGE_IP" '
                                      '-e "rotate_deploy_key=$ROTATE" \\\n'
                                      '  | python3 scripts/plan-report.py --allow plan-allow.txt | tee -a "$GITHUB_STEP_SUMMARY"\n')
        plays = [s for s in self.job["steps"] if "ansible-playbook" in s.get("run", "")]
        self.assertEqual(plays, [step])
        self.assertTrue((ROOT / "plan-allow.txt").is_file())
        check = (ROOT / "scripts/check-instance.sh").read_text()
        self.assertIn("check-mode-test.py Classification.test_site_is_check_safe", check)

    def guard(self, d, instance_path, write=None):
        """The guard's script in a caller's repository with the platform's beneath it; write is a path a step left behind."""
        ws = Path(d, "ws")
        for repo, tracked in ((ws, f"{instance.DEFAULT}/a.yml"), (ws / "platform", "scripts/x.sh")):
            (repo / tracked).parent.mkdir(parents=True)
            (repo / tracked).write_text("x\n")
            for args in (["init", "-q"], ["add", "-A", "--", tracked], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"]):
                subprocess.run(["git", "-C", str(repo), *args], env=child_env(), check=True, capture_output=True)
        if write:
            (ws / write).parent.mkdir(parents=True, exist_ok=True)
            (ws / write).write_text("left behind\n")
        return subprocess.run(["bash", "--noprofile", "--norc", "-e", "-c", self.job["steps"][7]["run"]], cwd=ws / "platform",
                              env=child_env({"EDGE_INSTANCE_DIR": f"../{instance_path}"}), capture_output=True, text=True, check=False)

    def test_the_guard_fails_on_a_write_into_either_tree_and_names_only_the_path(self):
        self.assertEqual(self.job["steps"][7]["if"], "always()")
        for instance_path in (instance.DEFAULT, "."):
            with tempfile.TemporaryDirectory() as d:
                r = self.guard(d, instance_path)
                self.assertEqual((r.returncode, r.stdout), (0, ""), (instance_path, r.stderr))
            for write, shown in ((f"{instance.DEFAULT}/a.yml", f" M {instance.DEFAULT}/a.yml"),
                                 (f"{instance.DEFAULT}/new.retry", "?? "), ("platform/scripts/x.sh", " M scripts/x.sh"),
                                 ("platform/plan.json", "?? plan.json")):
                with self.subTest(instance_path=instance_path, write=write), tempfile.TemporaryDirectory() as d:
                    r = self.guard(d, instance_path, write)
                    self.assertEqual(r.returncode, 1, r.stdout)
                    self.assertIn("::error::the plan wrote into a checkout; the paths follow\n", r.stdout)
                    self.assertIn(shown, r.stdout)
                    self.assertNotIn("left behind", r.stdout + r.stderr)


class Pins(unittest.TestCase):
    """Review focus: callers that name different platform commits fail check-instance, which names both."""

    def problems(self, files):
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                Path(d, name).write_text(text)
            r = run_callers(d)
            return r.returncode, (r.stdout + r.stderr).strip()

    def test_the_rule(self):
        remote = "o/platform/.github/workflows/edge-{}.yml@{}"
        good = {"deploy.yml": caller_text(remote.format("deploy", SHA_A), SHA_A, "o/platform"),
                "verify.yml": caller_text(remote.format("verify", SHA_A), SHA_A, "o/platform")}
        self.assertEqual(self.problems(good), (0, f"2 caller(s) at o/platform@{SHA_A}"))
        self.assertEqual(self.problems({"other.yml": yaml.safe_dump({"on": "push", "jobs": {"a": {"steps": []}}})}),
                         (3, "no caller workflows in this instance"))
        cases = {
            "two commits": ({**good, "verify.yml": caller_text(remote.format("verify", SHA_B), SHA_B, "o/platform")},
                            [f"o/platform@{SHA_A} (deploy.yml)", f"o/platform@{SHA_B} (verify.yml)", "more than one platform commit"]),
            "platform_ref differs from the pin": ({**good, "verify.yml": caller_text(remote.format("verify", SHA_A), SHA_B, "o/platform")},
                                                  [f"verify.yml: platform_ref is '{SHA_B}', not {SHA_A}"]),
            "platform_ref missing": ({"deploy.yml": yaml.safe_dump({"jobs": {"x": {"uses": remote.format("deploy", SHA_A)}}})},
                                     [f"deploy.yml: platform_ref is None, not {SHA_A}"]),
            "a branch": ({"deploy.yml": caller_text(remote.format("deploy", "main"), "main", "o/platform")}, ["o/platform@main, which is not a full commit SHA"]),
            "a tag": ({"deploy.yml": caller_text(remote.format("deploy", "v1"), "v1", "o/platform")}, ["o/platform@v1, which is not a full commit SHA"]),
            "a short SHA": ({"deploy.yml": caller_text(remote.format("deploy", "a" * 7), "a" * 7, "o/platform")}, ["not a full commit SHA"]),
            "another repository checked out": ({"deploy.yml": caller_text(remote.format("deploy", SHA_A), SHA_A, "o/fork")},
                                               ["deploy.yml: platform_repository is 'o/fork', not o/platform"]),
            "two repositories": ({**good, "verify.yml": caller_text(f"p/platform/.github/workflows/edge-verify.yml@{SHA_A}", SHA_A, "p/platform")},
                                 ["more than one platform commit", "p/platform@"]),
            "a local call that pins a commit": ({"deploy.yml": caller_text("./.github/workflows/edge-deploy.yml", SHA_A)},
                                                [f"deploy.yml: platform_ref is '{SHA_A}', not ${{{{ github.sha }}}}"]),
        }
        for label, (files, wants) in cases.items():
            with self.subTest(case=label):
                rc, out = self.problems(files)
                self.assertEqual(rc, 1, out)
                for want in wants:
                    self.assertIn(want, out)

    def test_mismatched_pins_fail_check_instance(self):
        """Through scripts/check-instance.sh, on a copy of the example that calls the platform at two commits."""
        remote = "o/platform/.github/workflows/edge-{}.yml@{}"
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d, "instance")
            shutil.copytree(instance.instance_dir(), copy)
            workflows = copy / ".github/workflows"
            workflows.mkdir(parents=True)
            (workflows / "deploy.yml").write_text(caller_text(remote.format("deploy", SHA_A), SHA_A, "o/platform"))
            (workflows / "verify.yml").write_text(caller_text(remote.format("verify", SHA_B), SHA_B, "o/platform"))
            r = subprocess.run([str(ROOT / "scripts/check-instance.sh"), str(copy)], cwd=ROOT, env=child_env(), capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 1, r.stdout[-2000:])
            self.assertIn("FAIL: callers: every workflow that calls the platform names one commit and passes it as platform_ref", r.stdout)
            self.assertIn(f"o/platform@{SHA_A} (deploy.yml); o/platform@{SHA_B} (verify.yml)", r.stdout)
            (workflows / "verify.yml").write_text(caller_text(remote.format("verify", SHA_A), SHA_A, "o/platform"))
            r = subprocess.run([str(ROOT / "scripts/check-instance.sh"), str(copy)], cwd=ROOT, env=child_env(), capture_output=True, text=True, check=False)
            self.assertIn("PASS: callers: every workflow that calls the platform names one commit and passes it as platform_ref "
                          f"(2 caller(s) at o/platform@{SHA_A})", r.stdout)


if __name__ == "__main__":
    unittest.main()
