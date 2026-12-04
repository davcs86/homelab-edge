# Authelia SSO P6 (happybabytracker) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: planning only. The 21 questions below carry working decisions:** each recommendation was adopted on 2026-11-29 on
the owner's instruction to write the plans with their recommendations and merge them. The owner may still overturn any of
them; a task that depends on a decision names its question. What only the owner can supply (Q12, Q13, Q15, Q17) stays an
owner step in Task 0, never a decided value (`CLAUDE.md` Rule 1).

**Goal:** Move happybabytracker from the tailnet-only `happybaby.private.<domain>` to the internet name
`happybaby.public.<domain>`, wire its UI as an OIDC relying party of the P1 portal, take it from `AUTH_MODE` `local`
through `both` to `oidc`, and meet the § 10 P6 pass condition with each check's output in hand.

**Architecture:** Two code PRs in homelab-edge, as P1 did with #133 and #134. CI (`secrets-keys-test.py`) fails a PR that
reads a SOPS key the file lacks, so the new secret lands first:
- **PR A:** `init_secrets.py` learns `happybabytracker_session_seal_key`. Then the owner runs **init-secrets** `fill_missing` on `main`.
- **PR B:** the rest of the edge change:
  - Caddy: the public handle, the login zones on the six password routes, and redaction of the token paths;
  - EDGE-07 undone: the private name leaves its four places;
  - `ORIGIN`/`PUBLIC_ORIGIN`/`VAPID_SUBJECT` follow the public name;
  - API env `AUTH_MODE`; UI env `OIDC_*` and `SESSION_SEAL_KEY`;
  - `extra_hosts` on the UI;
  - the Gatus probes and a `verify.yml` case.

The rest is operational. The owner drives the deploys, the lldap and app steps, and the browser checks. Each mode switch
is a one-line inventory PR plus a deploy (Q2).

The app side has shipped: no happybabytracker code change is needed for P6. The one optional exception is a smoke test
against the real images (Q16).

**Tech Stack:** Caddy 2.11.9 + caddy-ratelimit (`Caddyfile.j2`), bash routing test (`scripts/caddy-routing-test.sh`),
Python unittest (`scripts/*-test.py`), GitHub Actions (`ci`, `init-secrets`, `deploy`, `verify`), Authelia 4.39.28,
lldap v0.6.3, happybabytracker `ce4edff` (Go API, SvelteKit UI with `openid-client`).

**Spec:** `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md`:
- § 1 decisions 7, 15 and 24 (`:18`, `:26`, `:35`);
- § 3, the app auth contract. Callback state `:73-79`, signing keys `:80-83`, linking with `prompt=login` + `max_age=1` and invites redeemable by SSO `:84-90`;
- § 4.2 `:121-125` (`extra_hosts`); § 4.3 `:128-142` (zones, redaction, the six routes at `:140-141`);
- § 4.6 `:162` (client `happybabytracker`, `client_secret_basic` + PKCE); § 4.7 `:189` (`SESSION_SEAL_KEY`); § 4.9 `:209` (P6 probes);
- § 5, the happybabytracker row (`:253`); § 7 (`:264-274`); § 8 (`:283-289`);
- § 10, the P6 row (`:318`); § 11, the P1 record (S15 `:398`, S18 `:399`, Notes `:400`); § 12 (`:404-405`); § 13 (`:411`, `:415`).

Also:
- `docs/runbooks/sso.md` § 3 (`:52-62`), § 4 (`:74`), § 5 (`:89-91`), § 8 (`:146`), § 9.2 (`:177-186`), § 9.8 (`:260`), § 9.9;
- `docs/runbooks/happybabytracker.md` § 4 (`:139-169`), § 8 (`:221-232`), § 9 (`:234-248`);
- `docs/context-constitution.md` EDGE-02, EDGE-07, EDGE-08, EDGE-11, EDGE-12 (`:19`, `:29`, `:30`, `:33`, `:39`).

On happybabytracker `main` at `ce4edff`:
- the spec `docs/superpowers/specs/2026-11-20-happybabytracker-design.md`, cited as "hbt spec" below:
  - § 5.1 (`:162-177`), § 5.3 (`:197-213`), § 5.4 (`:215-226`), § 5.5 (`:228-463`);
  - § 13.1–13.2 (`:775-846`), § 15 (`:888-972`), § 18 (`:1008-1036`);
- its `CLAUDE.md` Rule 1 (`:53-56`);
- the code cited in each task.

## Gate status (verified 2026-11-29, this session)

| § 10 P6 gate | Status | Evidence |
|---|---|---|
| Change shipped | **Met.** SSO is plan 8, happybabytracker #33 (`b22ed6a`), hardened by #34 and #35. Its image is pinned at commit `ce4edff` (homelab-edge #143, `5bc4f54`, merged 2026-11-28) and is deployed: deploy runs #75–#81 (2026-11-28/29) all ran on commits that contain `5bc4f54`. It runs in `local`, because `api.env` sets no `AUTH_MODE` (`roles/stack/tasks/main.yml:264-278`) and unset means `local` (hbt `api/internal/config/config.go:89-97`) | `inventories/prod/group_vars/all/versions.yml:21-22`; `docs/versions.md:20-21`; `git merge-base --is-ancestor 5bc4f54 ae1a15b` |
| § 13: `happybabytracker.md` changed before that bump merged | **Met.** #135 (`5460723`, 2026-11-27 14:14 PST) merged before #143 (`28eaf83`, 2026-11-28 08:22 PST). It covers the admin import, `reset-password` and the `INTERNAL_API_TOKEN` rotation that no longer ends admin sessions | `docs/runbooks/happybabytracker.md:139-169` |
| Threat-model pass | **Met.** hbt spec § 18 was accepted by the owner on 2026-11-27 (happybabytracker `1e3661b`) | hbt spec `:1008-1036` |
| § 4.3 login zones deployed | **Not met.** PR B adds them, and they deploy in the same run that makes the name public (Q3) | `Caddyfile.j2:152-171` covers xstockstrat only |
| `natalia` created in lldap | **Deferred (owner, 2026-11-29):** she is created after the cutover; § Deferred | spec § 12 (`:404-405`) |

## Global Constraints

- `CLAUDE.md` binds every task: list your assumptions; make the minimum change; touch only what the task needs; comments state constraints only, in ≤ 2 lines.
  - **Rule 1:** no value the owner has not stated. Every open point is a numbered question below.
  - **Rule 2:** the public surface stays 80/tcp, 443/tcp and 3478/udp. P6 adds a host under the existing `*.public` wildcard (A record `README.md:123`, certificate `Caddyfile.j2:321-322`), not a port.
  - **Rule 3:** no secret in the repo, a log, a PR or a commit message. The new secret and the client secret enter only through SOPS and `edge_secrets.*`, and the env tasks run under `no_log`. A `sub`, email, IP, token, invite link, code or secret never goes into a PR, commit or record: record "equal", "refused" or a code name, never a value.
  - **Rule 4:** no pin changes in P6. The app is already pinned at `ce4edff`.
  - **Rule 6:** success is the check's output from this session, pasted into the PR that a task names.
  - **Rule 8:** the service moves from `*.private` to `*.public` and keeps its label `happybaby`. `scripts/portal-zones-test.py` must stay green.
- Edge seams:
  - **EDGE-01:** no edit to `versions.yml`.
  - **EDGE-02:** no `trusted_proxies`, and no `header_up X-Forwarded-*` on the new handle. The UI keys its login limiter on the last XFF entry (`XFF_DEPTH`, hbt spec 13.2 `:833`), as commsgun-ui does. With no trust, Caddy's single overwritten entry is the client's.
  - **EDGE-03:** the CLI runs only as `docker compose -f /opt/edge/compose.yml run --rm -T happybabytracker-api admin …`.
  - **EDGE-04:** the new variables go into the existing `env_file`s, so no handler is needed.
  - **EDGE-05:** the ports stay `127.0.0.1:9212:9212` and 9210 unpublished.
  - **EDGE-07:** undone in all four places, and only those (Task 3).
  - **EDGE-08:** new secret reads are literal `edge_secrets.<name>`.
  - **EDGE-11:** `ORIGIN`, `PUBLIC_ORIGIN`, `VAPID_SUBJECT` and the `extra_hosts` name follow one hostname variable. The new asserts mirror the UI's start-up refusals (hbt spec 13.2 `:834-842`).
  - **EDGE-12:** the zones are named `happybabytracker_general`, `happybabytracker_login` and `happybabytracker_login_hourly`.
- Cross-repo contracts. These are stated in the happybabytracker docs and checked against the edge config:
  - issuer `https://auth.public.natanddavehouse.com`, byte-equal to discovery, no trailing slash, no `/.well-known/` (hbt spec 13.2 `:840-842`);
  - client `happybabytracker`, redirect `${ORIGIN}/auth/callback` (`main.yml:151`; hbt spec 5.5 `:323`);
  - `OIDC_AUTO_PROVISION` is never rendered, and is refused even when empty (hbt spec 13.2 `:830`, `:836-839`);
  - `SESSION_SEAL_KEY` has at least 32 characters and is required with `OIDC_ISSUER` (`:829`);
  - a present-but-empty variable counts as set (`:836-838`), so nothing is rendered empty;
  - `AUTH_MODE` takes exactly `local`, `oidc` or `both` (`config.go:89-97`);
  - the app's `CLAUDE.md` Rule 1: ports, env names, health paths, `/data`, uid 10001 and the read-only root stay unchanged.
- Domain: `natanddavehouse.com` (`main.yml:3`).
- **The home LAN router** (spec P1 record S15 `:398`) resets bursts of new connections from the home LAN. Run every owner check sequentially. Record any curl `exit 7`, or a browser reset during the SSO redirects, with its step.
- **The cloud sessions' egress IP rotates.** The owner runs the per-IP rate-limit checks (Task 5 Step 4) from one stable IP, in a minute with no other use of the site from that IP.
- **CI is the only Docker runner in a cloud session.** TDD RED/GREEN runs through the PR's CI. Push the test-only commit and **wait for its `ci` run to finish** before pushing the fix: `ci.yml` cancels in-progress runs on the same ref.
- **Browser profiles (decision 24, `sso.md` § 2.6):** one per account: `david`, `david_admin`, `natalia`, and `david_claude` for the outsider check (Q14). The portal cookie covers `public.<domain>`, so one profile would land you in the app as the wrong account.
- Commits end with the session's attribution trailers.
- **Overlap with P5 (commsgun).** P5 and P6 edit the same three places: the `_names` line (`roles/tailscale/tasks/main.yml:84-86`), the `*.public` handle region after `@authelia` (`Caddyfile.j2:340-378`), and the routing test's loopback aliases (this plan claims `127.0.0.11`–`.16`). Whichever PR lands second rebases onto the first and re-checks all three: `_names` keeps the other app's change, the two handles both precede the `edge_sites` loop, and `grep -n 'interface 127' scripts/caddy-routing-test.sh` shows no alias used by both.

## Assumptions (each with its basis; the owner may overturn any)

1. **No app code change is needed.** Everything § 5 lists for the app repo is in `ce4edff`:
   - the admin principal and the import (`68c688b`); the CLI (`90d390d`);
   - `AUTH_MODE` and `GET /v1/auth` (`5c679c6`); SSO session and invite redemption (`77b00b5`); re-auth and linking (`aa06683`); admin unlink of a parent with the purge (`63c7266`);
   - the relying party with the conformance cases (`c2da058`, `4a521a6`); SSO login, the invite, the link and the confirmation in the UI (`f911dde`, `fd87235`, `469cf57`).

   Basis: happybabytracker `git log` `ce4edff..d50a237`.
2. **The Authelia side was done in P1.** The client `happybabytracker` is registered as a `web` client: `client_secret_basic`, PKCE, `openid profile email`, claims policy `web` (ID token `email`, `preferred_username`), group `happybabytracker`, redirect `https://happybaby.public.<domain>/auth/callback`. Its secret pair is in SOPS. Basis: `main.yml:142,151-152`; `scripts/init_secrets.py:91-92`; `scripts/authelia-config-test.py:159`; `secrets/README.md:22`. Task 5 Step 2 checks the deployed copy.
3. **The UI container reaches the issuer through `host-gateway`.** S18 showed discovery returning the exact issuer from the network `edge_happybabytracker` (spec `:399`). The `happybabytracker` network is a plain bridge (`compose.yml.j2:199`). Task 5 Step 3 re-proves it from inside the real UI container.
4. **Caddy's `regexp` log filter expands `${1}`.** One pattern then removes the query and the token segment in a single filter: `^(/(?:invite|reset)/)[^?]*|\?.*` becomes `${1}`, so `/invite/<token>?x` logs as `/invite/`. A log field takes one filter (`Caddyfile.j2:23`, `:333`). This is unverified: Task 2's RED/GREEN run on the pinned Caddy proves or refutes it. If it is refuted, the fallback is Caddy's `multi_regexp` filter, and the owner is told before the change goes further (Q7).
5. **The private-zone log keeps token paths today.** The owner accepted that (`happybabytracker.md:242-245`). Spec § 4.3's "redacted, as the `*.private` logger does" (`:132-133`) is therefore doc drift: the private logger drops query, `Referer` and `Location` but keeps the path. Task 4 corrects the sentence. The private log's existing token lines age out on its own schedule (`roll_keep_for` 720 h, `Caddyfile.j2:403-407`).
6. **Unauthenticated requests behave as the code says**, not as P2's app did:
   - A POST to `/account/link-sso` or `/admin/account/link-sso` without a session answers **303** to `/login?next=…`. These paths are not public (`hooks.server.ts:20-27,61-63`), so the answer is not 404 or 307.
   - A request whose origin is not `ORIGIN` answers **400 `Bad origin`**, except the health paths (`hooks.server.ts:37-41`).
   - `GET /auth/callback` answers **200** even when the flow fails (`routes/auth/callback/+page.server.ts:18`). A 200 on the callback in Caddy's log proves nothing.
   - A form POST from curl without a matching `Origin` gets SvelteKit's 403. Caddy's zone still counts it, so the rate-limit checks hold.
7. **The link behaves as follows** (from code; P2's xstockstrat equivalents differ):
   - it forces re-authentication: `prompt=login` + `max_age=1` (`relying-party.ts:117-120`), and `auth_time` must be no earlier than the flow's start minus 30 s (`:155-161`);
   - it starts only after a local re-auth, and only in `both`. Otherwise it answers 403 `mode_refused` with "Linking is turned off" (`lib/server/oidc/link.ts:43-62`; hbt spec table `:290`). The page shows no form outside `both` (`SsoSection.svelte:7-14`);
   - re-auth must be within 5 minutes of the confirmation, else `reauth_required` (API `constants.go:43`);
   - a second link of an IdP account that is already linked anywhere, or of a principal that already holds an OIDC identity for that issuer, answers 409 `already_linked`. The UI shows "That single sign-on account is already linked to an account" (`routes/auth/confirm/+page.server.ts:14,61-64`; hbt spec `:383-384`).
   - Only `POST /auth/confirm` authorizes. It is a same-origin POST, outside the login zones (spec § 4.3 lists six routes; hbt spec § 18 `:1018` gives it the per-IP zone only).
8. **The invite is redeemable by SSO in `oidc` and in `both`, by password only in `local`/`both`.** Reset links work only in `local`/`both`. The mode check runs before the token lookup, so a refused redemption leaves the token usable. A guardian can grant a kid to a parent who is invited but has not redeemed yet: the grant checks only `disabled = 0` (`api/internal/store/access.go:50`). Basis: hbt spec `:284-296`.
9. **Failures are diagnosable as follows:**
   - **UI:** logs one JSON line `{"msg":"sso refused","code":…}` per refusal (`lib/server/oidc/log.ts:17-19`). The codes are `discovery`, `idp_error`, `state`, `exchange`, `id_token`, `auth_time`, `not_linked`, `mode_refused`, `already_linked`, `reauth_required`, `binding`, `not_found`, `oidc_not_configured`. `discovery` swallows its cause (`relying-party.ts:76-80,99-104`; `start.ts:59-62`). An API failure other than `not_linked`/`mode_refused` at the callback logs nothing in the UI (`callback/+page.server.ts:47,99-100`).
   - **API:** logs route and status only (`api/internal/httpapi/middleware.go:83-84`).
   - **So the diagnosis path is:**
     - the UI code;
     - the API route/status;
     - Authelia's log for `exchange` (it names `invalid_client`, `invalid_grant` and the like);
     - for `discovery`, a `docker exec` probe inside the UI container, which has `node` (its compose healthcheck uses it, `compose.yml.j2:151-152`);
     - Caddy's `public.access.log` with `jq` by host, uri, status and User-Agent.

   Task 6 has the commands.
10. **Gatus probes on `/healthz` and `/healthz/api` do not touch the issuer.** The relying party never contacts it at start (hbt spec 13.2 `:835`). Stopping Authelia therefore turns only the three `authelia-*` probes red (`gatus-config.yaml.j2:78-105`).
11. **The JWKS `TODO(verify)` in `sso.md:260` is resolved for this app by its own spec.** oauth4webapi's cache refetches once it is 300 s old and fails closed (hbt spec `:304-310`). So a rotated key is picked up within 300 s, and no token signed by an unknown `kid` is accepted on a key set older than that. Task 4 records it at `sso.md:260` for happybabytracker only.

## Owner answers (2026-11-29)

| # | Answer |
|---|---|
| 3, 18 | **Yes:** `both` is a transition. Password login is public, behind the zones, only for the `both` window; the end state is `oidc` |
| 12, 13 | **Deferred:** `natalia` exists nowhere yet. The owner creates her in lldap after the cutover. Her lldap entry, parent row, invite-by-SSO redemption and the unlinked-outsider check move to § Deferred, and P6 closes without them |
| 15 | **Yes:** the admin's local password is still the SOPS value |
| 17 | **One** existing parent re-enables push on the new origin |

Every other decision below stays as adopted.

## Owner questions and working decisions

| # | Question | Decision (recommended, adopted 2026-11-29; owner may still overturn) | Basis |
|---|---|---|---|
| 1 | Run P6 now, before P3 (xstockstrat prod), P4 (webhooks-mcp) and P5 (commsgun)? | **Yes.** No P6 gate names P5 or another phase. Until P5, `natalia`'s reset link and enrolment code come from the file notifier, relayed by the admin | Spec § 10 `:318`; § 9 (`:304`); `sso.md` § 3, § 9.2 |
| 2 | How is `AUTH_MODE` switched? | **An inventory variable** `happybabytracker_auth_mode` (`local`/`oidc`/`both`) in `main.yml`, always rendered as `AUTH_MODE='<value>'` in `api.env`, with an assert on the three values. Each switch is a one-line PR, CI, merge and **deploy** (`tailnet`). Break-glass is the same path, with no hand edits on the droplet | Rule 5; spec § 3 "Switching mode without a login" (`:94-95`); hbt spec 5.5 `:280` and § 18 residual 6 (`:1035-1036`); EDGE-04 |
| 3 | One deploy that both makes the name public and sets `both`, or `local` on the public name first? | **One deploy, straight into `both`.** The login zones ship in that deploy, so the spec gate (zones before the first `both`) holds. `local` on a public name exposes the same password routes and gives nothing to test | Spec § 4.3 `:136-137`; § 10 `:318` |
| 4 | Caddy shape: a dedicated handle, or a new `edge_sites` kind? | **A dedicated `@happybabytracker` host handle** in `*.{{ public_zone }}`, after `@authelia` and before the `edge_sites` loop (as § 4.1 places the portal). It holds its own `rate_limit` zones, `import deny_staging_vm` and the `authelia_session` strip. No new kind and no shared snippet: P5 can extract one for commsgun if the two match | `CLAUDE.md` How to Act 2; `Caddyfile.j2:340-378`; `edge_sites` kinds are xstockstrat- and MCP-shaped (`:266-319`) |
| 5 | Hostname variable? | **`happybabytracker_ui_public_hostname: "happybaby.{{ public_zone }}"`** replaces `happybabytracker_ui_private_hostname` everywhere. The Authelia client's `redirect_uri` (`main.yml:151`) uses it instead of the literal, which renders the same value (`authelia-config-test.py:159` pins it) | Rule 8; spec § 5 `:253`; EDGE-11 |
| 6 | A body cap on the six password routes? | **No.** The UI has no cap today (`Caddyfile.j2:421-425`), and an unmeasured cap risks a 413 on a real form | P2 Q2 (`2026-11-28-authelia-sso-p2.md:75`) |
| 7 | Token-path redaction: where and how? | **In both loggers that see `*.public` paths:** the `public_zone` file log (`Caddyfile.j2:326-338`) and the stderr `redacted_requests` (`:20-29`), which carries `http.handlers.reverse_proxy` and the zone error loggers. One regexp, `^(/(?:invite|reset)/)[^?]*|\?.*` → `${1}`, for every host in the zone (per-host loggers match exact names only, `:325`). If Assumption 4 fails, use `multi_regexp`. The spec sentence is corrected (Assumption 5) | Spec § 4.3 `:132-133`; hbt spec § 18 `:1015`; `happybabytracker.md:242-248` |
| 8 | Seal key: SOPS name and shape? | **`happybabytracker_session_seal_key`**, generated `token_urlsafe(36)` (48 characters) like its siblings. Deploy asserts: present, ≥ 32, no quote, backslash or line break. Rotating it fails only SSO attempts in flight | Spec § 4.7 `:189`; hbt spec § 15 `:929`; `init_secrets.py:80-83` |
| 9 | Render `OIDC_SCOPES`? | **No.** The app default is `openid profile`, and it reads no email. The client stays registered with `openid profile email`. Never rendered empty (that is refused) | hbt spec 5.5 `:298-300`, 13.2 `:828,838` |
| 10 | Gatus probe names and shape? | **`happybabytracker-ui-public`** (`/healthz`, keeping the certificate condition) and **`happybabytracker-api-public`** (`/healthz/api`), both group `public` with `<<: *public` as `authelia-public`. Both `-private` probes are removed (EDGE-07). EDGE-10 does not apply: these are not `external-endpoints` | Spec § 4.9 `:209`; `gatus-config.yaml.j2:23,78-85,155-172` |
| 11 | A `verify.yml` case? | **Yes, a minimal one:** a target `happybaby=happybaby.public.$d`; `/healthz` and `/healthz/api` answer 200 from the runner; `/login` answers 200 | Spec § 4.9 (P1 added verify cases for its new hosts, `:207`); `verify.yml:25-37` |
| 12 | `natalia`'s **app** account: username, display name, kids and role? | **Owner supplies the username, display name and kids (Task 0 Step 1).** Decided role: **`guardian`** on each shared kid, granted by `david` (a guardian) after the admin creates her and **before** she redeems, so she lands on her kids. Nothing about her goes into the repo | Spec § 7 `:271`; hbt spec § 5.2 `:181-195`; `access.go:50` |
| 13 | `natalia`'s **lldap** entry and her first credentials? | **Username `natalia`**, her own unique email, groups `sso_people` and `happybabytracker`. The admin is **present** while she presses "Forgot password" and enrols TOTP or a passkey. The link and code come from the file notifier (relayed by the admin over a trusted channel) or, if P5 is deployed first, by email. Either way, the admin being present closes the "emailed codes alone" residual | Spec § 7 `:271,273`, § 4.10 `:227-228`; `sso.md` § 3, § 9.2 |
| 14 | Which "outsider" checks? | **Two, with no group change:** (a) **`david_claude`** (holds only `webhooks-mcp`): refused. Either outcome passes: Authelia refuses at the portal without redirecting back (no app session, no UI log line), or it redirects with `error` and the app shows "Single sign-on did not complete" (UI code `idp_error`); (b) **`natalia` before her redemption** (in the group, not linked): **Sign in with SSO** gives `not_linked` | Spec § 7 `:269`, § 4.11 `:233-234`; `callback/+page.server.ts:97-101`; `relying-party.ts:131` |
| 15 | Is the admin's local password still the SOPS value (no `reset-password` since the import)? | **Owner confirms (Task 0 Step 2).** It is needed for the Link SSO re-auth and for the Authelia-stopped login. If it is unknown, run `admin reset-password` first (`happybabytracker.md` § 4 `:146-159`) | hbt spec 5.5 `:255-261`; `cmd/happybabytracker-api/admin.go:25` |
| 16 | Real-dependency coverage. Today the UI e2e runs against a **stub API** and a **stub issuer** (`ui/e2e/stub-api.ts`, `ui/e2e/stub-issuer.ts`), and the app's `CLAUDE.md` says the UI tests "stay green on a broken contract" (`:22-23`). `scripts/smoke.sh` runs the real images without OIDC. Does its CI cover OIDC against a real issuer? | **It does not.** (a) **Mandatory:** the owner checks in Tasks 5–7 run the real callback, the invite by SSO and the admin link against the deployed portal. (b) **Edge CI (recommended, PR B):** the env test starts the pinned UI and API images with the rendered `ui.env`/`api.env` (fake secrets, `AUTH_MODE` each of the three) and expects `/healthz` 200, which catches every start-up refusal of 13.2 before a deploy. (c) **Not in P6 (owner may ask for it), in the app repo:** extend `smoke.sh` to run the real API + UI against the stub issuer for SSO login, invite by SSO and link. That is the class of bug P2 found only on real systems | P2 lessons (`IndeterminateDatatype`, the `Role -1` decode); hbt `CLAUDE.md` How to Act 4 |
| 17 | The origin move: which parents exist today, and who does the push cleanup? | **Owner gives the count (Task 0 Step 1).** Each existing parent (at least `david`) opens Account → Notifications on the new origin, enables push, deletes the old device's row, and removes the old installed app. Until then each device gets every reminder twice, or none once the old PWA is gone | hbt spec § 15 `:969-972`; `happybabytracker.md:199-204` |
| 18 | End state, and the window in `both`? | **End state `oidc`.** `both` lasts only for the two links and the Authelia-stopped check (Task 6). Rollback, or break-glass in an issuer outage, is a Q2 PR to `both` | Spec § 3 `:63-65`; hbt spec § 18 residuals 1, 3 and 6 |
| 19 | Retire `happybabytracker_admin_username`/`_password` from SOPS and `api.env` now that the import is proven? | **Not in P6.** It is a later edge change, as § 3 says; P6 records the import proof (Task 0 Step 2) | Spec § 3 `:91-93`; hbt spec § 15 `:923-924` |
| 20 | Where does the P6 record go? Fix the app spec's drift? | **(a)** A homelab-edge follow-up docs PR: the P6 record in spec § 11 and the status in `sso.md`, as in P1/P2. **(b)** No app docs PR in P6; it is listed under "Not in this plan" for the owner to request. It would cover three points. Its § 15 key names (`happybabytracker_oidc_client_secret`, `:928`) differ from the edge's `authelia_client_secret_happybabytracker`. § 5.5 and § 15 still say "not built" / "not deployed" (`:228`, `:899`, `:906`, `:912`). § 15 lists a `/healthz/reminders` probe (`:942`) that the edge never had | Spec § 11 P1 record shape; app spec "(call: key names)" |
| 21 | Accept the `authelia-*` Gatus alerts during the stop? | **Yes**, keeping the stop to ≤ 2 min | P2 Q11; Assumption 10 |

## Review Focus

1. **A password route reaching the UI unthrottled.** All six paths (`/login`, `/invite/*`, `/reset/*`, `/account`, `/account/link-sso`, `/admin/account/link-sso`) must share one `happybabytracker_login` counter and one `happybabytracker_login_hourly` counter, independent of xstockstrat's. GETs, `POST /auth/confirm`, `POST /auth/sso` and `POST /account/notifications/subscribe` stay outside both. Task 2's cases pin this.
2. **A token in a log.** Expected:
   - `/invite/<t>` and `/reset/<t>` appear in `public.access.log` and in Caddy's stderr only as `/invite/` and `/reset/`;
   - the callback's `code`/`state` never appear;
   - nothing reaches the Docker log of `caddy` with a token (Task 2 canaries, then Task 5 Step 5 on the deployed edge).
3. **A start-up refusal after the deploy.** The UI refuses on a partial OIDC set, a short or empty seal key, `OIDC_AUTO_PROVISION` present, or an issuer with `/.well-known/`. The API refuses a bad `AUTH_MODE`. The API has no healthcheck (`happybabytracker.md:43-46`). Q16(b) and the asserts catch these before the deploy; Task 5 Step 1 checks after it.
4. **Locking the owner out in `oidc`.** Before the `oidc` PR, `david`'s parent row and `david_admin`'s admin principal are both linked. Rollback is the Q2 PR to `both`, and the admin keeps a local password that only `both` accepts.
5. **The private name left half-wired** (EDGE-07). After Task 3, `grep -rn happybabytracker_ui_private_hostname roles inventories scripts .github` prints nothing. The tailnet gets `404` on the old name, not a stale split-horizon record.

## File Structure

| Repo | File | Change |
|---|---|---|
| homelab-edge | `scripts/init_secrets.py`, `scripts/init-secrets-test.py`, `secrets/README.md` | PR A: `happybabytracker_session_seal_key` generated (Q8) |
| homelab-edge | `roles/stack/templates/Caddyfile.j2` | PR B: the `@happybabytracker` handle in `*.public` (Q4, Q6); the token-path regexp in two loggers (Q7); the `*.private` handle removed |
| homelab-edge | `scripts/caddy-routing-test.sh` | PR B: public-name cases, zone cases, log canaries; the private cases (`:221-230`) replaced |
| homelab-edge | `inventories/prod/group_vars/all/main.yml` | PR B: `happybabytracker_ui_public_hostname`, `happybabytracker_auth_mode` (Q2, Q5); the client's `redirect_uri` uses the variable |
| homelab-edge | `roles/stack/tasks/main.yml` | PR B: the env tasks (`:264-287`) and the asserts (`:214-262`) |
| homelab-edge | `roles/stack/templates/compose.yml.j2` | PR B: `extra_hosts` on `happybabytracker-ui` (`:142-152`) |
| homelab-edge | `roles/tailscale/tasks/main.yml` | PR B: `happybabytracker_ui_private_hostname` out of `_names` (`:84-86`) |
| homelab-edge | `roles/stack/templates/gatus-config.yaml.j2`, `scripts/gatus-config-test.py` | PR B: the probes move (Q10) |
| homelab-edge | `.github/workflows/verify.yml` | PR B: the `happybaby` target (Q11) |
| homelab-edge | `scripts/happybabytracker-config-test.py`, `scripts/portal-zones-test.py`, `scripts/authelia-config-test.py` | PR B: rendered env, the image start check (Q16b), zone rules, redirect |
| homelab-edge | `docs/runbooks/happybabytracker.md`, `docs/runbooks/sso.md`, `docs/decisions.md`, `docs/context-constitution.md`, spec § 4.3 sentence | PR B: Teardown (Task 4) |
| homelab-edge | `inventories/prod/group_vars/all/main.yml` | Q2 mode PRs: `both`, then `oidc` |
| homelab-edge | spec § 10/§ 11, `docs/runbooks/sso.md` | Task 8: the P6 record (follow-up docs PR) |
| happybabytracker | none in P6 | `scripts/smoke.sh` (Q16c) and the spec drift (Q20b) only if the owner asks |

---

### Task 0 (owner): gates and pre-checks (no repo change)

- [ ] **Step 1:** Review the Q1–Q21 decisions (adopted 2026-11-29) and overturn any before Task 1 starts. The owner's answers are recorded above (one existing parent, Q17; `natalia` deferred, Q12/Q13).
- [ ] **Step 2: The shipped image and the import.** On the edge (`ssh david_admin@edge`):

  ```sh
  C='sudo docker compose -f /opt/edge/compose.yml'
  $C images happybabytracker-api happybabytracker-ui
  $C logs happybabytracker-api | grep -c 'admin credentials in the environment are ignored'
  sudo grep -c '^AUTH_MODE=' /opt/edge/happybabytracker/api.env
  ```

  Pass:
  - both images run the digests at `versions.yml:21-22`;
  - the warning count is ≥ 1 (the import ran, `admin.go:25`);
  - `AUTH_MODE` count `0` (so `local`).

  Then Q15: sign in at `https://happybaby.private.<domain>/login` as the admin. Pass: it lands on the Parents page.
- [ ] **Step 3:** In lldap's UI, `david` and `david_admin` are in `happybabytracker` and `sso_people`, and `david_claude` is not in `happybabytracker` (spec § 7). Pass: the last deploy's "Sub reconcile summary" shows `mismatched: []`.

---

### Task 1 (homelab-edge, PR A): the seal key secret (Q8)

**Files:** Modify `scripts/init_secrets.py` (`:80-83`), `scripts/init-secrets-test.py` (`:39`, `:240-252`) and `secrets/README.md` (`:20`).

- [ ] **Step 1: Failing test.** Add `happybabytracker_session_seal_key` to `HBT_GENERATED` (`init-secrets-test.py:39`). The existing "filled when missing and kept when present" test (`:240`) and the no-quote test (`:271`) then cover it. Expected: FAIL, because the key is not generated.
- [ ] **Step 2: Run.** Push the test-only commit. Wait for the `ci` run to **finish** (it cancels in-progress runs), then read the `secrets` job (`init-secrets-test.py` runs there, `ci.yml:95-103`). Expected: the new assertion fails, and nothing else fails.
- [ ] **Step 3: Implement.** Add `"happybabytracker_session_seal_key"` to the `token_urlsafe(36)` tuple (`init_secrets.py:80-83`). In `secrets/README.md:20`, say what it is and that rotating it fails only SSO attempts in flight.
- [ ] **Step 4: Run.** Push. Expected: the CI Gate is green on the PR head.
- [ ] **Step 5: Commit** `feat(sso): generate happybabytracker's session seal key`. Open PR A to `main`, ready for review.
- [ ] **Step 6 (owner):** Merge. Run **Actions → init-secrets** with `fill_missing` on `main` (`happybabytracker.md` § 1 step 1). Pass: the run's commit adds exactly one key, and `sops decrypt --extract '["happybabytracker_session_seal_key"]' secrets/edge.sops.yaml | wc -c` prints `48` locally (or `49` with a newline). Do not print the value.

---

### Task 2 (homelab-edge, PR B): Caddy, the public handle, zones and redaction

**Files:**
- Modify `roles/stack/templates/Caddyfile.j2`:
  - the loggers at `:20-29` and `:326-338`;
  - a new handle after `:371`;
  - remove `:421-425`.
- Modify `scripts/caddy-routing-test.sh`:
  - the host variables (`:28-30`): `hbpub_host` replaces `hbpriv_host`;
  - replace `:221-230`;
  - add `happybabytracker-ui` to the cookie-strip loop (`:193`);
  - canaries beside `:320-383`.

**Interfaces — Produces:**

```caddyfile
@happybabytracker host {{ happybabytracker_ui_public_hostname }}
handle @happybabytracker {
	import deny_staging_vm
	rate_limit {
		zone happybabytracker_general { key {remote_host}; window/events from ratelimit.general; ipv6_prefix 64 }
		zone happybabytracker_login { match { method POST; path /login /invite/* /reset/* /account /account/link-sso /admin/account/link-sso } … ratelimit.login }
		zone happybabytracker_login_hourly { same match … ratelimit.login_hourly }
	}
	reverse_proxy 127.0.0.1:{{ happybabytracker_ui_port }} {
		header_up Cookie "<the authelia_session regex at :95>" ""
	}
}
```

The block above is shorthand: Caddyfile needs one directive per line, as in `:117-171`. The comment over the handle is at most 2 lines: the six password routes have no lockout upstream beyond the app's in-memory limiter, so these zones are the internet's brute-force control. Do not strip `X-Forwarded-*` (EDGE-02). Do not use `import tailnet_only`.

- [ ] **Step 1: Failing tests.** Use loopback aliases no other case uses. `.3` is `req`'s default (`:90`); `.4`, `.5` and `.7`–`.10` are taken; `$n` runs 21–27 (`:184-189`). Check first with `grep -n 'interface 127' scripts/caddy-routing-test.sh` that `.11`–`.16` are free.
  - `expect "happybaby public health" "200 happybabytracker-ui GET /healthz"`, from outside the tailnet;
  - `expect "happybaby API health goes through the UI" "200 happybabytracker-ui GET /healthz/api"`;
  - `expect "happybaby from the tailnet" "200 happybabytracker-ui GET /healthz"` (`--interface "$tailnet_ip"`);
  - `expect "staging VM denied on happybaby" "000"` (`--interface "$staging_vm_ip"`);
  - `expect "happybaby gets Caddy's X-Forwarded-*, not the client's" "200 happybabytracker-ui GET /echo-headers xfp=[https] xfh=[$hbpub_host] xff=[127.0.0.3]"`, sent with `-H 'X-Forwarded-For: 203.0.113.9'`;
  - the cookie-strip loop (`:193`) gains `happybabytracker-ui|$hbpub_host|$hb/echo-headers|GET`;
  - `expect "happybaby password routes share one login zone" "200 200 200 200 200 429"`: one POST each to `/login`, `/invite/x`, `/reset/x`, `/account`, `/account/link-sso`, `/admin/account/link-sso`, from `127.0.0.11`;
  - `expect "happybaby login limit (5/min) 429" "200 200 200 200 200 429"`: 6× `POST /login` from `127.0.0.12`;
  - `expect "happybaby GET on a token path is outside the login zone" "200 happybabytracker-ui GET /invite/x"`: 6× GET from `127.0.0.13`, checking the last;
  - `expect "happybaby confirm is outside the login zone" "200 happybabytracker-ui POST /auth/confirm"`: 6× from `127.0.0.14`, checking the last;
  - `expect "happybaby login zone is independent of xstockstrat's" "200 happybabytracker-ui POST /login"` from `127.0.0.7`, after the prod case at `:284-285`;
  - `expect "old happybaby private name is 404 on the tailnet" "404"`: the literal `happybaby.private.<domain>` via `--interface "$tailnet_ip"` (the unknown-host rule, `Caddyfile.j2:452-454`);
  - **Log canaries:** `GET $hb/invite/canaryinvitetoken`, `GET $hb/reset/canaryresettoken?x=1` and `GET $hb/auth/callback?code=canarycode&state=canarystate`. Then stop the mock UI and repeat the invite once, for a 502 through `http.handlers.reverse_proxy`. Then:
    - `read_log 'public.access.log'` contains `"host":"$hbpub_host","uri":"/invite/"` and `…"/reset/"`;
    - no `canary` in `public.access.log` or in `$work/caddy.stderr`.

    The existing "no canary in stderr" check (`:378-382`) then covers the stderr logger.
- [ ] **Step 2: Run.** Push the test-only commit. **Wait for its `ci` run to finish**, then read the `caddy` job. Expected FAIL:
  - every happybaby public case answers 404, because the name is unknown under `*.public`;
  - the old private name answers 200;
  - the canaries are absent: the requests 404 at the zone default. Note this, so the canary check is not read as a pass before the handle exists.

  Expected PASS: every other case.
- [ ] **Step 3: Implement** the Produces block and the regexp change (Q7) in both loggers. Remove the `*.private` handle.
- [ ] **Step 4: Run.** Push; read `caddy` and `lint` (`yamllint -s .`, `ansible-lint`). Expected: every case passes, including "every rate-limit zone … is unique" (`:395-412`).
  - If the `${1}` expansion fails (Assumption 4), the canary check fails with `/invite/canaryinvitetoken` logged or `uri` empty. **Stop and tell the owner** before switching to `multi_regexp`.
- [ ] **Step 5: Commit** `feat(sso): happybabytracker on its public name behind the login zones; token paths redacted`.

---

### Task 3 (homelab-edge, PR B): env, compose, the private name, probes and verify

**Files:**
- `inventories/prod/group_vars/all/main.yml`:
  - `:113-116`: the private variable is replaced (Q5) and `happybabytracker_auth_mode: both` is added (Q2, Q3);
  - `:151`: the `redirect_uri` uses the variable.
- `roles/stack/tasks/main.yml:214-287`.
- `roles/stack/templates/compose.yml.j2:142-152`.
- `roles/tailscale/tasks/main.yml:84-86`.
- `roles/stack/templates/gatus-config.yaml.j2:155-172`.
- `.github/workflows/verify.yml:25-37`, plus one step.
- `scripts/happybabytracker-config-test.py`, `scripts/gatus-config-test.py:135-144`, `scripts/portal-zones-test.py:46,140`, `scripts/authelia-config-test.py:159`.

**Interfaces — Produces:**
- `api.env` gains:
  - `PUBLIC_ORIGIN='https://{{ happybabytracker_ui_public_hostname }}'` and `VAPID_SUBJECT='https://{{ happybabytracker_ui_public_hostname }}'`;
  - `AUTH_MODE='{{ happybabytracker_auth_mode }}'`.
- `ui.env` gains:
  - `ORIGIN='https://{{ happybabytracker_ui_public_hostname }}'`;
  - `OIDC_ISSUER='https://{{ authelia_public_hostname }}'` and `OIDC_CLIENT_ID='happybabytracker'`;
  - `OIDC_CLIENT_SECRET='{{ edge_secrets.authelia_client_secret_happybabytracker }}'`;
  - `SESSION_SEAL_KEY='{{ edge_secrets.happybabytracker_session_seal_key }}'`.

  No `OIDC_SCOPES` (Q9), and never `OIDC_AUTO_PROVISION`.
- Asserts, in the existing `no_log` block, before any file is written:
  - the two new secrets are present, non-empty, and free of quote, backslash and line break (added to the loop at `:217-233`);
  - the seal key is ≥ 32 (added to `:235-242`);
  - `happybabytracker_auth_mode in ['local','oidc','both']`.
- Compose `happybabytracker-ui`: `extra_hosts: ["{{ authelia_public_hostname }}:host-gateway"]`.

- [ ] **Step 1: Failing tests:**
  - `happybabytracker-config-test.py`:
    - the expected `api.env`/`ui.env` dicts (`:228-233`) as Produces, with `ORIGIN` the public name;
    - neither file contains `OIDC_AUTO_PROVISION` or `OIDC_SCOPES`, and no line has an empty value;
    - `extra_hosts` equals exactly `["auth.public.<domain>:host-gateway"]` on the UI and is absent on the API;
    - an assert case per new secret (`:195-199` shape: seal key 31 refused, 32 accepted; a quote refused) and for `happybabytracker_auth_mode` (`"x"` refused).
  - **Q16(b)** (`skipUnless docker`, required in CI as `:144`): start the pinned API and UI images on a throwaway network with the rendered env files and fake secrets. Do it for each of `local`, `oidc` and `both`. Expect the UI's `/healthz` and `/healthz/api` to answer 200 within 30 s. Tear down with `down -v`.
  - `gatus-config-test.py`: the two `-public` probes with `<<: *public`, and no `-private` probe.
  - `portal-zones-test.py`: no `happybabytracker_ui_private_hostname`; the public variable is under `public_zone`.
  - `authelia-config-test.py:159`: unchanged values, now rendered from the variable.

  Expected: FAIL on each.
- [ ] **Step 2: Run.** Push the test-only commit, **wait for `ci` to finish**, and read `lint`: `happybabytracker-config-test.py`, `gatus-config-test.py`, `portal-zones-test.py` and `authelia-config-test.py` all run there (`ci.yml:44-56`). Expected: the new assertions fail, and the pre-existing ones pass.
- [ ] **Step 3: Implement** the Produces. Remove the private variable and its `_names` entry. Add the `happybaby` target to `verify.yml` and one step (sequential): `for p in healthz healthz/api login; do curl -fsS -o /dev/null -w "$p %{http_code}\n" "https://$happybaby/$p"; done`.
- [ ] **Step 4: Run.** Push. Expected: CI Gate green.
  - `grep -rn happybabytracker_ui_private_hostname roles inventories scripts .github` prints nothing.
  - `grep -rn 'happybaby\.private' roles inventories scripts .github` prints nothing.
- [ ] **Step 5: Commit** `feat(sso): happybabytracker's relying party, AUTH_MODE and public origin; private name removed`.

---

### Task 4 (homelab-edge, PR B): docs (Teardown)

- [ ] **Step 1: Edits.**
  - **`docs/runbooks/happybabytracker.md`:**
    - the name table and reachability (`:3-15`);
    - the verify commands (`:56-78`);
    - § 4 (the CLI stays; `ORIGIN` is public);
    - a new "Switch `AUTH_MODE`" section (the Q2 PR + deploy; what each mode allows, hbt spec `:284-296`);
    - "Link SSO" for the admin and parents;
    - "Add a parent by SSO" (invite → **Continue with single sign-on** in `oidc`);
    - "Unlink / offboard" (the admin's unlink deletes sessions, push subscriptions and the ntfy topic; the admin's own via `admin unlink-sso`);
    - the origin move (Q17);
    - § 9 logs: tokens are redacted on `*.public`, and the private log's old lines age out (Assumption 5);
    - "Diagnose an SSO failure" (Assumption 9; the Task 6 commands).
  - **`docs/runbooks/sso.md`:**
    - the status line;
    - § 5 (`:89-91`) unchanged in substance;
    - § 9.8 `:260`: resolved for happybabytracker (Assumption 11);
    - § 9.9 step 3: happybabytracker's plain secret is rendered from SOPS into `ui.env` by the deploy, so a rotation is the pair regeneration plus one deploy.
  - **`docs/decisions.md`:** amend the happybabytracker entry (`:159-161`): the route is `happybaby.public.<domain>`, and it is reached as an internet service.
  - **`docs/context-constitution.md`:**
    - EDGE-07: the example no longer names happybabytracker, if it did;
    - EDGE-11: `ORIGIN`/`PUBLIC_ORIGIN`/`VAPID_SUBJECT`/`extra_hosts` follow `happybabytracker_ui_public_hostname`, the UI asserts mirror 13.2, and `AUTH_MODE` takes three values;
    - EDGE-02: add happybabytracker-ui as an XFF-last reader.
  - **Spec § 4.3 `:132-133`:** "as the `*.private` logger does" becomes "Caddy's zone loggers rewrite `/invite/<token>` and `/reset/<token>` to `/invite/` and `/reset/`" (Assumption 5).
- [ ] **Step 2: Verify (Teardown).** Re-read every touched paragraph against `Caddyfile.j2`, `roles/stack/tasks/main.yml` and hbt `ce4edff`. Expected: `grep -rn 'happybaby.private' docs/runbooks docs/decisions.md docs/context-constitution.md` lists only the historical sentences that say the name was removed.
- [ ] **Step 3: Commit** `docs(sso): happybabytracker on its public name, AUTH_MODE, linking and diagnosis`. Open PR B (Tasks 2–4) to `main`, ready for review.

---

### Task 5 (owner): merge, deploy into `both`, prove the deployed edge

- [ ] **Step 1:** CI Gate green on the PR B head. Merge.
  1. Run **deploy** (`tailnet`), then **verify** (`workflow_dispatch`). Pass: both green, and verify prints `healthz 200`, `healthz/api 200`, `login 200` for the public name.
  2. On the edge:

     ```sh
     C='sudo docker compose -f /opt/edge/compose.yml'
     $C ps happybabytracker-api happybabytracker-ui
     $C logs --since 10m happybabytracker-api happybabytracker-ui | grep -iE 'refus|error|must' | head
     sudo grep -c "^AUTH_MODE='both'$" /opt/edge/happybabytracker/api.env
     ```

     Pass: both containers are `running` with no restarts; no start-up refusal; `1`.
- [ ] **Step 2: The deployed client (Assumption 2).**

  ```sh
  sudo grep -n -A14 "client_id: 'happybabytracker'" /opt/edge/authelia/config/configuration.yml | grep -v client_secret
  ```

  Pass: `scopes: [openid, profile, email]`, `claims_policy: web`, `redirect_uris: ['https://happybaby.public.natanddavehouse.com/auth/callback']`, `token_endpoint_auth_method: client_secret_basic`, `require_pkce: true`, `pkce_challenge_method: S256` (template `authelia-config.yml.j2:89-101`).
- [ ] **Step 3: The issuer from inside the real UI container (Assumption 3).**

  ```sh
  sudo docker exec "$(sudo docker ps -qf label=com.docker.compose.service=happybabytracker-ui)" node -e \
    'fetch("https://auth.public.natanddavehouse.com/.well-known/openid-configuration").then(r=>r.json()).then(j=>console.log(j.issuer, new URL(j.jwks_uri).origin))'
  ```

  Pass: `https://auth.public.natanddavehouse.com https://auth.public.natanddavehouse.com` (the issuer exactly; `jwks_uri` on the issuer's origin, which the RP requires, `relying-party.ts:59-63`).
- [ ] **Step 4: Routing on the deployed edge.** Sequential, from one stable off-tailnet IP (the constraint above), in a minute with no other use of the site:

  ```sh
  h=https://happybaby.public.natanddavehouse.com
  for p in /login /invite/x /reset/x /account /account/link-sso /admin/account/link-sso; do
    curl -s -o /dev/null -w '%{http_code} ' -X POST -H "Origin: $h" -d 'x=1' "$h$p" || echo "exit $?"
  done; echo
  # from a tailnet device: with the split-horizon record gone the name has no DNS (plain curl: 000, exit 6), so pin it to the edge
  curl -s -o /dev/null -w '%{http_code}\n' --resolve "happybaby.private.natanddavehouse.com:443:$(tailscale ip -4 edge)" https://happybaby.private.natanddavehouse.com/healthz
  ```

  Pass:
  - the sixth code is `429`. The first five are the app's own answers: 400/403/303/200 depending on the route (Assumption 6); record them as they came;
  - the private name prints `404` from a tailnet device (Caddy's unknown-host rule, `Caddyfile.j2:452-454`). Without `--resolve` it prints `000` (exit 6): no DNS, not a pass.

  Paste both lines into PR B. Record any `exit 7`.
- [ ] **Step 5: Redaction on the deployed edge.**

  ```sh
  curl -s -o /dev/null "$h/invite/canaryP6deployed"; sleep 2
  sudo jq -c 'select(.request.host=="happybaby.public.natanddavehouse.com") | {uri:.request.uri, status, ua:.request.headers["User-Agent"][0]}' /var/log/caddy/public.access.log | tail -n 3
  sudo grep -c canaryP6deployed /var/log/caddy/public.access.log
  # Compose names the container edge-caddy-1 (`name: edge`, no container_name): go through compose, and fail loudly if it errors
  L=$(mktemp)
  if sudo docker compose -f /opt/edge/compose.yml logs --since 10m caddy >"$L" 2>&1 && [ -s "$L" ]; then
    grep -c canaryP6deployed "$L"
  else echo "FAIL: cannot read Caddy's log"; fi
  rm -f "$L"
  ```

  Pass: the jq line shows `"uri":"/invite/"`; both canary counts are `0`; the compose log was read (non-empty, no `FAIL`). A `0` from a failed read is not a pass. This canary is a non-token; real tokens never go in a command.
- [ ] **Step 6: Gatus.** `happybabytracker-ui-public` and `happybabytracker-api-public` are green, and the two `-private` probes are gone (`https://status.private.<domain>`).

---

### Task 6 (owner): in `both`, the links and the Authelia-stopped login

**Diagnosis on any failure** (Assumption 9). Paste only the code names, statuses and route patterns:

```sh
C='sudo docker compose -f /opt/edge/compose.yml'
$C logs --since 15m happybabytracker-ui | grep '"sso refused"'          # the UI's code
$C logs --since 15m happybabytracker-api | grep -E 'oidc|identities|reauth|redeem'   # route + status
$C logs --since 15m authelia | grep -iE 'happybabytracker|error' | tail  # exchange / client errors
sudo jq -c 'select(.request.host=="happybaby.public.natanddavehouse.com" and .status>=400) | {uri:.request.uri, status, ua:.request.headers["User-Agent"][0]}' /var/log/caddy/public.access.log | tail
```

`/auth/callback` always logs 200 (Assumption 6), so read the UI code, not the status. For `discovery`, run Task 5 Step 3 again.

- [ ] **Step 1: The origin move (Q17).** In `david`'s profile, open `https://happybaby.public.<domain>/login` and sign in with his parent password. Open Account → Notifications, enable push on this origin, and delete the old device's row. Remove the old installed app. Pass: one device row for this device; a test reminder (`happybabytracker.md` § 7) arrives once.
- [ ] **Step 2: `david` links his parent row.**
  1. Still signed in, open Account → Link SSO and enter his parent password (re-auth).
  2. At the portal, sign in as `david` again: password and second factor. The forced re-authentication is `prompt=login` + `max_age=1`. Accept the consent page (`sso.md` § 9.7).
  3. On "You are linking `david` to <his username>", press **Confirm**.

  Pass: back on the account page, the SSO section shows "linked". Sign out, press **Sign in with SSO**, and land on his kids.
- [ ] **Step 3: A second link is refused.** In `david`'s profile, open Account → Link SSO. Pass: no form is offered, because the state is `linked` (`SsoSection.svelte:12`).
- [ ] **Step 4: `david_admin` links the admin principal.**
  1. In `david_admin`'s profile, sign in at `/login` with the admin's local password (Q15).
  2. Open the admin Account page → Link SSO (`/admin/account/link-sso`), enter the password, re-authenticate at the portal as `david_admin`, and confirm.
  3. Sign out, then **Sign in with SSO**.

  Pass: it lands on the Parents page (the admin home), and a kid URL answers 303 to the admin home (Rule 2, `hooks.server.ts:65-67`).
- [ ] **Step 5: Authelia stopped (Q21).** On the edge:
  1. `sudo docker compose -f /opt/edge/compose.yml stop authelia`;
  2. in `david_admin`'s profile, reload `/login`: the password form renders. Sign in with the admin password: it lands on Parents. Press **Sign in with SSO**: it shows "Single sign-on is unavailable" or "did not complete";
  3. `sudo docker compose -f /opt/edge/compose.yml start authelia`, then `curl -fsS https://auth.public.natanddavehouse.com/api/health`.

  Pass: each of the three, the interval ≤ 2 min, and exactly the three `authelia-*` probes alerting (Assumption 10). Record the interval and the alerts.

---

### Task 7 (owner): `oidc` and the outsider outside the group

- [ ] **Step 1: Switch to `oidc` (Q2, Q18).** PR: `happybabytracker_auth_mode: oidc`. CI green, merge, **deploy**. Pass:
  - `sudo grep -c "^AUTH_MODE='oidc'$" /opt/edge/happybabytracker/api.env` prints `1`;
  - `/login` offers only **Sign in with SSO**;
  - a `POST /login` from the browser form is refused. The form is gone, so check with `curl` as Task 5 Step 4, one request: not a session.
- [ ] **Step 2: Outsider (a), Q14.** In `david_claude`'s profile, press **Sign in with SSO** and sign in at the portal. Pass, either outcome (Q14): Authelia refuses at the portal and does not redirect back, so there is no app session; **or** it redirects with `error`, the app shows "Single sign-on did not complete", and the UI logs `"code":"idp_error"`. Record which one happened. Fail: any app session for `david_claude`.
- [ ] **Step 3: Sub reconcile.** Run **deploy** once more. Pass: "Sub reconcile summary" shows `mismatched: []`, with `copied_to_lldap` naming `david_admin` if his first OIDC authorization happened in Task 6 (`sso.md` § 9.4 step 5).
- [ ] **Step 4:** End state `oidc` (Q18). Every connection reset or `exit 7` met in Tasks 5–7 is recorded with its step.

---

### Task 8: the P6 record (follow-up docs PR, Q20)

Record outcomes only: never a `sub`, email, IP, token, invite link, code or secret.

- [ ] **Step 1 (homelab-edge, follow-up docs PR to `main`):**
  - in the spec, mark the § 10 P6 row "Done <date>, except `natalia`'s invite by SSO (deferred to her onboarding)", and keep the `natalia` line in § 12, saying she is created after the cutover;
  - add a **P6 record** table under § 11 in the P1 record's shape: one row per check in Tasks 0 and 5–7, with the observed output, the consequence, and whether the router reset hit any step;
  - in `sso.md`, update the status line.

  Verify (Teardown): re-read both against the code and the outputs. Open the PR, ready for review.

## Done when

The § 10 P6 pass condition (`:318`) holds, each part with its output in PR B (Task 5) or the Task 8 PR:
- the P6 Gatus probes are green (Task 5 Step 6);
- `david` links his parent row (Task 6 Step 2);
- `david_admin` reaches the admin area by SSO (Task 6 Step 4);
- in `both`, with Authelia stopped, the local admin login works (Task 6 Step 5);
- an outsider outside the group is refused (Task 7 Step 2).

Deferred with `natalia` (§ Deferred), and recorded as pending in the P6 record: her invite redeemed by SSO, and the in-group-but-unlinked refusal.

Also:
- the login zones are proven on the deployed edge (Task 5 Step 4);
- token paths are redacted there (Task 5 Step 5);
- the end state is `oidc` (Task 7 Step 4).

## Deferred: `natalia`'s onboarding (owner, after the cutover; Q12, Q13)

Run when the owner is ready to add her. The app is in `oidc` by then, which is where her invite is meant to be redeemed. The owner supplies her app username, display name, kids and email at D1 and keeps them out of the repo. Her steps' outputs go into a short follow-up to the P6 record, which closes the § 10 P6 pass items left pending.

- [ ] **D1: Create `natalia` in lldap (Q13).** In lldap's UI (`sso.md` § 3 steps 1–2), create the user with the Q13 values and no password. With the admin present:
  1. she presses **Forgot password**;
  2. the link arrives one of two ways, depending on whether P5 is deployed by then:
     - **file notifier (P5 not deployed):** the admin reads it with `sudo cat /var/lib/docker/volumes/edge_authelia-data/_data/notification.txt` (`sso.md` § 9.2) and relays only the link over a trusted channel;
     - **SMTP listener (P5 deployed):** it arrives by email at her lldap address. `sudo grep -n -A2 '^notifier:' /opt/edge/authelia/config/configuration.yml` shows which one is live;
  3. she sets a password and enrols a second factor, with the code arriving the same way.

  Pass: she reaches the portal's signed-in page in her own browser profile. Record "created, enrolled, admin present", nothing else.
- [ ] **D2: The admin creates `natalia`'s parent (Q12).** In `david_admin`'s profile, open Parents → Add parent with the Q12 username and display name. Copy the invite link **once**, never into a record. Then, in `david`'s profile, grant her the Q12 role on each Q12 kid by her exact username. Pass: the grant is accepted (Assumption 8).
- [ ] **D3: Outsider (b), unlinked, Q14.** In `natalia`'s profile, open `/login` and press **Sign in with SSO**. Pass: refused as not linked, with UI code `not_linked`.
- [ ] **D4: `natalia` redeems the invite by SSO.**
  1. In her profile, open the invite link. Pass: in `oidc` it offers only **Continue with single sign-on** (hbt spec `:293-295`).
  2. Continue, sign in at the portal (forced re-authentication), and accept consent.
  3. On "You are linking `natalia` to <her username>", press **Confirm**.

  Pass: she lands on her kids, and they are the Q12 kids. Opening the same invite link again gives "This link is no longer valid". Record "redeemed; kids shown; link used".
- [ ] **D5: `natalia` signs in again.** Sign out, then **Sign in with SSO**. Pass: she lands on her kids with no app password ever set.
- [ ] **D6: The new `sub`s reach lldap.** Run **deploy** once more. Pass: "Sub reconcile summary" shows `copied_to_lldap` naming `natalia`, and `mismatched: []` (`sso.md` § 9.4 step 5).

## Not in this plan

- **Retiring the env-admin SOPS keys and their `api.env` lines** (Q19): a later edge change.
- **A `/healthz/reminders` probe:** the app spec lists one (`:942`), but neither the edge nor § 4.9 does. Propose it separately if wanted.
- **An offboarding rehearsal** (unlinking or disabling a parent deletes their sessions, push subscriptions and ntfy topic): unit-tested in the app (`63c7266`, `2145a2f`) and documented in `sso.md` § 4 (`:74`). P6's pass condition does not ask for it.
- **ntfy for this app:** `happybabytracker_ntfy_enabled` is not set on the edge (`main.yml:113-116`), so no `NTFY_*` is rendered and there is no topic to purge today.
- **App-repo PRs:** the `smoke.sh` SSO run (Q16c) and the spec-drift docs PR (Q20b), only if the owner asks.
- **P3, P4 and P5.**
