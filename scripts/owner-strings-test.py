#!/usr/bin/env python3
"""Fails when a tracked platform file matches a pattern of <instance>/owner-strings.txt (one regular expression a line, any
case). Not searched: instance/, LICENSE (its holder is the owner), the home side (code and its runbooks) and scripts/owner-instance-test.py. Names
file and line, never the match. An instance with no such file skips: scripts/check-instance.sh runs it on the owner's."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import instance
import tenant_test_vars
from child_env import child_env, isolate

isolate()  # in-process production code starts its children under the allow-list

tenant_test_vars.require_example()

ROOT = Path(__file__).resolve().parent.parent
HOME_SIDE = (
    "roles/db_host/", "roles/app_host/", "playbooks/db.yml", "playbooks/app.yml", "tools/", "templates/app-deploy/",
    "docs/runbooks/db-host.md", "docs/runbooks/home-side.md", "docs/runbooks/deploy-compose-app.md", "docs/runbooks/proxmox-setup.md",
)
EXCLUDED = ("instance/", "LICENSE", "scripts/owner-instance-test.py", *HOME_SIDE)


def patterns(owner_file: Path) -> list[re.Pattern]:
    return [re.compile(line, re.I) for line in owner_file.read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]


def tracked(root: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True, env=child_env()).stdout
    return [f for f in out.decode().split("\0") if f and not f.startswith(EXCLUDED)]


def hits(root: Path, owner_file: Path) -> list[str]:
    pats, found = patterns(owner_file), []
    for f in tracked(root):
        try:
            lines = (root / f).read_text().splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        found += [f"{f}:{n}" for n, line in enumerate(lines, 1) if any(p.search(line) for p in pats)]
    return found


class Platform(unittest.TestCase):
    def test_no_owner_string_outside_the_instance_and_the_home_side(self):
        owner_file = instance.instance_dir() / "owner-strings.txt"
        if not owner_file.is_file():
            self.skipTest(f"{owner_file.name} does not exist in the instance")
        self.assertEqual(hits(ROOT, owner_file), [])


class Search(unittest.TestCase):
    def tree(self, files: dict[str, str]) -> tuple[Path, Path]:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, True))
        for name, text in files.items():
            (tmp / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp / name).write_text(text)
        subprocess.run(["git", "-C", str(tmp), "init", "-q"], check=True, env=child_env())
        subprocess.run(["git", "-C", str(tmp), "add", "-A"], check=True, env=child_env())
        (tmp / "o.txt").write_text("# c\n\nhost-[0-9]+\n")
        return tmp, tmp / "o.txt"

    def test_a_match_is_named_by_file_and_line_in_any_case(self):
        root, o = self.tree({"a/x.yml": "ok\nHOST-12\n"})
        self.assertEqual(hits(root, o), ["a/x.yml:2"])

    def test_the_instance_and_home_side_are_not_searched(self):
        root, o = self.tree({p: "host-1\n" for p in ("instance/a.yml", "instance/a.md", "LICENSE", "roles/db_host/a.yml", "tools/a.py", "playbooks/db.yml", "docs/runbooks/db-host.md")})
        self.assertEqual(hits(root, o), [])

    def test_markdown_is_searched(self):
        root, o = self.tree({"docs/a.md": "host-1\n", "README.md": "ok\nhost-2\n"})
        self.assertEqual(sorted(hits(root, o)), ["README.md:2", "docs/a.md:1"])

    def test_a_binary_file_is_skipped(self):
        root, o = self.tree({"a.bin": "x"})
        (root / "b.bin").write_bytes(b"\xff\xfehost-1")
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=child_env())
        self.assertEqual(hits(root, o), [])


if __name__ == "__main__":
    unittest.main()
