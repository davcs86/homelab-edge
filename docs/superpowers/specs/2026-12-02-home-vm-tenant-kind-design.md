# Home-VM tenant kind (platform split, stage 5 phase 2)

Status: draft for owner approval; planning only, nothing is implemented. Date: 2026-12-02.

Builds on `2026-11-30-tenant-manifest-design.md` (stage 1, the "edge kind"), `2026-12-02-platform-and-config-repos-design.md`
(stage 4), `2026-12-02-tenant-kit-and-template-design.md` (stage 5, the "kit spec") and `2026-12-02-home-repo-design.md`
(stage 6). Its first tenant is Hermes: `2026-11-25-hermes-agent-local-llm-design.md` § 7.1 (R1–R14) is an input. Open: § 12.

## 1. Intent

Give an app that runs on a home VM the same treatment an edge tenant gets: one manifest, one registry entry, validated as
data, pinned by a reviewed pull request, converged by Ansible, isolated when it fails. Today a home app is wired by hand in
several places (`edge_sites`, `db_workloads`, the core OIDC client list, the Gatus template, the policy) and deployed by its
own repo's CI through a gate. A third-party app with no repo, such as Hermes, has no path at all.

## 2. Decisions the owner made (2026-12-02)

| # | Decision |
|---|---|
| D1 | The manifest is `home-tenant.yml`; the registry is `home_tenants` (mirrors `edge-tenant.yml`, `edge_tenants`) |
| D2 | **Pinned and converged**, like the edge kind: a bump pull request pins a digest in the config repo, a workflow converges the host, merging deploys nothing. The `app-deploy` gate stays only for xstockstrat |
| D3 | **Hosts are shared by default, exclusive on demand.** The registry names each tenant's host. A tenant with Docker access must be alone on its host |
| D4 | Version 1 includes a **`database` block**, **`service_auth: mtls`** and **volume backups** |
| D5 | Backups go to **both** the home backup host and the edge |
| D6 | **One manifest may run as several instances** (for example staging and production) |
| D7 | The home manifest's schema and model live in **`homelab-node-home`**; the edge deploy reads them from there |
| D8 | mTLS trusts **one home CA per instance** |
| D9 | Built **after stage 6**, in the new repos |
| D10 | A tenant may have **no source repo**: its manifest is written in the config repo and the bump job skips it (Hermes; stage 2 already allows it) |
| D11 | The backup host's accounts are managed by a small switchable role **`backup_host`** in the home repo |
| D12 | The **`database` block exists for both kinds**: an edge tenant may use the home Postgres too |
| D13 | A home tenant may use **`ldap: true`**, reaching lldap **over the tailnet** |

## 3. Goals, non-goals, anti-goals

Goals

- A home tenant is one manifest plus one registry entry. Adding one touches no role or template in any public repo.
- Its edge half (names, login clients, groups, probes, heartbeat, confinement) is generated, not hand-wired.
- A tenant that fails to start stops neither its host's other tenants nor the edge.
- The public repos hold no owner value: every name, address and ID is in the private config repo.
- An instance with no home tenants deploys and verifies exactly as before, with no extra checkout, secret or alert.
- Hermes's requirements R1–R14 are met (§ 10).

Non-goals

- Migrating xstockstrat. It keeps `edge_sites`, `db_workloads` and the gate. Its migration is a later design.
- Creating VMs. A host is created by hand (`pve-setup.py`) and bootstrapped as today; the kind takes it from there.
- Generating the tailnet policy. It stays hand-written; the kind checks it (§ 6.9).
- GPU or other devices. The model host is infrastructure, not a tenant (Hermes spec H17).
- A second database engine, or a tenant-owned Postgres server. `database` means a database on the home Postgres host.
- Resizing or replacing the backup host's disk (a 16G stopgap today). The owner sizes it; the role only manages accounts.
- The kit's use of these features (its `database` and `rpc` packages). The kit spec owns that.

Anti-goals

- Executing tenant-authored Jinja or shell on the controller or as root on the host. The manifest is data.
- A tenant able to claim a host path, a capability, a device, or a port it was not given by the registry.
- A home tenant able to reach an edge name, another tenant or a database it did not declare and the owner did not grant.
- Two repositories that each parse the other's manifests. Each side reads only its own (§ 6.2).
- Dropping a database or deleting a volume because a tenant left the registry.

## 4. Approaches

**Deploy model.** Pinned and converged (chosen, D2) against the gate's push from the app's CI. The gate cannot serve an
app without a repo and keeps the pin outside the reviewed config. Offering both per tenant was rejected: two deploy
paths to keep consistent in pins, rollback and health.

**Hosts.** Shared by default (chosen, D3) against one VM per tenant (each small app costs a VM) and one shared VM
(a tenant with Docker access would expose the others).

**Where the home model lives.** In the home repo (chosen, D7) against the platform repo. The cost of D7 is that the edge
deploy depends on a second pinned repo. § 6.2 bounds that cost with a narrow contract (author's call):

| | Shape | Trade-off |
|---|---|---|
| **Edge view (chosen)** | The home model emits a small, versioned document of plain data; the platform consumes it and never sees a manifest | One contract to keep stable. The platform stays free of home concepts |
| Platform imports the home model | The edge deploy calls the home repo's Python directly | No contract to version, but any home refactor can break an edge deploy |
| A committed generated file | A workflow writes the edge half into the config repo | Reviewable diff, but it drifts whenever someone edits the registry and forgets to regenerate |

**mTLS trust.** One home CA (chosen, D8) against a CA per tenant. Who may call whom is the allow-list, not the CA.

**Offsite backups.** D5 asks for both targets. The edge copy is **pulled by the edge from the backup host** (author's
call), not pushed by home hosts: it reuses the existing `tag:edge → tag:backup:22` grant and opens no SSH into the edge
(Rule 2's intent). The edge's account there is write-only today, so the pull uses a second, read-only account (D11).
Pushing from each host to the edge was rejected for that reason.

**Secrets.** Each side generates what it owns (author's call): the home repo ships its own generator for home-owned
secrets, and the platform's `init-secrets` generates the edge-owned ones named in the edge view. One generator for both
was rejected: it would have to live in the platform and read home manifests (the anti-goal), or live in the home repo
and write the edge's client secrets.

**Bumps with several instances.** Each instance vendors its own copy of the manifest (author's call), so an instance's
images and manifest always come from one commit and staging can move before production. One shared vendored manifest
was rejected: it breaks that rule the moment two instances sit on different commits.

## 5. Constraints

- The fixed stack holds: Proxmox, Debian 13, Docker Compose, Ansible, headscale, Caddy, Authelia, SOPS with age.
- Rules 1–8 and the `EDGE-*` seams hold, notably EDGE-01 (pin lines), EDGE-02 (no `trusted_proxies`), EDGE-03 (compose
  verbs), EDGE-04 (`env_file`), EDGE-07 (private names wired from data), EDGE-08 (secret-read shapes), EDGE-10 (pushed
  endpoint keys are a contract).
- The edge's Caddy is the only way a name reaches a home tenant (Rule 8). A home tenant never gets a name under `*.ts`.
- A tailnet identity is a node, so a tag belongs to a host, not to a tenant. Tenants sharing a host share its grants.
- The home Postgres host admits clients by tailnet host (`pg_hba`), so tenants sharing a host can reach each other's
  database port; the role password is what separates them. Accepted; a tenant that needs more gets an exclusive host.
- The droplet's disk is small and shared with the pgBackRest repo, so the edge's copy of home backups has a size cap.
- Not built yet, and able to change: stages 3, 4, 6, and Hermes's spike (which settles how Docker access is granted, § 6.6).

## 6. Design

### 6.1 Repositories

| Part | Repo |
|---|---|
| `schemas/home-tenant-manifest.schema.json`, `schemas/home-registry.schema.json`, the home model, role `home_tenant`, role `home_tenant_host`, the reusable workflow, their tests, an example | `homelab-node-home` |
| `schemas/edge-view.schema.json`, the code that consumes an edge view, its tests on a fixture view | `homelab-node-edge` |
| The registry, vendored manifests, pins, secrets, policy | `homelab-node-edge-config-private` (and the template's optional home section) |
| The bump job; the `database` block for edge tenants (§ 6.5); lldap over the tailnet (§ 6.13) | `homelab-node-edge` |
| Role `backup_host`; the DB host role's changes (§ 6.5); the home secrets generator | `homelab-node-home` |

### 6.2 The edge view

The home model has two outputs: what the home role needs, and an **edge view**. The edge view is everything the edge must
render for home tenants, as plain data in the platform's own terms:

```yaml
edge_view: 1
sites:            # one per enabled route
  - {name: notes-staging-ui, zone: private, label: notes-staging, upstream: "apps-1.<tailnet>:9301", body_limit: 64KB, rate_limits: []}
oidc_clients:     # same shape the platform's client macro takes
  - {id: notes-staging, kind: web, group: notes-staging, redirect_uri: "https://notes-staging.private.<domain>/auth/callback", groups: true}
sso_groups: [notes-staging]
role_groups: [notes-staging-admin]
ldap_binds: [notes-staging]          # read-only bind accounts the SSO sync creates (§ 6.13)
monitors:
  - {kind: probe, name: notes-staging-ui, site: notes-staging-ui, path: /healthz, status: 200}
  - {kind: pushed, group: home, name: notes-staging-heartbeat, interval: 11m, token_key: heartbeat_token}
confined_nodes:
  - {node: apps-1, allow: [{method: POST, host_label: status, path: /api/v1/endpoints/home_notes-staging-heartbeat/external}]}
secrets:          # what the edge owns and must generate; the platform's init-secrets fills these, nothing else
  - {tenant: notes-staging, name: oidc_client_secret, kind: oidc_pair}
  - {tenant: notes-staging, name: ldap_bind_password, kind: token}
```

- `homelab-node-edge` publishes `schemas/edge-view.schema.json` and consumes any document that passes it. It never parses a
  home manifest. This is the platform's E1–E4 of the Hermes spec, delivered as one input. The one place the platform
  reads the home registry is the bump job, and only the fields of § 6.11.
- The home repo states which `edge_view` version it emits. `check-instance` fails when the pinned platform does not
  accept that version, so the two pins cannot drift apart silently.
- The view is computed at `check-instance`, `init-secrets` and `deploy`, from the config repo, by checking out the home repo
  at its pinned commit. It is never committed. With `home_tenants` empty or absent, the step and the checkout are skipped.
- Names are checked across both kinds: an instance name, a route label, an SSO group or a client id that an edge tenant
  or the core already uses is refused by `check-instance`, naming both owners.

### 6.3 Hosts

```yaml
home_hosts:
  - {name: apps-1, tag: "tag:apps", exclusive: false, memory_mb: 8192}
  - {name: hermes, tag: "tag:agent", exclusive: true, grants: [docker_access], memory_mb: 3072}
```

- A host is an inventory host in the home section, already a tailnet node with the stated tag. Role `home_tenant_host`
  gives it pinned Docker (the shared `docker` role), the tenant directory layout, the health and backup timers.
- `exclusive: true` admits exactly one tenant. `grants` lists what tenants on it may ask for; `docker_access` is only
  valid on an exclusive host.
- `memory_mb` is the VM's size. `check-instance` refuses a host whose tenants' `mem_limit`s do not fit under it with a
  reserve for the system, and the role refuses to converge a VM smaller than stated.
- **Bootstrap:** a new play in the home repo: the shared `tailnet_host` and `docker` roles, then `home_tenant_host`, with
  `app.yml`'s two stages (once over the LAN, then from CI over the tailnet). It installs no `app-deploy` gate.
- Layout: `/opt/home/tenants/<instance>/compose.yml`, `<instance>-<svc>.env` (0600), `files/<svc>/…`, as on the edge.

### 6.4 Manifest and registry

The home manifest is the edge manifest's schema version 1 with the additions below. Everything not listed behaves as the
stage 1 spec describes (§ 6.3–6.5 there): `images`, `secrets`, `settings`, `services`, `routes`, `oidc`, `roles`, `probes`,
interpolation, and the list of what cannot be expressed.

Sketch for a kit app, then the additions Hermes uses:

```yaml
schema: 1
kind: home
name: notes
images: {api: {repository: ghcr.io/example/notes-api}, ui: {repository: ghcr.io/example/notes-ui}}
secrets: {internal_api_token: {source: generated, kind: token, length: 48}}
database: {kind: postgres}
service_auth: mtls
provides: {api: {service: api, port: 9311}}
consumes: {mailer: {}}
routes: {ui: {service: ui, port: 9301, default_label: notes}}
oidc: [{client: web, route: ui, redirect_path: /auth/callback, groups: true}]
roles: [admin]
services:
  api:
    image: api
    env:
      DATABASE_URL: "${database.url}"
      MIGRATE_URL:  "${database.direct_url}"
      MAILER_URL:   "${consumes.mailer.url}"
    mem_limit: 128m
  ui:
    image: ui
    env: {API_BASE_URL: "http://${service.api.host}:9310", ORIGIN: "${route.ui.origin}"}
    depends_on: [api]
    mem_limit: 192m
health:
  checks: [{name: api, http: {service: api, port: 9310, path: /healthz}}]
backup: [{volume: data, archive: true}]
```

```yaml
home_tenants:
  - name: notes-staging            # the instance
    source: example/notes
    manifest: home-tenants/notes-staging/manifest.yml
    host: apps-1
    images:
      api: {pin: notes_staging_api_image, repository: ghcr.io/example/notes-api}
      ui: {pin: notes_staging_ui_image, repository: ghcr.io/example/notes-ui}
    subnet: 172.16.204.0/28
    routes: {ui: {zone: private, label: notes-staging, host_port: 9301, enabled: true}}
    provides: {api: {host_port: 9311}}
    consumes: {mailer: {tenant: mailer-staging, provides: api}}
    database: {connection_limit: 10}
    backup: {enabled: true}
    edge_access: [comms]
    settings: {}
```

| Addition | In | Meaning | What the kind does |
|---|---|---|---|
| `kind: home` | manifest | Tells the two kinds apart | A manifest of the wrong kind is refused by either model |
| **Instance name** (D6) | registry `name` | The instance; the manifest's `name` is the app | Every derived name uses the instance: compose project, `secrets/tenants/<instance>.sops.yaml`, client id, SSO group, role groups, database, probe and heartbeat names. Two instances of one manifest share nothing |
| `host` | registry | Which home host runs it | Checked against `home_hosts` and its `exclusive` rule |
| Route `enabled` | registry | A route can be declared and off | Off: no published port, no site, no client redirect on it, no probe (R6) |
| Route `host_port` | registry | The port on the host | Published on the host's **tailnet address only**, never `0.0.0.0` or the LAN |
| `oidc` client `public_web` | manifest | A public PKCE web client | No secret pair is generated (R8) |
| `files` with content | manifest `services.<s>.files` | A file whose content is `{yaml: …}`, `{json: …}` or `{text: …}` with references resolved | Rendered, mounted read-only with the stated uid and mode, and the service restarted when its hash changes (R3) |
| `needs` and `${home.<name>.url}` | manifest; registry-wide `home_services` | A named home endpoint the instance defines (for example the model host) | An undeclared or undefined name refuses the manifest (R11) |
| `capabilities: [docker_access]` | manifest; host `grants` | The service may start sibling containers | § 6.6 (R4) |
| `aux_images` | manifest; pins in registry | Extra images the tenant starts itself | Pre-pulled by digest; never started by the kind (R4) |
| `database` | manifest; registry | § 6.5 | |
| `service_auth`, `provides`, `consumes` | manifest; registry | § 6.7 | |
| `health` | manifest | § 6.8 | |
| `backup` | manifest; registry `backup.enabled` | § 6.10. Off unless the registry turns it on (R12) | |
| `edge_access` | registry | Private edge names this tenant's host may call through Caddy | Added to the host's confinement allow-list (§ 6.9) |

Stage 1 fields the home kind **refuses**, because they assume the edge: `needs_sso_issuer` (a home VM reaches the portal
by its public name), `staging_vm`, `starttls` probes (Gatus cannot reach a home service address), a manifest `provides`
bound to a core service through `edge_links` (§ 6.7 replaces it), and the registry's `adopt_volumes`. Kept as they are:
`healthcheck` (Compose's own, beside `health`), `profile`, `addresses`, the `tls_set` secret kind, and `ldap: true` (§ 6.13).

Still not expressible: host or bind mounts other than rendered files, `privileged`, `cap_add`, `devices`, host networking,
`pid`/`ipc` modes, a `user` of 0, any published port the registry did not assign, and the Docker socket except through the
capability. Outbound internet is not modelled: home VMs have it today, and Hermes needs it (R13).

### 6.5 Database

- `database: {kind: postgres}` in the manifest, with optional `extensions`; the registry may set `pool_size`,
  `connection_limit` and role `settings`.
- The model derives one `db_workloads` entry per instance: database `<instance>`, role `<instance>` with `-` as `_`, a
  generated password in the tenant's SOPS file, the tenant's host as the client. The DB host's role converges it beside
  the hand-written entries.
- **The DB host's role changes** (it treats every workload alike today):
  - PgBouncer's pool size becomes per workload, defaulting to today's global value;
  - `timescaledb` is created only for a workload that lists it. The hand-written xstockstrat entries list it, so they do
    not change;
  - a workload's password is looked up in the file its entry names, not only in the edge's.
- References: `${database.url}` (through PgBouncer, 6432) and `${database.direct_url}` (5432, for migrations), plus
  `.host`, `.port`, `.name`, `.user`, `.password`. TLS verification uses the DB host's CA, mounted as a rendered file.
- Order: the DB host converges before the tenant's host. The tenant's pre-flight connects with its role; a failure fails
  that tenant only and says to run the DB host's workflow.
- A tenant that leaves the registry leaves its database, role and backups in place. Dropping them is a runbook step.
- **Edge tenants (D12).** The edge manifest gains the same block and references. The platform's model emits the derived
  workloads as plain data in the DB host role's own input shape, the mirror of the edge view, and the DB host's workflow
  reads it. It needs a grant `tag:edge → tag:db` on 5432 and 6432, which the policy's tests deny today on purpose: the
  owner changes that line knowingly, and `check-instance` asks for it only when an edge tenant declares a database. Such
  a tenant stops working whenever the home link or the DB host is down; its manifest's health and the docs say so.

### 6.6 Docker access

The one capability. A service with `capabilities: [docker_access]` gets access to its host's Docker daemon. It is refused
unless the host is exclusive and its `grants` include `docker_access`. The shape of the grant waits for Hermes's spike:

- if the spike shows the sandbox works through a **socket proxy** limited to creating, starting, attaching to and removing
  containers, the kind runs that proxy as a pinned sidecar and the service never sees the raw socket;
- otherwise the raw socket is mounted, and the documentation states plainly that the tenant then controls the VM.

Either way the VM, its tailnet tag and the edge's confinement are the boundary, which is why the host must be exclusive.

### 6.7 Service calls with mTLS

- A tenant that offers an API declares `provides: {<name>: {service, port}}`; the registry gives it a `host_port` on the
  host's tailnet address. A caller declares `consumes: {<name>: {}}`; the registry binds it to an instance and a
  `provides` name. A manifest never names an instance.
- The home CA is a key pair in the home SOPS file, generated by `init-secrets`. At converge, each service of a tenant
  with `service_auth: mtls` gets a leaf certificate, issued on the controller by the home workflow, whose name is `<instance>-<service>`,
  mounted with the CA certificate as rendered files. Leaves are short-lived and re-issued when a third of their life is left.
- The provider receives the list of peer names bound to it (its allow-list) as an env value. The caller receives
  `${consumes.<name>.url}`. Enforcement is the app's: the kit's interceptor, or any server that checks the peer name.
- A `consumes` with no binding, a binding to an instance that does not provide that name, or a caller and provider
  without a tailnet grant between their hosts' tags (§ 6.9) is refused by `check-instance`.
- A tenant without `service_auth: mtls` cannot declare `provides` or `consumes`. Calls to edge tenants still go through
  Caddy with per-caller keys (kit spec 6.9), using `edge_access`.

### 6.8 Health

```yaml
health:
  interval: 5m
  checks:
    - {name: hermes, container: hermes}                                   # the container is healthy
    - {name: ollama, http: {url: "${home.llm.url}/api/version"}}
    - {name: mcp-auth, exec: {service: hermes, command: [hermes, mcp, test, xstockstrat-staging], fail_exit: [3]}}
```

- A timer on the host runs each tenant's checks in order and pushes one result to the tenant's Gatus external endpoint
  `<group>_<instance>-heartbeat`: `success=true`, or `success=false&error=<name of the first failing check>`.
- Check kinds: `container`, `http` (a service port or a referenced URL), `exec` (a fixed argument list run inside the
  tenant's own container, never through a shell). With `fail_exit`, only those exit codes fail; other non-zero codes
  count as "could not tell" and do not fail the check, so an unreachable dependency is not reported as a refused login.
- The token is generated into the home SOPS file by the home generator and read by both sides. It reaches `curl` on
  stdin, never on a command line.
- The endpoint key is derived, so Hermes's is `home_hermes-heartbeat` (the Hermes spec is amended to match).
- The edge's alert is silence longer than the interval the edge view states (R9).

### 6.9 Policy and confinement

- The tailnet policy stays hand-written in the config repo. The model derives the flows the registry needs and
  `check-instance` runs them as `accept` tests against the policy on the throwaway headscale:
  edge → host on each route's `host_port`; host → edge on 443; host → DB host on 5432 and 6432 for a `database`;
  caller's host → provider's host on its `host_port`; host → backup host on 22 for a backup; CI → host on 22.
- On the edge, every home tenant host is a confined node: from its tailnet address, Caddy drops every request except
  its tenants' heartbeat pushes and the private names in their `edge_access`. It uses `abort`, as the staging VM rule does
  today, so there is one behaviour. Public names arrive over the home WAN and are not affected.
- The flows also cover host → edge on the LDAPS port for a tenant with `ldap: true` (§ 6.13), and edge → DB host for an
  edge tenant with a database (§ 6.5).
- A host that is not yet a tailnet node renders an empty rule and the deploy says so, as the staging VM rule does today.

### 6.10 Backups

- `backup` in the manifest lists SQLite snapshots (as on the edge) or whole-volume archives; nothing is backed up unless
  the registry sets `backup.enabled`.
- A timer on each host snapshots, encrypts to the instance's age recipients, keeps a few days locally, pushes to the
  **backup host** over rrsync, runs a restore drill, and pushes a heartbeat.
- **Role `backup_host`** (D11, home repo, off by default): from `home_hosts` it creates one write-only rrsync account per
  home tenant host, one read-only account for the edge confined to the home-tenant archives, and a pruning timer for
  them. It leaves the edge's existing account and its data untouched. It reports free space and fails a run below a floor.
- The **edge pulls** the home-tenant archives through the read-only account, into a directory with a size cap; exceeding
  the cap skips the pull and alerts. The edge cannot read them: they are encrypted to the offline key.
- Postgres data is not part of this: the DB host's pgBackRest already covers it.

### 6.11 Deploy, order and bumps

- The home repo ships one reusable workflow, called from the config repo at a pinned commit. It joins the tailnet as an
  ephemeral CI node and converges the named host or every host.
- Per host: validate every manifest and registry entry before anything is written; check the secrets of tenants with no
  directory yet; bring down departed tenants by directory name (never removing a volume); then, per tenant: pre-flight,
  env files, rendered files, compose file, pre-pull, `docker compose up --wait`, hash-compare restarts. A tenant's failure
  is recorded and the loop continues; a final task fails the run naming the failed tenants.
- **Secrets.** The home repo ships a generator with `fill_missing` semantics and a reusable workflow for it. It creates
  what the home side owns: each manifest's generated secrets, database passwords, the home CA, heartbeat tokens. The
  platform's `init-secrets` creates what the edge owns, from the edge view's `secrets` list. Each side's secret-key
  check covers its own files, and `check-instance` runs both.
- Order for a new tenant: the home generator, the platform's `init-secrets`, edge `deploy`, the DB host (if it has a
  database), then the home workflow. Each step is safe to repeat.
- Rollback is a reverted pin and a converge, as on the edge. There is no automatic rollback to a previous image.
- **Bumps.** The platform's bump matrix also walks `home_tenants`, keyed by **instance**. It reads only the fields both
  registries share, under one schema the platform publishes: `name`, `source`, `manifest`, and each image's `pin` and
  `repository`. It copies `home-tenant.yml` from the images' source commit to `home-tenants/<instance>/manifest.yml`
  without parsing it, and skips an entry with no `source` (D10). Each instance therefore has its own pins and its own
  vendored manifest, from one commit, and moves on its own pull request.

### 6.12 Tests

- `homelab-node-home`: a manifest and registry test on fixture tenants (`example.com`): the schema, forbidden fields,
  interpolation, instance naming, host rules, capability rules, the derived `db_workloads`, bindings, required flows and
  the emitted edge view. A stack test converges fixture tenants into a Docker-in-Docker host, including one deliberately
  broken tenant that must not stop its neighbour.
- `homelab-node-edge`: the routing, Authelia, Gatus and zone tests run on a fixture edge view, beside the example instance.
- `check-instance` in the config repo: both schemas, the cross-kind name check, the edge-view version, the policy flows.

### 6.13 lldap over the tailnet (D13)

- lldap's LDAPS listener is published on the edge's **tailnet address only**. Plain LDAP (3890) stays unpublished, as
  today. Its certificate comes from an edge-owned `tls_set` in the platform's SOPS file; the home model reads the CA
  certificate from there and mounts it for the tenant.
- A home tenant with `ldap: true` gets a read-only bind account named after the instance, created by the SSO sync from
  the edge view's `ldap_binds`, its password generated by the platform. The tenant receives the URL, bind DN, password
  and CA path by reference.
- The flow host → edge on the LDAPS port joins the derived policy checks (§ 6.9). The cloud firewall keeps the port off
  the internet (Rule 2: the public surface does not change).
- This widens what a home host can reach on the edge, accepted by the owner. A tenant sharing a host shares that reach.

## 7. Pass conditions

1. Both public repos' CI is green with no secret, with home tenants absent and with the fixture tenants present.
2. An instance with no `home_tenants` passes `check-instance` and renders the same edge configuration as before.
3. A fixture tenant on a throwaway host: reachable through its private name behind a login; its probe and heartbeat green;
   a broken neighbour fails the run at its end and leaves the fixture healthy.
4. The confined host's request to a private name it did not declare is dropped, and its heartbeat push gets 200.
5. Database: the tenant connects through both URLs; a second instance of the same manifest cannot log in to the first's database.
6. mTLS: a bound caller is accepted; an unbound tenant with a valid leaf is refused by the peer check; a client with no
   certificate cannot complete the handshake.
7. Backups: an archive lands on the backup host and passes its drill; the edge's pull brings it over; with the cap
   exceeded the pull is skipped and the alert fires.
8. Two instances of one manifest run on different hosts with separate secrets, routes, groups and databases.
9. An edge fixture tenant with a `database` connects to the home Postgres, and `check-instance` refuses it until the
   policy grants edge → DB.
10. A home tenant with `ldap: true` binds over LDAPS with its own account; the plain LDAP port does not answer on the tailnet.
11. With `backup_host` converged, a new home host's account exists with no hand step, and the edge's read-only account
    cannot write or read outside the home-tenant archives.
12. Hermes's H2 and H3 pass conditions hold with Hermes as the first real tenant (Hermes spec § 8).

## 8. What this asks of the other stages

| Stage | Ask |
|---|---|
| 3 (config boundary) | The home section has room for `home_hosts`, `home_tenants`, `home_services`; `edge_monitors` accepts entries the edge view adds; tenant SOPS files are named by instance |
| 4 (platform) | `schemas/edge-view.schema.json` and its consumers; the confined-node rule as data; the public web client shape; `check-instance` computes the view when the home section is present; the pull of § 6.10 and its cap; the edge manifest's `database` block and the derived workloads output; lldap's LDAPS listener and bind accounts; the shared registry fields' schema |
| 5 phase 1 (kit) | The kit's `database` and `rpc` packages read the values of § 6.5 and § 6.7 (URLs, CA and leaf paths, the peer allow-list); the kit spec's `ldap: true` row covers home tenants as § 6.13 describes |
| 6 (home repo) | The layout leaves room for the roles, the model, the schemas, the generator and the workflows; the DB host role's changes of § 6.5 |

## 9. Docs

A home-tenant section in the onboarding runbook (add, change, retire, roll back); the home-side and alerts references; the
context constitution gains a seam for the edge view contract; one decisions entry (why the model lives in the home repo and
the edge view exists); the config template's optional home section.

## 10. Hermes's requirements

| R | Met by |
|---|---|
| R1 no source repo | D10, § 6.11 |
| R2 third-party image | A pin with tag and digest; no source label is needed for a tenant the bump skips |
| R3 rendered config file | `files` with content, § 6.4. If the spike shows Hermes rewrites its own config, this needs a writable variant (§ 12) |
| R4 Docker access, auxiliary image | § 6.6, `aux_images` |
| R5 one tenant per VM | `exclusive`, § 6.3 |
| R6 tailnet-only port, switchable | Route `host_port` and `enabled`, § 6.4 |
| R7 private route from the edge | `sites` in the edge view, § 6.2 |
| R8 public OIDC client and group | `public_web`, `sso_groups` |
| R9 health timer with a reason | § 6.8 |
| R10 confinement | § 6.9 |
| R11 home infrastructure reference | `needs`, `home_services` |
| R12 volume not backed up; interactive step | `backup.enabled` off; the kind never touches a volume's content |
| R13 outbound internet | Not restricted, § 6.4 |
| R14 memory limits, VM size | `mem_limit` is required per service; the host's `memory_mb` is in the registry and checked (§ 6.3) |

Hermes's MCP client for xstockstrat is not Hermes's own (its group and audience are xstockstrat's), so it stays in the
instance's core client list.

## 11. Left to the builder

- Field spellings beyond the sketches; the JSON Schemas are normative.
- How the model shares the edge kind's interpolation and pattern rules without copying platform code (the home workflow
  already checks the platform out at its pinned commit).
- Leaf lifetime and the issuing mechanics; the socket proxy's image, if the spike picks it.
- The backup timer's schedule, local retention and the edge's cap, as instance values with platform defaults.
- Whether the per-tenant loop is `include_tasks` or a block with `rescue`, as in stage 1.

## 12. Open

1. **Docker access shape** (§ 6.6): settled by Hermes's spike (its Task 2 Step 5).
2. **A config file the app rewrites** (§ 10, R3): settled by Hermes's spike (its Task 2 Step 8).
3. **The address range for home tenant subnets.** The edge uses `/28`s from `172.16.200.0/22`. A separate range for home
   hosts avoids confusion but is not required, since the networks never meet. Owner's choice; `TODO(provide)`.
4. **The edge's cap for pulled home backups**, in GiB. `TODO(provide)`.
