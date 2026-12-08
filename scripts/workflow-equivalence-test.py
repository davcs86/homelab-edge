#!/usr/bin/env python3
"""Checks that each called workflow does what the workflow of the same name did at BASE: triggers, permissions, concurrency,
environment and every step of every job are equal once the differences listed here, each with its reason, are applied.
An unlisted difference fails, and so does a listed one that no longer applies.

The old files are read from git at BASE and the callers at CALLERS_AT, so the suite needs both commits: in a clone without
one (a shallow one) it fails and names the commit."""
import copy
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from child_env import child_env, isolate  # noqa: E402

isolate()  # in-process production code starts its children under the allow-list

BASE = "2a34c3932826c7409e2f63248078d2ccba510603"  # the last commit whose five workflows held their own steps
CALLERS_AT = "d172e7c3d314f106abbd8de8e4f8a1fda6338c1d"  # the last commit with the owner's callers; they live in the config repository now
WF = ROOT / ".github/workflows"
NAMES = ("deploy", "verify", "init-secrets", "node-admin", "bump-tenants")
STATE = ("deploy", "init-secrets", "node-admin")  # the ones that commit state

CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
PLATFORM_CHECKOUT = {"uses": CHECKOUT, "with": {"repository": "${{ job.workflow_repository || github.repository }}",
                                                 "ref": "${{ job.workflow_sha || 'unresolved-platform-commit' }}", "path": "platform", "persist-credentials": False}}
PREFLIGHT = "The state token is set"
GUARD = "The platform's tree is unchanged"
WHERE = "Where this workflow file lives (informational; nothing reads it)"
IN_INSTANCE = 'git -C "$PLATFORM_INSTANCE_DIR" '
OLD_PUSH_BODY = """if [ -z "$PUSH_TOKEN" ]; then
  echo "::error::main only accepts PRs: set the PUSH_TOKEN secret (docs/runbooks/github-push-token.md)"
  exit 1
fi
git push "https://x-access-token:${PUSH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" "HEAD:${GITHUB_REF_NAME}"
"""
NEW_PUSH_BODY = """if [ "$STATE_TOKEN_REQUIRED" = true ] && [ -z "$STATE_TOKEN" ]; then
  echo "::error::main only accepts PRs: set the PUSH_TOKEN secret (docs/runbooks/github-push-token.md in the platform repository)"
  exit 1
fi
token="${STATE_TOKEN:-$WORKFLOW_TOKEN}"
git -C "$PLATFORM_INSTANCE_DIR" push "https://x-access-token:${token}@github.com/${GITHUB_REPOSITORY}.git" "HEAD:${GITHUB_REF_NAME}"
"""
NEW_PUSH_ENV = {"STATE_TOKEN": "${{ inputs.state_token_required && secrets.PUSH_TOKEN || '' }}",
                "STATE_TOKEN_REQUIRED": "${{ inputs.state_token_required }}", "WORKFLOW_TOKEN": "${{ github.token }}"}


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], env=child_env(), capture_output=True, text=True, check=False)


def old(name, at=BASE):
    r = git("show", f"{at}:.github/workflows/{name}.yml")
    if r.returncode != 0:
        raise AssertionError(f"commit {at} is not in this clone: fetch the full history (git fetch --unshallow) and run again")
    return yaml.safe_load(r.stdout)


def called(name):
    return yaml.safe_load((WF / f"platform-{name}.yml").read_text())


def caller(name):
    return old(name, CALLERS_AT)


def triggers(doc):
    return doc[True]  # PyYAML reads the key `on` as a boolean


def step(job, key):
    """The one step of job whose name, or else whose uses, is key."""
    (found,) = [s for s in job["steps"] if s.get("name", s.get("uses")) == key]
    return found


def run_steps_with(job, text):
    return [s for s in job["steps"] if text in s.get("run", "")]


# ---- the differences; each takes the old job and the new one, and changes the old one in place ----

def two_trees(job, new):
    """The caller's tree is at the workspace root and the platform beneath it: every run step starts in platform/."""
    job["steps"].insert(1, copy.deepcopy(PLATFORM_CHECKOUT))
    job["defaults"] = {"run": {"working-directory": "platform"}}
    job["env"] = {"PLATFORM_INSTANCE_DIR": "../${{ inputs.instance_path }}", **job.get("env", {})}


def platform_actions(job, new):
    """A local action is loaded from the workspace root, where the caller's tree is; the platform's are in platform/."""
    for s in job["steps"]:
        if str(s.get("uses", "")).startswith("./.github/actions/"):
            s["uses"] = "./platform" + s["uses"][1:]


def environment_by_input(job, new):
    """The environment is the caller's to name; the callers here pass the one the old job named (checked in the test)."""
    job["environment"] = "${{ inputs.environment }}"


def preflight(job, new):
    """Pre-flight, before anything changes: a named state token that is empty fails here with the push step's error."""
    job["steps"].insert(2, copy.deepcopy(step(new, PREFLIGHT)))


def state_in_the_instance(job, new):
    """The state files are the caller's: git runs in the instance's repository, not in platform/ where the step starts."""
    for s in job["steps"]:
        if s.get("id") != "stage":
            continue
        for was in ("git add ", "git diff --cached ", "git -c user.name="):
            assert was in s["run"], was
            s["run"] = s["run"].replace(was, IN_INSTANCE + was[len("git "):])


def token_by_name(job, new):
    """The push token is PUSH_TOKEN when the caller requires it, else the workflow token; a required one must still be set."""
    (s,) = run_steps_with(job, "git push ")
    assert s["env"] == {"PUSH_TOKEN": "${{ secrets.PUSH_TOKEN }}"} and s["run"] == OLD_PUSH_BODY, s
    s["env"], s["run"] = copy.deepcopy(NEW_PUSH_ENV), NEW_PUSH_BODY


def guard(job, new):
    """Last step, always: the run fails if it wrote into the platform's tree, printing path names only."""
    job["steps"].append(copy.deepcopy(step(new, GUARD)))


def after_confirm(job, new):
    """No job that reads a secret starts before the confirmation job has passed."""
    job["needs"] = "confirm"


def where_the_workflow_lives(job, new):
    """One informational echo of job.workflow_repository and job.workflow_sha; nothing reads it."""
    job["steps"].insert(2, copy.deepcopy(step(new, WHERE)))


def gh_names_the_caller(job, new):
    """gh would infer the repository from platform/, the platform's checkout; the PRs belong to the caller's."""
    s = step(job, "Pin the newest digests and open the pull request")
    s["env"] = {**s["env"], "GH_REPO": "${{ github.repository }}"}


def tenant_read_token(job, new):
    """A private tenant repository's platform-tenant.yml is read with this optional secret (stage 4 task 5)."""
    s = step(job, "Pin the newest digests and open the pull request")
    s["env"] = {**s["env"], "TENANT_READ_TOKEN": "${{ secrets.TENANT_READ_TOKEN }}"}


def not_in_plan_mode(job, new):
    """Mode plan runs the plan job instead, which holds no token that could change anything outside the droplet's check run."""
    job["if"] = "inputs.mode != 'plan'"


def host_from_inventory(job, new):
    """The edge host's name the droplet's key is recorded under comes from the instance's inventory, not from a literal."""
    s = step(job, "Pin the fresh droplet's host key (trust on first use, recorded in git)")
    assert "ssh-keyscan" in s["run"], s
    s["run"] = step(new, s["name"])["run"]


def ntfy_admin_password(job, new):
    """The ntfy administrator's password secret is NTFY_ADMIN_PASSWORD, the name that carries no person."""
    s = step(job, "Generate and encrypt")
    (old_name,) = [k for k in s["env"] if k.startswith("NTFY_") and k.endswith("_PASSWORD")]
    assert s["env"].pop(old_name) == "${{ secrets.%s }}" % old_name, s
    s["env"]["NTFY_ADMIN_PASSWORD"] = "${{ secrets.NTFY_ADMIN_PASSWORD }}"


def core_files_by_owner(job, new):
    """The core's secrets are platform.sops.yaml and home.sops.yaml, not the old edge.sops.yaml: every step that names the
    files is the called workflow's own (scripts/workflow-push-test.py, scripts/init-secrets-test.py)."""
    names = ["Refuse conflicting inputs", "Refuse to clobber unless asked", "Decryption key (file only, never echoed)",
             "Add the missing generated credentials", "Generate and encrypt", "Commit encrypted file"]
    index = {s.get("name"): i for i, s in enumerate(job["steps"])}
    for n in names:
        job["steps"][index[n]] = step(new, n)


def targets_from_the_instance(job, new):
    """External verify reads each public site, tenant probe and rate limit from the instance (scripts/verify-external.py,
    stage 3 leftover): the steps that named the owner's apps and their targets go, one step runs the script."""
    gone = ["Public routes - /agent proxied, UI public, other agent paths 404, login rate limited",
            "Staging public route - agent proxied, tool catalog private, unknown names refused, login rate limited",
            "commsgun dashboard - public, login limited; old private name not public",
            "happybabytracker - public health and login page; old private name not public"]
    names = [s.get("name") for s in job["steps"]]
    assert all(n in names for n in gone), names
    job["steps"] = [step(new, "Targets") if s.get("name") == "Targets" else s for s in job["steps"] if s.get("name") not in gone]
    job["steps"] += new["steps"][-2:]
    assert new["steps"][-1]["run"].startswith("python3 scripts/verify-external.py "), new["steps"][-1]


STATE_JOB = [two_trees, preflight, platform_actions, environment_by_input, state_in_the_instance, token_by_name, guard]
DELTAS = {
    "deploy": {"deploy": [*STATE_JOB, after_confirm, not_in_plan_mode, host_from_inventory]},
    "init-secrets": {"init": [*STATE_JOB, ntfy_admin_password, core_files_by_owner]},
    "node-admin": {"run": STATE_JOB},
    "verify": {"external": [two_trees, where_the_workflow_lives, targets_from_the_instance],
               "tailnet": [two_trees, platform_actions, environment_by_input]},
    "bump-tenants": {"matrix": [two_trees, platform_actions],
                     "bump": [two_trees, platform_actions, gh_names_the_caller, tenant_read_token, guard]},
}
# Jobs the old workflow did not have.
NEW_JOBS = {"deploy": {"confirm": "the typed confirmation, checked with no environment and no secret (scripts/callers-test.py)",
                       "plan": "mode plan: site.yml in check mode, reported by task name (scripts/callers-test.py, scripts/plan-report-test.py)"}}
# Dispatch inputs the old workflow did not have, and inputs whose form changed.
NEW_INPUTS = {"deploy": {"confirm": "the edge host's name, typed; anything else stops the run before a secret is read"}}
# Optional dispatch inputs the old workflow did not have: the boolean's name and why.
NEW_OPTIONAL_INPUTS = {"check-instance": {"start_images": "the template's images are placeholders (stage 4 task 4)",
                                          "require_rules": "the template has no home peers (stage 4 task 4)"}}
# Dispatch inputs that changed: (what the old one held, what the caller's holds now, why).
PLAN_LINE = " plan = site.yml in check mode over the tailnet; lists the tasks a deploy would change and changes nothing."
CHANGED_INPUTS = {"deploy": {"mode": (
    {"options": ["tailnet", "provision", "bootstrap"]}, {"options": ["tailnet", "plan", "provision", "bootstrap"]},
    "the plan mode is one more option, and one more sentence of the description")}}
# Inputs whose form changed: (the old one's type and options, the caller's now). The owner's user names move to the inventory;
# init-secrets' inputs name the files that replaced edge.sops.yaml.
RETYPED_INPUTS = {"node-admin": {"user": (
    {"type": "choice"},
    {"required": False, "description": "approve-device: the headscale user who owns it (one of headscale_users in the inventory)"})},
                  "init-secrets": {
    "overwrite": ({"type": "boolean"}, {"description": "Replace the instance's existing SOPS files (rotates every generated credential)",
                                        "type": "boolean", "default": False}),
    "fill_missing": ({"type": "boolean"}, {"description": "Add only the generated credentials the existing files lack (for example a new "
                                                          "Gatus heartbeat token); nothing already there changes",
                                           "type": "boolean", "default": False})}}
# What a workflow_call input cannot carry (type: choice, its options, a dispatch default) stays in the caller.
COMMON = {"instance_path", "environment", "state_token_required"}


class Equivalence(unittest.TestCase):
    maxDiff = None

    def test_every_job_equals_the_old_one_plus_the_listed_differences(self):
        for name in NAMES:
            before, after = old(name), called(name)
            self.assertEqual(set(after["jobs"]) - set(before["jobs"]), set(NEW_JOBS.get(name, {})), name)
            self.assertEqual(set(before["jobs"]) - set(after["jobs"]), set(), name)
            self.assertEqual(set(DELTAS[name]), set(before["jobs"]), name)
            for job_name, deltas in DELTAS[name].items():
                job, new = copy.deepcopy(before["jobs"][job_name]), after["jobs"][job_name]
                for delta in deltas:
                    was = copy.deepcopy(job)
                    delta(job, new)
                    self.assertNotEqual(job, was, f"{name}.{job_name}: the listed difference {delta.__name__} changes nothing")
                    self.assertTrue(delta.__doc__, delta.__name__)
                with self.subTest(workflow=name, job=job_name):
                    self.assertEqual([s.get("name", s.get("uses", s.get("run"))) for s in new["steps"]],
                                     [s.get("name", s.get("uses", s.get("run"))) for s in job["steps"]])
                    for want, got in zip(job["steps"], new["steps"]):
                        self.assertEqual(got, want, f"{name}.{job_name}: step {want.get('name', want.get('uses'))!r}")
                    self.assertEqual(new, job)

    def test_the_environment_the_callers_pass_is_the_old_one(self):
        for name in NAMES:
            (job,) = caller(name)["jobs"].values()
            named = {j.get("environment") for j in old(name)["jobs"].values()} - {None}
            with self.subTest(workflow=name):
                self.assertEqual({job["with"].get("environment")} - {None}, named)
                self.assertLessEqual(named, {"production"})

    def test_permissions_are_the_old_ones(self):
        """A called workflow can only narrow what its caller grants: the caller grants the most any old job held."""
        for name in NAMES:
            before, after = old(name), called(name)
            (job,) = caller(name)["jobs"].values()
            union = {}
            for j in before["jobs"].values():
                for scope, level in j.get("permissions", before["permissions"]).items():
                    union[scope] = "write" if "write" in (level, union.get(scope)) else level
            with self.subTest(workflow=name):
                self.assertNotIn("permissions", caller(name))
                self.assertEqual(job["permissions"], union)
                # Job-level permissions are compared with the job; the workflow-level default stays or goes to the caller alone.
                self.assertIn(after.get("permissions"), (None, before["permissions"]))
                if "permissions" not in after:
                    self.assertEqual(union, before["permissions"])

    def test_concurrency_and_run_name_stay_with_the_caller(self):
        """A caller's concurrency group covers the whole run, as the old workflow-level group did; a job's own stays on the job."""
        for name in NAMES:
            before, after, now = old(name), called(name), caller(name)
            with self.subTest(workflow=name):
                for key in ("concurrency", "run-name"):
                    self.assertEqual(now.get(key), before.get(key), key)
                    self.assertNotIn(key, after)

    def test_triggers_are_the_old_ones(self):
        for name in NAMES:
            before, now, after = triggers(old(name)), triggers(caller(name)), triggers(called(name))
            added = NEW_INPUTS.get(name, {})
            with self.subTest(workflow=name):
                self.assertEqual(set(after), {"workflow_call"})
                self.assertEqual(set(now), set(before))
                self.assertEqual(now.get("schedule"), before.get("schedule"))
                was = (before["workflow_dispatch"] or {}).get("inputs", {})
                got = dict((now["workflow_dispatch"] or {}).get("inputs", {}))
                for extra in added:
                    self.assertNotIn(extra, was)
                    self.assertTrue(got.pop(extra)["required"], extra)
                for extra in NEW_OPTIONAL_INPUTS.get(name, {}):
                    self.assertNotIn(extra, was)
                    self.assertEqual(got.pop(extra)["type"], "boolean", extra)
                for key, (before_, now_, reason) in CHANGED_INPUTS.get(name, {}).items():
                    self.assertTrue(reason)
                    self.assertEqual({k: was[key][k] for k in before_}, before_)
                    self.assertEqual({k: got[key][k] for k in now_}, now_)
                    self.assertEqual(got[key]["description"], was[key]["description"] + PLAN_LINE)
                    got[key] = {**got[key], **before_, "description": was[key]["description"]}
                for key, (before_, now_) in RETYPED_INPUTS.get(name, {}).items():
                    self.assertEqual({k: was[key][k] for k in before_}, before_)
                    self.assertEqual(got[key], now_)
                    got[key] = was[key]
                self.assertEqual(got, was)
                # Every dispatch input reaches the called workflow under its own name, and nothing else does but the common ones.
                (job,) = caller(name)["jobs"].values()
                passed = set(job.get("with", {}))
                every = set(was) | set(added) | set(NEW_OPTIONAL_INPUTS.get(name, {}))
                self.assertEqual(passed - COMMON, every)
                for key in every:
                    self.assertEqual(job["with"][key], "${{ inputs.%s }}" % key)
                self.assertEqual(set(after["workflow_call"]["inputs"]) - COMMON, every)
                self.assertNotIn("secrets", after["workflow_call"])

    def test_inputs_the_called_workflow_declares_keep_their_type(self):
        """A choice becomes a string (workflow_call has no choice); a boolean stays one; the default stays in the caller."""
        for name in NAMES:
            was = (triggers(old(name))["workflow_dispatch"] or {}).get("inputs", {})
            declared = triggers(called(name))["workflow_call"]["inputs"]
            for key, spec in was.items():
                with self.subTest(workflow=name, input=key):
                    kind = spec.get("type", "string")
                    self.assertEqual(declared[key]["type"], "string" if kind == "choice" else kind)


if __name__ == "__main__":
    unittest.main()
