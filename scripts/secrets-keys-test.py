#!/usr/bin/env python3
"""Fails when the roles read a key that the committed secrets/edge.sops.yaml does not hold (the cause of deploy #11)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_keys  # noqa: E402


def tree(files):
    d = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return d


class Extraction(unittest.TestCase):
    def test_dotted_subscript_and_loop_forms(self):
        d = tree({
            "roles/a/tasks/main.yml": "x: '{{ edge_secrets.alpha_token }}'\ny: \"{{ edge_secrets['beta_key'] }}\"\nz: {{ edge_secrets[ \"gamma\" ] }}\n",
            "roles/b/tasks/main.yml": "c: '{{ edge_secrets[item.key] }}'\nloop:\n  - {name: ca.crt, key: pki_ca_crt, mode: '0644'}\n  - {name: s.key, key: pki_server_key}\n",
            "playbooks/p.yml": "- community.sops.load_vars:\n    name: edge_secrets\n",
            "roles/c/templates/t.j2": "{{ edge_secrets.from_template }}",
        })
        self.assertEqual(secret_keys.used_keys(d), {"alpha_token", "beta_key", "gamma", "pki_ca_crt", "pki_server_key", "from_template"})

    def test_password_keys_named_in_group_vars_and_roles(self):
        d = tree({
            "inventories/prod/group_vars/all/main.yml": "w:\n  - {role: a, password_key: db_role_a_password}\n",
            "roles/x/tasks/main.yml": "l: \"{{ [{'role': 'admin', 'password_key': 'db_role_admin_password'}] }}\"\n",
        })
        self.assertEqual(secret_keys.used_keys(d), {"db_role_a_password", "db_role_admin_password"})

    def test_gate_keys_named_in_the_inventory(self):
        d = tree({"inventories/prod/hosts.yml": "h:\n  gate_sops_key: app_gate_x_staging_public_key\n"})
        self.assertEqual(secret_keys.used_keys(d), {"app_gate_x_staging_public_key"})

    def test_registry_keys_read_by_a_template_loop(self):
        d = tree({
            "inventories/prod/group_vars/all/main.yml": "reg:\n  - {id: a, key: reg_key_a}\n  - id: b\n    key: reg_key_b\nother:\n  - {key: not_read}\n",
            "roles/a/templates/c.j2": "{%- for app in reg %}{{ edge_secrets[app.key] | tojson }}{% endfor %}",
        })
        self.assertEqual(secret_keys.used_keys(d), {"reg_key_a", "reg_key_b"})

    def test_same_named_registries_in_several_inventory_files_are_united(self):
        d = tree({
            "inventories/prod/group_vars/all/main.yml": "reg:\n  - {id: a, key: reg_key_a}\n",
            "inventories/prod/group_vars/apps/main.yaml": "reg:\n  - {id: b, key: reg_key_b}\n",
            "inventories/prod/group_vars/zz/main.yml": "reg:\n  - {id: c, key: reg_key_c}\n",
            "roles/a/templates/c.j2": "{% for app in reg %}{{ edge_secrets[app.key] }}{% endfor %}",
        })
        self.assertEqual(secret_keys.used_keys(d), {"reg_key_a", "reg_key_b", "reg_key_c"})

    def test_a_registry_no_template_loops_over_is_ignored(self):
        d = tree({
            "inventories/prod/group_vars/all/main.yml": "reg:\n  - {id: a, key: reg_key_a}\n",
            "roles/a/templates/c.j2": "{% for app in other %}{{ edge_secrets[app.key] }}{% endfor %}{{ reg }}",
        })
        self.assertEqual(secret_keys.used_keys(d), set())

    def test_key_entries_in_files_that_do_not_index_by_item_key_are_ignored(self):
        d = tree({"roles/a/tasks/main.yml": "- {name: x, key: unrelated_thing}\nvalue: '{{ edge_secrets.real }}'\n"})
        self.assertEqual(secret_keys.used_keys(d), {"real"})

    def test_tenant_keys_are_counted(self):
        fixtures = Path(__file__).resolve().parent / "tenant-fixtures"
        platform = ("public_zone: public.example.com\nprivate_zone: private.example.com\n"
                    "gatus_port: 8081\nauthelia_port: 9091\nlldap_ui_port: 17170\n"
                    "ratelimit: {login: {events: 5, window: 1m}, login_hourly: {events: 30, window: 1h}, mcp: {events: 120, window: 1m}}\n"
                    "authelia_public_hostname: auth.public.example.com\nheadscale_hostname: hs.example.com\n"
                    "status_private_hostname: status.private.example.com\nntfy_private_hostname: ntfy.private.example.com\n"
                    "lldap_ui_private_hostname: lldap.private.example.com\nedge_sites: []\nauthelia_oidc_clients: []\nsso_groups: []\n")
        d = tree({"inventories/prod/group_vars/all/platform.yml": platform,
                  "inventories/prod/group_vars/all/tenants.yml": (fixtures / "registry.yml").read_text(),
                  **{f"{n}/manifest.yml": (fixtures / n / "manifest.yml").read_text() for n in ("ok", "ok-mcp", "ok-files")}})
        used = secret_keys.used_keys(d)
        self.assertIn("ok_internal_api_token", used)
        self.assertTrue({"ok_admin_login", "authelia_client_secret_ok_pbkdf2", "ok_files_smtp_tls_ca_crt"} <= used)

    def test_other_file_types_are_ignored(self):
        d = tree({"roles/a/README.md": "edge_secrets.documented_only", "roles/a/tasks/main.yml": "x: 1\n"})
        self.assertEqual(secret_keys.used_keys(d), set())


class Repository(unittest.TestCase):
    def test_the_extractor_still_sees_every_form_in_the_real_roles(self):
        used = secret_keys.used_keys()
        self.assertIn("gatus_heartbeat_db_token", used)   # dotted
        self.assertTrue({"pgbackrest_tls_ca_crt", "pgbackrest_tls_server_crt", "pgbackrest_tls_server_key"} <= used)  # edge_secrets[item.key]
        self.assertIn("db_role_xstockstrat_production_password", used)  # password_key in group_vars
        self.assertTrue({"commsgun_app_key_xstockstrat", "commsgun_app_key_xstockstrat_staging", "commsgun_app_key_ops"} <= used)  # model
        # {% for client in authelia_oidc_clients %}…edge_secrets[client.key]: the registry-loop form's one reader
        self.assertTrue({"authelia_client_secret_xstockstrat_web_pbkdf2", "authelia_client_secret_xstockstrat_staging_web_pbkdf2"} <= used)

    def test_every_key_the_roles_read_is_in_the_committed_file(self):
        missing = secret_keys.used_keys() - secret_keys.file_keys()
        self.assertEqual(missing, set(),
                         f"secrets/edge.sops.yaml lacks {sorted(missing)}: run Actions -> init-secrets with fill_missing "
                         "(generated credentials) or add the operator value by hand; see secrets/README.md")

    def test_a_file_without_the_db_token_is_reported(self):
        """The failure this check exists for: the file from before PR #20."""
        old = tree({"secrets/edge.sops.yaml": "".join(f"{k}: ENC[x]\n" for k in sorted(secret_keys.file_keys() - {"gatus_heartbeat_db_token"})) + "sops: {}\n"})
        self.assertIn("gatus_heartbeat_db_token", secret_keys.used_keys() - secret_keys.file_keys(old / "secrets/edge.sops.yaml"))


if __name__ == "__main__":
    unittest.main()
