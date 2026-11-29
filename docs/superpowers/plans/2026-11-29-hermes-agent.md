# Hermes Agent + local Ollama (H0–H3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: draft, not started.** The questions below carry recommendations, not decisions. A task that depends on one names
it. What only the owner can supply (Q1–Q4) is an owner step in Task 0, never a decided value (`CLAUDE.md` Rule 1).

**Goal:** Run Ollama in an LXC container `llm` and Hermes Agent in a VM `hermes` at home, with Hermes reachable only through
Discord, its scheduler and an Authelia-gated dashboard at `hermes.private.<domain>`, reading xstockstrat **staging** through
its MCP as `david`, and meet each phase's pass condition (spec § 7) with the check's output in hand.

**Architecture:** Two new home guests converged by a new playbook `playbooks/agent.yml` from a new `agent-host` workflow (the
`db-host` shape: ephemeral `tag:ci` node, `production` approval). Role `llm_host` installs a checksum-pinned Ollama bound to
the tailnet address. Role `agent_host` renders one compose project (Hermes, digest-pinned), its `config.yaml`, an `env_file`
and a heartbeat timer. The edge gains two Authelia clients, one lldap group, one `*.private` name, one Gatus probe, one
external heartbeat endpoint and a Caddy deny rule for the agent VM. Hermes signs in to the MCP through Authelia only.

**Tech Stack:** Ansible (Jinja2), GitHub Actions, Proxmox (LXC + VM, Debian 13), Ollama (Vulkan), Hermes Agent
`v0.23.3`, docker compose 5.5.1, Authelia 4.39.28, lldap v0.6.3, Caddy 2.11.9, Gatus, headscale policy, SOPS, Python 3.13
test scripts.

**Spec:** `docs/superpowers/specs/2026-11-25-hermes-agent-local-llm-design.md` (revised 2026-11-29). Also
`docs/superpowers/specs/2026-11-23-authelia-sso-respec.md` § 4.2, § 4.6, § 4.10 and `docs/context-constitution.md` (EDGE-*).

## Global Constraints

- Public surface stays 80/tcp, 443/tcp, 3478/udp (Rule 2). Discord is outbound only.
- Every image is pinned by digest, every binary by checksum, every package by version, in `versions.yml`, with a
  `docs/versions.md` row in the same change (Rule 4). A pin line keeps its quoting (EDGE-01).
- Third-party pins are at least two weeks old. Hermes `v0.23.3` qualifies from **2026-12-03**. No Hermes or Ollama pin
  merges before its date; the throwaway spike may run earlier.
- No secret in the repo, a log or a commit message; every task that handles one sets `no_log: true` (Rule 3). A token never
  goes on a command line: `env_file` or stdin only (EDGE-04, the `pgbackrest-heartbeat` shape).
- Ansible only (Rule 5). Comments state constraints only, at most 2 lines (Rule 7).
- `*.ts` holds machines, `*.private` holds tailnet-only services (Rule 8). `hermes.ts` is the VM; `hermes.private` is the
  dashboard.
- Memory: `llm` 8 GiB, `hermes` 3 GiB and 2 vCPU (H11).
- Ollama: `OLLAMA_HOST=<tailnet IP>:11434`, `OLLAMA_CONTEXT_LENGTH=65536`, `OLLAMA_NUM_PARALLEL=1`,
  `OLLAMA_MAX_LOADED_MODELS=1`.
- Hermes: `terminal.backend: docker`, `docker_network: false`, approvals `manual`, `cron.allow_agent_scheduling: false`,
  no `fallback_providers`, `API_SERVER_ENABLED` unset, no Telegram, Slack or WhatsApp variable, no dashboard basic auth.
- MCP: one server, `xstockstrat-staging`, at `https://xstockstrat-staging.public.<domain>/agent`, `auth: oauth`, read tools
  only. No prod entry. No use of xstockstrat's built-in OAuth server (H12).
- Success is shown, not claimed (Rule 6): every task ends with a command and its expected output.
- Docs that describe changed behaviour change in the same PR (`CLAUDE.md` § Teardown).

## Review Focus

Conditions the spec implies but states no check for. Each has a step in the task that owns the code.

1. **The `hermes` VM reboots.** Expected: the container, the heartbeat timer and the MCP token come back with no login, and
   the heartbeat is green within 11 min. → Task 10 Step 8.
2. **The agent VM is not yet a headscale node when the edge deploys.** Expected: the Caddyfile still renders and validates
   with an empty `deny_agent_vm`, as `deny_staging_vm` does. → Task 8 Step 1.
3. **The portal is unreachable from the VM for a few minutes** (home WAN drop, Authelia restart). Expected: the heartbeat
   reports `mcp-auth` only when the token is refused, not on a network error, so a WAN blip does not ask the owner to log in
   again. → Task 9 Step 1.
4. **A pulled model's digest differs from the pinned one**, or the disk fills during the pull. Expected: the role fails and
   Ollama never serves an unpinned model. → Task 5 Step 1.
5. **Someone in `sso_people` but outside `xstockstrat-staging` or `hermes` uses a Hermes client.** Expected: Authelia
   refuses at authorization for both clients. → Task 7 Step 5 and Task 12 Step 6.

## Questions

| # | Question | Recommendation |
|---|---|---|
| Q1 | The owner's Discord user ID and the home-channel ID (spec § 11.1) | Owner supplies. Not secrets: inventory variables |
| Q2 | The OpenRouter chat model and the key's credit limit (§ 11.2) | Owner supplies |
| Q3 | Proxmox guest IDs, LAN addresses, storage for `llm` (§ 11.4) | Hostnames `llm` and `hermes`; `local-zfs` like `db` |
| Q4 | Are `hermes-data` backups needed (§ 11.5)? | No backup in this plan. A rebuild loses memories and jobs and needs one MCP login. Adding it later is its own change (a grant and an rrsync user) |
| Q5 | The MCP client's redirect. `authelia-config-test.py` forbids `localhost`, `127.0.0.1` and `http://` in the clients block (SSO decision 21) | Device flow if HS4 shows Hermes and Authelia 4.39.28 both support it. Otherwise exactly one loopback redirect, and the test narrows to allow that one string |
| Q6 | Who runs the H0 spike, and from what | The owner, by hand on the UM890, from a throwaway kit kept outside the repo (as SSO P0's `homelab-edge-spike`). Only results enter the repo |
| Q7 | Names | Roles `llm_host`, `agent_host`; inventory groups `llm`, `agent`; playbook `agent.yml`; workflow `agent-host`; auth-key env `AGENT_TAILSCALE_AUTHKEY`; heartbeat endpoint `home_agent-heartbeat` |
| Q8 | PR slicing | One PR per task that changes the repo (Tasks 3, 4, 5, 7, 8, 9, 11, 13). Tasks 7, 8 and 11 each need a `deploy` |
| Q9 | Does the dashboard client need the `web` claims policy? | Only if HS6 shows Hermes reads `email` or `preferred_username` from the ID token |
| Q10 | Which four deferred tools join `tools.include` (§ 11.6) | Owner decides in Task 10. Until then all four stay out |

## Spike outputs

H0 produces these named values. Later tasks use them by name. Each is recorded in the spec's § 8 "H0 record" table
(Task 3) before any task that reads it starts. If a spike result contradicts the design, **stop and return to the spec**;
do not adapt the plan silently.

| Name | From | Used by |
|---|---|---|
| `HS1.vulkan_env` (the Ollama Vulkan switch), `HS1.lxc_lines` (the container's `/dev/dri` config lines) | HS1 | Task 5, Task 6 |
| `HS1.model` (name, digest, tokens/s at 64k) | HS1, HS3 | Task 3 (owner sign-off), Task 5 |
| `HS2.bios_uma` (BIOS setting and its effect on the 8 GiB limit) | HS2 | Task 6 |
| `HS3.cron_keys` (exact `cron.*` keys the pinned version accepts) | HS3 | Task 9 |
| `HS4.login_flow` (`device` or `loopback`), `HS4.redirect_uri`, `HS4.resource` | HS4 | Task 7, Task 10 |
| `HS5.url_ok` (public URL accepted) | HS5 | Task 4 (grant removal), Task 9 |
| `HS6.callback_path`, `HS6.claims`, `HS6.unauth_status` | HS6 | Task 11, Task 12 |
| `HS8.sandbox_image` (name and digest), `HS8.socket_mount` | HS8 | Task 3, Task 9 |
| `HS9.rss` (peak memory under 3 GiB) | HS9 | Task 9 |
| `HS10.token_check` (command, exit code for refused vs unreachable) | HS10 | Task 9 |

---

## Phase H0: spike

### Task 0: Owner inputs (hard stop)

- [ ] **Step 1:** The owner answers Q1–Q10. Record each answer in this file's Questions table with its date.
- [ ] **Step 2:** The owner creates the Discord application and bot (one private server, "Public Bot" off, Message Content
  and Server Members intents on) and a dedicated OpenRouter key with a credit limit, on an account that refuses providers
  that train on prompts. Both secrets stay with the owner until Task 9.

No task below starts until Step 1 is complete.

### Task 1: Spike the model host (HS1, HS2)

Throwaway. Test secrets only. Nothing here is committed.

- [ ] **Step 1:** On the UM890, create a throwaway LXC container (Debian 13, 8 GiB, `/dev/dri` bind-mounted). Record the
  exact Proxmox config lines that made the GPU visible → `HS1.lxc_lines`.
- [ ] **Step 2:** Install the candidate Ollama release by its published checksum. Start it with the Global Constraints'
  four variables on `127.0.0.1`. Find the switch that selects Vulkan → `HS1.vulkan_env`.
  Check: `ollama ps` shows the model `100% GPU` with `CONTEXT 65536`.
- [ ] **Step 3:** For two or three 7–8B 4-bit candidates, measure prompt-read and generation tokens per second at a 64k
  context (`ollama run --verbose`). Record name, digest and both rates.
- [ ] **Step 4:** With the model loaded, read the container's memory use (`pct exec … free -m`) and the host's GTT use
  under two BIOS UMA settings → `HS2.bios_uma`.
- [ ] **Step 5:** Stop rule. If no candidate stays on the GPU at 64k inside 8 GiB, stop: the design's H5/H11 do not hold.

### Task 2: Spike Hermes (HS3–HS10)

Throwaway VM (Debian 13, 3 GiB, 2 vCPU) with Docker, the spike Hermes container, and a throwaway Authelia + lldap on the
pinned digests built from the SSO P0 kit, with a stub MCP resource server that checks `iss`, `aud` and scope.

- [ ] **Step 1 (HS3):** Pin a scheduled job to the Ollama `custom` provider. Record the config keys the version accepts
  → `HS3.cron_keys`. Run a read-only MCP job five times. Check: 5 of 5 complete; note whether the 64k floor applies.
- [ ] **Step 2 (HS4, HS5):** Register a public PKCE client on the spike Authelia. Run `hermes mcp login` against the stub's
  public-style URL. Record which flow works headless → `HS4.login_flow`, the redirect Hermes sends → `HS4.redirect_uri`,
  the `resource` it sends → `HS4.resource`, and that discovery follows the protected-resource metadata → `HS5.url_ok`.
  Check: after the access token's lifetime (set to 2 min on the spike), a job still succeeds with no prompt.
- [ ] **Step 3 (HS6):** Turn on dashboard OIDC with a public client behind a spike Caddy with `trusted_proxies`. Record the
  callback path → `HS6.callback_path`, the ID-token claims Hermes reads → `HS6.claims`, and what an unauthenticated
  `GET /` returns → `HS6.unauth_status`. Check: no basic-auth form is reachable.
- [ ] **Step 4 (HS7):** Discord with the real bot from Task 0. Check: Approve/Deny buttons appear on a risky command; a
  second account's DM is refused; the bot cannot be invited to another server.
- [ ] **Step 5 (HS8, HS9):** `terminal.backend: docker`, `docker_network: false`. Record how Hermes reaches the Docker
  daemon → `HS8.socket_mount`, the sandbox image and digest → `HS8.sandbox_image`, and peak memory with a sandbox running
  → `HS9.rss`. Check: `curl https://example.com` inside the sandbox fails.
- [ ] **Step 6 (HS10):** Find a command that tells a refused token from an unreachable issuer → `HS10.token_check`.
  Check: delete the spike client and restart Authelia → the command's "refused" exit; stop Authelia → its "unreachable"
  exit. If Hermes cannot tell them apart, record that: Task 9's heartbeat then probes the issuer itself first.
- [ ] **Step 7:** Tear down both guests and every spike volume. Record the teardown output.
- [ ] **Step 8:** Stop rule. If `HS4.login_flow` is neither `device` nor a fixed `loopback` URI, or HS8 needs more than
  the VM's own Docker socket, stop and return to the spec.

### Task 3: Record the spike; pins

**Files:**
- Modify: `docs/superpowers/specs/2026-11-25-hermes-agent-local-llm-design.md` (§ 8 gains an "H0 record" table; § 11
  items 1–5 close)
- Modify: `inventories/prod/group_vars/all/versions.yml`, `docs/versions.md`

**Interfaces:**
- Produces: `hermes_image`, `hermes_sandbox_image`, `ollama_version`, `ollama_sha256`,
  `ollama_models: [{name: <str>, digest: <sha256>}]` in `versions.yml`.

- [ ] **Step 1:** Add the H0 record table to the spec: one row per "Spike outputs" name, with the observed output and its
  consequence, as the SSO spec's P0 record does. No token, ID or address is recorded.
- [ ] **Step 2:** The owner signs off `HS1.model` (spec § 11.3). Record the date in the spec.
- [ ] **Step 3:** Add the five pins. `hermes_image` is `"nousresearch/hermes-agent:v0.23.3@sha256:…"`, quoted like its
  neighbours. Add one `docs/versions.md` row per pin with its release date and why this version.
- [ ] **Step 4:** Run `yamllint -s . && python3 scripts/bump-image-pin-test.py`. Expected: both exit 0.
- [ ] **Step 5:** Commit: `docs(spec): Hermes H0 record; pin Hermes, its sandbox, Ollama and the model`. Merge only on or
  after 2026-12-03.

---

## Phase H1: `llm`

### Task 4: Tailnet policy

**Files:**
- Modify: `policy/policy.hujson` (tagOwners comments, grants, `tests`)

- [ ] **Step 1: Write the failing tests.** In the `tests` block:

```jsonc
{"src": "tag:agent", "accept": ["tag:llm:11434", "tag:edge:443"],
 "deny": ["tag:db:5432", "tag:db:6432", "tag:db:22", "tag:db:8432", "tag:edge:22",
          "tag:xstockstrat:9000", "tag:xstockstrat:3000", "tag:xstockstrat:22",
          "tag:xstockstrat-staging:9000", "tag:xstockstrat-staging:3000", "tag:xstockstrat-staging:22"]},
```
  and add to the existing rows: `tag:edge` accepts `tag:agent:9119` and denies `tag:agent:22`; `tag:ci` accepts
  `tag:agent:22` and `tag:llm:22`; `tag:llm` denies `tag:agent:9119` and `tag:agent:22`.

- [ ] **Step 2:** Run `scripts/policy-test.sh`. Expected: FAIL on `tag:agent → tag:edge:443` and on
  `tag:agent → tag:xstockstrat:9000` (still granted).
- [ ] **Step 3: Change the grants.** Add `tag:edge → tag:agent tcp:9119`, `tag:agent → tag:edge tcp:443` (comment: heartbeat
  push to Gatus) and `tag:ci → tag:agent, tag:llm tcp:22` (extend the existing `tag:ci` grant). Remove
  `tag:agent → tag:xstockstrat tcp:9000`, only if `HS5.url_ok` holds. Change the `tag:agent` tagOwners comment to
  `Hermes Agent VM` and drop the OpenClaw wording.
- [ ] **Step 4:** Run `scripts/policy-test.sh`. Expected: PASS.
- [ ] **Step 5:** Commit: `policy: Hermes agent grants; the agent no longer reaches xstockstrat by tailnet`. The policy
  applies at the next `deploy`.

### Task 5: `llm_host` role, playbook, workflow

**Files:**
- Create: `roles/llm_host/tasks/main.yml`, `roles/llm_host/templates/ollama.service.j2`, `roles/llm_host/defaults/main.yml`
- Create: `playbooks/agent.yml`, `.github/workflows/agent-host.yml`, `scripts/agent-host-test.py`
- Modify: `inventories/prod/hosts.yml` (groups `llm` and `agent`), `inventories/prod/known_hosts`,
  `.github/workflows/ci.yml` (one step in `lint`)

**Interfaces:**
- Consumes: `ollama_version`, `ollama_sha256`, `ollama_models` (Task 3); role `tailnet_host` with
  `tailnet_host_stage`, `tailnet_host_hostname`, `tailnet_host_tag`, `tailnet_host_authkey_env`, `tailnet_host_workflow`.
- Produces: inventory hosts `llm` (group `llm`, `tailnet_host_tag: tag:llm`) and `hermes` (group `agent`,
  `tailnet_host_tag: tag:agent`), both with the `apps` group's `ansible_host`/`HostKeyAlias` shape and
  `agent_tailnet_address`; variable `agent_stage` (`bootstrap` | `full`); `llm_tailnet_host: "llm.{{ magicdns_base_domain }}"`;
  `ollama_port: 11434`.

- [ ] **Step 1: Write the failing test** `scripts/agent-host-test.py` (stdlib + PyYAML + Jinja2, the
  `authelia-config-test.py` `load_vars`/`render` shape). Class `Ollama`:

```python
def test_the_unit_binds_the_tailnet_address_only(self):
    unit = render("roles/llm_host/templates/ollama.service.j2", llm_tailnet_ip="100.64.0.9")
    self.assertIn("Environment=OLLAMA_HOST=100.64.0.9:11434", unit)
    self.assertNotIn("0.0.0.0", unit)
    for line in ("OLLAMA_CONTEXT_LENGTH=65536", "OLLAMA_NUM_PARALLEL=1", "OLLAMA_MAX_LOADED_MODELS=1"):
        self.assertIn(f"Environment={line}", unit)

def test_every_model_is_pinned_by_digest(self):
    self.assertTrue(V["ollama_models"])
    for m in V["ollama_models"]:
        self.assertRegex(m["digest"], r"^sha256:[0-9a-f]{64}$")

def test_the_role_fails_on_a_digest_mismatch(self):
    task = find_task(TASKS, "Stop on a model whose digest is not the pinned one")
    self.assertEqual(task["ansible.builtin.assert"]["that"], "item.stdout == item.item.digest")
    self.assertLess(index_of("Pull the pinned models"), index_of("Stop on a model whose digest is not the pinned one"))
    self.assertLess(index_of("Stop on a model whose digest is not the pinned one"), index_of("Ollama serves"))
```

- [ ] **Step 2:** Run `python3 scripts/agent-host-test.py`. Expected: FAIL (no template).
- [ ] **Step 3: Write the role.** Tasks, in order: import `tailnet_host`; stop after `bootstrap`; download the Ollama
  release with `get_url` + `checksum: "sha256:{{ ollama_sha256 }}"`; a dedicated `ollama` system user in `render` and
  `video`; the unit from the template (plus `HS1.vulkan_env`), with `llm_tailnet_ip` read from `tailscale ip -4`; "Pull
  the pinned models" (Ollama started on loopback for the pull only); read each model's digest; "Stop on a model whose
  digest is not the pinned one"; "Ollama serves" (enable and start on the tailnet address). Restart shape: EDGE-03.
- [ ] **Step 4: Write `playbooks/agent.yml`** with two plays (`hosts: llm`, `hosts: agent`), each with `db.yml`'s
  pre-tasks (secrets, Python, facts, the Debian 13 assert) and `agent_stage: full`. The `agent` play imports
  `tailnet_host` and `docker` now; Task 9 adds `agent_host`.
- [ ] **Step 5: Write `.github/workflows/agent-host.yml`** as a copy of `db-host.yml` with: `workflow_dispatch` input
  `host` (`llm` | `hermes`), `concurrency.group: agent-host`, `scripts/runner-tailnet.sh up ci "$HOST"`, and
  `ansible-playbook playbooks/agent.yml --limit "$HOST" -e "agent_tailnet_address=$VM_IP"`.
- [ ] **Step 6:** Add the test to `ci.yml` `lint`. Run
  `python3 scripts/agent-host-test.py && ansible-lint && ansible-playbook --syntax-check playbooks/agent.yml && python3 scripts/workflow-push-test.py`.
  Expected: all exit 0.
- [ ] **Step 7:** Commit: `feat(llm): Ollama host role, agent playbook and workflow`.

### Task 6: Build `llm` (owner) and prove H1

- [ ] **Step 1:** Create the container per Q3 with `HS1.lxc_lines` and `HS2.bios_uma`. Add its host key to
  `inventories/prod/known_hosts` under the alias `llm`.
- [ ] **Step 2:** Bootstrap over the LAN:
  `AGENT_TAILSCALE_AUTHKEY=… ansible-playbook playbooks/agent.yml --limit llm -e agent_stage=bootstrap -e ansible_user=root -e ansible_host=<LAN IP>`,
  with a `tag:llm` key from `node-admin`. Expected: the node appears in headscale as `llm`, tagged `tag:llm`.
- [ ] **Step 3:** Run workflow `agent-host` with `host: llm`. Expected: green.
- [ ] **Step 4: H1 pass condition.** Record each output in the spec's § 7 record:
  - on `llm`: `ollama ps` → the pinned model, `100% GPU`, `CONTEXT 65536`;
  - on `llm`: `ss -ltn` → `11434` on the tailnet address only;
  - from the edge (`tag:edge`), a member device and a LAN host: `curl -m 5 http://llm.ts.<domain>:11434/api/version` →
    each times out or is refused;
  - CI green including `policy-test.sh`.

---

## Phase H2: `hermes` gateway

### Task 7: Authelia client for Hermes's MCP login

**Files:**
- Modify: `inventories/prod/group_vars/all/main.yml` (`authelia_oidc_clients`)
- Modify: `roles/stack/templates/authelia-config.yml.j2` (the MCP branch's `redirect_uris`)
- Modify: `scripts/authelia-config-test.py`, `.github/workflows/ci.yml` (the step's "nine" → "ten")
- Modify: `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md` § 4.6, `docs/runbooks/sso.md` (status line count)

**Interfaces:**
- Produces: Authelia client `xstockstrat-staging-mcp-hermes`. Inventory shape: an `mcp` client may carry
  `redirect_uris: [<str>]`; absent, it renders Claude's two callbacks as today.

- [ ] **Step 1: Write the failing test.** In `Clients.test_clients_match_the_spec_table`:

```python
hermes_redirect = [...]   # HS4.redirect_uri; [] is not allowed
mcp["xstockstrat-staging-mcp-hermes"] = ("xstockstrat-staging", ["xstockstrat.read", "offline_access"], f"https://{staging}/agent")
...
self.assertEqual(len(CLIENTS), 10)
redirects = hermes_redirect if cid == "xstockstrat-staging-mcp-hermes" else CLAUDE_CALLBACKS
# in the mcp loop: "redirect_uris": redirects
```
  If `HS4.login_flow` is `loopback`, replace the final loopback assertion with one that allows exactly that string:

```python
block = TEXT.split("clients:", 1)[1].replace(hermes_redirect[0], "")
self.assertFalse(re.search(r"localhost|127\.0\.0\.1|\[::1\]|http://", block))
```
  If it is `device`, keep the assertion unchanged and assert the client's `grant_types` also holds
  `urn:ietf:params:oauth:grant-type:device_code`.

- [ ] **Step 2:** Run `python3 scripts/authelia-config-test.py`. Expected: FAIL (`9 != 10`).
- [ ] **Step 3: Implement.** Add the client to `authelia_oidc_clients` after the `-ro` staging client:
  `{id: xstockstrat-staging-mcp-hermes, kind: mcp, group: xstockstrat-staging, audience: "https://{{ staging_public_hostname }}/agent", scopes: [xstockstrat.read, offline_access], redirect_uris: […]}`.
  In the template's MCP branch render `client.redirect_uris | default(<Claude's two>)`. No custom lifespan (H13).
- [ ] **Step 4:** Run `python3 scripts/authelia-config-test.py && python3 scripts/sso-stack-test.py`. Expected: PASS; the
  pinned Authelia validates the rendered config with exit 0. Confirm by diff that the nine existing clients render
  byte-identically (`git stash` render vs. new render).
- [ ] **Step 5: Deploy and check (owner).** Merge, run `deploy`, then `verify`. With the P1 manual PKCE flow as `david`
  on client `xstockstrat-staging-mcp-hermes`: an access token whose `aud` is the staging `/agent` URL and whose scopes are
  `xstockstrat.read` and `offline_access`. As `david_claude` (outside `xstockstrat-staging`): Authelia refuses at
  authorization. `POST /agent` on staging with `david`'s token → `200` on `tools/list` (staging accepts a client it does
  not list; spec § 6.4). If staging refuses it, stop: that is an xstockstrat change the spec rules out.
- [ ] **Step 6:** Commit: `feat(sso): Authelia client for Hermes's read-only staging MCP login`.

### Task 8: Edge heartbeat endpoint and `deny_agent_vm`

**Files:**
- Modify: `roles/stack/templates/gatus-config.yaml.j2`, `roles/stack/tasks/main.yml` (Gatus env; `agent_vm_ips` fact),
  `roles/stack/templates/Caddyfile.j2`
- Modify: `inventories/prod/group_vars/all/main.yml` (`heartbeat_agent_interval: 11m`, `agent_vm_ips: []`,
  `agent_tailnet_host: "hermes.{{ magicdns_base_domain }}"`)
- Modify: `scripts/init_secrets.py`, `scripts/init-secrets-test.py` (`gatus_heartbeat_agent_token`),
  `secrets/edge.sops.yaml` (through the `init-secrets` workflow), `secrets/README.md`
- Modify: `scripts/gatus-config-test.py`, `scripts/caddy-routing-test.sh`, `docs/runbooks/alerts.md`

**Interfaces:**
- Produces: Gatus external endpoint key `home_agent-heartbeat` (EDGE-10: never renamed), token env `HEARTBEAT_AGENT_TOKEN`,
  SOPS key `gatus_heartbeat_agent_token`; Caddy snippet `(deny_agent_vm)`; fact `agent_vm_ips` (list of tailnet addresses).

- [ ] **Step 1: Write the failing tests.**
  - `gatus-config-test.py`: an external endpoint `agent-heartbeat` in group `home` with `token: ${HEARTBEAT_AGENT_TOKEN}`,
    `heartbeat.interval: 11m` and the ntfy alert of its neighbours.
  - `caddy-routing-test.sh`, with `agent_vm_ips` set to the mock agent address:

| From | Request | Expect |
|---|---|---|
| agent | `POST https://status.private…/api/v1/endpoints/home_agent-heartbeat/external` | reaches the Gatus mock (`200`) |
| agent | `GET https://status.private…/` | `403` |
| agent | `POST …/api/v1/endpoints/home_db-heartbeat/external` | `403` |
| agent | `GET` on the commsgun, lldap, ntfy, ingest and hermes `*.private` names | `403` each |
| a member | `GET https://status.private…/` | `200` (unchanged) |

  - and one render with `agent_vm_ips: []`: `caddy validate` passes and the member cases are unchanged (Review Focus 2).
- [ ] **Step 2:** Run both tests. Expected: FAIL (no endpoint; the agent gets `200` everywhere).
- [ ] **Step 3: Implement.** The Gatus endpoint, after `db-heartbeat`. The token through `init_secrets.py`'s
  `fill_missing` map (EDGE-08) and the Gatus env task. "Tailnet addresses of the agent VM" as a `set_fact` beside the
  staging one, from the same `_hs_nodes_caddy` output, with the same debug task when empty. `(deny_agent_vm)` modelled on
  `(deny_staging_vm)` but answering `respond 403`, with the one allowed request (`method POST`, the exact path, host
  `status_private_hostname`) handled before it. Import it at the top of `*.{{ private_zone }}` after `tailnet_only`, and
  wherever `deny_staging_vm` is imported in the tailnet-reachable sites.
- [ ] **Step 4:** Run `python3 scripts/gatus-config-test.py && python3 scripts/init-secrets-test.py && python3 scripts/secrets-keys-test.py`
  and the `caddy` CI job. Expected: PASS.
- [ ] **Step 5:** Run the `init-secrets` workflow, merge, `deploy`, `verify`. Expected: green; Gatus shows
  `agent-heartbeat` red (no pusher yet), which `alerts.md` now says is expected until Task 10.
- [ ] **Step 6:** Commit: `feat(edge): agent heartbeat endpoint; the agent VM is confined to it`.

### Task 9: `agent_host` role

**Files:**
- Create: `roles/agent_host/tasks/main.yml`, `roles/agent_host/defaults/main.yml`,
  `roles/agent_host/templates/{compose.yml.j2,hermes-config.yaml.j2,agent-heartbeat.sh.j2,agent-heartbeat.service.j2,agent-heartbeat.timer.j2}`
- Modify: `playbooks/agent.yml` (the `agent` play imports `agent_host`), `scripts/agent-host-test.py`
- Modify: `inventories/prod/group_vars/all/main.yml` (`hermes_dashboard_port: 9119`, `hermes_discord_allowed_users`,
  `hermes_discord_home_channel`, `hermes_chat_model`, `hermes_mcp_read_tools`)
- Modify: `secrets/edge.sops.yaml` (owner adds `hermes_discord_bot_token`, `hermes_openrouter_api_key`),
  `scripts/secret_keys.py` if it lists owner-supplied keys, `secrets/README.md`

**Interfaces:**
- Consumes: `hermes_image`, `hermes_sandbox_image` (Task 3); `llm_tailnet_host`, `ollama_port` (Task 5);
  `gatus_heartbeat_agent_token`, endpoint `home_agent-heartbeat` (Task 8); `HS3.cron_keys`, `HS8.socket_mount`,
  `HS10.token_check`.
- Produces: compose project at `/opt/hermes` with service `hermes` and volume `hermes-data`; env file
  `/opt/hermes/hermes.env` (mode `0600`); `/usr/local/sbin/agent-heartbeat`; variable `hermes_dashboard_enabled`
  (default `false`; Task 12 sets it `true`).

- [ ] **Step 1: Write the failing tests** in `scripts/agent-host-test.py`, class `Hermes`:

```python
def test_config_is_the_spec(self):
    c = yaml.safe_load(render("roles/agent_host/templates/hermes-config.yaml.j2"))
    self.assertEqual(c["terminal"], {"backend": "docker", "docker_network": False, ...})   # plus the HS8 image key
    self.assertEqual(c["approvals"]["mode"], "manual")
    self.assertIs(c["cron"]["allow_agent_scheduling"], False)
    self.assertEqual(c["cron"]["model_provider"], "custom")
    self.assertEqual(c["cron"]["base_url"], f"http://{V['llm_tailnet_host']}:11434/v1")    # key per HS3.cron_keys
    self.assertNotIn("fallback_providers", c)
    self.assertEqual(list(c["mcp_servers"]), ["xstockstrat-staging"])
    s = c["mcp_servers"]["xstockstrat-staging"]
    self.assertEqual(s["url"], f"https://{V['staging_public_hostname']}/agent")
    self.assertEqual(s["auth"], "oauth")

def test_only_read_tools_are_included(self):
    tools = V["hermes_mcp_read_tools"]
    self.assertTrue(all(re.match(r"^(list_|get_|query_)", t) or t == "screen_symbols" for t in tools))
    for t in ("run_backtest", "run_fundamentals_scan", "extract_email_content", "extract_website_content",
              "set_strategy_live", "ingest_signal", "emit_alert", "set_config", "test_formula"):
        self.assertNotIn(t, tools)

def test_env_file_has_no_forbidden_variable(self):
    env = render_env()                      # the task's content, with fake secrets
    self.assertEqual(env["DISCORD_ALLOWED_USERS"], V["hermes_discord_allowed_users"])
    for name in env:
        self.assertNotRegex(name, r"^(API_SERVER_|TELEGRAM_|SLACK_|WHATSAPP_)")
        self.assertNotRegex(name, r"DASHBOARD.*(USER|PASSWORD)")
    self.assertNotIn("DISCORD_REQUIRE_MENTION", env)

def test_secrets_never_reach_compose_or_argv(self):
    self.assertNotIn("sk-or-", render("roles/agent_host/templates/compose.yml.j2", **fake_secrets()))
    self.assertTrue(find_task(TASKS, "Hermes env file")["no_log"])
    self.assertNotIn("$HEARTBEAT_AGENT_TOKEN", curl_argv(render("roles/agent_host/templates/agent-heartbeat.sh.j2")))

def test_heartbeat_reports_the_first_failing_check(self):
    # runs the rendered script against fake docker/curl/hermes binaries on PATH
    self.assertEqual(pushed(hermes="unhealthy"), "success=false&error=hermes")
    self.assertEqual(pushed(ollama="down"), "success=false&error=ollama")
    self.assertEqual(pushed(token="refused"), "success=false&error=mcp-auth")
    self.assertEqual(pushed(token="unreachable"), "success=true")          # Review Focus 3
    self.assertEqual(pushed(), "success=true")
```

- [ ] **Step 2:** Run `python3 scripts/agent-host-test.py`. Expected: FAIL (no templates). The `unreachable` case is the
  one that pins Review Focus 3: a network error to the portal is not `mcp-auth`.
- [ ] **Step 3: Implement.** Compose: one service from `hermes_image`, `env_file`, named volume `hermes-data` at
  `/opt/data`, `HS8.socket_mount`, `mem_limit` from `HS9.rss` with headroom inside 3 GiB, the sandbox image pre-pulled by
  digest. No published port while `hermes_dashboard_enabled` is false. `config.yaml` is bind-mounted read-only with the
  SSO P1 hash-compare restart (a mounted file has no handler). The heartbeat script pushes to
  `https://{{ status_private_hostname }}/api/v1/endpoints/home_agent-heartbeat/external` with the token on curl's stdin,
  every 5 min by timer. `hermes_mcp_read_tools` is built from staging's live `tools/list` under spec § 6.2's rule and
  committed as an explicit list.
- [ ] **Step 4:** Run `python3 scripts/agent-host-test.py && ansible-lint && python3 scripts/secrets-keys-test.py`.
  Expected: PASS.
- [ ] **Step 5:** Commit: `feat(agent): Hermes role (compose, config, env file, heartbeat)`.

### Task 10: Build `hermes` (owner) and prove H2

- [ ] **Step 1:** The owner adds `hermes_discord_bot_token` and `hermes_openrouter_api_key` to SOPS. Create the VM per
  Q3, add its host key under the alias `hermes`, bootstrap as Task 6 Step 2 with a `tag:agent` key, run `agent-host`
  with `host: hermes`, then `deploy` (so the edge learns `agent_vm_ips`).
- [ ] **Step 2:** On the VM: `docker compose -p hermes exec hermes hermes mcp login xstockstrat-staging` as `david`, by
  `HS4.login_flow`. Expected: the tool list shows only `hermes_mcp_read_tools`.
- [ ] **Step 3: Discord checks.** The owner's DM gets an answer. A second account's DM is refused. A sandboxed `curl`
  fails with no network. A risky command waits for the Approve button.
- [ ] **Step 4: Job checks.** A scheduled job pinned to Ollama runs a read-only report against staging and posts to the
  home channel. More than 2 h later, with no use in between, it succeeds again.
- [ ] **Step 5: Guard checks.** `set_strategy_live` is absent from the tool list. With `david`'s Hermes token on
  `POST /agent` directly (test only), a write tool → `403`.
- [ ] **Step 6: Failure checks.** `systemctl stop ollama` on `llm` → the job fails in Discord and Gatus shows
  `agent-heartbeat` red with `ollama`; start it again → green. On the VM, `ss -ltn` shows no `8642`.
- [ ] **Step 7: Cut-off check.** Remove the client from `authelia_oidc_clients` on a branch, `deploy` from it → within
  1 h the heartbeat is red with `mcp-auth`, while Claude.ai's staging connector still lists tools. Deploy `main` again and
  repeat Step 2.
- [ ] **Step 8: Reboot check (Review Focus 1).** Reboot the VM. Expected: within 11 min the heartbeat is green, with no
  login, and the next scheduled job posts.
- [ ] **Step 9:** The owner settles Q10. If tools are added: one edit to `hermes_mcp_read_tools`, its test, a converge.
- [ ] **Step 10:** Record every output in the spec's § 7 record. No token, ID or address.

---

## Phase H3: dashboard

### Task 11: Edge wiring for `hermes.private`

**Files:**
- Modify: `inventories/prod/group_vars/all/main.yml` (`hermes_private_hostname: "hermes.{{ private_zone }}"`,
  `sso_groups` gains `hermes`, the `hermes` client)
- Modify: `roles/stack/templates/authelia-config.yml.j2` (a third client shape, `kind: public_web`)
- Modify: `roles/stack/templates/Caddyfile.j2`, `roles/tailscale/tasks/main.yml` (the split-horizon `_names`),
  `roles/stack/templates/gatus-config.yaml.j2`
- Modify: `scripts/authelia-config-test.py`, `scripts/caddy-routing-test.sh`, `scripts/portal-zones-test.py`,
  `scripts/gatus-config-test.py`, `scripts/sso-sync-test.py` if it pins the group list
- Modify: `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md` (§ 4.6, § 4.10, § 7, § 10 P7), `docs/runbooks/sso.md`

**Interfaces:**
- Consumes: `agent_tailnet_host`, `hermes_dashboard_port` (Tasks 8, 9); `HS6.callback_path`, `HS6.claims`,
  `HS6.unauth_status`.
- Produces: Authelia client `hermes`; lldap group `hermes`; the name `hermes.private.<domain>`; Gatus probe
  `hermes-private`.

- [ ] **Step 1: Write the failing tests.**
  - `authelia-config-test.py`: `len(CLIENTS) == 11`; `sso_groups` ends with `"hermes"`; and

```python
self.assertEqual(CLIENTS["hermes"], {"client_id": "hermes", "authorization_policy": "hermes", **common, "public": True,
    "token_endpoint_auth_method": "none", "redirect_uris": [f"https://hermes.{V['private_zone']}{HS6_CALLBACK_PATH}"],
    "scopes": ["openid", "profile", "email"], "grant_types": ["authorization_code"]})   # plus claims_policy per Q9
```
  - `portal-zones-test.py`: `hermes_private_hostname` is under `*.private`, is in the split-horizon `_names`, and no
    `hermes` service name exists under `*.ts`.
  - `gatus-config-test.py`: probe `hermes-private`, `url: https://{{ hermes_private_hostname }}/`, condition
    `[STATUS] == <HS6.unauth_status>`.
  - `caddy-routing-test.sh`: a member's `GET https://hermes.private…/` reaches the mock on `9119`; from outside the
    tailnet it is refused like every `*.private` name; the access-log line for `GET /auth/callback?code=x&state=y` holds
    no `code=`; the agent's own address gets `403` (Task 8's rule).
- [ ] **Step 2:** Run the four tests. Expected: FAIL.
- [ ] **Step 3: Implement.** The four EDGE-07 places: the hostname variable, a `@hermes host` handle under
  `*.{{ private_zone }}` after `import deny_staging_vm` with `reverse_proxy {{ agent_tailnet_host }}:{{ hermes_dashboard_port }}`
  and no `trusted_proxies` change (EDGE-02), the `_names` list, the Gatus probe. The zone's logger already drops queries.
  The template's third branch renders the test's dictionary. `sso_groups` gains `hermes`, which renders the policy and
  makes `ensure` create the group.
- [ ] **Step 4:** Run the four tests plus `python3 scripts/sso-stack-test.py`. Expected: PASS; the ten earlier clients
  render byte-identically.
- [ ] **Step 5:** Merge, `deploy`, `verify`. Expected: the ensure summary lists group `hermes` created once; `verify`
  green; `hermes-private` red until Task 12.
- [ ] **Step 6:** Commit: `feat(edge): hermes.private, its Authelia client and group`.

### Task 12: Turn the dashboard on and prove H3

**Files:**
- Modify: `roles/agent_host/templates/compose.yml.j2`, the env-file task, `roles/agent_host/templates/hermes-config.yaml.j2`,
  `scripts/agent-host-test.py`, `inventories/prod/group_vars/all/main.yml` (`hermes_dashboard_enabled: true`)

- [ ] **Step 1: Write the failing test.**

```python
def test_dashboard_is_oidc_only_on_the_tailnet_address(self):
    env = render_env(hermes_dashboard_enabled=True)
    self.assertEqual(env["HERMES_DASHBOARD"], "1")
    self.assertEqual(env["HERMES_DASHBOARD_OIDC_ISSUER"], f"https://{V['authelia_public_hostname']}")
    self.assertEqual(env["HERMES_DASHBOARD_OIDC_CLIENT_ID"], "hermes")
    self.assertEqual(env["HERMES_DASHBOARD_PUBLIC_URL"], f"https://{V['hermes_private_hostname']}")
    compose = yaml.safe_load(render("roles/agent_host/templates/compose.yml.j2", hermes_dashboard_enabled=True, vm_tailnet_ip="100.64.0.8"))
    self.assertEqual(compose["services"]["hermes"]["ports"], ["100.64.0.8:9119:9119"])
    c = yaml.safe_load(render("roles/agent_host/templates/hermes-config.yaml.j2", hermes_dashboard_enabled=True, edge_tailnet_ip="100.64.0.1"))
    self.assertEqual(c["dashboard"]["trusted_proxies"], ["100.64.0.1"])
```

- [ ] **Step 2:** Run it. Expected: FAIL. **Step 3:** Implement. **Step 4:** Run it. Expected: PASS. Commit:
  `feat(agent): Hermes dashboard behind Authelia`.
- [ ] **Step 5:** The admin adds `david` to group `hermes` in lldap's UI. Run `agent-host` with `host: hermes`.
- [ ] **Step 6: H3 pass condition (owner).** `david` opens `https://hermes.private.<domain>`, signs in at Authelia with
  the second factor and lands on the dashboard. `david_admin` (outside `hermes`) is refused by Authelia (Review Focus 5).
  No basic-auth form exists at any dashboard path. From the LAN, `curl -m 5 http://<VM LAN IP>:9119/` fails. Gatus
  `hermes-private` green. `verify` green. Record the outputs in the spec's § 7 record.

### Task 13: Docs teardown

**Files:**
- Create: `docs/runbooks/hermes-agent.md` (Discord setup, first login, re-login, cutting Hermes off, secret rotation,
  rebuild, what the heartbeat's three errors mean)
- Modify: `CLAUDE.md` (one Context Guide row), `docs/runbooks/home-side.md` (both guests), `docs/runbooks/alerts.md`,
  `docs/runbooks/onboard-service.md` if it names `tag:agent`'s owner, `secrets/README.md`, `docs/versions.md`,
  `docs/decisions.md` (one entry: Hermes replaces OpenClaw, and each trap the build hit), `README.md` if it lists workflows

- [ ] **Step 1:** Write the runbook from the steps actually run in Tasks 6, 10 and 12.
- [ ] **Step 2:** Re-read every doc touched in this plan against the code. Run
  `grep -rn -i 'openclaw' . --exclude-dir=.git`. Expected: no match outside this plan and the spec's history line.
- [ ] **Step 3:** Set the spec's status to "built: H0–H3 done <date>; H4 deferred". Commit:
  `docs: Hermes agent runbook and references`.

## Not in this plan

- xstockstrat prod (spec H4): designed when prod runs `oidc`.
- xstockstrat's `local` and `both` modes: unsupported by decision (H12).
- `hermes-data` backups (Q4), unless the owner answers otherwise.
- The catalogue of scheduled jobs: the owner creates jobs at runtime.
- xstockstrat feature 363 (granular scopes).
