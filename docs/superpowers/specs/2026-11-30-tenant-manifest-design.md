# Tenant manifest and per-tenant Compose projects (platform split, stage 1)

Status: stage 1 is in place for its three tenants (happybabytracker, webhooks-mcp, commsgun), with the refinements of
section 11; the migrations' one-time `retire_networks` and `retire_paths` settings are removed. Drafted 2026-11-30.

## 1. Intent

Turn this repo into an opinionated edge platform that anyone can reuse with their own values, and make a service that
only runs on the edge attachable by configuration alone. Today a new edge service costs a block in
`roles/stack/tasks/main.yml`, a compose service, Caddy handles, Gatus probes, an `init_secrets.py` entry, a config-test
script and a bump workflow, and its personal values sit in a public repo.

This document designs **stage 1** only. The whole programme, agreed with the owner:

| Stage | Outcome | Where |
|---|---|---|
| 1 | Tenant manifest, schema, generic `tenant` role; happybabytracker, webhooks-mcp and commsgun migrated | this repo |
| 2 | One matrix bump workflow driven by the tenant registry replaces the three `bump-*` workflows | this repo |
| 3 | Config boundary: every personal value in inventory, policy and SOPS (split per owner); the edge's home-facing features switchable; CI runs on a fixture inventory | this repo |
| 4 | Fresh public platform repo (clean history), private config repo calling reusable workflows at a pinned ref, cutover, this repo archived | new repos |
| 5 | Tenant template repo, edge kind; then phase 2: database choice (local to the tenant, or a workload on the home Postgres) and the home-VM app kind | new repo |
| 6 | Home side (Proxmox, DB host, app VMs) in its own repo, reading the same private config repo; the config template gains an optional home section | new repo |

Each later stage gets its own design and plan. Stage 1 must not make any of them harder.

## 2. Decisions the owner made

- Goal: a reusable platform plus a tenant template repo. The platform repo stays public.
- The platform lands in a new repo with clean history (stage 4); work is done in place first, then extracted.
- Fixed stack: DigitalOcean, deSEC, headscale, Caddy, Ansible. No pluggable providers.
- Platform core is headscale, Caddy, Gatus, ntfy, backups, the pgBackRest repo, lldap and Authelia.
- commsgun is a tenant. Authelia gets a generic SMTP setting instead of knowing about commsgun.
- One Compose project per tenant, the core as its own project (approach B below).
- Tenant networks get explicit subnets; Docker's default address pools are not used for them.
- Bump PRs stay reviewed digest pins; merging deploys nothing.

## 3. Goals, non-goals, anti-goals

Goals

- A tenant is described by one manifest plus one registry entry; adding one touches no role or template (only the
  tests that pin the real edge's lists, section 11).
- A tenant that fails to start cannot stop the core from converging.
- Each migration is behaviour-preserving and proven against the live edge before the next starts.

Non-goals (later stages)

- Moving manifests into tenant repos and fetching them by commit SHA (stage 4).
- Splitting `secrets/edge.sops.yaml` or renaming its keys (stage 3).
- Changing the bump workflows (stage 2).
- Home-VM apps (`edge_sites` entries of kind `app`, `db_workloads`, `app_host`): untouched.

Anti-goals

- Executing tenant-authored Jinja or shell on the controller. The manifest is data.
- A tenant able to claim a host port, a host path, a capability or a name outside the two portal zones.
- Data loss or a changed volume during migration.
- A generic layer that is a second templating language in disguise. If a need does not fit, the manifest grows a
  narrow, named field.

## 4. Constraints

- CLAUDE.md rules 1-8 and the `EDGE-*` seams hold. Directly affected: EDGE-01 (pin lines keep their exact form),
  EDGE-02 (no `trusted_proxies`, no `header_up X-Forwarded-*` in front of webhooks-mcp or commsgun), EDGE-03 (compose
  verbs, not container modules), EDGE-04 (`env_file` needs no handler), EDGE-05 (hardening anchor, loopback publish,
  named volumes), EDGE-07 (the four-place `*.private` wiring becomes generated), EDGE-08 (secret-read shapes seen by
  `scripts/secret_keys.py`), EDGE-11 (owner-app wiring), EDGE-12 (rate-limit zone names prefixed per site).
- Caddy and Gatus run with host networking. Caddy reaches a tenant at `127.0.0.1:<host port>`; it joins no tenant network.
- The droplet is `s-1vcpu-2gb`. Every tenant service declares `mem_limit`.
- `roles/backup` reads volumes by path (`/var/lib/docker/volumes/edge_<volume>/_data`), so volume names must survive.
- Container ports 9100/9101/9200/9201/9202/9203/9210/9212 are cross-repo contracts and stay literal.

## 5. Approaches

**A. One Compose project rendered from core plus every manifest.** Smallest change, but one bad tenant can fail the
`up` for the whole edge.

**B. One Compose project per tenant; core is its own project (chosen).** `docker compose up` for a tenant touches only
that project, so the core converges regardless, and a tenant can be removed or rolled back alone. Costs a one-time
adoption of existing volumes by explicit name.

**C. Tenant ships its own compose file.** Most freedom for the author; validating arbitrary Compose as untrusted input
is far harder than validating a narrow manifest, and routes, probes, secrets and OIDC still need a manifest.

The owner picked B, built in order X: abstract in place and migrate against the live edge, then extract to new repos.

Within B, Caddy and Gatus configuration stay **single files rendered by the platform** from the core plus all validated
manifests, not per-tenant include fragments. Manifests are validated before anything is written, the Caddyfile is
already validated before reload, and this keeps `caddy-routing-test.sh` and `gatus-config-test.py` as they are.
(Author's call.)

## 6. Design

### 6.1 Layout on the edge

```
/opt/edge/compose.yml                     project "edge": headscale, caddy, gatus, ntfy, lldap, authelia   (path unchanged)
/opt/edge/tenants/<name>/compose.yml      project "<name>"
/opt/edge/tenants/<name>/<name>-<svc>.env 0600, one per service
/opt/edge/tenants/<name>/files/<svc>/...  secret files mounted read-only
```

The core project keeps its name and path, so every core handler and runbook command is unchanged.

### 6.2 Two inputs per tenant

**Manifest** (`tenants/<name>/manifest.yml` in this repo during stage 1; the tenant's repo from stage 4). Written by the
tenant author. Says what the app is and needs.

**Registry entry** (`edge_tenants` in inventory). Written by the instance owner. Says where and how it runs here:
image pins, host ports, subnet, zone and hostname label per route, settings values, volume adoption.

The split rule: anything a second user of the platform would choose differently goes in the registry.

### 6.3 Manifest (schema version 1)

Sketch for happybabytracker; the JSON Schema in `schemas/tenant-manifest.schema.json` is normative.

```yaml
schema: 1
name: happybabytracker
images:
  api: {repository: ghcr.io/davcs86/happybabytracker-api}
  ui:  {repository: ghcr.io/davcs86/happybabytracker-ui}
secrets:
  admin_username:     {source: owner, pattern: '^[a-z0-9._-]{3,32}$'}
  admin_password:     {source: generated, kind: token, length: 48, min_length: 16}
  internal_api_token: {source: generated, kind: token, length: 48, min_length: 32}
  session_seal_key:   {source: generated, kind: token, length: 48}
  vapid_private_key:  {source: generated, kind: p256_scalar}
settings:
  npi_search: {type: boolean, default: false}
routes:
  ui: {service: ui, port: 9212, default_label: happybaby}
oidc:
  - {client: web, route: ui, redirect_path: /auth/callback}
services:
  api:
    image: api
    env:
      ADMIN_USERNAME:     "${secret.admin_username}"
      ADMIN_PASSWORD:     "${secret.admin_password}"
      INTERNAL_API_TOKEN: "${secret.internal_api_token}"
      PUBLIC_ORIGIN:      "${route.ui.origin}"
      VAPID_PRIVATE_KEY:  "${secret.vapid_private_key}"
      VAPID_SUBJECT:      "${route.ui.origin}"
      NPI_SEARCH:         {value: "1", when: settings.npi_search}
    volumes: {data: /data}
    mem_limit: 96m
    stop_grace_period: 30s
  ui:
    image: ui
    env:
      INTERNAL_API_TOKEN: "${secret.internal_api_token}"
      API_BASE_URL:       "http://${service.api.host}:9210"
      ORIGIN:             "${route.ui.origin}"
    depends_on: [api]
    mem_limit: 192m
    healthcheck: {http: {port: 9212, path: /healthz, runtime: node}}
probes:
  - {name: ui-private,  route: ui, path: /healthz,     status: 200, certificate: true}
  - {name: api-private, route: ui, path: /healthz/api, status: 200}
backup:
  - {volume: data, sqlite: happybabytracker.db, uid: 10001}
```

Fields, and what the platform does with each:

| Field | Meaning | Platform output |
|---|---|---|
| `images` | Logical image names and repositories | Digest comes from the registry entry; an unpinned image is refused |
| `secrets` | `source: generated` (kinds: `token`, `p256_scalar`, `tls_set`) or `source: owner`, with optional `pattern`, `min_length`; `extra_secrets` declares the kind of the instance's extra names | `init_secrets.py` generates the generated ones; the model checks presence and shape (an object secret against its schema, a `tls_set` member is a PEM) before rendering, and the role reports each problem by key name, never a value |
| `settings` | Typed, instance-supplied values; a setting may be `type: object` with a JSON Schema | Validated; usable in interpolation and `when` |
| `routes` | A service port that Caddy fronts; optional `path`, `body_limit`, `rate_limits` (name, `like` an inventory `ratelimit` entry, methods, paths), `strip_sso_cookie`, `staging_vm: allow` | A `host` handle in the zone's site block, rate-limit zones `<tenant>_<name>` (an MCP route shares `ratelimit.mcp` with `like: mcp`) and, for a public proxy route, `<tenant>_general` (`<tenant>_<route>_general` when there are several), a split-horizon record for a private name, a `tls-check` entry for a public one |
| `oidc` | Clients the tenant needs: `web` (redirect path on a route) or `mcp` (audience path, scopes, optional token lifespans); `groups: true` asks for the `groups` claim | An Authelia client and SSO group; the client secret pair is generated; an `mcp` client's lifespans become a `custom` lifespan named after its client id, and with none in any manifest Authelia's `custom` key is absent; `groups: true` adds the `groups` scope and a claims policy (`web_groups`: ID token; `mcp_groups`: access token), rendered only when a client asks |
| `roles` | The tenant's role names (the tenant-name pattern) | One lldap group `<tenant>-<role>` each, ensured by the SSO sync and never deleted; not an authorization policy; a name two sources would share is refused |
| `services` | `image`, `env`, `files` (secret to a mounted file with uid and mode), `volumes`, `depends_on`, `mem_limit`, `healthcheck`, `stop_grace_period`, `needs_sso_issuer`, `profile` (a never-started CLI service), `addresses` (fixed IPs on the tenant network or a link) | A service named `<tenant>-<service key>` in the tenant's compose file under the hardening anchor |
| `probes` | HTTP probes against a route, or `starttls` against a service address | Gatus endpoints, named `<tenant>-<probe name>`, alerting to ntfy |
| `backup` | SQLite databases to snapshot from a volume, with the app uid | Lines in the backup and restore-drill scripts |
| `provides` | Named endpoints the core may consume (see 6.7) | A link network, owned by the core project |

Not expressible, by design: host ports, host networking, host or bind mounts other than rendered secret files,
`privileged`, `cap_add`, `devices`, `pid`/`ipc` modes, a `user` of 0, a network outside the tenant's own and declared
links, and any name not under `*.private` / `*.public`.

Patterns (a secret's, a string setting's, `extra_secrets`', and those inside a declared JSON Schema) are meant as ECMA-262,
as JSON Schema defines them, and are checked with Python's `re` after a translation: `$` becomes the end of the string,
`[]` matches nothing and `[^]` any character. A pattern Python cannot compile refuses the manifest, naming the field, and
a declared schema may not use `patternProperties` (jsonschema matches it untranslated). A declared schema must also
pass the JSON Schema 2020-12 meta-schema when the manifest loads (array-form `items` does not), and each `$ref` in it
must resolve within it (it may reference only itself, not even the meta-schema's URL); either failure refuses the
manifest, naming the field. Other differences are not translated, so write patterns that read alike in both: Python
reads `\A` and `\Z` as anchors (ECMA: the letters), and gives `\d`, `\w` and `\b` their Unicode meaning (ECMA: ASCII);
`\s` differs in a few code points. Inline flag groups such as `(?i)` (an ECMA syntax error) and `{,n}` (an ECMA literal,
a Python quantifier) are refused. Every match of a manifest-declared pattern runs in a child process killed after
`MATCH_SECONDS` (1 s); a timeout or a dead child refuses the value, naming the key or setting path, never the value, and
refuses the rest of that build, pre-flight call or render unrun, whose checking stops at `PATTERN_SECONDS_TOTAL` (5 s).
Each request carries a sequence number its answer must echo. That time bound is the guarantee against backtracking. As a courtesy the model also refuses a pattern over 256 characters,
a value over 1024 characters, and a repeated group holding an alternation or a variably counted atom (`(a+)+`,
`(aa?)+`), which refuses common hostname and IPv4 forms too: spell them without a repeated group (the onboarding
runbook gives both).

A manifest holds the line against a hostile author. A URL path (`redirect_path`, a route's, a probe's and a healthcheck's
`path`) is `^/[A-Za-z0-9._~/-]*$`, and a rate limit's `paths` may add `*` (Caddy's matcher wildcard); a secret file's
`path` and a backup's `sqlite` have no `.` or `..` component; a name written bare into YAML (tenant, link, volume key,
adopted volume, profile) must read back as itself. Authelia's template writes redirect URIs, audiences and scopes as
JSON strings, braces escaped, since Authelia runs its file through `text/template` first. No name of the core (its
Compose project, services, networks and volumes; the hosts, zones and Gatus endpoints its templates name; its OIDC
client ids; its SOPS key sets in `scripts/core_secret_keys.py`) and no name another tenant derives (client id, Gatus
endpoint, Caddy matcher, Compose service and container, volume, link), compared as each is used, may be claimed twice.

### 6.4 Interpolation

Values are plain strings with `${...}` references resolved by a small Python filter plugin, never by Jinja:

| Reference | Resolves to |
|---|---|
| `${secret.<name>}` | The secret's value |
| `${setting.<name>}` | The instance's value or the manifest default |
| `${route.<name>.origin}` / `.hostname` | `https://<label>.<zone>` / the bare name |
| `${service.<name>.host}` | The service's DNS name on the tenant network, `<tenant>-<name>` |
| `${service.<name>.address.<net>}` | A fixed address declared in `addresses` |
| `${platform.sso_issuer}` | `https://<authelia public hostname>` |
| `${oidc.<client>.id}` / `.secret` | The generated client id and plain secret |

An env value may also be `{json: <structure>}`: references inside are resolved, then the structure is serialised as
compact JSON with `'` escaped as `\u0027`, so it fits a single-quoted env line. It equals the value rendered before the
migration as parsed JSON, not byte for byte: Jinja's `tojson` sorted keys and escaped `<`, `>` and `&`. An unknown
reference, or a reference to another tenant, fails validation.

Three rules settle how commsgun's configuration fits without a loop (author's calls):

- An owner secret may be `type: object` with a JSON Schema (commsgun's sender map). A reference may carry a path,
  `${secret.senders.xstockstrat.senders}`, and inside `{json: ...}` a value that is exactly one reference keeps its
  type (a list stays a list).
- Registry setting values may contain references; they are resolved recursively with the same rules.
- There is no iteration. The instance writes commsgun's `apps` list explicitly in the registry, one entry per app,
  each naming its key and senders by reference. The result equals today's value as parsed JSON.

Env files keep today's single-quoted form, so the existing rule stands: a secret used in an env value may not contain
`'`, `\`, CR or LF. The model finds such a value by key; the role computes the list under `no_log` and shows it from a
second task, since it holds key names only.

### 6.5 Registry entry

```yaml
edge_tenants:
  - name: happybabytracker
    source: davcs86/happybabytracker   # stage 2: the GitHub repository the images are built from
    manifest: tenants/happybabytracker/manifest.yml
    images:                  # names of pin variables; stage 2 adds each image's repository
      api: {pin: happybabytracker_api_image, repository: ghcr.io/davcs86/happybabytracker-api}
      ui: {pin: happybabytracker_ui_image, repository: ghcr.io/davcs86/happybabytracker-ui}
    subnet: 172.16.200.32/28
    routes:
      ui: {zone: private, label: happybaby, host_port: 9212}
    settings: {npi_search: true}
    adopt_volumes: {data: edge_happybabytracker-data}
    secret_keys: {}          # logical name -> existing SOPS key, only where the default does not match
```

- Image pins stay as the existing lines in `versions.yml`, untouched (EDGE-01); the registry references them.
- A secret's SOPS key defaults to `<tenant>_<name>` with `-` as `_`, which already matches most current keys; a web
  client's pair is `authelia_client_secret_<tenant>`. `secret_keys` maps the exceptions (`resend_api_key`), so no key is
  renamed in stage 1.
- `secret_keys` and the default mapping must stay visible to `scripts/secret_keys.py` (EDGE-08): the script imports the
  model, so a missing key still fails on the pull request.
- `extra_secrets` lets the instance name more secrets of the one kind the manifest declares under `extra_secrets`, for
  values its settings reference (commsgun's per-app bearer keys).
- `adopt_volumes` names an existing volume the project uses as `external`; the deploy creates it when Docker reports it
  missing and never removes one. During the migrations, `retire_paths` listed hand-wired leftovers under the edge
  root, removed once the tenant was up and healthy (never a core path or anything under `tenants/`), and
  `retire_networks` listed networks the tenant replaced, removed before it started. Both were removed, keys and code,
  once the three moves were deployed (6.9); the registry schema now refuses them.

### 6.6 Networks and address plan

- Each tenant gets one bridge network, created by its own compose project with the registry's explicit subnet.
- Tenant and link subnets are `/28`s carved from `172.16.200.0/22`, which is outside Docker's default pools. Existing
  assignments are kept: `172.16.200.0/28` (commsgun) and `172.16.200.16/28` (the Authelia SMTP link).
- A CI check fails on an overlapping or out-of-range subnet, on a duplicate host port and on a host port the core binds.
- Services with `needs_sso_issuer` get the `extra_hosts` entry that points the SSO hostname at `host-gateway`, as
  webhooks-mcp and commsgun-ui have today.

### 6.7 Core-to-tenant links and the generic SMTP setting

Authelia's notifier must reach an SMTP listener, and with commsgun as a tenant that listener is in another project.

- The core gains the instance setting `sso_smtp`: address, port, TLS server name, CA (a secret), username, password
  (a secret), sender. Authelia's template reads only these. A user without commsgun points them at any SMTP server.
  The CA file Authelia reads is named after the link (`certs/authelia-smtp-ca.crt`).
- A tenant may declare `provides: {smtp: {service: api, port: 9203}}`. The registry may bind a core service to it:
  `edge_links: [{name: authelia-smtp, subnet: 172.16.200.16/28, core_service: authelia, tenant: commsgun, provides: smtp,
  address: 172.16.200.26}]`.
- A link is a network of the core project with the explicit name `edge_<link>`; the tenant declares it `external`. Only
  the named core service and the providing tenant service join it, which preserves today's isolation of the notifier
  path. `edge_authelia-smtp` is the name Docker already gave the core's network, so the move never recreated it.
- On this instance the `sso_smtp_*` values point at commsgun's link address, its private CA and Authelia's app key,
  exactly as now.

### 6.8 The `tenant` role and deploy order

1. Load and validate every manifest and registry entry (schema, references, forbidden fields, subnets, ports, names).
   Any failure stops the play here, before a file is written.
2. Pre-flight (`site.yml` pre_tasks): a tenant with no directory on the edge yet (its first deploy, a migration, a
   rebuild) must have usable secrets and settings, or the play stops before any role changes the edge, naming tenants
   and keys (a setting by path and failed rule).
3. Departed tenants (pre_tasks): each directory under `tenants/` whose name is not a registered tenant is brought down
   by its directory name (`-p <name>`, never `-v`) and removed, before the core starts and needs their loopback ports.
   A directory whose name is not a valid tenant name stops the play before anything is stopped or removed.
4. Render the core: compose file (with the link networks), Caddyfile, Gatus config, Authelia clients, split-horizon
   records, backup scripts. Tenant-derived parts come from loops over the validated tenants. Bring the core up
   (unchanged "Start the stack", with `remove_orphans`).
5. For each tenant: check secrets and settings (reported by key and setting path), write env files and secret files, render its compose file,
   create a missing adopted volume, `docker compose up --wait`, then restart a service whose secret files changed. A
   tenant failure is recorded and the loop continues. (During the migrations the loop also removed `retire_networks`
   first and `retire_paths` last; 6.5.)
6. The later roles run as before; the dead-man (`roles/monitoring`) and `diag-boot` cover every tenant project as they
   do the core, and `tls-check` lists the tenants' public names.
7. A `post_tasks` entry fails the play naming the tenants that failed, so the core and the later roles converge first.

Restart shape: env-file changes need no handler (EDGE-04). A service with `files` gets the hash-compare restart that
commsgun's SMTP TLS files use today, generated per service, with `docker compose -f <tenant compose> restart <svc>`
(EDGE-03).

### 6.9 Migration and cutover

Order: happybabytracker (no cross-service contracts), then webhooks-mcp (two routes, one the staging VM may reach, an
`mcp` OIDC client), then commsgun (fixed addresses, secret files, the admin CLI profile, the link, object settings).
One PR and one deploy per tenant.

Per tenant, the cutover deploy:

- The tenant's services, network and volume leave the core compose file; `--remove-orphans` removes the old containers.
- The tenant project adopts the existing volume through `adopt_volumes` (`external: true`, `name: edge_<volume>`), so
  no data moves and the backup paths stay valid; the deploy creates it if it is missing (a rebuilt host).
- Expected downtime is the seconds between the old container stopping and the new one passing its health check.
- Rollback was designed as reverting the PR and deploying: the tenant is stopped as a departed tenant before the core
  starts, and the service returns to the core project on the same volume. As built, each move is a merge commit
  (`git revert -m 1`), later work built on all three, so the revert conflicts and is resolved by hand to pass `ci`, and
  since the one-time settings were removed it goes with a revert of their removal; moving out again is two more
  deploys in order. Fixing forward on the tenant path comes first (`docs/runbooks/onboard-service.md`, "Roll back a
  move out of the core").

commsgun's deploy kept the `authelia-smtp` network where it was: the link is a network of the core project with the
Docker name it already had (6.7), so only commsgun's own network (`retire_networks`) was replaced.

### 6.10 Tests

- New: `scripts/tenant-manifest-test.py` covers the schema, the forbidden fields, interpolation, subnet and port
  collisions, using fixture manifests on `example.com` values.
- Kept as they are: `caddy-routing-test.sh`, `gatus-config-test.py`, `portal-zones-test.py`, `edge-backup-test.py`,
  `authelia-config-test.py`, `secrets-keys-test.py`, `sso-stack-test.py`.
- "Kept" means their assertions survive, not that the files are untouched: these tests render templates with plain
  Jinja or ad-hoc `ansible -m template` from raw group_vars, so each gains a shared helper that computes the tenant
  model first. Harness edits ride in the migration PRs. (Author's call.)
- The per-tenant `*-config-test.py` scripts are retired only when the generic test covers the same assertion; each
  retirement is listed in that tenant's PR.
- App-specific cross-field checks that a schema cannot express (commsgun: `default_sender` is one of `senders`, senders
  only for registered email apps) are dropped: see section 10.

## 7. Pass conditions

For each tenant migration, shown with output from that session:

1. Before the change, the rendered env files, the tenant's Caddy handles and its Gatus endpoints are captured. After it,
   env files are equal as Docker Compose parses them (the tenant role always single-quotes), a JSON value such as
   `COMMSGUN_CONFIG` as parsed JSON; service names need no substitution (`<tenant>-<service key>`). Caddy is compared on behaviour (the
   adapted JSON: same hosts, paths, limits, upstreams, handle order); matcher and rate-limit zone names may change and
   each PR lists its renames. Gatus endpoints keep their names where the `<tenant>-<probe name>` rule yields them; the
   one known exception is `webhooks-ingest-private`, which becomes `webhooks-mcp-ingest-private` and starts a new
   history. No `external-endpoints` key changes (EDGE-10). (Author's call.)
2. `ci` is green on the PR.
3. `deploy` (tailnet) succeeds; `verify` is green.
4. The tenant's Gatus endpoints are healthy, and the next scheduled backup and restore drill pass.
5. A deliberately broken fixture tenant (bad image digest) in the stack test leaves the core healthy and fails the play
   only at the end.

## 8. Docs to update in the same PRs

`docs/runbooks/onboard-service.md` (the new path for an edge tenant), `docs/context-constitution.md` (EDGE-05, EDGE-07,
EDGE-11 change; a new seam for the manifest boundary), the commsgun and happybabytracker runbooks where they name
compose commands or paths, `secrets/README.md`, `CLAUDE.md` context guide, and one `docs/decisions.md` entry for the
per-tenant project decision.

## 8a. Tenant repositories

Stage 1 changes no tenant repository. Manifests are written in this repo, images and container ports stay as they are,
and every value a tenant reads still arrives through its env file.

Two things to check there, neither a code change by default:

- commsgun must itself refuse a config whose `default_sender` is not among `senders`, since the platform stops
  asserting it (section 10). It does (`api/internal/config/config.go`), so no commsgun change was needed; a sender
  entry for an unregistered app is unused.
- Tenant docs that quote edge wiring (webhooks-mcp `docs/contracts.md`, the commsgun spec) may name compose files or
  paths that change: service names stay (`commsgun-api`, now in project `commsgun`), but compose commands take the
  tenant's `-f /opt/edge/tenants/<name>/compose.yml`. Those are doc updates.

Tenant repos change in later stages: stage 4 moves each manifest into its tenant's repo with a contract test, and
stage 5 makes the template produce that layout.

## 9. Left to the builder

- Exact JSON Schema layout and field spellings beyond the sketch.
- How `init_secrets.py` reads manifests (it must keep `fill_missing` semantics and whole-set creation for `tls_set`
  and OIDC pairs).
- The filter plugin's internals and the shape of the per-tenant compose template.
- Whether the tenant loop is `include_tasks` per tenant or a block with `rescue`.

## 10. Settled with the owner after review

1. **SSO P6 lands first.** No tenant migration starts until P6 PR B (happybabytracker on `happybaby.public`, its login
   zones and OIDC env) is deployed. The happybabytracker manifest then captures that final public shape, and the
   equivalence baseline of section 7 is taken after P6. The sketches in 6.3 and 6.5 show the pre-P6 shape and are
   illustrative only.
2. **App-specific cross-field checks are dropped from the platform.** The platform keeps what a schema expresses
   (patterns, enums, lengths, required keys); anything beyond that is the app's own start-up refusal, confined to its
   project. The goal is a lean, reusable platform that carries no single app's rules.

## 11. Refined during implementation (2026-12-02)

Each item is applied in place above. The reasoning is in the plan (`docs/superpowers/plans/2026-12-02-stage1-tenant-manifest.md`),
the migration pull requests, and `docs/decisions.md`.

- Compose service names are `<tenant>-<service key>`; env files and the app contracts keep their names (6.3, 6.4, 7, 8a).
- A link is a network of the core project named `edge_<link>`, external to the tenant; the SMTP CA file is named after
  the link (6.7, 6.9).
- Env equivalence is judged as Docker Compose parses the files; `COMMSGUN_CONFIG` as parsed JSON (6.4, 7).
- Secret problems are computed under `no_log` and reported by key name from a task without it (6.3, 6.4).
- Tenants with no directory on the edge have their secrets checked before any role runs; only a directory counts (6.8).
- Departed tenants are stopped before the core, by directory name, only when that name is a valid tenant name, never
  with `-v` (6.8). During the migrations, registry `retire_paths` and `retire_networks` removed what a tenant replaced;
  both were removed once the three moves were deployed (6.5).
- An adopted volume is created when missing and never removed (6.5, 6.9).
- "Every tenant is deployed" is a `post_tasks` check, so the core and the later roles converge first; the dead-man and
  `diag-boot` cover tenant projects; `tls-check` lists tenant public names (6.8).
- Patterns: `$` is the end of the string, `[]`/`[^]` keep their ECMA meaning, an uncompilable pattern is refused, and
  `patternProperties` is refused in a declared schema; the remaining dialect differences are listed (6.3). A declared
  schema must pass the 2020-12 meta-schema and its `$ref`s resolve within it (6.3).
- Authelia's `custom` lifespans key is absent when no manifest declares a lifespan; the MCP route's rate limit is the
  shared `ratelimit.mcp`; the general zone is named per tenant, or per route when a tenant has several (6.3).
- The tests that pin the real edge (its tenant list, its OIDC clients and groups, the OIDC pair count) list a new tenant
  too, so adding one touches those tests but no role or template (section 3's goal, narrowed).
- Stage 5 recorded two amendments from the tenant kit design (its § 6.13): `roles` and `oidc[].groups` (6.3).
- The final review's fix wave: URL paths are an allow-list, the core's names and every derived name are unique, patterns
  are bounded, and a setting that fails its schema is a named pre-flight problem (6.3, 6.8).
