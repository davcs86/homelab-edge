#!/usr/bin/env python3
"""Renders COMMSGUN_CONFIG, the commsgun env files, their pre-write assertions and compose services from the prod
group_vars plus fake secrets (example.com senders only)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent.parent
VARS_DIR = ROOT / "inventories/prod/group_vars/all"
sys.path.insert(0, str(ROOT / "scripts"))
import bump_image_pin  # noqa: E402


def load_vars():
    raw = {}
    for f in sorted(VARS_DIR.glob("*.yml")):
        raw.update(yaml.safe_load(f.read_text()) or {})
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    resolved = dict(raw)
    for _ in range(10):  # values reference each other ("comms.{{ magicdns_base_domain }}")
        nxt = {k: env.from_string(v).render(**resolved) if isinstance(v, str) else v for k, v in resolved.items()}
        if nxt == resolved:
            break
        resolved = nxt
    return resolved


V = load_vars()
ENV = jinja2.Environment(undefined=jinja2.StrictUndefined, loader=jinja2.FileSystemLoader(ROOT / "roles/stack/templates"))
ENV.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None  # Ansible's `match` test
TRICKY = "O'Brien \"Ops\" $HOME #1 <ops@example.com>"  # quote, double quotes, $ and # must survive the env file
BACKSLASH = r'"Ops\\Team \'q\'" <team@example.com>'  # backslashes and a backslash before a quote
SENDERS = {
    "xstockstrat": {"senders": ["Alerts <alerts@example.com>", TRICKY], "default_sender": "Alerts <alerts@example.com>"},
    "xstockstrat-staging": {"senders": ["Staging <staging@example.com>"], "default_sender": "Staging <staging@example.com>"},
    "ops": {"senders": [TRICKY, BACKSLASH], "default_sender": TRICKY},
    "authelia": {"senders": ["Authelia <auth@example.com>"], "default_sender": "Authelia <auth@example.com>"},
}
GENERATED = ["commsgun_admin_password", "commsgun_session_secret", "commsgun_admin_api_token"]
PEM = {"commsgun_smtp_tls_server_crt": "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
       "commsgun_smtp_tls_server_key": "-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n"}


def fake(key):
    return f"fake-{key}-".ljust(48, "x")


def secrets(**over):
    s = {k: fake(k) for k in GENERATED + [a["key"] for a in V.get("commsgun_apps", [])]}
    s |= {"resend_api_key": "re_fake_resend_key", "commsgun_senders": json.loads(json.dumps(SENDERS)),
          "authelia_client_secret_commsgun": fake("authelia_client_secret_commsgun"), **PEM}
    s |= over
    return {k: v for k, v in s.items() if v is not None}


def render_config(s):
    return ENV.get_template("commsgun-config.json.j2").render(**V, edge_secrets=s)


def find_task(tasks, name):
    for t in tasks:
        if t.get("name") == name:
            return t
        found = find_task(t.get("block", []), name)
        if found:
            return found
    return None


TASKS = yaml.safe_load((ROOT / "roles/stack/tasks/main.yml").read_text())
BLOCK = find_task(TASKS, "Commsgun secrets and configuration")


def render_env(task_name, s):
    content = find_task(TASKS, task_name)["ansible.builtin.copy"]["content"]
    lookup = lambda kind, name: ENV.get_template(name).render(**V, edge_secrets=s)  # noqa: E731
    return ENV.from_string(content).render(**V, edge_secrets=s, lookup=lookup)


def parse_env(text):
    """Every line is NAME='value' with no quote or line break inside: Compose takes a single-quoted value verbatim."""
    out = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([A-Z_]+)='([^'\n]*)'", line)
        if not m:
            raise ValueError(f"not a single-quoted env line: {line.split('=')[0]}")
        out[m.group(1)] = m.group(2)
    return out


def first_failure(s, **inventory):
    """Evaluates the role's assert tasks the way Ansible does: per loop item, conditions in order.
    Returns the rendered fail_msg of the first failing assertion, or None."""
    ctx = {**V, **inventory, "edge_secrets": s}
    ctx |= {k: ENV.compile_expression(v.strip()[2:-2])(**ctx) for k, v in BLOCK.get("vars", {}).items()}
    for t in BLOCK["block"]:
        a = t.get("ansible.builtin.assert")
        if a is None:
            continue
        items = [None]
        if "loop" in t:
            items = ENV.compile_expression(t["loop"].strip()[2:-2])(**ctx)
        that = a["that"] if isinstance(a["that"], list) else [a["that"]]
        for item in items:
            for cond in that:
                if not ENV.compile_expression(cond)(**ctx, item=item):
                    return ENV.from_string(a["fail_msg"]).render(**ctx, item=item)
    return None


def assertions_pass(s):
    return first_failure(s) is None


COMPOSE = yaml.safe_load(ENV.get_template("compose.yml.j2").render(**V, ansible_managed="test"))


class Inventory(unittest.TestCase):
    def test_names_ports_and_body_cap(self):
        d = V["private_zone"]
        self.assertEqual(V["commsgun_enqueue_private_hostname"], f"comms.{d}")
        self.assertNotIn("commsgun_ui_private_hostname", V)
        self.assertEqual((V["commsgun_enqueue_port"], V["commsgun_ui_port"]), (9200, 9202))
        self.assertEqual(V["body_limits"]["commsgun_enqueue"], 262144)
        self.assertEqual(V["commsgun_ui_public_hostname"], f"commsgun.{V['public_zone']}")

    def test_the_fixed_addresses_and_mode_are_the_spec_values(self):
        self.assertEqual((V["commsgun_api_address"], V["commsgun_smtp_address"]), ("172.16.200.10", "172.16.200.26"))
        self.assertEqual(V["commsgun_auth_mode"], "both")

    def test_the_oidc_client_redirect_follows_the_dashboard_name(self):
        raw = yaml.safe_load((VARS_DIR / "main.yml").read_text())
        client = next(c for c in raw["authelia_oidc_clients"] if c["id"] == "commsgun")
        self.assertEqual(client["redirect_uri"], "https://{{ commsgun_ui_public_hostname }}/auth/callback")

    def test_image_pins_are_in_the_form_the_bump_script_rewrites(self):
        versions = (VARS_DIR / "versions.yml").read_text()
        docs = (ROOT / "docs/versions.md").read_text()
        for var, image in (("commsgun_api_image", "ghcr.io/davcs86/commsgun-api"), ("commsgun_ui_image", "ghcr.io/davcs86/commsgun-ui")):
            digest = bump_image_pin.current_pin(versions, var, image)
            self.assertEqual(V[var], f"{image}@{digest}")
            new = bump_image_pin.replace_docs_row(docs, var, image, "sha256:" + "0" * 64, "1" * 40, "2026-01-01")
            self.assertNotEqual(new, docs, var)

    def test_only_the_enqueue_name_gets_a_split_horizon_record(self):
        names = re.search(r"_names: >-\n(.*?)\n    _records", (ROOT / "roles/tailscale/tasks/main.yml").read_text(), re.S).group(1)
        self.assertIn("commsgun_enqueue_private_hostname", names)
        self.assertNotIn("commsgun_ui", names)  # the dashboard is a *.public name: no split-horizon record (Rule 8)


class Config(unittest.TestCase):
    def setUp(self):
        self.text = render_config(secrets())
        self.cfg = json.loads(self.text)
        self.apps = {a["id"]: a for a in self.cfg["apps"]}

    def test_one_line_of_json(self):
        self.assertEqual(len(self.text.strip().splitlines()), 1)
        self.assertNotIn("'", self.text)

    def test_registered_apps_and_their_keys(self):
        self.assertEqual([a["id"] for a in self.cfg["apps"]], ["xstockstrat", "xstockstrat-staging", "ops", "authelia"])
        for app in V["commsgun_apps"]:
            self.assertEqual(self.apps[app["id"]]["key"], fake(app["key"]))
        self.assertEqual(set(self.cfg), {"apps", "providers"})

    def test_the_authelia_app_submits_by_smtp_only(self):
        a = self.apps["authelia"]
        self.assertEqual(V["commsgun_apps"][-1]["key"], "commsgun_app_key_authelia")
        self.assertEqual((a["smtp_submission"], a["send_window_seconds"]), (True, 3600))
        self.assertEqual(a["channels"], {"email": {"per_minute": 5, "per_day": 30, **SENDERS["authelia"]}})

    def test_other_apps_carry_no_smtp_keys(self):
        for a in self.cfg["apps"]:
            if a["id"] != "authelia":
                self.assertEqual(set(a), {"id", "key", "channels"}, a["id"])

    def test_email_carries_the_senders_and_sms_only_limits(self):
        self.assertEqual(self.apps["xstockstrat"]["channels"]["email"],
                         {"per_minute": 10, "per_day": 60, **SENDERS["xstockstrat"]})
        self.assertEqual(self.apps["xstockstrat-staging"]["channels"]["email"],
                         {"per_minute": 10, "per_day": 40, **SENDERS["xstockstrat-staging"]})
        self.assertEqual(self.apps["ops"]["channels"]["email"], {"per_minute": 2, "per_day": 5, **SENDERS["ops"]})
        for app_id, app in self.apps.items():
            if app_id != "authelia":
                self.assertEqual(app["channels"]["sms"], {"per_minute": 5, "per_day": 50})

    def test_providers(self):
        self.assertEqual(self.cfg["providers"], {"email": {"name": "resend", "per_minute": 60, "per_day": 100}, "sms": None})


class EnvFiles(unittest.TestCase):
    def test_api_env(self):
        env = parse_env(render_env("Commsgun API environment", secrets()))
        self.assertEqual(list(env), ["COMMSGUN_CONFIG", "RESEND_API_KEY", "ADMIN_API_TOKEN", "AUTH_MODE", "ENQUEUE_ADDR", "ADMIN_ADDR",
                                     "SMTP_ADDR", "SMTP_TLS_CERT_FILE", "SMTP_TLS_KEY_FILE"])
        self.assertEqual({k: env[k] for k in list(env)[3:]}, {
            "AUTH_MODE": V["commsgun_auth_mode"], "ENQUEUE_ADDR": "172.16.200.10:9200", "ADMIN_ADDR": "172.16.200.10:9201",
            "SMTP_ADDR": "172.16.200.26:9203", "SMTP_TLS_CERT_FILE": "/smtp-tls/server.crt", "SMTP_TLS_KEY_FILE": "/smtp-tls/server.key"})
        self.assertEqual(json.loads(env["COMMSGUN_CONFIG"]), json.loads(render_config(secrets())))
        self.assertEqual(env["RESEND_API_KEY"], "re_fake_resend_key")
        self.assertEqual(env["ADMIN_API_TOKEN"], fake("commsgun_admin_api_token"))

    def test_ui_env(self):
        env = parse_env(render_env("Commsgun dashboard environment", secrets()))
        self.assertEqual(env, {
            "ADMIN_PASSWORD": fake("commsgun_admin_password"), "SESSION_SECRET": fake("commsgun_session_secret"),
            "ADMIN_API_TOKEN": fake("commsgun_admin_api_token"), "API_BASE_URL": "http://commsgun-api:9201",
            "ORIGIN": f"https://{V['commsgun_ui_public_hostname']}", "OIDC_ISSUER": f"https://{V['authelia_public_hostname']}",
            "OIDC_CLIENT_ID": "commsgun", "OIDC_CLIENT_SECRET": fake("authelia_client_secret_commsgun")})
        self.assertNotIn("OIDC_AUTO_PROVISION", render_env("Commsgun dashboard environment", secrets()))  # the UI refuses it

    def test_the_tls_files_are_written_for_uid_10001_and_the_key_is_private(self):
        cert, key = find_task(TASKS, "Commsgun SMTP TLS certificate"), find_task(TASKS, "Commsgun SMTP TLS key")
        self.assertEqual({k: cert["ansible.builtin.copy"][k] for k in ("dest", "owner", "group", "mode")},
                         {"dest": "{{ edge_root }}/commsgun/smtp-tls/server.crt", "owner": "10001", "group": "10001", "mode": "0444"})
        self.assertEqual({k: key["ansible.builtin.copy"][k] for k in ("dest", "owner", "group", "mode")},
                         {"dest": "{{ edge_root }}/commsgun/smtp-tls/server.key", "owner": "10001", "group": "10001", "mode": "0400"})
        self.assertEqual(cert["ansible.builtin.copy"]["content"], "{{ edge_secrets.commsgun_smtp_tls_server_crt }}")
        self.assertEqual(key["ansible.builtin.copy"]["content"], "{{ edge_secrets.commsgun_smtp_tls_server_key }}")
        self.assertIn(cert, BLOCK["block"])  # no_log
        self.assertIn(key, BLOCK["block"])
        dirs = {d["path"]: d["mode"] for d in TASKS[0]["loop"]}
        self.assertEqual(dirs["{{ edge_root }}/commsgun/smtp-tls"], "0555")

    def test_the_tls_restart_is_an_unconditional_hash_compare(self):
        names = [t.get("name") for t in TASKS]
        h = find_task(TASKS, "Commsgun SMTP TLS files, on disk and as applied")
        self.assertLess(names.index("Start the stack"), names.index("Commsgun SMTP TLS files, on disk and as applied"))
        self.assertNotIn("when", h)
        self.assertIn("{{ edge_root }}/commsgun/smtp-tls/server.crt {{ edge_root }}/commsgun/smtp-tls/server.key", h["ansible.builtin.shell"])
        self.assertIn("{{ edge_root }}/commsgun/smtp-tls.applied.sha256", h["ansible.builtin.shell"])
        block = find_task(TASKS, "Restart commsgun-api on a TLS file change")
        self.assertEqual(block["when"], "_commsgun_tls_hash.stdout_lines[0] != _commsgun_tls_hash.stdout_lines[1]")
        restart, wait, record = block["block"]
        self.assertEqual(restart["ansible.builtin.command"], "docker compose -f {{ edge_root }}/compose.yml restart commsgun-api")
        self.assertIs(restart["changed_when"], True)  # EDGE-03
        self.assertIn("http://127.0.0.1:{{ commsgun_enqueue_port }}/healthz", wait["ansible.builtin.command"])
        self.assertEqual(wait["until"], f"{wait['register']}.rc == 0")
        self.assertEqual(record["ansible.builtin.copy"]["dest"], "{{ edge_root }}/commsgun/smtp-tls.applied.sha256")
        for t in (find_task(TASKS, "Commsgun SMTP TLS certificate"), find_task(TASKS, "Commsgun SMTP TLS key")):
            self.assertNotIn("notify", t)  # never a handler (spec § 4.8)

    def test_files_are_private_and_the_block_hides_its_output(self):
        self.assertIs(BLOCK.get("no_log"), True)
        for name, file in (("Commsgun API environment", "api.env"), ("Commsgun dashboard environment", "ui.env")):
            copy = find_task(TASKS, name)["ansible.builtin.copy"]
            self.assertEqual((copy["dest"], copy["mode"]), ("{{ edge_root }}/commsgun/" + file, "0600"))

    def test_assertions_run_before_any_file_is_written(self):
        kinds = [next(iter(set(t) & {"ansible.builtin.assert", "ansible.builtin.copy"})) for t in BLOCK["block"]]
        self.assertEqual(kinds, sorted(kinds), kinds)  # every assert precedes every copy
        names = [t.get("name") for t in TASKS]
        self.assertLess(names.index("Commsgun secrets and configuration"), names.index("Compose file"))

    @unittest.skipUnless(shutil.which("docker") or os.environ.get("COMMSGUN_TEST_REQUIRE_DOCKER"), "docker is required")
    def test_compose_reads_both_files_back_unchanged(self):
        d = Path(tempfile.mkdtemp())
        try:
            s = secrets()
            (d / "api.env").write_text(render_env("Commsgun API environment", s))
            (d / "ui.env").write_text(render_env("Commsgun dashboard environment", s))
            (d / "compose.yml").write_text("services:\n  a: {image: x, env_file: [./api.env]}\n  u: {image: x, env_file: [./ui.env]}\n")
            r = subprocess.run(["docker", "compose", "-f", str(d / "compose.yml"), "config", "--format", "json"],
                               capture_output=True, text=True, check=True, env={**os.environ, "HOME": os.environ.get("HOME", "/")})
            svc = json.loads(r.stdout)["services"]
            # `config` prints a literal $ as $$ so its output stays interpolation-safe.
            got = {n: {k: v.replace("$$", "$") for k, v in svc[n]["environment"].items()} for n in ("a", "u")}
            self.assertEqual(got["a"], parse_env((d / "api.env").read_text()))
            self.assertEqual(got["u"], parse_env((d / "ui.env").read_text()))
            self.assertEqual(json.loads(got["a"]["COMMSGUN_CONFIG"])["apps"][2]["channels"]["email"]["senders"], [TRICKY, BACKSLASH])
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Assertions(unittest.TestCase):
    """Review Focus 1 and 2: a deploy without the owner's values, or with a registry/senders mismatch, stops early."""

    def test_complete_secrets_pass(self):
        self.assertTrue(assertions_pass(secrets()))

    def test_a_mode_outside_the_three_fails(self):
        for mode in ("local", "oidc", "both"):
            self.assertIsNone(first_failure(secrets(), commsgun_auth_mode=mode), mode)
        for mode in ("", "OIDC", "sso", "both "):
            self.assertIsNotNone(first_failure(secrets(), commsgun_auth_mode=mode), mode)

    def test_the_oidc_secret_and_the_tls_files_are_required(self):
        for key in ("authelia_client_secret_commsgun", *PEM):
            self.assertFalse(assertions_pass(secrets(**{key: None})), key)
            self.assertFalse(assertions_pass(secrets(**{key: ""})), key)
        self.assertFalse(assertions_pass(secrets(authelia_client_secret_commsgun="a'b" + "x" * 40)))
        for key in PEM:
            self.assertFalse(assertions_pass(secrets(**{key: "not a pem"})), key)

    def test_missing_or_empty_secrets_fail(self):
        for key in ["resend_api_key", "commsgun_senders", *GENERATED, *[a["key"] for a in V["commsgun_apps"]]]:
            self.assertFalse(assertions_pass(secrets(**{key: None})), key)
            self.assertFalse(assertions_pass(secrets(**{key: ""})), key)

    def test_a_value_that_would_break_its_env_line_fails(self):
        self.assertFalse(assertions_pass(secrets(resend_api_key="re_a'b")))
        self.assertFalse(assertions_pass(secrets(commsgun_admin_api_token="a\nb" + "x" * 40)))
        self.assertFalse(assertions_pass(secrets(commsgun_admin_api_token="a\rb" + "x" * 40)))
        self.assertFalse(assertions_pass(secrets(resend_api_key="re_x\\")))
        self.assertFalse(assertions_pass(secrets(commsgun_session_secret="x" * 40 + "\\'y")))
        for key in GENERATED + [a["key"] for a in V["commsgun_apps"]]:
            self.assertFalse(assertions_pass(secrets(**{key: fake(key) + "\\"})), key)

    def test_the_json_line_escapes_quotes_and_backslashes_for_a_single_quoted_value(self):
        text = render_config(secrets())
        self.assertNotIn("'", text)
        self.assertIn(r"\u0027", text)
        self.assertIn(r"Ops\\\\Team \\\u0027q\\\u0027", text)  # each backslash doubled, each quote \u0027
        self.assertEqual(json.loads(text)["apps"][2]["channels"]["email"]["senders"], [TRICKY, BACKSLASH])

    def test_an_email_app_without_senders_fails(self):
        senders = {k: v for k, v in SENDERS.items() if k != "ops"}
        self.assertFalse(assertions_pass(secrets(commsgun_senders=senders)))

    def test_an_empty_sender_list_fails(self):
        self.assertFalse(assertions_pass(secrets(commsgun_senders={**SENDERS, "ops": {"senders": [], "default_sender": TRICKY}})))

    def test_a_default_sender_outside_the_list_fails(self):
        bad = {**SENDERS, "ops": {"senders": [TRICKY], "default_sender": "Other <other@example.com>"}}
        self.assertFalse(assertions_pass(secrets(commsgun_senders=bad)))

    def test_senders_for_an_unregistered_app_fail(self):
        extra = {**SENDERS, "nobody": {"senders": ["N <n@example.com>"], "default_sender": "N <n@example.com>"}}
        self.assertFalse(assertions_pass(secrets(commsgun_senders=extra)))

    def test_a_sender_that_is_not_a_single_line_string_fails(self):
        for bad in (["A <a@example.com>\nBcc: x@example.com"], ["A <a@example.com>\r"], [7], [["A <a@example.com>"]]):
            senders = {**SENDERS, "ops": {"senders": [TRICKY, *bad], "default_sender": TRICKY}}
            self.assertFalse(assertions_pass(secrets(commsgun_senders=senders)), bad)
        for bad in (7, "A <a@example.com>\n", None):
            entry = {"senders": [TRICKY], **({} if bad is None else {"default_sender": bad})}
            self.assertFalse(assertions_pass(secrets(commsgun_senders={**SENDERS, "ops": entry})), bad)

    def test_senders_must_be_a_map(self):
        self.assertFalse(assertions_pass(secrets(commsgun_senders="Alerts <alerts@example.com>")))

    def test_secrets_shorter_than_the_service_accepts_fail(self):
        # api/internal/constants MinSecretLen = 32; ui/src/lib/server/env.ts MIN_ADMIN_PASSWORD = 16
        for key in ["commsgun_session_secret", "commsgun_admin_api_token", *[a["key"] for a in V["commsgun_apps"]]]:
            self.assertFalse(assertions_pass(secrets(**{key: "x" * 31})), key)
            self.assertTrue(assertions_pass(secrets(**{key: "x" * 32})), key)
        self.assertFalse(assertions_pass(secrets(commsgun_admin_password="x" * 15)))
        self.assertTrue(assertions_pass(secrets(commsgun_admin_password="x" * 16)))

    def test_senders_given_as_a_map_fail(self):
        entry = {"senders": {"a": "Alerts <alerts@example.com>"}, "default_sender": "a"}
        self.assertFalse(assertions_pass(secrets(commsgun_senders={**SENDERS, "ops": entry})))

    def test_a_sender_without_an_address_shape_fails(self):
        for bad in ("Alerts", "alerts@", "@example.com", "Alerts alerts@example.com", "Alerts <alerts@example.com",
                    "a@b@example.com", "Alerts <alerts@example.com> x", "<>"):
            senders = {**SENDERS, "ops": {"senders": [TRICKY, bad], "default_sender": TRICKY}}
            self.assertFalse(assertions_pass(secrets(commsgun_senders=senders)), bad)
            senders = {**SENDERS, "ops": {"senders": [TRICKY, bad], "default_sender": bad}}
            self.assertFalse(assertions_pass(secrets(commsgun_senders=senders)), bad)
        good = {**SENDERS, "ops": {"senders": ["ops@example.com", TRICKY], "default_sender": "ops@example.com"}}
        self.assertTrue(assertions_pass(secrets(commsgun_senders=good)))

    def test_the_unknown_entries_message_counts_them_without_naming_them(self):
        extra = {**SENDERS, "leak@example.com": {"senders": ["N <n@example.com>"], "default_sender": "N <n@example.com>"},
                 "nobody": {"senders": ["N <n@example.com>"], "default_sender": "N <n@example.com>"}}
        msg = first_failure(secrets(commsgun_senders=extra))
        self.assertIsNotNone(msg)
        self.assertNotIn("leak", msg)
        self.assertNotIn("nobody", msg)
        self.assertIn("2", msg)

    def test_failure_messages_name_keys_or_app_ids_only(self):
        for t in BLOCK["block"]:
            msg = t.get("ansible.builtin.assert", {}).get("fail_msg", "")
            for ref in re.findall(r"\{\{(.*?)\}\}", msg):
                self.assertIn(ref.strip(), {"item", "item.id", "edge_secrets.commsgun_senders | list | reject('in', _email_apps) | list | length"}, msg)


class Compose(unittest.TestCase):
    S = COMPOSE["services"]

    def test_hardened_read_only_and_pinned(self):
        hardening = COMPOSE["x-hardening"]
        for name, image in (("commsgun-api", V["commsgun_api_image"]), ("commsgun-ui", V["commsgun_ui_image"])):
            svc = self.S[name]
            self.assertEqual({k: svc[k] for k in hardening}, hardening, name)
            self.assertIs(svc["read_only"], True, name)
            self.assertEqual(svc["image"], image, name)
        text = (ROOT / "roles/stack/templates/compose.yml.j2").read_text()
        self.assertIn("image: {{ commsgun_api_image }}", text)
        self.assertIn("image: {{ commsgun_ui_image }}", text)

    def test_api(self):
        api = self.S["commsgun-api"]
        self.assertEqual(api["ports"], ["127.0.0.1:9200:9200"])
        self.assertEqual(api["volumes"], ["commsgun-data:/data", "./commsgun/smtp-tls:/smtp-tls:ro"])
        self.assertEqual((api["mem_limit"], api["stop_grace_period"]), ("96m", "30s"))
        self.assertEqual(api["env_file"], ["./commsgun/api.env"])
        self.assertIn("commsgun-data", COMPOSE["volumes"])

    def test_ui(self):
        ui = self.S["commsgun-ui"]
        self.assertEqual(ui["ports"], ["127.0.0.1:9202:9202"])
        self.assertEqual(ui["mem_limit"], "192m")
        self.assertEqual(ui["depends_on"], ["commsgun-api"])
        self.assertEqual(ui["env_file"], ["./commsgun/ui.env"])
        self.assertEqual(ui["extra_hosts"], [f"{V['authelia_public_hostname']}:host-gateway"])  # SSO spec § 4.2

    def test_the_admin_port_is_never_published(self):
        published = [p for svc in self.S.values() for p in svc.get("ports", [])]
        self.assertFalse([p for p in published if "9201" in str(p)])

    def test_networks_are_pinned_and_authelia_smtp_holds_only_authelia_and_the_api(self):
        self.assertEqual(COMPOSE["networks"]["commsgun"], {"ipam": {"config": [{"subnet": "172.16.200.0/28", "ip_range": "172.16.200.0/29"}]}})
        self.assertEqual(COMPOSE["networks"]["authelia-smtp"],
                         {"ipam": {"config": [{"subnet": "172.16.200.16/28", "ip_range": "172.16.200.16/29"}]}})
        # gw_priority keeps the published port and the default route on commsgun, whatever the names sort to (plan Assumption 6).
        self.assertEqual(self.S["commsgun-api"]["networks"], {"commsgun": {"ipv4_address": "172.16.200.10", "gw_priority": 1},
                                                              "authelia-smtp": {"ipv4_address": "172.16.200.26"}})
        self.assertEqual(self.S["commsgun-ui"]["networks"], ["commsgun"])
        self.assertEqual(self.S["authelia"]["networks"], ["authelia", "authelia-smtp"])
        for name, svc in self.S.items():
            nets = svc.get("networks", [])
            if name not in ("commsgun-api", "commsgun-ui"):
                self.assertNotIn("commsgun", nets, name)
            if name not in ("commsgun-api", "authelia"):
                self.assertNotIn("authelia-smtp", nets, name)

    def test_the_admin_cli_service_has_no_network_and_never_starts_with_the_stack(self):
        cli, api = self.S["commsgun-admin"], self.S["commsgun-api"]
        hardening = COMPOSE["x-hardening"]
        self.assertEqual({k: cli[k] for k in hardening if k != "restart"}, {k: v for k, v in hardening.items() if k != "restart"})
        self.assertEqual(cli["restart"], "no")  # a run --rm container carries no restart policy
        self.assertEqual((cli["image"], cli["profiles"], cli["network_mode"], cli["read_only"], cli["mem_limit"]),
                         (api["image"], ["admin"], "none", True, "96m"))
        self.assertEqual(cli["volumes"], ["commsgun-data:/data"])
        for absent in ("ports", "env_file", "networks", "environment"):
            self.assertNotIn(absent, cli)


if __name__ == "__main__":
    unittest.main()
