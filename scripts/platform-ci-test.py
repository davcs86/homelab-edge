#!/usr/bin/env python3
"""The platform's CI (scripts/export/platform-ci.yml) is the owner's ci.yml minus the home side and the owner's instance:
every job and step in it is one of ci.yml's, unchanged but for the listed differences."""
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from child_env import isolate  # noqa: E402

isolate()
OWNER = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
PLATFORM = yaml.safe_load((ROOT / "scripts/export/platform-ci.yml").read_text())["jobs"]
LEFT_OUT_JOBS = {"platform-home-on", "instance"}  # the home example, and the owner's instance
CHANGED_STEPS = {  # step name -> why its text differs
    "shellcheck": "no app-deploy template",
    "No plaintext secrets in the instance's secrets; no age identity but the example's test key, used nowhere else": "no home example",
    "History scan and platform export, on throwaway trees": "the export tool stays with the owner",
}


def key(step):
    return step.get("name") or yaml.safe_dump(step, sort_keys=True)


class PlatformCi(unittest.TestCase):
    def test_the_jobs_are_the_owners_less_the_left_out(self):
        self.assertEqual(set(OWNER) - set(PLATFORM), LEFT_OUT_JOBS)
        self.assertEqual(set(PLATFORM) - set(OWNER), set())

    def test_every_step_is_the_owners_unless_listed(self):
        for job, body in PLATFORM.items():
            if job == "ci-gate":
                continue
            owner = {key(s): s for s in OWNER[job]["steps"]}
            for step in body["steps"]:
                with self.subTest(job=job, step=key(step)[:60]):
                    if step.get("uses", "").startswith("actions/checkout"):
                        self.assertIn("actions/checkout", " ".join(s.get("uses", "") for s in OWNER[job]["steps"]))
                    elif key(step) in CHANGED_STEPS:
                        self.assertIn(key(step), owner)
                    else:
                        self.assertEqual(step, owner.get(key(step)))

    def test_the_gate_waits_for_every_job(self):
        self.assertEqual(set(PLATFORM["ci-gate"]["needs"]), set(PLATFORM) - {"ci-gate"})

    def test_a_job_the_platform_keeps_has_the_same_environment(self):
        for job in PLATFORM:
            if job != "ci-gate":
                self.assertEqual(PLATFORM[job].get("env"), OWNER[job].get("env"), job)


if __name__ == "__main__":
    unittest.main()
