# Authelia SSO P5 (commsgun) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the commsgun dashboard from `commsgun.private.<domain>` to `commsgun.public.<domain>` behind the § 4.3 login zones, switch Authelia from the file notifier to commsgun-api's SMTP submission listener (STARTTLS, edge-local CA, network `authelia-smtp`), take the dashboard from `AUTH_MODE` `local` through `both` to `oidc`, and meet the § 10 P5 pass condition with each check's output in hand.

**Architecture:** Every code change is in homelab-edge. commsgun already ships what P5 needs (Gate G1), and the edge already pins that image.
- **Caddy.** A dedicated `@commsgun_ui` handle under `*.{{ public_zone }}`, after `@authelia` and before the `edge_sites` loop. It has three per-IP zones (`commsgun_general`, `commsgun_login`, `commsgun_login_hourly`), the `authelia_session` strip, and Caddy's default `X-Forwarded-*`. The `*.private` handle and the other three EDGE-07 places for the old name are removed.
- **Compose.** Network `commsgun` gets a pinned subnet. A new network `authelia-smtp` holds only `authelia` and `commsgun-api`. commsgun-api gets a fixed address on each network and binds each listener to one of them. commsgun-ui gets `extra_hosts` for the portal. A `commsgun-admin` service (profile, `network_mode: none`) runs the CLI.
- **Secrets and files.** One app key, plus an SMTP TLS set created whole by `init_secrets.py` (the `db_tls_*` shape). The TLS files go to two bind mounts, each with an unconditional hash-compare restart.
- **Authelia.** `notifier.smtp` on the fixed `authelia-smtp` address, `certificates_directory` holding the CA, `disable_startup_check: true`.
- **CI.** The CI `sso` job runs Authelia's real notifier against the real pinned commsgun-api (S16 in CI) before anything is deployed. That is P2 lesson 1.
- **Owner.** Three deploys, one per mode, and the browser and edge checks.

**Tech Stack:** Ansible (Jinja2), docker compose 5.5.1, `community.docker` 5.3.0 (`requirements.yml:7`), Caddy 2.11.9 + caddy-ratelimit, Authelia 4.39.28, commsgun `ba56f28` (Go API with go-smtp; SvelteKit UI with openid-client), Gatus v5.38.0 (`versions.yml:16`), SOPS, GitHub Actions, Python 3.13 / bash tests.

**Spec:** `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md`:
- § 1: decision 4 (`:15`), 5 (`:16`), 6 (`:17`), 7 (`:18`), 18 (`:29`) and 23 (`:34`);
- § 3, the app auth contract (`:57-104`), with callback state (`:73-79`), signing keys (`:80-83`) and linking (`:84-90`);
- § 4.2 back-channel (`:119-125`), § 4.3 Caddy (`:127-142`; commsgun at `:139`), § 4.7 secrets (`:185-190`), § 4.9 P5 probes (`:208`);
- § 5, the commsgun row (`:252`); § 9 notifier (`:298-306`);
- § 10, the P5 row (`:317`);
- § 11: S16 (`:326-328`), S26 (`:338-341`), S26b (`:347-348`); P0 record S26, S26b, S21+S16 (`:360-362`); P1 record S18 (`:399`) and the router finding (`:398`);
- § 13 handoff (`:411`).

Also:
- `docs/runbooks/sso.md`: § 3 step 3 (`:57-60`), § 4 remove-person row (`:74`), § 8 (`:142-153`), § 9.2 file notifier (`:177-186`), § 9.9 (`:263-273`);
- `docs/runbooks/commsgun.md`: § 1 (`:7-16`), § 3 SSO-capable image (`:165-191`), § 9 logs (`:252-261`);
- `docs/decisions.md`: the notifier (`:74-76`), the commsgun entry (`:132-158`), single origin (`:312-313`);
- `docs/context-constitution.md`: EDGE-02, EDGE-07, EDGE-08 and EDGE-11.

On commsgun `main` at `ba56f28`:
- `docs/superpowers/specs/2026-11-13-commsgun-design.md`:
  - § 12.2 modes (`:648-665`), § 12.3 password routes (`:667-681`), § 12.4 SSO login (`:683-710`), § 12.5 Link SSO (`:712-742`);
  - § 12.6 sessions and CLI (`:744-772`), § 12.7 admin API (`:774-804`), § 12.8 SMTP (`:806-874`), § 12.9 config (`:876-890`), § 12.10 tests (`:892-917`);
  - § 13 threat model, accepted (`:919-953`);
- contracts: K1–K7 in `docs/superpowers/plans/2026-11-13-commsgun-api.md:31-37`; U1–U4 in `docs/superpowers/plans/2026-11-13-commsgun-ui-release.md:32-35`;
- CG-01…09 in `docs/context-constitution.md`.

## Global Constraints

- `CLAUDE.md` binds every task: list your assumptions; make the minimum change; touch only what the task needs; comments state constraints only, in ≤ 2 lines.
  - **Rule 1:** no value the owner has not stated. Every value below that the spec does not state is a numbered **decision** (Q1–Q23): the recommendation, adopted as the working decision on 2026-11-29 (relayed owner instruction). The owner may still overturn any of them, and the task its row names then changes. Facts only the owner can establish (the Resend domain, the window, the running image) are owner steps, never decided facts.
  - **Rule 2:** the public surface stays 80/tcp, 443/tcp, 3478/udp. The dashboard becomes internet-facing through Caddy on 443 only. SMTP 9203 and admin 9201 are never published (K7; commsgun `CLAUDE.md` Rule 3).
  - **Rule 3:** no secret in the repo, a log, a PR or a commit message. New secrets enter only through `init_secrets.py` `fill_missing` (EDGE-08 shapes) and are read in `no_log: true` blocks. Never record a `sub`, email, IP, token, code, reset link or secret: record "equal", "250", "refused".
  - **Rule 4:** no pin changes. The commsgun pair stays at `ba56f28` (`versions.yml:19-20`, `docs/versions.md:18-19`).
  - **Rule 6:** success is the check's output from this session, pasted into the PR that a task names.
  - **Rule 8:** one new name, `commsgun.public.<domain>`, a service under `*.public`. `scripts/portal-zones-test.py` must keep passing.
- Edge seams:
  - **EDGE-01:** no pin line is touched.
  - **EDGE-02:** no `trusted_proxies` and no `header_up X-Forwarded-*` on the new handle. commsgun-ui reads the *last* `X-Forwarded-For` entry (U2, `XFF_DEPTH=1`) and keys its login limiter on it (constitution EDGE-02).
  - **EDGE-03:** every restart is `docker compose -f {{ edge_root }}/compose.yml <verb> <svc>` with `changed_when: true`. The CLI is `docker compose run --rm -T commsgun-admin admin <verb>`.
  - **EDGE-04:** env changes need no handler. The TLS files are bind-mounted, so they get the hash-compare restart instead (spec § 4.8, decision 20 A), never a handler.
  - **EDGE-05:** container ports 9200/9201/9202/9203 stay literal. Host ports stay `127.0.0.1`-published.
  - **EDGE-07:** undone for `commsgun.private` in all four places. None of the four is added for the public name: `*.public` names get no split-horizon record (`portal-zones-test.py:102-106`).
  - **EDGE-08:** read the new keys as `edge_secrets.<name>` or through the `commsgun_apps` `key:` registry.
  - **EDGE-10:** no `external-endpoints` change.
  - **EDGE-11:** `ORIGIN` follows the new hostname variable. The service name `commsgun-api`, the network `commsgun` and `API_BASE_URL='http://commsgun-api:9201'` stay. The secret-length assert covers the new keys.
  - **EDGE-12:** the zone names carry the prefix `commsgun_`.
- commsgun contracts:
  - K1, K2 and K7: bind addresses through `ENQUEUE_ADDR`/`ADMIN_ADDR`/`SMTP_ADDR`.
  - K3 and U2: the new env names, exactly as in commsgun spec § 12.9 (`:878-887`). Never set `OIDC_AUTO_PROVISION`: the UI refuses to start if it is set.
  - CG-08: the `COMMSGUN_CONFIG` keys `smtp_submission` and `send_window_seconds`. `config.Load` rejects unknown fields (`api/internal/config/config.go:123-126`).
  - CG-06: the 96m API limit and the 30 s `stop_grace_period` stay.
  - CG-09: the API image is distroless (`api/Dockerfile`: `USER 10001:10001`, `ENTRYPOINT ["/commsgun-api"]`), so it is never `docker exec`'d.
- Domain: `natanddavehouse.com` (`inventories/prod/group_vars/all/main.yml:3`). Commands below write it out, as P2 did.
- **P2 lessons, built in:**
  - **L1, real dependencies early.** Task 6 runs Authelia's real notifier against the pinned commsgun-api in CI. Task 11 repeats S16 and the OIDC flow on the deployed edge before any pass is declared.
  - **L2, diagnosable failures.** Every owner check names its log query (below).
  - **L5, network quirks.** Every owner check is sequential; record any curl `exit 7` or browser reset, with the step it hit. Per-IP limit checks are run by the owner from one stable IP, never from a cloud session.
  - **L6, CI is the only Docker runner.** The authoring container has a Docker CLI and no daemon. TDD RED/GREEN therefore runs in the PR's CI. Push the test-only commit and wait for its run to finish before pushing the fix: `ci.yml:13-15` cancels in-progress runs.
  - **L7, a planned outage** (Task 10).
  - **L8, no identifier or secret in any record.**
- **Overlap with P6 (happybabytracker).** Both plans edit the same `_names` line (`roles/tailscale/tasks/main.yml:85`), the `*.public` handle region between `@authelia` and the `edge_sites` loop (`Caddyfile.j2:341-373`), and the routing test's loopback aliases (P6 claims `127.0.0.11`–`.16`, so P5's `.A`/`.B`/`.C` come from outside that range). Whichever PR lands second rebases on the first and re-checks all three: the `_names` list holds every remaining private name, the two handles sit in an order neither plan's routing cases contradict, and `grep -n 'interface 127' scripts/caddy-routing-test.sh` shows no alias used twice.
- **Diagnostics (L2), used by every owner task.** Run on the edge as `david_admin`, sequentially.

  ```sh
  C='sudo docker compose -f /opt/edge/compose.yml'
  # app side: refusal reasons and SMTP session outcomes (ids, reasons and counts only: commsgun Rule 4)
  $C logs --since 15m --no-color commsgun-ui commsgun-api authelia | grep -E '"msg":"(sso [a-z ]+|smtp session|admin api call failed|listening|ADMIN_PASSWORD is ignored[^"]*)"|level=(error|warning)'
  # edge side: the dashboard's and the portal's routes (Caddy strips the query; never print remote_ip)
  sudo jq -c 'select((.request.host=="commsgun.public.natanddavehouse.com" and (.request.uri|test("^/(login|account|auth/|logout|healthz|$)")))
    or (.request.host=="auth.public.natanddavehouse.com" and (.request.uri|test("^/(api/oidc/|api/firstfactor|api/secondfactor|api/reset-password|\\.well-known/|jwks\\.json)"))))
    | {ts: (.ts|todate), host: .request.host, m: .request.method, uri: .request.uri, s: .status, ua: (.request.headers["User-Agent"][0] // "")[0:40]}' \
    /var/log/caddy/public.access.log | tail -40
  ```

  What each side logs:
  - **commsgun-ui** logs a refusal reason but not its cause. The reasons are `state`, `unavailable`, `token`, `not_linked` and `mode` (`ui/src/routes/auth/callback/+page.server.ts:11-19`), `binding` (`ui/src/routes/auth/link/+server.ts:43`), `sso start failed` (`ui/src/routes/login/sso/+server.ts:26`), and `admin api call failed {endpoint, status}` (`ui/src/lib/server/api.ts:47-49`).
  - **openid-client errors are swallowed.** `oidc.ts:72` and `oidc.ts:85` are bare `catch {}`, so `token` covers a bad signature, a wrong `iss`/`aud` and a stale `auth_time` alike (Q17).
  - **commsgun-api** logs one `smtp session` line per connection: `outcome`, `app` (only after AUTH), `queued`, `refused`, `defects`, `last_reply` (`api/internal/submission/server.go:186-213`). It logs nothing for account-route refusals.
  - **Authelia** logs the SMTP server's reply on a failed send.
  - **The probe when `unavailable` appears.** It runs inside the UI container, which has Node (CG-09):

    ```sh
    $C exec -T commsgun-ui node -e 'fetch("https://auth.public.natanddavehouse.com/.well-known/openid-configuration").then(r=>r.json()).then(j=>console.log(j.issuer, j.jwks_uri)).catch(e=>console.log("ERR", e.cause?.code ?? e.name))'
    ```

## Assumptions (each with its basis; the owner may overturn any)

1. **Gate G1 is met: the change has shipped, in this image.**
   - commsgun #11 (merge `ba56f28`, 2026-11-28, "SSO, accounts and SMTP submission") carries 12.1–12.10. That covers the users/identities/sessions schema, `AUTH_MODE`, the OIDC relying party, Link SSO, the CLI, the account routes, and the SMTP listener (`api/internal/submission/server.go`, `api/cmd/commsgun-api/main.go:63-70,116-127`).
   - The edge pins that image pair: `commsgun-api@sha256:fd2f7ac3…` and `commsgun-ui@sha256:cad71668…` (`versions.yml:19-20`; `docs/versions.md:18-19`; bump #136, merge `7a2c6fc`).
   - #136 is an ancestor of `7888350` (#133), which P1's deploys #74–#79 ran from (spec `:382`). So the SSO-capable image is very likely already running, and the env admin already imported. Task 0 Step 2 confirms both (Q1).
2. **The § 13 ordering gate is met.** `commsgun.md` changed for the SSO-capable image in #135 (`5460723`, an ancestor of #136; `commsgun.md:165-191`) before the bump PR #136 merged.
3. **Gate G2 is met.** commsgun spec § 13 is headed "accepted by the owner, 2026-11-27" (`:919`). Spec § 10 P5 names the same date (`:317`).
4. **The `commsgun` OIDC client exists since P1.** It has redirect `https://commsgun.{{ public_zone }}/auth/callback` (`main.yml:149-150`), is confidential with `client_secret_basic`, PKCE, `openid profile email` and claims policy `web` (`authelia-config.yml.j2:94-101`), and is gated on group `commsgun` (`:80-86`). The plain secret `authelia_client_secret_commsgun` and its `_pbkdf2` hash are a generated pair (`init_secrets.py:91-92`).
   - The UI asks for `RS256` ID tokens (`ui/src/lib/server/oidc.ts:18`). Authelia signs with the one `RS256` key (`authelia-config.yml.j2:66-68`).
   - `OIDC_SCOPES` stays unset: its default, `openid profile email` (commsgun spec `:658-659`), equals the client's scopes.
5. **Back-channel.** S18 proved discovery via `host-gateway` from `edge_commsgun` returns the exact issuer (spec P1 record `:399`). Task 11 Step 4 re-proves it after the subnet is pinned. Caddy passes `Host` through for the portal (spec § 4.2 `:123-125`), and Node's resolver reads `/etc/hosts`.
6. **Per-address binds and the network change are known to work.**
   - S26 (spec `:360`): the `127.0.0.1:9200` publish reaches a listener bound to the `commsgun` address; a host-network process reaches the other address; an `authelia-smtp`-only peer reaches 9203 only.
   - S26b (`:361`): pinning a subnet with `up -d </dev/null` recreated the network in place, exit 0.
   - The deploy uses `community.docker.docker_compose_v2` (`roles/stack/tasks/main.yml:524-531`) with `assume_yes` at its default `false`. The module documents prompts only for non-matching volumes (`docker_compose_v2.py`, `assume_yes`, version_added 4.5.0). So the network is recreated as in S26b.
   - Review Focus 1 and Task 11 Step 2 check the deploy log for this.
   - **Not covered by S26: which network carries the publish.** commsgun-api joins two networks, and `edge_authelia-smtp` sorts before `edge_commsgun`. If the engine picks the endpoint that serves the published port and the default route by priority and then by name, the `127.0.0.1:9200` publish could land on `172.16.200.26`, where nothing listens on 9200. That breaks enqueue (xstockstrat alert mail) and both commsgun probes at the first deploy. S26 used `net_a`/`net_b`, which sorts the other way, so it does not rule this out.
   - **Decided (2026-11-29): the design sets it explicitly:** commsgun-api's `commsgun` attachment carries `gw_priority: 1`, the `authelia-smtp` attachment keeps the default `0`. Compose supports `gw_priority` from 2.33.1 and Engine from API 1.48 (Docker 28); the edge runs Compose 5.5.1 and Engine 29.8.2 (`versions.yml:29,33`). `TODO(verify)` that the pinned pair honours it for the published port: Task 6 test 0 proves it RED-then-GREEN in CI. **Result (2026-11-30, PR #162):** without `gw_priority` the `127.0.0.1:9200` publish landed on the `authelia-smtp` endpoint (connection reset); with it the test passed. The fallback was not needed.
   - **Fallback, if neither the ordering nor `gw_priority` holds the publish on `commsgun`** (spec S26, `:340-341`): drop the `127.0.0.1:{{ commsgun_enqueue_port }}:9200` publish and point Caddy's `@commsgun_enqueue` `reverse_proxy` and both commsgun-api Gatus probes' Caddy upstream at `{{ commsgun_api_address }}:9200`. Caddy and Gatus run on the host network and reach that address (S26). This fallback is a Task 4 change, decided by the Task 6 test 0 result, and is recorded in the PR.
7. **"Redaction moves" needs no new filter.** The `public_zone` logger already drops the query, `Referer` and `Location` for the whole zone (`Caddyfile.j2:326-338`). commsgun has no token in a path: its public paths are `/login`, `/logout`, `/healthz`, `/login/sso` and `/auth/callback` (`ui/src/hooks.server.ts:8`), and `code`/`state` travel only in the query (commsgun spec § 13 `:925`). Task 3 moves the private-log canary case to the public name.
8. **`deny_staging_vm` stays on the dashboard.** The staging VM is denied on every non-ingest `*.private` name today (`decisions.md:153-154`), and every app handle imports it (`Caddyfile.j2:267`). Only `@authelia` omits it, because the VM is an OIDC client (`:340`).
9. **`API_BASE_URL` stays `http://commsgun-api:9201`** (`roles/stack/tasks/main.yml:208`). On network `commsgun`, Docker DNS answers `commsgun-api` with its address on that network, the one `ADMIN_ADDR` binds.
10. **Memory is unchanged at rest.** No new long-running service starts. `commsgun-admin` exists only during a `run --rm`, within the API's 96m (CG-06).
11. **Deploy #1 restarts Authelia.** Its container joins a new network, and `configuration.yml` changes. Portal sessions end (`sso.md:147`), and no app session or refresh token is lost.
12. **P5 is not gated on P2–P4** (spec § 10 P5 row `:317`).
13. **People.** `david_admin` is in `sso_people` and `commsgun`, and `david` is not in `commsgun` (spec § 7 `:268-270`; created in P1, § 12 `:404`). Task 0 Step 3 checks both in lldap's UI.
14. **The client's redirect URI uses the new variable.** `https://{{ commsgun_ui_public_hostname }}/auth/callback` renders the same value as today, and it ties `ORIGIN` and the redirect together (EDGE-11).
15. **commsgun's CI does not exercise real dependencies** (Q18). Smoke runs no SMTP or OIDC (`scripts/smoke.sh`). SMTP is covered by Go tests with a test TLS client (`api/internal/submission/*_test.go`). OIDC is covered by e2e against a stub issuer (commsgun spec § 12.10 `:915-917`).

## Owner answers (2026-11-29)

The owner reviewed the decisions marked as worth a look and kept every one:

| # | Answer |
|---|---|
| 3 | **Agreed; document it.** Task 9 writes down the CA key's custody (SOPS only, kept so the leaf can be renewed), the leaf's expiry date and the CA's, and the renewal steps (see the `secrets/README.md` and `commsgun.md` § 10 rows) |
| 5 | **Agreed:** the STARTTLS probe; spec § 4.9 is amended |
| 12 | **Confirmed:** `natanddavehouse.com` is the Resend-verified sender domain, and the `authelia` limits (5/min, 30/day) stand, with the 135-vs-100 daily excess accepted |
| 14 | **No owner input:** the address is decision Q2's fixed `commsgun_smtp_address`. Only the `submission://` scheme is unverified, and Task 6 proves it in CI |
| 15 | **Agreed:** the check disables `admin`, then re-enables it |
| 19 | **Agreed:** Task 1 lands on `main` first, then init-secrets runs there |
| 20 | **Agreed:** a 15-minute window, with the people who rely on xstockstrat's alert mail told first. The owner sets the time when P5 runs |

## Decisions (recommended, adopted 2026-11-29; the owner may still overturn any)

| # | Question | Decision (recommended, adopted 2026-11-29; owner may still overturn) | Basis |
|---|---|---|---|
| 1 | Is the SSO-capable pair already running on the edge, with the env admin imported as `admin`? | **Yes, confirm in Task 0 Step 2.** Check that the running digests match `versions.yml:19-20` and that `commsgun-ui` logs `ADMIN_PASSWORD is ignored: users exist`. If not, run deploy #0 (no code change) first and check the same. | Assumption 1; `ui/src/hooks.server.ts:15`; `commsgun.md:165-170` |
| 2 | Where do the fixed addresses live? | Two inventory vars in `main.yml`, `commsgun_api_address: 172.16.200.10` and `commsgun_smtp_address: 172.16.200.26`. Each has four consumers (compose, `api.env`, the Authelia notifier, the Gatus probe; the API one also feeds the CI test). The subnets and `ip_range`s stay literal in `compose.yml.j2`, their only consumer. Tests pin all six values to the spec. | Spec § 5 row (`:252`); How to Act 2 (no drift between four copies) |
| 3 | SMTP PKI: key names, lifetimes, CA key, certificate name? | One set, created whole, in the `db_tls_*` shape (`init_secrets.py:99-101,204-213`): `commsgun_smtp_tls_ca_crt`, `commsgun_smtp_tls_ca_key`, `commsgun_smtp_tls_server_crt`, `commsgun_smtp_tls_server_key`. ECDSA P-256, CA 10 years, leaf 3 years (`issue()`, `:183-198`), SAN and CN `smtp.commsgun.invalid` (new var `commsgun_smtp_tls_server_name`; `.invalid` as `authelia@ldap.invalid`, `main.yml:140`), `extendedKeyUsage=serverAuth`. Keeping the CA key lets the leaf be renewed without re-trusting a new CA. | Spec § 4.7 (`:187-189`), § 9 (`:300`); commsgun spec 12.8 TLS (`:817-820`) |
| 4 | How do the TLS files reach the containers, and what restarts them? | commsgun-api mounts `./commsgun/smtp-tls:/smtp-tls:ro`: `server.crt` (`0444`) and `server.key` (`0400`), owned by uid 10001, so `SMTP_TLS_CERT_FILE=/smtp-tls/server.crt` and `SMTP_TLS_KEY_FILE=/smtp-tls/server.key`. Authelia gets `./authelia/config/certs/commsgun-smtp-ca.crt` (`0644`) through its existing `/config` mount, with `certificates_directory: /config/certs`. Each service gets an unconditional hash-compare restart: commsgun-api over its two files; Authelia's existing task extends to `configuration.yml` plus `certs/*`. | commsgun 12.8 reads the files once at start (`:817-819`); spec § 4.8 (`:199-201`); EDGE-04 |
| 5 | The SMTP Gatus probe: plain TCP, as § 4.9 says, or STARTTLS with a certificate-expiry condition? | **STARTTLS:** `starttls://{{ commsgun_smtp_address }}:9203`, `client.insecure: true` (private CA), `[CONNECTED] == true`, `[CERTIFICATE_EXPIRATION] > 720h`. Authelia runs `disable_startup_check: true`, so an expired leaf would fail every reset email silently. Amend § 4.9 in the same PR. If the owner keeps TCP, use `tcp://…`, `[CONNECTED] == true`, and put the leaf's expiry date in `secrets/README.md`. Either way, each probe adds one `smtp session` log line a minute. | Spec § 4.9 (`:208`), § 9 (`:302`); Gatus `starttls` scheme `TODO(verify)` on v5.38.0 (Task 11 Step 5 proves it green) |
| 6 | Probe names, and which probe keeps the `*.private` certificate-expiry check? | `commsgun-ui-private` becomes **`commsgun-ui-public`**: group `public`, `<<: *public`, `https://{{ commsgun_ui_public_hostname }}/healthz`, `[STATUS] == 200`, `[CERTIFICATE_EXPIRATION] > 336h`. Add **`commsgun-smtp`**, group `edge`, `1m`. No other probe changes: removing `commsgun-ui-private` leaves the `*.private` wildcard's expiry check on `lldap-private` (`gatus-config.yaml.j2:145-152`), which already satisfies `test_each_wildcard_certificate_has_an_expiry_check`. | `gatus-config.yaml.j2:126-152`; `gatus-config-test.py:91-95`; EDGE-10 (endpoints, not external-endpoints) |
| 7 | How is `AUTH_MODE` delivered? | An inventory var `commsgun_auth_mode` (default `local`), rendered into `api.env` and asserted to be one of `local`/`oidc`/`both`. Each switch is a one-line PR plus **deploy**, with no app login. | Spec § 3 "Switching mode without a login" (`:94-95`); commsgun 12.2 (`:655-656`); Rule 5 |
| 8 | Is the mode sequence three deploys? | Yes. **#1 `local`:** the move, the zones, the SMTP path and the notifier, all proven before any password POST is accepted outside `local`. **#2 `both`:** link. **#3 `oidc`:** steady state. The zones are therefore live and proven (Task 11 Step 7) before the first `both`. | Spec § 4.3 cutover gate (`:136-137`); P2 Task 3 then Task 5 |
| 9 | What does "old private name 404" mean once EDGE-07 is undone? | Two observations, both required. (a) From a tailnet device, `commsgun.private.<domain>` no longer resolves: its split-horizon record is gone and the zone has no public records (`Caddyfile.j2:384`). (b) Pinned with `curl --resolve` to the edge's tailnet IPv4, Caddy answers `404` (the site's catch-all, `Caddyfile.j2:452-454`). | Spec § 10 P5 (`:317`); `roles/tailscale/tasks/main.yml:77-88` |
| 10 | Caddy rate limits and body cap on the new handle? | Three zones: `commsgun_general` (`ratelimit.general`), and `commsgun_login` plus `commsgun_login_hourly` on `method POST`, `path /login /account` (`ratelimit.login`, `ratelimit.login_hourly`). The general zone is commsgun § 13's "Caddy's per-IP zone for the site" for `/auth/callback` and `/auth/link` (`:927`). **No body cap**, as P2 Q2 decided for the confirm POST. | Spec § 4.3 (`:139`); commsgun 12.3 (`:675-681`); `main.yml:59-69`; P2 Q2 |
| 11 | Add a `verify.yml` step for the newly public host? | **Yes**. In the `external` job: `/healthz` answers 200 with a publicly trusted certificate; 6× `POST /login`, sequentially, ends in `429`; `commsgun.private.<domain>` pinned with `--resolve` to the reserved IP gives `000` (as the lldap check does, `verify.yml:118-120`; proves it is not public, not the 404). In the `tailnet` job: the 404 itself, over the deploy key's SSH to the edge (`tag:deploy` holds `tag:edge:22` only, `policy/policy.hujson:73`), with `curl --interface <edge tailnet IP> --resolve commsgun.private.<domain>:443:<edge tailnet IP>`, so Caddy sees a tailnet source and answers its catch-all `404`. This is the internet-exposure proof on the real edge. P2 Q3 declined a step only for a path added to an existing host. | `verify.yml:106-130` (the P1 SSO step); spec § 4.9 P1 bullet |
| 12 | What are the `authelia` app's channels, limits and sender? | Email only, `per_minute: 5`, `per_day: 30`, `smtp_submission: true`, `send_window_seconds: 3600`, no `sms`, since an SMTP-only app never sends SMS. Sender `Authelia <auth@natanddavehouse.com>`, if `natanddavehouse.com` is the Resend-verified domain (the owner confirms; existing senders are in SOPS only). Every app's daily email limits then sum to 135 against the provider's 100; that excess is accepted residual 7 (commsgun § 13 `:952-953`). | Spec § 5 (`:252`), § 9 (`:305-306`); `commsgun.md:48-50` |
| 13 | Where does Authelia's `sender` come from? | From SOPS, rendered as `sender: '{{ edge_secrets.commsgun_senders.authelia.default_sender }}'`, so it cannot drift from the address commsgun allows. commsgun refuses a `MAIL FROM` that is not an allowed sender, and a header `From` that differs, with `550` (12.8 `:828-829`). The value is not secret. `secret_keys.used_keys` sees `edge_secrets.commsgun_senders` (EDGE-08). | Spec § 9 (`:305`) |
| 14 | The exact notifier address and TLS settings? | `address: 'submission://{{ commsgun_smtp_address }}:9203'` (explicit STARTTLS, required), `tls.server_name: '{{ commsgun_smtp_tls_server_name }}'`, `tls.minimum_version: TLS1.2`, `username: authelia`, password `{{ env "EDGE_SMTP_PASSWORD" }}` (the app key), `disable_startup_check: true` at `notifier`. The scheme is `TODO(verify)`: Task 6 proves it against the real listener in CI. | Spec § 9 (`:299-302`); commsgun 12.8 TLS and auth (`:817-823`) |
| 15 | "Disabling a user ends their session": which user? | Disable and re-enable **`admin`** while it holds a live SSO session. That leaves no permanent row (no CLI verb deletes a user) and mirrors smoke's own `admin disable admin` (commsgun constitution, Gotchas). Recovery is the same CLI (`enable`), with no network. | commsgun 12.6 (`:764-772`); spec § 10 P5 |
| 16 | Retire `commsgun_admin_password` (`ADMIN_PASSWORD`) in P5? | **No; a follow-up PR after the P5 record.** It is ignored once users exist. Retiring it touches `init_secrets.py`, the asserts and the tests, so it waits for the import to be proven in Task 0. | Spec § 3 (`:93`: "a later edge change, once the import is proven"); commsgun 12.6 (`:762-763`) |
| 17 | commsgun swallows openid-client errors (`oidc.ts:72,85`). Do we ask for a fix? | **Yes, as a commsgun issue, not blocking P5:** log the error's `code`/`name` (an enumerated value; no message text, URL or token) next to `reason`. P2's only clue was an exception type name. Meanwhile, Task 11 Step 4's in-container probe covers `unavailable`. | P2 lesson 2; commsgun `CLAUDE.md` Rule 4 |
| 18 | Accept that commsgun's CI has no real-dependency coverage, covered on the edge instead? | **Yes.** Edge CI (Task 6) runs the pinned Authelia notifier against the pinned commsgun-api, starts commsgun-ui with the rendered env, checks network isolation and runs `commsgun-admin`. The full OIDC code flow (2FA, consent) runs once, against the deployed portal (Tasks 12–13). | Assumption 15; P2 lesson 1 |
| 19 | `init-secrets` must run on the PR branch, but `production` is restricted to `main`. Which way? | **Land Task 1 on `main` first**, as its own PR (it only adds generators; no role reads the keys yet, so CI is green and nothing deploys), then run **init-secrets** with `fill_missing` on `main`, as P6 does. Tasks 2–9 follow in the main PR. Alternative: lift the `production` restriction for the PR branch for that one run, after reading the branch's `init_secrets.py` and workflow diff, then restore it. | `commsgun.md:113-120`; `docs/runbooks/github-push-token.md` step 1 |
| 20 | When is the planned outage, and who is told? | A stated 15-minute window, announced to whoever runs xstockstrat alert emails. Only commsgun-api and commsgun-ui restart (S26b), bounded by the 30 s `stop_grace_period`. Queued messages survive (`commsgun-data` is kept). A 1-minute probe needs 3 failures to alert (`gatus-config.yaml.j2:19-21`), so expect none. | Spec § 5 (`:252`); L7 |
| 21 | Make `authelia-smtp` `internal: true`? | **No.** The spec does not ask for it, S26 measured a non-internal network, and a host-network probe's reach into an internal network is unverified. The listener binds and STARTTLS + app key are the control (commsgun § 13 `:930`). | Spec § 9 (`:302-304`) |
| 22 | Rehearse `oidc` → `local` in P5? | **No separate rehearsal.** The three mode deploys exercise "switching without a login", and the rollback (a one-line PR + deploy to `both` or `local`) is documented in `commsgun.md`. | Spec § 10 P5 does not list it (`:317`) |
| 23 | Where does the P5 record land? | A follow-up homelab-edge docs PR: the § 10 P5 row "Done <date>", a **P5 record** in spec § 11, and the `sso.md` status. No commsgun PR beyond Q17's issue. | P1/P2 precedent |

**Status 2026-12-01: P5 done** (spec § 10 P5 row, § 11 P5 record, #169). What actually happened, against these decisions and the owner answers above:
- Tasks 1–9 shipped in #160, #161 and #162; `local` (deploy #86), `both` (#167, deploy #87) and `oidc` (#168, deploy #89) passed on the edge.
- **Assumption 6:** without `gw_priority` the enqueue publish reset in CI (run 46363134725); the fallback was not needed.
- **Task 10:** skipped; deploy #86 ran before the baseline was taken.
- **Task 12 Step 6:** `david` was in `commsgun`, so Authelia approved him and the dashboard refused `not_linked`; the owner removed him and the retry got `access_denied`.
- **Task 13 Step 4:** commsgun-ui logs each expected API refusal as `admin api call failed`; the pass is that every line maps to a test step, not a zero count.
- Deploy #88 failed on the PGDG key fetch, unrelated; #89 green.
- **Q16** (`ADMIN_PASSWORD` retirement) and **Q17** (commsgun diagnostics issue, with the Link form shown after linking): handed to a separate session.

## Review Focus

1. **The network recreation.** At deploy #1, the "Start the stack" output must show `edge_commsgun` recreated and `edge_authelia-smtp` created, with no prompt and no hang. Only `commsgun-api`, `commsgun-ui` and `authelia` are recreated. A hang or failure means `docs/runbooks/recovery.md` § "After a deploy that failed part-way" (`:108-122`).
2. **The published port's network.** `127.0.0.1:9200` must reach the listener on `172.16.200.10`, not the `authelia-smtp` endpoint (Assumption 6). Pinned by Task 6 test 0; checked on the edge in Task 11 Step 2.
3. **Admin 9201 reachable from Authelia.** Authelia must reach `172.16.200.26:9203` and nothing else of commsgun-api. Expected (Task 6): from the `authelia` container, `…26:9200`/`…26:9201` are refused and `172.16.200.10` is unreachable.
4. **A secret in a log or a world-readable file.**
   - `commsgun_app_key_authelia` appears only in `api.env` (inside `COMMSGUN_CONFIG`) and `authelia.env`, both `0600`.
   - The TLS key is `0400` and owned by uid 10001.
   - Every task that reads a new key is in a `no_log: true` block.
   - The CI test's log assertions forbid the key, the reset token and the test address in any captured output.
5. **The dead-man and the profiled service.** `edge-deadman` compares `config --services` with `ps --status running --services` (`roles/monitoring/tasks/main.yml:52-54`). If `config --services` lists `commsgun-admin`, the dead-man stops pinging. Task 6 asserts it is not listed.
6. **Origin and XFF.** The new handle must not touch `X-Forwarded-*` (EDGE-02), and it must strip `authelia_session` (spec § 4.3 `:131`). The dashboard answers `400 Bad origin` when `X-Forwarded-Host` ≠ `ORIGIN` (`hooks.server.ts:24-26`). Pinned by Task 3's routing cases.
7. **Locking the owner out in `oidc`.** Deploy #3 merges only after Task 12's link and SSO login pass. Break-glass is a PR + deploy to `both` (sso.md § 8).

## File Structure

| Repo | File | Change |
|---|---|---|
| homelab-edge | `scripts/init_secrets.py`, `scripts/init-secrets-test.py` | `commsgun_app_key_authelia` in `GENERATED`; the SMTP TLS set (Q3), created whole by `fill_missing` |
| homelab-edge | `inventories/prod/group_vars/all/main.yml` | `commsgun_ui_public_hostname`, `commsgun_api_address`, `commsgun_smtp_address`, `commsgun_smtp_tls_server_name`, `commsgun_auth_mode`; `commsgun_apps` gains `authelia`; the `commsgun` client redirect uses the var. Task 8 removes `commsgun_ui_private_hostname` |
| homelab-edge | `roles/stack/templates/commsgun-config.json.j2` | per-app `smtp_submission`, `send_window_seconds` when defined (CG-08) |
| homelab-edge | `roles/stack/templates/Caddyfile.j2` | `@commsgun_ui` under `*.public`; the `*.private` handle (`:415-419`) removed |
| homelab-edge | `roles/stack/templates/compose.yml.j2` | subnets, fixed addresses, `authelia-smtp`, `extra_hosts`, the TLS mount, `commsgun-admin` |
| homelab-edge | `roles/stack/tasks/main.yml` | env lines, asserts, TLS files, two hash-compare restarts; the `_cert_check` SNI (`:612-614`) |
| homelab-edge | `roles/stack/templates/authelia-config.yml.j2` | `notifier.smtp`, `certificates_directory` (`:59-61`) |
| homelab-edge | `roles/stack/templates/gatus-config.yaml.j2` | `commsgun-ui-public`, `commsgun-smtp`; `commsgun-ui-private` removed |
| homelab-edge | `roles/tailscale/tasks/main.yml` | `_names` loses `commsgun_ui_private_hostname` (`:85`) |
| homelab-edge | `playbooks/verify-tailnet.yml` | the extra-record probe name `:61,86,94` → `status_private_hostname` |
| homelab-edge | `.github/workflows/verify.yml` | the commsgun public step (Q11) |
| homelab-edge | `scripts/commsgun-config-test.py`, `scripts/portal-zones-test.py`, `scripts/gatus-config-test.py`, `scripts/authelia-config-test.py`, `scripts/caddy-routing-test.sh`, `scripts/sso-stack-test.py` | RED/GREEN for each task |
| homelab-edge | `docs/runbooks/commsgun.md`, `docs/runbooks/sso.md`, `docs/runbooks/alerts.md`, `docs/decisions.md`, `secrets/README.md`, `docs/context-constitution.md` | Teardown (Task 9) |
| homelab-edge | `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md`, `docs/runbooks/sso.md` | § 4.9 amendment if Q5 is STARTTLS (Task 9); the P5 record (Task 14, a follow-up PR) |
| commsgun | none (read-only) | Q17: an issue only |

---

### Task 0: Gates (no repo change)

- [x] **Step 1 (G1, G2, § 13 order):** established from the code and history; see Assumptions 1–3.
- [ ] **Step 2 (Q1): the running pair and the import.** On the edge:

  ```sh
  C='sudo docker compose -f /opt/edge/compose.yml'
  $C images commsgun-api commsgun-ui --format json | jq -r '.[] | "\(.ContainerName) \(.ID)"'
  sudo docker inspect --format '{{.Name}} {{.Image}} {{index .Config.Labels "org.opencontainers.image.revision"}}' $($C ps -q commsgun-api commsgun-ui)
  $C logs --no-color commsgun-ui | grep -c 'ADMIN_PASSWORD is ignored: users exist'
  ```

  Pass:
  - both revision labels are `ba56f28…`;
  - the count is ≥ 1;
  - signing in at `https://commsgun.private.natanddavehouse.com/login` as `admin` works, with the password the owner holds (SOPS or the last `reset-password`, `commsgun.md:171-182`). Record only "works".
- [ ] **Step 3 (people):** in lldap's UI, `david_admin` is in `sso_people` and `commsgun`, and `david` is in `sso_people` and not in `commsgun`. Pass: the last deploy's "Sub reconcile summary" shows `mismatched: []`.
- [ ] **Step 4 (subnets free):** on the edge:

  ```sh
  sudo docker network inspect $(sudo docker network ls -q) --format '{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{end}}'
  ip -4 route
  ```

  Pass: nothing in `172.16.200.0/27`, and `edge_commsgun` shows today's unpinned subnet (record it).
- [ ] **Step 5 (owner):** the sender domain is confirmed (Q12, Owner answers). Before Task 1, set the outage time and tell whoever relies on xstockstrat's alert mail (Q20). Review the decisions the plan marks as worth a look (Q3, Q5, Q12, Q14, Q15, Q19, Q20). An overturned decision changes the task its row names before work starts.

---

### Task 1 (homelab-edge): the authelia app key and the SMTP TLS set

**Files:** `scripts/init_secrets.py`, `scripts/init-secrets-test.py`.

**Interfaces — Produces:** `GENERATED["commsgun_app_key_authelia"]` = `token_urlsafe(36)` (with the other commsgun keys, `:80-83`), and `SMTP_TLS_KEYS = [f"commsgun_smtp_tls_{n}_{k}" for n in ("ca", "server") for k in ("crt", "key")]`.
- `smtp_tls_pki()` is a CA (`/CN=homelab-commsgun-smtp-ca`, 3650 days) plus `issue(ca, key, name, f"subjectAltName=DNS:{name}\nextendedKeyUsage=serverAuth")`, with `name = inventory_var("commsgun_smtp_tls_server_name")`.
- `fill_missing` creates the set when all four keys are absent, and refuses with "holds only part of the set" when some are present.
- `main()` (overwrite) includes it.

- [ ] **Step 1: Failing tests** in `init-secrets-test.py`:
  - `test_the_authelia_app_key_is_generated_like_the_other_app_keys`: 48 URL-safe characters.
  - `test_fill_missing_creates_the_smtp_tls_set_whole`: from a file holding none of the four, all four appear; existing keys unchanged.
  - `test_fill_missing_refuses_part_of_the_smtp_tls_set`.
  - `test_the_smtp_server_cert_chains_to_its_ca_and_names_the_notifier_server_name`:
    - `openssl verify -CAfile ca.crt -verify_hostname smtp.commsgun.invalid -purpose sslserver server.crt` exits 0;
    - `openssl x509 -noout -ext subjectAltName` shows exactly `DNS:smtp.commsgun.invalid`;
    - the key is an EC P-256 PEM that matches the certificate (`openssl pkey -pubout` equality).
- [ ] **Step 2: Run** `python3 scripts/init-secrets-test.py` (the `secrets` job, `ci.yml:95-103`). Expected: four FAIL. Push the test-only commit, wait for the run.
- [ ] **Step 3: Implement**, reusing `issue()` (`:183-198`). Add `commsgun_smtp_tls_server_name: smtp.commsgun.invalid` to `main.yml` next to the commsgun block (Q3).
- [ ] **Step 4: Run** again. Expected: PASS; the `lint` job is green (no role reads the keys yet).
- [ ] **Step 5: Commit** `feat(sso): generate commsgun's authelia app key and the SMTP TLS set`. Open it as its own PR to `main` (Q19), CI green, merge.
- [ ] **Step 6 (owner, Q19):** run **Actions → init-secrets** on `main` with `fill_missing`. Pass: the bot commit's message lists exactly `commsgun_app_key_authelia` and the four `commsgun_smtp_tls_*` keys. Then add the sender (Q12) on the main P5 branch, rebased on that commit:

  ```sh
  git pull
  sops set secrets/edge.sops.yaml '["commsgun_senders"]["authelia"]' '{"senders": ["Authelia <auth@natanddavehouse.com>"], "default_sender": "Authelia <auth@natanddavehouse.com>"}'
  git add secrets/edge.sops.yaml && git commit -m "commsgun: senders for authelia" && git push
  ```

---

### Task 2 (homelab-edge): inventory and the commsgun config

**Files:** `inventories/prod/group_vars/all/main.yml`, `roles/stack/templates/commsgun-config.json.j2`, `scripts/commsgun-config-test.py`, `scripts/authelia-config-test.py`, `scripts/portal-zones-test.py`.

**Interfaces — Produces:**
- `commsgun_ui_public_hostname: "commsgun.{{ public_zone }}"   # the dashboard's ORIGIN`;
- `commsgun_api_address: 172.16.200.10`, `commsgun_smtp_address: 172.16.200.26`, `commsgun_auth_mode: local` (Q2, Q7);
- the `commsgun_apps` entry `{id: authelia, key: commsgun_app_key_authelia, smtp_submission: true, send_window_seconds: 3600, channels: {email: {per_minute: 5, per_day: 30}}}` (Q12);
- client `commsgun` `redirect_uri: "https://{{ commsgun_ui_public_hostname }}/auth/callback"`;
- the JSON template emits `,"smtp_submission":true,"send_window_seconds":3600` after `channels` only when defined.

`commsgun_ui_private_hostname` stays until Task 8.

- [ ] **Step 1: Failing tests:**
  - `commsgun-config-test.py`:
    - `test_the_authelia_app_submits_by_smtp_only`: rendered JSON app `authelia` has `smtp_submission: true`, `send_window_seconds: 3600`, `channels` == `{"email": {...5, 30, senders, default_sender}}`;
    - `test_other_apps_carry_no_smtp_keys`;
    - `test_the_fixed_addresses_are_the_spec_values`: `.10` and `.26`;
    - `test_names_ports_and_body_cap` also asserts `commsgun_ui_public_hostname == f"commsgun.{public_zone}"`.
  - `portal-zones-test.py` `test_zone_and_tenant_names`: the public name is under the public zone.
  - `authelia-config-test.py` `test_clients_match_the_spec_table`: the `commsgun` redirect equals `https://<commsgun_ui_public_hostname>/auth/callback`.
- [ ] **Step 2: Run** (`lint` job). Expected: those FAIL. Push, wait.
- [ ] **Step 3: Implement.** Keep the other apps' rendering byte-identical: the existing `test_one_line_of_json` and the read-back test must stay green.
- [ ] **Step 4: Run.** Expected: PASS, and `secrets-keys-test.py` is green now that Task 1 Step 6 added the key.
- [ ] **Step 5: Commit** `feat(sso): commsgun's public name, fixed addresses, mode and the authelia SMTP app`.

---

### Task 3 (homelab-edge): Caddy — the public dashboard and its zones

**Files:** `roles/stack/templates/Caddyfile.j2`, `scripts/caddy-routing-test.sh`.

**Interfaces — Produces:** under `*.{{ public_zone }}`, after `@authelia` (`:341-371`) and before the `edge_sites` loop (`:373`):

```
	# The dashboard derives its origin and login rate-limit key from Caddy's default X-Forwarded-*; do not strip them.
	@commsgun_ui host {{ commsgun_ui_public_hostname }}
	handle @commsgun_ui {
		import deny_staging_vm
		rate_limit {
			zone commsgun_general { key {remote_host}; window/events = ratelimit.general; ipv6_prefix 64 }
			zone commsgun_login { match { method POST; path /login /account }; ratelimit.login }
			zone commsgun_login_hourly { match { method POST; path /login /account }; ratelimit.login_hourly }
		}
		reverse_proxy 127.0.0.1:{{ commsgun_ui_port }} {
			header_up Cookie "<the authelia_session regex of :95>" ""
		}
	}
```

The block is shorthand: the real file uses one directive per line, as `public_routes` does (`:152-171`). The `*.private` `@commsgun_ui` handle (`:415-419`) is deleted.

- [ ] **Step 1: Failing tests** in `caddy-routing-test.sh`.
  - Add `cgpub_host={{ commsgun_ui_public_hostname }}` to the render list (`:28`) and `c="https://$cgpub_host"`.
  - Check free loopback aliases first with `grep -n 'interface 127' scripts/caddy-routing-test.sh`, and use free ones outside P6's `127.0.0.11`–`.16` (written `.A`, `.B` and `.C` below; see the P6 overlap note).
  - Move every `cgpriv` dashboard case (`:209-221`, the mixed-case and upstream-down canary cases near `:258-260`, `:331-337`) to `cgpub`, with public expectations.

  Add:
  - `expect "public dashboard"  "200 commsgun-ui GET /login"` from the default client;
  - `expect "public dashboard gets Caddy's X-Forwarded-*, not the client's" "200 commsgun-ui GET /echo-headers xfp=[https] xfh=[$cgpub_host] xff=[127.0.0.1]"` with forged `X-Forwarded-*` request headers;
  - `expect "dashboard login limit (5/min) 429" "200 200 200 200 200 429"`: 6× `POST /login` from `.A`;
  - `expect "/account shares the dashboard login zone" "200 200 200 200 200 429"`: 3× `POST /login`, then 3× `POST /account`, from `.B`;
  - `expect "GET /account is outside the login zone" "200 commsgun-ui GET /account"`: 6× GET from `.C`, checking the last;
  - `expect "POST /auth/link is outside the login zone"`;
  - the `authelia_session` strip loop (`:193`) gains `"commsgun-ui|$cgpub_host|$c/echo-headers|GET"`;
  - `expect "staging VM denied on the public dashboard" "000"`;
  - `expect "old private dashboard name is 404 on the tailnet" "404"` (`$cgpriv_host` with `--interface "$tailnet_ip"`);
  - `expect "public log drops the dashboard's query" …`: the canary address never appears in `public.access.log`.
- [ ] **Step 2: Run** (`caddy` job, `ci.yml:105-131`). Expected: the new public cases FAIL (404 under `*.public`), and the old-name case FAILS (today 200). Push, wait.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the routing test, `yamllint -s .` and `ansible-lint`. Expected: every case PASSES; the CI Gate is green.
- [ ] **Step 5: Commit** `feat(sso): serve the commsgun dashboard on its public name behind the login zones`.

---

### Task 4 (homelab-edge): compose, env files, TLS files, restarts

**Files:** `roles/stack/templates/compose.yml.j2`, `roles/stack/tasks/main.yml`, `scripts/commsgun-config-test.py`.

**Interfaces — Produces:**
- `commsgun-api`:
  - `networks: {commsgun: {ipv4_address: "{{ commsgun_api_address }}", gw_priority: 1}, authelia-smtp: {ipv4_address: "{{ commsgun_smtp_address }}"}}` (`gw_priority` pins the published port and the default route to `commsgun`: Assumption 6; the comment above it states that constraint in ≤ 2 lines);
  - `volumes` gains `./commsgun/smtp-tls:/smtp-tls:ro`.
- `commsgun-ui`: `extra_hosts: ["{{ authelia_public_hostname }}:host-gateway"]`.
- `authelia`: `networks: [authelia, authelia-smtp]`.
- `commsgun-admin`:
  - `<<: *hardening`, then `restart: "no"` (a `run --rm` container must carry no restart policy);
  - `image: {{ commsgun_api_image }}`, `profiles: [admin]`, `read_only: true`, `network_mode: none`;
  - `volumes: [commsgun-data:/data]`, `mem_limit: 96m`, and no `env_file` (the CLI reads only `DATA_DIR`, `api/cmd/commsgun-api/admin.go:52`).
- `networks`:
  - `commsgun: {ipam: {config: [{subnet: 172.16.200.0/28, ip_range: 172.16.200.0/29}]}}`;
  - `authelia-smtp: {ipam: {config: [{subnet: 172.16.200.16/28, ip_range: 172.16.200.16/29}]}}`.
- `api.env` adds `AUTH_MODE='{{ commsgun_auth_mode }}'`, `ENQUEUE_ADDR='{{ commsgun_api_address }}:9200'`, `ADMIN_ADDR='{{ commsgun_api_address }}:9201'`, `SMTP_ADDR='{{ commsgun_smtp_address }}:9203'`, `SMTP_TLS_CERT_FILE='/smtp-tls/server.crt'` and `SMTP_TLS_KEY_FILE='/smtp-tls/server.key'`.
- `ui.env`:
  - `ORIGIN='https://{{ commsgun_ui_public_hostname }}'`;
  - adds `OIDC_ISSUER='https://{{ authelia_public_hostname }}'`, `OIDC_CLIENT_ID='commsgun'` and `OIDC_CLIENT_SECRET='{{ edge_secrets.authelia_client_secret_commsgun }}'`.
- The asserts (`:122-146`):
  - the "present and single-line" loop gains `authelia_client_secret_commsgun` and the four TLS keys (the PEMs are multi-line, so they get their own assert: present, string, and starting with `-----BEGIN`);
  - the length loop gains `commsgun_app_key_authelia` (≥ 32);
  - a new assert requires `commsgun_auth_mode in ['local', 'oidc', 'both']`.
- Inside the `no_log` block, the task "Commsgun SMTP TLS files" writes the directory `{{ edge_root }}/commsgun/smtp-tls` (`0500`, owner `10001`), `server.crt` (`0444`) and `server.key` (`0400`). After "Start the stack", the task "Commsgun SMTP TLS files, on disk and as applied" hash-compares them with `{{ edge_root }}/commsgun/smtp-tls.applied.sha256` and runs `docker compose … restart commsgun-api` on a difference (the shape of `:536-566`).

- [ ] **Step 1: Failing tests** in `commsgun-config-test.py`:
  - flip `test_own_network_shared_with_nobody_else` (`:347-353`) into `test_networks_are_pinned_and_authelia_smtp_holds_only_authelia_and_the_api`: exact IPAM values, `ipv4_address`es, membership;
  - `test_api` (`:328-334`) expects the TLS mount;
  - `test_ui` (`:336-341`) expects `extra_hosts` exactly `["auth.public.<d>:host-gateway"]`;
  - `test_api_env` (`:177-182`) and `test_ui_env` (`:184-189`) expect the exact new lines, and never `OIDC_AUTO_PROVISION`;
  - `test_the_admin_cli_service_has_no_network_and_never_starts_with_the_stack`: `profiles == ["admin"]`, `network_mode == "none"`, `restart == "no"`, no `ports`, no `env_file`, the same image and volume as the API;
  - `test_the_tls_key_is_private_to_uid_10001`: task modes and owner;
  - `test_the_tls_restart_is_an_unconditional_hash_compare`: mirrors `authelia-config-test.py` `test_the_config_restart_is_an_unconditional_hash_compare`;
  - `test_a_mode_outside_the_three_fails`;
  - `test_compose_reads_both_files_back_unchanged` (`:204-224`) keeps passing with the new lines.
- [ ] **Step 2: Run** (`lint` job). Expected: FAIL. Push, wait.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS; `docker compose config` reads the rendered file back.
- [ ] **Step 5: Commit** `feat(sso): pin commsgun's addresses, add authelia-smtp, the TLS files and the admin CLI service`.

---

### Task 5 (homelab-edge): Authelia's SMTP notifier

**Files:** `roles/stack/templates/authelia-config.yml.j2`, `roles/stack/tasks/main.yml`, `scripts/authelia-config-test.py`.

**Interfaces — Produces** (Q13, Q14):

```yaml
certificates_directory: /config/certs
notifier:
  disable_startup_check: true
  smtp:
    address: 'submission://{{ commsgun_smtp_address }}:9203'
    username: authelia
    password: '{% raw %}{{ env "EDGE_SMTP_PASSWORD" }}{% endraw %}'
    sender: '{{ edge_secrets.commsgun_senders.authelia.default_sender }}'
    tls:
      server_name: '{{ commsgun_smtp_tls_server_name }}'
      minimum_version: TLS1.2
```

- `authelia.env` gains `EDGE_SMTP_PASSWORD='{{ edge_secrets.commsgun_app_key_authelia }}'`.
- A task writes `{{ edge_root }}/authelia/config/certs/` (`0755`) and `commsgun-smtp-ca.crt` (`0644`).
- The hash task (`:537-545`) hashes `configuration.yml` and `certs/*` together.
- The sender's single-quoted line is asserted free of `'`, `\`, CR and LF.

- [ ] **Step 1: Failing tests** in `authelia-config-test.py`:
  - `test_the_notifier_is_the_file_notifier_until_p5` (`:224-225`) becomes `test_the_notifier_submits_to_commsgun_over_starttls`, with the exact dict above, rendered;
  - `test_the_sender_is_commsguns_default_sender_for_authelia`;
  - `test_the_ca_is_trusted_from_the_config_mount`;
  - `ENV_NAMES` (`:25`) gains `EDGE_SMTP_PASSWORD`, so `test_env_files_hold_exactly_the_contracted_variables` and `test_no_secret_value_is_rendered_and_every_env_template_is_literal` cover it;
  - `test_the_config_restart_is_an_unconditional_hash_compare` asserts that the hash covers `certs/`.
- [ ] **Step 2: Run** the `lint` job and the `sso` job (`sso-stack-test.py` `validate-config` with the pinned image, `:83-89`). Expected: FAIL. Push, wait.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS, and `validate-config` exits 0 (the warnings about custom scopes stay as in S20).
- [ ] **Step 5: Commit** `feat(sso): Authelia sends through commsgun's SMTP listener`.

---

### Task 6 (homelab-edge): S16 and the real-dependency checks in CI (L1)

**Files:** `scripts/sso-stack-test.py` (the `sso` job, which has Docker; `ci.yml:133-145`).

**Interfaces — Produces:** the stack under test is the rendered `compose.yml` with `lldap`, `authelia`, `commsgun-api` and `commsgun-ui`, all on their pinned images and pinned networks.
- Their env files are rendered by the deploy's own tasks, with test secrets and a fresh `smtp_tls_pki()`.
- One test-only override: `providers.email.name = "fake"` plus `COMMSGUN_ALLOW_FAKE=1` (`api/internal/config/config.go:301-303`), so nothing leaves the runner.
- The app list, including `authelia` with `smtp_submission`, is the edge's own rendering, which also proves CG-08 (unknown fields are refused).

- [ ] **Step 1: Failing tests**, each written to show the failing output in the CI log:
  0. `test_the_enqueue_publish_and_the_admin_path_reach_the_commsgun_network_listeners` (Assumption 6). With the pair up on the rendered, pinned networks:
     - `curl -fsS http://127.0.0.1:9200/healthz` from the runner host answers 200 (the publish lands on the `.10` listener);
     - `curl -fsS http://172.16.200.10:9201/healthz` from the runner host answers 200 (the host-network path Gatus and Caddy use);
     - `commsgun-ui` becomes healthy, which needs `API_BASE_URL` → admin 9201 (its start-up import, U1 amended);
     - `docker inspect` shows the container's default gateway on `edge_commsgun` (`172.16.200.1`).

     **RED first:** push this test against a Task 4 rendering **without** `gw_priority`, and wait for the run. If it fails, the ordering bites and `gw_priority` is the fix (GREEN with it). If it passes without it, record that in the PR and keep `gw_priority` anyway: the pass then depends on name ordering, which a future network rename would silently flip. If it fails **with** `gw_priority`, apply the Assumption 6 fallback in Task 4 and re-run.
  1. `test_authelia_reset_mail_is_accepted_by_commsguns_listener_over_starttls` (S16).
     - Create `p5-mail` in `sso_people` (`add_person`, `:256`).
     - `POST /api/reset-password/identity/start {"username":"p5-mail"}` with `Host: auth.public.<d>` and `X-Forwarded-Proto: https`.
     - Within 30 s, commsgun-api logs an `"msg":"smtp session"` line with `"outcome":"authenticated"`, `"app":"authelia"`, `"queued":1`, `"refused":0`, `"defects":0`, `"last_reply":250`. The test selects that line; the preceding `"outcome":"starttls"` line of the same connection (`server.go:195-196`) is expected and not a failure.
     - Authelia logs no notifier error.
     - Neither log holds the test address or the key.

     A `250` from `DATA` proves STARTTLS (no AUTH before it), `AUTH PLAIN` as `authelia`, the header `From` matching `MAIL FROM`, and a `Message-ID` present (commsgun 12.8 reply table, `:851-864`).
  2. `test_the_listener_refuses_mail_and_hides_auth_before_starttls`. From the runner host, Python `smtplib` to `172.16.200.26:9203`: `has_extn("auth")` is false before TLS, and `MAIL FROM` answers `530`. Then `openssl s_client -starttls smtp -connect 172.16.200.26:9203 -servername smtp.commsgun.invalid -verify_hostname smtp.commsgun.invalid -CAfile ca.crt -verify_return_error </dev/null` reports `Verify return code: 0 (ok)` and `TLSv1.2` or later.
  3. `test_authelia_reaches_only_the_smtp_port_of_commsgun`. From the `authelia` container (busybox `wget`, `-T 3`): `172.16.200.26:9200` and `:9201` are refused, and `172.16.200.10:9201` fails. The SMTP port is proven reachable by test 1.
  4. `test_the_dashboard_starts_with_the_rendered_oidc_env`: `commsgun-ui` becomes healthy, which shows `loadEnv` accepted `OIDC_*` and `ORIGIN`, and the import ran against the API.
  5. `test_the_admin_cli_runs_without_a_network`: `docker compose run --rm -T commsgun-admin admin enable nosuchuser` exits 1 with `no such user`, and no container is left behind.
  6. `test_the_dead_man_does_not_expect_the_cli_service`: `docker compose config --services` does not list `commsgun-admin`, and after `up`, `ps --status running --services` equals it.
- [ ] **Step 2: Run** (`sso` job). Expected, against the Task 4–5 code: if a test passes, record that it passes; any FAIL is the finding the test exists for. Push, wait. (These tests guard real-system behaviour more than new code, so "RED" here means "would fail on a wrong scheme, CA, name, sender or bind".) Then prove that each would fail: a scratch commit that sets `tls.server_name` to `wrong.invalid` must turn test 1 red with a notifier TLS error in Authelia's log. Revert it.
- [ ] **Step 3: Fix** whatever the run exposes, in the task that owns the file (most likely the Q14 scheme).
- [ ] **Step 4: Run.** Expected: seven PASS.
- [ ] **Step 5: Commit** `test(sso): Authelia's notifier against the pinned commsgun listener (S16 in CI)`.

---

### Task 7 (homelab-edge): Gatus and verify

**Files:** `roles/stack/templates/gatus-config.yaml.j2`, `scripts/gatus-config-test.py`, `.github/workflows/verify.yml`.

**Interfaces — Produces** (Q5, Q6, Q11):
- `commsgun-ui-public`;
- `commsgun-smtp`: `url: starttls://{{ commsgun_smtp_address }}:9203`, `client: {insecure: true, timeout: 10s}`, `[CONNECTED] == true`, `[CERTIFICATE_EXPIRATION] > 720h`, `alerts: [{type: ntfy}]`;
- `commsgun-ui-private` is removed;
- a `verify.yml` `external` step, "commsgun dashboard - public, login limited; old private name not public", and a `tailnet`-job step, "Old commsgun private name answers 404 on the tailnet".

- [ ] **Step 1: Failing tests:**
  - replace `test_the_private_dashboard_name_is_probed_over_the_tailnet` (`:129-133`) with `test_the_dashboard_is_probed_on_its_public_name_from_the_internet_resolver`;
  - add `test_the_smtp_listener_is_probed_on_its_fixed_address`;
  - `test_the_private_enqueue_name_is_probed_over_the_tailnet` (`:160-164`) stays unchanged;
  - `test_each_wildcard_certificate_has_an_expiry_check` must still pass (through `lldap-private` for `*.private`).
- [ ] **Step 2: Run** (`lint` job). Expected: FAIL. Push, wait.
- [ ] **Step 3: Implement.** The verify step runs sequentially, from the runner:

  ```sh
  h="commsgun.public.$d"
  curl -fsS "https://$h/healthz" | jq -e '.status == "ok"'
  codes=""; for _ in 1 2 3 4 5 6; do codes+="$(curl -s -o /dev/null -w '%{http_code}' -X POST "https://$h/login") "; done
  echo "6x POST /login -> $codes"; [ "$(echo "$codes" | awk '{print $6}')" = 429 ]
  p="commsgun.private.$d"
  c="$(code --resolve "$p:443:${{ steps.t.outputs.ip }}" "https://$p/healthz")"; echo "old private name from outside -> $c"; [ "$c" = 000 ]
  ```

  The first five are the app's own answer (SvelteKit refuses a form POST without `Origin`); the sixth is Caddy's `429`. Public DNS never had a record for the private name, so an unpinned `curl` proves nothing; the `--resolve` to the reserved IP reaches Caddy, whose `tailnet_only` aborts it (`000`). In the `tailnet` job, after `steps.ts` (`verify.yml:143-144`):

  ```sh
  e="${{ steps.ts.outputs.edge_ip }}"; p="commsgun.private.$(awk '/^domain:/{print $2}' inventories/prod/group_vars/all/main.yml)"
  c="$(ssh -o BatchMode=yes "david_admin@$e" "curl -s -o /dev/null -w '%{http_code}' --max-time 10 --interface $e --resolve $p:443:$e https://$p/login")"
  echo "old private name on the tailnet -> $c"; [ "$c" = 404 ]
  ```

  `TODO(verify)` the SSH user and host-key handling the `tailnet` job's other playbooks use (`playbooks/verify-tailnet.yml`, `backup-now.yml`), and copy them; if the job cannot SSH directly, run the same `curl` as an `ansible.builtin.command` in `verify-tailnet.yml`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(sso): probe the public dashboard and the SMTP listener`.

---

### Task 8 (homelab-edge): EDGE-07 undone for `commsgun.private`

**Files:** `inventories/prod/group_vars/all/main.yml` (`:88`), `roles/tailscale/tasks/main.yml` (`:85`), `roles/stack/tasks/main.yml` (`:612-614`, the `_cert_check` SNI becomes `status_private_hostname`), `playbooks/verify-tailnet.yml` (`:61,86,94` → `status_private_hostname`), `scripts/portal-zones-test.py` (`:44,138,146`), `scripts/commsgun-config-test.py` (`:126,139-143`), `scripts/caddy-routing-test.sh` (keep `cgpriv_host` as a literal `commsgun.{{ private_zone }}` for the 404 case).

- [ ] **Step 1: Failing tests:**
  - `test_both_names_get_split_horizon_records` becomes `test_only_the_enqueue_name_gets_a_split_horizon_record`;
  - `test_private_name_gets_a_record_and_a_certificate_probe` drops commsgun-ui and asserts that the `_cert_check` names `status_private_hostname`;
  - `test_zone_and_tenant_names` asserts that `commsgun_ui_private_hostname` is undefined;
  - add `test_no_role_or_playbook_names_the_old_dashboard_variable` (a `grep` over `roles/ playbooks/ inventories/`).
- [ ] **Step 2: Run.** Expected: FAIL. Push, wait.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** every CI job. Expected: green. `grep -rn commsgun_ui_private_hostname roles playbooks inventories scripts` lists only the routing test's literal and the negative test.
- [ ] **Step 5: Commit** `feat(sso): retire commsgun.private (EDGE-07 undone)`.

---

### Task 9 (homelab-edge): docs (Teardown), then open the PR

**Files:**
- `docs/runbooks/commsgun.md`:
  - § 1: the table shows `commsgun.public.<domain>` and the zones, and states the mode.
  - §§ 1–3: the login and check URLs move to the public name.
  - § 3: the CLI becomes `printf '%s\n' "$PW" | ssh david_admin@edge 'sudo docker compose -f /opt/edge/compose.yml run --rm -T commsgun-admin admin reset-password admin'`, and the "P5 replaces it" sentence (`:186-187`) goes.
  - § 9: the dashboard logs to `public.access.log`.
  - A new § 10 "SSO and the Authelia mail path": the modes and how to switch them (Q7), linking, offboarding with `admin disable`, the `authelia` app, and the TLS set's renewal: the CA key is held only in SOPS, the leaf and CA expiry dates (3 and 10 years from issue), the renewal steps, and the `commsgun-smtp` probe's > 720h expiry alert as the reminder (Q3).
- `docs/runbooks/sso.md`:
  - status line;
  - § 3 step 3: emails arrive by mail;
  - § 8 row "commsgun down": the fallback is a PR that renders the file notifier again, then a deploy;
  - § 9.2 is kept as that fallback, retitled;
  - § 9.9 step 3: commsgun gets the secret from `ui.env` at deploy.
- `docs/decisions.md`: the commsgun entry (`:132-158`) says the dashboard is public (SSO, zones), the admin listener is address-bound, `authelia-smtp` exists, the addresses are fixed, and why the CLI has `network_mode: none`. A new Known trap only if Tasks 6/11 hit one.
- `secrets/README.md`: the five new keys and the senders entry. For the SMTP set, say that the CA key is kept on purpose (to renew the leaf), that `fill_missing` creates the set whole, and where the renewal steps are (Q3).
- `docs/runbooks/alerts.md` (`:8`): the probe names.
- `docs/context-constitution.md`: EDGE-07's evidence list (`commsgun.private` gone), and EDGE-11's commsgun clause (`commsgun_ui_public_hostname`, the fixed addresses and `commsgun-admin` are cross-repo wiring).
- The spec: § 4.9 P5 bullet, if Q5 is STARTTLS.

- [ ] **Step 1:** Make the edits. Do not restate commsgun's spec: link it.
- [ ] **Step 2: Verify (Teardown).** Re-read every touched paragraph against the code. Expected: `grep -rn 'commsgun\.private' docs README.md` lists only historical records (specs, plans, the spec's § 11 records).
- [ ] **Step 3: Commit** `docs(sso): commsgun on its public name with SSO and the SMTP mail path`. Open one PR to `main` with Tasks 1–9, ready for review, with the CI Gate green.

---

### Task 10 (owner): before the merge

- [ ] **Step 1:** announce the window (Q20).
- [ ] **Step 2: Baseline.** Record Task 0 Step 4's `edge_commsgun` subnet, then run the Diagnostics app-side query for the last hour. Pass: no `smtp session` lines (the listener is off today).
- [ ] **Step 3:** queue depth before the window, from the dashboard Overview. Record the counts only.

---

### Task 11 (owner): merge, deploy #1 (`local`), the move and the mail path

- [ ] **Step 1:** CI Gate green on the PR head (`lint`, `secrets`, `caddy`, `sso`). Merge. Run **deploy** from `main` (`tailnet`), then **verify**. Pass: both green, including the Task 7 verify step.
- [ ] **Step 2: The network change (Review Focus 1, S26b).** Read the deploy log's "Start the stack". Then on the edge:

  ```sh
  sudo docker network inspect edge_commsgun edge_authelia-smtp --format '{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{.IPRange}}{{end}}'
  sudo docker inspect --format '{{.Name}}{{range $k,$v := .NetworkSettings.Networks}} {{$k}}={{$v.IPAddress}}{{end}}' $($C ps -q commsgun-api commsgun-ui authelia)
  $C logs --since 30m --no-color commsgun-api | grep '"msg":"listening"'
  ```

  Pass:
  - `edge_commsgun 172.16.200.0/28 172.16.200.0/29` and `edge_authelia-smtp 172.16.200.16/28 172.16.200.16/29`;
  - commsgun-api on `edge_commsgun=172.16.200.10` and `edge_authelia-smtp=172.16.200.26`;
  - authelia on `edge_authelia` and `edge_authelia-smtp`;
  - three listening lines: enqueue `172.16.200.10:9200`, admin `172.16.200.10:9201`, smtp `172.16.200.26:9203`;
  - `curl -fsS http://127.0.0.1:9200/healthz` and `curl -fsS http://172.16.200.10:9201/healthz` on the edge both answer 200 (the publish and the admin path, Review Focus 2).

  Record the outage: the commsgun-api stop and start times from `docker inspect .State` (≤ 30 s stop plus the start).
- [ ] **Step 3: Gatus.** At `https://status.private.natanddavehouse.com`, all of these are green within 5 min: `commsgun-ui-public`, `commsgun-smtp`, `commsgun-api-private`, `commsgun-backlog`, `lldap-private`, and the three `authelia-*` probes. Record any alert the window raised.
- [ ] **Step 4: The back-channel after the pin (Assumption 5).** Run the Diagnostics in-container probe. Pass: `https://auth.public.natanddavehouse.com https://auth.public.natanddavehouse.com/jwks.json`.
- [ ] **Step 5: S16 on the deployed listener.** On the edge, sequentially:

  ```sh
  sudo python3 -c 'import smtplib; s=smtplib.SMTP("172.16.200.26",9203,timeout=10); s.ehlo(); print("auth before tls:", s.has_extn("auth")); print("mail before tls:", s.docmd("MAIL FROM:<probe@invalid>")[0]); s.close()'
  sudo openssl s_client -starttls smtp -connect 172.16.200.26:9203 -servername smtp.commsgun.invalid -verify_hostname smtp.commsgun.invalid \
    -CAfile /opt/edge/authelia/config/certs/commsgun-smtp-ca.crt -verify_return_error </dev/null 2>&1 | grep -E '^(Verify return code|    Protocol)'
  ```

  Pass: `auth before tls: False`, `mail before tls: 530`, `Verify return code: 0 (ok)`, protocol TLSv1.2 or 1.3.
- [ ] **Step 6: A reset email arrives through the listener.**
  1. In `david_admin`'s browser profile, at `https://auth.public.natanddavehouse.com`, press **Reset password** for `david_admin`.
  2. Within 2 min the email arrives at that person's mailbox. Do not use the link; it expires in 1 h.
  3. Run the Diagnostics app-side query.

  Pass:
  - for the reset, a line with `"outcome":"authenticated","app":"authelia","queued":1,"refused":0,"defects":0,"last_reply":250`. Expect other `smtp session` lines around it, which are not failures: one STARTTLS connection logs **two** lines (go-smtp starts a new session after STARTTLS: first `"outcome":"starttls"` for the plaintext part, then `"outcome":"authenticated"`; `server.go:68,195-196`), and the Gatus `commsgun-smtp` probe adds one line a minute (`starttls` or `no_auth`). The pass is the `authenticated` line, timed with the reset;
  - no Authelia notifier error;
  - the dashboard (next step) shows the message as Sent under app `authelia`;
  - the email's `From` is the Q12 sender.

  Record "arrived" and the reply code, never the address or link. This proves the spec § 10 "reset email … over STARTTLS" together with Step 5.
- [ ] **Step 7: The dashboard on its public name, and the zones before any `both` (gate).**
  - Sign in at `https://commsgun.public.natanddavehouse.com/login` as `admin` with the password. Pass: the Overview renders, and `/account` shows no Link form (the mode is `local`).
  - From an off-tailnet client, in a fresh minute:

    ```sh
    u=https://commsgun.public.natanddavehouse.com
    for _ in 1 2 3 4 5 6; do curl -s -o /dev/null -w '%{http_code} ' -X POST -H "Origin: $u" -d 'username=x&password=y' "$u/login"; done; echo
    ```

    Pass: the sixth is `429`. The first five are the app's answer to a wrong login (a `400`-class form failure, or `429` from the UI's own limiter once it trips), which is the app's limiter on top of Caddy's (commsgun 12.3).
- [ ] **Step 8: The old private name (Q9).** From a tailnet device (the Mac):

  ```sh
  dscacheutil -q host -a name commsgun.private.natanddavehouse.com    # Linux: getent hosts …
  curl -s -o /dev/null -w '%{http_code}\n' --resolve commsgun.private.natanddavehouse.com:443:$(tailscale ip -4 edge) https://commsgun.private.natanddavehouse.com/login
  ```

  Pass: no address, then `404`.
- [ ] **Step 9: The CLI shape.** `ssh david_admin@edge 'sudo docker compose -f /opt/edge/compose.yml run --rm -T commsgun-admin admin enable nosuchuser'; echo "exit $?"`. Pass: `no such user`, `exit 1`.

---

### Task 12 (owner): deploy #2 (`both`): link, SSO, refusals, Authelia stopped

Record any connection reset with its step (L5).

- [ ] **Step 1:** a PR setting `commsgun_auth_mode: both`, CI green, merge, **deploy**. Pass: `/login` shows the password form and **Sign in with SSO** (`ui/src/routes/login/+page.svelte:60-65`).
- [ ] **Step 2: Unauthenticated link POST** (P2 lesson 3: verify, don't assume). From any client:

  ```sh
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' -X POST -H 'Origin: https://commsgun.public.natanddavehouse.com' -d decision=confirm https://commsgun.public.natanddavehouse.com/auth/link
  ```

  Pass: `303 …/login?next=%2Fauth%2Flink` (the hook, `hooks.server.ts:44-47`), not `404` and not `204`.
- [ ] **Step 3: Link.** In `david_admin`'s browser profile:
  1. sign in as `admin` with the password;
  2. open `/account`, enter the password, and press **Link SSO**;
  3. at the portal, sign in as `david_admin` again (password and second factor: `prompt=login` + `max_age=1`, `oidc.ts:44-45`) and accept the consent page (`sso.md` § 9.7);
  4. on "You are linking david_admin to admin", press **Confirm**.

  Pass: the browser lands on `/account` with the linked outcome. This is S17 on commsgun: a stale or missing `auth_time` would have been refused at the callback (`oidc.ts:89-93`). On a refusal, read the UI reason (Diagnostics). `token` here most likely means `auth_time` or the signature (Q17).
- [ ] **Step 4: The second link is refused.** Repeat Step 3. Pass: `/account` shows `already_linked` (`ui/src/routes/auth/link/+server.ts:8-11,47`; API `409`, commsgun 12.5 `:736`).
- [ ] **Step 5: SSO login.** Sign out, then press **Sign in with SSO**. Pass: a 200 continue page, then the Overview, signed in as `admin`. The Caddy log shows `GET /auth/callback 200` and no `303` at that step (commsgun 12.4 step 3, `:694-697`).
- [ ] **Step 6: An outsider is refused.** In `david`'s browser profile (not in `commsgun`), press **Sign in with SSO**. Pass:
  - Authelia refuses the authorization (`access_denied`), or the dashboard shows "SSO sign-in failed" with UI reason `token`;
  - `/` then redirects to `/login`.

  Record which of the two happened.
- [ ] **Step 7: Authelia stopped (≤ 2 min, P2 lesson 4).** Run `$C stop authelia`, reload `/login`, sign in with the password, then `$C start authelia`. Pass:
  - the page renders;
  - the password login lands in the app;
  - **Sign in with SSO** while it is stopped gives "SSO is unavailable" (UI reason `unavailable`);
  - `curl -fsS https://auth.public.natanddavehouse.com/api/health` answers after the start.

  Record the interval and the alerts. The three `authelia-*` probes going red is expected.

---

### Task 13 (owner): deploy #3 (`oidc`): steady state and session revocation

- [ ] **Step 1: The password session open before the switch.** Keep a password session open in a second profile, run as `admin` in `both`. Then a PR setting `commsgun_auth_mode: oidc`, CI green, merge, **deploy**. Pass:
  - `/login` shows only **Sign in with SSO**;
  - a password POST gets "Password sign-in is turned off" (`ui/src/routes/login/+page.server.ts:52`);
  - the session opened in `both` is back at `/login` at its next request (commsgun 12.2 `:652-654`).
- [ ] **Step 2: SSO login in `oidc`.** As `david_admin`, **Sign in with SSO**. Pass: lands in the app.
- [ ] **Step 3: Disabling a user ends their session (Q15).** With that SSO session open:

  ```sh
  ssh david_admin@edge 'sudo docker compose -f /opt/edge/compose.yml run --rm -T commsgun-admin admin disable admin'; echo "exit $?"
  ```

  Reload the dashboard. Pass:
  - exit 0, and the reload lands on `/login`;
  - **Sign in with SSO** is refused as `not_linked` (a disabled user gets the same answer, commsgun 12.4 `:693`).

  Then `… admin enable admin`, and sign in with SSO again. Pass: it lands in the app. On `database busy; try again`, run the command again.
- [ ] **Step 4: End state** `oidc`. Gatus is all green, and the Diagnostics show no `defects` and no `admin api call failed`.

---

### Task 14: P5 record (follow-up docs PR, Q23)

Record outcomes only: never a `sub`, email, IP, token, code, link or secret.

- [ ] **Step 1 (homelab-edge, docs PR to `main`).**
  - In the spec, mark the § 10 P5 row "Done <date>" and add a **P5 record** table under § 11, in the P1 record's shape. One row per check from Tasks 6 and 11–13, with the observed output and its consequence, and whether the router reset hit any step.
  - In `sso.md`, update the status line.
  - Open the Q16 follow-up (`ADMIN_PASSWORD` retirement) as its own PR.
  - Verify (Teardown): re-read against the outputs. Open the PR, ready for review.
- [ ] **Step 2 (commsgun, Q17):** the owner opens the diagnostics issue. Nothing is pushed to commsgun from this plan.

## Done when

The § 10 P5 pass condition holds, each part with its output in the Task 1–9 PR (CI) or in the Task 14 record:
- **S16 against the real listener:** in CI (Task 6, tests 1–2) and on the deployed edge (Task 11 Steps 5–6);
- **the P5 Gatus probes green:** `commsgun-smtp` and `commsgun-ui-public` (Task 11 Step 3);
- **a reset email arrives through the SMTP listener over STARTTLS** (Task 11 Steps 5–6);
- **SSO login completes**, in `both` and in `oidc` (Task 12 Step 5, Task 13 Step 2);
- **a person outside `commsgun` is refused** (Task 12 Step 6);
- **in `both` with Authelia stopped, the local login works** (Task 12 Step 7);
- **disabling a user ends their session** (Task 13 Step 3);
- **the old private name gives 404** (Task 11 Step 8, as Q9 defines it).

The gates hold too: G1–G2 and the § 13 order (Assumptions 1–3), and the login zones proven before the first `both` (Task 11 Step 7).

## Not in this plan

- Retiring `commsgun_admin_password` (Q16): a follow-up PR.
- commsgun diagnostics (Q17): a commsgun issue.
- Renewing the SMTP leaf (3 years) or the CA (10 years): written up in `commsgun.md` § 10 (Task 9), not run.
- P3, P4 and P6.
