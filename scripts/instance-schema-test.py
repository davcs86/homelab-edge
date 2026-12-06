#!/usr/bin/env python3
"""schemas/instance.schema.json on the example and on copies of it: a missing value or one of the wrong type is named by key, a
value is never printed."""
import json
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

SCHEMA = json.loads((ROOT / "schemas/instance.schema.json").read_text())


class InstanceSchema(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        self.inst = tmp / "instance"
        shutil.copytree(tenant_test_vars.EXAMPLE, self.inst)
        self.main = instance.vars_dir(self.inst) / "main.yml"

    def check(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/instance_schema.py")], capture_output=True, text=True,
                           env=child_env({"PLATFORM_INSTANCE_DIR": str(self.inst)}), timeout=120, cwd=ROOT)
        return r.returncode, r.stdout + r.stderr

    def edit(self, change):
        doc = yaml.safe_load(self.main.read_text())
        change(doc)
        self.main.write_text(yaml.safe_dump(doc, sort_keys=False))

    def test_the_schema_is_a_valid_draft_2020_12_document(self):
        from jsonschema import Draft202012Validator
        Draft202012Validator.check_schema(SCHEMA)

    def test_the_example_sets_every_required_value(self):
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(set(SCHEMA["required"]), set(yaml.safe_load(self.main.read_text())))

    def test_a_missing_value_is_named(self):
        self.edit(lambda d: d.pop("do_region"))
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("do_region", out)

    def test_a_wrong_type_is_named_and_its_value_never_printed(self):
        self.edit(lambda d: d.update(gatus_port="NOT-A-PORT-CANARY"))
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("gatus_port: wrong type", out)
        self.assertNotIn("NOT-A-PORT-CANARY", out)


if __name__ == "__main__":
    unittest.main()
