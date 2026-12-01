# Authelia SSO — re-spec (2026-11-23)

Status: **program closed 2026-12-01: P0–P2 and P4–P6 done, P3 (xstockstrat prod) deferred (§ 10).** It re-specs the 2026-11-15 design against `main` at `c06667e` and
the app repos at xstockstrat `6ce536f`, webhooks-mcp `c9be704`, commsgun `017db3e`, happybabytracker `d3820ab`, after two
adversarial reviews. Summaries live in `docs/decisions.md` § "SSO is Authelia" and `docs/runbooks/sso.md`; this file is the
full record. Open: § 12.

## 1. Decisions

| # | Decision |
|---|---|
| 1 | Authelia **v4.39.28** (latest, 2026-09-17), digest-pinned. **lldap** as the user store (LDAP backend), SQLite storage, in-memory sessions (no Redis), `default_policy: deny`, `two_factor` everywhere |
| 2 | Scope: **homelab only**. xstockstrat prod and staging (web + MCP), webhooks-mcp, the commsgun dashboard, happybabytracker. DigitalOcean deployments stay `AUTH_MODE=local`. Gatus and Proxmox later; headscale never |
| 3 | Portal **`auth.public.<domain>`** under the existing `*.public` wildcard (Rule 8). No second name: v4.39 derives the issuer from the request host (§ 4.2) |
| 4 | Every app is a **provider-neutral OIDC client** (OSS: forks must not depend on Authelia). webhooks-mcp is an OAuth 2.1 resource server. **No `forward_auth` for our own apps**; allowed only for third-party software without OIDC |
| 5 | **`AUTH_MODE`** per app: `local` (default) \| `oidc` \| `both`; webhooks-mcp: `static` \| `static+oauth` (transition) \| `oauth`. The homelab's steady state is **`oidc`**; `both` is switched on only to link accounts or for break-glass (§ 3) |
| 6 | **Apps own users and roles** in their database. Authelia proves identity and gates which app a person may open (one group per app). No group→role mapping |
| 7 | **Explicit linking** everywhere: a signed-in local user presses "Link SSO"; or an invite is redeemed by SSO (happybabytracker). Unlinked SSO logins and MCP tokens are refused. Just-in-time provisioning only behind a flag, default off. *Amended 2026-11-24 (owner): no app implements the flag (§ 3); webhooks-mcp has no accounts and authorizes by scope (decision 16)* |
| 8 | **No passwordless accounts in xstockstrat**: every user has a local password (`create-user`, then "Link SSO"), which keeps DigitalOcean supported. 345's SSO-only end state, SSO-created users (D-6) and email linking are dropped |
| 9 | Env-seeded superusers become a **"create if empty" CLI bootstrap** plus a one-time import of today's env admin; `admin reset-password` CLI for break-glass |
| 10 | Identities keyed on **`(issuer, subject)`**. Permanent: the portal hostname (issuer and passkey RP ID), usernames (never reused), pinned `sub`s, lldap's `key_seed` |
| 11 | VMs reach `auth.public` over the home WAN; edge containers through `host-gateway` to Caddy (§ 4.2). Rate limits **path-scoped**, no IP exemption (the WAN IP is dynamic) |
| 12 | Regulation `modes: [user]`, 5 min ban; Caddy per-IP limits on top (§ 4.4) |
| 13 | Lifetimes: access token 1 h; MCP refresh 30 days, rotating; **password-reset link 1 h** (absorbs Resend's rate limiting); explicit portal session times (§ 4.5) |
| 14 | **Self-service password reset** by email for everyone; lldap is the only writer of passwords; SOPS never holds one (§ 4.10) |
| 15 | **Second factors:** `require_second_factor: true`, so another device needs an existing one. Recovery after losing every device is an **admin-present re-enrolment**; after losing Authelia's database, restore from backup first (§ 8) |
| 16 | webhooks-mcp authorizes by an app-side **`(iss, sub)` allowlist** plus scope; a **client-credentials** client for headless use. *Amended 2026-11-24 (owner): **scope only**: issuer, audience and the `webhooks-mcp` scope, which Authelia grants only to clients gated on group `webhooks-mcp`; no allowlist. Amended 2026-11-27 (owner): no client-credentials client: the access logs show no headless caller (§ 4.6)* |
| 17 | Authelia's, lldap's and commsgun's databases are in the **edge backup**; a deploy runs the backup before an Authelia or lldap digest change |
| 18 | Local logins, when switched on, are **public behind Caddy's login limits** (the pattern xstockstrat already uses); a tailnet-only rule cannot work on a `*.public` name (F9) |
| 19 | Each person's **`sub` is pinned** in two places that restore each other: Authelia's storage and an `sso-sub` attribute on their lldap user; reconciled before Authelia serves; a mismatch fails the deploy (§ 4.7) |
| 20 | Config delivery: spike compose `configs:` content (C), fall back to a mounted directory + hash-compare restart (A) (§ 4.8). *Settled 2026-11-27 by S12: **A** (Compose 5.5.1 does not recreate on a `configs.content` change)* |
| 21 | Claude.ai **and** Claude Code clients per environment; both Claude.ai callback hosts; `requested_audience_mode: implicit`. *Amended 2026-11-27 (owner): Claude.ai clients only; the edge access logs (30 days) show no local Claude Code MCP client. Adding one later is a new Authelia client, no app code* |
| 22 | People: § 7. Login is gated on lldap group **`sso_people`**; offboarding removes the person from it (lldap has no disable flag) |
| 23 | Notifier: an **SMTP submission listener inside commsgun-api, STARTTLS** with an edge-local CA, on a network shared only with Authelia; file notifier until it ships (§ 9) |
| 24 | One **browser profile per account** for people with several (`david`, `david_admin`, `david_claude`) |
| 25 | lldap admin UI at **`lldap.private.<domain>`** (tailnet-only) |
| 26 | **lldap owns people** (owner, 2026-11-23): admins add, change and offboard people in its UI; SOPS holds no people. The repo declares only the group names and the `sso-sub` attribute, which a deploy ensures exist. *Amended 2026-11-27 (owner): the deploy also creates and owns Authelia's bind account, the single exception (§ 4.10)* |

## 2. Findings that drove the changes

| # | Finding | Evidence |
|---|---|---|
| F1 | `auth.<domain>` broke Rule 8; `*.public` already has a wildcard cert | `CLAUDE.md` Rule 8; `Caddyfile.j2` `*.{{ public_zone }}` |
| F2 | commsgun: internet exposure an anti-goal; single fixed `admin`; stateless HMAC cookie (U4) with no principal | commsgun spec `2026-11-13-commsgun-design.md:48,56`; `ui/src/lib/server/session.ts:19` |
| F3 | webhooks-mcp: static `MCP_AUTH_KEY`; MCP SDK 2.3.0's `AuthSettings`/`TokenVerifier`/PRM unused; single owner | `src/webhooks_mcp/mcp_app.py:176-197`; `docs/contracts.md` C1, C4 |
| F4 | happybabytracker: env-only admin structurally not a parent; `identities` seam; internet exposure an anti-goal | its spec §5.1, §5.4 (`:137-148,184-193`), `:54,69` |
| F5 | xstockstrat 345: `implementation-ready`, 0/52 steps; email linking and auto-create; migration `053` stale; no Claude Code client | `345-authelia-sso/status.md`, `product-spec.md:54-67,364`, `merge-order.md:274` |
| F6 | Authelia v4.39 derives issuer and discovery URLs from the request host | [authelia#12250](https://github.com/authelia/authelia/discussions/12250) |
| F7 | 345 needs the cookie domain to cover each `APP_URL` → `public.<domain>` | `345-authelia-sso/design.md:373-375` |
| F8 | The edge never hairpins through its reserved IP; edge app containers are on bridge networks; no host firewall, only the cloud firewall | `docs/decisions.md:10`; `compose.yml.j2:111,138`; `roles/base` |
| F9 | Public names have no split-horizon: tailnet clients reach them over the internet, so Caddy sees their WAN IP | `headscale-config.yaml.j2:68-70`; `roles/tailscale/tasks/main.yml:84-86`; `group_vars/all/main.yml:115` |
| F10 | The file backend writes reset passwords into its file; lldap has no disable flag ([lldap#750](https://github.com/lldap/lldap/issues/750)); lldap's default image starts as root | Authelia passwords guide; lldap Docker Hub |
| F11 | `require_second_factor` applies only while a device is registered; `authelia storage` has no OAuth token revocation; plaintext SMTP is unsupported; Authelia checks NTP at start | Authelia docs (§ 14) |
| F12 | App digests reach the edge through bot PRs that change only the digest | `.github/workflows/bump-*.yml` |
| F13 | All commsgun apps share a 100/day provider cap | `group_vars/all/main.yml:91-92` |

## 3. The app auth contract (all four repos)

- **Config:** `AUTH_MODE`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_SCOPES`, `OIDC_AUTO_PROVISION`
  (default `false`). Amended 2026-11-24 (owner, app-spec PRs): no app implements auto-provisioning; commsgun and
  happybabytracker refuse `OIDC_AUTO_PROVISION` if set (even `false`), and xstockstrat has no such key: the edge never sets it. xstockstrat keeps its config-service keys (`ui/oidc.*`, `agent/oidc.issuer`) plus `auth.mode`, in place
  of 345's issuer-presence switch and `password_login_enabled`.
- **Modes:** `local` = password login (xstockstrat MCP: its built-in OAuth server); `oidc` = SSO only (MCP: the external
  issuer); `both` = SSO and password on one login page. The homelab runs `oidc`; `both` is a deliberate window for linking or
  break-glass, and the login page must keep working in `both` while the issuer is unreachable. xstockstrat's MCP uses its
  built-in OAuth server in `local` and `both` and the external issuer only in `oidc` (owner, 2026-11-24), so a `both` window
  cuts every Authelia-connected xstockstrat MCP connector off until the mode is `oidc` again (`sso.md` § 6).
- **Data:** users with a role; `identities(user_id, issuer, subject)` unique on `(issuer, subject)`; local passwords stay
  with the user. happybabytracker keeps its admin in a separate principal table with its own identities.
- **Relying party:** the UI server does the code flow (PKCE; `state` and `nonce` bound to the browser session; an OIDC
  transaction cookie `SameSite=Lax`), validates the ID token, then calls an internal API route (e.g. `POST /v1/session/oidc
  {iss, sub, email, name}`); the API alone resolves the identity and issues the session.
- **Callback state (owner, 2026-11-27; every app, current and future):** the callback is a cross-site top-level navigation,
  so it relies only on the transaction cookie (`SameSite=Lax`, encrypted and integrity-protected, path-scoped, ≤ 10 min,
  bound to `state`). Whatever the callback must show or bind to (purpose, `next`, the display username, the hash of the
  session it binds to, the flow's start time) is sealed in that cookie, which stays well under 4 KB and holds no other
  secret. Authorization happens only at a same-origin POST (the confirmation), which re-checks the live session against the
  bound hash; the sealed cookie alone never authorizes. Mandatory where the session cookie is `SameSite=Strict`
  (commsgun, happybabytracker); xstockstrat's `Lax` session and session-gated confirm POST already comply.
- **Signing keys (owner, 2026-11-27; no exceptions):** a token or ID token is accepted only on a key from an issuer key
  set fetched within the last **3600 s**; past that, a failed refresh refuses every token (resource servers 503, relying
  parties fail the SSO attempt). No stale-key grace window anywhere. `openid-client` relying parties call
  `enableNonRepudiationChecks` so ID-token signatures are verified (its cache refetches at 300 s and fails closed).
- **Linking:** "Link SSO" only for a signed-in local user, after local re-authentication, with `prompt=login` (S17) and a
  "you are linking <IdP user> to <account>" confirmation. Every link and every SSO invite redemption sends `prompt=login`
  and `max_age=1` (not `0`: Authelia v4.39.28 then refuses consent even after re-authentication, spike S17; owner,
  2026-11-27), and the relying party refuses unless the ID token's `auth_time` is at least the flow's start time
  minus a 30 s skew (owner, 2026-11-27); a missing `auth_time` is refused. happybabytracker invites are redeemable by SSO in `oidc`/`both`
  and by password in `local`/`both`; its reset links work only in `local`/`both` (owner, 2026-11-24). Unlinked logins:
  `not linked`.
- **Bootstrap and break-glass:** `<app> admin create <username>` (if no admin exists) and `<app> admin reset-password
  <username>`, run as `docker compose run --rm` (EDGE-03 shape). The app imports today's env admin once, at start; the env
  password is then ignored with a warning and its SOPS key retired in a later edge change, once the import is proven.
- **Switching mode without a login:** an operator changes each app's mode without signing in (env for commsgun and
  happybabytracker; for xstockstrat a runbook step that sets `auth.mode` over the tailnet).
- **Sessions:** server-side or versioned, so disabling a user or removing a role ends their sessions (commsgun amends U4).
  xstockstrat's bounded deviation: a role change reaches a web session at the next access-JWT refresh (345 FR-10).
- **Upgrade safety:** a new image keeps today's behaviour by default (`AUTH_MODE=local`, the env admin still accepted) until
  the edge sets the new variables; the import is idempotent; migrations are forward-only, so a digest is never reverted past one.
- **Conformance:** one shared list of OIDC cases (bad `state`, wrong `iss`/`aud`, expired token, unlinked `sub`, replayed
  code, link while another IdP session is live, a missing or stale `auth_time` on a link or SSO invite, an ID token on a
  key set older than 3600 s with the refresh failing) run by commsgun and happybabytracker.
- **Threat-model pass:** before an app goes public, a checklist section in its own spec (exposed routes, auth on each,
  rate limits, secrets in URLs and logs, session lifetime, CSRF), reviewed by the owner.

## 4. Edge design

### 4.1 Authelia service
- `authelia_public_hostname: "auth.{{ public_zone }}"`; a dedicated `@authelia host` handle in `*.{{ public_zone }}` before
  the `edge_sites` loop; `reverse_proxy 127.0.0.1:{{ authelia_port }}`; no `trusted_proxies` (EDGE-02; S7).
- Compose: `<<: *hardening`, `127.0.0.1:{{ authelia_port }}:9091`, named volume `authelia-data`, uid 10001, `read_only`,
  `mem_limit` 128m (§ 6, S8; EDGE-05). Digest in `versions.yml` + `docs/versions.md` row (Rule 4, EDGE-01). Its networks keep
  outbound access for the startup NTP check (or `ntp.address` is set deliberately).
- Password reset on; `identity_validation.reset_password.jwt_lifespan: 1h`;
  `identity_validation.elevated_session.require_second_factor: true`.
- LDAP backend `implementation: lldap`; `users_filter` requires membership of `sso_people` and matches `uid` only (no login
  by email), so lldap's `admin` and Authelia's bind account can never log in on the portal.

### 4.2 Back-channel paths
- **VMs** (xstockstrat UI and agent): `auth.public.<domain>` over the home WAN; the VMs already hold `tag:edge:443`.
- **Edge containers** (commsgun-ui, happybabytracker-ui, webhooks-mcp): `extra_hosts: ["auth.public.<domain>:host-gateway"]`,
  reaching Caddy (host networking) with the right name, certificate and issuer (S18).
- Every back-channel request carries `Host: auth.public.<domain>`, and Caddy passes `Host` through unchanged: v4.39.28
  serves discovery only for its configured portal URL and answers `400` for any other host (S10), so an IP address or an
  alias cannot stand in for the name.

### 4.3 Caddy
- Zones (EDGE-12 prefixes): `authelia_login` (`POST /api/firstfactor`, `/api/firstfactor/*` (re-authentication), `/api/secondfactor/*`, `/api/reset-password`, `/api/reset-password/*`, `/api/user/session/elevation`, `/api/user/session/elevation/*`; 10/min, owner 2026-11-27; per
  IP, tight); `authelia_backchannel` (discovery, `/jwks.json`, `/api/oidc/token`, `/api/oidc/revocation`; generous, S15);
  `authelia_general`.
- `authelia_session` (scoped to `public.<domain>`) stripped by `header_up Cookie` before every app upstream.
- Logs on the auth host and the newly public apps: query, `Referer` and `Location` dropped, token path segments
  (`/invite/<token>`, `/reset/<token>`) rewritten to `/invite/` and `/reset/` by Caddy's `*.public` file and stderr loggers (the
  `*.private` logger never redacted paths; corrected at P6).
- Local login POSTs (commsgun, happybabytracker, xstockstrat `POST /api/auth/login`) are public, behind `<site>_login` and
  `<site>_login_hourly` zones like xstockstrat's today; the app refuses them unless its mode is `local` or `both`.
- **Every browser POST that takes a password** sits behind the same two zones (owner, 2026-11-24; a cutover gate: the zone
  is deployed before that app's first `both`):
  - xstockstrat: `/api/auth/login` and the Link confirmation `/accounts/api/sso/confirm` (345 FR-16);
  - commsgun: `/login` and `/account` (re-auth; commsgun spec 12.5);
  - happybabytracker: `/login`, `/invite/*`, `/reset/*`, `/account`, `/account/link-sso`, `/admin/account/link-sso`
    (its spec § 5.5, § 18).
- `caddy-routing-test.sh` pins every rule above.

### 4.4 Regulation
`modes: [user]`, `max_retries: 3`, `find_time: 2m`, `ban_time: 5m`. Unban: `authelia storage bans user revoke`. Whether bans
key on the normalised username: S25.

### 4.5 Lifetimes
Access token 1 h; MCP clients' refresh token 30 days, rotated on use; authorization code default (≥ 30 s, 345 D-73);
password-reset link 1 h; portal session `expiration` 1 h, `inactivity` 15 min, `remember_me` 30 days.

### 4.6 Clients
Every MCP client: `access_token_signed_response_alg: RS256`, an explicit `audience`, `requested_audience_mode: implicit`.

| Client | Type | Group | Scopes | Redirect | Audience |
|---|---|---|---|---|---|
| `xstockstrat[-staging]-web` | confidential, `client_secret_basic` + PKCE | `xstockstrat[-staging]` | `openid profile email` | `${APP_URL}/api/auth/sso/callback` | — |
| `xstockstrat[-staging]-mcp-claude` | public PKCE | same | `xstockstrat.*`, `offline_access` | `https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback` | `${APP_URL}/agent` |
| `xstockstrat[-staging]-mcp-claude-ro` | public PKCE | same | `xstockstrat.read`, `offline_access` | same | same |
| `webhooks-mcp-claude` | public PKCE, access tokens 5 min (§ 4.11) | `webhooks-mcp` | `webhooks-mcp`, `offline_access` | Claude callbacks | `https://webhooks-mcp.public.<domain>/mcp` |
| `commsgun` | confidential, `client_secret_basic` + PKCE | `commsgun` | `openid profile email` | `${ORIGIN}/auth/callback` | — |
| `happybabytracker` | confidential, `client_secret_basic` + PKCE (owner, 2026-11-27) | `happybabytracker` | `openid profile email` | `${ORIGIN}/auth/callback` | — |

No Claude Code (loopback) or client-credentials client (owner, 2026-11-27): 30 days of edge access logs show only
Claude.ai's connector (`Claude-User`, Anthropic's egress) and Gatus on `/agent` and `/mcp`. xstockstrat's
`ui/oidc.mcp_client_id_claude_code*` keys stay empty, which hides those lines on its card (345 FR-11).

The three web clients (xstockstrat, commsgun, happybabytracker) share a `claims_policy` whose `id_token` list holds `email`
and `preferred_username`: 345's Link confirmation and commsgun's read them from the ID token. 345 also needs `auth_time`
in it (D-111): S17 showed Authelia includes it without the policy listing it (the spike's policy listed only `email`
and `preferred_username`). Scopes amended 2026-11-24 (owner):
the xstockstrat web client gains `profile`.

### 4.7 Identity, secrets and data
- **Pinned `sub`:** each lldap user carries an `sso-sub` attribute (lldap v0.6.3 accepts only `a-z`, `A-Z`, `0-9` and `-`
  in attribute names, so not `sso_sub`: P0 spike S22, 2026-11-27). Before Authelia serves, a `compose run --rm` step runs
  the storage migration, then reconciles each member of `sso_people` from `authelia storage user identifiers export`
  (read first: `identifiers add` exits 1 on any existing row for that user, even an identical one, S19): Authelia has an identifier and lldap none (first login
  minted it) → copy it to lldap; lldap has one and Authelia none (Authelia's database lost) → `authelia storage user
  identifiers add`; both and different → **fail the deploy** (S19). lldap must be up first (`depends_on`). Offboarding
  clears the attribute (otherwise a later deploy would re-apply it) and leaves the identifier: 4.39.28's CLI has no
  identifier delete, and the row is harmless (out of `sso_people`, ignored by the reconcile, usernames never reused; owner,
  2026-11-27).
  Between a first login and the next deploy, the `sub` exists only in Authelia (and its twice-daily backup).
- **Secrets** (SOPS, `init_secrets.py fill_missing`, EDGE-08, `no_log`): session secret, storage encryption key, OIDC HMAC
  secret, OIDC JWKS RSA key, client secrets **and their pbkdf2 hashes, generated once** (as `ntfy_alerts_password_bcrypt`,
  so the rendered config is stable), lldap JWT secret, `key_seed`, lldap admin password, Authelia's bind password, the SMTP
  listener's credential, CA, certificate and key (mounted read-only for commsgun's `SMTP_TLS_CERT_FILE` /
  `SMTP_TLS_KEY_FILE`), and happybabytracker's `SESSION_SEAL_KEY` (UI, ≥ 32 characters). The edge's SOPS is the source of truth for client secrets; xstockstrat's are
  copied into its config service at cutover (runbook step).
- **Never rotate:** lldap's `key_seed` (stored passwords depend on it). lldap's admin password applies only at first start;
  rotating it is a UI or CLI step, documented when the key lands in `secrets/README.md`.
- **Rotation runbook:** JWKS — add the new key, publish, wait one access-token lifetime, retire the old. Client secrets — a
  short planned outage per client.
- **Backup:** `authelia-data`, `lldap-data` and `commsgun-data` join `edge-backup.sh` in the uid-10001 private-bind-mount
  shape, with drill `integrity_check`s (`scripts/edge-backup-test.py`, `recovery.md`). A deploy runs the backup before
  changing the Authelia or lldap digest (both migrate on start); rollback = restore (`docs/versions.md`).

### 4.8 Config delivery
**A** (S12, 2026-11-27: Compose 5.5.1 kept a running container on the old `configs.content`): a directory mount plus an
unconditional hash-compare restart task, never a handler. No users file exists (lldap holds people); `compose.yml` stays free of secrets;
Authelia's `{{ env }}` template syntax is escaped from Jinja; CI validates the rendered config with the pinned image (S20): `validate-config` exits 0 but warns about every custom
scope (`xstockstrat.*`, `webhooks-mcp`), so CI passes on exit 0 and does not fail on warnings.

### 4.9 Monitoring
- **P1:** `authelia-public` (`/api/health`) and `authelia-discovery` (exact `issuer`, non-empty JWKS) through 1.1.1.1;
  `lldap-private` (its UI's health through the private name); `verify.yml` cases for the new hosts.
- **P5:** a STARTTLS probe on the SMTP listener's fixed `authelia-smtp` address (§ 9; Gatus `commsgun-smtp`: connected, certificate
  more than 30 days from expiry; amended from a TCP probe, owner Q5 2026-11-29); the commsgun probes move to the public name.
- **P6:** the happybabytracker probes move to the public name.

### 4.10 lldap (user store)
- Compose service `lldap` from a pinned **`*-rootless`** image with `user: "10001:10001"`, `<<: *hardening`, named volume
  `lldap-data` (SQLite), `read_only`, `mem_limit` 128m (§ 6, S23). LDAP (container port 3890) on the `authelia` network only.
- **Admin UI at `lldap.private.<domain>`** (owner, 2026-11-23): `lldap_ui_private_hostname`, container port 17170 published
  as `127.0.0.1:{{ lldap_ui_port }}` (EDGE-05), wired in the four EDGE-07 places (hostname var, a `host` matcher under
  `*.{{ private_zone }}` after `import deny_staging_vm`, the split-horizon `_names`, the Gatus probe). The deploy steps use
  the same loopback port. A signed-in lldap user could change their password outside Authelia's policy; the UI is for admins,
  who sign in as lldap's own `admin` (its password from SOPS, applied at first start).
- Authelia binds as a service account in `lldap_password_manager` (S21). The deploy creates and owns it (owner, 2026-11-27):
  `authelia`, in `lldap_password_manager` only, refused if it is in any SSO group, its password set from SOPS on every deploy.
- **lldap owns people** (decision 26): an admin creates each person in the UI (username, display name, email, groups, always
  `sso_people`) and offboards them by removing `sso_people`. A deploy only ensures that the group names Authelia's access
  rules reference and the `sso-sub` attribute exist; it never changes a person or a membership (S22), the bind account
  above being the single exception (owner, 2026-11-27). A new person sets a
  password with "Forgot password". No audit trail beyond lldap's own database, and no rebuild of people without a backup:
  both accepted with decision 26.
- Accepted residual: a brand-new account's first password and first second factor both come from emailed codes; an admin
  can enrol with the person to close it.

### 4.11 Revocation of MCP access (owner, 2026-11-27: C, after S27)
Access tokens are JWTs that webhooks-mcp checks offline until they expire, and a refresh survives a group removal (S4).
Decided: **C**. The `webhooks-mcp-claude` client's access tokens live **5 min** (an Authelia custom lifespan for that
client only); revoking webhooks-mcp means removing `david_claude` from `sso_people`, which stops its refresh (S24), so
access ends within 6 min (the 5 min token plus the verifier's 60 s grace; owner, 2026-11-29). `david_claude` holds only the `webhooks-mcp` group, so that removal revokes nothing else.
Removing only the `webhooks-mcp` group does not end access and is not the procedure.

Rejected, A (S27, 2026-11-27): Authelia's bearer check (`/api/authz/forward-auth`) refuses a removed person at once, but
only for opaque `authelia_at_` access tokens; it never accepts the JWT access tokens webhooks-mcp verifies. A would have
meant redesigning webhooks-mcp to introspect opaque tokens at Authelia, ~185 ms and an lldap lookup on every MCP call,
`/mcp` down whenever Authelia or lldap is, a decision 4 exception, and a Claude.ai connector that supports PAR,
`form_post` and explicit consent (unverified). Introspection does not reflect group or `sso_people` removal either.

xstockstrat's MCP is out of scope here: it accepts its built-in server's tokens in `local`/`both`, so an Authelia check
cannot sit in front of it, and disabling the user in the app already refuses its tokens within ~60 s (345 @AC-14: the MCP resolve cache lives 60 s).

## 5. Per app

| App | Edge | App repo |
|---|---|---|
| xstockstrat | Legacy `/agent/oauth/*` and register routes stay for `local` and `both` (DigitalOcean, the linking window, break-glass and rollback); the password login routes and `/accounts/api/sso/confirm` sit behind the login zones (§ 4.3); VMs back-channel per § 4.2 | 345 amended: `auth.mode` (`local`/`oidc`/`both`); explicit "Link SSO"; no email linking, no SSO-created users, no `LINKED_BY_EMAIL`/`CREATED`; unlinked MCP tokens → 403 `not linked`; issuer `https://auth.public.<domain>`; Claude.ai clients only (Claude Code keys left empty); D-74 → path-scoped zones; D-96 without access-token `email`; config migration takes the next free number at execute (060 on main-dev today) |
| webhooks-mcp | `bearer_mcp` also proxies `/.well-known/oauth-protected-resource/mcp`; `extra_hosts`; Gatus still expects 401; `AUTH_MODE`, `OAUTH_ISSUER` (no trailing slash) and `OAUTH_RESOURCE` (path exactly `/mcp`) set and removed together (C4) | `AUTH_MODE` `static`/`static+oauth`/`oauth`; JWKS `TokenVerifier` + `AuthSettings`; issuer + audience + required `webhooks-mcp` scope, no allowlist (decision 16 as amended); C1/C4 amended; CI against a stub issuer. Every `MCP_AUTH_KEY` consumer moves during `static+oauth`: Claude.ai's connector is the only one (`sso.md` § 6b). In `oauth` the edge omits `MCP_AUTH_KEY` entirely, never templates it empty: webhooks-mcp refuses a present-but-empty value at start (webhooks-mcp PR #17; P4) |
| commsgun | `commsgun.public.<domain>`; EDGE-07 undone for the private name, `ORIGIN` follows (EDGE-11); redaction moves; `extra_hosts`; a network `authelia-smtp` holding only `authelia` and `commsgun-api`; `commsgun_senders` and `commsgun_apps` gain `authelia` (`smtp_submission: true`, `send_window_seconds: 3600`); fixed IPv4 subnets (owner, 2026-11-27; outside Docker's default pools, free on the droplet): `commsgun` `172.16.200.0/28` (`ip_range` `172.16.200.0/29`, commsgun-api `172.16.200.10`) and `authelia-smtp` `172.16.200.16/28` (`ip_range` `172.16.200.16/29`, commsgun-api `172.16.200.26`); pinning the existing `commsgun` network's subnet recreates it, a short planned commsgun outage at P5 (Compose 5.5.1 recreates the network in place non-interactively, S26b: commsgun-api and commsgun-ui are stopped and recreated, bounded by the API's 30 s `stop_grace_period`); API env `ENQUEUE_ADDR`/`ADMIN_ADDR` (the `commsgun` address, 9200/9201), `SMTP_ADDR` (the `authelia-smtp` address, 9203), `SMTP_TLS_CERT_FILE`/`SMTP_TLS_KEY_FILE`, `AUTH_MODE`; UI env `OIDC_*` (never `OIDC_AUTO_PROVISION`); the CLI runs as a `commsgun-admin` service with `network_mode: none` (a plain `compose run` of the API would clash with its fixed addresses); login zones on `/login` and `/account` | § 3 contract; users table + role (`admin`); revocable sessions (U4 amended); SMTP submission listener with STARTTLS, reachable by Authelia and by host-network processes on the droplet, never published (listeners bound per network, § 9; STARTTLS and the app key are the control), app `authelia`; its messages expire with the reset link (1 h); anti-goal and single-admin non-goal amended; threat-model pass before P5 |
| happybabytracker | `happybaby.public.<domain>`; EDGE-07 undone, `ORIGIN`/`PUBLIC_ORIGIN` follow; token paths and the callback query redacted; `extra_hosts`; API env `AUTH_MODE`; UI env `OIDC_*` and `SESSION_SEAL_KEY` (never `OIDC_AUTO_PROVISION`); login zones on its six password routes (§ 4.3) | § 3 contract; admin principal table + identities; invites redeemable by SSO (password redemption refused in `oidc`); non-goal (`:54`) and anti-goal (`:69`) amended; threat-model pass before P6 |

## 6. Memory budget
Re-measure on the droplet before P1 (`free -m`, `docker stats --no-stream`): at least 400 MiB must stay free with Authelia's
and lldap's limits added (declared limits are 1024m today on 2 GB). With lldap, password checks are LDAP binds: S8 and S23
measure both services under N parallel logins.

Measured 2026-11-27 (P0; `docker stats` snapshots, not true peaks): the droplet used 743 MiB with 1221 MiB available;
Authelia 60 MiB idle and 68 MiB after 20 parallel logins; lldap 3 MiB idle and 54 MiB while hashing those logins.
Limits `authelia` 128m and `lldap` 128m (about twice the observed peak; owner, 2026-11-27).

## 7. People

| Username | Groups (all also in `sso_people`) | Links to |
|---|---|---|
| `david` | `xstockstrat`, `xstockstrat-staging`, `happybabytracker` | xstockstrat: the seeded admin row in each environment, by "Link SSO" after a password login; the Claude.ai connector signs in as `david`. happybabytracker: his existing parent row |
| `david_claude` | `webhooks-mcp` | nothing to link: the group grants the `webhooks-mcp` scope (decision 16 as amended) |
| `david_admin` | `commsgun`, `happybabytracker` | commsgun's imported admin row and happybabytracker's admin principal, each by "Link SSO" from the local admin login |
| `natalia` | `happybabytracker` | a new parent: the admin creates her and sends an invite she redeems by SSO |

The admin creates them in lldap's UI, each with a unique email (`natalia` in P6, before her invite; § 12); nothing about them goes into the repo. `david`,
`david_admin` and `david_claude` use separate browser profiles (decision 24).

## 8. Lifecycles (`sso.md` carries the steps)
- **Add a person:** create them in lldap's UI (username, display name, email, groups incl. `sso_people`); they use "Forgot
  password", enrol a first second factor, and link in each app (the app in `both` for the window where a local login is
  needed); the next deploy copies their `sub` into lldap.
- **Password reset:** self-service; the link lasts 1 h; login still needs the second factor.
- **Lost every device:** the admin deletes the registrations (`authelia storage user totp delete`, `… webauthn delete`) and
  re-enrolment happens with the admin present (once no device is registered, the emailed code alone would suffice).
- **Offboard:** remove `sso_people` and the app groups in lldap's UI (no login, no reset); in each app disable the user
  (ends sessions) and refuse that `(iss, sub)`; webhooks-mcp has no app account (decision 16 as amended), so its access ends
  within 6 min of the `sso_people` removal (§ 4.11); clear `sso-sub` and leave the Authelia identifier (4.39.28 has no
  delete; harmless, § 4.7; owner, 2026-11-27).
  S24 shows whether a removed person's refresh token fails; if not, the app-side refusal is what stops them.
  happybabytracker's disable (and an admin unlink) also deletes the parent's push subscriptions and ntfy topic; until the
  admin does it, medication reminders keep reaching the person's devices (owner, 2026-11-24).
- **Authelia DB lost:** restore from the edge backup before anyone logs in. Without a backup, the `sso-sub` attributes are
  re-applied before serving and links survive, but every account is briefly recoverable through its mailbox alone:
  re-enrol everyone with an admin present (an accepted, recorded residual).
- **lldap DB lost:** restore from the edge backup; without one, the admin recreates each person by hand (same username),
  the next deploy copies each `sub` back from Authelia, and each person resets their password. If both databases are lost
  without backups, people relink in every app (`sso.md` § 7), each app's unlink first (happybabytracker's admin:
  `admin unlink-sso`).

## 9. Notifier
Authelia emails reset links and enrolment codes through an **SMTP submission listener inside commsgun-api**: STARTTLS with a
certificate from an edge-local CA that Authelia trusts (`certificates_directory`, `tls.server_name`), on the `authelia-smtp`
network only, authenticated as commsgun app `authelia`,
`disable_startup_check: true`. Its messages expire with the reset link (1 h). commsgun-api binds each listener to one
network's fixed address (owner, 2026-11-24): enqueue and admin on `commsgun`, SMTP on `authelia-smtp`, so Authelia can
reach the SMTP port alone; Gatus (host networking) probes that address directly, with no loopback publish. Until P5 ships, the **file notifier** runs and an admin relays links and codes. commsgun down → no emails;
existing logins unaffected. Sender `auth@<domain>` (a `commsgun_senders` entry); `authelia` limits 5 a minute, 30 a day
(owner, 2026-11-23).

## 10. Phases and pass conditions (Rule 6)

| Phase | Gated on | Pass condition |
|---|---|---|
| P0 spike | — | Every S-item except S1, S5, S7, S15 and S18 (moved to P1) recorded here with observed output, under the § 11 guardrails. **Done 2026-11-27** (§ 11 P0 record) |
| P1 edge infra | P0 | Memory check (§ 6); `ci` green incl. routing cases (§ 4.3) and config validation; deploy; verify; the P1 Gatus probes (§ 4.9) green; backup + drill include `authelia-data`, `lldap-data`, `commsgun-data`; a person created in lldap's UI resets their password and logs in, and the next deploy copies their `sub` into lldap; a `sub` survives an Authelia DB wipe and redeploy (restored from lldap), and a mismatched one fails the deploy; S1, S5, S7, S15 and S18 recorded against the deployed portal |
| P2 xstockstrat-staging | 345 amended + shipped; people created in lldap (P1); before `both`, 345's design § 6 gates: the § 4.3 confirm zone, S17 (fresh `auth_time`), the web client's scopes and claims policy (§ 4.6), the seed row's password | In `both`: `david` signs in with password, links, then by SSO; with Authelia stopped, password login still works. Then `oidc`: the Claude.ai connector connects, lists tools, and still work after > 2 h idle; an unlinked SSO user is refused on web and MCP; switching to `local` without a login rehearsed. **Done 2026-11-29** (§ 11 P2 record) |
| P3 xstockstrat prod | P2 | Same checks on prod. **Deferred** (owner, 2026-11-29): no prod bring-up is planned; the confirm zone and the prod clients are already in place |
| P4 webhooks-mcp | C1/C4 amended + shipped | In `static+oauth` both kinds of client work; then `oauth`: unauthenticated `POST /mcp` → 401 with `resource_metadata`; wrong audience → 401; a token without the `webhooks-mcp` scope → 403; a person removed from `sso_people` is refused within 6 min (§ 4.11; was 5 min, amended 2026-11-30 per the owner's 2026-11-29 answer: 5 min token plus the 60 s grace). **Done 2026-11-30** (§ 11 P4 record); the static key retired (PR C #158, 2026-11-30; its SOPS value removed in #172) |
| P5 commsgun | change shipped; threat-model pass (commsgun § 13 accepted by the owner, 2026-11-27); § 4.3 login zones deployed | S16 against the real listener; the P5 Gatus probes green; a reset email arrives through the SMTP listener over STARTTLS; SSO login completes; a person outside `commsgun` refused; in `both` with Authelia stopped the local login works; disabling a user ends their session; old private name 404 **Done 2026-12-01** (§ 11 P5 record) |
| P6 happybabytracker | create `natalia` in lldap (§ 7 groups); change shipped; threat-model pass (happybabytracker § 18 accepted by the owner, 2026-11-27); § 4.3 login zones deployed | the P6 Gatus probes green; `natalia` redeems an invite by SSO and lands on her kids; `david` links his parent row; `david_admin` reaches the admin area by SSO; in `both` with Authelia stopped the local admin login works; an outsider is refused **Done 2026-12-01** (§ 11 P6 record) |

## 11. Spike items
- **S1** `resource` parameter accepted. **S2** JWT access tokens with scopes (`scp` array on v4.39.28, 345 spike (b)) and `aud`. **S3** custom scopes. **S4** group re-check on
  refresh. Already observed on v4.39.28 (xstockstrat 345 spike (d), D-98): refresh still succeeds after removal from the
  group; P0 re-checks it with lldap. Consequence for webhooks-mcp: § 4.11. **S5** pre-registered Claude.ai clients.
- **S7** regulation keys on Caddy's single overwritten XFF entry. **S8** Authelia RSS idle and under N parallel logins.
- **S10** issuer follows `Host`. **S12** compose recreates on `configs.content` change. **S15** back-channel request rate
  per VM over a day. **S16** (P5, against commsgun's real listener; P0 checks only Authelia's side against a stand-in)
  STARTTLS submission with the edge-local CA, `AUTH PLAIN`, header `From` matching envelope `MAIL FROM`, and a
  `Message-ID` from Authelia's notifier (commsgun spec 12.8).
- **S17** `prompt=login` with `max_age=1` forces re-authentication, and the new ID token carries a fresh `auth_time`,
  `email` and `preferred_username` (the openid web client, § 4.6). **S18** an edge container reaches Caddy via `host-gateway` and gets the
  public issuer. **S19** `storage user identifiers add` on an existing identifier (repeat-safe, mismatch detectable).
  **S20** the pinned image's config-validation command.
- **S21** Authelia password reset against the pinned lldap rootless release. **S22** the deploy's lldap step (groups and the
  `sso-sub` attribute) is idempotent and never touches people, memberships or passwords (amended 2026-11-27, owner: except
  the bind account it creates and owns, § 4.10); the `sub` reconcile handles all
  three cases. **S23** lldap RSS under N parallel binds. **S24** refresh fails once a person leaves `sso_people` or their
  group. **S25** regulation bans by normalised username (case and email variants share one counter).
- **S26** a container on two compose networks with per-address listener binds: the `127.0.0.1` publish of one port still
  reaches the listener bound to that network's address, and a host-network probe reaches the other (commsgun, § 9). Runs
  in P0 with a generic two-network container. Fallback if the publish misses: drop it, and point Caddy's
  `reverse_proxy` and Gatus at the fixed `commsgun` address, as the SMTP probe already does.

- **S27** (§ 4.11) Authelia's bearer authz with a PAR + `form_post` + explicit-consent public client, for a JWT and an
  opaque access token: allowed at first, refused right after a group or `sso_people` removal, allowed again after re-adding,
  refused after revocation; introspection's `active` alongside. Its Claude.ai side (can the connector complete PAR,
  `form_post` and explicit consent) was to run with S5 in P1; no longer needed, A was rejected (§ 4.11).
- **S26b** pinning a subnet on an existing compose network with the pinned Compose, non-interactively: recreated in place,
  or refused (then a new network name and a one-off removal of the old one).

(S6, S9, S11, S13 and S14 were retired: S9 and the client-credentials check with the unused clients, 2026-11-27.)

**P0 record (2026-11-27, edge droplet, Compose 5.5.1, Authelia 4.39.28, lldap v0.6.3 rootless, mailpit v1.33.1).**

| Item | Observed | Consequence |
|---|---|---|
| S20 | `validate-config` exit 0, one warning: custom scope `xstockstrat.read` outside the standard scopes | § 4.8: CI passes on exit 0 with warnings |
| S22 | groups created once, `changes: none` on the second run, people and memberships unchanged; `sso_sub` refused ("Valid characters: a-z, A-Z, 0-9, and dash") | the attribute is `sso-sub` (§ 4.7) |
| S10 | `auth.spike.test`: issuer and JWKS on the same origin, no `end_session_endpoint`; `auth2.spike.test` (same cookie domain and certificate): `400 Bad Request` | one portal name (decision 3); `Host` passed through (§ 4.2) |
| S12 | container ID and start time unchanged after a `configs.content` edit; the container still saw `probe-v1` | decision 20 and § 4.8: A |
| S26 | publish reaches the net_a-bound listener; host reaches net_b's address; a net_b-only peer reaches net_b's listener, is refused on net_a's port at net_b's address, cannot reach net_a | § 9 as designed; no fallback |
| S26b | unpinned network got `172.22.0.0/16`; pinning `172.31.252.0/28` and `up -d </dev/null` recreated it in place, exit 0, container recreated | P5 recreates `commsgun` in place (§ 5) |
| S21 + S16 (Authelia side) | reset mail from `auth@` over STARTTLS with the spike CA; new password set through lldap; login 200 | full S16 in P5 |
| S2 / S3 | access token `RS256`, `typ` `at+jwt`, `kid`; `scp` array; `aud` from `requested_audience_mode: implicit`; 3600 s; refresh token; `iss` in the authorization response; custom scope granted; `offline_access` forces the consent page | webhooks-mcp reads `scp`; S5 expects a consent step |
| S17 | ID token has `auth_time`, `email`, `preferred_username`; `prompt=login` → `require_login: true`, no code without re-authentication; after `/api/firstfactor/reauthenticate`: `max_age=0` still refused, `max_age=1` and `prompt=login` alone issue a code with a fresh `auth_time` | § 3: links send `max_age=1` |
| S4 / S24 | refresh 200 after leaving the app group; 500 (`The error is unrecognizable`) after leaving `sso_people` | § 4.11 C holds; a removed connector sees a server error, not `invalid_grant` |
| S25 | `Alice`/`ALICE`/`alice` share one counter; ban listed as `alice` for 5 min; `bans user revoke` works | `sso.md` § 4 unban as written |
| S27 | JWT access token: authz 401 always; opaque: 200, 403 at once after the group removal, 401 at once after `sso_people`, 401 after revocation, ~185 ms per check; introspection `active` stays true until revocation | § 4.11: A rejected, C |
| S19 | first add exit 0; the same pair again: exit 1 (`UNIQUE … identifier`); another UUID for the same user: exit 1 (`UNIQUE … username`), nothing overwritten; export lists every pinned `sub` | § 4.7: read the export first |
| S8 / S23 | Authelia 60 → 68 MiB, lldap 3 → 54 MiB under 20 parallel logins (6.2 s, all 200) | § 6: 128m each (owner) |
| Guardrails | `guard`: no production restart (before and after teardown); `down -v`: 0 containers, 0 volumes left; available memory 1221 → 1200 MiB | — |

**Where the spike runs (owner, 2026-11-23): the edge droplet itself.** It is production, so:
- a separate compose project (`authelia-spike`) with its own networks and volumes, ports bound to `127.0.0.1` only, test
  secrets only (never SOPS), and no change to Caddy, the cloud firewall, `compose.yml` or any running service: the public
  surface stays 80/443/3478 (Rule 2);
- `free -m` before starting (≥ 400 MiB free with the spike's limits) and `docker stats --no-stream` during it; stop at once if
  any production container restarts or Gatus alerts;
- items that need the real public name or Caddy (S1, S5 with Claude.ai, S7, S15, S18) move to P1 and run against the
  deployed `auth.public`, before any app is wired;
- `docker compose -p authelia-spike down -v` at the end, and its output recorded here.

**P1 record (2026-11-28, deployed edge, `main` after #133 `7888350` and #134 `4f7d6ef`; every check as `david`, Q13).**
No `sub`, email, address or token is recorded: "equal" means the values matched, compared by the owner.

| Check | Observed | Consequence |
|---|---|---|
| Task 0 Step 2 (memory, ports) | 1196 of 1962 MiB available with today's containers (about 400 MiB in all); 9091 and 17170 free; `python3-yaml` candidate `6.0.3-1build1` | § 6 holds (≥ 400 MiB after the two 128m limits); the package is pinned and held (#134) |
| CI and deploy | #133 and #134 merged with CI green; deploy runs #74–#79 green except #78, which failed by design (Step 9). Each logged the ensure and reconcile summaries, "the portal answers on its public name", "the portal's discovery names its public issuer exactly", and health `pass` | — |
| Verify (Step 5) | run #68 green. `backup-now` journal: `happybabytracker`, `authelia`, `lldap` and `commsgun` each `database: integrity ok`, then `restore drill OK`. External SSO step: issuer exact, JWKS 1 key, lldap from outside `000`. Only warning: the expected `xstockstrat unreachable` (#137). Gatus `authelia-public`, `authelia-discovery`, `authelia-jwks`, `lldap-private` green (owner) | backup and drill cover the three new databases (decision 17) |
| Step 6 / Q12 (first `sub`) | a portal login plus TOTP enrolment minted no `sub` (export: "no data to export"); the first OIDC authorization (`xstockstrat-staging-mcp-claude`, `resource=…/agent`) minted it; deploy #75: `copied_to_lldap: [david]`, lldap `sso-sub` equal to the export | the `sub` is minted at the first OIDC authorization; the wipe check started from there |
| Step 7 (save) | Authelia stopped, `db.sqlite3` saved (no `-wal`/`-shm` present), Authelia restarted | — |
| Step 8 (wipe, restore) | after the volume wipe, deploy #76: `added_to_authelia: [david]`, fresh export equal to the saved value; after the exact restore (`recovery.md` shape), deploy #77 had nothing to act on, export equal, `david` logged in with his existing TOTP; temporary files removed | a `sub` survives an Authelia DB wipe (§ 4.7) |
| Step 9 (mismatch) | lldap `sso-sub` set to another v4 UUID: deploy #78 failed at "Stop on a failed sub reconcile" with `mismatched: [david]`, Authelia kept serving (no digest change, Q7); saved value restored: deploy #79 green (`mismatched: []`), export and lldap both equal | a mismatched `sub` fails the deploy |
| S1 | access token `typ` `at+jwt`, `alg` `RS256`, `iss` exactly the portal, `aud` `["https://xstockstrat-staging.public.<domain>/agent"]` (`resource` honoured), scopes the four `xstockstrat.*` plus `offline_access`, 3600 s, refresh token issued | P2's resource server checks `aud` against its `/agent` URL |
| S5 | consent page shown, then the redirect to `https://claude.ai/api/mcp/auth_callback` with a code (blocked in DevTools), exchanged with `curl` | the real connector end to end is P2 |
| S7 | `POST /api/firstfactor` from outside with `X-Forwarded-For: 203.0.113.9`: Authelia logged the client's real address, never the spoofed one; a nonexistent username logs only "user not found" with the input and the address | regulation keys on Caddy's single XFF entry (EDGE-02) |
| S15 | Caddy's `public.access.log`, per minute: 600 `POST /api/oidc/token` from the staging VM's source got `400` (empty request) and the 601st got `429` from Authelia's `openid_connect_token` limiter (its response carries Authelia's CSP and Permissions-Policy plus `Via`), not from Caddy's `authelia_backchannel` zone; further bursts keep it tripped; 0 `429` in the 24 h before the test. Prod VM not tested (the VM is down) | the limiter works as Q16 sets it; re-measure the prod VM in P3 and real load in P2 |
| S15, open finding | bursts of new connections from the home LAN are reset by the home LAN router, not the edge: at 5 parallel connections about 60% of connects fail (curl exit 7 in 5–18 ms); the edge got every SYN, answered each with a SYN-ACK and sent 0 RSTs; the VM received the SYN-ACKs at TTL 50 and RSTs at TTL 63, i.e. from its first-hop gateway with the edge's address spoofed. Sequential: 20 of 20 succeed. Turning off the router's "Port Scan and DoS Protection" changed nothing; NETGEAR Armor is the next suspect (owner to test) | re-check under the real P2 logins |
| S18 | from `edge_default`, `edge_commsgun` and `edge_happybabytracker`, discovery via `host-gateway` returns issuer `https://auth.public.<domain>` exactly | P4–P6 `extra_hosts` work as designed |
| Notes | Caddy's `*.public` access log is the file `/var/log/caddy/public.access.log`, not stdout (no runbook says otherwise); `sso_sync.py`'s `unchanged` counts the `sso_people` members lldap returned that nothing was done for | — |

**P2 record (2026-11-28/29, xstockstrat staging, homelab-edge `main` after #146 `b5b108e`; plan
`docs/superpowers/plans/2026-11-28-authelia-sso-p2.md`).** No `sub`, email, address or token is recorded.

| Check | Observed | Consequence |
|---|---|---|
| Gate 1: confirm zone (Tasks 1–3) | #146: routing test RED on the test-only commit (CI run 46203750183: prod and staging confirm cases six `200`, no `429`), GREEN on `6ff70cc` (run 46203976461). Deploy #80 and verify #70 green: staging `7x POST /api/auth/login` → `400`×5, `429`×2; backup journal `integrity ok` for all four databases, then `restore drill OK`. From one stable off-tailnet IP (owner): six sequential confirm POSTs → `307`×5, `429` | The confirm POST shares the login counter. In `local` the app's middleware answers `307` to an unauthenticated confirm, not `404`. A cloud session's egress IP rotates per request (8 login POSTs, no `429`), so per-IP checks need a stable client IP |
| Pre-checks (Task 4) | Migration 060 rows `production|local`, `staging|local`; one user (the seed admin, `admin, trader`); gate 3 on the deployed config: `xstockstrat-staging-web` scopes `openid profile email`, `claims_policy: web` (`id_token: [email, preferred_username]`), staging callback; gate 4: the seed password refused, the owner's works (reset 2026-11-28); `identity/jwt.access_ttl_seconds` staging `3600` (stored key `jwt.access_ttl_seconds`), ≥ 660; the UI container on the VM read the exact issuer; the eight `oidc.*` rows set, the client secret encrypted | All gates held before `both` |
| Operator DB path | `superadmin` from `macbook-pro` refused (no `pg_hba` line: the last **db-host** run did not see the Mac). An SSH tunnel through the staging VM, as the workload role `xstockstrat_staging`, worked for every step | Restoring `superadmin` access is a follow-up (P2 plan, "Not in this plan") |
| `set-auth-mode both` (Task 5) | First run: `IndeterminateDatatype: could not determine data type of parameter $4` (an untyped `%s` inside `json_build_object`), nothing written. With `%s::text` (owner's local edit): `staging both`, `production local` | xstockstrat bug, fixed by xstockstrat #1646 (`1c87c27`, with a real-Postgres regression test). The break-glass `set-auth-mode local` had the same fault |
| `both`: SSO start, link, SSO login | `POST /api/auth/sso/start` → `303` to the portal's authorization endpoint with `client_id=xstockstrat-staging-web`. Link SSO forced a fresh portal login (S17 on the deployed portal), consent, confirm with the app password: linked. A second link: refused `already_linked_self`. Sign-out, then SSO sign-in as the seed admin | Pass. **Link SSO** stays visible while linked in `both` (by design, `canLink = mode == 'both'`) |
| `both`, Authelia stopped | About 3 min (over the 2 min target, Q11); the login page rendered and the password login worked; the three `authelia-*` Gatus probes went red, then green after the start | Pass. Have `start` ready before `stop` and time it from the first red probe |
| `oidc` (Task 6) | `set-auth-mode oidc`: protected-resource `authorization_servers` = the portal; the built-in AS metadata `404`; login page SSO only | Pass |
| Claude.ai connector | Authelia authorization and token exchange `200`; every authenticated `POST /agent` → `503` without `WWW-Authenticate` (Caddy log, `Claude-User`). The agent logged only `ValueError`; a probe inside the agent container traced it to `ResolveExternalIdentity`'s reply: `Enum Role has no name defined for value -1`. After the fix the connector listed tools and `list_strategies` returned | xstockstrat bug, fixed by xstockstrat #1644 (`82d3948`, feature 371: identity `Role` enum vs ts-proto `stringEnums`) |
| Idle > 2 h | No use for 2 h 17 min after the last call, then `list_strategies` returned with no sign-in prompt | Pass: the refresh token works after the 1 h access token expires |
| Unlinked user | `david_admin` added to `xstockstrat-staging` for the test: SSO web login refused `not linked`; a manual PKCE token (P1 Q12 flow) on `POST /agent` → `not linked 403`; group removed after | Pass |
| `local` rehearsal | `set-auth-mode local` without an app login: password form back, built-in AS metadata `200`; `set-auth-mode oidc`: `404` again, SSO only. The old DCR connector removed | Pass. Staging stays in `oidc` |
| Notes | No connection reset from the home router was reported in any step (all checks sequential) | — |

**P4 record (2026-11-30, edge, homelab-edge `main` after #156 `0b7f489`; plan
`docs/superpowers/plans/2026-11-29-authelia-sso-p4.md`).** No `sub`, email, address, token or code is recorded.
"Owner" marks a result the owner reported or signed off without the session seeing its output.

| Check | Observed | Consequence |
|---|---|---|
| Gate | webhooks-mcp #17 (`b591e48`): GHCR's tags `b591e488…` and `main` both resolve to `sha256:919c35d1…`, the pin in `versions.yml` since `c5e4adb`; deploy #81 contains it. Running in `static` until PR A | No new digest, no `versions.yml` change |
| PR A (#154) | Routing test RED on the test-only commit (run 46312480866: `webhooks MCP protected resource metadata` got `404`; its config test failed on `extra_hosts`), GREEN on `a672c1a` (run 46312859021, every job). Deployed from the branch (deploy #82, verify #72, 00:15Z), merged 01:41Z, then deploy #83 from `main` | `webhooks_mcp_auth_mode` drives the env file (C4); `extra_hosts` set; the metadata path proxied |
| Container, from inside it | `AUTH_MODE` `static+oauth`, `OAUTH_ISSUER` the portal (no trailing slash), `OAUTH_RESOURCE` the `/mcp` URL, `MCP_AUTH_KEY` present; the discovery document via `host-gateway`: `issuer_equal True`, `jwks_same_origin True` | S18 from the webhooks-mcp container itself |
| Public checks | Unauthenticated `POST /mcp` → `401` with `www-authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource/mcp"`; that route → `{resource, authorization_servers: [the portal], scopes_supported: [webhooks-mcp]}`; the root metadata path, `/mcpx` and `oauth-authorization-server` → `404` | C1 holds; Gatus' `401` probe unchanged (Assumption 5) |
| Real token (owner skipped the pinned-verifier pre-flight, Task 1 Step 2) | A `webhooks-mcp-claude` token as `david_claude` (manual PKCE): header `RS256`, `at+jwt`, a `kid`; `iss` the portal, `aud` exactly the `/mcp` URL, `scp` `[webhooks-mcp, offline_access]`, `ttl` 300, a refresh token | S2 holds on the deployed client; the 5 min lifetime is confirmed |
| `static+oauth`, the connector | Added as `david_claude`: Authelia authorization and token exchange `200`, then `Claude-User` `POST /mcp` `200`; the old static connector removed. Only Claude.ai used `MCP_AUTH_KEY` (owner). The static-key half was not exercised by the session | A real Authelia token is accepted by the app |
| Refresh | `POST /api/oidc/token` `200` about every 4 min 57 s while the connector is in use, each followed by `/mcp` `200`; no authorization or consent line after the first sign-in. The 15 min idle call of the session coincided with a reconnect, so it is not a clean idle check | Refresh works; the idle form is not isolated |
| PR B (#156) | RED run 46337463100 (`'static+oauth' != 'oauth'`), GREEN run 46337744241 on `d15c557`. Merged 01:59:54Z; deploy #84 `main` 02:00:16–02:07:35Z, green. `/mcp` answered `502` for about 3 s (02:05:46–49Z) while the container was recreated | `oauth`: no `MCP_AUTH_KEY` line; a brief outage per deploy |
| `oauth` refusals | Unauthenticated `401` with `resource_metadata` (session). Wrong audience, no `webhooks-mcp` scope and the old static key: signed off by the owner; the session saw no output. The app's refusal counts for the 30 min before the last pull: `reason=invalid` 8, `reason=missing` 19, `reason=scope` 0 | The `403` (scope) refusal is not shown in the counts; the owner's sign-off stands in for it |
| Removal from `sso_people` | `david_claude` removed about 02:46Z. A connector call at 02:49:26Z (token from 02:44:31Z) `200`; then the refresh `500` (02:49:28, 02:52:22, 02:54:25Z) and every later `Claude-User` `/mcp` `401`; the tool error was `Service Unavailable` (Claude.ai's rendering of the failed refresh). A refresh with the saved token after the removal: `500` (S24 on the edge) | Access ended with the last token, about 3½ min after the removal (within the 6 min bound: 5 min token plus the 60 s grace); no new token could be minted |
| Restore | `david_claude` re-added: the refresh `200` at 02:56:47Z with no new authorization, then `/mcp` `200`; the next call worked | A re-add recovers the old refresh token with no reconnect |
| Expiry | A fresh token, `/mcp` at +0 s `200`, +330 s `200`, +400 s `401` (token issue time not captured) | The app enforces `exp` with its 60 s grace |
| Open observation | Two `Claude-User` calls returned `200` well after the connector's last logged token should have expired plus the 60 s grace (01:41:33Z, 02:54:24Z), each followed by a refresh. The expiry test above refused an expired token, so these were probably another valid token | Unexplained; no defect shown |
| Not run | The live `503` (`issuer unavailable`, Q18) | Covered by webhooks-mcp's CI |
| After the record | PR C (#158): `webhooks_mcp_auth_key` out of the template and `init_secrets.py`, deployed in #85; its SOPS value removed in #172. webhooks-mcp #18 (`85e773e`): its design spec says 6.7 is built and running in `oauth`. The image bump #165 (`sha256:a06d19e9…`, source `85e773e`), deploy #86; on 2026-12-01 a connector call (`list_event_names`) answered normally | P4 closed: no static key anywhere; rollback needs a new key (Q16) |

**P5 record (2026-11-30/12-01, edge, homelab-edge `main` after #162 `5162c79`, #167 `8910276` and #168 `eed36db`; plan
`docs/superpowers/plans/2026-11-29-authelia-sso-p5.md`).** No `sub`, email, address, token, code or link is recorded.
"Owner" marks a result the owner reported without the session seeing its output.

| Check | Observed | Consequence |
|---|---|---|
| CI (Tasks 4–9, #162) | Each task RED on a test-only commit, then GREEN; Task 8 RED run 46366432957 (`lint`, 3 failures), GREEN run 46366669367. Task 6 test 0 with `gw_priority` removed (`979c88f`, run 46363134725): `sso` failed, the `127.0.0.1:9200` publish reset on the `authelia-smtp` endpoint; with it, green. S16 in CI: a real Authelia reset mail over STARTTLS with the edge CA, reply 250 | `gw_priority: 1` on `commsgun` is required (Assumption 6); the fallback was not needed |
| Task 10 (baseline) | Skipped: deploy #86 ran before the one-hour log baseline and the queue count. Before it, `edge_commsgun` was Docker's `172.19.0.0/16`, and nothing on the droplet used `172.16.200.0/27` | Not run; Task 11 Step 6 proves the listener directly |
| Deploy #86 (`local`) | Green. `edge_commsgun 172.16.200.0/28` (`ip_range` `/29`), `edge_authelia-smtp 172.16.200.16/28` (`/29`); commsgun-api `.10` and `.26`, commsgun-ui only on `commsgun`, Authelia on `authelia` and `authelia-smtp`; listeners enqueue `.10:9200`, admin `.10:9201`, smtp `.26:9203`; `127.0.0.1:9200` and `.10:9201` `/healthz` ok. commsgun-api started twice (05:12:53, 05:13:29Z, `restarts=0`), Authelia twice (05:12:55, 05:13:34Z): the first-deploy TLS and CA hash restarts. Enqueue route 05:10–05:15Z: 10 `200`, 2 `502`; no alert. Verify #74 green (both jobs) | A first deploy restarts each twice; later deploys only on a certificate change |
| Back-channel (S18 after the pin) | From commsgun-ui: issuer exact, `jwks_uri` the portal's `/jwks.json` | `extra_hosts` survives the network move |
| S16 on the deployed listener | Before TLS: no `AUTH` offered, `MAIL` → `530`; `openssl s_client -starttls smtp` with the edge CA and `smtp.commsgun.invalid`: `Verify return code: 0 (ok)`, TLSv1.3 | STARTTLS and the private CA hold on the edge |
| Reset email | Arrived about 05:18Z from the Q12 sender; `smtp session` `starttls` then `authenticated`, app `authelia`, `queued 1`, `refused 0`, `defects 0`, `last_reply 250`; no Authelia notifier error; shown as Sent under `authelia` (owner) | Authelia mails through commsgun (§ 9) |
| Probe traffic | Gatus `commsgun-smtp` logs `starttls` each minute and a `no_auth` line about 57–60 s later (it never sends `QUIT`; the session ends at the idle timeout) | Harmless; each probe holds one connection for about a minute |
| Dashboard and login zone | Owner, off the tailnet: `POST /login` ×6 → `400`×5, `429`; the next burst in the same minute all `429`. Overview rendered; no Link form in `local` (owner) | The login zone holds on the public name |
| Old private name | From the Mac on the tailnet: no address, then `404` | EDGE-07 undone cleanly |
| CLI | `commsgun-admin admin enable nosuchuser` → `no such user`, exit 1 | The no-network CLI service works |
| `both` (#167, deploy #87) | Unauthenticated link POST → `303 …/login?next=%2Fauth%2Flink`; link → `linked` (S17 on commsgun); a second link → `already_linked` (API `409`); SSO login as `admin`; login page shows both forms | Pass |
| Outsider | `david` was in `commsgun`: Authelia issued a code, the dashboard refused `not_linked` (API `403`). After his removal: Authelia `access_denied`, UI reason `token` | The group policy and the dashboard's link check each hold |
| Authelia stopped (`both`) | About 2 min: the password login worked, SSO → `?sso=unavailable` (`sso start failed` ×2); the `authelia-*` probes went red then green; no ntfy alert | Pass |
| `oidc` (#168, deploy #89) | Deploy #88 failed at `pgbackrest_repo` "PGDG apt key" (TLS handshake timeout to the PGDG key host), unrelated; #89 green. Only SSO offered; password POSTs → "Password sign-in is turned off" (API `sessions_local` `403`); the password session kept open from `both` → `/login` at its next request (API `session` `401`) | Pass |
| Disable and enable | `admin disable admin` exit 0: the open SSO session → `/login` (`401`), SSO refused `not_linked` (`403`); `admin enable admin`: SSO login lands in the app (owner) | Revocation per user works (Q15) |
| Verify after `oidc` | Verify #75 on `eed36db`: `external` green (the public dashboard, its login limit, the old private name not public); `tailnet` green after the owner's approval; the run completed green | The tailnet 404 for the old name is proven by verify and by hand (above) |
| Logs | Every `admin api call failed` line in the window maps to a deliberate refusal above (`409`, `403`, `401`); no 5xx, no `defects` | commsgun-ui logs expected refusals at `error`; read them against the steps, not as a zero count |
| Follow-ups | commsgun: the Link form shows to password sessions after linking (cosmetic); Q17 diagnostics issue (owner). Edge: Q16 `ADMIN_PASSWORD` retirement PR; the PGDG key is fetched on every deploy, unpinned | Not P5 blockers |
| Notes | No connection reset from the home router was reported in any step | — |

**P6 record (2026-12-01, edge, homelab-edge `main` after #163 `356fc61`, #173 `c523b18`, #174 `ce39350` and #175 `73e13f7`; plan
`docs/superpowers/plans/2026-11-29-authelia-sso-p6.md`).** No `sub`, email, address, token, code or link is recorded.
"Owner" marks a result the owner reported without the session seeing its output.

| Check | Observed | Consequence |
|---|---|---|
| Gates | SSO shipped in happybabytracker #33, image `ce4edff` deployed since deploy #75 (in `local`); the runbook change (#135) merged before that bump (#143); threat model § 18 accepted 2026-11-27 | Met before any edge change |
| CI (#163, #173) | Each task RED on a test-only commit, then GREEN. #163: `secrets` failed only on the missing seal key. #173 Task 2: every new happybaby routing case failed, 178 others passed; GREEN after one test fix (a 502 reaches stderr through `http.log.error.public_zone`, not `http.handlers.reverse_proxy`). Task 3: `lint` failed at the Gatus test; GREEN with the pinned images started on the rendered env in `local`, `oidc` and `both` (`/healthz`, `/healthz/api` 200; 15 tests, 101 s) | The `${1}` log regexp works on the pinned Caddy (Assumption 4); `multi_regexp` not needed. The image-start test was never seen RED in CI (the job stopped earlier) |
| Seal key | `init-secrets` `fill_missing` on `main` (`a64195e`); the value is 48 characters (owner) | — |
| Deploy #90 (`both`, #173) | Green. Both images on the pins, the UI healthy, no start-up refusal; import warning present; `api.env` `AUTH_MODE='both'`; `ui.env` holds exactly `INTERNAL_API_TOKEN`, `API_BASE_URL`, `ORIGIN`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `SESSION_SEAL_KEY`; the deployed client as § 4.6. From inside the UI container: issuer and `jwks_uri` origin exact. Verify #76 green | `extra_hosts` and the relying-party env as designed |
| Public name and zones | From one off-tailnet IP: `/healthz`, `/healthz/api`, `/login` 200; one POST to each of the six password routes → `400 404 400 200 200 429` | One counter over the six routes |
| Redaction | A canary `/invite/…` request logged as `"uri":"/invite/"`; canary count 0 in `public.access.log` and in Caddy's compose log | Token paths never reach the logs (§ 4.3) |
| Old private name | From the tailnet with `--resolve` to the edge: `404`; Gatus has only the `-public` probes, green | EDGE-07 undone cleanly |
| Admin | The SOPS admin username and password still worked (no `reset-password` since the import) | — |
| `natalia` | Created in lldap (groups `sso_people`, `happybabytracker`); her reset email arrived through commsgun's SMTP listener; she enrolled with the admin present. The admin created her parent; she redeemed the invite **by SSO** in `both` (consent: `openid`, `profile`); after `david`'s guardian grant she lands on Dana | Pass: redeems by SSO and lands on her kid. The grant came after the redemption, not before (Q12) |
| Links | `david` → parent `davcs86` and `david_admin` → admin `davcs86_admin`, each after a forced re-authentication; then SSO lands on Dana and on Parents. Link SSO afterwards shows "linked", no form. A first attempt from a mixed browser profile offered `david_admin` → parent `davcs86`: Confirm refused, "already linked" (UI `already_linked`) | The cross-table uniqueness holds (hbt spec 5.5); one browser profile per account matters (decision 24) |
| Unlinked refusal | `natalia` redeemed before the planned check, so `david_claude` was added to the group for the test: Authelia issued a code, the app refused (UI `not_linked`); then removed | Outsider in the group refused |
| Authelia stopped (`both`) | 08:54:52–08:57:28Z (2 min 36 s, over the 2 min target): the admin password login landed on Parents; SSO built its redirect from the cached discovery and the portal answered `502`; only the `authelia-*` probes alerted (owner). After `start`, health `200` at 08:57:57Z, "Startup complete" at 08:57:29Z | Pass. The app's own "unavailable" page shows only before its first discovery; with a warm cache the browser meets the portal's 502 |
| Push | `david` re-enabled push on the new origin and deleted the old device (owner) | Origin move done for the one existing parent device |
| Deploy #91 | Sub reconcile `copied_to_lldap: [natalia]`, `mismatched: []`; health `pass`. Dispatched from `claude/sso-p6-docs` (`61f08fb`), the same tree #174 merged a minute later | Future deploys run from `main` |
| `oidc` (#175, deploy #92) | Deploy #92 on `main` green, reconcile `mismatched: []`, health `pass`; the post-switch checks (only SSO offered, `david_claude` outside the group refused, the three accounts sign in by SSO) passed (owner) | Steady state `oidc` |
| Follow-ups | `sso-stack-test.py`'s 120 s start bound failed once on #174 (148 s; 67–71 s on the 11 runs before) and needed a manual re-run; `README.md` still lists commsgun under `*.private` (P5 drift); verify not yet run after `oidc`; the app-repo smoke test of real images with SSO (Q16c) and the app-spec drift (Q20b) left to the owner | Not P6 blockers |
| Notes | No connection reset from the home router was reported in any step | — |

## 12. Open

- None. `natalia` was created in lldap in P6 (2026-12-01). The program closed on 2026-12-01; P3 stays deferred until the
  owner plans a prod bring-up, and runs then against § 10's P3 row. Anything after the close is ordinary work in
  `sso.md` and each app's runbook.

## 13. Handoff: work per repo

| Repo | Work | Must honour |
|---|---|---|
| homelab-edge | P0 spike; P1 (§ 4, § 6); per-app edge wiring (§ 5); `sso.md`, `recovery.md`, `alerts.md`, `onboard-service.md`, `secrets/README.md`, `versions.md`; `commsgun.md` and `happybabytracker.md` change **before the bump PR that brings each app's first SSO-capable image is merged**: that image imports the env admin on first start, so SOPS rotation of the admin password stops working and moves to `admin reset-password`, commsgun's session-secret rotation (`commsgun.md`) no longer signs everyone out, and rotating happybabytracker's `INTERNAL_API_TOKEN` no longer ends admin sessions (`happybabytracker.md` § 4 step 3; the admin fingerprint is gone) | Rules 1–8, EDGE-01…14 |
| xstockstrat | Amend 345 per § 5, re-run `/sdd-review`, then `/sdd-execute` | 345 `design.md`, `debate.md` (D-6, D-73, D-74, D-96, D-97), `merge-order.md` |
| webhooks-mcp | § 5 row; spec § 6 amendment | `docs/contracts.md` C1, C4, C8; WM-08 |
| commsgun | § 3 contract, § 5 row (incl. the SMTP listener) | K1–K7, U1–U4, CG-01…09 |
| happybabytracker | § 3 contract, § 5 row | spec §5.1, §5.4, §13, §15; its `CLAUDE.md` Rule 1 |

## 14. Sources
[Authelia elevated session](https://www.authelia.com/configuration/identity-validation/elevated-session/) ·
[lldap integration](https://www.authelia.com/integration/ldap/lldap/) ·
[SMTP notifier](https://www.authelia.com/configuration/notifications/smtp/) ·
[OIDC clients](https://www.authelia.com/configuration/identity-providers/openid-connect/clients/) ·
[OIDC provider](https://www.authelia.com/configuration/identity-providers/openid-connect/provider/) ·
[`storage` CLI](https://www.authelia.com/reference/cli/authelia/authelia_storage/) ·
[NTP](https://www.authelia.com/configuration/miscellaneous/ntp/) ·
[regulation](https://www.authelia.com/configuration/security/regulation/) ·
[passwords guide](https://www.authelia.com/reference/guides/passwords) ·
[lldap#750](https://github.com/lldap/lldap/issues/750) ·
[lldap Docker Hub](https://hub.docker.com/r/nitnelave/lldap) ·
[Anthropic connector callbacks](https://support.anthropic.com/en/articles/11503834-building-custom-connectors-via-remote-mcp-servers)
