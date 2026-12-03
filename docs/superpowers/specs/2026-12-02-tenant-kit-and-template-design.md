# Tenant kit and tenant template (platform split, stage 5)

Status: draft for owner approval; planning only, nothing is implemented in this session. Date: 2026-12-02.

Builds on `2026-11-30-tenant-manifest-design.md` (stage 1). Repositories: `davcs86/homelab-node-kit` (Go module `github.com/davcs86/homelab-node-kit/go`) and
`davcs86/homelab-node-tenant`. The npm scope is `@hom3lab`, the owner's npm organization; packages `@hom3lab/node-kit-ui` and `@hom3lab/node-kit-server`.

## 1. Intent

A new service for the edge should start from a repository that is almost ready to plug in: API, UI, MCP and design
system available as parts, user management with access control already working, an agent harness that knows how to
configure it, and a manifest the platform accepts. The code those services share must live in one place, so a fix
reaches every tenant as a dependency bump instead of a hand-copied patch.

Evidence for the second point, from the owner's own repos (surveyed 2026-12-01):

- commsgun and happybabytracker were copied from each other and now differ in migration layout, token names, session
  header, where the login limiter runs and how the first admin is created.
- xstockstrat has no shared runtime library. Config watchers exist in 3 Go, 4 Python and 3 TypeScript copies held
  identical by CI guards, the permission bits are ported by hand across languages, and one watcher bug lives in a
  single language's copy. Its stated cause is per-service Docker build contexts; published libraries remove it.

## 2. Decisions the owner made

- Shared code lives in versioned libraries; the template is thin.
- Approach X: one kit repo (libraries, skills, scaffolder), a thin template repo, and a scaffolder that writes only the
  chosen parts and records the choices.
- Parts on offer: API, UI, MCP, design system. Scaffolding is Go only; Python is not offered for now.
- Storage (SQLite or the Postgres server) and identity source (local, LDAP to LLDAP, SSO) are chosen at repo setup.
- LDAP is for tailnet-only services on the edge, so it is a platform feature (bind account and link to LLDAP).
- The ACL shape is chosen at setup. Model in 6.6, accepted by the owner.
- No user appears in code or migrations; people are bootstrapped by scripts, the CLI or directory membership.
- MCP is Go inside the API, in a clean DRY architecture: one service layer, one authorization point.
- Design system is a shared, versioned npm package plus skills.
- Data contracts are protobuf with buf.
- Agent files follow the generic `AGENTS.md` convention.
- mTLS between services is welcome if it needs no extra adapters or wrappers.
- xstockstrat is not moving onto the kit in the near future; the kit should not prevent it.

## 3. Goals, non-goals, anti-goals

Goals

- `nodekit new` produces a repository whose CI is green, whose images pass the smoke test and whose manifest the
  platform schema accepts, for every supported combination of choices.
- A part can be added after setup (`nodekit add mcp`) without hand-copying.
- A business operation is written once and is reachable from the UI, from other services and from MCP.
- One authorization decision point serves every transport.

Non-goals

- Migrating commsgun, happybabytracker, webhooks-mcp or xstockstrat onto the kit. Each is a later, separate decision.
- Python or other service languages; a Python client library.
- OpenTelemetry export. The kit logs structured JSON and propagates a trace id; a collector is a later addition.
- The home-VM app kind (stage 5, phase 2 of the template). When it arrives it mirrors the edge names: a tenant's manifest for the
  home side is `home-tenant.yml` and the registry is `home_tenants`, beside the edge's `edge-tenant.yml` and
  `edge_tenants` (owner's decision). Its design takes `2026-11-25-hermes-agent-local-llm-design.md` § 7.1 as an input:
  Hermes is the first third-party home tenant (owner, 2026-12-02).

Anti-goals

- A user, email or password in code, a migration, a fixture shipped to production, or an image.
- Logic duplicated between Go and TypeScript. TypeScript holds UI-server concerns only.
- A wrapper layer whose only job is to adapt one transport to another.
- A scaffolder that prunes a full template. It generates; it never deletes user code.

## 4. Constraints

- Everything the stage 1 manifest forbids still holds: no host ports, no privileged containers, uid 10001, read-only
  root filesystem, named volumes, loopback publishing, names only under `*.private` / `*.public`.
- Memory on the edge is tight (2 GB droplet). The reference budget is today's: about 96 MB for an API, 192 MB for a UI.
- Images carry the `org.opencontainers.image.revision` label; the bump workflow depends on it.
- Images are tagged by commit and pinned by digest; merging to a tenant's `main` deploys nothing.
- The existing stack is the base: Go 1.27 on the standard library HTTP server, SvelteKit with Svelte 5, shadcn-svelte
  on Tailwind 4, pnpm, argon2id, sessions held by the API.

## 5. Approaches

**X. Kit repo, thin template, scaffolder (chosen).** Choices are recorded, so parts can be added later and every
combination is generated and tested in the kit's CI. Costs a scaffolder to build and test.

**Y. Kit repo, full template, prune at setup.** A readable all-on template, but pruning is fragile, runs once, and a
removed part can only return by hand.

**Z. Kit repo, several templates.** No generator, but shapes multiply with two stores and three identity sources and the
templates drift apart.

The owner picked X.

## 6. Design

### 6.1 Repositories and published artifacts

| Repo | Publishes |
|---|---|
| `davcs86/homelab-node-kit` (public) | Go module (`/go`), npm packages `@hom3lab/node-kit-ui` and `@hom3lab/node-kit-server`, the kit's protobuf module, a pinned codegen image, the `nodekit` scaffolder, the skills |
| `davcs86/homelab-node-tenant` (public template) | Nothing; it is the starting point |

One kit version covers all artifacts, so a tenant pins one number. A release creates the tag pair `vX.Y.Z` and
`go/vX.Y.Z`, which Go requires for a module in a subdirectory.

Where artifacts are fetched from (author's calls): npm packages on the public npm registry, so installs need no token;
the Go module through the public module proxy; the kit's protobuf files vendored into the tenant by `nodekit`, so
codegen needs no registry.

The template repo contains only: `AGENTS.md`, `nodekit.yaml` with defaults, the pinned kit version, the skills, and a
README. A scheduled workflow in the template repo refreshes its pin and skills from the newest kit release with its
own workflow token, so it is never maintained by hand and the kit needs no cross-repo token. It is a convenience (one-click start, agent-ready from the first commit); `nodekit new` in an empty
repository gives the same result. Setup is `go run github.com/davcs86/homelab-node-kit/go/cmd/nodekit@<version> new`, run by a person or by an agent
following the `setup-tenant` skill.

### 6.2 Choices (`nodekit.yaml`)

```yaml
kit: v1.4.0
name: reports
parts: [api, ui, mcp]          # api is always present; design system comes with ui
store: sqlite                  # sqlite | postgres
identity: [sso]                # non-empty subset of local, ldap, sso
acl: {resource_grants: false}  # roles only, or roles plus per-resource grants
service_auth: token            # token; mtls only with the home-VM kind (6.9)
exposure: private              # default zone suggested in the manifest: private | public
```

`nodekit check` fails CI when generated wiring no longer matches this file. `nodekit add <part>` and
`nodekit upgrade` rewrite only files the kit owns.

File ownership is explicit. Kit-owned files carry a header and are regenerated (entry-point wiring, Dockerfiles, CI
workflow, codegen config, manifest skeleton, vendored skills). Everything else is written once and belongs to the
tenant (services, protos, migrations, screens, roles file).

### 6.3 Generated repository layout

```
proto/<name>/v1/*.proto        contracts (tenant-owned)
gen/                           generated code, committed, checked for freshness in CI
api/cmd/<name>-api/            entry point (kit-owned wiring): serve | admin | migrate
api/internal/service/          business operations, one implementation per RPC (tenant-owned)
api/internal/store/            queries in the chosen dialect; migrations/NNNN_*.sql
api/acl/roles.yaml             roles and their permissions (tenant-owned, declarative)
ui/                            SvelteKit app using @hom3lab/node-kit-ui and @hom3lab/node-kit-server   (if part ui)
edge-tenant.yml                manifest for the platform, with a contract test
AGENTS.md, .agents/skills/     agent harness; CLAUDE.md is a symlink to AGENTS.md
scripts/smoke.sh               hardened container smoke test
.github/workflows/ci.yml       kit-owned
```

### 6.4 Contracts

- Protobuf, linted and checked for breaking changes with buf. Layout `<name>/v1`; changes are additive in place, a
  breaking change is a new `v2` package.
- Transport is Connect on the standard library HTTP server. One handler answers Connect, gRPC and gRPC-Web, so no RPC
  is implemented twice.
- The kit's protobuf module adds three things used on every RPC:
  - validation rules on messages (protovalidate);
  - a method option naming the required permission, for example `(nodekit.auth.v1.permission) = "report:read"`, or
    marking the method public or service-only;
  - a method option exposing the RPC as an MCP tool, with its description.
- Code generation produces Go and TypeScript stubs, permission constants for both languages, and JSON Schemas for MCP
  tool inputs. Generated code is committed; CI regenerates and fails on a diff.
- Plugin versions are pinned once, in the kit's codegen image. Tenants run codegen through that image only.
- The tenant manifest stays YAML validated by the platform's JSON Schema; it is configuration, not an API.

### 6.5 Request flow: one authorization point

```
browser -> UI server (session cookie) -+
other service (token or mTLS) ---------+-> Connect interceptors -> service method -> store
MCP client (OAuth access token) -> MCP +   1 authenticate -> Principal
                                           2 validate request
                                           3 authorize: permission option (+ resource grant)
```

- A `Principal` is who is calling: a user (with roles), a service, or anonymous. Every transport produces one.
- The interceptor chain is the only place authentication, validation and authorization happen. Service methods receive
  a principal that is already allowed and contain no transport code.
- MCP is not a second API. The kit registers each RPC marked as a tool and dispatches a tool call through the same
  interceptor chain to the same service method. There is no per-tool handler to write.
- An MCP caller's effective permissions are the user's role permissions intersected with the permissions of the scopes
  in the access token.

How an access token becomes a user principal (author's calls):

- With `sso` among the identity sources, MCP uses OAuth: the access token is issued by Authelia and verified as
  described in 6.8. This is the default.
- Without `sso` (owner's decision), MCP accepts a bearer header carrying a personal access token. A signed-in user
  creates one on their account screen, or an operator with the CLI (`admin token create <username>`); it is shown
  once, stored as a hash, bound to that user, limited to chosen scopes and given an expiry. The principal is the
  token's user, so roles and grants apply exactly as for a session. There is no shared static key: a key with no
  user behind it could not pass the ACL. (Token shape is the author's call.)
- A tenant with `sso` does not also accept personal access tokens on MCP unless it sets that explicitly.
- For an OAuth token, roles are read from the issuer when the token is verified: the `groups` claim if the token
  carries it, otherwise the issuer's userinfo endpoint, cached for a few minutes. They never come from a record left
  by an earlier UI login, so a tenant with no UI works and a removed group takes effect quickly.
- For a personal access token, roles are the user's current ones: assignment rows for a local user, and for an LDAP
  user the groups re-read from the directory through the bind account, cached for a few minutes.
- Scopes are coarse tiers, not permission strings. `roles.yaml` declares each scope and the permissions it covers
  (for example `<name>.read`, `<name>.write`); the manifest's MCP client lists them, as stage 1 already allows.

### 6.6 Users and access control

Model (accepted by the owner):

- **Permissions** are named in the contracts (`report:read`) and generated as constants.
- **Roles** are named sets of permissions in `api/acl/roles.yaml`. A generated migration creates them. Migrations create
  roles, never people.
- **Assignments** depend on the identity source:
  - `local`: rows in the tenant's database, managed by the `admin` CLI and an admin screen.
  - `ldap` and `sso`: the manifest lists the roles, the platform creates one directory group per role named
    `<tenant>-<role>`, and membership in LLDAP is the assignment.
- **Resource grants** (optional at setup): a table granting a role on one resource to one user, the generalised form of
  happybabytracker's per-kid access.

Identity sources:

| Source | Proof of identity | User record | Role comes from |
|---|---|---|---|
| `local` | Password, argon2id, in the tenant's database | Created by CLI, admin screen or invite | Assignment rows |
| `ldap` | The API binds to LLDAP as the user; lookups use the tenant's read-only bind account | Created on first successful login | Directory groups, re-read at login and on session refresh |
| `sso` | OIDC through Authelia; the UI server is the relying party | Created on first successful login | The `groups` claim |

- A person in no role group of the tenant is refused at login; no record is created.
- More than one source may be chosen at setup; `AUTH_MODE` then selects among the compiled-in ones at run time, which
  is how today's cutovers from local to SSO work.
- Sessions are held by the API as SHA-256 token hashes, as today.

Creating the first record on login differs from commsgun and happybabytracker, which refuse auto-provisioning and
require an explicit link. Here the directory group is the grant, so a separate link would be a second, redundant
approval. (Author's call; flagged for the owner in section 10.)

When more than one source is configured (author's calls):

- A user record is found by its `(issuer, subject)` identity, never by username.
- A first directory login whose username matches an existing local user creates nothing and is refused with a prompt
  to link. Linking is the existing flow: sign in locally, then re-authenticate at the directory. This is what a
  local-to-SSO cutover uses, so no data or grant is orphaned.
- Once a user has a directory identity, their roles come from directory groups only and their assignment rows are
  ignored. Roles are never the union of both sources.

Resource grants, when chosen at setup (author's calls):

- A request field marked with the kit's resource option names the resource; the interceptor reads it.
- A call is allowed if a role gives the permission globally, or if a grant on that resource gives a role that has it.
  Grants add; they are never required on top of a global role.
- A list RPC cannot be decided by allow or deny. The kit hands the service method the set of resources the caller may
  see, and the query filters by it. This is the one place a service method takes access data from the kit.
- Grants always live in the tenant's database and are managed by the admin screen and the CLI, whatever the identity
  source, because they are about the tenant's own resources and not directory material.

Bootstrap, with no user in code:

- `local`: `<name>-api admin create <username> --role <role>`, password on stdin. Until one exists, login is closed.
- `ldap` / `sso`: put a person in the tenant's admin role group in LLDAP. Nothing runs in the tenant.
- The CLI also offers `list`, `disable`, `enable`, `reset-password` (local) and `assign` / `revoke` (local).

### 6.7 Storage

- `sqlite`: the settings both apps use today (WAL, one writer connection, a read-only pool, strict tables), file in
  the tenant's named volume, snapshot declared in the manifest's `backup`.
- `postgres`: a database and role on the Postgres server, declared in the manifest (stage 5 phase 2 adds the
  `database` block and its `db_workloads` wiring).
- The kit owns its own tables (users, identities, sessions, roles, assignments, grants) and ships their migrations and
  queries in both dialects. The tenant writes its own migrations and queries in the one dialect it chose.
- Two migration streams, kit and tenant, each numbered, embedded in the binary and applied at start or by
  `migrate`. A gap, a duplicate or a stored version newer than the binary is refused.

### 6.8 Go module packages

| Package | Provides |
|---|---|
| `app` | Entry-point skeleton: subcommands, signal handling, graceful shutdown, structured JSON logs |
| `config` | Environment loading with typed fields and refusal rules; an error never contains a value |
| `store`, `migrate` | The two drivers and the migration runner of 6.7 |
| `identity` | The three sources of 6.6 behind one interface |
| `session`, `acl`, `principal` | Sessions, the role and grant checks, the caller type |
| `rpc` | The interceptor chain of 6.5 and server/client construction, including mTLS |
| `mcp` | The tool registry over RPC descriptors, Streamable HTTP, and the OAuth resource server |
| `health` | `/healthz` with pluggable checks |
| `admincli` | The `admin` verbs of 6.6 |

The MCP OAuth resource server follows webhooks-mcp's rules, which are proven against Authelia: RS256 only, `at+jwt`
type, exact issuer and audience, a required scope, JWKS from the issuer's discovery document with caching and a
bounded refetch, and protected-resource metadata on the MCP listener.

Listeners: an internal one for RPC from the UI server and other services (never published by the manifest), and, with
part `mcp`, a second one that the manifest routes to.

### 6.9 Service callers

Two different callers exist, and they are handled differently:

- **The tenant's own UI server** calls the internal listener with a shared bearer secret generated by the platform,
  as `INTERNAL_API_TOKEN` is today. Nothing else can reach that listener.
- **Another tenant or a home service** can only arrive through Caddy on a routed name, because stage 1 gives a tenant
  no network but its own. A tenant that offers an API to others declares a third, routed listener. Each caller gets
  its own platform-generated key, the generalised form of commsgun's per-app keys, and becomes a service principal
  named after the caller. Permissions for service principals are declared in `roles.yaml` like any role.

mTLS: on the edge every cross-tenant call ends at Caddy, so mutual TLS would only cover the hop to Caddy and would
identify nobody to the tenant. The kit therefore keeps one hook, the standard library's TLS configuration on its HTTP
server and client plus a peer-name allow-list in the interceptor, and `service_auth: mtls` is offered only with the
home-VM kind, where services reach each other directly over the tailnet. No adapter is involved either way.
(Author's call; for the owner in section 10.)

### 6.10 UI packages

- `@hom3lab/node-kit-ui`: design tokens, themes and the component set (built on shadcn-svelte and bits-ui), including the
  login, account, user and role screens. A tenant overrides tokens, not components.
- `@hom3lab/node-kit-server`: the SvelteKit server side that both apps duplicate today: environment loading, the origin
  check, the OIDC relying party with its sealed transaction cookie, the session cookie, the typed Connect client that
  carries the session to the API, and health routes.
- The design rules that happybabytracker keeps in `AGENTS.md` (tokens only, accessibility checks, visual baselines)
  become a kit skill and a generated visual-regression configuration.

### 6.11 Agent harness

- `AGENTS.md` is canonical; `CLAUDE.md` is a symlink to it. Skills live in `.agents/skills/`, with `.claude/skills`
  linking to them, the layout xstockstrat already uses for vendored skills.
- Skills ship with the kit, are vendored at the pinned version and updated by `nodekit upgrade`:

| Skill | Guides an agent to |
|---|---|
| `setup-tenant` | Fill `nodekit.yaml`, run the scaffolder, set names, make the first commit |
| `add-rpc` | Add a contract method with validation and a permission, implement it once, test it |
| `add-role-or-permission` | Change `roles.yaml`, generate the migration, update the manifest's role list |
| `add-migration` | Write a tenant migration in the chosen dialect |
| `add-mcp-tool` | Mark an RPC as a tool, write its description, test it through MCP |
| `add-screen` | Build a screen from design-system components within the design rules |
| `add-part` | Add UI or MCP to an existing tenant with `nodekit add` |
| `configure-identity` | Add or change identity sources and the matching manifest blocks |
| `edge-manifest` | Edit `edge-tenant.yml` and run its contract test |
| `release` | What merging publishes, and how the edge picks it up |

### 6.12 CI

Generated tenant CI: contracts (lint, breaking, freshness), API (format, vet, static analysis, race tests), UI (check,
lint, unit, end-to-end with accessibility checks, visual baselines), images (build with the revision label, smoke
test, push by commit on `main`), the manifest contract test, and `nodekit check`.

Kit CI generates tenants from a covering set of `nodekit.yaml` files and runs each one's full CI and smoke test. Every
value of every choice is covered on each pull request; the full cross product runs before a release.

### 6.13 What this asks of the platform (amendments to the stage 1 manifest)

| Manifest addition | Platform does |
|---|---|
| `roles: [admin, editor, ...]` | Creates directory groups `<tenant>-<role>` in LLDAP through the existing SSO sync |
| `ldap: true` | Creates a read-only bind account for the tenant, passes its credentials as secrets, and links the tenant's API to LLDAP on a private network |
| `oidc[].groups: true` | Releases the `groups` claim to that client |
| `database: {kind: postgres}` | Phase 2: a workload on the Postgres server |
| `tls_set` per service | Issues a per-tenant CA and leaf certificates as secret files |

These are recorded in the stage 1 document when this design is approved.

## 7. Pass conditions

Shown with output, for the kit's first release:

1. `nodekit new` for each configuration in the covering set yields a repository whose generated CI passes and whose
   images pass the smoke test under the edge's hardening (read-only, no capabilities, memory limit).
2. For one reference tenant with parts API, UI and MCP: one RPC is called from the UI, from a service client and as an
   MCP tool, and a test proves all three hit the same method and the same authorization decision, including a denial.
3. A search of a generated repository and its images finds no username, email or password literal outside tests.
4. With each identity source: the first administrator is created by the documented bootstrap only, and a person with
   no role is refused.
5. `nodekit add mcp` on an API-and-UI tenant produces the same tree as generating all three parts at once.
6. The generated `edge-tenant.yml` passes the platform's schema test.
7. A kit version bump in a tenant is one pull request that changes the pin and regenerates only kit-owned files.

## 8. Order of work

Dependencies on the platform: steps 1 to 5 need nothing from it and can run in parallel with stage 1. Pass condition 6
and step 9 need stage 1's manifest schema to exist; the kit vendors that schema at a pinned platform ref and
`nodekit upgrade` refreshes it. Steps 6 to 8 each need one amendment of 6.13, made in whichever platform repository
is live at that time.

1. Kit protobuf module, codegen image and the `rpc` chain with a reference service.
2. `store`, `migrate`, `identity` (local), `session`, `acl`, `admincli` on SQLite.
3. Scaffolder with part API; kit CI on the covering set.
4. UI packages and part UI.
5. `mcp` and part MCP.
6. SSO, then LDAP, each with its platform amendment.
7. Postgres.
8. mTLS.
9. Skills and the template repository.

Each step is usable alone and leaves the kit's CI green.

## 9. Left to the builder

- Package internals, exact option names in the kit's protobuf module, and the generator implementation.
- The covering set of configurations for kit CI.
- How `nodekit` marks and regenerates kit-owned files.
- The exact component list of `@hom3lab/node-kit-ui` beyond the user-management screens.

To confirm when planning, because they decide effort and not shape: the Go MCP SDK's support for registering tools
from descriptors; the protobuf-to-JSON-Schema generator (the kit may need a small plugin of its own); LLDAP's support
for a read-only bind account and group search; Authelia's configuration for releasing `groups` per client.

## 10. Settled with the owner after review

1. First login creates the user record for LDAP and SSO when the person holds a role group. Agreed.
2. MCP uses OAuth through SSO by default, and a personal access token in a bearer header when SSO is not used (6.5).
3. Cross-tenant calls use per-caller keys through Caddy; mTLS waits for the home-VM kind. Agreed.
4. Kit work may start in parallel with stage 1; only the template's manifest test waits on it. Agreed.
5. One kit version for all artifacts, released as the tag pair of 6.1. Agreed.
