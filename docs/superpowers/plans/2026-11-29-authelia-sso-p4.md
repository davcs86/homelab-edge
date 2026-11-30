# Authelia SSO P4 (webhooks-mcp cutover) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move webhooks-mcp (`webhooks-mcp.public.<domain>/mcp`) from `AUTH_MODE` `static` through `static+oauth` to `oauth` against the P1 portal. Meet the § 10 P4 pass condition with each check's output in hand. Then retire `MCP_AUTH_KEY` from SOPS, keeping a rollback path.

**Architecture:** The resource server is already built and running. webhooks-mcp PR #17 (`b591e48`) ships `AUTH_MODE`, a JWKS `TokenVerifier` and the protected resource metadata (PRM). Its image is pinned on the edge (`versions.yml:18`) and deployed, in `static` because the edge sets no `AUTH_MODE` (Assumption 1). P1 registered the `webhooks-mcp-claude` client with 5 min access tokens (Assumption 3). So the edge needs three small changes, each its own PR:
- **PR A:** `extra_hosts` on the container; Caddy's `bearer_mcp` also proxies the PRM path; the env file renders `AUTH_MODE`/`OAUTH_ISSUER`/`OAUTH_RESOURCE` together from one inventory variable, set to `static+oauth`.
- **PR B:** the same variable set to `oauth`, which drops `MCP_AUTH_KEY` from the env file entirely.
- **PR C:** `webhooks_mcp_auth_key` retired from the template, `init_secrets.py` and SOPS.

Everything else is owner steps: a real-token check against the deployed Authelia **before** any edge change, the Claude.ai connector moving to `david_claude`, and the refusal checks with the manual PKCE flow. webhooks-mcp needs no code change unless a check finds a bug (then: fix PR there, bump PR here, EDGE-01).

**Tech Stack:** Ansible (Jinja2), docker compose 5.5.1, Caddy 2.11.9 + caddy-ratelimit, Authelia 4.39.28, webhooks-mcp (Python 3.13, MCP SDK, PyJWT, `httpx2`), GitHub Actions (`ci`, `deploy`, `verify`), Claude.ai custom connectors.

**Spec:** `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md`:
- § 1 decision 16 as amended (`:27`: scope only, no allowlist, no client-credentials) and decision 24 (`:35`, one browser profile per account);
- § 4.2 (`:119-124`: edge containers use `extra_hosts: ["auth.public.<domain>:host-gateway"]`);
- § 4.6 (`:160`: `webhooks-mcp-claude`, public PKCE, 5 min access tokens);
- § 4.11 (`:230-235`: revocation is removing `david_claude` from `sso_people`);
- § 5, the webhooks-mcp row (`:251`); § 10, the P4 row (`:316`);
- § 11: S2 (`:363`), S4/S24 (`:365`), S18 (`:399`).

Also `docs/runbooks/sso.md` § 6b (`:121-131`) and § 8 (`:142-153`); `docs/decisions.md` § SSO (`:39-70`) and § Known traps (`:91-103`, `:189-231`); `docs/context-constitution.md` EDGE-01…14. In `davcs86/webhooks-mcp` at `b591e48`:
- `docs/contracts.md` C1 (`:10`), C4 (`:13`), C5 (`:14`), C8 (`:17`);
- design spec § 6.5 (`:204-213`), § 6.7 (`:227-366`), WM-08 (`docs/context-constitution.md:31`);
- `src/webhooks_mcp/config.py`, `mcp_app.py`, `token_verifier.py`, `jwks.py`, `constants.py`.

## Global Constraints

- `CLAUDE.md` binds every task: list your assumptions; make the minimum change; touch only what the task needs; comments state constraints only, in ≤ 2 lines.
  - **Rule 1:** no value the owner has not stated. Every unknown is an **Owner question** below. No task starts before its questions are answered.
  - **Rule 2:** the public surface stays 80/tcp, 443/tcp, 3478/udp. P4 opens nothing. The PRM path is a new path on an existing public name, not a new port.
  - **Rule 3:** no secret in the repo, a log, a PR or a commit message. That covers `MCP_AUTH_KEY`, access and refresh tokens, authorization codes and PKCE verifiers. Rules for the shell:
    - tokens and codes are read with `read -rs`, kept in shell variables, never echoed, and `unset` after the step;
    - a secret reaches `curl` only through stdin (`-H @-` or `--data-binary @-`), never through argv;
    - a token reaches the container only through stdin, never through `-e` or argv.
  - **Rule 4 / EDGE-01:** no pin change is planned. If a check finds an app bug, the fix lands in webhooks-mcp first. The pin then moves through the `bump-webhooks-mcp` PR, never by hand-reformatting the line (`docs/versions.md:17`).
  - **Rule 6:** success is the check's output from this session, pasted into the PR a task names.
  - **Rule 8:** no new name. MCP stays `webhooks-mcp.public.<domain>` (C8; `inventories/prod/group_vars/all/main.yml:81`).
- Edge seams:
  - **EDGE-02:** no `trusted_proxies` or `header_up X-Forwarded-*`. The Caddy change adds one path to the `@mcp` matcher and nothing else. `/mcp` does not read XFF; C5 is the ingest's.
  - **EDGE-04:** the new variables go through the existing `env_file` (`roles/stack/tasks/main.yml:101-114`). Compose recreates the container when the file changes, so there is **no handler**.
  - **EDGE-05:** `extra_hosts` is the only compose change. `<<: *hardening`, `read_only`, the `127.0.0.1` publishes, the literal container ports 9100/9101 and the `webhooks-data` volume are unchanged.
  - **EDGE-11:** the env file is an owner-app contract (C4). `AUTH_MODE`, `OAUTH_ISSUER` and `OAUTH_RESOURCE` are set together and removed together. In `oauth` the file has **no** `MCP_AUTH_KEY` line: `config.py:38-41` refuses a present key, even an empty one (webhooks-mcp PR #17).
  - **EDGE-12:** the zone stays `webhooks-mcp-portal_webhooks_mcp` (`Caddyfile.j2:300`). No new zone.
  - EDGE-03/06/07/08/09/10/13/14 are not touched. EDGE-08 is touched only by PR C, which removes a read.
- Cross-repo contracts (webhooks-mcp `docs/contracts.md`):
  - **C1:** 401 without credentials in every mode, so the Gatus probe stays as it is. In the OAuth modes, also `WWW-Authenticate: Bearer resource_metadata="…"`, 403 for a missing scope, and 503 when no key set fresher than 3600 s can be fetched.
  - **C4:** `OAUTH_ISSUER` is `https:` with no trailing slash, query or fragment. `OAUTH_RESOURCE` has the path exactly `/mcp`.
  - **C8:** the hostnames.
  - **WM-08:** `Bearer ` is an exact, case-sensitive prefix, so every `curl` below sends `Bearer` verbatim.
- Domain: `natanddavehouse.com`, as the owner states it in `docs/runbooks/deploy-compose-app.md:155` (and as the P2 plan used it).
- **Network quirks.** The spec's P1 record (`:398`) has the S15 open finding:
  - The home LAN router (Orbi) resets bursts of new connections. Every owner check below is sequential, never a parallel loop. Record any curl `exit 7` or browser reset together with its step.
  - A cloud session's egress IP rotates per request, so no per-IP rate-limit check can run from a cloud container. P4 plans none: the zone is unchanged. If the owner adds one, it runs from one stable IP (a phone hotspot worked in P2).
- **Tooling.** Cloud sessions have no Docker daemon and no shellcheck. `caddy-routing-test.sh` and the `sso` job run in CI only. TDD RED/GREEN goes through the PR's CI:
  - push the test-only commit, open the PR, **wait for that run to complete**, and copy its FAIL lines into the PR;
  - only then push the fix. `ci.yml` has `cancel-in-progress`, so an early push cancels the RED evidence.

  Commits end with the session's attribution trailers.
- **Deploy and verify are owner steps:** **deploy** from `main` with `tailnet`, then **verify**. Their results can be read through the public Actions API (`https://api.github.com/repos/davcs86/homelab-edge/actions/workflows/deploy.yml/runs`, unauthenticated) or the GitHub MCP tools. No P4 step stops Authelia. If the owner adds one (Q18), the three `authelia-*` Gatus probes go red for that time.
- **Records:** never a `sub`, email, IP, token, code or secret. Record "equal", "refused", status codes and enumerated reasons. `sso_sync.py`'s `unchanged` is a count, not a list.

## Assumptions (each with its basis; the owner may overturn any)

1. **The gate "C1/C4 amended + shipped" is met.**
   - C1 and C4 are amended (`docs/contracts.md:10,13`).
   - PR #17 merged as `b591e48` (2026-11-27). GHCR's tag `b591e488…` resolves to `sha256:919c35d14adfaf7961b2f41f329889db667ef63cd8e7a0ab54f0df7fe2c69a10`, and so does `main`. This was checked anonymously against `ghcr.io/v2/davcs86/webhooks-mcp/manifests/<tag>` on 2026-11-29.
   - The edge pins that digest (`versions.yml:18`, commit `c5e4adb`; `docs/versions.md:17` names `b591e48`).
   - deploy #81 (`b5b108e`, 2026-11-29) succeeded, and `c5e4adb` is an ancestor of it.

   So the 6.7 code is on the edge today, in `static` (`config.py:35`, default). Task 0 Step 1 confirms the running image. (Q1)
2. **`extra_hosts` works from the container's network.** webhooks-mcp declares no `networks:` (`compose.yml.j2:90-100`), so it is on `edge_default`. S18 showed that discovery via `host-gateway` from `edge_default` returns the exact issuer (spec `:399`). Task 3 Step 2 re-proves it from the real container.
3. **No Authelia change is needed.** P1 already deployed the client and the people:
   - `webhooks-mcp-claude`: kind `mcp`, group `webhooks-mcp`, audience `https://{{ webhooks_mcp_public_hostname }}/mcp`, scopes `[webhooks-mcp, offline_access]`, `lifespan: webhooks-mcp` (`main.yml:161-162`);
   - the 5 min access token (`authelia-config.yml.j2:69-75,112-114`; `authelia-config-test.py:147-148`);
   - `david_claude`, created in P1 with only `webhooks-mcp` (spec § 7 `:269`, § 12 `:404`).
4. **The JWT shape matches the verifier.** S2 observed `RS256`, `typ` `at+jwt`, a `kid`, an `scp` array and `aud` from `requested_audience_mode: implicit` (spec `:363`). Those are exactly what `token_verifier.py:53-61,65-81` and `_scopes` (`:20-27`) accept. Task 1 proves it with a real token before any edge change (P2 lesson 1).
5. **Gatus is unchanged.** `webhooks-mcp-portal-requires-auth` expects `POST /mcp` → 401 (`gatus-config.yaml.j2:68-75`), which holds in every mode (C1; design § 6.7 `:299-300`). Spec § 4.9 has no P4 row.
6. **Refusals are visible only as an enumerated reason.**
   - The app logs one JSON line per refused request on stdout at INFO: `mcp auth refused: mode=<m> reason=<missing|invalid|scope|issuer_unavailable>` (`mcp_app.py:247`; `main.py:45-48`).
   - `invalid` covers a bad signature, wrong `iss` or `aud`, expiry, `typ`, `alg` and an unknown `kid`. The verifier returns `None` without a cause (`token_verifier.py:48-97`).
   - A crash inside the verifier is an unhandled exception, a 500 with a traceback in the container log.

   So the diagnostic path is the Caddy log, then the app log, then an in-container probe (§ Diagnostics).
7. **Tokens are accepted until `exp` + 60 s**, not until `exp` (`token_verifier.py:82-86`; `TOKEN_CLOCK_SKEW_SECONDS = 60`, `constants.py:31`). A token minted just before a removal therefore works for up to 6 min. See Q12.
8. **Claude.ai's flow is the one P2 proved.** After a 401 with `resource_metadata`, it fetches the PRM and then the issuer's metadata. It authorizes with the pre-registered client ID (no secret) and sends `resource`, which Authelia honours (S1, spec `:394`). Every authorization shows the consent page (`consent_mode: explicit`, `sso.md` § 9.7).
9. **The PRM fits in the existing per-IP zone.** `webhooks_mcp` allows 120 events/min (`main.yml:65`). A connect costs a handful of discovery requests from Anthropic's egress.
10. **The connector's refresh token stops after the `sso_people` removal.** S24 showed the refresh answering 500 (`The error is unrecognizable`), not `invalid_grant` (spec `:365`). The connector will therefore see a server error, not a clean sign-out.

## Owner answers (2026-11-29)

The owner adopted every recommendation below ("write the plans with their recommendations") and answered these directly:

| # | Answer |
|---|---|
| 6 | **Option B: run Task 1 Step 2 on the owner's Mac**, without `--network`/`--add-host`, so nothing runs on the production host. Fallback A, the throwaway container on the droplet (the P1 S18 shape), applies only if the Mac cannot pull the pinned image. The `host-gateway` path was already proven by S18 |
| 8 | **The Claude.ai connector is the only `MCP_AUTH_KEY` consumer.** Task 0 Step 3 still confirms it from the logs before PR B |
| 10 | **A separate `david_claude` browser profile**, with Claude.ai signed in there, for the connector's OAuth |
| 12 | **The ≤ 6 min bound is acceptable**; the P4 record amends the spec's "within 5 min" wording |
| 15 | **Accepted:** `david_claude` is removed from `sso_people` for Task 6 and added back, keeping `sso-sub` |
| 16, 17 | **Yes:** retire `MCP_AUTH_KEY` in PR C after the P4 record plus 24 h, and drop the mode variable and the static branches with it. Rollback after PR C needs a new key |

## Owner questions (each with a recommendation and its basis; recommendations adopted 2026-11-29 unless the Owner answers say otherwise)

| # | Question | Recommendation | Basis |
|---|---|---|---|
| 1 | Is the P4 gate met by the digest already pinned and deployed (`919c35d1…` = `b591e48`)? | **Yes.** No new webhooks-mcp release is needed for P4. Task 0 Step 1 confirms the running image | Assumption 1 |
| 2 | How does the env file get the mode? | **One inventory variable**, `webhooks_mcp_auth_mode` (`static` \| `static+oauth` \| `oauth`), next to `webhooks_mcp_port` (`main.yml:83`). `OAUTH_ISSUER` is derived from `authelia_public_hostname`, and `OAUTH_RESOURCE` from `webhooks_mcp_public_hostname` + `/mcp` (the client's audience expression). `static` renders neither `AUTH_MODE` nor `OAUTH_*`; `oauth` renders no `MCP_AUTH_KEY` | C4 "set together, removed together"; `config.py:46-52` refuses any `OAUTH_*` in `static`; EDGE-04 |
| 3 | Add a pre-write `assert` that the mode is one of the three? | **Yes**, in the env task, with a `fail_msg` naming the variable only | Otherwise an unknown value passes the deploy and the container exits 2 at start (`config.py:36-37`), and no deploy step checks webhooks-mcp. EDGE-11 already mirrors app start-up checks this way (commsgun, happybabytracker) |
| 4 | Split into PR A (`static+oauth` plus plumbing), PR B (`oauth`), PR C (retire the key)? Or land PR A in `static` and flip it separately? | **A goes straight to `static+oauth`.** `static` plumbing alone proves nothing and costs a deploy | `sso.md` § 6b steps 1–3 |
| 5 | Which paths does the `bearer_mcp` matcher add? | **Only `/.well-known/oauth-protected-resource/mcp`** (built as `/.well-known/oauth-protected-resource{{ site.path }}`), in the same `@mcp` handle, so it shares the per-IP zone, body cap and proxy. Not the root `/.well-known/oauth-protected-resource` and not `/.well-known/oauth-authorization-server`: the app serves neither (`mcp_app.py:207-216`; spec § 6.7 `:303-307`), so both stay Caddy 404s | Spec § 5 row (`:251`); How to Act 2 |
| 6 | Run the pinned image's verifier against the real Authelia **before** any edge change? | **Yes (Task 1).** A one-off `docker run --rm` of the pinned image on `edge_default` with `--add-host …:host-gateway` and the hardening flags. It gets a real `webhooks-mcp-claude` token through stdin and touches no production service. It catches what P2's mocks hid (P2 lessons 1–2) | P2 record: `IndeterminateDatatype` and the `Role -1` decode were found only against real systems |
| 7 | webhooks-mcp's CI tests only against a **stub** issuer (`tests/oauth_fixtures.py:18-20`; design § 6.6 `:225`, § 6.7 Tests `:351`: "no network"). Add a real-issuer check to its CI? | **No.** CI cannot obtain a two-factor token. Tasks 1, 3 and 5 are the real-dependency checks, and their output goes into the PRs | P2 lesson 1 |
| 8 | Which `MCP_AUTH_KEY` consumers exist, and how does today's Claude.ai connector send the key? Which Claude.ai account and browser profile hold it? | **The owner states it.** Task 0 Step 3 also counts the User-Agents on `/mcp` in the retained Caddy logs (up to 30 days, `Caddyfile.j2` `roll_keep_for 720h`). Pass: only `Claude-User` and Gatus | `sso.md` § 6b step 2; spec § 4.6 `:164-166`; `docs/runbooks/sso.md:126-127` |
| 9 | Edit the existing connector or add a new one? | **Add a new one** (e.g. "webhooks-mcp (SSO)") in `static+oauth`, prove it, and remove the old one before PR B | P2 Q10 precedent; a broken edit would leave no working connector |
| 10 | Which browser profile does the connector OAuth run in? | **`david_claude`'s**, with Claude.ai signed in there. In `david`'s profile, Authelia would authorize as `david`, who is not in `webhooks-mcp`, and the policy would refuse | Decision 24 (`:35`); `sso.md:49-50` |
| 11 | What proves refresh? | **One call at T0 + 15 min** with no use since T0 (> 2 access-token lifetimes + skew). A T0 + 2 h 05 min call, as in P2, is optional | 5 min access tokens (§ 4.6); Assumption 7; P2 Q12 |
| 12 | The pass condition says "refused within 5 min". The verifier accepts a token until `exp` + 60 s, so the worst case is **6 min**. Accept 6 min, or shorten the lifespan? | **Accept ≤ 6 min** and amend spec § 4.11 and § 10 wording in the P4 record PR. No code or config change. (Alternative: `access_token: 4m`, an Authelia restart, and a new P1-style check) | Assumption 7; `token_verifier.py:85` |
| 13 | How is a token **without** the `webhooks-mcp` scope obtained? | **Manual PKCE on `webhooks-mcp-claude` as `david_claude` with `scope=offline_access` only.** The audience is implicit, so it is correct, and the scope is missing → expect 403. If Authelia refuses that request, record "not issuable" and rely on webhooks-mcp's CI case: the 403 path is then unreachable in production, which is safe | `main.yml:161-162`; S2 (`:363`: `aud` from implicit mode) |
| 14 | How is a **wrong-audience** token obtained? | **Manual PKCE on `xstockstrat-staging-mcp-claude` as `david`** (already in `xstockstrat-staging`, P2), with `scope=xstockstrat.read` and `resource=…/agent`. `aud` is `…/agent` → expect 401 `invalid_token`. No lldap change | P2 Task 6 Step 3 flow; spec § 7 `:268` |
| 15 | For the removal check, who is removed and how is it undone? | **Remove `david_claude` from `sso_people`** (§ 4.11), run Task 6, then add the group back. Do **not** clear `sso-sub`: this is not an offboarding. No deploy runs during the window. Reconnect the connector if its refresh stays broken after the re-add (unknown: S24 never tested a re-add) | Spec § 4.11, § 8 offboard (`:283-286`); `sso.md` § 9.4 (the reconcile ignores non-members) |
| 16 | When is `MCP_AUTH_KEY` retired (PR C), and what is the rollback? | **After the P4 record PR merges and ≥ 24 h of normal connector use** with no app log line `reason=invalid` that the owner did not cause. Rollback **before** PR C: PR B reverted (`oauth` → `static+oauth`), then deploy. Rollback **after** PR C: revert PR C, run **init-secrets** `fill_missing` (it generates a **new** key: the old one is gone), set `static+oauth`, then deploy. Any static client needs the new key. An image older than 6.7 cannot start without a key | `sso.md:128-129`; design § 6.7 Transition (`:345-349`); `init_secrets.py:79` |
| 17 | After PR C, keep `webhooks_mcp_auth_mode`? | **Remove it**, along with the `static` / `static+oauth` branches: with no key, those modes cannot render. The env file then renders `AUTH_MODE=oauth` and the two `OAUTH_*` lines unconditionally. Rollback is `git revert` (Q16) | How to Act 2; `secret_keys.used_keys` would otherwise keep requiring the key (`scripts/secret_keys.py:29-43`) |
| 18 | Check the live 503 (`issuer unavailable`)? | **No.** It is not in the pass condition. webhooks-mcp's CI covers it, and a live check means stopping Authelia, which ends SSO for every app and turns the three `authelia-*` probes red | `sso.md` § 8 (`:146`); C1 |
| 19 | Fix webhooks-mcp's doc drift? Its design spec still says 6.7 is "specified, not built" (`docs/superpowers/specs/2026-11-11-webhooks-mcp-design.md:6,11-12`), though #17 built it. | **Yes, one docs-only PR in webhooks-mcp after the P4 record:** "built (#17), deployed in `oauth` (P4, <date>)". It needs push access to that repo (this session has read only) | `CLAUDE.md` Teardown; spec § 13 (`:413`) |
| 20 | Add a Gatus probe or a `verify.yml` case for the PRM? | **No.** The routing test pins the route, Task 3 proves it once by hand, and the 401 probe covers liveness | P2 Q3/Q15 precedent; `context-constitution.md:67` keeps its candidate open |
| 21 | Where does the P4 record land? | **A follow-up homelab-edge docs PR**, as in P1/P2: spec § 10 P4 row "Done <date>", a P4 record table under § 11, `sso.md` status line and § 6b | P1/P2 record pattern (spec `:382-400`) |

**Status 2026-11-30 (what actually happened, against these decisions and the owner answers above):**
- **Q6:** the owner skipped the pinned-verifier pre-flight (Task 1 Step 2). The live connector and a decoded real token served as the real-dependency check.
- **Q8:** the connector is the only consumer; it was removed (owner). Task 0 Step 3's log count was not run.
- **Q12:** the spec's "within 5 min" is amended to 6 min (spec § 4.11, § 10 P4 row, `sso.md`); the observed removal-to-refusal time was about 3½ min.
- **Q16/Q17:** the owner retired the key straight after the checks (PR #158), without the 24 h wait recommended here. Rollback now needs a new key. The owner still runs `sops unset secrets/edge.sops.yaml '["webhooks_mcp_auth_key"]'`.
- **Q19:** webhooks-mcp's stale design-spec status is not fixed; this session has read access only there.
- PR A (#154) was deployed from its branch before merge; the P4 record is in the spec (§ 11, #157).

## Review Focus

1. **`MCP_AUTH_KEY` present in `oauth`, or missing outside it.** In `oauth`, a templated-empty line (`MCP_AUTH_KEY=`) makes the container exit 2 (`config.py:39-41`); in `static`/`static+oauth`, a missing or short key does the same (`:42-45`). Expected: the env test renders all three modes and checks that the line is absent in `oauth`, not merely empty.
2. **Issuer or resource drift.** `OAUTH_ISSUER` must be byte-equal to Authelia's discovery `issuer`, with no trailing slash (`jwks.py:94`; the verifier's `iss` compare is exact). `OAUTH_RESOURCE` must equal the client's audience, or every token is refused as `invalid`. Expected: the test checks both against `authelia_public_hostname` and the `webhooks-mcp-claude` audience in `authelia_oidc_clients`, and Task 3 Step 2 checks the deployed values.
3. **A wider public surface.** The PRM path must not open lookalikes (`/.well-known/oauth-protected-resource/mcpx`, `…/mcp/x`), the root PRM, or `/.well-known/oauth-authorization-server`. `deny_staging_vm` must still come first. Expected: the routing cases below.
4. **A secret in argv, a log or the PR.** Expected:
   - the static key goes only from `sops decrypt` to a shell variable to `curl -H @-`;
   - tokens and codes are read with `read -rs` and reach `curl` and the container on stdin;
   - the probe prints booleans and enumerated results only;
   - the PR records status codes and reasons.
5. **The removal window.** The bound is `exp` + 60 s (Q12). The connector sees a 500 on refresh (Assumption 10), and `david_claude` returns to `sso_people` afterwards (Q15).
6. **Rollback stays possible.** Until PR C merges, `static+oauth` is one variable away. After it, rollback needs a new key (Q16).

## File Structure

| Repo | File | Change | PR |
|---|---|---|---|
| homelab-edge | `roles/stack/templates/compose.yml.j2` (`:90-100`) | `extra_hosts: ["{{ authelia_public_hostname }}:host-gateway"]` on `webhooks-mcp` | A |
| homelab-edge | `roles/stack/templates/Caddyfile.j2` (`:296-297`) | `@mcp path {{ site.path }} /.well-known/oauth-protected-resource{{ site.path }}`; the ≤ 2-line comment above it | A |
| homelab-edge | `inventories/prod/group_vars/all/main.yml` (`:83-84`, `:119`) | `webhooks_mcp_auth_mode: static+oauth` (B: `oauth`; C: removed); the `bearer_mcp` comment no longer says "static key" | A, B, C |
| homelab-edge | `roles/stack/tasks/main.yml` (`:101-114`) | mode assert; conditional `MCP_AUTH_KEY` / `AUTH_MODE` + `OAUTH_*` lines (C: the `oauth` lines only) | A, C |
| homelab-edge | `scripts/caddy-routing-test.sh` (after `:162`, and after `:306`) | PRM routed; lookalikes, root PRM and AS metadata 404; staging VM denied on the PRM | A |
| homelab-edge | `scripts/webhooks-mcp-config-test.py` (new), `.github/workflows/ci.yml` (`lint` job, after `:46`) | renders the env file per mode, the compose service and the cross-contract equalities | A, B, C |
| homelab-edge | `scripts/init_secrets.py` (`:79`), `scripts/init-secrets-test.py` (`:85,88,106,165,223-224`), `secrets/README.md` (`:14`), `secrets/edge.sops.yaml` (owner `sops unset`) | key retired | C |
| homelab-edge | `docs/decisions.md` (`:97-99`), `docs/runbooks/onboard-service.md` (`:63`), `docs/runbooks/sso.md` (§ 6b `:121-131`, status `:3`) | static key → OAuth; cutover state | A, B, C, record |
| homelab-edge | `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md` | P4 row done; P4 record; § 4.11 / § 10 bound per Q12 | record |
| webhooks-mcp | `docs/superpowers/specs/2026-11-11-webhooks-mcp-design.md` (`:6-12`) | status: built and deployed (Q19) | docs-only, after the record |
| webhooks-mcp | `src/webhooks_mcp/*` | **only if** a check finds a bug: fix PR (TDD there), then the edge's `bump-webhooks-mcp` PR | conditional |

---

### Task 0 (owner): gates and inventory (no repo change)

- [ ] **Step 1: The running image (Q1).** On the edge:

  ```sh
  sudo docker inspect --format '{{.Config.Image}}' "$(sudo docker compose -f /opt/edge/compose.yml ps -q webhooks-mcp)"
  ```

  Pass: `ghcr.io/davcs86/webhooks-mcp@sha256:919c35d14adfaf7961b2f41f329889db667ef63cd8e7a0ab54f0df7fe2c69a10`.
- [ ] **Step 2: People.** In lldap's UI, `david_claude` is in `sso_people` and `webhooks-mcp` only, and `david` is in `xstockstrat-staging` (needed for Q14). Pass: the last deploy's "Sub reconcile summary" shows `mismatched: []`. Record counts only.
- [ ] **Step 3: Consumers of `/mcp` (Q8).** On the edge, over every retained file (compressed ones included):

  ```sh
  sudo sh -c 'zcat -f /var/log/caddy/public.access.log*' | jq -r 'select(.request.host|test("^webhooks-mcp\\.public\\.")) | select(.request.uri=="/mcp") | (.request.headers["User-Agent"][0] // "-")[0:20]' | sort | uniq -c
  ```

  Pass: only `Claude-User…` and Gatus's agent. Record the agent names and counts, nothing else. Any other agent is a consumer to move before PR B.

---

### Task 1 (owner, before any edge change): a real token through the pinned verifier (Q6)

This proves the app's token check against the deployed Authelia before the Claude.ai connector or the production container is involved (P2 lesson 1). The token lives 5 min: have the Mac shell open first (Q6).

- [ ] **Step 1: Token (Mac, the P1 Q12 flow).** In `david_claude`'s browser profile, with DevTools open and "Preserve log" on:

  ```sh
  v=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | cut -c1-64)
  c=$(printf '%s' "$v" | openssl dgst -sha256 -binary | openssl base64 | tr '+/' '-_' | tr -d '=\n')
  st=$(openssl rand -hex 16)
  echo "https://auth.public.natanddavehouse.com/api/oidc/authorization?response_type=code&client_id=webhooks-mcp-claude&redirect_uri=https%3A%2F%2Fclaude.ai%2Fapi%2Fmcp%2Fauth_callback&scope=webhooks-mcp%20offline_access&state=$st&code_challenge=$c&code_challenge_method=S256&resource=https%3A%2F%2Fwebhooks-mcp.public.natanddavehouse.com%2Fmcp"
  ```

  Open the URL and sign in as `david_claude` (password and second factor). Accept the consent page. Copy `code` from the blocked `claude.ai` redirect. Then:

  ```sh
  read -rs code
  R=$(printf 'grant_type=authorization_code&client_id=webhooks-mcp-claude&redirect_uri=https%%3A%%2F%%2Fclaude.ai%%2Fapi%%2Fmcp%%2Fauth_callback&code=%s&code_verifier=%s' "$code" "$v" \
      | curl -s --data-binary @- https://auth.public.natanddavehouse.com/api/oidc/token)
  AT=$(printf '%s' "$R" | jq -r .access_token)
  b64url() { local s; s=$(tr '_-' '/+'); while [ $(( ${#s} % 4 )) -ne 0 ]; do s="$s="; done; printf '%s' "$s" | base64 -d; }
  printf '%s' "$AT" | cut -d. -f1 | b64url | jq -c '{alg, typ, kid: (.kid|type)}'
  printf '%s' "$AT" | cut -d. -f2 | b64url | jq -c '{iss_ok: (.iss=="https://auth.public.natanddavehouse.com"), aud, scp, ttl: (.exp-.iat), has_sub: has("sub")}'
  printf '%s' "$R" | jq -c '{has_refresh: has("refresh_token"), token_type, expires_in}'
  ```

  Pass:
  - `{"alg":"RS256","typ":"at+jwt","kid":"string"}`;
  - `{"iss_ok":true,"aud":["https://webhooks-mcp.public.natanddavehouse.com/mcp"],"scp":["webhooks-mcp","offline_access"],"ttl":300,"has_sub":true}`;
  - `has_refresh: true`.

  `ttl: 300` proves the 5 min lifespan on the deployed client.
- [ ] **Step 2: The pinned verifier, outside production (owner's Mac, Q6; the droplet only as fallback).** Paste the token with `read -rs AT`. The probe reads the token from the first line of stdin and runs the image's own `JwksTokenVerifier`:

  ```sh
  # in a homelab-edge checkout on main; the pinned digest is the one Task 0 Step 1 saw running
  img=$(grep -o 'ghcr.io/davcs86/webhooks-mcp@sha256:[0-9a-f]*' inventories/prod/group_vars/all/versions.yml)
  docker pull "$img"   # if this is refused, use the fallback below
  { printf '%s\n' "$AT"; cat <<'PY'
  import asyncio, traceback, httpx2
  from webhooks_mcp.jwks import JwksCache
  from webhooks_mcp.token_verifier import JwksTokenVerifier
  ISS = "https://auth.public.natanddavehouse.com"
  async def check(res):
      v = JwksTokenVerifier(ISS, res, JwksCache(ISS, httpx2.AsyncClient()))
      try:
          a = await v.verify_token(t)
          print(res.rsplit("/", 1)[-1], "verified", a is not None, "scope_ok", a is not None and "webhooks-mcp" in a.scopes)
      except Exception:
          traceback.print_exc()
      finally:
          await v.aclose()
  asyncio.run(check("https://webhooks-mcp.public.natanddavehouse.com/mcp"))
  asyncio.run(check("https://webhooks-mcp.public.natanddavehouse.com/wrong"))
  PY
  } | docker run --rm -i \
      --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges --memory 192m \
      --entrypoint python "$img" -c 'import sys; t = sys.stdin.readline().strip(); exec(sys.stdin.read())'
  unset AT R code v c st
  ```

  Fallback A (only if the Mac cannot pull the image): run the same block on the edge, with
  `img=$(sudo grep -o 'ghcr.io/davcs86/webhooks-mcp@sha256:[0-9a-f]*' /opt/edge/compose.yml)` and
  `sudo docker run --rm -i --network edge_default --add-host auth.public.natanddavehouse.com:host-gateway` in place of
  `docker run --rm -i`; the other flags are unchanged. Record which option ran.

  Pass: `mcp verified True scope_ok True`, then `wrong verified False scope_ok False`.
  - A traceback is an app bug, found before production. Stop and open the fix in webhooks-mcp (File Structure, conditional row). Check that the traceback holds no token before pasting it anywhere.
  - `IssuerUnavailable` means the verifier could not reach the issuer: from the Mac, check `curl -fsS https://auth.public.natanddavehouse.com/jwks.json`; in fallback A, the `host-gateway` back-channel is failing, so read the Caddy log (§ Diagnostics) for `/.well-known/openid-configuration` and `/jwks.json` from a private-range source.

  Paste the two output lines and Step 1's three JSON lines into the PR A description.

---

### Task 2 (homelab-edge, PR A): `extra_hosts`, the PRM route, the env file in `static+oauth`

**Files:** the PR A rows of File Structure.

**Interfaces, Produces:**
- `webhooks_mcp_auth_mode` (Q2).
- The env file per mode (blank lines allowed):
  - `static`: `MCP_AUTH_KEY`, `INGEST_BASE_URLS`.
  - `static+oauth`: those two, plus `AUTH_MODE=static+oauth`, `OAUTH_ISSUER=https://{{ authelia_public_hostname }}` and `OAUTH_RESOURCE=https://{{ webhooks_mcp_public_hostname }}/mcp`.
  - `oauth`: the same three lines, with no `MCP_AUTH_KEY` line.
- The PRM path proxied to 9100 under the existing zone.

- [ ] **Step 1: Failing tests.**
  - In `scripts/caddy-routing-test.sh`, after `:162`. Reuse `w`; no new loopback alias is needed, since the zone is 120/min:
    - `expect "webhooks MCP protected resource metadata" "200 wmcp GET /.well-known/oauth-protected-resource/mcp"`;
    - `expect "webhooks MCP metadata lookalike is 404" "404"` on `/.well-known/oauth-protected-resource/mcpx`;
    - `expect "webhooks MCP metadata sub-path is 404" "404"` on `/.well-known/oauth-protected-resource/mcp/x`;
    - `expect "webhooks MCP root metadata is 404" "404"` on `/.well-known/oauth-protected-resource`;
    - `expect "webhooks MCP serves no AS metadata" "404"` on `/.well-known/oauth-authorization-server`.

    After `:306`: `expect "staging VM denied on webhooks MCP metadata" "000"` with `--interface "$staging_vm_ip"`.
  - A new `scripts/webhooks-mcp-config-test.py`, built in the shape of `happybabytracker-config-test.py` (`load_vars`, `find_task`, `render_env` at `:20-68`) with fake secrets:
    - `test_static_renders_the_key_and_no_oauth_variables`;
    - `test_static_oauth_renders_all_three_with_the_key`;
    - `test_oauth_renders_no_key_line_at_all`: no line starts with `MCP_AUTH_KEY`;
    - `test_issuer_is_the_portal_without_a_trailing_slash`;
    - `test_resource_is_the_webhooks_mcp_claude_audience`: equal to that entry's `audience` in `authelia_oidc_clients`, with path exactly `/mcp`;
    - `test_an_unknown_mode_is_refused_before_the_write`: the assert task exists, precedes the copy, and lists exactly the three modes;
    - `test_the_container_reaches_the_portal_through_host_gateway`: rendered compose `services.webhooks-mcp.extra_hosts == ["auth.public.<domain>:host-gateway"]`;
    - `test_the_committed_mode_is_static_oauth`.

    Add a `ci.yml` `lint` step `python3 scripts/webhooks-mcp-config-test.py` after `portal-zones-test.py` (`:46`).
- [ ] **Step 2: RED through CI.** Commit `test(sso): webhooks-mcp OAuth env, host-gateway and metadata route`, push, open PR A (ready for review), and **wait for the run to complete**. Expected:
  - the `caddy` job: FAIL on "protected resource metadata" (got `404`); the other new cases PASS;
  - the `lint` job: the new script fails on every test except `test_static_renders_…`, which already holds.

  Paste the FAIL lines into the PR.
- [ ] **Step 3: Implement.**
  - `main.yml` (inventory): `webhooks_mcp_auth_mode: static+oauth`, with a ≤ 2-line comment: "Contract C4: static | static+oauth | oauth; the OAuth variables and the key follow it in the env file."
  - Task file: an `ansible.builtin.assert` before "Webhooks-mcp secrets", then the conditional lines. Keep `no_log: true`, `mode: "0600"`, no `notify` (EDGE-04), and the unquoted `NAME=value` shape the file has today.
  - Compose: the `extra_hosts` line.
  - Caddy: the matcher and the comment, e.g. "Only {{ site.path }} and its RFC 9728 metadata are public; any other listener on the container is tailnet-only."
  - The inventory comment at `:119` and `onboard-service.md:63`: `bearer_mcp` is "one path and its metadata, behind the app's own auth".
  - `decisions.md:97-99`: protected by the app's `AUTH_MODE` (static key or Authelia tokens, contract C1).
  - `sso.md` § 6b step 1: the variable's name.
- [ ] **Step 4: GREEN.** Push and wait. Expected: every new case PASSES; "every rate-limit zone in Caddyfile is unique" keeps its count (no new zone); `CI Gate` is green. Locally where possible: `yamllint -s .`, `ansible-lint`, and the python tests. Commit `feat(sso): webhooks-mcp in static+oauth with host-gateway and its metadata route`.
- [ ] **Step 5: Teardown.** Re-read every touched doc against the code. `grep -n 'static key' docs/ inventories/ roles/` should list no stale claim. Paste Task 1's output and both CI runs into the PR.

---

### Task 3 (owner): merge A, deploy, prove `static+oauth`

- [ ] **Step 1:** CI Gate green on the PR head. Merge. With the owner's go-ahead, run **deploy** (`main`, `tailnet`), then **verify**. Pass: both green; the Gatus `webhooks-mcp-portal-requires-auth` probe stays green.
- [ ] **Step 2: The deployed env and the back-channel, from the real container.**

  ```sh
  C='sudo docker compose -f /opt/edge/compose.yml'
  $C exec -T webhooks-mcp python -c 'import os; print(sorted(k for k in ("AUTH_MODE","OAUTH_ISSUER","OAUTH_RESOURCE","MCP_AUTH_KEY") if k in os.environ), os.environ["AUTH_MODE"], os.environ["OAUTH_ISSUER"], os.environ["OAUTH_RESOURCE"])'
  $C exec -T webhooks-mcp python -c 'import os, httpx2; i = os.environ["OAUTH_ISSUER"]; d = httpx2.get(i + "/.well-known/openid-configuration").json(); print("issuer_equal", d["issuer"] == i, "jwks_same_origin", d["jwks_uri"].startswith(i + "/"))'
  ```

  Pass:
  - the first command prints all four names, `static+oauth`, `https://auth.public.natanddavehouse.com` and `https://webhooks-mcp.public.natanddavehouse.com/mcp`;
  - the second prints `issuer_equal True jwks_same_origin True`. That is S18 from the webhooks-mcp container itself.
- [ ] **Step 3: Unauthenticated, and the PRM (Mac, sequential).**

  ```sh
  m=https://webhooks-mcp.public.natanddavehouse.com
  curl -si -X POST "$m/mcp" | grep -i -e '^HTTP/' -e '^www-authenticate'
  curl -fsS "$m/.well-known/oauth-protected-resource/mcp" | jq -c '{resource, authorization_servers, scopes_supported}'
  ```

  Pass:
  - `401`, with `www-authenticate: Bearer resource_metadata="https://webhooks-mcp.public.natanddavehouse.com/.well-known/oauth-protected-resource/mcp"`;
  - `{"resource":"https://webhooks-mcp.public.natanddavehouse.com/mcp","authorization_servers":["https://auth.public.natanddavehouse.com"],"scopes_supported":["webhooks-mcp"]}`. There is no trailing slash on the issuer.
- [ ] **Step 4: Both kinds of client (§ 10 P4, first half).**
  - **Static key**, in a homelab-edge checkout:

    ```sh
    export SOPS_AGE_SSH_PRIVATE_KEY_FILE=~/keys/sops_admin
    K=$(sops decrypt --extract '["webhooks_mcp_auth_key"]' secrets/edge.sops.yaml)
    printf 'Authorization: Bearer %s\n' "$K" | curl -s -o /dev/null -w '%{http_code}\n' -X POST -H @- -H 'content-type: application/json' \
      -H 'accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' "$m/mcp"
    unset K
    ```

    Pass: `200`. Also one tool call through the existing static connector (Q8). Pass: it returns.
  - **OAuth:** a fresh token from Task 1 Step 1. Then:

    ```sh
    printf 'Authorization: Bearer %s\n' "$AT" | curl -s -X POST -H @- -H 'content-type: application/json' \
      -H 'accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' "$m/mcp" | jq -c '[.result.tools[].name]'
    unset AT R code v c st
    ```

    Pass: `["list_events","get_event","wait_for_event","mint_webhook_url","list_event_names"]` (C1's tool names). On anything else, follow § Diagnostics before going on.
- [ ] **Step 5:** Paste Steps 2–4 into PR A as a comment (codes, names and booleans only).

---

### Task 4 (owner): the Claude.ai connector moves to `david_claude` (still `static+oauth`)

- [ ] **Step 1 (Q9, Q10).** In `david_claude`'s browser profile, signed in to Claude.ai:
  1. add a custom connector with URL `https://webhooks-mcp.public.natanddavehouse.com/mcp`;
  2. under Advanced settings, set OAuth Client ID `webhooks-mcp-claude` and no secret;
  3. connect, sign in at the portal as `david_claude`, and accept the consent page.

  Pass: the five tools appear, and `list_event_names` returns. Note T0, the time of that call. If the portal succeeds and Claude.ai then says the server "returned an error when connecting", the app refused the token: run the Caddy query (§ Diagnostics) and expect a `Claude-User` `POST /mcp` with `401 … invalid_token` or `403`.
- [ ] **Step 2: Refresh (Q11).** At T0 + 15 min, with no use in between, call `list_event_names`. Pass: it returns with no sign-in prompt. The Caddy log shows a `python-httpx` `POST /api/oidc/token` `200` (the refresh) before the `Claude-User` `POST /mcp` `200`. Optionally, repeat at T0 + 2 h 05 min.
- [ ] **Step 3:** Remove the old static connector (Q9). Pass: from now on, no static client is in use. A forgotten one shows up after PR B as `reason=invalid` lines.

---

### Task 5 (homelab-edge, PR B, then owner): `oauth`

- [ ] **Step 1: RED.** Change `test_the_committed_mode_is_static_oauth` into `test_the_committed_mode_is_oauth`. Push it as PR B's first commit and wait for the run. Expected: that one test FAILS.
- [ ] **Step 2: GREEN.** Set `webhooks_mcp_auth_mode: oauth`. In `sso.md` § 6b, mark steps 1–2 done and step 3's mode switched, with the key still in SOPS until PR C. Push, wait: CI Gate green. Commit `feat(sso): webhooks-mcp in oauth`.
- [ ] **Step 3 (owner):** merge, then **deploy** and **verify**. Pass: both green; the Gatus probe is green.
- [ ] **Step 4: The `oauth` checks (§ 10 P4, second half).** Mac, sequential. Each token comes from Task 1 Step 1's flow with the stated changes, and is `unset` after use.

  | Check | How | Pass |
  |---|---|---|
  | env | Task 3 Step 2's first command | `['AUTH_MODE', 'OAUTH_ISSUER', 'OAUTH_RESOURCE']`, `oauth`; no `MCP_AUTH_KEY` |
  | unauthenticated | Task 3 Step 3 | `401` with `resource_metadata="…/.well-known/oauth-protected-resource/mcp"` |
  | static key retired at the app | Task 3 Step 4, static half | `401`; the app log shows `reason=invalid` |
  | wrong audience (Q14) | as `david`, in `david`'s profile: `client_id=xstockstrat-staging-mcp-claude`, `scope=xstockstrat.read`, `resource=https%3A%2F%2Fxstockstrat-staging.public.natanddavehouse.com%2Fagent`; `curl -si` the token at `$m/mcp` | `401`, `www-authenticate: Bearer error="invalid_token", resource_metadata="…"`; the app log shows `reason=invalid` |
  | missing scope (Q13) | as `david_claude`: `client_id=webhooks-mcp-claude`, `scope=offline_access`; Step 1's payload decode shows `scp` without `webhooks-mcp` | `403`, `www-authenticate: Bearer error="insufficient_scope", scope="webhooks-mcp", resource_metadata="…"`; the app log shows `reason=scope`. If Authelia refuses the authorization, record "not issuable" (Q13) |
  | the connector | `list_event_names` through Claude.ai | returns |

  App log: `sudo docker compose -f /opt/edge/compose.yml logs --since 30m webhooks-mcp | grep -o 'mcp auth refused: mode=[a-z+]* reason=[a-z_]*' | sort | uniq -c`.

---

### Task 6 (owner): a person removed from `sso_people` is refused (Q12, Q15)

Everything here is sequential and one minute apart. Record times as offsets from T_r, never as values from a token.

- [ ] **Step 1:** Get a fresh `webhooks-mcp-claude` token as `david_claude` (Task 1 Step 1). Keep `AT` and `RT=$(printf '%s' "$R" | jq -r .refresh_token)` in the shell, and confirm one `POST /mcp` → `200`.
- [ ] **Step 2:** In lldap's UI, remove `david_claude` from `sso_people` (not from `webhooks-mcp`). Note T_r.
- [ ] **Step 3:**

  ```sh
  for i in $(seq 0 8); do
    printf 'Authorization: Bearer %s\n' "$AT" | curl -s -o /dev/null -w "T_r+${i}m %{http_code}\n" -X POST -H @- -H 'content-type: application/json' \
      -H 'accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' "$m/mcp"
    sleep 60
  done
  printf 'grant_type=refresh_token&client_id=webhooks-mcp-claude&refresh_token=%s' "$RT" \
    | curl -s -o /dev/null -w 'refresh %{http_code}\n' --data-binary @- https://auth.public.natanddavehouse.com/api/oidc/token
  unset AT RT R code v c st
  ```

  Pass: `200` until at most T_r + 6 min, then `401` on every later line (Q12: `exp` + 60 s). The refresh is **not** `200`; S24 predicts `500`. Then, at T_r + 7 min or later, call `list_event_names` through the connector. Pass: an error, not a result (Assumption 10).
- [ ] **Step 3b (if the bound is missed):** a `200` after T_r + 6 min means a refresh succeeded. Read the Caddy log for `POST /api/oidc/token` `200` after T_r, and stop: § 4.11 does not hold.
- [ ] **Step 4: Restore (Q15).** Add `david_claude` back to `sso_people`. Call through the connector. If it still errors, disconnect and reconnect it (Task 4 Step 1). Record which happened. Pass: `list_event_names` returns. `sso-sub` was never touched; the next deploy's reconcile shows `mismatched: []`.

---

### Task 7: the P4 record (docs-only PRs)

- [ ] **Step 1 (homelab-edge, to `main`, Q21):**
  - In the spec, mark the § 10 P4 row "Done <date>" and add a **P4 record** under § 11, in the P1 record's shape: one row per check from Tasks 0–6, with what was observed and the consequence, including any router reset and its step.
  - Amend § 4.11 and the § 10 P4 wording per Q12.
  - In `sso.md`, update the status line (`:3`) and § 6b.
  - Teardown: re-read against the code and the outputs. Open the PR, ready for review.
- [ ] **Step 2 (webhooks-mcp, docs-only, Q19):** the design spec's status lines (`:6-12`) and § 6.7 Transition (`:345-349`) say it is built (#17) and deployed in `oauth` (P4, <date>). This needs push access to that repo.

---

### Task 8 (homelab-edge, PR C): retire `MCP_AUTH_KEY` (Q16, Q17)

Starts only after Q16's wait.

- [ ] **Step 1: RED.** In `webhooks-mcp-config-test.py`:
  - `test_no_mode_variable_remains` (`webhooks_mcp_auth_mode` not in the vars);
  - `test_the_env_file_is_oauth_only`;
  - `test_the_key_is_no_longer_read`: `webhooks_mcp_auth_key` not in `secret_keys.used_keys()`.

  In `init-secrets-test.py`, assert that `webhooks_mcp_auth_key` is not in `GENERATED`, and adjust `:85,88,106,165,223-224`. Push PR C's first commit and wait. Expected: those tests FAIL.
- [ ] **Step 2: GREEN.**
  - Remove the variable, the assert and the `MCP_AUTH_KEY` branch; render `AUTH_MODE=oauth` with the two `OAUTH_*` lines.
  - Remove `init_secrets.py:79`.
  - Remove the key from `secrets/README.md:14`.
  - Update `decisions.md:97-99` and `sso.md` § 6b step 3, with the rollback from Q16.

  CI Gate green. Commit `feat(sso): retire the webhooks-mcp static key`.
- [ ] **Step 3 (owner, on the PR branch):** `sops unset secrets/edge.sops.yaml '["webhooks_mcp_auth_key"]'`, then commit and push. Pass: CI Gate green (`secrets-keys-test.py`: used ⊆ file).
- [ ] **Step 4 (owner):** merge, **deploy**, **verify**. The env file's content is unchanged from PR B, so the container is not recreated. Pass: both green; Task 5 Step 4's "env" and "unauthenticated" rows again; the connector returns.

---

## Diagnostics (any 401/403/5xx in Tasks 1–6)

1. **Classify from Caddy's log first** (P2 lesson 3). The `*.public` log is `/var/log/caddy/public.access.log`, with queries already stripped (`Caddyfile.j2:324-337`). It includes `/jwks.json` and discovery, and prints a source class instead of the address:

   ```sh
   sudo tail -n 3000 /var/log/caddy/public.access.log | jq -r 'select(.ts > (now-1800)) | select(.request.host|test("^(webhooks-mcp|auth)\\.public\\.")) | [(.ts|todate), .request.method, .request.uri, .status, (.request.headers["User-Agent"][0] // "")[0:30], (if (.request.remote_ip|test("^(172\\.(1[6-9]|2[0-9]|3[01])|192\\.168)\\.")) then "edge-container" else "external" end), ((.resp_headers["Www-Authenticate"][0] // "")[0:70])] | @tsv'
   ```

   How to read it:
   - `Claude-User` is Claude.ai's MCP call. `python-httpx` is Claude.ai's PRM/AS discovery and token exchange.
   - An `edge-container` `GET /.well-known/openid-configuration` or `/jwks.json` is webhooks-mcp's key fetch, at most one per 60 s (`constants.py:28`).

   | Seen on `/mcp` | Means | Next |
   |---|---|---|
   | 401, `Bearer resource_metadata=…` without `error=` | no or malformed `Authorization` (`reason=missing`, or `invalid` for a malformed one) | the client's header; WM-08 (`Bearer` exact) |
   | 401, `error="invalid_token"` | token refused: signature, `iss`, `aud`, `exp`+60 s, `typ`, `alg` or `kid` (`reason=invalid`) | step 3, the probe |
   | 403, `insufficient_scope` | valid token without `webhooks-mcp` (`reason=scope`) | the client's scopes and group |
   | 503, no `WWW-Authenticate`, body `issuer unavailable` | no key set within 3600 s and the fetch failed (`reason=issuer_unavailable`) | `edge-container` discovery/JWKS lines; Task 3 Step 2 |
   | 500, no `WWW-Authenticate` | the app's own fault (a crash) | step 2, the traceback |
   | 404 on the PRM | the route is missing (PR A not deployed) or the app is in `static` | Task 3 Step 2 |
   | 429 | Caddy zone `webhooks-mcp-portal_webhooks_mcp`, or Authelia's limiter on `/api/oidc/token` (its own CSP headers, spec `:397`) | wait; sequential calls only |

2. **The app log:** `sudo docker compose -f /opt/edge/compose.yml logs --since 30m webhooks-mcp | grep -e 'mcp auth refused' -e '"level": "ERROR"'`. JSON lines carry the mode and reason only (Assumption 6), and an `exception` field on a crash.
3. **Probe inside the running container** for a full traceback. This is Task 1 Step 2's script, with the token on stdin. Replace the `sudo docker run …` line with:

   ```sh
   sudo docker compose -f /opt/edge/compose.yml exec -T webhooks-mcp python -c 'import sys; t = sys.stdin.readline().strip(); exec(sys.stdin.read())'
   ```

   It shows whether this container, on its own network path, verifies the token.

## Done when

The § 10 P4 pass condition holds, with each part's output in the named PR or the P4 record:
- in `static+oauth`, both kinds of client work: the static key and an Authelia token on `tools/list`, and the connector as `david_claude` with refresh (Task 3 Step 4, Task 4);
- in `oauth`:
  - unauthenticated `POST /mcp` → 401 with `resource_metadata`;
  - wrong audience → 401;
  - no `webhooks-mcp` scope → 403, or "not issuable" (Q13);
  - the static key → 401 (Task 5 Step 4);
- a person removed from `sso_people` is refused within the Q12 bound, and the refresh fails (Task 6);
- the pre-flight real-token check passed before any edge change (Task 1);
- `MCP_AUTH_KEY` is retired after the Q16 wait, with the rollback documented (Task 8).

## Not in this plan

- Any webhooks-mcp code change, unless a check finds a bug (then: fix PR there with TDD, merge, the `bump-webhooks-mcp` PR here, deploy).
- A live `issuer unavailable` check (Q18), Gatus or verify additions (Q20), and a Claude Code or client-credentials client (decisions 16 and 21 as amended).
- The JWKS rotation check at the app (`sso.md:260-261`, `TODO(verify)`). webhooks-mcp refetches on an unknown `kid` (`jwks.py:47-76`, at most once per 60 s), so it is covered by design. It is proven at the first rotation, not here.
- P3 (xstockstrat prod), P5 (commsgun), P6 (happybabytracker).
