#!/usr/bin/env python3
"""Checks the workflows as callers and called: where the composite actions find their repository."""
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


if __name__ == "__main__":
    unittest.main()
