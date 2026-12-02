#!/usr/bin/env python3
"""Validates and builds the fixture tenants with scripts/tenant_model.py: schema, forbidden fields, names, subnets,
ports, references, and the env values render() writes; then the real registry's tenants and what each must keep."""
import copy
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_keys  # noqa: E402
import tenant_model  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "tenant-fixtures"
PLATFORM = {
    "gatus_port": 8081, "authelia_port": 9091, "lldap_ui_port": 17170,
    "public_zone": "public.example.com",
    "private_zone": "private.example.com",
    "authelia_public_hostname": "auth.public.example.com",
    "ratelimit": {"login": {"events": 5, "window": "1m"}, "login_hourly": {"events": 30, "window": "1h"},
                  "mcp": {"events": 120, "window": "1m"}, "general": {"events": 3000, "window": "1m"}},
}
VARS = {**PLATFORM, **yaml.safe_load((FIXTURES / "registry.yml").read_text())}
M = None  # built in FixtureModel.setUpClass, so a build failure fails tests, not the import
PEM = "-----BEGIN X-----\nAAAA\n-----END X-----\n"
SECRETS = {
    "ok_admin_login": "owner.name", "ok_internal_api_token": "t" * 40, "authelia_client_secret_ok": "c" * 40,
    "ok_files_app_key_a": "key-a", "ok_files_senders": {"a": {"senders": ["A <a@example.com>", "it's \\ me"]}},
    **{f"ok_files_smtp_tls_{n}_{k}": PEM for n in ("ca", "server") for k in ("crt", "key")},
}


def tenant(name):
    return next(t for t in M["tenants"] if t["name"] == name)


def route(t, name):
    return next(r for r in M["routes"] if r["tenant"] == t and r["name"] == name)


def build_with(tenant_name="ok", service_extra=None, manifest_edit=None, registry_edit=None):
    """Builds from a temporary copy of the fixtures after editing one manifest and/or the registry."""
    d = Path(tempfile.mkdtemp())
    try:
        shutil.copytree(FIXTURES, d, dirs_exist_ok=True)
        path = d / tenant_name / "manifest.yml"
        manifest = yaml.safe_load(path.read_text())
        if service_extra:
            next(iter(manifest["services"].values())).update(service_extra)
        if manifest_edit:
            manifest_edit(manifest)
        path.write_text(yaml.safe_dump(manifest))
        v = copy.deepcopy(VARS)
        if registry_edit:
            registry_edit(v)
        return tenant_model.build(v, d)
    finally:
        shutil.rmtree(d)


def render_with(name="ok", **overrides):
    return tenant_model.render(tenant(name), {**SECRETS, **overrides}, VARS)


class FixtureModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global M
        M = tenant_model.build(VARS, FIXTURES)


class Model(FixtureModel):
    def test_builds_the_fixture_model(self):
        m = tenant_model.build(VARS, FIXTURES)
        self.assertEqual([t["name"] for t in m["tenants"]], ["ok", "ok-mcp", "ok-files"])
        self.assertEqual(m["tenants"][0]["services"][0]["name"], "ok-api")
        self.assertEqual(m["tenants"][0]["ip_range"], "172.16.201.0/29")

    def test_ports_images_and_volumes(self):
        ui = tenant("ok")["services"][1]
        self.assertEqual(ui["ports"], [{"host_port": 9312, "container_port": 9212}])
        self.assertEqual(ui["image"], VARS["ok_ui_image"])
        self.assertEqual(ui["depends_on"], ["ok-api"])
        self.assertEqual(tenant("ok")["volumes"], [{"key": "data", "name": "edge_ok-data", "external": True}])
        self.assertEqual(tenant("ok-mcp")["volumes"], [{"key": "data", "name": "ok-mcp_data", "external": False}])
        self.assertEqual(M["backups"], [{"tenant": "ok", "volume": "edge_ok-data", "file": "ok.db", "uid": 10001},
                                        {"tenant": "ok-files", "volume": "ok-files_data", "file": "ok-files.db", "uid": 10001}])

    def test_zone_names_carry_the_tenant(self):  # EDGE-12
        self.assertEqual([z["zone"] for z in route("ok", "ui")["rate_limits"]], ["ok_login", "ok_login_hourly"])
        self.assertEqual(route("ok-mcp", "mcp")["rate_limits"], [{"zone": "ok-mcp_mcp", "like": "mcp", "methods": [], "paths": []}])

    def test_routes(self):
        r = route("ok-mcp", "mcp")
        self.assertEqual((r["hostname"], r["kind"], r["path"], r["body_limit"], r["flush"], r["staging_vm"]),
                         ("ok-mcp.public.example.com", "mcp", "/mcp", "1MB", True, "deny"))
        self.assertEqual(route("ok-mcp", "ingest")["staging_vm"], "allow")
        self.assertTrue(route("ok", "ui")["strip_sso_cookie"])
        self.assertEqual(M["private_names"], ["hooks.private.example.com", "files.private.example.com"])

    def test_probe_and_client_names(self):
        self.assertIn("ok-ui-public", {p["name"] for p in M["probes"]})
        self.assertEqual({c["id"] for c in M["oidc_clients"]}, {"ok", "ok-mcp-claude"})

    def test_probes(self):
        p = {x["name"]: x for x in M["probes"]}
        self.assertEqual(p["ok-ui-public"], {"name": "ok-ui-public", "group": "public", "kind": "http", "method": "GET",
                                             "url": "https://ok.public.example.com/healthz", "interval": "1m",
                                             "status": 200, "certificate_hours": 336})
        self.assertEqual((p["ok-mcp-portal-requires-auth"]["method"], p["ok-mcp-portal-requires-auth"]["status"]), ("POST", 401))
        self.assertEqual(p["ok-mcp-ingest-private"]["group"], "edge")
        self.assertEqual(p["ok-files-smtp"], {"name": "ok-files-smtp", "group": "edge", "kind": "starttls", "method": None,
                                              "url": "starttls://172.16.201.58:9203", "interval": "1m", "status": None,
                                              "certificate_hours": 720})

    def test_oidc_clients_groups_and_lifespans(self):
        c = {x["id"]: x for x in M["oidc_clients"]}
        self.assertEqual(c["ok"], {"id": "ok", "kind": "web", "group": "ok", "redirect_uri": "https://ok.public.example.com/auth/callback",
                                   "key": "authelia_client_secret_ok_pbkdf2"})
        self.assertEqual(c["ok-mcp-claude"], {"id": "ok-mcp-claude", "kind": "mcp", "group": "ok-mcp",
                                              "audience": "https://ok-mcp.public.example.com/mcp",
                                              "scopes": ["ok-mcp", "offline_access"], "lifespan": "ok-mcp-claude"})
        self.assertEqual(M["sso_groups"], ["ok", "ok-mcp"])
        self.assertEqual(M["lifespans"], {"ok-mcp-claude": {"access_token": "5m"}})

    def test_secret_key_defaults_and_overrides(self):
        self.assertEqual(tenant("ok")["secret_keys"]["internal_api_token"], "ok_internal_api_token")
        self.assertEqual(tenant("ok")["secret_keys"]["admin_username"], "ok_admin_login")
        self.assertEqual(tenant("ok-files")["secret_keys"]["smtp_tls.server_key"], "ok_files_smtp_tls_server_key")
        self.assertEqual(M["owner_secrets"], ["ok_admin_login", "ok_files_senders"])
        self.assertEqual(M["oidc_pairs"], ["authelia_client_secret_ok"])
        self.assertIn({"key": "ok_files_smtp_tls", "kind": "tls_set", "params": {"server_name": "smtp.ok-files.invalid"}},
                      M["generated_secrets"])
        self.assertIn({"key": "ok_internal_api_token", "kind": "token", "params": {"length": 48}}, M["generated_secrets"])
        keys = tenant_model.secret_keys(FIXTURES, VARS)
        for k in ("ok_internal_api_token", "ok_admin_login", "authelia_client_secret_ok", "authelia_client_secret_ok_pbkdf2",
                  "ok_files_smtp_tls_ca_key", "ok_files_senders"):
            self.assertIn(k, keys)
        self.assertNotIn("ok_admin_username", keys)

    def test_links(self):
        self.assertEqual(M["links"], [{"name": "core-smtp", "network": "edge_core-smtp", "subnet": "172.16.201.48/28",
                                       "ip_range": "172.16.201.48/29", "core_service": "authelia", "tenant": "ok-files",
                                       "service": "ok-files-api", "address": "172.16.201.58"}])
        api = tenant("ok-files")["services"][0]
        self.assertEqual(api["links"], [{"name": "core-smtp", "network": "edge_core-smtp", "address": "172.16.201.58"}])
        self.assertEqual(api["addresses"], {"default": "172.16.201.42", "smtp": "172.16.201.58"})
        self.assertEqual(api["gw_priority"], 1)
        self.assertIsNone(tenant("ok")["services"][0]["gw_priority"])

    def test_files_and_profile(self):
        api, admin = tenant("ok-files")["services"]
        self.assertEqual(api["files"][0], {"path": "/smtp-tls/server.crt", "source": "files/api/server.crt",
                                           "secret": "smtp_tls.server_crt", "uid": 10001, "mode": "0444"})
        self.assertEqual((admin["name"], admin["profile"], admin["ports"]), ("ok-files-admin", "admin", []))

    def test_retire_networks(self):
        self.assertEqual(tenant("ok")["retire_networks"], [])
        m = build_with(registry_edit=lambda v: v["edge_tenants"][0].update(retire_networks=["edge_ok", "edge_ok.old"]))
        self.assertEqual(m["tenants"][0]["retire_networks"], ["edge_ok", "edge_ok.old"])
        for bad in (["-x"], ["a b"], ["edge_ok", "edge_ok"]):
            with self.subTest(bad), self.assertRaisesRegex(tenant_model.TenantError, "retire_networks"):
                build_with(registry_edit=lambda v, bad=bad: v["edge_tenants"][0].update(retire_networks=bad))

    def test_retire_paths(self):
        self.assertEqual(tenant("ok")["retire_paths"], [])
        m = build_with(registry_edit=lambda v: v["edge_tenants"][0].update(retire_paths=["ok", "old/ok.env", "ok-data.d"]))
        self.assertEqual(m["tenants"][0]["retire_paths"], ["ok", "old/ok.env", "ok-data.d"])
        for bad in ("", "/opt/edge/ok", "/ok", "../ok", "ok/../authelia", "./ok", "ok/.", "ok/", "ok//x", "a b",
                    "tenants", "tenants/ok", "tenants/ok/ok-api.env", "compose.yml", "authelia", "authelia/config/certs",
                    "authelia/db", "commsgun/smtp-tls", "headscale"):
            with self.subTest(bad), self.assertRaisesRegex(tenant_model.TenantError, "^(ok|registry): .*retire_paths"):  # model or schema
                build_with(registry_edit=lambda v, bad=bad: v["edge_tenants"][0].update(retire_paths=[bad]))
        with self.assertRaisesRegex(tenant_model.TenantError, "retire_paths"):
            build_with(registry_edit=lambda v: v["edge_tenants"][0].update(retire_paths=["ok", "ok"]))

    def test_the_paths_a_tenant_may_never_retire_are_the_cores(self):
        """One list, the stack role's "Stack directories" under edge_root, plus the core compose file and the tenants' tree."""
        tasks = yaml.safe_load((ROOT / "roles/stack/tasks/main.yml").read_text())
        dirs = next(t for t in tasks if t.get("name") == "Stack directories")["loop"]
        core = {d["path"].removeprefix("{{ edge_root }}/") for d in dirs if d["path"].startswith("{{ edge_root }}/")}
        forbidden = tenant_model.retire_forbidden()
        self.assertEqual(set(forbidden), core | {"compose.yml", "tenants"})
        self.assertEqual(M["retire_forbidden"], list(forbidden))  # the role checks resolved paths against this same list
        self.assertLessEqual({"headscale", "caddy", "authelia", "lldap"}, set(forbidden))
        self.assertFalse([p for p in forbidden if p.startswith("/") or ".." in p.split("/")])  # none reaches outside edge_root
        for path in forbidden:
            with self.subTest(path), self.assertRaisesRegex(tenant_model.TenantError, f"^ok: retire_paths: {re.escape(path)} is "):
                build_with(registry_edit=lambda v, path=path: v["edge_tenants"][0].update(retire_paths=[path]))

    def test_the_tenant_name_pattern_is_the_schemas(self):  # the retire tasks check departed directory names with it
        schema = json.loads((ROOT / "schemas/tenant-registry.schema.json").read_text())["$defs"]["tenant_name"]["pattern"]
        self.assertEqual(tenant_model.TENANT_NAME_PATTERN, schema)
        self.assertEqual(M["tenant_name_pattern"], tenant_model.python_pattern(schema))
        for name, ok in (("ok", True), ("ok-mcp", True), ("ok\n", False), ("OK", False), ("ok.bak", False), ("ok-", False)):
            with self.subTest(repr(name)):  # Ansible's `match` test is re.match
                self.assertEqual(re.match(M["tenant_name_pattern"], name) is not None, ok)

    def test_python_pattern_ends_at_the_string_end_as_ecma_262_does(self):
        for pattern, text, ok in (("^a$", "a", True), ("^a$", "a\n", False), ("^a\\$$", "a$", True), ("^[$]a$", "$a", True),
                                  ("^[a$]+$", "a$a", True), ("^[a$]+$", "a$a\n", False), ("a", "xa\n", True)):
            with self.subTest((pattern, text)):
                self.assertEqual(re.search(tenant_model.python_pattern(pattern), text) is not None, ok)


class Refusals(unittest.TestCase):
    def test_a_trailing_newline_never_satisfies_a_pattern(self):
        """The schemas' patterns are ECMA-262, where `$` is the string's end; Python's `$` also matches before a final LF."""
        def registry_name(v):
            v["edge_tenants"][0]["name"] = "ok\n"
        cases = [("registry name", {"registry_edit": registry_name}, r"^registry: .*does not match"),
                 ("manifest service key", {"manifest_edit": lambda m: m["services"].update({"api\n": m["services"].pop("api")})},
                  r"does not match"),
                 ("route label", {"registry_edit": lambda v: v["edge_tenants"][0]["routes"]["ui"].update(label="ok\n")},
                  r"^registry: .*does not match"),
                 ("setting pattern", {"manifest_edit": lambda m: m["settings"].update(mode={"type": "string", "pattern": "^[a-z]+$"}),
                                      "registry_edit": lambda v: v["edge_tenants"][0]["settings"].update(mode="oidc\n")},
                  r"^ok: setting mode does not match its pattern")]
        for label, edits, message in cases:
            with self.subTest(label), self.assertRaisesRegex(tenant_model.TenantError, message):
                build_with(**edits)

    def test_forbidden_fields_are_refused(self):
        for field, value in (("ports", ["9999:9999"]), ("privileged", True), ("cap_add", ["NET_ADMIN"]), ("network_mode", "host"),
                             ("devices", ["/dev/sda"]), ("pid", "host"), ("ipc", "host")):
            with self.subTest(field), self.assertRaisesRegex(tenant_model.TenantError, field):
                build_with(service_extra={field: value})
        with self.assertRaisesRegex(tenant_model.TenantError, "user"):
            build_with(service_extra={"user": "0:0"})

    def test_overlapping_subnets_and_duplicate_ports_are_refused(self):
        def overlap(v):
            v["edge_tenants"][1]["subnet"] = "172.16.201.0/28"
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-mcp: .*overlaps.* ok\b"):
            build_with(registry_edit=overlap)

        def link_overlap(v):
            v["edge_links"][0]["subnet"] = "172.16.201.32/28"
            v["edge_links"][0]["address"] = "172.16.201.42"
        with self.assertRaisesRegex(tenant_model.TenantError, "core-smtp.*overlaps.*ok-files"):
            build_with(registry_edit=link_overlap)

        def port(v):
            v["edge_tenants"][2]["routes"]["enqueue"]["host_port"] = 9312
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-files: host port 9312 .* ok\b"):
            build_with(registry_edit=port)

    def test_a_host_port_the_core_binds_is_refused(self):
        for port, owner in ((8080, "headscale"), (9090, "headscale"), (2586, "ntfy"), (2019, "caddy"), (8081, "gatus_port"),
                            (9091, "authelia_port"), (17170, "lldap_ui_port")):
            def edit(v, port=port):
                v["edge_tenants"][2]["routes"]["enqueue"]["host_port"] = port
            with self.subTest(port), self.assertRaisesRegex(tenant_model.TenantError,
                                                            rf"^ok-files: host port {port} is bound by the core \({owner}"):
                build_with(registry_edit=edit)
        with self.assertRaisesRegex(tenant_model.TenantError, r"^registry: .*lldap_ui_port"):
            build_with(registry_edit=lambda v: v.pop("lldap_ui_port"))

    def test_the_core_port_list_covers_what_the_core_compose_file_publishes(self):
        text = (ROOT / "roles/stack/templates/compose.yml.j2").read_text()
        literals = {int(p) for p in re.findall(r'"127\.0\.0\.1:(\d+):', text)}
        self.assertEqual(literals, {8080, 9090, 2586})
        self.assertLessEqual(literals | {2019}, set(tenant_model.CORE_HOST_PORTS))
        by_var = set(re.findall(r'"127\.0\.0\.1:\{\{ (\w+) \}\}:', text))
        hand_wired = {v for v in by_var if v.startswith("commsgun_")}  # freed as each migrates
        self.assertLessEqual(by_var - hand_wired, set(tenant_model.CORE_PORT_VARS))
        self.assertNotIn("app_ui_port", tenant_model.CORE_PORT_VARS)  # upstreams on other machines
        self.assertNotIn("app_agent_port", tenant_model.CORE_PORT_VARS)

    def test_only_a_core_service_that_can_join_a_link_is_bound(self):
        def other(v):
            v["edge_links"][0]["core_service"] = "lldap"
        with self.assertRaisesRegex(tenant_model.TenantError, r"^link core-smtp: core service lldap cannot join a link"):
            build_with(registry_edit=other)

    def test_subnet_outside_the_range_is_refused(self):
        def outside(v):
            v["edge_tenants"][0]["subnet"] = "172.17.0.0/28"
        with self.assertRaisesRegex(tenant_model.TenantError, r"172\.16\.200\.0/22"):
            build_with(registry_edit=outside)

        def wide(v):
            v["edge_tenants"][0]["subnet"] = "172.16.201.0/27"
        with self.assertRaisesRegex(tenant_model.TenantError, "/28"):
            build_with(registry_edit=wide)

    def test_unknown_and_foreign_references_are_refused(self):
        for ref in ("${secret.nope}", "${route.nope.origin}", "${tenant.other.secret}", "${route.mcp.origin}",
                    "${service.nope.host}", "${oidc.claude.id}", "${setting.nope}"):
            def edit(m, ref=ref):
                m["services"]["api"]["env"]["X"] = f"pre-{ref}"
            with self.subTest(ref), self.assertRaisesRegex(tenant_model.TenantError, r"^ok: .*" + ref.replace("$", r"\$").replace(".", r"\.")):
                build_with(manifest_edit=edit)

    def test_fixed_address_must_be_in_the_upper_half(self):
        def low(m):
            m["services"]["api"]["addresses"]["default"] = "172.16.201.34"
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-files: .*172\.16\.201\.34.*upper half"):
            build_with("ok-files", manifest_edit=low)

        def link_low(v):
            v["edge_links"][0]["address"] = "172.16.201.50"
        with self.assertRaisesRegex(tenant_model.TenantError, r"172\.16\.201\.50.*upper half"):
            build_with(registry_edit=link_low)

    def test_rate_limit_zones_are_unique_across_the_model(self):  # EDGE-12
        def second_route(m):
            m["routes"]["api"] = {"service": "api", "port": 9210, "rate_limits": [{"name": "login"}]}
            m["routes"]["ui"]["rate_limits"].append({"name": "login"})

        def registry(v):
            v["edge_tenants"][0]["routes"]["api"] = {"zone": "public", "label": "ok-api", "host_port": 9313}
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok: .*zone ok_login .* ok\b"):
            build_with(manifest_edit=lambda m: m["routes"]["ui"]["rate_limits"].append({"name": "login"}))
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok: .*zone ok_login .* ok\b"):
            build_with(manifest_edit=second_route, registry_edit=registry)

    def test_the_general_zone_is_per_tenant_or_per_route(self):  # EDGE-12
        self.assertEqual({(r["tenant"], r["name"]): r["general_zone"] for r in M["routes"]},
                         {("ok", "ui"): "ok_general", ("ok-mcp", "mcp"): None, ("ok-mcp", "ingest"): None, ("ok-files", "enqueue"): None})

        def api(m):
            m["routes"]["api"] = {"service": "api", "port": 9210}

        def registry(v):
            v["edge_tenants"][0]["routes"]["api"] = {"zone": "public", "label": "ok-api", "host_port": 9313}
        m = build_with(manifest_edit=api, registry_edit=registry)
        self.assertEqual({r["name"]: r["general_zone"] for r in m["routes"] if r["tenant"] == "ok"},
                         {"ui": "ok_ui_general", "api": "ok_api_general"})
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok: .*zone ok_general .* ok\b"):
            build_with(manifest_edit=lambda m: m["routes"]["ui"]["rate_limits"].append({"name": "general"}))

    def test_one_tenant_backs_up_a_file_name_once(self):
        def twice(m):
            m["backup"].append({"volume": "data", "sqlite": "ok.db", "uid": 10001})
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok: backup: sqlite file ok\.db is listed twice"):
            build_with(manifest_edit=twice)
        m = build_with(manifest_edit=lambda m: m["backup"].append({"volume": "data", "sqlite": "other.db", "uid": 10002}))
        self.assertEqual([b["file"] for b in m["backups"] if b["tenant"] == "ok"], ["ok.db", "other.db"])

    def test_a_sops_key_has_one_owner(self):
        def clash(m):
            m["secrets"]["files_senders"] = {"source": "owner"}
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-files: SOPS key ok_files_senders is already claimed by ok\b"):
            build_with(manifest_edit=clash)
        for key in ("ok_files_app_key_a", "ok_files_smtp_tls_ca_key", "authelia_client_secret_ok_pbkdf2", "ok_internal_api_token"):
            with self.subTest(key), self.assertRaisesRegex(tenant_model.TenantError, f"SOPS key {key} .*claimed by ok\\b"):
                build_with(registry_edit=lambda v, key=key: v["edge_tenants"][0]["secret_keys"].update(admin_username=key))

    def test_fixed_addresses_are_usable_and_unique(self):
        def broadcast(m):
            m["services"]["api"]["addresses"]["default"] = "172.16.201.47"
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-files: .*172\.16\.201\.47 is the broadcast address"):
            build_with("ok-files", manifest_edit=broadcast)

        def link_broadcast(v):
            v["edge_links"][0]["address"] = "172.16.201.63"
        with self.assertRaisesRegex(tenant_model.TenantError, r"^link core-smtp: .*172\.16\.201\.63 is the broadcast address"):
            build_with(registry_edit=link_broadcast)

        def twin(m):
            m["services"]["worker"] = {"image": "api", "mem_limit": "32m", "addresses": {"default": "172.16.201.42"}}
        with self.assertRaisesRegex(tenant_model.TenantError, r"^ok-files: .*172\.16\.201\.42 .*api.*worker"):
            build_with("ok-files", manifest_edit=twin)

    def test_provides_cannot_be_named_default(self):
        with self.assertRaisesRegex(tenant_model.TenantError, "^ok-files: provides"):
            build_with("ok-files", manifest_edit=lambda m: m["provides"].update(default={"service": "api", "port": 1}))

    def test_unpinned_or_foreign_image_is_refused(self):
        for value in ("ghcr.io/example/ok-api:latest", "ghcr.io/example/other@sha256:" + "1" * 64):
            with self.subTest(value), self.assertRaisesRegex(tenant_model.TenantError, "^ok: image api"):
                build_with(registry_edit=lambda v, value=value: v.update(ok_api_image=value))

    def test_registry_and_manifest_must_agree(self):
        with self.assertRaisesRegex(tenant_model.TenantError, "^ok: .*name"):
            build_with(manifest_edit=lambda m: m.update(name="other"))
        with self.assertRaisesRegex(tenant_model.TenantError, "^ok: .*route ui"):
            build_with(registry_edit=lambda v: v["edge_tenants"][0].update(routes={}))
        with self.assertRaisesRegex(tenant_model.TenantError, "^ok: .*ratelimit"):
            build_with(manifest_edit=lambda m: m["routes"]["ui"]["rate_limits"].append({"name": "nope"}))


class Render(FixtureModel):
    def test_env_values(self):
        env = render_with()["env"]
        self.assertEqual(env["ok-api"], {"ADMIN_USERNAME": "owner.name", "INTERNAL_API_TOKEN": "t" * 40,
                                         "PUBLIC_ORIGIN": "https://ok.public.example.com", "NPI_SEARCH": "1"})
        self.assertEqual(env["ok-ui"]["API_BASE_URL"], "http://ok-api:9210")
        self.assertEqual(env["ok-ui"]["OIDC_ISSUER"], "https://auth.public.example.com")
        self.assertEqual((env["ok-ui"]["OIDC_CLIENT_ID"], env["ok-ui"]["OIDC_CLIENT_SECRET"]), ("ok", "c" * 40))
        files = render_with("ok-files")["env"]["ok-files-api"]
        self.assertEqual((files["ENQUEUE_ADDR"], files["SMTP_ADDR"]), ("172.16.201.42:9200", "172.16.201.58:9203"))

    def test_when_false_omits_the_variable(self):
        t = copy.deepcopy(tenant("ok"))
        t["settings"]["npi_search"] = False
        self.assertNotIn("NPI_SEARCH", tenant_model.render(t, SECRETS, VARS)["env"]["ok-api"])

    def test_render_single_quote_safe(self):
        for bad in ("a'b", "a\\b", "a\nb", "a\rb"):
            with self.subTest(repr(bad)), self.assertRaisesRegex(tenant_model.TenantError, "ok_internal_api_token") as e:
                render_with(ok_internal_api_token=bad + "x" * 40)
            self.assertNotIn(bad, str(e.exception))

    def test_json_env_is_compact_and_quote_safe(self):
        t = copy.deepcopy(tenant("ok-mcp"))
        t["services"][0]["env"]["X"] = {"json": {"a": "x'y"}}
        env = tenant_model.render(t, SECRETS, VARS)["env"]["ok-mcp-app"]
        self.assertEqual(env["X"], '{"a":"x\\u0027y"}')
        self.assertEqual(env["INGEST_BASE_URLS"], '{"default":"https://hooks.private.example.com"}')
        config = render_with("ok-files")["env"]["ok-files-api"]["CONFIG"]
        self.assertNotIn("'", config)
        self.assertEqual(json.loads(config), {"apps": [{"id": "a", "key": "key-a", "senders": ["A <a@example.com>", "it's \\ me"]}],
                                              "providers": {"email": {"name": "example", "per_minute": 60}}})
        self.assertTrue(config.startswith('{"apps":[{"id":"a","key":"key-a","senders":["A <a@example.com>","it\\u0027s \\\\ me"]}]'))

    def test_secret_shape_checks(self):
        cases = (({"ok_admin_login": "Bad Name!"}, "ok_admin_login.*pattern"),
                 ({"ok_internal_api_token": "short"}, "ok_internal_api_token.*32"),
                 ({"ok_files_senders": {"a": {"senders": "Bad Value!"}}}, "ok_files_senders.*schema"))
        for override, pattern in cases:
            name = "ok-files" if "ok_files_senders" in override else "ok"
            with self.subTest(pattern), self.assertRaisesRegex(tenant_model.TenantError, pattern) as e:
                render_with(name, **override)
            self.assertNotIn("Bad", str(e.exception))
        missing = {k: v for k, v in SECRETS.items() if k != "authelia_client_secret_ok"}
        with self.assertRaisesRegex(tenant_model.TenantError, "^ok: .*authelia_client_secret_ok.*missing"):
            tenant_model.render(tenant("ok"), missing, VARS)
        for empty in ({**SECRETS, "authelia_client_secret_ok": ""}, {**SECRETS, "authelia_client_secret_ok": 7}):
            with self.subTest(repr(empty["authelia_client_secret_ok"])):
                self.assertRegex(" ".join(tenant_model.secret_problems(tenant("ok"), empty, VARS)), "authelia_client_secret_ok.*missing")

    def test_a_trailing_newline_never_satisfies_a_secret_or_schema_pattern(self):
        self.assertRegex(" ".join(tenant_model.secret_problems(tenant("ok"), {**SECRETS, "ok_admin_login": "owner.name\n"}, VARS)),
                         "ok_admin_login does not match its pattern")
        def object_pattern(m):
            m["secrets"]["senders"]["schema"]["additionalProperties"]["properties"]["senders"]["items"]["pattern"] = "^[A-Za-z]+$"
            m["settings"]["config"]["schema"]["properties"]["apps"]["items"] = {"type": "string", "pattern": "^[a-z]+$"}
        m = build_with("ok-files", manifest_edit=object_pattern)
        files = next(t for t in m["tenants"] if t["name"] == "ok-files")
        self.assertRegex(" ".join(tenant_model.secret_problems(files, {**SECRETS, "ok_files_senders": {"a": {"senders": ["Ann\n"]}}}, VARS)),
                         "ok_files_senders does not match its schema")
        files["settings"]["config"] = {"apps": ["abc\n"]}
        with self.assertRaisesRegex(tenant_model.TenantError, "setting config does not match its schema"):
            tenant_model.render(files, {**SECRETS, "ok_files_senders": {"a": {"senders": ["Ann"]}}}, VARS)

    def test_secret_problems_name_the_key_never_the_value(self):
        token = "ok_internal_api_token"
        cases = ((None, "ok_admin_login", "missing"), ("Bad Name!", "ok_admin_login", "pattern"),
                 ("tiny1", token, "32"), ("t" * 40 + "'", token, "cannot carry"), ("t" * 40 + "\\x", token, "cannot carry"),
                 ("t" * 40 + "\rx", token, "cannot carry"), ("t" * 40 + "\nx", token, "cannot carry"))
        for value, key, reason in cases:
            secrets = {**SECRETS, key: value} if value is not None else {k: v for k, v in SECRETS.items() if k != key}
            with self.subTest(repr(value)):
                problems = tenant_model.secret_problems(tenant("ok"), secrets, VARS)
                self.assertTrue(problems)
                self.assertRegex(" | ".join(problems), f"{key}.*{reason}")
                if value is not None:
                    self.assertNotIn(value, " | ".join(problems))
                    self.assertNotIn("t" * 40, " | ".join(problems))
                with self.assertRaises(tenant_model.TenantError):  # render refuses what secret_problems reports
                    tenant_model.render(tenant("ok"), secrets, VARS)
        self.assertEqual(tenant_model.secret_problems(tenant("ok"), SECRETS, VARS), [])
        self.assertEqual(tenant_model.secret_problems(tenant("ok-files"), SECRETS, VARS), [])  # PEM files may hold LF

    def test_secret_files(self):
        files = render_with("ok-files")["files"]
        self.assertEqual(files[1], {"path": "files/api/server.key", "content": PEM, "uid": 10001, "mode": "0400",
                                    "service": "ok-files-api"})


class RealModel(unittest.TestCase):
    """The real registry and manifests."""

    @classmethod
    def setUpClass(cls):
        cls.v = tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all")
        cls.m = tenant_model.build(cls.v, ROOT)


class Inventory(RealModel):
    def test_tenants_and_links(self):
        self.assertEqual([t["name"] for t in self.m["tenants"]], ["happybabytracker", "webhooks-mcp"])
        self.assertEqual(self.m["links"], [])


class WebhooksMcp(RealModel):
    """What the tenant kept from its hand-wired days (webhooks-mcp contracts C1, C2, C4, C6, C7, C8)."""

    def setUp(self):
        self.t = next(t for t in self.m["tenants"] if t["name"] == "webhooks-mcp")
        self.mcp_origin = f"https://webhooks-mcp.{self.v['public_zone']}"
        self.ingest_origin = f"https://webhooks.{self.v['private_zone']}"

    def test_service_image_ports_and_network(self):
        [app] = self.t["services"]
        self.assertEqual((app["name"], app["image"]), ("webhooks-mcp-app", self.v["webhooks_mcp_image"]))
        self.assertEqual(app["ports"], [{"host_port": 9100, "container_port": 9100}, {"host_port": 9101, "container_port": 9101}])
        self.assertEqual((self.t["subnet"], self.t["retire_networks"]), ("172.16.200.48/28", []))  # it was on the core's default network
        self.assertEqual(self.t["retire_paths"], ["webhooks-mcp"])  # the hand-wired env file's directory
        self.assertEqual((app["mem_limit"], app["stop_grace_period"], app["depends_on"]), ("192m", None, []))
        self.assertIsNone(app["healthcheck"])  # distroless: no shell, no node
        self.assertIs(app["needs_sso_issuer"], True)
        self.assertEqual((app["files"], app["profile"], app["addresses"]), ([], None, {}))

    def test_the_existing_volume_is_adopted_and_not_backed_up(self):
        self.assertEqual(self.t["volumes"], [{"key": "data", "name": "edge_webhooks-data", "external": True}])
        self.assertEqual(self.t["services"][0]["volumes"], [{"key": "data", "name": "edge_webhooks-data", "target": "/data"}])
        self.assertEqual([b for b in self.m["backups"] if b["tenant"] == "webhooks-mcp"], [])  # transient by decision

    def test_routes_probes_client_and_group(self):
        self.assertEqual([r for r in self.m["routes"] if r["tenant"] == "webhooks-mcp"], [
            {"tenant": "webhooks-mcp", "name": "mcp", "zone": "public", "hostname": f"webhooks-mcp.{self.v['public_zone']}",
             "host_port": 9100, "kind": "mcp", "path": "/mcp", "body_limit": "1MB", "strip_sso_cookie": False, "staging_vm": "deny",
             "flush": True, "general_zone": None, "rate_limits": [{"zone": "webhooks-mcp_mcp", "like": "mcp", "methods": [], "paths": []}]},
            {"tenant": "webhooks-mcp", "name": "ingest", "zone": "private", "hostname": f"webhooks.{self.v['private_zone']}",
             "host_port": 9101, "kind": "proxy", "path": None, "body_limit": 262144, "strip_sso_cookie": False, "staging_vm": "allow",
             "flush": False, "general_zone": None, "rate_limits": []}])
        self.assertEqual({p["name"]: (p["group"], p["method"], p["url"], p["status"], p["interval"], p["certificate_hours"])
                          for p in self.m["probes"] if p["name"].startswith("webhooks-mcp-")},
                         {"webhooks-mcp-portal-requires-auth": ("public", "POST", f"{self.mcp_origin}/mcp", 401, "2m", None),
                          "webhooks-mcp-ingest-private": ("edge", "GET", f"{self.ingest_origin}/healthz", 200, "1m", None)})
        self.assertEqual([c for c in self.m["oidc_clients"] if c["group"] == "webhooks-mcp"], [
            {"id": "webhooks-mcp-claude", "kind": "mcp", "group": "webhooks-mcp", "audience": f"{self.mcp_origin}/mcp",
             "scopes": ["webhooks-mcp", "offline_access"], "lifespan": "webhooks-mcp-claude"}])
        self.assertEqual(self.m["lifespans"]["webhooks-mcp-claude"], {"access_token": "5m", "refresh_token": "720h"})
        self.assertIn("webhooks-mcp", self.m["sso_groups"])
        self.assertNotIn("webhooks-mcp", self.v["sso_groups"])  # the model adds it, once
        self.assertEqual((self.t["secret_keys"], [k for k in self.m["oidc_pairs"] if "webhooks" in k]), ({}, []))

    def test_the_env_file_is_oauth_only_and_reads_no_secret(self):
        env = tenant_model.render(self.t, {}, self.v)["env"]["webhooks-mcp-app"]  # any secret read would fail the render
        self.assertEqual(env, {"AUTH_MODE": "oauth", "OAUTH_ISSUER": f"https://{self.v['authelia_public_hostname']}",
                               "OAUTH_RESOURCE": f"{self.mcp_origin}/mcp", "INGEST_BASE_URLS": json.dumps({"default": self.ingest_origin},
                                                                                                         separators=(",", ":"))})
        self.assertFalse(env["OAUTH_ISSUER"].endswith("/"))  # C4: no trailing slash
        self.assertEqual(env["OAUTH_RESOURCE"], next(c["audience"] for c in self.m["oidc_clients"] if c["id"] == "webhooks-mcp-claude"))

    def test_no_hand_wiring_remains(self):
        for gone in ("webhooks_mcp_public_hostname", "webhooks_ingest_private_hostname", "webhooks_mcp_port", "webhooks_ingest_port"):
            self.assertNotIn(gone, self.v)
        self.assertNotIn("webhooks_mcp", self.v["ratelimit"])
        self.assertFalse({"webhooks_mcp", "webhooks_ingest"} & set(self.v["body_limits"]))
        self.assertNotIn("webhooks-mcp-portal", [s["name"] for s in self.v["edge_sites"]])
        self.assertNotIn("webhooks-mcp", [c["group"] for c in self.v["authelia_oidc_clients"]])

    def test_the_retired_static_key_is_not_in_use(self):  # AUTH_MODE=oauth takes no MCP_AUTH_KEY (C4)
        self.assertNotIn("webhooks_mcp_auth_key", secret_keys.used_keys(ROOT))


class Happybabytracker(RealModel):
    """What the tenant kept from its hand-wired days."""
    SECRETS = {"happybabytracker_internal_api_token": "i" * 48, "happybabytracker_session_seal_key": "s" * 48,
               "happybabytracker_vapid_private_key": "v" * 43, "authelia_client_secret_happybabytracker": "c" * 64}

    def setUp(self):
        self.t = next(t for t in self.m["tenants"] if t["name"] == "happybabytracker")
        self.s = {s["key"]: s for s in self.t["services"]}
        self.origin = f"https://happybaby.{self.v['public_zone']}"

    def with_settings(self, **settings):
        v = copy.deepcopy(self.v)
        next(e for e in v["edge_tenants"] if e["name"] == "happybabytracker")["settings"].update(settings)
        return next(t for t in tenant_model.build(v, ROOT)["tenants"] if t["name"] == "happybabytracker")

    def test_services_images_ports_and_network(self):
        api, ui = self.s["api"], self.s["ui"]
        self.assertEqual((api["name"], ui["name"]), ("happybabytracker-api", "happybabytracker-ui"))
        self.assertEqual((api["image"], ui["image"]), (self.v["happybabytracker_api_image"], self.v["happybabytracker_ui_image"]))
        self.assertEqual(api["ports"], [])  # 9210 is never published: only the UI reaches the API
        self.assertEqual(ui["ports"], [{"host_port": 9212, "container_port": 9212}])
        self.assertEqual((self.t["subnet"], self.t["retire_networks"]), ("172.16.200.32/28", ["edge_happybabytracker"]))
        self.assertEqual(self.t["retire_paths"], ["happybabytracker"])  # the hand-wired env files' directory
        self.assertEqual((api["mem_limit"], ui["mem_limit"], api["stop_grace_period"], ui["stop_grace_period"]),
                         ("96m", "192m", "30s", None))
        self.assertEqual((api["depends_on"], ui["depends_on"]), ([], ["happybabytracker-api"]))
        self.assertEqual((api["healthcheck"], ui["healthcheck"]), (None, {"http": {"port": 9212, "path": "/healthz", "runtime": "node"}}))
        self.assertEqual((api["needs_sso_issuer"], ui["needs_sso_issuer"]), (False, True))
        self.assertEqual((api["files"], ui["files"], api["profile"], ui["profile"]), ([], [], None, None))

    def test_the_existing_volume_is_adopted(self):
        self.assertEqual(self.t["volumes"], [{"key": "data", "name": "edge_happybabytracker-data", "external": True}])
        self.assertEqual(self.s["api"]["volumes"], [{"key": "data", "name": "edge_happybabytracker-data", "target": "/data"}])
        self.assertEqual(self.s["ui"]["volumes"], [])
        self.assertEqual([b for b in self.m["backups"] if b["tenant"] == "happybabytracker"],
                         [{"tenant": "happybabytracker", "volume": "edge_happybabytracker-data", "file": "happybabytracker.db", "uid": 10001}])

    def test_route_probes_client_and_group(self):
        paths = ["/login", "/invite/*", "/reset/*", "/account", "/account/link-sso", "/admin/account/link-sso"]
        self.assertEqual([r for r in self.m["routes"] if r["tenant"] == "happybabytracker"], [{
            "tenant": "happybabytracker", "name": "ui", "zone": "public", "hostname": f"happybaby.{self.v['public_zone']}",
            "host_port": 9212, "kind": "proxy", "path": None, "body_limit": None, "strip_sso_cookie": True, "staging_vm": "deny",
            "flush": False, "general_zone": "happybabytracker_general",
            "rate_limits": [{"zone": "happybabytracker_login", "like": "login", "methods": ["POST"], "paths": paths},
                            {"zone": "happybabytracker_login_hourly", "like": "login_hourly", "methods": ["POST"], "paths": paths}]}])
        self.assertEqual({p["name"]: (p["group"], p["url"], p["status"], p["certificate_hours"])
                          for p in self.m["probes"] if p["name"].startswith("happybabytracker-")},
                         {"happybabytracker-ui-public": ("public", f"{self.origin}/healthz", 200, 336),
                          "happybabytracker-api-public": ("public", f"{self.origin}/healthz/api", 200, None)})
        self.assertIn({"id": "happybabytracker", "kind": "web", "group": "happybabytracker", "redirect_uri": f"{self.origin}/auth/callback",
                       "key": "authelia_client_secret_happybabytracker_pbkdf2"}, self.m["oidc_clients"])
        self.assertIn("happybabytracker", self.m["sso_groups"])
        self.assertNotIn("happybabytracker", self.v["sso_groups"])  # the model adds it, once

    def test_sops_keys_keep_their_names(self):
        self.assertEqual(self.t["secret_keys"], {
            "internal_api_token": "happybabytracker_internal_api_token", "session_seal_key": "happybabytracker_session_seal_key",
            "vapid_private_key": "happybabytracker_vapid_private_key", "oidc.web": "authelia_client_secret_happybabytracker"})
        self.assertIn("authelia_client_secret_happybabytracker", self.m["oidc_pairs"])
        self.assertFalse([k for k in self.m["owner_secrets"] if k.startswith("happybabytracker_")])  # the env admin was retired

    def test_env_files_hold_exactly_the_contracted_variables(self):
        env = tenant_model.render(self.t, self.SECRETS, self.v)["env"]
        self.assertEqual(env["happybabytracker-api"], {
            "INTERNAL_API_TOKEN": "i" * 48, "PUBLIC_ORIGIN": self.origin, "VAPID_PRIVATE_KEY": "v" * 43,
            "VAPID_SUBJECT": self.origin, "NPI_SEARCH": "1", "AUTH_MODE": "oidc"})
        self.assertEqual(env["happybabytracker-ui"], {
            "INTERNAL_API_TOKEN": "i" * 48, "API_BASE_URL": "http://happybabytracker-api:9210", "ORIGIN": self.origin,
            "OIDC_ISSUER": f"https://{self.v['authelia_public_hostname']}", "OIDC_CLIENT_ID": "happybabytracker",
            "OIDC_CLIENT_SECRET": "c" * 64, "SESSION_SEAL_KEY": "s" * 48})

    def test_npi_search_renders_1_or_nothing(self):  # the app accepts only 1 or unset
        self.assertEqual(self.t["settings"], {"npi_search": True, "auth_mode": "oidc"})
        env = tenant_model.render(self.with_settings(npi_search=False), self.SECRETS, self.v)["env"]
        self.assertNotIn("NPI_SEARCH", env["happybabytracker-api"])

    def test_auth_mode_is_one_the_api_accepts(self):
        for mode in ("local", "oidc", "both"):
            env = tenant_model.render(self.with_settings(auth_mode=mode), self.SECRETS, self.v)["env"]
            self.assertEqual(env["happybabytracker-api"]["AUTH_MODE"], mode)
        for mode in ("", "OIDC", "sso", "both "):
            with self.subTest(mode), self.assertRaisesRegex(tenant_model.TenantError, "^happybabytracker: setting auth_mode"):
                self.with_settings(auth_mode=mode)

    def test_secret_shapes_mirror_the_apps_startup_checks(self):
        # api/internal/constants MinSecretLen and the UI's SESSION_SEAL_KEY minimum; api/internal/config loadPush.
        for key in ("happybabytracker_internal_api_token", "happybabytracker_session_seal_key"):
            self.assertEqual(tenant_model.secret_problems(self.t, {**self.SECRETS, key: "x" * 32}, self.v), [])
            self.assertRegex(" ".join(tenant_model.secret_problems(self.t, {**self.SECRETS, key: "x" * 31}, self.v)), f"{key}.*32")
        key = "happybabytracker_vapid_private_key"
        for good in ("A" * 43, "-_" + "z" * 41):
            self.assertEqual(tenant_model.secret_problems(self.t, {**self.SECRETS, key: good}, self.v), [], good)
        for bad, reason in (("v" * 42, "pattern"), ("v" * 44, "pattern"), ("v" * 42 + "+", "pattern"), ("v" * 42 + "/", "pattern"),
                            ("v" * 42 + "=", "pattern"), ("v" * 42 + "'", "pattern"), ("v" * 43 + "\n", "pattern")):
            problems = " ".join(tenant_model.secret_problems(self.t, {**self.SECRETS, key: bad}, self.v))
            self.assertRegex(problems, f"{key}.*{reason}", repr(bad))
            self.assertNotIn(bad.strip(), problems)


class LoadVars(unittest.TestCase):
    def test_resolves_cross_references(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "a.yml").write_text('domain: example.com\nzone: "public.{{ domain }}"\n')
            (d / "b.yml").write_text('host: "x.{{ zone }}"\nn: 3\n')
            self.assertEqual(tenant_model.load_vars(d), {"domain": "example.com", "zone": "public.example.com",
                                                         "host": "x.public.example.com", "n": 3})
        finally:
            shutil.rmtree(d)


class ModelHelperCli(unittest.TestCase):
    def test_writes_the_model_to_an_owner_only_file_and_prints_nothing(self):
        root = Path(__file__).resolve().parent.parent
        d = Path(tempfile.mkdtemp())
        try:
            out = d / "model.json"
            r = subprocess.run([sys.executable, str(root / "scripts/tenant_test_vars.py"), "--out", str(out),
                                str(root / "scripts/tenant-fixtures/registry.yml")], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            self.assertIn("tenants", json.loads(out.read_text())["edge_tenant_model"])
            self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)
        finally:
            shutil.rmtree(d)

    def test_fixtures_beside_the_real_registry(self):  # caddy-routing-test.sh serves both from one Caddyfile
        root = Path(__file__).resolve().parent.parent
        d = Path(tempfile.mkdtemp())
        try:
            out = d / "model.json"
            r = subprocess.run([sys.executable, str(root / "scripts/tenant_test_vars.py"), "--out", str(out), "--beside-real",
                                str(root / "scripts/tenant-fixtures/registry.yml")], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            m = json.loads(out.read_text())["edge_tenant_model"]
            real = tenant_model.build(tenant_model.load_vars(root / "inventories/prod/group_vars/all"), root)
            self.assertEqual([t["name"] for t in m["tenants"]], [t["name"] for t in real["tenants"]] + ["ok", "ok-mcp", "ok-files"])
            self.assertEqual([lk["name"] for lk in m["links"]], [lk["name"] for lk in real["links"]] + ["core-smtp"])
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
