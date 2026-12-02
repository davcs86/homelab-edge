# Hermes Agent + local Ollama: H0 spike, and the gates for H1–H3

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: draft, not started. Rewritten 2026-12-02** after the spec's re-spec. The earlier version planned roles, a
playbook and edge changes in `homelab-edge`; the owner decided (2026-12-02) to build after split stage 6, with Hermes as a
home-VM tenant. That kind has no design yet, so only H0 can be planned as tasks. H1–H3 are listed with their gates, inputs
and pass conditions, and get their own plans when their gates open.

**Goal:** Run the H0 spike on the owner's hardware, record what it shows, and turn it into confirmed requirements for the
split's later stages, so Hermes is designed once and built once.

**Architecture:** H0 is throwaway: two hand-built guests on the UM890 (an LXC container with Ollama, a VM with Hermes), a
throwaway Authelia and lldap on the pinned digests, and a stub MCP resource server. Nothing from it is committed except
its results. Those results amend the spec's § 7 requirements, which feed the designs of split stages 3, 4, 5 phase 2 and 6.

**Tech Stack:** Proxmox (LXC + VM, Debian 13), Ollama (Vulkan on a Radeon 780M), Hermes Agent `v0.23.3`, Docker,
Authelia 4.39.28, lldap v0.6.3, Discord, OpenRouter.

**Spec:** `docs/superpowers/specs/2026-11-25-hermes-agent-local-llm-design.md` (re-specced 2026-12-02). The split:
`docs/superpowers/specs/2026-11-30-tenant-manifest-design.md` and the four `2026-12-02-*` specs.

## Global Constraints

- H0 changes nothing in production: not the edge, the portal, the tailnet policy, the DB host or any app VM. The public
  surface stays 80/tcp, 443/tcp, 3478/udp (Rule 2).
- H0 uses test secrets only. The two real ones it needs (the Discord bot token, an OpenRouter key) stay with the owner and
  never enter the repo, a log or a commit message (Rule 3).
- No Hermes code, role, manifest or pin is committed to `homelab-edge` (spec H14). This plan commits documents only.
- The spike record holds no token, ID, address or hostname of the owner's.
- Spike values that the build depends on: `OLLAMA_CONTEXT_LENGTH=65536`, `OLLAMA_NUM_PARALLEL=1`,
  `OLLAMA_MAX_LOADED_MODELS=1`; `llm` 8 GiB; `hermes` 3 GiB and 2 vCPU; `terminal.backend: docker`,
  `docker_network: false`, approvals `manual`; the dashboard on `9119`; the API server (`8642`) off.
- A spike result that contradicts the spec stops the work and returns to the spec. The plan is not adapted silently.
- Success is shown, not claimed (Rule 6): every check below names its expected output.

## Review Focus

Conditions the spec implies but states no spike item for. Each has a step in the task that owns it.

1. **The `hermes` VM reboots.** Expected: the container and the MCP token come back with no login. → Task 2 Step 7.
2. **The portal is unreachable for a few minutes** (WAN drop, Authelia restart). Expected: Hermes's token check tells
   "refused" from "unreachable", so the heartbeat does not ask for a new login on a network blip. → Task 2 Step 6.
3. **A pulled model's digest differs from the one recorded.** Expected: the digest is readable after a pull, so the role
   can refuse a mismatch before Ollama serves. → Task 1 Step 3.
4. **Someone outside the client's group uses a Hermes client.** Expected: Authelia refuses at authorization, for the
   dashboard client and the MCP client. → Task 2 Steps 2 and 3.
5. **Docker access is wider than the sandbox needs.** Expected: the record states exactly what Hermes mounts and whether a
   narrower grant (a socket proxy, rootless Docker) still works, because requirement R4 makes this an explicit opt-in. →
   Task 2 Step 5.

## Questions

| # | Question | Recommendation |
|---|---|---|
| Q1 | The owner's Discord user ID and the home-channel ID (spec § 12.1) | Due at H2, into the private config repo. The spike uses them only on the owner's machine |
| Q2 | The OpenRouter chat model and the key's credit limit (§ 12.2) | Due at H2. Any chat model serves the spike; the owner sets the limit on the key |
| Q3 | Proxmox guest IDs, LAN addresses, storage for `llm` (§ 12.4) | Needed at H1, not for the spike. Hostnames `llm` and `hermes`; `local-zfs` like `db` |
| Q4 | Are `hermes-data` backups needed (§ 12.5)? | No. A rebuild loses memories and jobs and needs one MCP login. Requirement R12 keeps the option open |
| Q5 | If Hermes's MCP login needs a loopback redirect (§ 12.7) | Settled by the spike (Task 3 Step 4). The device flow if both sides support it; otherwise accept one declared loopback redirect |
| Q6 | Who runs the spike, and from what. **The only question that blocks H0** | The owner, by hand on the UM890, from a throwaway kit kept outside the repo, as SSO P0 did. Only results enter the repo |
| Q7 | Which of the four deferred tools join `tools.include` (§ 12.6) | Owner decides at H2 |

## Spike outputs

H0 produces these named values. The spec's § 9 "H0 record" table (Task 3) holds each one. H1–H3's plans read them from there.

| Name | From | Feeds |
|---|---|---|
| `HS1.vulkan_env`, `HS1.lxc_lines` | HS1 | H1 (`llm_host`), the home repo's runbook |
| `HS1.model` (name, digest, tokens/s at 64k) | HS1, HS3 | The owner's model sign-off; H1 |
| `HS2.bios_uma` | HS2 | H1 |
| `HS3.cron_keys` | HS3 | H2 (the manifest's config) |
| `HS4.login_flow`, `HS4.redirect_uri`, `HS4.resource` | HS4 | Requirement E2 and E5; H2 |
| `HS5.url_ok` | HS5 | The policy change (spec § 6.5); H2 |
| `HS6.callback_path`, `HS6.claims`, `HS6.unauth_status` | HS6 | Requirements E2, E3, R8; H3 |
| `HS8.sandbox_image`, `HS8.socket_mount` | HS8 | Requirement R4; H2 |
| `HS9.rss` | HS9 | Requirement R14; H2 |
| `HS10.token_check` | HS10 | Requirement R9; H2 |

---

## Phase H0: spike (runs now)

### Task 0: Owner inputs (hard stop)

- [ ] **Step 1:** The owner answers Q6. Record the answer in the Questions table with its date. Every other question waits
  for its phase or is settled by the spike.
- [ ] **Step 2:** The owner creates the Discord application and bot (one private server, "Public Bot" off, Message Content
  and Server Members intents on) and a dedicated OpenRouter key with a credit limit, on an account that refuses providers
  that train on prompts.

No task below starts until Step 1 is complete.

### Task 1: Spike the model host (HS1, HS2)

- [ ] **Step 1:** On the UM890, create a throwaway LXC container (Debian 13, 8 GiB, `/dev/dri` bind-mounted). Record the
  exact Proxmox config lines that made the GPU visible → `HS1.lxc_lines`.
- [ ] **Step 2:** Install the candidate Ollama release by its published checksum. Start it on `127.0.0.1` with the three
  `OLLAMA_*` values above. Find the switch that selects Vulkan → `HS1.vulkan_env`.
  Check: `ollama ps` shows the model `100% GPU` with `CONTEXT 65536`.
- [ ] **Step 3:** For two or three 7–8B 4-bit candidates, measure prompt-read and generation tokens per second at a 64k
  context (`ollama run --verbose`). Record name, both rates, and the digest `ollama show` or the manifest file reports
  after the pull, with the command that reads it (Review Focus 3).
- [ ] **Step 4:** With the model loaded, read the container's memory use (`pct exec … free -m`) and the host's GTT use
  under two BIOS UMA settings → `HS2.bios_uma`.
- [ ] **Step 5:** Stop rule. If no candidate stays on the GPU at 64k inside 8 GiB, stop: spec H5 and H11 do not hold.

### Task 2: Spike Hermes (HS3–HS10)

A throwaway VM (Debian 13, 3 GiB, 2 vCPU) with Docker and the spike Hermes container. Beside it, a throwaway Authelia and
lldap on the pinned digests, built from the SSO P0 kit, and a stub MCP resource server that checks `iss`, `aud` and scope.

- [ ] **Step 1 (HS3):** Pin a scheduled job to the Ollama `custom` provider. Record the config keys the version accepts
  → `HS3.cron_keys`. Run a read-only MCP job five times. Check: 5 of 5 complete; note whether the 64k floor applies.
- [ ] **Step 2 (HS4, HS5):** Register a public PKCE client on the spike Authelia, gated on a spike group. Run
  `hermes mcp login` against the stub's URL. Record which flow works headless → `HS4.login_flow`, the redirect Hermes
  sends → `HS4.redirect_uri`, the `resource` it sends → `HS4.resource`, and that discovery follows the protected-resource
  metadata → `HS5.url_ok`. Checks: with the access-token lifetime set to 2 min, a job still succeeds after it with no
  prompt; a spike user outside the group is refused at authorization (Review Focus 4).
- [ ] **Step 3 (HS6):** Turn on dashboard OIDC with a public client behind a spike Caddy with `trusted_proxies`. Record the
  callback path → `HS6.callback_path`, the ID-token claims Hermes reads → `HS6.claims`, and what an unauthenticated
  `GET /` returns → `HS6.unauth_status`. Checks: no basic-auth form is reachable; a user outside the group is refused;
  the dashboard binds one address when told to.
- [ ] **Step 4 (HS7):** Discord with the real bot. Checks: Approve and Deny buttons appear on a risky command; a second
  account's DM is refused; the bot cannot be invited to another server.
- [ ] **Step 5 (HS8, HS9):** `terminal.backend: docker`, `docker_network: false`. Record how Hermes reaches the Docker
  daemon → `HS8.socket_mount`, the sandbox image and digest → `HS8.sandbox_image`, and peak memory with a sandbox running
  → `HS9.rss`. Checks: `curl https://example.com` inside the sandbox fails; `ss -ltn` shows no `8642`. Then try a
  narrower grant (a socket proxy that allows only container create, start, attach and remove) and record whether the
  sandbox still works (Review Focus 5).
- [ ] **Step 6 (HS10):** Find a command that tells a refused token from an unreachable issuer → `HS10.token_check`.
  Checks: delete the spike client and restart Authelia → the "refused" result; stop Authelia → the "unreachable" result.
  If Hermes cannot tell them apart, record that: the heartbeat then probes the issuer itself first (Review Focus 2).
- [ ] **Step 7:** Reboot the VM. Check: the container is back, and a job runs with no login (Review Focus 1).
- [ ] **Step 8:** For requirements R3, R4, R6, R9 and R12, record exactly what Hermes needed: the config file's path and
  whether Hermes rewrites it; the mounts; how the dashboard's bind address is set; the health commands and their exit
  codes; what state `hermes mcp login` writes and where.
- [ ] **Step 9:** Tear down both guests, the spike Authelia and every spike volume. Record the teardown output.
- [ ] **Step 10:** Stop rule. If `HS4.login_flow` is neither `device` nor a fixed `loopback` URI, or the sandbox needs
  more than the VM's own Docker daemon, stop and return to the spec.

### Task 3: Record the spike and confirm the requirements

**Files:**
- Modify: `docs/superpowers/specs/2026-11-25-hermes-agent-local-llm-design.md` (§ 9 gains an "H0 record" table; § 7
  amended; § 12 items closed)
- Modify: this file (the Questions table; the status line)

- [ ] **Step 1:** Add the H0 record to spec § 9: one row per "Spike outputs" name with the observed output and its
  consequence, as the SSO spec's P0 record does. Check it against the Global Constraints: no token, ID, address or hostname.
- [ ] **Step 2:** The owner signs off `HS1.model` (spec § 12.3). Record the date.
- [ ] **Step 3:** Walk spec § 7.1 (R1–R14) and § 7.2 (E1–E5) against the record. Mark each "confirmed" or amend it with
  what the spike showed. Any requirement the spike made stricter (for example, Hermes rewrites its own config file, so
  R3's read-only mount cannot hold) is flagged to the owner in the PR description.
- [ ] **Step 4:** Settle Q5 from `HS4.login_flow` and record it in spec § 12 item 7.
- [ ] **Step 5:** Run `yamllint -s .` and `git diff --stat`. Expected: lint exits 0; only the two documents changed.
- [ ] **Step 6:** Commit: `docs(spec): Hermes H0 record; split requirements confirmed`.

---

## Phases H1–H3: gates, not tasks

Each phase gets its own plan when its gate opens, written against the repos and schemas that exist then. Writing tasks
now would mean guessing a manifest schema, role layout and workflow shape that four undesigned or unbuilt stages decide.

| Phase | Gate (all must hold) | Plan is written in | Inputs it reads | Pass condition |
|---|---|---|---|---|
| H1 `llm` | H0 done; model signed off; split stage 6 done (`homelab-node-home` exists, callers run from the config repo); Q3 answered | `homelab-node-home` (role `llm_host`, its switch, workflow, example) and the config repo (values, policy) | `HS1.*`, `HS2.bios_uma`; spec § 6.1, § 6.5, § 7.3 | Spec § 8, H1 |
| H2 `hermes` gateway | H1 done; stage 5 phase 2 built and meeting R1–R14 as confirmed; platform E2, E3, E4 built; Q1, Q2 answered | The config repo (manifest, registry entry, pin, clients, monitors, policy, secrets), plus whichever public repo owes a requirement | `HS3`–`HS5`, `HS8`–`HS10`; spec § 6.2, § 6.4–§ 6.8 | Spec § 8, H2 |
| H3 dashboard | H2 done; platform E1 built | The config repo | `HS6.*`; spec § 6.3, § 6.6, § 6.7 | Spec § 8, H3 |

**What must happen in the split for these gates to open.** These are inputs to those stages' designs, not tasks of this plan:

- Stage 3 (config boundary): `edge_monitors` covers a private-name probe and a pushed endpoint (E3).
- Stage 4 (platform): E1, E2, E4 and, if Q5 needs it, E5. E2 can land earlier in `homelab-edge`, since it changes only how
  existing clients are declared and must render them unchanged.
- Stage 5 phase 2 (home-VM tenant kind): its design takes spec § 7.1 as input, with Hermes as the first third-party tenant.
- Stage 6 (home repo): § 7.3.

**If a gate cannot open.** A stage's design that cannot meet a requirement goes back to the owner. The fallback the spec
names is a bespoke `agent_host` role in `homelab-node-home`, which needs only stage 6.

## Not in this plan

- Any Hermes or Ollama code, manifest, role, workflow, policy or pin.
- The designs of split stages 3, 4, 5 phase 2 and 6.
- xstockstrat prod (spec H4), and xstockstrat's `local` and `both` modes (H12).
- `hermes-data` backups (Q4), the catalogue of scheduled jobs, xstockstrat feature 363.
