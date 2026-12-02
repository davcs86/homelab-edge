# Home-VM tenant kind (stage 5 phase 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: draft, not started, and gated.** The owner decided (2026-12-02) that this kind is built after split stage 6, in
repositories that do not exist yet. Task 0 is a hard gate. Paths below are written against the layouts the stage 4 and
stage 6 specs give those repositories; Task 0 re-checks them against the repositories as built.

**Goal:** A home app is one `home-tenant.yml` plus one `home_tenants` entry: validated as data, pinned by a reviewed pull
request, converged on a home VM, with its edge half generated, and with a database, mTLS service calls, backups and LDAP
available to it.

**Architecture:** The home repo owns the home schemas, a Python model and two roles. The model has two outputs: what the
home role renders, and an **edge view**, a small versioned document of plain data that the platform consumes without ever
parsing a home manifest. Each side generates the secrets it owns. Failure is isolated per tenant, as on the edge.

**Tech Stack:** Ansible (Jinja2), Python 3.13 (stdlib, PyYAML, jsonschema), JSON Schema 2020-12, Docker Compose 5.5.1,
Caddy, Authelia 4.39, lldap, Gatus, headscale, PostgreSQL 18 + PgBouncer, age, rrsync, GitHub Actions reusable workflows.

**Spec:** `docs/superpowers/specs/2026-12-02-home-vm-tenant-kind-design.md`. Also the stage 1 spec
(`2026-11-30-tenant-manifest-design.md`, the edge kind this mirrors) and the Hermes spec § 7.1.

**Repositories.** `HOME:` is `davcs86/homelab-node-home`, `EDGE:` is `davcs86/homelab-node-edge`, `CONFIG:` is the private
config repo. Fixtures and examples use `example.com` and invented names only.

## Global Constraints

- No owner value in `HOME:` or `EDGE:`, in tree or history: no domain, hostname, tailnet name, ID, key or address.
- The manifest is data. No tenant-authored Jinja or shell runs on the controller or as root on a host. An `exec` health
  check is an argument list run inside the tenant's own container.
- The platform never parses a home manifest. It reads the edge view, and, in the bump job only, the shared registry fields
  `name`, `source`, `manifest`, `images.<k>.pin`, `images.<k>.repository`.
- An instance with no `home_tenants` renders a byte-identical edge and needs no extra checkout, secret or alert.
- Every derived name uses the **instance** name (registry `name`), never the manifest's `name`.
- A published port binds the host's tailnet address only. Never `0.0.0.0`, never the LAN address.
- `docker_access` is the only capability, valid only on a host with `exclusive: true` and `grants: [docker_access]`.
- A volume, a database, a role or a backup is never removed because a tenant left the registry.
- Pin lines keep their exact form (EDGE-01); compose verbs, not container modules (EDGE-03); `env_file` needs no handler
  (EDGE-04); no `trusted_proxies` (EDGE-02); a pushed endpoint's key is a contract (EDGE-10).
- A secret never reaches a command line, a log or a commit; tasks that handle one set `no_log: true` and report problems
  by key name from a second task.
- Confinement uses Caddy's `abort`, as the staging VM rule does.
- Every task ends with a command and its expected output (Rule 6).

## Review Focus

Conditions the spec implies but states no pass condition for. Each has a step in the task that owns the code.

1. **A home host reboots.** Expected: its tenants, the health timer and the backup timer come back with no run. → Task 7 Step 1.
2. **One host is unreachable during a run over every host.** Expected: the other hosts converge, and the run fails at its
   end naming the host. → Task 6 Step 1.
3. **The home pin and the platform pin are out of step.** Expected: `check-instance` refuses before any deploy, naming
   both edge-view versions. → Task 3 Step 1.
4. **A registry edit moves a tenant to another host.** Expected: the old host brings it down as departed and keeps its
   volume; the run says the volume was left behind and where. → Task 7 Step 1.
5. **Nobody runs the home workflow for weeks.** Expected: a leaf certificate nearing expiry turns the tenant's heartbeat
   red with `cert-expiry` before it lapses. → Task 15 Step 1.

## Questions

| # | Question | Recommendation |
|---|---|---|
| Q1 | The address range for home tenant subnets (spec § 12.3) | `/28`s from `172.16.204.0/22`, beside the edge's range, so an address tells you the side |
| Q2 | The edge's cap for pulled home backups, in GiB (§ 12.4) | Owner supplies, from the droplet's free disk after the pgBackRest repo |
| Q3 | The system reserve subtracted from a host's `memory_mb` | 512 MiB, an instance value with that platform default |
| Q4 | Leaf certificate lifetime | 30 days, re-issued with 10 left, as instance values with those defaults |
| Q5 | Docker access: socket proxy or raw socket (§ 12.1) | Whatever Hermes's spike shows works; the proxy if it does |

---

### Task 0: Gate (hard stop)

- [ ] **Step 1:** Confirm stages 3, 4 and 6 are done: `HOME:` and `EDGE:` exist, `CONFIG:`'s callers run green from both, and
  `check-instance` exists. Record each repository's commit.
- [ ] **Step 2:** Confirm the Hermes H0 record exists (Hermes spec § 9) and read from it the answers to spec § 12 items 1
  and 2. If Hermes rewrites its own config file, stop: the spec needs a writable-file variant first.
- [ ] **Step 3:** The owner answers Q1–Q4. Record them here with dates.
- [ ] **Step 4:** Check every path in this plan against the repositories as built, and the spec's § 8 asks against what
  stages 3, 4 and 6 delivered. List each difference and amend this plan before Task 1.

---

## Phase K1: the edge view (`EDGE:`)

### Task 1: The edge view schema

**Files:**
- Create: `EDGE:schemas/edge-view.schema.json`, `EDGE:scripts/edge_view.py`, `EDGE:scripts/edge-view-test.py`,
  `EDGE:scripts/edge-view-fixtures/{valid.yml,…}`
- Modify: `EDGE:.github/workflows/ci.yml`

**Interfaces:**
- Produces: `edge_view.load(path: str | None, core: dict) -> dict`. `None` returns the empty view
  `{"edge_view": 1, "sites": [], "oidc_clients": [], "sso_groups": [], "role_groups": [], "ldap_binds": [], "monitors": [],
  "confined_nodes": [], "secrets": []}`. `core` is the instance's own names (edge tenants and core).
  `SUPPORTED_VERSIONS = {1}`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_no_view_is_the_empty_view(self):
    self.assertEqual(edge_view.load(None, CORE)["sites"], [])

def test_an_unsupported_version_is_refused_naming_both(self):
    with self.assertRaisesRegex(edge_view.Refused, r"edge_view 2.*supports \[1\]"):
        edge_view.load(fixture("version-2.yml"), CORE)

def test_an_unknown_key_is_refused(self): ...            # additionalProperties: false at every level

def test_a_name_the_edge_already_uses_is_refused_naming_both_owners(self):
    for case, owner in (("label-clash.yml", "edge tenant webhooks-mcp"), ("group-clash.yml", "core"),
                        ("client-clash.yml", "edge tenant commsgun")):
        with self.assertRaisesRegex(edge_view.Refused, owner):
            edge_view.load(fixture(case), CORE)

def test_an_upstream_must_be_a_tailnet_name_and_port(self):   # no IP literal, no path, no scheme
def test_a_site_label_is_one_dns_label_in_a_portal_zone(self): # zone in {private, public}
def test_a_confined_node_may_only_allow_declared_private_labels(self):
```

- [ ] **Step 2:** Run `python3 scripts/edge-view-test.py`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement the schema (the spec's § 6.2 sketch) and `load`.
- [ ] **Step 4:** Run it. Expected: PASS. Add the step to CI. **Step 5:** Commit: `feat(edge-view): schema and loader`.

### Task 2: The platform renders an edge view

**Files:**
- Modify: `EDGE:roles/stack/templates/{Caddyfile.j2,authelia-config.yml.j2,gatus-config.yaml.j2}`, the split-horizon
  names task, the model fact task, `EDGE:scripts/{caddy-routing-test.sh,authelia-config-test.py,gatus-config-test.py,portal-zones-test.py}`

**Interfaces:**
- Consumes: `edge_view.load` (Task 1). Produces: fact `edge_view` beside `edge_tenant_model`; client kind `public_web`;
  snippet `(confined_nodes)`.

- [ ] **Step 1: Write the failing tests**, each run twice: with no view, and with `valid.yml`.
  - No view: every rendered file equals the one rendered before this task (compare hashes).
  - Routing: a member's request to a view site reaches the mock upstream at the stated tailnet name and port; from
    outside the tailnet a private site is refused; a view site's access-log line holds no query string.
  - Confinement: from the confined node's address, a `POST` to its allowed heartbeat path gets `200`, a private name it
    declared in `allow` gets `200`, and every other host or path is dropped (curl exit 52). With the node absent from the
    tailnet, the Caddyfile validates and the deploy output names the node.
  - Authelia: a `public_web` client renders `public: true`, `token_endpoint_auth_method: none`, one redirect, scopes
    `openid profile email`, no `client_secret`; a view group renders an authorization policy; existing clients are unchanged.
  - Gatus: a `probe` monitor renders an endpoint named as given; a `pushed` monitor renders an external endpoint whose key
    is `<group>_<name>` with the stated interval and a token read from the named key.
  - Zones: a view site is in the split-horizon names; no view name is under `*.ts`.
- [ ] **Step 2:** Run the four tests. Expected: FAIL on the view cases, PASS on "no view".
- [ ] **Step 3:** Implement: loops over `edge_view` beside the loops over `edge_tenant_model`. `(confined_nodes)` generalises
  the staging VM rule's shape and is imported where it is.
- [ ] **Step 4:** Run the tests. Expected: PASS. **Step 5:** Commit: `feat(edge-view): sites, clients, monitors, confinement`.

### Task 3: `check-instance` and `init-secrets` use the view

**Files:**
- Modify: `EDGE:.github/workflows/{check-instance.yml,init-secrets.yml,deploy.yml}`, `EDGE:scripts/init_secrets.py`,
  `EDGE:scripts/init-secrets-test.py`, `EDGE:scripts/secret_keys.py`

**Interfaces:**
- Consumes: from `HOME:` at the caller's pinned commit, the command `python3 scripts/home_tenant_model.py edge-view
  --instance <dir>` printing the view as YAML on stdout, and `--edge-view-version` printing an integer (Task 4).

- [ ] **Step 1: Write the failing tests.** `init-secrets`: a view `secrets` entry of kind `oidc_pair` creates the pair
  whole; `token` creates one value; a second run changes nothing; a view with no entries creates nothing. Workflow test
  (the platform's existing workflow-shape test): the home checkout and the view step exist only under
  `if: <home section present>`; a home repo whose `--edge-view-version` is not in `SUPPORTED_VERSIONS` fails
  `check-instance` with a message naming both versions (Review Focus 3).
- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement. **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(edge-view): check-instance and init-secrets read it`.

---

## Phase K2: the home model (`HOME:`)

### Task 4: Schemas and the model's core

**Files:**
- Create: `HOME:schemas/{home-tenant-manifest.schema.json,home-registry.schema.json}`, `HOME:scripts/home_tenant_model.py`,
  `HOME:scripts/home-tenant-test.py`, `HOME:scripts/home-tenant-fixtures/`, `HOME:examples/instance-home/home-tenants/`

**Interfaces:**
- Consumes: the platform's interpolation and pattern code, imported from the platform checkout (never copied).
- Produces:
  - `build(instance_dir: str) -> Model`, raising `Refused(message)` that names the instance and field.
  - `Model.hosts: dict[str, Host]`, `Model.tenants: dict[str, Tenant]` keyed by instance.
  - `edge_view(model: Model) -> dict` (the Task 1 shape); `EDGE_VIEW_VERSION = 1`.
  - `required_flows(model: Model) -> list[dict]` with keys `src`, `dst`, `port` (Task 10).
  - CLI: `edge-view`, `--edge-view-version`, `flows`, `db-workloads`.

- [ ] **Step 1: Write the failing tests** on fixtures:

```python
def test_derived_names_use_the_instance(self):
    t = build(FIX).tenants["notes-staging"]
    self.assertEqual((t.project, t.sops_file, t.sso_group), ("notes-staging", "secrets/tenants/notes-staging.sops.yaml", "notes-staging"))
    self.assertEqual(t.heartbeat_key, "home_notes-staging-heartbeat")

def test_two_instances_of_one_manifest_share_nothing(self):
    a, b = (build(FIX).tenants[n] for n in ("notes", "notes-staging"))
    self.assertFalse({a.project, a.sops_file, a.sso_group} & {b.project, b.sops_file, b.sso_group})

def test_refusals(self):
    for case, msg in (("kind-edge", "kind"), ("needs-sso-issuer", "needs_sso_issuer"), ("staging-vm", "staging_vm"),
                      ("starttls-probe", "starttls"), ("adopt-volumes", "adopt_volumes"), ("host-port-in-manifest", "host_port"),
                      ("privileged", "privileged"), ("device", "devices"), ("docker-sock-mount", "volumes"),
                      ("unknown-host", "home_hosts"), ("second-tenant-on-exclusive-host", "exclusive"),
                      ("docker-access-on-shared-host", "docker_access"), ("docker-access-not-granted", "grants"),
                      ("memory-over-host", "memory_mb"), ("duplicate-host-port", "host_port"), ("subnet-overlap", "subnet")):
        with self.assertRaisesRegex(Refused, msg): build(fixture(case))

def test_a_disabled_route_emits_nothing(self):       # no site, no redirect, no probe, no published port
def test_a_public_web_client_has_no_secret_entry(self):
def test_the_edge_view_passes_the_platforms_schema(self):   # validates against EDGE:schemas/edge-view.schema.json
```

- [ ] **Step 2:** Run `python3 scripts/home-tenant-test.py`. Expected: FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit: `feat(home-tenant): schemas, model, edge view`.

### Task 5: References and rendered files

**Files:** Modify `HOME:scripts/home_tenant_model.py`, its test and fixtures.

**Interfaces:** Produces references `${home.<name>.url}`, `${database.url|direct_url|host|port|name|user|password}`,
`${consumes.<name>.url}`; `Tenant.files: list[RenderedFile]` with `service`, `path`, `content: bytes`, `uid`, `mode`.

- [ ] **Step 1: Write the failing tests.** A `files` entry with `{yaml: …}` renders valid YAML with references resolved and
  types kept; `{json: …}` and `{text: …}` likewise. `${home.llm.url}` resolves from `home_services`; a name not in the
  manifest's `needs`, or not defined by the instance, is refused naming it. A reference to another tenant is refused. A
  secret that would break a single-quoted env line is reported by key.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): references and rendered files`.

---

## Phase K3: hosts, the tenant role, health, secrets (`HOME:`)

### Task 6: Hosts, bootstrap play, workflow

**Files:** Create `HOME:roles/home_tenant_host/`, `HOME:playbooks/home-tenants.yml`, `HOME:.github/workflows/home-tenants.yml`;
modify the home example's inventory.

**Interfaces:** Produces inventory group `home_tenant_hosts`; variable `home_tenant_stage` (`bootstrap` | `full`); layout
`/opt/home/tenants/`; workflow input `host` (a name, or `all`).

- [ ] **Step 1: Write the failing tests** (the repo's playbook-shape test): the play imports `tailnet_host` and `docker`
  from the platform checkout and installs no `app-deploy` gate; the role asserts `ansible_memtotal_mb` is at least the
  host's `memory_mb` less 5%; with `host: all`, hosts run with `any_errors_fatal: false` and a final task fails the run
  naming each unreachable or failed host (Review Focus 2).
- [ ] **Steps 2–4:** FAIL, implement, PASS; `ansible-lint` and `--syntax-check` exit 0.
- [ ] **Step 5:** Commit: `feat(home-tenant): host role, bootstrap play, workflow`.

### Task 7: The `home_tenant` role

**Files:** Create `HOME:roles/home_tenant/{tasks,templates}/`, `HOME:scripts/home-tenant-stack-test.py`.

**Interfaces:** Consumes `Model` (Task 4), `RenderedFile` (Task 5). Produces, per tenant, compose project `<instance>` at
`/opt/home/tenants/<instance>/`, services named `<instance>-<service>`.

- [ ] **Step 1: Write the failing stack test** (Docker-in-Docker as the host, fixture tenants):
  - a healthy tenant and a tenant with a bad image digest on one host: the healthy one is up, the run fails at its end
    naming only the broken one;
  - a published port answers on the stand-in tailnet address and not on the host's other addresses;
  - a rendered file is mounted read-only with its uid and mode, and changing its content restarts only that service;
  - an env change needs no restart task (EDGE-04);
  - a tenant removed from the registry is brought down by directory name, and its volume still exists; the output names
    the volume left behind (Review Focus 4);
  - a directory under `tenants/` whose name is not a valid instance name stops the run before anything is removed;
  - after `docker restart` of the DinD host, every tenant is up again with no run (Review Focus 1);
  - an `aux_images` entry is present in `docker image ls` by digest and no container was started from it.
- [ ] **Steps 2–4:** FAIL, implement (the stage 1 role's order: validate all, secrets pre-flight, departed tenants, then
  the per-tenant loop with failure recorded, then the final failing task), PASS.
- [ ] **Step 5:** Commit: `feat(home-tenant): per-tenant compose projects with failure isolation`.

### Task 8: Health timer

**Files:** Create `HOME:roles/home_tenant_host/templates/{home-health.py.j2,home-health.service.j2,home-health.timer.j2}`;
modify the stack test.

- [ ] **Step 1: Write the failing tests** (the script run against fake `docker` and `curl` on `PATH`):

```python
self.assertEqual(pushed(), "success=true")
self.assertEqual(pushed(container="unhealthy"), "success=false&error=app")
self.assertEqual(pushed(http="down"), "success=false&error=llm")
self.assertEqual(pushed(exec_exit=3), "success=false&error=mcp-auth")     # fail_exit: [3]
self.assertEqual(pushed(exec_exit=7), "success=true")                     # other codes: could not tell
self.assertNotIn(TOKEN, argv_of("curl"))                                  # the token goes in on stdin
self.assertNotIn("sh", argv_of("docker")[:6])                             # exec is an argument list
```

- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): health timer`.

### Task 9: Home secrets generator

**Files:** Create `HOME:scripts/home_init_secrets.py`, its test, `HOME:scripts/home_secret_keys.py`,
`HOME:.github/workflows/home-init-secrets.yml`.

- [ ] **Step 1: Write the failing tests.** `fill_missing` creates each manifest's generated secrets, a database password
  per instance with a `database`, the home CA as a whole set, and a heartbeat token per instance; a second run changes
  nothing; it never writes an edge-owned key (an OIDC pair, an LDAP bind password); a missing owner-supplied secret is
  reported by key and fails the secret-key check.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): secrets generator`.

---

## Phase K4: policy and bumps

### Task 10: Required flows (`HOME:`, `EDGE:`)

**Files:** Modify `HOME:scripts/home_tenant_model.py` and its test; `EDGE:scripts/policy-test.sh`;
`EDGE:.github/workflows/check-instance.yml`.

- [ ] **Step 1: Write the failing tests.** `required_flows` yields, for the fixtures: edge → host on each enabled route's
  `host_port`; host → edge on 443; CI → host on 22. `policy-test.sh --flows <file>` adds each flow as an `accept` test;
  with one grant removed from the example policy it fails naming the flow.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): the policy is checked for needed flows`.

### Task 11: Bumps by instance (`EDGE:`)

**Files:** Create `EDGE:schemas/registry-shared.schema.json`; modify the bump script, its test and workflow.

- [ ] **Step 1: Write the failing tests** (the bump test's fake registry and git): the matrix lists home instances by
  instance name; a home instance's pull request pins its images and writes `home-tenants/<instance>/manifest.yml` from
  the images' source commit, byte for byte; two instances of one manifest get two pull requests and may sit on different
  commits; an entry with no `source` is skipped with a reason; the script never opens the manifest as YAML.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(bump): home instances`.

---

## Phase K5: database

### Task 12: DB host role (`HOME:`)

**Files:** Modify `HOME:roles/db_host/tasks/workloads.yml`, `templates/pgbouncer.ini.j2`, the role's test, its example.

- [ ] **Step 1: Write the failing tests.** A workload's `pool_size` renders in its PgBouncer line and defaults to the
  global value; `timescaledb` is created only for a workload listing it under `extensions`; a workload's password is
  read from the file its entry names. With the example's existing entries (each listing `timescaledb`), every rendered
  file and SQL statement equals the one rendered before this task.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(db-host): per-workload pool size, extensions, secret file`.

### Task 13: The `database` block, home kind (`HOME:`)

- [ ] **Step 1: Write the failing tests.** The model derives one workload per instance with a `database`: database
  `<instance>`, role with `-` as `_`, the tenant's host as client. Both URLs resolve, to ports 6432 and 5432. Flows gain
  host → DB host on both ports. Two instances derive two databases and roles. In the stack test, with a Postgres stand-in:
  the tenant's pre-flight passes with its role and fails that tenant only, with the instruction to run the DB host's
  workflow, when the role does not exist; `notes-staging`'s role cannot log in to `notes`'s database.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): database block`.

### Task 14: The `database` block, edge kind (`EDGE:`, `HOME:`)

- [ ] **Step 1: Write the failing tests.** `EDGE:` an edge fixture tenant with `database` resolves the same references; the
  platform's model emits its workload in the `db-workloads` shape Task 4's CLI prints; `check-instance` demands the flow
  edge → DB host on 5432 and 6432 only when such a tenant exists, and fails on the example policy until it is granted.
  `HOME:` the DB host's workflow reads the platform's workloads output beside the home model's.
- [ ] **Steps 2–4:** FAIL, implement, PASS. Docs: the edge onboarding runbook states that such a tenant depends on the home
  link. **Step 5:** Commit: `feat(tenant): database block for edge tenants`.

---

## Phase K6: mTLS

### Task 15: Home CA, leaves and bindings (`HOME:`)

- [ ] **Step 1: Write the failing tests.** Model: `provides` or `consumes` without `service_auth: mtls` is refused; an
  unbound `consumes`, a binding to an instance that does not provide that name, and a manifest naming an instance are
  each refused; the provider's allow-list is exactly the bound callers' leaf names; flows gain caller's host → provider's
  host on its `host_port`. Issuing (throwaway CA): a leaf's name is `<instance>-<service>`; a leaf with more than a
  third of its life left is not re-issued; one with less is. Stack test with a fixture server that checks the peer name:
  a bound caller gets `200`; an unbound tenant with a valid leaf is refused by the peer check; a client with no
  certificate fails the handshake. Health: a leaf inside its re-issue window adds the failing check `cert-expiry`
  (Review Focus 5).
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): mTLS service calls`.

---

## Phase K7: backups

### Task 16: Host backup timer and drill (`HOME:`)

- [ ] **Step 1: Write the failing tests** (the platform backup test's Docker-like tree): nothing is archived for a tenant
  whose registry `backup.enabled` is off; a SQLite snapshot under writes passes `integrity_check`; an archive is
  encrypted to the instance's recipients before it leaves the host; the drill restores into a scratch directory and
  compares; success pushes the host's backup heartbeat; a failed push to the backup host fails the unit and pushes nothing.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(home-tenant): volume backups and drill`.

### Task 17: Role `backup_host` (`HOME:`)

- [ ] **Step 1: Write the failing tests.** From `home_hosts`: one account per host, its key forced to `rrsync -wo` on its
  own directory; one edge account forced to `rrsync -ro` on the home-tenant archives only; a pruning timer over those
  archives; the role's task list never touches the existing edge account's home or `authorized_keys`; with the switch off
  nothing is rendered; below the free-space floor the role fails naming the figure.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(backup-host): accounts for home hosts and the edge's pull`.

### Task 18: The edge's pull (`EDGE:`)

- [ ] **Step 1: Write the failing tests.** With the feature off, nothing is rendered and no secret is required. On: the
  timer pulls into its own directory with the read-only key; a pull that would exceed the cap is skipped, exits non-zero
  and its heartbeat goes unpushed; the pulled files are never decrypted (the on-host key is not a recipient).
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(backup): pull home tenant archives under a cap`.

---

## Phase K8: lldap over the tailnet

### Task 19: LDAPS and bind accounts (`EDGE:`, `HOME:`)

- [ ] **Step 1: Write the failing tests.** `EDGE:` with no `ldap_binds`, the compose file and lldap's env equal those
  rendered before; with one, the LDAPS port is published on the edge's tailnet address only and `3890` is still not
  published; the SSO sync creates a read-only account per entry, never in an SSO group, its password set each deploy,
  and never deletes one. `HOME:` a manifest with `ldap: true` gets the URL, bind DN, password and CA path by reference,
  and the flow host → edge on the LDAPS port.
- [ ] **Steps 2–4:** FAIL, implement, PASS. **Step 5:** Commit: `feat(sso): lldap over the tailnet for home tenants`.

---

## Phase K9: prove it, document it

### Task 20: End to end on a throwaway host (owner and agent)

- [ ] **Step 1:** In `CONFIG:`, on a branch: one throwaway home host, the fixture tenants as two instances of one manifest,
  the policy grants `check-instance` asks for. Run, in order: the home generator, `init-secrets`, `deploy`, the DB host's
  workflow, the home workflow.
- [ ] **Step 2:** Show each of the spec's pass conditions 1–11 with its output. Record them in the spec, with no owner value.
- [ ] **Step 3:** Remove the fixtures from `CONFIG:`, deploy, and show the edge renders as before the branch and the
  throwaway host's tenants were brought down with their volumes left.

### Task 21: Docs

- [ ] **Step 1:** Write the home-tenant section of the onboarding runbook from the steps Task 20 ran: add, change, retire,
  roll back, move to another host. Update the home-side, alerts and secrets references, the config template's optional
  home section, and the context constitution (one seam: the edge view contract). One decisions entry.
- [ ] **Step 2:** Re-read each doc against the code. Commit: `docs: home tenants`.

Hermes then follows as the first real tenant, by its own plan (Hermes spec § 8, H2 and H3; this spec's pass condition 12).

## Not in this plan

- Migrating xstockstrat to a home tenant, or removing the `app-deploy` gate.
- Creating VMs, sizing the backup host's disk, generating the tailnet policy.
- The kit's packages that use these features.
- Hermes itself.
