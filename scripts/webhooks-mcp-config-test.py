#!/usr/bin/env python3
"""Renders the webhooks-mcp env file in each AUTH_MODE, its pre-write assert and its compose service from the prod
group_vars plus fake secrets (webhooks-mcp contract C4)."""
import json
import re
import sys
import unittest
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import init_secrets  # noqa: E402
import secret_keys  # noqa: E402
import tenant_test_vars  # noqa: E402
VARS_DIR = ROOT / "inventories/prod/group_vars/all"
ENV_TASK, ASSERT_TASK = "Webhooks-mcp secrets", "Webhooks-mcp auth mode is one of the contract's three values"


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


V = tenant_test_vars.with_model(load_vars())
ENV = jinja2.Environment(undefined=jinja2.StrictUndefined, loader=jinja2.FileSystemLoader(ROOT / "roles/stack/templates"))
ENV.filters["to_json"] = json.dumps  # Ansible's filter
TASKS = yaml.safe_load((ROOT / "roles/stack/tasks/main.yml").read_text())
ISSUER = f"https://{V['authelia_public_hostname']}"
RESOURCE = f"https://{V['webhooks_mcp_public_hostname']}/mcp"


def task(name):
    return next((t for t in TASKS if t.get("name") == name), None)


def render_env():
    t = task(ENV_TASK)
    text = ENV.from_string(t["ansible.builtin.copy"]["content"]).render(**V, **t.get("vars", {}), edge_secrets={})
    return [line for line in text.splitlines() if line.strip()]


def names(lines):
    return [line.split("=", 1)[0] for line in lines]


class EnvFile(unittest.TestCase):
    def test_the_env_file_is_oauth_only_and_reads_no_secret(self):
        lines = render_env()  # edge_secrets is empty: any secret read would fail the render
        self.assertEqual(sorted(names(lines)), ["AUTH_MODE", "INGEST_BASE_URLS", "OAUTH_ISSUER", "OAUTH_RESOURCE"])
        self.assertIn("AUTH_MODE=oauth", lines)
        self.assertFalse([line for line in lines if line.startswith("MCP_AUTH_KEY")])

    def test_issuer_is_the_portal_without_a_trailing_slash(self):
        self.assertIn(f"OAUTH_ISSUER={ISSUER}", render_env())
        self.assertFalse(ISSUER.endswith("/"))

    def test_resource_is_the_webhooks_mcp_claude_audience(self):
        client = next(c for c in V["authelia_oidc_clients"] if c["id"] == "webhooks-mcp-claude")
        self.assertEqual(jinja2.Environment().from_string(client["audience"]).render(**V), RESOURCE)
        self.assertTrue(RESOURCE.endswith("/mcp") and RESOURCE.count("/") == 3)
        self.assertIn(f"OAUTH_RESOURCE={RESOURCE}", render_env())

    def test_the_env_task_has_no_notify(self):
        self.assertNotIn("notify", task(ENV_TASK))  # EDGE-04: compose recreates on env_file content

    def test_no_mode_switch_or_key_remains(self):
        self.assertNotIn("webhooks_mcp_auth_mode", V)
        self.assertIsNone(task(ASSERT_TASK))
        self.assertNotIn("webhooks_mcp_auth_key", secret_keys.used_keys())
        self.assertNotIn("webhooks_mcp_auth_key", init_secrets.GENERATED)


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
