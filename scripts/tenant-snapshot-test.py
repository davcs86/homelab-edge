#!/usr/bin/env python3
"""Offline tests of scripts/tenant-snapshot.py: the dotenv parser, the Caddy per-host view, renames, the diff, and the
tenant files it takes from roles/tenant."""
import importlib.util
import sys
import unittest
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_model  # noqa: E402
from child_env import isolate  # noqa: E402

isolate()  # in-process production code starts its children under the allow-list


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


snap = _load("tenant_snapshot", "scripts/tenant-snapshot.py")
mt = _load("tenant_manifest_test", "scripts/tenant-manifest-test.py")


class Dotenv(unittest.TestCase):
    def test_single_quoted_values_are_verbatim(self):
        text = "A='x y # not a comment'\nB='{\"k\":\"$v\"}'\nC=''\nD='a\\'b'\n"
        self.assertEqual(snap.parse_dotenv(text), {"A": "x y # not a comment", "B": '{"k":"$v"}', "C": "", "D": "a\\'b"})

    def test_unquoted_values(self):
        text = "# comment\n\nexport A=plain\nB = spaced  \nC=value # trailing comment\nD=\nE=a=b\r\n"
        self.assertEqual(snap.parse_dotenv(text), {"A": "plain", "B": "spaced", "C": "value", "D": "", "E": "a=b"})

    def test_refusals(self):
        for text, message in (("A=\"x\"\n", "double-quoted"), ("A=$HOME\n", r"\$ would be expanded"),
                              ("A='open\n", "unterminated"), ("not a line\n", "not an env line")):
            with self.subTest(text), self.assertRaisesRegex(ValueError, message):
                snap.parse_dotenv(text)


CADDYFILE = """\
(guard) {
\t@denied remote_ip {args[0]}
\trespond @denied 403
}

*.public.example.com {
\t@one host one.public.example.com
\t@two host two.public.example.com two-alias.public.example.com
\timport guard 192.0.2.1
\thandle @one {
\t\t# a comment is dropped
\t\treverse_proxy 127.0.0.1:9001
\t}
\thandle @two {
\t\trate_limit {
\t\t\tzone two_login {
\t\t\t\tevents 5
\t\t\t}
\t\t}
\t\treverse_proxy 127.0.0.1:9002
\t}
\thandle {
\t\trespond 404
\t}
}
"""


class CaddyView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = jinja2.Environment(loader=jinja2.DictLoader({"Caddyfile.j2": CADDYFILE}))
        cls.view = snap.capture_caddy({}, text)

    def test_one_view_per_host_and_site_address(self):
        self.assertEqual(sorted(self.view), ["*.public.example.com", "one.public.example.com", "two-alias.public.example.com",
                                             "two.public.example.com"])

    def test_a_host_sees_its_own_handle_and_the_shared_directives_only(self):
        one = self.view["one.public.example.com"]["body"]
        self.assertIn("reverse_proxy 127.0.0.1:9001", one)
        self.assertNotIn("9002", one)
        self.assertIn("remote_ip 192.0.2.1", one)  # the snippet is expanded with its argument
        self.assertIn("respond 404", one)
        self.assertNotIn("comment", one)
        self.assertEqual(self.view["two.public.example.com"], self.view["two-alias.public.example.com"])
        site = self.view["*.public.example.com"]["body"]
        self.assertNotIn("9001", site)
        self.assertNotIn("9002", site)

    def test_matcher_and_zone_names_become_placeholders(self):
        two = self.view["two.public.example.com"]
        self.assertEqual(two["names"], ["two_login", "two", "denied"])  # zones are numbered first, then matchers
        self.assertIn("handle @m1 {", two["body"])
        self.assertIn("zone z1 {", two["body"])
        self.assertNotIn("two_login", two["body"])


class Renames(unittest.TestCase):
    SNAP = {"env": {"old/api": {"A": "1"}}, "caddy": {"h": {"body": "b", "names": ["old_login", "x"]}},
            "oidc_clients": {"old": {"lifespan": {"name": "old", "access_token": "5m"}}}, "sso_groups": {"lldap": []}}

    def test_keys_and_names_are_renamed_in_a_copy(self):
        got = snap.apply_renames(self.SNAP, {"env": {"old/api": "new/api"}, "caddy": {"old_login": "new_login"},
                                             "oidc_clients": {"old": "new"}})
        self.assertEqual(got["env"], {"new/api": {"A": "1"}})
        self.assertEqual(got["caddy"]["h"]["names"], ["new_login", "x"])
        self.assertEqual(got["oidc_clients"], {"new": {"lifespan": {"name": "new", "access_token": "5m"}}})
        self.assertIn("old/api", self.SNAP["env"])

    def test_an_unknown_section_is_refused(self):
        for section in ("nope", "private_names"):
            with self.subTest(section), self.assertRaisesRegex(ValueError, section):
                snap.apply_renames({"private_names": []}, {section: {"a": "b"}})


class Differences(unittest.TestCase):
    def test_added_removed_and_changed(self):
        before = {"gatus": {"a": {"url": "x"}, "b": {}}, "private_names": ["p"]}
        after = {"gatus": {"a": {"url": "y"}, "c": {}}, "private_names": ["p", "q"]}
        self.assertEqual(list(snap.differences(before, after, "")), [
            'gatus.a.url: "x" -> "y"', "gatus.b: removed", "gatus.c: added", 'private_names: ["p"] -> ["p", "q"]'])

    def test_env_json_values_compare_as_parsed_json(self):
        before = {"env": {"t/api": {"C": '{"a":1,"b":[2]}', "S": "x"}}}
        same = {"env": {"t/api": {"C": '{"b": [2], "a": 1}', "S": "x"}}}
        self.assertEqual(list(snap.differences(before, same, "")), [])
        changed = {"env": {"t/api": {"C": '{"a":2,"b":[2]}', "S": '"x"'}}}
        self.assertEqual(len(list(snap.differences(before, changed, ""))), 2)

    def test_json_outside_env_compares_as_text(self):
        self.assertEqual(len(list(snap.differences({"gatus": {"a": '{"x":1}'}}, {"gatus": {"a": '{"x": 1}'}}, ""))), 1)


class TenantFiles(unittest.TestCase):
    """The snapshot reads a tenant's env and compose settings from what roles/tenant renders."""

    @classmethod
    def setUpClass(cls):
        cls.model = tenant_model.build(mt.VARS, mt.FIXTURES)
        text, _ = snap.environments({})
        ctx = {"authelia_public_hostname": mt.PLATFORM["authelia_public_hostname"], "ansible_managed": "test"}
        cls.files = {t["name"]: snap.tenant_files(text, ctx, t, tenant_model.render(t, mt.SECRETS, mt.PLATFORM))
                     for t in cls.model["tenants"]}

    def test_env_files_parse_back_to_the_rendered_values(self):
        for t in self.model["tenants"]:
            env = tenant_model.render(t, mt.SECRETS, mt.PLATFORM)["env"]
            for s in t["services"]:
                self.assertEqual(snap.parse_dotenv(self.files[t["name"]][f"{s['name']}.env"]), env[s["name"]], s["name"])

    def test_compose_section(self):
        got = snap.capture_compose(self.files)
        self.assertEqual(got["ok/ui"], {
            "image": mt.VARS["ok_ui_image"], "ports": ["127.0.0.1:9312:9212"], "mem_limit": "192m", "stop_grace_period": None,
            "depends_on": ["ok-api"], "extra_hosts": ["auth.public.example.com:host-gateway"], "profiles": [], "volumes": []})
        self.assertEqual(got["ok/api"]["volumes"], ["edge_ok-data:/data"])
        self.assertEqual(got["ok-files/api"]["volumes"], ["ok-files_data:/data"])  # the secret-file binds are left out
        self.assertEqual(got["ok-files/admin"]["profiles"], ["admin"])
        self.assertEqual(sorted(got), ["ok-files/admin", "ok-files/api", "ok-mcp/app", "ok/api", "ok/ui"])
        self.assertTrue(all(isinstance(yaml.safe_load(f["compose.yml"]), dict) for f in self.files.values()))


if __name__ == "__main__":
    unittest.main()
