#!/usr/bin/env python3
"""Renders the webhooks-mcp env file in each AUTH_MODE, its pre-write assert and its compose service from the prod
group_vars plus fake secrets (webhooks-mcp contract C4)."""
import json
import re
import unittest
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent.parent
VARS_DIR = ROOT / "inventories/prod/group_vars/all"
ENV_TASK, ASSERT_TASK = "Webhooks-mcp secrets", "Webhooks-mcp auth mode is one of the contract's three values"
KEY = "fake-webhooks-mcp-key-".ljust(48, "x")


def load_vars():
    raw = {}
    for f in sorted(VARS_DIR.glob("*.yml")):
        raw.update(yaml.safe_load(f.read_text()) or {})
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    resolved = dict(raw)
    for _ in range(10):  # values reference each other ("auth.{{ public_zone }}")
        nxt = {k: env.from_string(v).render(**resolved) if isinstance(v, str) else v for k, v in resolved.items()}
        if nxt == resolved:
            break
        resolved = nxt
    return resolved


V = load_vars()
ENV = jinja2.Environment(undefined=jinja2.StrictUndefined, loader=jinja2.FileSystemLoader(ROOT / "roles/stack/templates"))
ENV.filters["to_json"] = json.dumps  # Ansible's filter
TASKS = yaml.safe_load((ROOT / "roles/stack/tasks/main.yml").read_text())
ISSUER = f"https://{V['authelia_public_hostname']}"
RESOURCE = f"https://{V['webhooks_mcp_public_hostname']}/mcp"


def task(name):
    return next((t for t in TASKS if t.get("name") == name), None)


def render_env(mode):
    t = task(ENV_TASK)
    ctx = {**V, **t.get("vars", {}), "webhooks_mcp_auth_mode": mode}
    text = ENV.from_string(t["ansible.builtin.copy"]["content"]).render(**ctx, edge_secrets={"webhooks_mcp_auth_key": KEY})
    return [line for line in text.splitlines() if line.strip()]


def names(lines):
    return [line.split("=", 1)[0] for line in lines]


class EnvFile(unittest.TestCase):
    def test_static_renders_the_key_and_no_oauth_variables(self):
        self.assertEqual(names(render_env("static")), ["MCP_AUTH_KEY", "INGEST_BASE_URLS"])

    def test_static_oauth_renders_the_three_together_with_the_key(self):
        lines = render_env("static+oauth")
        self.assertEqual(sorted(names(lines)), ["AUTH_MODE", "INGEST_BASE_URLS", "MCP_AUTH_KEY", "OAUTH_ISSUER", "OAUTH_RESOURCE"])
        self.assertIn("AUTH_MODE=static+oauth", lines)

    def test_oauth_renders_no_key_line_at_all(self):
        lines = render_env("oauth")
        self.assertEqual(sorted(names(lines)), ["AUTH_MODE", "INGEST_BASE_URLS", "OAUTH_ISSUER", "OAUTH_RESOURCE"])
        self.assertFalse([line for line in lines if line.startswith("MCP_AUTH_KEY")])
        self.assertNotIn(KEY, "\n".join(lines))

    def test_issuer_is_the_portal_without_a_trailing_slash(self):
        for mode in ("static+oauth", "oauth"):
            self.assertIn(f"OAUTH_ISSUER={ISSUER}", render_env(mode))
            self.assertFalse(ISSUER.endswith("/"))

    def test_resource_is_the_webhooks_mcp_claude_audience(self):
        client = next(c for c in V["authelia_oidc_clients"] if c["id"] == "webhooks-mcp-claude")
        self.assertEqual(jinja2.Environment().from_string(client["audience"]).render(**V), RESOURCE)
        self.assertTrue(RESOURCE.endswith("/mcp") and RESOURCE.count("/") == 3)
        for mode in ("static+oauth", "oauth"):
            self.assertIn(f"OAUTH_RESOURCE={RESOURCE}", render_env(mode))

    def test_the_env_task_has_no_notify(self):
        self.assertNotIn("notify", task(ENV_TASK))  # EDGE-04: compose recreates on env_file content

    def test_an_unknown_mode_is_refused_before_the_write(self):
        order = [t.get("name") for t in TASKS]
        self.assertIn(ASSERT_TASK, order)
        self.assertLess(order.index(ASSERT_TASK), order.index(ENV_TASK))
        a = task(ASSERT_TASK)["ansible.builtin.assert"]
        that = " ".join(a["that"] if isinstance(a["that"], list) else [a["that"]])
        for mode in ("static", "static+oauth", "oauth"):
            self.assertIn(f"'{mode}'", that)
        self.assertNotIn(KEY, a["fail_msg"])

    def test_the_committed_mode_is_oauth(self):
        self.assertEqual(V["webhooks_mcp_auth_mode"], "oauth")
        self.assertFalse([line for line in render_env(V["webhooks_mcp_auth_mode"]) if line.startswith("MCP_AUTH_KEY")])


class Compose(unittest.TestCase):
    def test_the_container_reaches_the_portal_through_host_gateway(self):
        compose = yaml.safe_load(ENV.get_template("compose.yml.j2").render(**V, ansible_managed="test"))
        svc = compose["services"]["webhooks-mcp"]
        self.assertEqual(svc["extra_hosts"], [f"{V['authelia_public_hostname']}:host-gateway"])
        self.assertEqual(svc["ports"], [f"127.0.0.1:{V['webhooks_mcp_port']}:9100", f"127.0.0.1:{V['webhooks_ingest_port']}:9101"])
        self.assertIs(svc["read_only"], True)


class Caddy(unittest.TestCase):
    def test_the_metadata_path_is_derived_from_the_site_path(self):
        text = (ROOT / "roles/stack/templates/Caddyfile.j2").read_text()
        self.assertTrue(re.search(r"@mcp path \{\{ site\.path \}\} /\.well-known/oauth-protected-resource\{\{ site\.path \}\}", text))


if __name__ == "__main__":
    unittest.main()
