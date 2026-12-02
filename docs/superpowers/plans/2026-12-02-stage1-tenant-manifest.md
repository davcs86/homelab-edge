# Stage 1: Tenant Manifest and Per-Tenant Compose Projects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An edge service is described by one manifest plus one registry entry and runs as its own Compose project; happybabytracker, webhooks-mcp and commsgun are migrated with no behaviour change.

**Architecture:** One pure-Python library (`scripts/tenant_model.py`) validates manifests and registry entries and builds a model. Ansible reaches it through a filter plugin; tests, `init_secrets.py` and `secret_keys.py` import it directly. Core templates (Caddyfile, Gatus, Authelia, DNS records, backup) loop over lists the model produces; a new `tenant` role renders and starts one Compose project per tenant.

**Tech Stack:** Ansible (ansible-core 2.22), Python 3 (PyYAML, jsonschema, unittest), Docker Compose, Caddy, Gatus, SOPS.

**Spec:** `docs/superpowers/specs/2026-11-30-tenant-manifest-design.md`

## Global Constraints

- CLAUDE.md rules 1-8 apply. No secret in a log, commit or `fail_msg`; any task touching a secret sets `no_log: true`.
- EDGE-01: never reformat a pin line in `inventories/prod/group_vars/all/versions.yml`.
- EDGE-02: no `trusted_proxies` and no `header_up X-Forwarded-*` in front of webhooks-mcp or commsgun.
- EDGE-03: restart with `docker compose -f <file> <verb> <svc>` and `changed_when: true`; no `community.docker` container module except `docker_compose_v2` for "up".
- EDGE-12: every Caddy rate-limit zone is prefixed with its site (tenant) name.
- Container ports 9100, 9101, 9200, 9201, 9202, 9203, 9210, 9212 are cross-repo contracts and stay literal.
- Tenant and link subnets are `/28`s inside `172.16.200.0/22`. Existing: `172.16.200.0/28` (commsgun), `172.16.200.16/28` (link `authelia-smtp`).
- Comments state constraints only, at most 2 lines (rule 7). Every new pin goes in `versions.yml` and `docs/versions.md` in the same change (rule 4).
- Every migration task ends with the owner running `deploy` (tailnet) and `verify`; paste their result in the PR.
- One PR per task. Commit messages follow the repo's `feat(...)`, `test(...)`, `docs(...)` style.

## Refinements to the spec (decided while planning; update the spec in Task 9)

- **Compose service names are `<tenant>-<service key>`** (for example `happybabytracker-api`), not the bare key. Env files then need no service-name substitution, EDGE-11's names survive, and runbook commands change only their `-f` path.
- **A link network is owned by the core project** and declared `external` by the tenant, with the explicit name `edge_<link>`. That is the name Docker already uses for `authelia-smtp`, so the network is never recreated.
- **Env equivalence is compared as Docker Compose parses the files**, not byte for byte, because the tenant role always single-quotes values and webhooks-mcp's file is unquoted today.
- commsgun already refuses `default_sender` not in `senders` (`api/internal/config/config.go`), so no commsgun code change is needed.

## Review Focus

1. A manifest that names a host port, host mount, `privileged`, `cap_add`, `network_mode: host` or uid 0: validation must refuse it and name the field. (Task 1)
2. Two tenants, or a tenant and a link, with overlapping subnets or the same host port: refused before any file is written. (Task 1)
3. A `${...}` reference to an undeclared secret, setting, route or another tenant: refused with the tenant and reference named, never a value. (Task 1)
4. A tenant whose image cannot start: the core and the other tenants still converge, and the play fails at the end naming the tenant. (Task 3)
5. A secret value containing `'`, `\`, CR or LF used in an env value: refused before the env file is written, naming the key only. (Task 3)

## File Structure

| File | Responsibility |
|---|---|
| `schemas/tenant-manifest.schema.json`, `schemas/tenant-registry.schema.json` | Normative shapes |
| `scripts/tenant_model.py` | Load, validate, resolve references, build the model |
| `filter_plugins/tenant.py` | Thin Ansible filters over the library |
| `tenants/<name>/manifest.yml` | One per tenant (moves to tenant repos in stage 4) |
| `inventories/prod/group_vars/all/tenants.yml` | `edge_tenants` registry and `edge_links` |
| `roles/tenant/` | Render and start one Compose project per tenant |
| `scripts/tenant-manifest-test.py` | Library and schema tests on fixtures |
| `scripts/tenant-fixtures/` | Fixture manifests and registry on `example.com` |
| `scripts/tenant-snapshot.py` | Capture and compare rendered output before and after a migration |
| `scripts/tenant-stack-test.py` | Starts fixture tenants with Docker; proves failure isolation |

---

### Task 1: Tenant model library and schemas

**Files:**
- Create: `schemas/tenant-manifest.schema.json`, `schemas/tenant-registry.schema.json`, `scripts/tenant_model.py`, `scripts/tenant-manifest-test.py`, `scripts/tenant-fixtures/{registry.yml,ok/manifest.yml,ok-mcp/manifest.yml,ok-files/manifest.yml}`
- Modify: `requirements.txt` (add `jsonschema`, pinned to the newest release at least 14 days old), `docs/versions.md` (one row, why), `.github/workflows/ci.yml` (lint job: run the new test)

**Interfaces:**
- Produces, in `scripts/tenant_model.py`:
  - `class TenantError(Exception)` with `.tenant: str` and `.message: str`; `str()` is `"<tenant>: <message>"`.
  - `load_vars(vars_dir: Path) -> dict` — the resolver every config test duplicates today (merge `*.yml`, render cross-references up to 10 passes).
  - `build(vars: dict, root: Path) -> dict` — validates everything, returns the model. Keys:
    - `tenants: list[dict]` each `{name, dir, subnet, ip_range, network, services, volumes, secret_keys, settings}`
    - `services` items: `{key, name, image, env, files, volumes, ports, depends_on, mem_limit, stop_grace_period, healthcheck, needs_sso_issuer, profile, addresses, links}` where `name` is `<tenant>-<key>` and `ports` is `[{host_port, container_port}]`
    - `routes: list[dict]` each `{tenant, name, zone, hostname, host_port, kind, path, body_limit, rate_limits, strip_sso_cookie, staging_vm, flush}`; `kind` is `proxy` or `mcp`; `staging_vm` is `deny` or `allow`; `rate_limits` items are `{zone, like, methods, paths}` with `zone` already `<tenant>_<name>`
    - `probes: list[dict]` each `{name, group, kind, url, method, interval, status, certificate_hours}`; `name` is `<tenant>-<probe>`; `group` is `public` or `edge`; `kind` is `http` or `starttls`
    - `oidc_clients: list[dict]` in the shape of `authelia_oidc_clients` items; `sso_groups: list[str]`; `lifespans: dict` for MCP clients that set one
    - `private_names: list[str]`; `backups: list[dict]` each `{tenant, volume, file, uid}` with `volume` the Docker volume name
    - `links: list[dict]` each `{name, network, subnet, ip_range, core_service, tenant, service, address}`
    - `generated_secrets: list[dict]` each `{key, kind, params}`; `owner_secrets: list[str]`; `oidc_pairs: list[str]`
  - `render(tenant: dict, secrets: Mapping, vars: dict) -> dict` — `{"env": {service name: {VAR: value}}, "files": [{path, content, uid, mode, service}]}`; raises `TenantError` naming the key when a secret is missing, fails its `pattern` or `min_length`, or contains `'`, `\`, CR or LF.
  - `secret_keys(root: Path, vars: dict) -> set[str]` — every SOPS key any tenant reads.
- Rules the code must implement:
  - Secret key default is `<tenant>_<name>` with `-` replaced by `_`; registry `secret_keys` overrides; OIDC web client secret is `authelia_client_secret_<tenant>` with twin `_pbkdf2`.
  - `ip_range` is the lower half of the subnet; a fixed address must be in the upper half.
  - A service on a link gets `gw_priority: 1` on the tenant's own network.
  - Volume Docker name is `adopt_volumes[<volume>]` if set, else `<tenant>_<volume>`.
  - OIDC client id is `<tenant>` for `web`, `<tenant>-<name>` for `mcp`; group is the tenant name.
  - `{json: ...}` env values serialise with `json.dumps(..., separators=(",", ":"), ensure_ascii=True)` then escape `'` as `'`; a value that is exactly one reference keeps its type.

- [ ] **Step 1: Write the fixtures.** `ok` has services `api` and `ui`, one public route with `rate_limits` `login` and `login_hourly`, a web OIDC client, a generated token secret, an owner secret with `pattern`, a boolean setting, a `backup` entry. `ok-mcp` has one service, a public `kind: mcp` route on `/mcp` and a private route with `staging_vm: allow`, an MCP OIDC client with `access_token: 5m`. `ok-files` has a `tls_set` secret, `files`, fixed `addresses`, a `provides`, a `profile` service and an object setting used in `{json: ...}`. `registry.yml` gives them subnets `172.16.201.0/28`, `.16/28`, `.32/28` and a link `172.16.201.48/28`.

- [ ] **Step 2: Write the failing tests** in `scripts/tenant-manifest-test.py` (unittest, like the other `scripts/*-test.py`):

```python
def test_builds_the_fixture_model(self):
    m = tenant_model.build(VARS, FIXTURES)
    self.assertEqual([t["name"] for t in m["tenants"]], ["ok", "ok-mcp", "ok-files"])
    self.assertEqual(m["tenants"][0]["services"][0]["name"], "ok-api")
    self.assertEqual(m["tenants"][0]["ip_range"], "172.16.201.0/29")

def test_zone_names_carry_the_tenant(self):          # EDGE-12
    self.assertEqual([z["zone"] for z in route("ok", "ui")["rate_limits"]], ["ok_login", "ok_login_hourly"])

def test_probe_and_client_names(self):
    self.assertIn("ok-ui-public", {p["name"] for p in M["probes"]})
    self.assertEqual({c["id"] for c in M["oidc_clients"]}, {"ok", "ok-mcp-claude"})

def test_secret_key_defaults_and_overrides(self): ...   # ok_internal_api_token; override honoured; authelia_client_secret_ok(+_pbkdf2)

def test_forbidden_fields_are_refused(self):
    for field in ("ports", "privileged", "cap_add", "network_mode", "devices", "pid", "ipc"):
        with self.assertRaisesRegex(tenant_model.TenantError, field): build_with(service_extra={field: ...})
    with self.assertRaisesRegex(tenant_model.TenantError, "user"): build_with(service_extra={"user": "0:0"})

def test_overlapping_subnets_and_duplicate_ports_are_refused(self): ...   # message names both tenants
def test_subnet_outside_the_range_is_refused(self): ...                   # 172.17.0.0/28 -> "172.16.200.0/22"
def test_unknown_and_foreign_references_are_refused(self): ...            # ${secret.nope}, ${route.nope.origin}, ${tenant.other...}
def test_fixed_address_must_be_in_the_upper_half(self): ...

def test_render_single_quote_safe(self):
    for bad in ("a'b", "a\\b", "a\nb", "a\rb"):
        with self.assertRaisesRegex(tenant_model.TenantError, "ok_internal_api_token") as e: render_with(bad)
        self.assertNotIn(bad, str(e.exception))

def test_json_env_matches_ansible_tojson(self): ...   # {"a":"x'y"} -> {"a":"x'y"}; a list reference stays a list
def test_secret_shape_checks(self): ...               # pattern, min_length; message names the key only
```

- [ ] **Step 3: Run** `python3 scripts/tenant-manifest-test.py`. Expected: FAIL, `ModuleNotFoundError: tenant_model`.
- [ ] **Step 4: Write the two schemas and `scripts/tenant_model.py`** to the interfaces above. Schema sets `additionalProperties: false` on services, so a forbidden field fails with its name.
- [ ] **Step 5: Run** the test. Expected: all pass. Run `yamllint -s .` and `ansible-lint`: clean.
- [ ] **Step 6: Commit** `feat(tenant): manifest schema and model library`.

### Task 2: Ansible glue and the snapshot tool

**Files:**
- Create: `filter_plugins/tenant.py`, `inventories/prod/group_vars/all/tenants.yml` (`edge_tenants: []`, `edge_links: []`), `scripts/tenant-snapshot.py`
- Modify: `ansible.cfg` (`filter_plugins = filter_plugins`), `playbooks/site.yml` (pre-task after "Load secrets"), `scripts/secret_keys.py`, `scripts/secrets-keys-test.py`

**Interfaces:**
- Consumes: `tenant_model.build`, `render`, `secret_keys`.
- Produces:
  - Filters `tenant_model` (`vars | tenant_model(playbook_dir ~ '/..')`) and `tenant_render` (`tenant | tenant_render(edge_secrets, vars)`).
  - Fact `edge_tenant_model`, set in `site.yml` pre-tasks, visible to every role.
  - `secret_keys.used_keys()` also returns `tenant_model.secret_keys(...)`.
  - `scripts/tenant-snapshot.py capture <out.json>` writes `{env, caddy, gatus, oidc_clients, sso_groups, private_names, backups, compose}` for the current tree; `scripts/tenant-snapshot.py diff <before.json> <after.json> [--allow <renames.yml>]` exits non-zero and prints each difference.
    - `env`: `{"<tenant>/<service>": {VAR: value}}` with fake secrets, read from env-file tasks in `roles/stack/tasks/main.yml` and from `tenant_render`, each parsed with the same dotenv rules as Compose.
    - `caddy`: per host, the handle body normalised (matcher and zone names replaced by placeholders unless listed in `--allow`).
    - `gatus`: endpoint name to `{url, group, conditions, interval}`.

- [ ] **Step 1: Write failing tests** in `scripts/tenant-manifest-test.py`: `test_empty_registry_builds_an_empty_model` (`build` on the real inventory returns empty lists), and in `scripts/secrets-keys-test.py`: `test_tenant_keys_are_counted` (fixture root: `ok_internal_api_token` is in `used_keys`).
- [ ] **Step 2: Run both.** Expected: FAIL.
- [ ] **Step 3: Implement** the filter plugin, the pre-task (`no_log: false`, the model holds no secret), the `used_keys` union and the snapshot tool.
- [ ] **Step 4: Run** the two tests, `ansible-playbook --syntax-check playbooks/site.yml`, and `python3 scripts/tenant-snapshot.py capture /tmp/a.json && python3 scripts/tenant-snapshot.py diff /tmp/a.json /tmp/a.json`. Expected: pass, and the diff prints nothing.
- [ ] **Step 5: Commit** `feat(tenant): filter plugin, model fact and snapshot tool`.

### Task 3: The `tenant` role

**Files:**
- Create: `roles/tenant/tasks/main.yml`, `roles/tenant/tasks/tenant.yml`, `roles/tenant/templates/compose.yml.j2`, `scripts/tenant-stack-test.py`
- Modify: `playbooks/site.yml` (role `tenant` after `stack`), `.github/workflows/ci.yml` (run the stack test in the job that has Docker, beside `sso-stack-test.py`)
- Modify: `roles/stack/tasks/main.yml` task "Start the stack": set `remove_orphans: true`, so a service that left the core compose file is removed from the core project before its tenant project starts

**Interfaces:**
- Consumes: `edge_tenant_model`, `tenant_render`.
- Produces on the edge: `{{ edge_root }}/tenants/<name>/compose.yml`, `<service name>.env` (0600), `files/...`; Compose project `<name>`.
- `compose.yml.j2` renders: `name: <tenant>`, the same `x-hardening` anchor as the core, per service `image`, `read_only: true`, `env_file`, `ports` as `127.0.0.1:<host>:<container>`, volumes, `mem_limit`, `stop_grace_period`, `depends_on`, `healthcheck`, `extra_hosts: ["{{ authelia_public_hostname }}:host-gateway"]` when `needs_sso_issuer`, `profiles` and `network_mode: none` and `restart: "no"` for a `profile` service, the tenant network with `ipam` subnet and `ip_range`, fixed `ipv4_address` and `gw_priority`, link networks as `external` with `name: edge_<link>`, adopted volumes as `external` with their `name`.
- `main.yml`: loop `include_tasks: tenant.yml` over tenants; each include is a `block`/`rescue` that appends the tenant name to `_tenant_failures`; a last task fails when the list is non-empty, with `msg` listing names only.
- `tenant.yml`, in order: directory; retire listed networks (`docker network rm`, ignoring "not found"); render under `no_log`; write env files and secret files; compose file; `community.docker.docker_compose_v2` up (`remove_orphans: true`); then for each service with `files`, the hash-compare restart: compare the SHA-256 of its files with `files.applied.sha256`, and on a difference `docker compose -f … restart <service name>`, wait for health, record the hash. This generalises "Commsgun SMTP TLS files, on disk and as applied" and "Restart commsgun-api on a TLS file change".

- [ ] **Step 1: Write the failing stack test** `scripts/tenant-stack-test.py`: render the fixture tenants' compose files and env files into a temp dir with `tenant_model`, using a small pinned public image for the services (reuse a pin already in `versions.yml`; add none), then:

```python
def test_compose_config_accepts_every_fixture(self): ...     # `docker compose config -q` exits 0
def test_env_values_survive_compose(self): ...               # `docker compose config --format json` environment == render()["env"]
def test_hardening(self): ...                                # read_only, cap_drop ALL, no-new-privileges, 127.0.0.1 publish, uid != 0
def test_a_broken_tenant_does_not_stop_the_others(self):
    # tenant "ok-mcp" gets a digest that does not exist; run the role's loop logic through
    # `ansible-playbook -c local` against a temp edge_root
    self.assertEqual(rc, 2); self.assertIn("ok-mcp", out); self.assertTrue(running("ok")); self.assertTrue(running("ok-files"))
def test_file_change_restarts_only_that_service(self): ...   # second run with a changed file: one restart, hash recorded
```

- [ ] **Step 2: Run** it. Expected: FAIL (no role).
- [ ] **Step 3: Implement** the role and template.
- [ ] **Step 4: Run** the stack test, `ansible-lint`, and syntax-check. Expected: pass. With an empty registry the role does nothing: `scripts/tenant-snapshot.py` capture on this branch equals the capture from `main`.
- [ ] **Step 5: Commit** `feat(tenant): per-tenant compose projects with failure isolation`.

### Task 4: Core templates consume the model

**Files:**
- Modify: `roles/stack/templates/Caddyfile.j2`, `roles/stack/templates/gatus-config.yaml.j2`, `roles/stack/templates/authelia-config.yml.j2`, `roles/stack/templates/compose.yml.j2` (link networks from `edge_tenant_model.links`), `roles/tailscale/tasks/main.yml` (`_names`), `roles/backup/templates/edge-backup.sh.j2`, `roles/backup/templates/edge-backup-verify.sh.j2`, `roles/backup/tasks/main.yml` (unit descriptions), `scripts/tls-check.py` callers if they list hostnames, `scripts/init_secrets.py`, `scripts/init-secrets-test.py`
- Modify the test harnesses so each merges the model into its vars: `scripts/gatus-config-test.py`, `scripts/portal-zones-test.py`, `scripts/authelia-config-test.py`, `scripts/caddy-routing-test.sh`, `scripts/edge-backup-test.py`

**Interfaces:**
- Consumes: `edge_tenant_model` (`routes`, `probes`, `oidc_clients`, `sso_groups`, `lifespans`, `private_names`, `backups`, `links`, `generated_secrets`, `owner_secrets`, `oidc_pairs`).
- Produces:
  - Caddyfile: inside `*.{{ public_zone }}` and `*.{{ private_zone }}`, one handle per tenant route. In the private zone, routes with `staging_vm: allow` render before `import deny_staging_vm`, the rest after. `kind: mcp` renders the body `bearer_mcp_body` renders today; `kind: proxy` renders `import deny_staging_vm` (public zone), the `rate_limit` block (a `<tenant>_general` zone plus the route's zones, values from `ratelimit[like]`), `request_body max_size` when `body_limit` is set, and `reverse_proxy 127.0.0.1:<host_port>` with the SSO-cookie `header_up` when `strip_sso_cookie`.
  - Gatus: one endpoint per probe, expanded in full (no reliance on YAML anchors across loops), alerting to ntfy.
  - Authelia: clients are `authelia_oidc_clients + edge_tenant_model.oidc_clients`; policies loop over `sso_groups + edge_tenant_model.sso_groups`; custom lifespans come from `edge_tenant_model.lifespans`.
  - `snapshot_as_app` takes the full Docker volume name as its first argument; core calls pass `edge_authelia-data`, `edge_lldap-data`.
  - `init_secrets.py`: `GENERATED`, `OIDC_CLIENT_KEYS`, `HAND_KEYS` and the whole-set groups are the core's constants plus what the model lists; `fill_missing` keeps its rules (never replace, sets created whole, half pairs refused).

- [ ] **Step 1: Write failing tests.** In each harness add one test proving the template consumes the model, using the fixture registry merged in: `test_fixture_route_renders_a_handle` (portal-zones), `test_fixture_probe_is_rendered` (gatus), `test_fixture_client_and_group_are_rendered` (authelia), `test_fixture_backup_line_is_rendered` (edge-backup), `test_fixture_generated_secret_is_filled` and `test_fixture_tls_set_is_created_whole` (init-secrets), and in `caddy-routing-test.sh` a case that a fixture public route proxies to its mock upstream and its login zone returns 429 at the limit.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** the template loops and the harness helper. Add the loops beside the hand-written tenant blocks; remove nothing yet.
- [ ] **Step 4: Run** every script in the `ci.yml` lint job plus the caddy job locally. Expected: pass. `scripts/tenant-snapshot.py diff main.json branch.json` prints nothing (the real registry is still empty).
- [ ] **Step 5: Commit** `feat(tenant): core templates render tenant routes, probes, clients and backups`.

### Task 5: Generic SMTP setting for Authelia

**Files:**
- Modify: `inventories/prod/group_vars/all/main.yml` (add `sso_smtp`), `roles/stack/templates/authelia-config.yml.j2`, the tasks in `roles/stack/tasks/main.yml` that write Authelia's env file and the SMTP CA under `authelia/config/certs`, `scripts/authelia-config-test.py`, `scripts/sso-stack-test.py`, `docs/runbooks/sso.md`

**Interfaces:**
- Produces inventory variable:

```yaml
sso_smtp:
  address: "{{ commsgun_smtp_address }}"
  port: 9203
  username: authelia
  password: "{{ edge_secrets.commsgun_app_key_authelia }}"
  sender: "{{ edge_secrets.commsgun_senders.authelia.default_sender }}"
  tls_server_name: "{{ commsgun_smtp_tls_server_name }}"
  ca_crt: "{{ edge_secrets.commsgun_smtp_tls_ca_crt }}"
```

  Authelia's template and tasks read only `sso_smtp.*`; no `commsgun_*` name remains in them.

- [ ] **Step 1: Write the failing test** `test_notifier_reads_only_sso_smtp` in `scripts/authelia-config-test.py`: the template source contains no `commsgun`, and rendering with a different `sso_smtp` (address `192.0.2.10`, port `2525`) yields `submission://192.0.2.10:2525`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `authelia-config-test.py`, `sso-stack-test.py`, `secrets-keys-test.py`. Expected: pass; the rendered Authelia config is byte-identical to `main`'s for the real inventory.
- [ ] **Step 5: Commit** `feat(sso): Authelia's notifier reads a generic SMTP setting`. Owner deploys; `verify` green.

### Task 6: Migrate happybabytracker

**Files:**
- Create: `tenants/happybabytracker/manifest.yml`
- Modify: `inventories/prod/group_vars/all/tenants.yml`, `inventories/prod/group_vars/all/main.yml` (remove `happybabytracker_*` variables, its `authelia_oidc_clients` entry and `sso_groups` item), `roles/stack/tasks/main.yml` (remove the block "Happybabytracker secrets and configuration" and its directory), `roles/stack/templates/compose.yml.j2` (remove both services, the network and the volume), `roles/stack/templates/Caddyfile.j2` (remove `@happybabytracker_ui`), `roles/stack/templates/gatus-config.yaml.j2` (remove both probes), `roles/backup/templates/*.j2` (remove its lines), `scripts/init_secrets.py` (remove its literals), `.github/workflows/verify.yml` (hostname from the model or a literal kept as is), `docs/runbooks/happybabytracker.md`
- Delete: `scripts/happybabytracker-config-test.py` and its `ci.yml` step, after Step 5

**Interfaces:**
- Registry entry (values are today's):

```yaml
- name: happybabytracker
  manifest: tenants/happybabytracker/manifest.yml
  images: {api: {pin: happybabytracker_api_image}, ui: {pin: happybabytracker_ui_image}}
  subnet: 172.16.200.32/28
  routes: {ui: {zone: public, label: happybaby, host_port: 9212}}
  settings: {npi_search: true, auth_mode: oidc}
  adopt_volumes: {data: edge_happybabytracker-data}
  retire_networks: [edge_happybabytracker]
```

- Manifest must reproduce: API env `INTERNAL_API_TOKEN`, `PUBLIC_ORIGIN`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, `NPI_SEARCH` (only when the setting is true), `AUTH_MODE`; UI env `INTERNAL_API_TOKEN`, `API_BASE_URL=http://happybabytracker-api:9210`, `ORIGIN`, `OIDC_ISSUER`, `OIDC_CLIENT_ID=happybabytracker`, `OIDC_CLIENT_SECRET`, `SESSION_SEAL_KEY`; secrets `internal_api_token` (min 32), `session_seal_key` (min 32), `vapid_private_key` (pattern `^[A-Za-z0-9_-]{43}$`); setting `auth_mode` enum `local|oidc|both`; route `ui` with `strip_sso_cookie`, rate limits `login` and `login_hourly` on `POST` to `/login /invite/* /reset/* /account /account/link-sso /admin/account/link-sso`; probes `ui-public` (`/healthz`, 200, certificate) and `api-public` (`/healthz/api`, 200); the UI's `needs_sso_issuer`, node health check on 9212, memory 96m and 192m, API `stop_grace_period: 30s`; backup `happybabytracker.db` uid 10001.

- [ ] **Step 1: Capture before:** on `main`, `python3 scripts/tenant-snapshot.py capture /tmp/hbt-before.json`.
- [ ] **Step 2: Write the manifest and registry entry; remove the hand wiring.**
- [ ] **Step 3: Move the assertions worth keeping** from `scripts/happybabytracker-config-test.py` into the manifest's own constraints, and list in the PR each assertion retired with the generic test that covers it.
- [ ] **Step 4: Run** `python3 scripts/tenant-snapshot.py capture /tmp/hbt-after.json && python3 scripts/tenant-snapshot.py diff /tmp/hbt-before.json /tmp/hbt-after.json`. Expected: no difference in env, Caddy behaviour, Gatus endpoints, OIDC client, backup lines. Run all CI scripts: pass.
- [ ] **Step 5: Update `docs/runbooks/happybabytracker.md`:** every `-f /opt/edge/compose.yml` for its services becomes `-f /opt/edge/tenants/happybabytracker/compose.yml`. Re-read the runbook against the code.
- [ ] **Step 6: Commit** `feat(tenant): happybabytracker as a tenant`. Owner deploys and runs `verify`. Confirm on the edge: `docker compose -f /opt/edge/tenants/happybabytracker/compose.yml ps` shows both healthy; the volume is `edge_happybabytracker-data`; both Gatus endpoints are healthy; the next backup and drill pass.

Rollback: revert the PR and deploy; the services return to the core project on the same volume.

### Task 7: Migrate webhooks-mcp

**Files:**
- Create: `tenants/webhooks-mcp/manifest.yml`
- Modify: as Task 6 for webhooks-mcp: registry; remove `webhooks_*` variables, its `edge_sites` entry, its OIDC client and group, `ratelimit.webhooks_mcp`, `body_limits.webhooks_mcp` and `webhooks_ingest`; the task "Webhooks-mcp secrets"; the compose service and volume; `@webhooks_ingest`; both probes; its name in `_names`; the hard-coded `webhooks-mcp` lifespan in `authelia-config.yml.j2`
- Delete: `scripts/webhooks-mcp-config-test.py` and its `ci.yml` step

**Interfaces:**
- Registry entry: subnet `172.16.200.48/28`; routes `mcp: {zone: public, label: webhooks-mcp, host_port: 9100}` and `ingest: {zone: private, label: webhooks, host_port: 9101}`; `adopt_volumes: {data: edge_webhooks-data}`.
- Manifest must reproduce: env `AUTH_MODE=oauth`, `OAUTH_ISSUER=${platform.sso_issuer}`, `OAUTH_RESOURCE=${route.mcp.origin}/mcp`, `INGEST_BASE_URLS` as `{json: {default: "${route.ingest.origin}"}}` (contract C4 and WM-09: the `default` key must exist); route `mcp` with `kind: mcp`, `path: /mcp`, rate limit `like: mcp`, `body_limit: 1MB`; route `ingest` with `staging_vm: allow`, `body_limit: 262144`; MCP OIDC client `claude` with scopes `[webhooks-mcp, offline_access]` and `access_token: 5m`; probes `portal-requires-auth` (POST `/mcp`, 401, public) and `ingest-private` (`/healthz`, 200); `needs_sso_issuer`; memory 192m; no backup entry (none exists today).
- Accepted renames, to list in `renames.yml` and the PR: Gatus `webhooks-ingest-private` becomes `webhooks-mcp-ingest-private` (new history); Caddy matcher and zone names. Authelia's custom lifespan `webhooks-mcp` is renamed after the client id, `webhooks-mcp-claude`, with the same values.

- [ ] **Step 1: Capture before.**
- [ ] **Step 2: Write manifest and registry entry; remove the hand wiring.**
- [ ] **Step 3: Run** the snapshot diff with `--allow renames.yml`. Expected: only the listed renames. `caddy-routing-test.sh` still proves: `/mcp` and its RFC 9728 metadata path are public and anything else on the host is 404; the ingest answers the staging VM while every other private name refuses it; the body caps hold. All CI scripts pass.
- [ ] **Step 4: Commit** `feat(tenant): webhooks-mcp as a tenant`. Owner deploys and runs `verify`; the Webhooks MCP connector still lists events.

### Task 8: Migrate commsgun

**Files:**
- Create: `tenants/commsgun/manifest.yml`
- Modify: registry and `edge_links`; remove `commsgun_*` variables (keeping what `sso_smtp` needs as literals), the block "Commsgun secrets and configuration", `roles/stack/templates/commsgun-config.json.j2`, the two TLS-restart tasks, the three compose services, the `commsgun` network, both Caddy handles, five probes, its backup lines, its name in `_names`; `docs/runbooks/commsgun.md`; `secrets/README.md`
- Delete: `scripts/commsgun-config-test.py` and its `ci.yml` step

**Interfaces:**
- Registry entry:

```yaml
- name: commsgun
  manifest: tenants/commsgun/manifest.yml
  images: {api: {pin: commsgun_api_image}, ui: {pin: commsgun_ui_image}}
  subnet: 172.16.200.0/28
  routes:
    ui: {zone: public, label: commsgun, host_port: 9202}
    enqueue: {zone: private, label: comms, host_port: 9200}
  secret_keys: {resend_api_key: resend_api_key}
  extra_secrets: [app_key_xstockstrat, app_key_xstockstrat_staging, app_key_ops, app_key_authelia]
  settings:
    auth_mode: oidc
    config: {apps: [...one entry per app, keys and senders by reference...], providers: {email: {name: resend, per_minute: 60, per_day: 100}, sms: null}}
  adopt_volumes: {data: edge_commsgun-data}
  retire_networks: [edge_commsgun]
edge_links:
  - {name: authelia-smtp, subnet: 172.16.200.16/28, core_service: authelia, tenant: commsgun, provides: smtp, address: 172.16.200.26}
```

- `sso_smtp.address` becomes the literal `172.16.200.26`, and `tls_server_name` the literal `smtp.commsgun.invalid`.
- Manifest must reproduce: API env `COMMSGUN_CONFIG` as `{json: "${setting.config}"}` with key order `apps` then `providers` and, per app, `id`, `key`, `channels`, then `smtp_submission` and `send_window_seconds` when present; `RESEND_API_KEY`, `ADMIN_API_TOKEN`, `AUTH_MODE`, `ENQUEUE_ADDR=172.16.200.10:9200`, `ADMIN_ADDR=172.16.200.10:9201`, `SMTP_ADDR=172.16.200.26:9203`, `SMTP_TLS_CERT_FILE=/smtp-tls/server.crt`, `SMTP_TLS_KEY_FILE=/smtp-tls/server.key`; UI env as today; `files` for the certificate (uid 10001, 0444) and key (uid 10001, 0400) mounted at `/smtp-tls`; `addresses` `172.16.200.10` on the tenant network and `172.16.200.26` on the link; `provides: {smtp: {service: api, port: 9203}}`; the `admin` profile service; route `ui` with login zones on `POST /login /account` and `strip_sso_cookie`; route `enqueue` with `body_limit: 262144`; probes `backlog`, `api-private`, `ui-public` (certificate), `smtp` (`starttls`, certificate 720h); object secret `senders` with a JSON Schema for the shape checks a schema can express; `tls_set` `smtp_tls`.

- [ ] **Step 1: Capture before.**
- [ ] **Step 2: Write the manifest, registry entry and link; remove the hand wiring.**
- [ ] **Step 3: Add the test** `test_commsgun_config_json_equals_todays` to `scripts/tenant-manifest-test.py`: render `COMMSGUN_CONFIG` from the real manifest and registry with fake secrets, parse it, and compare it as JSON with the parsed string `commsgun-config.json.j2` produced on `main` for the same inputs (commit that string as a fixture in this PR, generated in Step 1). Equality is as parsed JSON, not bytes: Jinja's `tojson` sorts keys, spaces separators and escapes `<`, `>` and `&`, and commsgun parses the value, so key order and spacing carry no meaning.
- [ ] **Step 4: Run** the snapshot diff and all CI scripts. Expected: env identical; Caddy and Gatus identical in behaviour and names; the link network keeps the name `edge_authelia-smtp`.
- [ ] **Step 5: Update `docs/runbooks/commsgun.md`** (`-f /opt/edge/tenants/commsgun/compose.yml`, including the `commsgun-admin` CLI lines) and `secrets/README.md`.
- [ ] **Step 6: Commit** `feat(tenant): commsgun as a tenant`. Owner deploys and runs `verify`. Confirm: a password-reset mail from Authelia arrives; the `commsgun-smtp` probe is healthy; `docker network inspect edge_authelia-smtp` shows only Authelia and `commsgun-api`.

### Task 9: Documentation, constitution and tenant-repo anchors

**Files:**
- Modify here: `docs/runbooks/onboard-service.md` (the edge-tenant path: write a manifest, add a registry entry, `init-secrets` fill_missing, deploy), `docs/context-constitution.md` (rewrite EDGE-05, EDGE-07 as generated, EDGE-11; add one seam: the manifest is data, the model library is the only reader), `docs/decisions.md` (one entry: per-tenant projects, core-owned links), `CLAUDE.md` (context guide rows), `README.md`, `docs/superpowers/specs/2026-11-30-tenant-manifest-design.md` (the refinements listed at the top of this plan)
- Modify in tenant repos (docs only, one PR each, opened once the repo is attached with write access):
  - `davcs86/commsgun` `docs/context-constitution.md`: the evidence path `roles/stack/templates/Caddyfile.j2` for `@commsgun_enqueue` becomes `tenants/commsgun/manifest.yml` (route `enqueue`).
  - `davcs86/webhooks-mcp` `docs/context-constitution.md` lines citing `roles/stack/templates/Caddyfile.j2`: point at `tenants/webhooks-mcp/manifest.yml`; `docs/contracts.md` C8: unchanged values, add where the edge now declares them.
  - `davcs86/happybabytracker` `CLAUDE.md` rule 1: the env contract is now declared in `tenants/happybabytracker/manifest.yml`.

- [ ] **Step 1: Write the docs.** Re-read every doc touched in Tasks 5-8 against the code (CLAUDE.md "Teardown").
- [ ] **Step 2: Run** `yamllint -s .` and the context-map checks in CI. Expected: pass.
- [ ] **Step 3: Remove the `retire_networks` entries** from the registry once the three deploys have run, and the code path if nothing else uses it.
- [ ] **Step 4: Commit** `docs(tenant): onboarding, constitution and decisions for tenant manifests`; open the three tenant-repo PRs.

## Pass conditions (from the spec, section 7)

For each of Tasks 6-8, in the PR: the snapshot diff output; `ci` green; the owner's `deploy` and `verify` results; the tenant's Gatus endpoints healthy; the next backup and restore drill passing. Task 3's stack test is the standing proof that a broken tenant leaves the core healthy.
