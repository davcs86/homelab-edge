# Stage 5: Tenant Kit and Template Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tenantkit new` produces a tenant repository (API, optional UI and MCP) with working user management and access control, green CI and a manifest the platform accepts; shared code lives in the kit and reaches tenants as one version bump.

**Architecture:** One repo, `davcs86/homelab-tenant-kit`, publishes a Go module (`/go`), two npm packages, the kit's protobuf options, a pinned codegen image, the `tenantkit` scaffolder and the agent skills, all under one version. Contracts are protobuf over Connect; one interceptor chain authenticates, validates and authorizes every call, and MCP tools dispatch through that same chain. `davcs86/homelab-tenant-template` is a thin template that refreshes itself from kit releases.

**Tech Stack:** Go 1.27 (standard library HTTP, Connect, protovalidate, `modernc.org/sqlite`, pgx), buf, SvelteKit with Svelte 5, shadcn-svelte on Tailwind 4, pnpm, Playwright, GitHub Actions, npm trusted publishing.

**Spec:** `docs/superpowers/specs/2026-12-02-tenant-kit-and-template-design.md`

## Global Constraints

- Go module path `github.com/davcs86/homelab-tenant-kit/go`; npm packages `@hom3lab/tenant-kit-ui` and `@hom3lab/tenant-kit-server`; scaffolder binary `tenantkit`.
- One version for every artifact; a release creates tags `vX.Y.Z` and `go/vX.Y.Z` on the same commit.
- No username, email or password literal in the kit, a generated repo, a migration or an image, outside tests. Migrations create roles, never people.
- Images run as uid 10001 on a read-only root filesystem, carry `org.opencontainers.image.revision`, and are tagged by commit. Reference memory budget: 96 MB API, 192 MB UI.
- Logic is written once, in Go. TypeScript holds UI-server concerns only. No layer exists only to adapt one transport to another.
- The scaffolder generates; it never deletes a file the tenant owns. Kit-owned files carry the header `# tenantkit: generated, do not edit` (or the comment form of their language).
- Every dependency is pinned (Go by `go.sum`, npm by lockfile, images by digest, buf plugins in the one codegen image). Before pinning any of these, confirm the current API from its documentation: the Go MCP SDK, Connect for Go and for ES, protovalidate, the protobuf-to-JSON-Schema generator.
- Passwords: argon2id. Sessions: opaque tokens stored as SHA-256 hashes, held by the API.
- Tasks 6-10 each need one platform change (spec 6.13), made in whichever platform repo is live: `homelab-edge` before stage 4's cutover, `davcs86/homelab-platform` after.

## Review Focus

1. An RPC with no permission option: code generation fails naming the method; nothing is public by omission. (Task 1)
2. A valid session or token for a user who lost their role: the next call is denied, on every transport. (Tasks 2, 4, 7, 8)
3. A list RPC called by a user with grants on some resources only: the result contains those resources and no others. (Task 4)
4. `tenantkit add mcp` on a repo where the tenant edited a kit-owned file: the scaffolder stops and names the file; it overwrites nothing silently. (Task 5)
5. An MCP access token with the right audience but from a different issuer, an expired one, and one missing the required scope: 401, 401 and 403 with the documented `WWW-Authenticate` values. (Task 7)

## File Structure (kit repo)

```
proto/tenantkit/auth/v1/options.proto     method and field options
codegen/Dockerfile                      buf and every plugin, pinned once
go/                                     the Go module
  cmd/tenantkit/                          scaffolder
  cmd/protoc-gen-tenantkit/               permission constants (Go, TS) and MCP tool schemas
  app/ config/ store/ migrate/ identity/ session/ acl/ principal/ rpc/ mcp/ health/ admincli/
  internal/refsvc/                      reference service used by the kit's own tests
  scaffold/templates/                   what `tenantkit` writes
ui/packages/tenant-kit-ui/                design system
ui/packages/tenant-kit-server/            SvelteKit server kit
skills/                                 agent skills
testdata/configs/                       the covering set of `tenantkit.yaml` files
.github/workflows/{ci,release}.yml
```

---

### Task 1: Contracts and code generation

**Files:** `proto/tenantkit/auth/v1/options.proto`, `codegen/Dockerfile`, `go/cmd/protoc-gen-tenantkit/`, `go/internal/refsvc/proto/ref/v1/ref.proto`, `buf.yaml`, `buf.gen.yaml`, `.github/workflows/ci.yml`

**Interfaces:**
- Produces, in `options.proto`:
  - Method option `access` with exactly one of: `permission: "<resource>:<action>"`, `public: true`, `service: true`.
  - Method option `mcp_tool { string description = 1; }`.
  - Field option `resource { string type = 1; }` marking the request field that carries a resource id.
- `protoc-gen-tenantkit` outputs per package: `permissions.gen.go` (`const PermReportRead = "report:read"`, `var Methods map[string]MethodAccess`), `permissions.gen.ts`, and `mcp_tools.gen.json` (`[{name, description, method, input_schema}]`).
- `MethodAccess{Permission string; Public, Service bool; ResourceType, ResourceField string; MCPTool bool}`.
- CI job `contracts`: `buf lint`, `buf breaking` against the base, regenerate and `git diff --exit-code gen/`.

- [ ] **Step 1: Write failing tests** `go/cmd/protoc-gen-tenantkit/plugin_test.go`: `TestMethodWithoutAccessFails` (error names the method), `TestPermissionConstantsGenerated`, `TestMCPToolSchemaFromMessage` (required fields and types of a sample message), `TestResourceFieldRecorded`.
- [ ] **Step 2: Run** `go test ./cmd/protoc-gen-tenantkit/...`. Expected: FAIL.
- [ ] **Step 3: Implement** the options, the plugin and the codegen image.
- [ ] **Step 4: Run** the tests and the `contracts` job. Expected: pass.
- [ ] **Step 5: Commit** `feat(contracts): access, MCP tool and resource options with code generation`.

### Task 2: The interceptor chain

**Files:** `go/principal/`, `go/acl/authorizer.go`, `go/rpc/`, `go/health/`, `go/app/`, `go/config/`, `go/internal/refsvc/`

**Interfaces:**
- `principal.Principal{Kind principal.Kind; UserID, Username string; Roles []string; Service string; Scopes []string}` with kinds `Anonymous`, `User`, `Service`; `principal.FromContext(ctx) Principal`.
- `rpc.Authenticator` interface: `Authenticate(ctx, http.Header) (principal.Principal, bool, error)`; the chain tries each in order.
- `acl.Authorizer` interface: `Allow(ctx, principal.Principal, permission string, resourceType, resourceID string) (bool, error)` and `Visible(ctx, principal.Principal, permission, resourceType string) (all bool, ids []string, err error)`.
- `rpc.NewHandler(methods map[string]MethodAccess, auths []rpc.Authenticator, authz acl.Authorizer, opts ...) connect.Option` — order: recover, log (one JSON line per call, trace id from `x-trace-id` or generated), authenticate, validate (protovalidate), authorize.
- `rpc.VisibleFromContext(ctx) (all bool, ids []string)` for list methods.
- `config.Load(getenv func(string) string, spec any) error` — errors name the variable, never its value.
- `app.Run(ctx, app.Spec) error` with subcommands `serve`, `admin`, `migrate`; graceful shutdown under 10 s.
- `health.Handler(checks ...health.Check) http.Handler` serving `/healthz`.

- [ ] **Step 1: Write failing tests** `go/rpc/chain_test.go` against `refsvc`: `TestPublicMethodNeedsNoPrincipal`, `TestPermissionDeniedWithoutRole` (Connect code `permission_denied`), `TestUnauthenticated`, `TestInvalidRequestIsRejectedBeforeAuthorize`… as `invalid_argument`, `TestServiceOnlyMethodRefusesUsers`, `TestResourceIDReachesAuthorizer`, `TestConfigErrorNeverContainsTheValue`, `TestOneLogLinePerCallWithTraceID`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** with `-race`: pass.
- [ ] **Step 5: Commit** `feat(rpc): one chain for authentication, validation and authorization`.

### Task 3: Storage and migrations (SQLite)

**Files:** `go/store/`, `go/migrate/`, `go/store/sqlite/`

**Interfaces:**
- `store.Open(ctx, store.Config{Driver, DSN, DataDir}) (*store.DB, error)`; `DB.Writer()` and `DB.Reader()` return `*sql.DB`; SQLite uses WAL, one writer connection, a read-only pool, foreign keys, busy timeout.
- `migrate.Stream{Name string; FS fs.FS; Dialect string}`; `migrate.Run(ctx, db, streams ...Stream) error` — files `NNNN_name.sql`; each stream has its own version row; refuses a gap, a duplicate, or a stored version newer than the binary; an applied file is never rerun.

- [ ] **Step 1: Write failing tests:** `TestAppliesInOrderPerStream`, `TestRefusesGap`, `TestRefusesDuplicate`, `TestRefusesNewerStoredVersion`, `TestTwoStreamsAreIndependent`, `TestConcurrentWritersDoNotCorrupt` (race test on the writer).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run:** pass.
- [ ] **Step 5: Commit** `feat(store): SQLite driver and two-stream migrations`.

### Task 4: Local identity, sessions, access control and the admin CLI

**Files:** `go/identity/` (`identity.go`, `local/`), `go/session/`, `go/acl/` (`roles.go`, `store.go`, `grants.go`), `go/admincli/`, `go/migrate/kit/sqlite/*.sql`

**Interfaces:**
- Kit tables: `users(id, username UNIQUE, disabled, created_at)`, `identities(user_id, issuer, subject, secret_hash, UNIQUE(issuer, subject))` with issuer `local` for passwords, `sessions(token_hash PK, user_id, source, expires_at)`, `roles(name PK)`, `role_permissions(role, permission)`, `assignments(user_id, role)`, `grants(user_id, resource_type, resource_id, role)`, `access_tokens(token_hash PK, user_id, name, scopes, expires_at)`.
- `acl.LoadRoles(fs.FS, path) (acl.RoleSet, error)` reads `acl/roles.yaml`: `roles: {<name>: [permissions]}`, `scopes: {<name>: [permissions]}`, `services: {<name>: [permissions]}`; `acl.RoleSet.Migration(dialect) string` renders the idempotent role migration.
- `identity.Source` interface: `Name() string`; `Authenticate(ctx, username, password string) (identity.Result, error)` where `Result{Issuer, Subject, Username string; Groups []string}`.
- `session.Manager`: `Create(ctx, userID, source) (token string, err error)`, `Resolve(ctx, token) (principal.Principal, error)`, `Revoke`; it is an `rpc.Authenticator` reading the header `X-Session-Token`.
- Role resolution: a user with a non-local identity takes roles from directory groups only; otherwise from `assignments`. Never the union.
- `admincli` verbs: `create <username> --role <role>` (password on stdin, min 16), `list`, `disable`, `enable`, `reset-password`, `assign`, `revoke`, `grant`, `ungrant`, `token create <username> --scope … --ttl …`.
- Until one user exists, password login is refused.

- [ ] **Step 1: Write failing tests:** `TestNoUserInAnyMigration` (scan the embedded SQL for `INSERT INTO users`), `TestLoginClosedUntilFirstUser`, `TestCreateReadsPasswordFromStdinOnly`, `TestRoleChangeAppliesOnNextCall`, `TestDisabledUserIsDeniedWithLiveSession`, `TestGrantAllowsOnThatResourceOnly`, `TestVisibleReturnsGrantedIDs`, `TestRolesNeverCombineAcrossSources`, `TestDirectoryLoginCollidingWithLocalUsernameIsRefused`, `TestSessionStoredAsHash`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run:** pass.
- [ ] **Step 5: Commit** `feat(identity): local accounts, sessions, roles, grants and the admin CLI`.

### Task 5: The scaffolder, part API

**Files:** `go/cmd/tenantkit/`, `go/scaffold/`, `testdata/configs/*.yaml`, `.github/workflows/ci.yml` (job `generate`, a matrix over the covering set)

**Interfaces:**
- `tenantkit.yaml` as in spec 6.2. Commands: `tenantkit new`, `tenantkit add <ui|mcp>`, `tenantkit check`, `tenantkit upgrade`.
- Generated tree as in spec 6.3, including `platform-tenant.yml`, `scripts/smoke.sh`, `scripts/platform-manifest-test.sh`, `.github/workflows/ci.yml`, `AGENTS.md` with `CLAUDE.md` as a symlink.
- Refusals: `mcp` without `sso` is allowed (it uses access tokens); `service_auth: mtls` is refused unless the manifest kind is the home-VM kind; an unknown part, store or identity source is refused naming the value.
- `tenantkit check` exits non-zero when a kit-owned file differs from what the current `tenantkit.yaml` and kit version would generate.
- The covering set: every value of `parts`, `store`, `identity`, `acl.resource_grants` appears in at least one file; SQLite-only until Task 10.

- [ ] **Step 1: Write failing tests** `go/scaffold/scaffold_test.go`: `TestNewIsDeterministic` (two runs, identical trees), `TestGeneratedRepoBuildsAndTests` (runs `go build` and `go test` in the output), `TestNoIdentityLiteral` (regex for emails and for `admin` as a username outside tests), `TestCheckDetectsEditedKitFile`, `TestAddNeverTouchesTenantFiles`, `TestRefusesUnknownChoice`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.**
- [ ] **Step 4: Run** the tests and the `generate` matrix: each generated repo passes its own CI steps and `scripts/smoke.sh` under `--read-only --cap-drop ALL --memory 96m`.
- [ ] **Step 5: Commit** `feat(tenantkit): scaffolder with the API part`.

### Task 6: UI packages and part UI

**Files:** `ui/packages/tenant-kit-ui/`, `ui/packages/tenant-kit-server/`, `go/scaffold/templates/ui/`, `skills/add-screen/`

**Interfaces:**
- `@hom3lab/tenant-kit-server` exports: `loadEnv(spec)`, `originGuard(origin)` (a SvelteKit `handle`), `sessionCookie` helpers, `createApiClient(baseUrl, internalToken)` returning typed Connect clients that send `X-Session-Token` and `X-Client-Address`, `oidc` (relying party with a sealed transaction cookie; used from Task 8), `healthRoutes`.
- `@hom3lab/tenant-kit-ui` exports: `tokens.css`, themes, the base components, and the screens `Login`, `Account`, `Users`, `Roles`, `AccessTokens`.
- Generated UI: uid 10001, read-only, port from the manifest, `/healthz` and `/healthz/api`; end-to-end tests with accessibility checks; a visual-regression configuration.

- [ ] **Step 1: Write failing tests:** unit tests for `originGuard` (mismatched `Origin` gives 400), the cookie sealing round trip and tamper rejection, `loadEnv` refusal messages without values; an end-to-end test of the generated UI against a stub API: login, the Users screen lists and disables a user, an axe scan of each screen passes.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** unit, end-to-end and the `generate` matrix with `parts: [api, ui]`: pass.
- [ ] **Step 5: Commit** `feat(ui): design system, server kit and the UI part`.

### Task 7: MCP and part MCP

**Files:** `go/mcp/` (`registry.go`, `server.go`, `oauth.go`, `pat.go`), `go/scaffold/templates/mcp/`, `skills/add-mcp-tool/`

**Interfaces:**
- `mcp.NewServer(tools []mcp.Tool, dispatch mcp.Dispatcher) http.Handler` — Streamable HTTP on `/mcp`; `tools` from `mcp_tools.gen.json`; `dispatch` invokes the RPC through the same interceptor chain as Connect, so a tool has no handler of its own.
- `mcp.OAuthVerifier` (an `rpc.Authenticator`): RS256 only, `typ` `at+jwt`, exact `iss` and `aud`, required scope, 60 s skew, JWKS from the issuer's discovery document on the issuer's own host, cached at most 1 h with at most one refetch per 60 s; roles from the `groups` claim or the userinfo endpoint, cached 5 min; serves `/.well-known/oauth-protected-resource/mcp`.
- `mcp.PATVerifier` (an `rpc.Authenticator`): `Authorization: Bearer <token>` matched by SHA-256 against `access_tokens`; principal is the token's user with the token's scopes.
- Effective permissions: role permissions intersected with the permissions of the token's scopes.
- Selection: with `sso` in `identity`, OAuth only by default; without `sso`, personal access tokens.

- [ ] **Step 1: Write failing tests** with a stub issuer (as `webhooks-mcp/tests/oauth_fixtures.py` does): `TestToolCallHitsTheSameMethodAsConnect` (a counter in `refsvc`), `TestToolCallDeniedByRole`, `TestScopeNarrowsRole`, `TestWrongIssuer401`, `TestExpired401`, `TestMissingScope403`, `TestUnknownKidRefetchesOnce`, `TestIssuerDownWithStaleKeys503`, `TestPATBoundToUserAndScopes`, `TestRevokedPATDenied`, `TestRemovedGroupDeniedWithinCacheWindow`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** after confirming the Go MCP SDK's server API. **Step 4: Run:** pass; `generate` matrix with `mcp`.
- [ ] **Step 5: Commit** `feat(mcp): tools derived from RPCs, OAuth and access-token authentication`.

### Task 8: SSO identity, with its platform change

**Files (kit):** `go/identity/oidc/`, `ui/packages/tenant-kit-server/src/oidc/`, scaffold templates, `skills/configure-identity/`
**Files (platform):** `schemas/tenant-manifest.schema.json`, `scripts/tenant_model.py`, `scripts/sso_sync.py`, `roles/stack/templates/authelia-config.yml.j2`, their tests

**Interfaces:**
- Platform: manifest `roles: [..]` makes the SSO sync ensure LLDAP groups `<tenant>-<role>`; `oidc[].groups: true` releases the `groups` claim to that client; the model exposes both.
- Kit: the UI server completes the OIDC flow and posts `{iss, sub, preferred_username, groups}` to the API's service-only RPC `CreateOIDCSession`; the API maps groups `<tenant>-<role>` to roles, creates the user on first login when at least one role matches, refuses otherwise.
- Linking for a colliding local username: the signed-in flow with `prompt=login` and `max_age=1`.

- [ ] **Step 1: Write failing tests** (platform): `test_roles_become_directory_groups`, `test_groups_claim_released_only_when_asked`. (Kit): `TestFirstLoginCreatesUserWithRoleFromGroup`, `TestNoRoleGroupIsRefusedAndCreatesNothing`, `TestGroupRemovalTakesEffectAtNextLogin`, an end-to-end login against a stub issuer.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement both sides.** **Step 4: Run:** pass.
- [ ] **Step 5: Commit** in each repo.

**The two halves meet at the manifest schema.** The kit generates `roles` and `oidc[].groups: true` only when its vendored copy of `schemas/tenant-manifest.schema.json` (`go/scaffold/edgeschema`, with its source commit in `SOURCE`) defines them. A test in `go/scaffold` asserts one of two things, with no skip: the vendored schema defines both keys and a generated SSO tenant's manifest carries them and validates; or it defines neither, the manifest carries neither, and the generated notes say what to add by hand. Until Step 6 the "defines both" branch runs against a labelled preview copy under the test's data.

- [ ] **Step 6: Re-vendor after the platform half is on the platform's `main`.** Replace `go/scaffold/edgeschema/tenant-manifest.schema.json` with the copy at that commit and record the commit in `SOURCE`; delete the preview copy and the line in `SOURCE` that names the awaited change; run the `generate` matrix. Expected: the test's "defines both" branch now runs against the vendored file, and every SSO tenant's generated `platform-tenant.yml` carries `roles` and `groups: true` and validates.
- [ ] **Step 7: Follow a platform release, not a commit (with stage 4).** Once `davcs86/homelab-platform` publishes releases, `SOURCE` records a release tag and the kit's refresh takes the schema from the newest release; the tenant-side `scripts/platform-manifest-test.sh` (stage 4, Task 5) keeps proving a tenant's manifest against the platform's published schema.

### Task 9: LDAP identity, with its platform change

**Files (kit):** `go/identity/ldap/`, scaffold templates
**Files (platform):** manifest schema and model (`ldap: true`), `scripts/sso_sync.py` (a read-only bind account per tenant), the tenant role (link the tenant's API to `lldap` on a link network), tests

**Interfaces:**
- Platform passes the tenant `LDAP_URL`, `LDAP_BASE_DN`, `LDAP_BIND_DN` and the secret `LDAP_BIND_PASSWORD`; only that tenant's API joins the link.
- Kit: bind as the service account, find the user, bind as the user to prove the password, read group membership, map `<tenant>-<role>` groups to roles; re-read on session refresh.

- [ ] **Step 1: Write failing tests** against an in-process LDAP test server: `TestBindAsUserProvesPassword`, `TestWrongPasswordRefused`, `TestRolesFromGroups`, `TestNoRoleGroupRefused`, `TestBindAccountCannotWrite` (platform, against the pinned lldap image in the existing SSO stack test).
- [ ] **Step 2-4:** FAIL, implement, pass. Confirm first that LLDAP supports a read-only account and group search as needed.
- [ ] **Step 5: Commit** in each repo.

### Task 10: PostgreSQL

**Files (kit):** `go/store/postgres/`, `go/migrate/kit/postgres/*.sql`, both dialects of the kit's queries, scaffold templates, the covering set
**Files (platform):** manifest `database: {kind: postgres}` and its wiring to `db_workloads` (this is stage 5 phase 2 on the platform side)

- [ ] **Step 1: Write failing tests:** run the whole kit test suite of Tasks 3 and 4 against both drivers through one table of drivers; `TestKitMigrationsEquivalentAcrossDialects` (same tables, columns and constraints).
- [ ] **Step 2-4:** FAIL, implement, pass (PostgreSQL from the pinned image already in the platform's versions).
- [ ] **Step 5: Commit** `feat(store): PostgreSQL driver`.

### Task 11: mTLS hook

**Files:** `go/rpc/tls.go`, scaffold templates for the home-VM kind

**Interfaces:** `rpc.TLSConfig{CertFile, KeyFile, CAFile string; AllowedPeers []string}` applied to the standard `http.Server` and `http.Client`; the interceptor maps a verified peer name to a `Service` principal. No wrapper type around the transport.

- [ ] **Step 1: Write failing tests:** `TestPeerNotInAllowListRefused`, `TestPeerBecomesServicePrincipal`, `TestPlainClientRefusedWhenMTLSRequired`.
- [ ] **Step 2-4:** FAIL, implement, pass. **Step 5: Commit** `feat(rpc): mutual TLS for directly connected services`.

### Task 12: Skills, release and the template repo

**Files (kit):** `skills/{setup-tenant,add-rpc,add-role-or-permission,add-migration,add-mcp-tool,add-screen,add-part,configure-identity,platform-manifest,release}/SKILL.md`, `.github/workflows/release.yml`
**Files (`davcs86/homelab-tenant-template`):** `AGENTS.md`, `CLAUDE.md` (symlink), `tenantkit.yaml`, `.agents/skills/` with `.claude/skills` linking to it, `.github/workflows/refresh.yml`, `README.md`

**Interfaces:**
- `release.yml`: on a manual run with a version, after green CI and the full cross product of `tenantkit.yaml` choices: tag `vX.Y.Z` and `go/vX.Y.Z`, publish both npm packages with trusted publishing (no stored token), push the codegen image by digest.
- `refresh.yml` in the template: weekly; sets the kit version in `tenantkit.yaml` and replaces the vendored skills from the newest kit release, committing with its own workflow token.
- Each skill states when to use it, the commands to run and the check that proves it worked.

- [ ] **Step 1: Write the skills and a test** `skills_test.go` that every skill named in spec 6.11 exists, has the required sections, and every command it cites exists in `tenantkit` or the generated repo.
- [ ] **Step 2: Dry-run the release** on a pre-release version; confirm the Go module resolves through the proxy and both packages install with no token.
- [ ] **Step 3: Populate the template repo;** the owner ticks "Template repository". Create a repo from it, run `tenantkit new` with the defaults, and confirm its CI is green and its `platform-tenant.yml` passes the platform schema.
- [ ] **Step 4: Release `v1.0.0`.**

## Pass conditions (spec section 7)

1. Every configuration in the covering set generates a repo whose CI and hardened smoke test pass.
2. `TestToolCallHitsTheSameMethodAsConnect` and its denial twin prove one method and one decision across UI, service and MCP.
3. `TestNoIdentityLiteral` and `TestNoUserInAnyMigration` pass.
4. For each identity source, the first administrator exists only through the documented bootstrap, and a person with no role is refused.
5. `tenantkit add mcp` on an API-and-UI repo equals generating all three at once (a tree comparison in the `generate` job).
6. The generated `platform-tenant.yml` passes the platform's schema test.
7. A kit bump in a generated repo is one pull request changing the pin and only kit-owned files.

## Steps only the owner can do

- Attach `homelab-tenant-kit` and `homelab-tenant-template` to the working session with write access.
- Configure npm trusted publishing for the `hom3lab` organisation and the kit repo.
- Tick "Template repository" on `homelab-tenant-template`.
