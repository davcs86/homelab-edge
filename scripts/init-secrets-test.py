#!/usr/bin/env python3
"""Runs scripts/init_secrets.py --fill-missing against a throwaway SOPS file (real sops, throwaway ssh-ed25519 key)."""
import base64
import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/init_secrets.py"
sys.path.insert(0, str(ROOT / "scripts"))
import core_secret_keys  # noqa: E402
import init_secrets  # noqa: E402
import instance  # noqa: E402
import scratch_checkout  # noqa: E402
import secret_keys  # noqa: E402
import tenant_model  # noqa: E402
import tenant_test_vars  # noqa: E402
from child_env import child_env  # noqa: E402

PEM = "-----BEGIN CERTIFICATE-----\nAAAA\nBBBB\n-----END CERTIFICATE-----\n"
OLD = {  # what the 2026-10-15 file held: no gatus_heartbeat_db_token
    "desec_token": "desec-OLD", "healthchecks_ping_url": "https://hc.example.test/ping/OLD",
    "admin_console_password_hash": "$6$salt$hash", "ntfy_david_password_bcrypt": "$2b$10$david",
    "ntfy_alerts_password_bcrypt": "$2b$10$alerts", "ntfy_alerts_token": "tk_oldoldoldoldoldoldoldoldold",
    "gatus_heartbeat_pve_token": "pve-OLD", "gatus_heartbeat_backup_token": "backup-OLD",
    **{k: PEM for k in init_secrets.PKI_KEYS},
}
OLD = {**OLD, "db_role_admin_password": "adm-OLD", "db_role_superadmin_password": "sup-OLD", "gatus_heartbeat_pgbackrest_token": "pgbr-OLD", "db_role_xstockstrat_production_password": "prod-OLD",
       "db_role_xstockstrat_staging_password": "stg-OLD", **{k: PEM for k in init_secrets.DB_TLS_KEYS + init_secrets.PGBACKREST_DB_KEYS}}

COMMSGUN_GENERATED = ["commsgun_session_secret", "commsgun_admin_api_token",
                      "commsgun_app_key_xstockstrat", "commsgun_app_key_xstockstrat_staging", "commsgun_app_key_ops", "commsgun_app_key_authelia"]
SMTP_TLS = [f"commsgun_smtp_tls_{n}_{k}" for n in ("ca", "server") for k in ("crt", "key")]
SMTP_SERVER_NAME = "smtp.commsgun.invalid"
OWNER_KEYS = ["resend_api_key", "commsgun_senders"]
HBT_GENERATED = ["happybabytracker_internal_api_token", "happybabytracker_session_seal_key",
                 "happybabytracker_vapid_private_key"]
# Retired once each app imported its env admin (SSO spec § 3); the owner `sops unset`s them after the deploy.
RETIRED_ADMIN_KEYS = ["commsgun_admin_password", "happybabytracker_admin_password", "happybabytracker_admin_username"]
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
SSO_TOKENS = ["authelia_session_secret", "authelia_storage_encryption_key", "authelia_reset_password_jwt_secret", "authelia_oidc_hmac_secret",
              "authelia_ldap_bind_password", "lldap_jwt_secret", "lldap_key_seed", "lldap_admin_password"]
SSO_GENERATED = SSO_TOKENS + ["authelia_oidc_jwks_key"]
OIDC_PAIR_KEYS = [k + s for k in getattr(init_secrets, "OIDC_CLIENT_KEYS", []) for s in ("", "_pbkdf2")]
PBKDF2 = re.compile(r"^\$pbkdf2-sha512\$310000\$([./A-Za-z0-9]{22})\$([./A-Za-z0-9]{86})$")
SENDERS = {"xstockstrat": {"senders": ["Alerts <alerts@example.com>"], "default_sender": "Alerts <alerts@example.com>"},
           "ops": {"senders": ["Ops <ops@example.com>"], "default_sender": "Ops <ops@example.com>"}}


@unittest.skipUnless(shutil.which("sops") and shutil.which("ssh-keygen"), "sops and ssh-keygen are required")
class FillMissing(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        key = self.tmp / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, env=child_env())
        instance.sops_config(self.tmp).write_text(yaml.safe_dump({"creation_rules": [
            {"path_regex": r"secrets/.*\.sops\.yaml$", "age": (self.tmp / "key.pub").read_text().strip()}]}))
        # self.tmp stands in for an instance: .sops.yaml at its root, the SOPS file in its secrets directory.
        (self.tmp / instance.secrets_dir(Path())).mkdir()
        self.env = child_env({"SOPS_AGE_SSH_PRIVATE_KEY_FILE": str(key)})
        self.file = str(instance.secrets_dir(Path()) / "edge.sops.yaml")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sops(self, *args, stdin=None):
        return subprocess.run(["sops", *args], cwd=self.tmp, env=self.env, input=stdin, capture_output=True, text=True, check=True).stdout

    def write(self, doc):
        (self.tmp / self.file).write_text(self.sops("encrypt", "--input-type", "yaml", "--output-type", "yaml", "--filename-override", self.file,
                                                    "/dev/stdin", stdin=yaml.safe_dump(doc, sort_keys=True)))

    def read(self):
        return yaml.safe_load(self.sops("decrypt", "--output-type", "yaml", self.file))

    def fill(self):
        return subprocess.run([sys.executable, str(SCRIPT), "--fill-missing", self.file], cwd=self.tmp, env=self.env, capture_output=True, text=True, check=False)

    def test_adds_only_the_missing_token_and_changes_nothing_else(self):
        self.write(OLD)
        r = self.fill()
        self.assertEqual(r.returncode, 0, r.stderr)
        got = self.read()
        self.assertEqual({k: v for k, v in got.items() if k in OLD}, OLD)
        self.assertEqual(set(got) - set(OLD), {"gatus_heartbeat_db_token", *COMMSGUN_GENERATED, *HBT_GENERATED,
                                               *SSO_GENERATED, *OIDC_PAIR_KEYS, *SMTP_TLS})
        self.assertRegex(got["gatus_heartbeat_db_token"], r"^[A-Za-z0-9_-]{43}$")
        self.assertNotIn("webhooks_mcp_auth_key", got)
        for k in COMMSGUN_GENERATED:
            self.assertRegex(got[k], r"^[A-Za-z0-9_-]{48}$", k)
        self.assertEqual(len({got[k] for k in COMMSGUN_GENERATED}), len(COMMSGUN_GENERATED))
        for k in ("happybabytracker_internal_api_token", "happybabytracker_session_seal_key"):
            self.assertRegex(got[k], r"^[A-Za-z0-9_-]{48}$", k)
        self.assertRegex(got["happybabytracker_vapid_private_key"], r"^[A-Za-z0-9_-]{43}$")
        self.assertTrue(set(OWNER_KEYS + RETIRED_ADMIN_KEYS).isdisjoint(got))
        self.assertIn("added gatus_heartbeat_db_token", r.stdout)

    def test_a_file_that_already_holds_the_owner_keys_keeps_them_including_the_nested_map(self):
        owner = {"resend_api_key": "re_OLD", "commsgun_senders": SENDERS, "happybabytracker_admin_username": "owner-OLD"}
        self.write({**OLD, **owner})
        r = self.fill()
        self.assertEqual(r.returncode, 0, r.stderr)
        got = self.read()
        self.assertEqual({k: got[k] for k in owner}, owner)
        self.assertEqual({k: got[k] for k in OLD}, OLD)
        added = r.stdout.split("added ", 1)[1].splitlines()[0].split(", ")
        self.assertLessEqual({"gatus_heartbeat_db_token", *COMMSGUN_GENERATED, *HBT_GENERATED}, set(added))
        before = (self.tmp / self.file).read_bytes()
        self.assertEqual(self.fill().stdout.strip(), "nothing to add")
        self.assertEqual((self.tmp / self.file).read_bytes(), before)

    def test_the_new_value_is_never_printed_or_left_in_plaintext(self):
        self.write(OLD)
        r = self.fill()
        token = self.read()["gatus_heartbeat_db_token"]
        self.assertNotIn(token, r.stdout + r.stderr)
        self.assertNotIn(token, (self.tmp / self.file).read_text())
        self.assertEqual(sorted(p.name for p in (self.tmp / instance.secrets_dir(Path())).iterdir()), ["edge.sops.yaml"])

    def test_a_second_run_does_nothing_and_does_not_rewrite_the_file(self):
        self.write(OLD)
        self.fill()
        before = (self.tmp / self.file).read_bytes()
        r = self.fill()
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "nothing to add"))
        self.assertEqual((self.tmp / self.file).read_bytes(), before)

    def test_several_missing_credentials_are_all_generated_with_the_right_shape(self):
        self.write({k: v for k, v in OLD.items() if k not in ("ntfy_alerts_token", "ntfy_alerts_password_bcrypt", "gatus_heartbeat_pve_token")})
        r = self.fill()
        self.assertEqual(r.returncode, 0, r.stderr)
        got = self.read()
        self.assertRegex(got["ntfy_alerts_token"], r"^tk_[a-z0-9]{29}$")
        self.assertTrue(got["ntfy_alerts_password_bcrypt"].startswith("$2b$10$"))
        self.assertRegex(got["gatus_heartbeat_pve_token"], r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(got["gatus_heartbeat_backup_token"], "backup-OLD")

    def test_refuses_when_an_operator_value_or_the_pki_is_missing_and_leaves_the_file_alone(self):
        for dropped in ("desec_token", "pgbackrest_tls_client_key"):
            self.write({k: v for k, v in OLD.items() if k != dropped})
            before = (self.tmp / self.file).read_bytes()
            r = self.fill()
            self.assertNotEqual(r.returncode, 0, dropped)
            self.assertIn(dropped, r.stderr)
            self.assertEqual((self.tmp / self.file).read_bytes(), before, dropped)

    def openssl(self, *args, stdin=None):
        return subprocess.run(["openssl", *args], input=stdin, capture_output=True, text=True, check=True, env=child_env()).stdout

    def verify(self, ca, leaf):
        d = Path(tempfile.mkdtemp())
        (d / "ca.crt").write_text(ca)
        (d / "leaf.crt").write_text(leaf)
        return subprocess.run(["openssl", "verify", "-CAfile", str(d / "ca.crt"), str(d / "leaf.crt")], capture_output=True, text=True, env=child_env()).returncode == 0

    def test_a_file_from_before_the_database_host_gets_passwords_and_both_certificate_sets(self):
        base = init_secrets.pki("edge.ts.example.test", "db-pgbackrest")
        old = {k: v for k, v in OLD.items() if k not in init_secrets.DB_TLS_KEYS + init_secrets.PGBACKREST_DB_KEYS
               and not k.startswith("db_role_") and k != "gatus_heartbeat_pgbackrest_token"}
        self.write({**old, **base})
        r = self.fill()
        self.assertEqual(r.returncode, 0, r.stderr)
        got = self.read()
        self.assertEqual({k: got[k] for k in old | base.keys()}, {**old, **base})  # nothing existing changed
        self.assertEqual(set(got) - set(old) - set(base),
                         {"gatus_heartbeat_db_token", "gatus_heartbeat_pgbackrest_token", "db_role_admin_password", "db_role_superadmin_password", "db_role_xstockstrat_production_password", "db_role_xstockstrat_staging_password",
                          *COMMSGUN_GENERATED, *HBT_GENERATED, *SSO_GENERATED, *OIDC_PAIR_KEYS, *SMTP_TLS, *init_secrets.DB_TLS_KEYS, *init_secrets.PGBACKREST_DB_KEYS})
        host = init_secrets.db_host()
        self.assertEqual(host, "db.ts.natanddavehouse.com")
        # the database TLS CA is its own: it signs the server cert and is not the pgBackRest CA
        self.assertTrue(self.verify(got["db_tls_ca_crt"], got["db_tls_server_crt"]))
        self.assertFalse(self.verify(base["pgbackrest_tls_ca_crt"], got["db_tls_server_crt"]))
        self.assertNotEqual(got["db_tls_ca_crt"], base["pgbackrest_tls_ca_crt"])
        # the pull direction: a server cert for the database host and a client cert for the edge, from the pgBackRest CA
        self.assertTrue(self.verify(base["pgbackrest_tls_ca_crt"], got["pgbackrest_db_server_crt"]))
        self.assertTrue(self.verify(base["pgbackrest_tls_ca_crt"], got["pgbackrest_edge_client_crt"]))
        server = self.openssl("x509", "-noout", "-text", stdin=got["pgbackrest_db_server_crt"])
        self.assertIn(f"DNS:{host}", server)
        self.assertIn("TLS Web Server Authentication", server)
        client = self.openssl("x509", "-noout", "-subject", "-ext", "extendedKeyUsage", stdin=got["pgbackrest_edge_client_crt"])
        self.assertIn("CN=edge-pgbackrest", client.replace(" = ", "="))
        self.assertIn("TLS Web Client Authentication", client)
        self.assertNotIn("PRIVATE KEY", r.stdout + r.stderr)

    def test_leaf_serials_are_distinct(self):
        base = init_secrets.pki("edge.ts.example.test", "db-pgbackrest")
        a = init_secrets.pgbackrest_db_pki(base["pgbackrest_tls_ca_crt"], base["pgbackrest_tls_ca_key"])
        serials = [self.openssl("x509", "-noout", "-serial", stdin=a[k]) for k in ("pgbackrest_db_server_crt", "pgbackrest_edge_client_crt")]
        self.assertEqual(len(set(serials)), 2)

    def test_part_of_a_certificate_set_is_refused_and_the_file_is_left_alone(self):
        for group in (init_secrets.DB_TLS_KEYS, init_secrets.PGBACKREST_DB_KEYS):
            self.write({k: v for k, v in OLD.items() if k != group[0]})
            before = (self.tmp / self.file).read_bytes()
            r = self.fill()
            self.assertNotEqual(r.returncode, 0, group)
            self.assertIn("only part of the set", r.stderr)
            self.assertEqual((self.tmp / self.file).read_bytes(), before)

    def test_a_file_sops_cannot_decrypt_fails_without_writing(self):
        self.write(OLD)
        self.env["SOPS_AGE_SSH_PRIVATE_KEY_FILE"] = str(self.tmp / "key.pub")  # wrong key
        before = (self.tmp / self.file).read_bytes()
        self.assertNotEqual(self.fill().returncode, 0)
        self.assertEqual((self.tmp / self.file).read_bytes(), before)


OPERATOR_ENV = {"DESEC_TOKEN": "desec-test-token", "HC_PING_URL": "https://hc.example.test/ping/x",
                "ADMIN_CONSOLE_PASSWORD": "a" * 20, "NTFY_DAVID_PASSWORD": "n" * 20}


@unittest.skipUnless(shutil.which("sops") and shutil.which("ssh-keygen"), "sops and ssh-keygen are required")
class InstanceLayout(unittest.TestCase):
    """init-secrets' own steps, run as the workflow runs them (from the checkout's root, after the setup action) against
    an instance at the default place and one outside the checkout, with a throwaway key: create, re-encrypt, clobber guard."""

    def checkouts(self):
        for outside in (False, True):
            with self.subTest(outside=outside), tempfile.TemporaryDirectory() as d:
                yield scratch_checkout.Checkout(Path(d), outside)

    def step(self, co, name, **env):
        step = scratch_checkout.workflow_step("init-secrets", name)
        return subprocess.run(["bash", "-e", "-c", scratch_checkout.step_script(step)], cwd=co.root,
                              env=co.env(**env), capture_output=True, text=True, check=False)

    def test_generate_writes_the_instance_file_for_its_recipient_and_the_guard_then_refuses(self):
        for co in self.checkouts():
            r = self.step(co, "Refuse to clobber unless asked")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = self.step(co, "Generate and encrypt", **OPERATOR_ENV)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(sorted(p.name for p in instance.secrets_dir(co.inst).iterdir()), ["edge.sops.yaml"])
            self.assertEqual(co.recipients("edge.sops.yaml"), [co.recipient])  # found the instance's .sops.yaml
            doc = co.read("edge.sops.yaml")
            self.assertEqual(doc["desec_token"], OPERATOR_ENV["DESEC_TOKEN"])
            self.assertNotIn(OPERATOR_ENV["DESEC_TOKEN"], co.secrets("edge.sops.yaml").read_text())
            r = self.step(co, "Refuse to clobber unless asked")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(f"::error::{co.secrets('edge.sops.yaml')} exists; re-run with overwrite", r.stdout)

    def test_fill_missing_re_encrypts_the_instance_file_in_place(self):
        for co in self.checkouts():
            self.assertEqual(self.step(co, "Generate and encrypt", **OPERATOR_ENV).returncode, 0)
            before = co.read("edge.sops.yaml")
            # Run from the checkout's root, as the runbooks write it: unset needs no creation rule.
            co.sops("unset", str(co.secrets("edge.sops.yaml")), '["gatus_heartbeat_db_token"]')
            self.assertNotIn("gatus_heartbeat_db_token", co.read("edge.sops.yaml"))
            r = self.step(co, "Add the missing generated credentials")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("added gatus_heartbeat_db_token", r.stdout)
            after = co.read("edge.sops.yaml")
            self.assertEqual({k: v for k, v in after.items() if k != "gatus_heartbeat_db_token"},
                             {k: v for k, v in before.items() if k != "gatus_heartbeat_db_token"})
            self.assertEqual(co.recipients("edge.sops.yaml"), [co.recipient])

    def test_fill_missing_refuses_a_missing_file(self):
        for co in self.checkouts():
            r = self.step(co, "Add the missing generated credentials")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(f"::error::{co.secrets('edge.sops.yaml')} does not exist", r.stdout)

    def test_sops_from_the_checkout_root_finds_no_rule_for_the_instance(self):  # the trap init_secrets.py avoids
        for co in self.checkouts():
            r = co.sops("encrypt", "--filename-override", str(co.secrets("x.sops.yaml")), "/dev/stdin", stdin="a: 1\n", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("creation rules", r.stderr)


class RequireSops(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("INIT_SECRETS_TEST_REQUIRE_SOPS"), "only enforced in CI")
    def test_ci_has_sops_so_the_tests_above_cannot_skip(self):
        self.assertTrue(shutil.which("sops") and shutil.which("ssh-keygen"))


class Registry(unittest.TestCase):
    def test_the_full_generator_and_the_fill_mode_agree_on_the_key_set(self):
        src = SCRIPT.read_text()
        full = set(re.findall(r'^        "([a-z_]+)": ', src, re.M))  # operator keys written in main()
        self.assertEqual(full, set(init_secrets.OPERATOR_KEYS))
        self.assertEqual(set(init_secrets.GENERATED) & set(init_secrets.OPERATOR_KEYS + init_secrets.PKI_KEYS), set())
        self.assertEqual(len(OIDC_PAIR_KEYS), 8)
        self.assertEqual(set(OIDC_PAIR_KEYS) & (set(init_secrets.GENERATED) | set(init_secrets.OPERATOR_KEYS + init_secrets.PKI_KEYS)), set())
        self.assertIn("**oidc_client_pairs()", src)

    def test_the_core_keys_the_tenant_model_refuses_are_the_ones_init_secrets_owns(self):
        self.assertEqual(set(init_secrets.CORE_GENERATED), set(core_secret_keys.CORE_GENERATED_KEYS))
        core = (set(init_secrets.CORE_GENERATED) | set(init_secrets.OPERATOR_KEYS + init_secrets.PKI_KEYS + init_secrets.DB_TLS_KEYS
                                                       + init_secrets.PGBACKREST_DB_KEYS + init_secrets.CORE_HAND_KEYS
                                                       + init_secrets.LDAPS_KEYS)
                | {k + s for k in init_secrets.CORE_OIDC_CLIENT_KEYS for s in ("", "_pbkdf2")})
        self.assertEqual(set(core_secret_keys.core_keys()), core)
        tenant = set(FIXTURE_MODEL["owner_secrets"]) | {g["key"] for g in FIXTURE_MODEL["generated_secrets"]}
        self.assertEqual(set(core_secret_keys.core_keys()) & tenant, set())

    def test_the_webhooks_mcp_key_is_no_longer_generated(self):
        self.assertNotIn("webhooks_mcp_auth_key", init_secrets.GENERATED)

    def test_owner_keys_are_never_generated_or_required_by_fill_missing_but_are_known(self):
        for k in OWNER_KEYS:
            self.assertNotIn(k, init_secrets.GENERATED)
            self.assertNotIn(k, init_secrets.OPERATOR_KEYS + init_secrets.PKI_KEYS)
            self.assertIn(k, init_secrets.HAND_KEYS)
        self.assertEqual(set(COMMSGUN_GENERATED) - set(init_secrets.GENERATED), set())

    def test_the_retired_env_admin_keys_are_neither_generated_nor_known_nor_read(self):
        for k in RETIRED_ADMIN_KEYS:
            self.assertNotIn(k, init_secrets.GENERATED)
            self.assertNotIn(k, init_secrets.OPERATOR_KEYS + init_secrets.PKI_KEYS + init_secrets.HAND_KEYS)
        self.assertTrue(set(RETIRED_ADMIN_KEYS).isdisjoint(secret_keys.used_keys()))
        self.assertEqual(set(HBT_GENERATED) - set(init_secrets.GENERATED), set())

    def test_happybabytracker_generated_keys_are_filled_when_missing_and_kept_when_present(self):
        held = {**OLD, **{k: PEM for k in SMTP_TLS}, **{k: "fake" for k in [*init_secrets.GENERATED, *OIDC_PAIR_KEYS] if k not in HBT_GENERATED}}
        for present in ({}, {"happybabytracker_vapid_private_key": "vapid-OLD"}):
            written = {}
            with mock.patch.object(init_secrets, "run", return_value=yaml.safe_dump({**held, **present}).encode()), \
                    mock.patch.object(init_secrets, "encrypt_to", lambda doc, out: written.update(doc)), \
                    contextlib.redirect_stdout(io.StringIO()):
                init_secrets.fill_missing("unused.sops.yaml")
            self.assertEqual({k: written[k] for k in held | present.keys()}, {**held, **present})
            self.assertEqual(set(written) - set(held) - set(present), set(HBT_GENERATED) - set(present))
            self.assertTrue(set(RETIRED_ADMIN_KEYS).isdisjoint(written))
            if present:
                self.assertEqual(written["happybabytracker_vapid_private_key"], "vapid-OLD")

    def test_the_vapid_key_is_43_url_safe_characters_of_a_valid_p256_scalar(self):
        for _ in range(50):
            key = init_secrets.generate_vapid_private_key()
            self.assertRegex(key, r"^[A-Za-z0-9_-]{43}$")
            raw = base64.urlsafe_b64decode(key + "=")
            self.assertEqual(len(raw), 32)
            self.assertTrue(1 <= int.from_bytes(raw, "big") < P256_ORDER)
        self.assertIs(init_secrets.GENERATED["happybabytracker_vapid_private_key"], init_secrets.generate_vapid_private_key)

    def test_the_vapid_generator_rejects_zero_and_n(self):
        valid = (P256_ORDER - 1).to_bytes(32, "big")
        draws = [bytes(32), P256_ORDER.to_bytes(32, "big"), valid]
        with mock.patch.object(init_secrets.secrets, "token_bytes", side_effect=draws) as draw:
            key = init_secrets.generate_vapid_private_key()
        self.assertEqual(draw.call_count, 3)
        self.assertEqual(key, base64.urlsafe_b64encode(valid).rstrip(b"=").decode())

    def test_no_happybabytracker_secret_contains_a_quote_backslash_or_line_break(self):
        for k in HBT_GENERATED:
            for _ in range(50):
                self.assertIsNone(re.search(r"[\"'\\\r\n]", init_secrets.GENERATED[k]()), k)

    def test_the_full_generator_writes_every_certificate_set(self):
        src = SCRIPT.read_text()
        self.assertIn("**db_tls_pki()", src)
        self.assertIn("**pgbackrest_db_pki(", src)

    def test_every_secret_the_roles_use_is_generated_or_known(self):
        known = (set(init_secrets.GENERATED) | set(init_secrets.OPERATOR_KEYS) | set(init_secrets.PKI_KEYS)
                 | set(init_secrets.DB_TLS_KEYS) | set(init_secrets.PGBACKREST_DB_KEYS) | set(init_secrets.HAND_KEYS) | set(OIDC_PAIR_KEYS)
                 | set(SMTP_TLS))
        used = secret_keys.used_keys()
        self.assertTrue(used)
        self.assertEqual(used - known, set())



def fill_in_memory(held):
    """fill_missing against a decrypted document held in memory; openssl runs for real, sops is never called."""
    real, written = init_secrets.run, {}
    fake = lambda *cmd, stdin=None: yaml.safe_dump(held).encode() if cmd[0] == "sops" else real(*cmd, stdin=stdin)  # noqa: E731
    with mock.patch.object(init_secrets, "run", side_effect=fake), \
            mock.patch.object(init_secrets, "encrypt_to", lambda doc, out: written.update(doc)), \
            contextlib.redirect_stdout(io.StringIO()):
        init_secrets.fill_missing("unused.sops.yaml")
    return written


def adapted_b64decode(s):
    return base64.b64decode(s.replace(".", "+") + "=" * (-len(s) % 4))


class Sso(unittest.TestCase):
    def test_sso_generated_keys_are_filled_when_missing_and_kept_when_present(self):
        held = {**OLD, **{k: PEM for k in SMTP_TLS}, **{k: "fake" for k in init_secrets.GENERATED if k not in SSO_GENERATED}}
        written = fill_in_memory(held)
        self.assertEqual({k: written[k] for k in held}, held)
        self.assertEqual(set(written) - set(held), {*SSO_GENERATED, *OIDC_PAIR_KEYS})
        present = {"lldap_key_seed": "seed-OLD", "authelia_oidc_jwks_key": "jwks-OLD"}
        written = fill_in_memory({**held, **present})
        self.assertEqual({k: written[k] for k in present}, present)
        self.assertEqual(set(written) - set(held) - set(present), {*SSO_GENERATED, *OIDC_PAIR_KEYS} - set(present))

    def test_sso_secrets_are_64_url_safe_characters(self):
        for k in SSO_TOKENS:
            self.assertRegex(init_secrets.GENERATED[k](), r"^[A-Za-z0-9_-]{64}$", k)
        for k in init_secrets.OIDC_CLIENT_KEYS:
            self.assertRegex(init_secrets.oidc_client_pairs()[k], r"^[A-Za-z0-9_-]{64}$", k)

    def test_the_jwks_key_is_a_2048_bit_rsa_pkcs8_pem(self):
        pem = init_secrets.GENERATED["authelia_oidc_jwks_key"]()
        self.assertTrue(pem.startswith("-----BEGIN PRIVATE KEY-----\n"), "PKCS#8")
        text = subprocess.run(["openssl", "pkey", "-noout", "-text"], input=pem, capture_output=True, text=True, check=True, env=child_env()).stdout
        self.assertRegex(text, r"Private-Key: \(2048 bit")
        self.assertIn("publicExponent", text)

    def test_the_client_digest_has_authelias_pbkdf2_format_and_rederives(self):
        secret = "throwaway-value"
        a, b = init_secrets.pbkdf2_sha512_digest(secret), init_secrets.pbkdf2_sha512_digest(secret)
        self.assertNotEqual(a, b)
        for digest in (a, b):
            m = PBKDF2.match(digest)
            self.assertIsNotNone(m, digest)
            salt, key = adapted_b64decode(m[1]), adapted_b64decode(m[2])
            self.assertEqual((len(salt), len(key)), (16, 64))
            self.assertEqual(hashlib.pbkdf2_hmac("sha512", secret.encode(), salt, 310000, dklen=64), key)
        pairs = init_secrets.oidc_client_pairs()
        for k in init_secrets.OIDC_CLIENT_KEYS:
            m = PBKDF2.match(pairs[f"{k}_pbkdf2"])
            self.assertEqual(hashlib.pbkdf2_hmac("sha512", pairs[k].encode(), adapted_b64decode(m[1]), 310000, dklen=64), adapted_b64decode(m[2]), k)

    def test_a_client_pair_is_created_whole_and_a_half_pair_is_refused(self):
        held = {**OLD, **{k: PEM for k in SMTP_TLS}, **{k: "fake" for k in init_secrets.GENERATED}}
        written = fill_in_memory(held)
        self.assertEqual(set(written) - set(held), set(OIDC_PAIR_KEYS))
        key = init_secrets.OIDC_CLIENT_KEYS[0]
        for half in ({key: "plain-OLD"}, {f"{key}_pbkdf2": "$pbkdf2-sha512$OLD"}):
            with mock.patch.object(init_secrets, "run", return_value=yaml.safe_dump({**held, **half}).encode()), \
                    mock.patch.object(init_secrets, "encrypt_to") as enc, self.assertRaises(SystemExit) as e:
                init_secrets.fill_missing("unused.sops.yaml")
            enc.assert_not_called()  # the file is left untouched
            msg = str(e.exception.code)
            self.assertIn(key, msg)
            self.assertNotIn("OLD", msg)

    def test_no_sso_secret_contains_a_quote_backslash_or_line_break(self):
        for _ in range(20):
            values = {k: init_secrets.GENERATED[k]() for k in SSO_TOKENS} | init_secrets.oidc_client_pairs()
            for k, v in values.items():
                self.assertIsNone(re.search(r"[\"'\\\r\n]", v), k)


class SmtpTls(unittest.TestCase):
    """SSO P5: commsgun's app key for Authelia's notifier and the STARTTLS set of its SMTP listener (plan Task 1, Q3)."""

    def openssl(self, *args, stdin=None, check=True):
        return subprocess.run(["openssl", *args], input=stdin, capture_output=True, text=True, check=check, env=child_env())

    def held(self):
        return {**OLD, **{k: "fake" for k in [*init_secrets.GENERATED, *OIDC_PAIR_KEYS]}}

    def test_the_authelia_app_key_is_generated_like_the_other_app_keys(self):
        self.assertIn("commsgun_app_key_authelia", init_secrets.GENERATED)
        for _ in range(20):
            self.assertRegex(init_secrets.GENERATED["commsgun_app_key_authelia"](), r"^[A-Za-z0-9_-]{48}$")

    def test_the_set_is_the_commsgun_manifests_and_its_name_is_the_notifiers(self):
        self.assertEqual(init_secrets.tenant_tls_keys("commsgun_smtp_tls"), SMTP_TLS)
        self.assertEqual(init_secrets.TENANT_TLS_SETS["commsgun_smtp_tls"], SMTP_SERVER_NAME)
        sso_smtp = yaml.safe_load((instance.vars_dir() / "main.yml").read_text())["sso_smtp"]
        self.assertEqual(sso_smtp["tls_server_name"], SMTP_SERVER_NAME)

    def test_fill_missing_creates_the_smtp_tls_set_whole(self):
        held = self.held()
        written = fill_in_memory(held)
        self.assertEqual({k: written[k] for k in held}, held)  # nothing existing changed
        self.assertEqual(set(written) - set(held), set(SMTP_TLS))
        self.assertEqual(fill_in_memory({**held, **{k: written[k] for k in SMTP_TLS}}), {})  # a second run adds nothing

    def test_fill_missing_refuses_part_of_the_smtp_tls_set(self):
        for k in SMTP_TLS:
            part = {**self.held(), **{o: PEM for o in SMTP_TLS if o != k}}
            with mock.patch.object(init_secrets, "run", return_value=yaml.safe_dump(part).encode()), \
                    mock.patch.object(init_secrets, "encrypt_to") as enc, self.assertRaises(SystemExit) as e:
                init_secrets.fill_missing("unused.sops.yaml")
            enc.assert_not_called()
            self.assertIn("only part of the set", str(e.exception.code))
            self.assertNotIn("BEGIN", str(e.exception.code))

    def test_the_smtp_server_cert_chains_to_its_ca_and_names_the_notifier_server_name(self):
        s = init_secrets.tls_set_pki("commsgun_smtp_tls", init_secrets.TENANT_TLS_SETS["commsgun_smtp_tls"])
        self.assertEqual(set(s), set(SMTP_TLS))
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "ca.crt").write_text(s["commsgun_smtp_tls_ca_crt"])
        (d / "server.crt").write_text(s["commsgun_smtp_tls_server_crt"])
        v = self.openssl("verify", "-CAfile", str(d / "ca.crt"), "-verify_hostname", SMTP_SERVER_NAME, "-purpose", "sslserver",
                         str(d / "server.crt"), check=False)
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        self.assertNotEqual(self.openssl("verify", "-CAfile", str(d / "ca.crt"), "-verify_hostname", "other.invalid",
                                         str(d / "server.crt"), check=False).returncode, 0)
        san = self.openssl("x509", "-noout", "-ext", "subjectAltName", stdin=s["commsgun_smtp_tls_server_crt"]).stdout
        self.assertEqual(re.findall(r"(?:DNS|IP Address|email|URI):[^,\s]+", san), [f"DNS:{SMTP_SERVER_NAME}"])
        text = self.openssl("pkey", "-noout", "-text", stdin=s["commsgun_smtp_tls_server_key"]).stdout
        self.assertIn("prime256v1", text)
        pub = lambda pem, *a: self.openssl(*a, stdin=pem).stdout  # noqa: E731
        self.assertEqual(pub(s["commsgun_smtp_tls_server_key"], "pkey", "-pubout"),
                         pub(s["commsgun_smtp_tls_server_crt"], "x509", "-noout", "-pubkey"))
        self.assertNotEqual(s["commsgun_smtp_tls_ca_crt"], s["commsgun_smtp_tls_server_crt"])

    def test_the_full_generator_writes_the_smtp_tls_set(self):
        self.assertIn("commsgun_smtp_tls", init_secrets.TENANT_TLS_SETS)
        self.assertIn("for base, name in TENANT_TLS_SETS.items() for k, v in tls_set_pki(base, name).items()}", SCRIPT.read_text())


FIXTURE_MODEL = tenant_test_vars.with_model(tenant_model.load_vars(*instance.edge_vars_files()),
                                            tenant_test_vars.FIXTURE_REGISTRY)["edge_tenant_model"]
FIXTURE_TLS = [f"ok_files_smtp_tls_{m}" for m in tenant_model.TLS_MEMBERS]
FIXTURE_GENERATED = ["ok_internal_api_token", "ok_vapid_private_key", "ok_files_app_key_a", "authelia_client_secret_ok", "authelia_client_secret_ok_pbkdf2"]


class TenantSecrets(unittest.TestCase):
    """fill_missing with the fixture registry's tenants added to the core's keys."""

    def held(self):
        return {**OLD, **{k: PEM for k in SMTP_TLS}, **{k: "fake" for k in [*init_secrets.GENERATED, *OIDC_PAIR_KEYS]}}

    def fill(self, held):
        with mock.patch.multiple(init_secrets, **init_secrets.key_sets(FIXTURE_MODEL)):
            return fill_in_memory(held)

    def refused(self, held):
        with mock.patch.multiple(init_secrets, **init_secrets.key_sets(FIXTURE_MODEL)), \
                mock.patch.object(init_secrets, "run", return_value=yaml.safe_dump(held).encode()), \
                mock.patch.object(init_secrets, "encrypt_to") as enc, self.assertRaises(SystemExit) as e:
            init_secrets.fill_missing("unused.sops.yaml")
        enc.assert_not_called()
        return str(e.exception.code)

    def test_fixture_generated_secret_is_filled(self):
        held = self.held()
        written = self.fill(held)
        self.assertEqual({k: written[k] for k in held}, held)
        self.assertEqual(set(written) - set(held), {*FIXTURE_GENERATED, *FIXTURE_TLS})
        self.assertRegex(written["ok_internal_api_token"], r"^[A-Za-z0-9_-]{48}$")
        self.assertRegex(written["ok_files_app_key_a"], r"^[A-Za-z0-9_-]{36}$")
        m = PBKDF2.match(written["authelia_client_secret_ok_pbkdf2"])
        self.assertEqual(hashlib.pbkdf2_hmac("sha512", written["authelia_client_secret_ok"].encode(), adapted_b64decode(m[1]), 310000,
                                             dklen=64), adapted_b64decode(m[2]))
        owner = {"ok_admin_login", "ok_files_senders"}
        self.assertTrue(owner.isdisjoint(written))
        self.assertLessEqual(owner, set(init_secrets.key_sets(FIXTURE_MODEL)["HAND_KEYS"]))
        old = {"ok_internal_api_token": "tok-OLD"}
        again = self.fill({**held, **old})
        self.assertEqual(again["ok_internal_api_token"], "tok-OLD")  # never replaced
        self.assertEqual(self.fill({**held, **{k: written[k] for k in set(written) - set(held)}}), {})
        msg = self.refused({**held, "authelia_client_secret_ok": "plain-OLD"})
        self.assertIn("authelia_client_secret_ok", msg)
        self.assertNotIn("OLD", msg)

    def test_fixture_tls_set_is_created_whole(self):
        written = self.fill(self.held())
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "ca.crt").write_text(written["ok_files_smtp_tls_ca_crt"])
        (d / "server.crt").write_text(written["ok_files_smtp_tls_server_crt"])
        v = subprocess.run(["openssl", "verify", "-CAfile", str(d / "ca.crt"), "-verify_hostname", "smtp.ok-files.invalid",
                            "-purpose", "sslserver", str(d / "server.crt")], capture_output=True, text=True, env=child_env())
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        for k in FIXTURE_TLS:
            with self.subTest(k):
                msg = self.refused({**self.held(), **{o: PEM for o in FIXTURE_TLS if o != k}})
                self.assertIn("only part of the set", msg)
                self.assertNotIn("BEGIN", msg)


def _ldap_model():
    """The real instance plus the fixture LDAP tenant ok-ldap and its directory link."""
    v = tenant_model.load_vars(*instance.edge_vars_files())
    return tenant_test_vars.with_fixtures_beside_real(v, tenant_test_vars.LDAP_FIXTURE_REGISTRY)["edge_tenant_model"]


class DirectorySecrets(unittest.TestCase):
    """With an LDAP tenant: its bind password and the directory's LDAPS set, created whole; without one, neither."""

    def test_nothing_of_it_without_an_ldap_tenant(self):
        self.assertFalse([k for k in init_secrets.GENERATED if k.startswith("lldap_bind_password_")])
        self.assertNotIn("lldap_ldaps", init_secrets.TENANT_TLS_SETS)

    def test_fill_missing_adds_the_bind_password_and_the_ldaps_set(self):
        held = {**OLD, **{k: PEM for k in SMTP_TLS}, **{k: "fake" for k in [*init_secrets.GENERATED, *OIDC_PAIR_KEYS]}}
        with mock.patch.multiple(init_secrets, **init_secrets.key_sets(_ldap_model())):
            written = fill_in_memory(held)
        self.assertEqual(set(written) - set(held), {"ok_ldap_internal_api_token", "lldap_bind_password_ok_ldap", *init_secrets.LDAPS_KEYS})
        self.assertRegex(written["lldap_bind_password_ok_ldap"], r"^[A-Za-z0-9_-]{48}$")
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "ca.crt").write_text(written["lldap_ldaps_ca_crt"])
        (d / "server.crt").write_text(written["lldap_ldaps_server_crt"])
        v = subprocess.run(["openssl", "verify", "-CAfile", str(d / "ca.crt"), "-verify_hostname", "lldap", "-purpose", "sslserver",
                            str(d / "server.crt")], capture_output=True, text=True, env=child_env())
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        self.assertTrue(written["lldap_ldaps_server_key"].startswith("-----BEGIN PRIVATE KEY-----\n"))  # PKCS#8, as lldap reads it


if __name__ == "__main__":
    unittest.main()
