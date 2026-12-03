# Hermes Agent + local Ollama — design (2026-11-25, re-specced 2026-12-02)

Status: **draft for the owner's approval, not built.** Hermes Agent (Nous Research) replaces the unwritten "local Ollama +
OpenClaw" plan, which survives only in `policy/policy.hujson` (`tag:llm`, `tag:agent`). Open items: § 12.

Re-specced 2026-12-02 against two changes:
- **SSO is closed** (2026-12-01, `2026-11-23-authelia-sso-respec.md`, the "SSO spec"). Staging runs `oidc`; prod is deferred.
- **The repo is being split** (`2026-11-30-tenant-manifest-design.md` and the four `2026-12-02-*` specs, the "split"). Only
  stage 1 is built. Hermes is built **after stage 6**, in the new repos, and only the spike runs before that (§ 3, § 8).

"Rule N" means this repo's `CLAUDE.md` rules, which the platform's `AGENTS.md` carries after stage 4.

## 1. Intent

The owner wants a personal agent that runs at home and works on xstockstrat for him:
- he chats with it from his phone or desktop;
- it runs **scheduled jobs against xstockstrat** through its MCP and reports the results to him;
- its web dashboard is behind the same SSO login as the rest of the homelab.

A local model handles the scheduled jobs. A cloud model handles chat, where speed and quality matter (owner, 2026-11-24, option B).

## 2. Goals, non-goals, anti-goals

**Goals**
- Hermes reachable in three ways only:
  - the dashboard at `hermes.private.<domain>`, behind Authelia OIDC;
  - a private Discord bot;
  - its own scheduler.
- Scheduled jobs run on Ollama on the UM890 Pro, call the xstockstrat MCP, and post their results to a Discord channel.
- Chat runs on a cloud model through OpenRouter.
- No new public port: rule 2 holds (Discord is outbound only).
- Everything converged by Ansible and pinned (rules 4 and 5). Secrets only in SOPS (rule 3).
- No owner value in a public repo: every Hermes name, ID and address lives in the private config repo (split stage 3).

**Non-goals**
- The catalogue of scheduled jobs. The owner creates jobs at runtime in Discord or the dashboard. The repo holds none.
- Other chat platforms (Telegram is demoted: owner, 2026-11-24; WhatsApp and Slack were rejected, § 4).
- xstockstrat calling Ollama. The existing `tag:xstockstrat → tag:llm:11434` grant stays unchanged, but xstockstrat has no LLM
  caller today (no `ollama`, `11434` or LLM base URL in its tree).
- Granular xstockstrat scopes. Those are xstockstrat feature 363 (§ 11).
- xstockstrat **prod**. Its VM is down and SSO P3 is deferred, so Hermes gets no prod client and no prod MCP entry (§ 8, H4).
- Designing the home-VM tenant kind. That is split stage 5 phase 2. This document only lists what Hermes needs from it (§ 7).
- Building anything in `homelab-edge`. It is archived at stage 6.
- xstockstrat's `local` and `both` modes (owner, 2026-11-29). Hermes signs in to the MCP through Authelia only. While
  staging is in `local` or `both`, its MCP is out of Hermes's reach, and nothing is built for that window.

**Anti-goals** (each of these is a failure, even if everything else works)
- Any way into Hermes that skips both Authelia and the Discord allowlist. This includes the API server (`:8642`), Telegram and
  the WhatsApp bridge.
- Hermes running shell commands on its host with no isolation (`terminal.backend: local`).
- Ollama reachable without a tailnet grant: no LAN listener and no public name.
- An agent able to trade or change strategies before feature 363 ships (§ 6.4, interim guard).

## 3. Decisions

| # | Decision | Basis |
|---|---|---|
| H1 | Hermes Agent replaces OpenClaw. `tag:agent` keeps its name; its tagOwners comment becomes "Hermes Agent VM" | owner, 2026-11-24 |
| H2 | Interfaces: dashboard, Discord, scheduler | owner, 2026-11-24 |
| H3 | **Discord** is the chat app. Reasons: outbound Gateway WebSocket (no public URL), native Approve/Deny buttons, threads, role and user allowlists | owner delegated the pick, 2026-11-24; § 4 |
| H4 | The **API server stays disabled** (`API_SERVER_ENABLED` unset, its default). Telegram, Slack and WhatsApp variables are never set | anti-goal |
| H5 | Topology **A**: LXC container `llm` (`tag:llm`) runs Ollama with the Radeon 780M shared through `/dev/dri`. VM `hermes` (`tag:agent`) runs Hermes in Docker | owner, 2026-11-25; § 4 |
| H6 | Models: chat on **OpenRouter** (`OPENROUTER_API_KEY`). Scheduled jobs pinned to Ollama through Hermes's `cron.model` / `cron.model_provider` (`provider: custom`, `base_url: http://llm.ts.<domain>:11434/v1`) | owner, 2026-11-24/25 (B, "likely OpenRouter") |
| H7 | Hermes's xstockstrat identity is **`david`** for now, on **staging only**, through its own Authelia client `xstockstrat-staging-mcp-hermes`. Prod follows when it runs (H4) | owner, 2026-11-24 / 2026-11-29 |
| H8 | **Interim guard:** the xstockstrat MCP entry in Hermes allows only read tools (`tools.include`) until 363 ships | owner, 2026-11-25 |
| H9 | The dashboard is an Authelia **public PKCE client** `hermes`, gated on a new lldap group **`hermes`** that holds only `david`. Hermes has no allowlist of its own: anyone the identity provider admits is owner-level | Hermes docs (dashboard OIDC: public clients only, no allowlist) |
| H10 | Command sandbox: `terminal.backend: docker`, `docker_network: false`, approvals `manual`, `cron.allow_agent_scheduling: false` | anti-goals |
| H11 | Memory: about 8 GiB for `llm`, 3 GiB for `hermes`, inside the 12 GiB the owner has free (18 GiB is already allocated) | owner, 2026-11-25 (12 GiB free) |
| H12 | **OIDC only.** Hermes never registers with xstockstrat's built-in OAuth server, and no xstockstrat config changes for it | owner, 2026-11-29 |
| H13 | Hermes's MCP tokens keep Authelia's defaults: access 1 h, refresh 30 days. Cutting Hermes off means removing its client and deploying; access ends within 1 h (§ 6.4) | owner, 2026-11-29 |
| H14 | **Spike now, build after split stage 6.** The build lands once, in the new repos (§ 6.0) | owner, 2026-12-02 |
| H15 | Hermes is a **home-VM tenant** (`home-tenant.yml`, registry `home_tenants`), the kind split stage 5 phase 2 designs. Its build waits for that kind | owner, 2026-12-02 |
| H16 | Hermes's manifest is **local to the private config repo**: no source repo, no bump job, the image pin moved by hand | owner, 2026-12-02 |
| H17 | `llm` is **home infrastructure**: a switchable role `llm_host` in `homelab-node-home`, like `db_host`. It is not a tenant | owner, 2026-12-02 |
| H18 | The edge side is **generic platform features driven by instance data**. No `hermes` string, address or ID appears in platform or home code | split stage 3; my call on the shape (§ 6.6) |

## 4. Approaches

**Chat app.**
- WhatsApp is rejected in both forms:
  - Baileys is unofficial: a ban risk, an extra Node bridge, and re-pairing when the session expires.
  - The official Cloud API needs a public webhook, and its 24-hour window fails scheduled deliveries after a quiet day (Graph
    error `131047`).
- Slack is a close second. It also connects outbound only (Socket Mode). It loses on approvals: replies go into threads, which
  block slash commands, so approving means typing `!approve`.
- Discord wins: approvals are buttons.

**Topology.**

| | Shape | Trade-off |
|---|---|---|
| **A (chosen)** | `llm` container plus `hermes` VM, two new roles | Agent and model are isolated from each other; sharing the GPU with a container is reliable; Docker sandboxing gets a real kernel. Cost: two guests and about 0.5 GiB of VM overhead |
| B | One VM with the 780M passed through | iGPU passthrough on the 780M is fragile (reset bug), and one compromise exposes both |
| C | A, but Hermes deployed through the `app-deploy` gate (`apps` group) | That gate exists to deploy an app repo's CI output. Hermes has no app repo |

**Where the code lives** (2026-12-02).

| | Shape | Trade-off |
|---|---|---|
| **Home-VM tenant (chosen, H15)** | Hermes is described by a `home-tenant.yml` and run by the generic home tenant role | One mechanism for every home app. Cost: waits for a kind that has no design yet, and that kind must cover third-party software (§ 7) |
| Bespoke role | `agent_host` in `homelab-node-home`, like `db_host` | Buildable right after stage 6. A second way to run a home app, to be migrated later |
| Its own repo | A seventh repo called from the config repo | Keeps the home repo minimal; one more pinned caller and history scan |

**When.** Building now in `homelab-edge` was rejected: stage 3 would have to pull Hermes's values out of code, and stages 4
and 6 would move it twice. Building after stage 3 in this repo was rejected for the same reason at smaller scale.

**Model split.**
- Rejected: Ollama only. Interactive chat on a 780M with a 64k context window is slow, and tool use is capped by what fits in about 8 GiB.
- Rejected: cloud only. The owner chose B.

## 5. Constraints

- **Hermes floor:** a context window of at least 64,000 tokens for the main model. Docs don't say whether a model pinned to a job
  is held to the same floor (spike HS3). Ollama defaults to 4,096 tokens, so `OLLAMA_CONTEXT_LENGTH=65536` is required.
- **Hardware:** UM890 Pro: Ryzen 9 8945HS, Radeon 780M (`gfx1103`, no official ROCm), shared DDR5.
  - Vulkan is the expected backend (HS1).
  - About 8 GiB for weights plus a 64k cache limits Ollama to roughly 7–8B dense models at 4-bit. The model is chosen after
    measurement (§ 12).
- **Pins:** third-party pins must be at least two weeks old (the pin rule in `versions.yml`'s header, which the platform keeps). Hermes `v0.23.3` (released 2026-11-19)
  qualifies from 2026-12-03. Ollama follows the same rule.
- **SSO:** both gates are met: the portal is deployed and staging has run `oidc` since 2026-11-29. The SSO programme is
  closed, so Hermes is not an SSO phase. It adds two clients and one group to a running portal.
- **Hermes is third-party software**, so the SSO spec's § 3 app contract does not bind it: the 3600 s signing-key rule and
  the `auth_time` checks are not enforced. This is accepted (my call). The guards are the `hermes` group, `two_factor` at
  Authelia and the tailnet-only name.
- **Authelia's client template** renders two shapes through one macro: confidential web clients, and public MCP clients
  with Claude's two callbacks hardcoded. Neither Hermes client fits (§ 6.3, § 6.4). Only tenant clients ask for the
  `groups` claim; Hermes's do not.
- **Split dependencies:** stage 3 (config boundary, `edge_monitors`), stage 4 (platform and config repos), stage 5 phase 2
  (the home-VM tenant kind) and stage 6 (home repo). None is built. Their designs may still change; § 7 is what Hermes
  holds them to.

## 6. Design

### 6.0 Where each part lives after the split

| Part | Repo | Form |
|---|---|---|
| Ollama host | `homelab-node-home` (public) | Role `llm_host`, off by default behind a switch; the Ollama binary pin with the home-only pins |
| Hermes | `homelab-node-edge-config-private` | A local `home-tenant.yml`, its `home_tenants` registry entry, its image pin |
| What runs a home tenant | wherever stage 5 phase 2 puts the generic home tenant role | Not designed here (§ 7.1) |
| Edge support (private site to a home upstream, client shapes, pushed monitor, confined node) | `homelab-node-edge` (public) | Generic, data-driven features (§ 7.2) |
| Every value: names, IDs, addresses, the model list, clients, group, policy, secrets | `homelab-node-edge-config-private` | Inventory, the home section, `policy/policy.hujson`, SOPS |
| Runbook | generic steps in the public repo that owns the code; the owner's notes in the config repo | |

### 6.1 Hosts
- **`llm`** (`tag:llm`): an LXC container like `db`. Debian 13, about 8 GiB, `/dev/dri` bind-mounted. Role `llm_host`
  (H17) installs Ollama pinned by release checksum, as a systemd service:
  - listens on its **tailnet address only** (`OLLAMA_HOST=<tailnet IP>:11434`);
  - `OLLAMA_CONTEXT_LENGTH=65536`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`;
  - the Vulkan switch, as HS1 establishes it.
  - Models are pulled by the role from a list in the instance's home section (name plus digest). A digest that does not
    match fails the run before Ollama serves.
  - The container still initiates nothing on the tailnet. Model downloads go straight to the internet, as the policy comment says.
  - Converged like the DB host: a reusable workflow in the home repo, called from the config repo at a pinned commit.
- **`hermes`** (`tag:agent`): a Debian 13 VM, 3 GiB, 2 vCPU, the host of one home tenant (H15). Its tenant runs one
  compose project:
  - service `hermes` from `nousresearch/hermes-agent:<ver>@sha256:…`, pinned in the config repo;
  - `HERMES_DASHBOARD=1`, dashboard bound to the **tailnet address** on `9119`;
  - named volume `hermes-data` at `/opt/data`;
  - `config.yaml` rendered from the manifest; secrets through `env_file` (EDGE-04 shape).
- **First run** of each guest is a bootstrap over the LAN, as the DB host and app VMs do today. Guest IDs and addresses: § 12.

### 6.2 Hermes configuration (rendered `config.yaml` + `.env`)
- **Main model:** OpenRouter, model name per § 12.
- **Scheduled jobs:** `cron.model_provider: custom` plus `cron.model: <ollama model>` with the Ollama `base_url`.
  - Jobs pinned this way never fall back, so a dead Ollama fails the job loudly instead of silently changing model and cost.
  - No `fallback_providers` are configured.
  - This is not a privacy boundary. Chat (OpenRouter) uses the same xstockstrat MCP, and job output goes to Discord; the owner
    accepted both with option B.
- **Discord:**
  - `DISCORD_BOT_TOKEN` from SOPS;
  - `DISCORD_ALLOWED_USERS` = the owner's ID;
  - `DISCORD_HOME_CHANNEL` = the job-output channel;
  - `DISCORD_REQUIRE_MENTION` left at its default (true);
  - Discord-side settings: the bot is in one private server, "Public Bot" is off, Message Content and Server Members intents are on.
- **Dashboard:**
  - `HERMES_DASHBOARD_OIDC_ISSUER=https://auth.public.<domain>`, `HERMES_DASHBOARD_OIDC_CLIENT_ID=hermes`;
  - `HERMES_DASHBOARD_PUBLIC_URL=https://hermes.private.<domain>`;
  - `dashboard.trusted_proxies` = the edge's tailnet address only;
  - no basic-auth username or password is ever set.
- **Off:** `API_SERVER_ENABLED` unset; no Telegram, Slack or WhatsApp variables.
- **Sandbox:** H10. Hermes reaches the VM's Docker daemon to start sandbox containers (HS8). The **VM is the security boundary**:
  a compromised Hermes gets the VM and its secrets. Tailnet grants confine the VM (§ 6.5).
- **MCP server `xstockstrat-staging`**, the only entry:
  - `url` = `https://xstockstrat-staging.public.<domain>/agent`. SSO P1 check S1 showed the token's audience is this public
    URL, so the tailnet `:9000` address cannot stand in for it (HS5 confirms this from Hermes's side);
  - `auth: oauth`;
  - `tools.include` = the read tools only (H8): every `list_*`, `get_*` and `query_*` tool, plus `screen_symbols`. Write and
    trading tools are excluded, including `set_strategy_live`, `manage_*`, `ingest_signal`, `emit_alert`, `trigger_backfill`,
    `cancel_backfill`, `set_config`, `set_user_metadata`, `admin_set_user_metadata`, `instantiate_template` and `test_formula`.
    The exact list comes from the live tool catalog at build time.
  - **Deferred to H2 (owner, 2026-11-25):** whether `run_backtest`, `run_fundamentals_scan`, `extract_email_content` and
    `extract_website_content` join the list. Until the owner decides, all four stay excluded. Changing it later is a one-line
    edit to the rendered `config.yaml` (§ 12).
  - Its token lives in `hermes-data` (`mcp-tokens/`), obtained once with `hermes mcp login xstockstrat-staging` (HS4).

### 6.3 Dashboard login
- **Authelia client**: `hermes`, public, PKCE S256, group `hermes`, scopes `openid profile email`,
  redirect `https://hermes.private.<domain>/auth/callback`, `consent_mode: explicit` like every other client.
  - This is a third client shape, a public web client: the template gains it. Whether it needs the `web` claims policy
    depends on which claims Hermes reads from the ID token (HS6).
- **lldap:** the instance's group list gains `hermes`. That renders the authorization policy and makes the deploy's
  `ensure` step create the group (SSO decision 26). Its only member is `david`; the admin adds him in the UI.
- **Where it is declared:** by Hermes's manifest if the home-VM kind lets a home tenant declare a client and its group, as
  edge manifests do (§ 7.1 R8). Otherwise in the instance's core client list, beside xstockstrat's.
- **Back-channel:** the `hermes` VM reaches `auth.public.<domain>` over the home WAN, like the xstockstrat VMs (SSO spec
  § 4.2). It needs no tailnet grant. The portal name has no split-horizon, so these requests arrive at Caddy from the home
  WAN address and `deny_agent_vm` (§ 6.6) does not apply to them.
- **Authorization rule:** only `hermes` group members get a token for client `hermes`, the same per-app group pattern as every
  other client.

### 6.4 Hermes as an xstockstrat MCP client
Staging only, through Authelia only (H7, H12).
- **Authelia client** `xstockstrat-staging-mcp-hermes`, in the instance's core client list beside xstockstrat's other
  clients (its group and audience are xstockstrat's, not Hermes's):
  - public PKCE, group `xstockstrat-staging`;
  - scopes **`xstockstrat.read`** and `offline_access`, like the `-ro` clients;
  - audience `https://xstockstrat-staging.public.<domain>/agent`;
  - redirect: Hermes's loopback callback, or the device flow (HS4). The template's MCP shape gains a per-client redirect
    list, so the Claude clients keep their two callbacks and render unchanged.
- **Two guards:** with that scope, 345 FR-7 narrows the token to READ on the server side. `tools.include` (H8) is the second
  guard (my call, in line with the owner's "read access for MCP").
- **Identity:** the token's `sub` is `david`'s, which staging already links to its admin row (P2). Nothing is linked again.
- **xstockstrat side:** no change. Its `ui/oidc.mcp_client_id*` keys only fill the connector card, and Hermes is not listed
  there. That staging accepts a token from a client it does not list is checked first in H2, against the deployed portal
  (the spike's throwaway Authelia is not staging's issuer).
- **Separate client from Claude's**, so removing Hermes's never touches Claude's sessions.
- **Cutting Hermes off (H13):** remove the client from the instance's core client list and deploy. Its refresh then fails, and the
  last access token works for at most 1 h. Authelia 4.39.28 has no token revocation (SSO spec F11). The faster stop is to
  disable `david` in staging, which also cuts off Claude.ai.
- **Refresh tokens:** 30 days, rotated on use (SSO spec § 4.5). A dead refresh token parks the server silently, so § 6.7
  alerts on it.
- **Interim guard (H8):** stays until 363 ships. Then it is the owner's call to keep it or rely on 363's read-only default.

### 6.5 Tailnet policy (the config repo's `policy/policy.hujson`; the platform's `policy-test.sh`)
- **Comments:** `tag:agent` → "Hermes Agent VM"; the "OpenClaw → xstockstrat MCP" comment renamed.
- **New grants:**
  - `tag:edge → tag:agent tcp:9119`: Caddy proxies the dashboard;
  - `tag:agent → tag:edge tcp:443`: heartbeat push to Gatus via `status.private`. Grants are per port, so Caddy confines it
    (§ 6.6);
  - `tag:ci → tag:agent, tag:llm tcp:22`: converge.
- **Removed:** `tag:agent → tag:xstockstrat tcp:9000`. Hermes reaches the MCP by its public name (§ 6.2), and prod is out
  of scope. If HS5 shows otherwise, the grant stays and this section is revisited.
- **Kept:**
  - `tag:agent → tag:llm tcp:11434`;
  - `tag:xstockstrat → tag:llm tcp:11434`;
  - `tag:llm` initiates nothing.
- **Tests** gain these accepts and denies:
  - `tag:agent` accepted to `tag:llm:11434` and `tag:edge:443`;
  - `tag:agent` denied `tag:db:*`, `tag:edge:22`, and ports `22`, `3000` and `9000` on both `tag:xstockstrat` and
    `tag:xstockstrat-staging`;
  - `tag:edge` accepted to `tag:agent:9119` and denied `tag:agent:22`;
  - `tag:ci` accepted to `tag:agent:22` and `tag:llm:22`.

### 6.6 Edge wiring
All of it is instance data rendered by generic platform code (H18, § 7.2).
- **The name** `hermes.private.<domain>`: a private-zone site whose upstream is the `hermes` VM's tailnet address on `9119`.
  It is wired in the four EDGE-07 places by the platform, not by hand. No `trusted_proxies` change (EDGE-02): Caddy's
  overwritten XFF is what Hermes trusts. The private zone's logger already drops query strings (OIDC `code`/`state`).
- **Confinement** (my call; modelled on `deny_staging_vm`): requests from the `hermes` VM's tailnet address are dropped on
  every hostname except the one `POST` that pushes its heartbeat to `status.private`. This keeps a compromised agent away
  from lldap, ntfy, the webhooks ingest, commsgun's enqueue and its own dashboard. (commsgun's and happybabytracker's
  dashboards are public names now and are guarded by their logins.)
- If the VM is not yet a tailnet node when the edge deploys, the rule renders empty and the deploy says so, as the
  staging rule does.
- The platform's routing and zone tests pin the new name and the rule, on the example instance.

### 6.7 Monitoring
Both are entries in the instance's monitor list (`edge_monitors`, split stage 3); with the list empty nothing is rendered.
- **Probe `hermes-private`:** the dashboard through its private name answers its unauthenticated response (status per HS6).
- **Pushed endpoint `home_hermes-heartbeat`** (EDGE-10: the key is a contract with the pusher): a timer on `hermes` pushes every 5 min with
  `success=true` only while all three hold:
  - the Hermes container is healthy;
  - `GET http://llm.ts.<domain>:11434/api/version` answers;
  - the MCP check (HS10) confirms the staging token still works.

  Otherwise it pushes `success=false&error=<hermes|ollama|mcp-auth>`. Silence for 11 min alerts.
- A network error reaching the portal is not `mcp-auth`: only a refused token is (HS10 shows whether Hermes can tell them apart).
- `llm` itself pushes nothing: the agent checks it, which keeps `tag:llm` silent on the tailnet.

### 6.8 Secrets (the config repo's SOPS files, split per owner in stage 3; `no_log`)
- Owner-added, in Hermes's tenant file:
  - the Discord bot token;
  - a dedicated OpenRouter key with a credit limit (§ 12). The OpenRouter account must refuse providers that train on prompts.
- Generated: the heartbeat token, with the other home heartbeat tokens.
- Hermes's own runtime secrets (MCP tokens, `auth.json`) stay in `hermes-data` and never enter SOPS.
- Both Authelia clients are public, so neither has a secret.

### 6.9 Data
- `hermes-data` holds `state.db` (SQLite, WAL), memories, skills, cron jobs and MCP tokens.
- Backup: § 12 (owner). Never two gateways on one data directory.

## 7. What Hermes requires of the split

Hermes is the first third-party home tenant, so it sets requirements the split's later designs must meet. If a design
cannot meet one, that comes back to the owner before Hermes is planned further; the fallback is the bespoke role of § 4.

### 7.1 Of the home-VM tenant kind (stage 5 phase 2)

| # | Requirement | Why |
|---|---|---|
| R1 | A tenant with **no source repo**: a manifest written in the config repo, skipped by the bump job | H16 |
| R2 | A **third-party image**, pinned by tag and digest, with no source-commit label | Hermes is not built by the owner |
| R3 | A **rendered config file** mounted read-only, restarted when its content changes, beside `env_file` secrets | `config.yaml` (§ 6.2) |
| R4 | **Docker daemon access** for a service, as an explicit opt-in the registry must grant, plus a pre-pulled, digest-pinned auxiliary image | The command sandbox (H10, HS8). It makes the VM the boundary, so it must not be available by default |
| R5 | **One tenant per VM**, named in the registry with its tailnet tag | § 6.2: the VM is the security boundary |
| R6 | A port published on the VM's **tailnet address only**, switchable | The dashboard; off until H3 |
| R7 | A **private-zone route** on the edge to that port, rendered from the home registry | § 6.6 |
| R8 | An **OIDC client declared by the manifest**: public, PKCE, a redirect path on its route, gated on a group the deploy creates | § 6.3. If refused, the client moves to the core list |
| R9 | A **health timer** that runs tenant-declared checks and pushes one result, with a reason, to a Gatus external endpoint; the token never on a command line | § 6.7 |
| R10 | **Confinement** of the tenant's VM on the edge to its heartbeat push | § 6.6 |
| R11 | A reference to **home infrastructure** in the manifest (the model host's URL), as edge manifests reference `${platform.sso_issuer}` | § 6.2 |
| R12 | A volume that is **not backed up** unless the registry says so, and state created by a one-time interactive step after deploy | `hermes mcp login`; § 12 item 5 |
| R13 | **Outbound internet** from the tenant | Discord, OpenRouter, the portal over the home WAN |
| R14 | A memory limit per service and the VM's size in the registry | H11 |

### 7.2 Of the platform (`homelab-node-edge`)

| # | Requirement |
|---|---|
| E1 | A private-zone site proxied to a home upstream, wired in the four EDGE-07 places from data |
| E2 | A third client shape, a **public web client**; and a per-client redirect list on the public MCP shape, with Claude's two callbacks as the default so existing clients render unchanged |
| E3 | `edge_monitors` covers a probe of a private name with an expected status, and a pushed endpoint with its token |
| E4 | A confined-node rule as data: a tailnet node, and the requests it may make. The staging VM rule becomes one entry of it, or stays beside it |
| E5 | The config test that forbids `localhost`, `127.0.0.1` and `http://` among clients (SSO decision 21) allows one declared loopback redirect, if HS4 shows Hermes needs it (§ 12 item 7) |

### 7.3 Of the home repo (`homelab-node-home`)
- Role `llm_host` behind a switch, off in the example; its reusable workflow; the Ollama pin; an example fragment.
- With the switch off, nothing is installed, no secret is required and no alert stands (the stage 3 rule, applied to the home side).

## 8. Phases and pass conditions (rule 6)

| Phase | Gated on | Pass condition |
|---|---|---|
| H0 spike | — (runs now) | Every HS item recorded here with its observed output. Both guests built by hand, throwaway, test secrets only. § 7.1 and § 7.2 confirmed or amended from what the spike found |
| H1 `llm` | H0; model signed off (§ 12); split stage 6; § 7.3 | The home repo's CI green on its example with the switch off and on. From the config repo, the converge run is green; `ollama ps` shows the model on the GPU with a 65536 context; `tag:agent` reaches 11434 and `tag:edge`, members and the LAN do not; the policy tests pass |
| H2 `hermes` gateway | H1; stage 5 phase 2 built and meeting R1–R14; E2, E3, E4; the edge registers `xstockstrat-staging-mcp-hermes` (deployed) | Discord: the owner's DM gets an answer; a second account's DM is refused; a sandboxed `curl` fails with no network; a risky command waits for the Approve button. `hermes mcp login xstockstrat-staging` completes against the deployed portal as `david`. A scheduled job pinned to Ollama runs a read-only report against staging and posts to the home channel; it still succeeds after more than 2 h idle (refresh rotates). A write tool is absent from the server's tool list; called with that token (`tools.include` bypassed, test only) it gets 403. The owner settles the four deferred tools (§ 6.2). With Ollama stopped, the job fails and the heartbeat reports `ollama`. With the client removed and deployed, the heartbeat reports `mcp-auth` within 1 h while Claude.ai's connector keeps working; the client is then restored. After a VM reboot the heartbeat is green within 11 min with no login. API port 8642 is closed (`ss -ltn`) |
| H3 dashboard | H2; E1; the edge registers `hermes` and the group (deployed); `david` in `hermes` | `david` logs in through Authelia; a person outside `hermes` is refused by Authelia; no basic-auth form exists; the dashboard port does not answer on the LAN; the `hermes-private` probe is green; `verify` green |
| H4 prod | **Deferred** until prod runs `oidc` (SSO P3) | A prod client `xstockstrat-mcp-hermes`, a second MCP entry and H2's MCP checks against prod. Designed then, not now |

## 9. Spike items (H0)
- **HS1** Ollama with Vulkan on the 780M in an LXC container with `/dev/dri`: the model sits on the GPU. Measure prompt-read and
  generation tokens per second at a 64k context for two or three candidates under an 8 GiB limit.
- **HS2** How the BIOS's dedicated GPU memory (UMA) and Linux's shared GPU memory (GTT) count against the container's memory
  limit; the right BIOS setting.
- **HS3** A job pinned to the Ollama `custom` provider is accepted (64k floor?) and completes a read-only MCP job five times out of five.
- **HS4** `hermes mcp login` against Authelia with a pre-registered public client:
  - the exact redirect URI Hermes sends (fixed loopback port or not), or the device flow if Hermes and 4.39.28 both support it;
  - the `resource` parameter it sends and the audience it gets;
  - refresh works headless.
- **HS5** Hermes accepts the public MCP URL: its OAuth discovery follows the protected-resource metadata to the portal.
- **HS6** Dashboard OIDC with Authelia: a public client, a `*.private` redirect, Caddy in front with `trusted_proxies`;
  which ID-token claims Hermes reads; what an unauthenticated request returns (for the probe).
- **HS7** Discord: approval buttons; a non-allowlisted DM is denied; the bot cannot be invited elsewhere.
- **HS8** The Docker sandbox from a containerised Hermes (socket access, `docker_network: false`), the sandbox image's size and
  memory.
- **HS9** Hermes's memory use with the sandbox under a 3 GiB VM.
- **HS10** A command that exits non-zero when the xstockstrat MCP token is parked (e.g. `hermes mcp test xstockstrat-staging`).

**Requirements check:** the spike records, for each of R3, R4, R6, R9 and R12, exactly what Hermes needs (paths, mounts,
commands), so the home-VM kind is designed against observed behaviour.

**The spike's identity provider** (owner, 2026-11-29): a throwaway Authelia and lldap on the pinned digests, built from the
SSO P0 spike kit, with test secrets, beside the throwaway Hermes. The production portal is not touched. HS4 and HS5 use a
stub MCP resource server there; staging itself is first exercised in H2.

## 10. Left to the builder
- The manifest's exact keys: the home-VM kind's schema decides them.
- `llm_host`'s task and variable names (follow EDGE-03/04/05 and the `db_host` shape).
- The exact `tools.include` list, built from the live tool catalog under the rule in § 6.2.
- The heartbeat checks' language (`tools/pve-setup.py`'s heartbeat is the pattern).
- Docs at implementation: a Hermes runbook (Discord setup, login, re-login, cutting Hermes off, rotation, rebuild); the
  home-side, alerts and secrets references; pin rationale; one decisions entry; the SSO runbook's client count.

## 11. Cross-repo handoff
- **Split stage 5 phase 2** (home-VM tenant kind): § 7.1 is an input to its design. Hermes is its first third-party tenant.
- **Split stages 3 and 4** (platform): § 7.2. E2 and E5 touch the Authelia template and its test; E3 depends on stage 3's
  `edge_monitors`.
- **Split stage 6** (home repo): § 7.3.
- **xstockstrat feature 363 `sso-granular-scopes`** (`draft`, branch `feature/sso-granular-scopes`): granular scope catalog,
  read-only default per MCP client, full web access, app-side Scope Picker. Next step there: `/sdd-review sso-granular-scopes product-spec`.
- **xstockstrat:** no change (H12).

## 12. Open (owner, `TODO(provide)`)
1. The owner's Discord user ID and the home-channel ID.
2. The OpenRouter chat model and the key's credit limit.
3. The Ollama model, chosen from HS1/HS3's measurements.
4. Proxmox guest IDs, hostnames (proposed `llm`, `hermes`) and LAN addresses, and whether `llm`'s storage is `local-zfs` like `db`.
5. Backups of `hermes-data`. It holds memories, job definitions and tokens. Should it go to the backup host (a new grant
   `tag:agent → tag:backup:22` and an rrsync user), or is a rebuild without it acceptable?
6. At H2, when the first job is written: whether `run_backtest`, `run_fundamentals_scan` and the two `extract_*` tools join
   `tools.include` (§ 6.2). Recommendation: allow the two analysis tools (no trades, no strategy or config change) and keep
   the `extract_*` URL fetchers out (server-side request forgery under prompt injection).
7. If HS4 shows Hermes's MCP login needs a loopback redirect: accept one declared loopback redirect (E5), against SSO
   decision 21's "no loopback client". Recommendation: the device flow if both sides support it, else accept the one.

## 13. Sources
Hermes docs:
[dashboard](https://hermes-agent.nousresearch.com/docs/user-guide/features/web-dashboard) ·
[env vars](https://hermes-agent.nousresearch.com/docs/reference/environment-variables) ·
[Docker](https://hermes-agent.nousresearch.com/docs/user-guide/docker) ·
[MCP](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp) ·
[cron](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron) ·
[fallback providers](https://hermes-agent.nousresearch.com/docs/user-guide/features/fallback-providers) ·
[providers](https://hermes-agent.nousresearch.com/docs/integrations/providers) ·
[API server](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server) ·
[Discord](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/discord) ·
[Slack](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/slack) ·
[WhatsApp](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/whatsapp) ·
[WhatsApp Cloud](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/whatsapp-cloud) ·
[releases](https://github.com/NousResearch/hermes-agent/releases).

Hardware:
[UM890 Pro review](https://www.notebookcheck.net/Minisforum-EliteMini-UM890-Pro-review-A-powerful-mini-PC-with-AMD-Ryzen-9-and-whisper-quiet-cooling.982755.0.html) ·
[Radeon 780M](https://www.notebookcheck.org/AMD-Radeon-780M.771800.0.html) ·
[llama.cpp Vulkan](https://github.com/ggml-org/llama.cpp/discussions/10879).
