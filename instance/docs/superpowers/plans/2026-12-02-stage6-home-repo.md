# Stage 6: Home-Side Repo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The home-side code lives in the public `davcs86/homelab-node-home` with clean history, the config template offers an optional home section, and `homelab-edge` is archived.

**Architecture:** The same export-and-scan and thin-caller pattern as stage 4. The home repo depends on the platform as a checked-out tree for shared roles and tooling, and on the one private config repo for values and secrets.

**Tech Stack:** Ansible, GitHub Actions reusable workflows, Dependabot, bash, Python 3.

**Spec:** `docs/superpowers/specs/2026-12-02-home-repo-design.md`. Requires stage 4's cutover done; `homelab-edge` then holds only the home-side paths.

## Global Constraints

- Repository `davcs86/homelab-node-home`, public, MIT. No secret and no environment in it.
- Its history starts from one commit; nothing of `homelab-edge`'s history is imported.
- No copy of platform code: `roles/tailnet_host`, `roles/docker`, the setup action, `scripts/runner-tailnet.sh`, and the sops and tailscale pins come from `davcs86/homelab-node-edge` at a pinned commit.
- One private config repo serves both sides. EDGE-01 holds for the home pins file; EDGE-10 holds for the Gatus heartbeat keys the home pushers use.
- Nothing changes on the DB host, the app VMs or the Proxmox node.

## Inputs from stages 3 and 4 (owner's answers, 2026-12-04)

Settled while building stage 3 Task 4e and exporting the platform; stage 6 starts from them. Nothing here is built in this stage's repo yet.

- **Where the home pieces live.** The home example, the `platform-home-on` CI job and the tests of home features belong to `homelab-node-home`, not to the platform. The platform export (stage 4 Task 3) leaves out `examples/instance-home/` and the job; the platform keeps only the `platform` job.
- **What exists.** `examples/instance-home/` is built in `homelab-edge` as a full example instance, not a fragment: the platform's `examples/instance/` plus the home peers (groups `database` and `apps`, the home tags in its policy, the app sites, OIDC clients and SSO groups, `db_*`, `pgbackrest_*`, the backup host, `edge_monitors`) with `backup_remote_enabled` and `pgbackrest_repo_enabled` on. Its secrets are made by `scripts/example-secrets.py --home` and encrypted to the platform's test key. Task 1's "fragment overlaid on the example" text predates this: decide at Task 1 whether to keep it full (no overlay logic) or reduce it to a fragment.
- **The home-bound tests.** Tests with `tenant_test_vars.home_only` are skipped on the platform's example and run on the home example. They stay in the platform's `scripts/`; the home repo's CI runs them from the platform checkout against its own example. Open: `tenant_test_vars.require_example()` and `scripts/caddy-routing-test.sh` accept only the two examples inside the platform tree, so one of them changes to accept an example outside it (an environment variable naming it), or the platform keeps a copy of the home example for tests.
- **The secret guards follow the example.** Today `history-scan.sh`, its test and the test-key recipient check in `ci.yml` exempt `examples/instance-home/` by name. When it leaves the platform, the platform drops that exemption; the home repo's scan and CI carry the equivalent for its own example, and read the test key from the platform checkout (`platform/examples/instance/secrets/test-age-key.txt`): the private half exists once.
- **Tests that read the DB host's roles.** The export excludes `roles/db_host`, so tests that need those roles fail in the exported platform (seen: `secrets-keys`' pgBackRest switch test). They move with the home side or run only when the role is present.
- **No silent skips.** The home CI fails when a home-bound suite runs with its `home_only` tests skipped.

- **Home workflows' checkouts.** `home_ref` is a commit of `davcs86/homelab-node-home` and `platform_ref` one of `davcs86/homelab-node-edge`. Platform workflows differ: they check the platform out at `job.workflow_sha` and take no `platform_ref` input (stage 4 Task 4), so Task 1 decides whether the home workflows follow that shape (own commit from `job.workflow_sha`, platform commit from an input) or keep both inputs.
- **Platform code that names the owner's home keys.** `CORE_OIDC_CLIENT_KEYS` (xstockstrat), `db_role_xstockstrat_*` and `app_gate_xstockstrat_*` in `scripts/core_secret_keys.py` and `scripts/init_secrets.py` still sit in the platform. Task 1 moves them to the home side or makes them data in `home.sops.yaml`'s owner list.
- **Secrets and the schema.** The home side's secrets are `home.sops.yaml` (stage 3 Task 5); the platform's `edge.sops.yaml` fallback goes away in Task 5 part 3, before the home callers repoint. The home instance values validate against `schemas/instance.schema.json` plus `schemas/instance-home.schema.json`.
- **The callers.** `db-host.yml` and `app-host.yml` callers (stage 4 Task 6) are created in the private config repo against `davcs86/homelab-node-home` directly once it exists; until then they pin a `homelab-edge` commit.

## Inputs from the rename (owner's answers, 2026-12-06)

This plan's text still uses the old names; the rename sweep rewrites them.

**Names.** The owner renames the repositories in one sitting; one sweep then updates every reference and the platform
releases `v0.2.0`. `homelab-edge` keeps its name until it is archived (Task 4).

| Before | After |
|---|---|
| `davcs86/homelab-node-edge` | `davcs86/homelab-platform` |
| `davcs86/homelab-node-edge-config` | `davcs86/homelab-platform-config` |
| `davcs86/homelab-node-edge-config-private` | `davcs86/homelab-platform-config-private` |
| `davcs86/homelab-node-home` | `davcs86/homelab-proxmox` |
| `davcs86/homelab-node-kit` | `davcs86/homelab-tenant-kit` |
| `davcs86/homelab-node-tenant` | `davcs86/homelab-tenant-template` |
| reusable workflows `edge-<name>.yml` | `platform-<name>.yml` |
| `EDGE_INSTANCE_DIR` | `PLATFORM_INSTANCE_DIR` |
| a tenant's `edge-tenant.yml`, `scripts/edge-manifest-test.sh` | `platform-tenant.yml`, `scripts/platform-manifest-test.sh` |
| kit: `nodekit`, `nodekit.yaml`, `@hom3lab/node-kit-ui`, `-server`, module `.../homelab-node-kit/go` | `tenantkit`, `tenantkit.yaml`, `@hom3lab/tenant-kit-ui`, `-server`, `.../homelab-tenant-kit/go` |

**What the Proxmox side becomes.** The platform is the DigitalOcean instance; Proxmox nodes join it over the tailnet.
Terraform creates the nodes' LXCs and VMs (`docs/decisions.md`, Rule 5) and Ansible configures them. Both guest kinds can
run Docker images or Compose, including tenants as the platform runs them. The home repo is `davcs86/homelab-proxmox` and
holds the Terraform code next to the Ansible roles it already gets in Task 1.

### Can all configuration live in `homelab-platform-config`? (assessment)

Yes for everything that is configuration. Terraform state is the exception, and so is the PVE host's own bootstrap:
both live on the PVE host (owner, 2026-12-06).

| What | Where | Why |
|---|---|---|
| Sites (standalone node or cluster) and guests: name, kind (`lxc` or `vm`), member, template, cores, memory, disks, network, tags, what each guest runs | config repo, one YAML file per site | Values, not code. `homelab-proxmox`'s Terraform reads them with `yamldecode`, the way the platform reads the inventory. |
| Guest configuration (DB host, app VMs, Docker, Compose apps) | config repo `inventory/` | Already there for the DB host and app VMs; new guests are inventory entries. |
| Guest root keys, home service secrets | config repo `secrets/`, SOPS | Same as `home.sops.yaml` today; the workflow decrypts and passes them to Terraform as variables. The Proxmox API token stays on the PVE host. |
| Tenants placed on a guest | config repo `tenants/registry.yml` | Needs a placement field; the platform's Caddy still serves the name and proxies to the guest (Rule 8). |
| Callers (`proxmox-plan.yml`, `proxmox-apply.yml`, `db-host.yml`, `app-host.yml`) | config repo `.github/workflows/` | The thin-caller pattern of stage 4. |
| Terraform code and its provider lock file | `homelab-proxmox` | Code, pinned there (Rule 4: provider by version and lock-file hashes). |
| **Terraform state** | **one per site** on its host's local disk (a cluster's `state_host`), root-only | It holds every secret Terraform touched, so it is in no repository. Terraform runs on the host with the default `local` backend, whose file lock is reliable on a local disk. |
| The PVE host's own setup (Tailscale join, heartbeat, the Terraform binary and provider) | `tools/pve-setup.py` by hand, or a later Ansible play | Terraform drives the PVE API; it does not configure the host it runs on. Binary pinned by checksum, provider by the lock file's hashes (Rule 4). |

It adds about one file per site, one SOPS file and two callers to the config repo; nothing in it conflicts with the
platform side's layout.

What has to be decided before Task 1 builds it:

1. **How a run reaches the state (decided: on the host).** One state per *site*: a standalone node or a Proxmox cluster
   (owner, 2026-12-06: both supported). Each site is one file, `nodes/<site>.yml`, with `kind: standalone` or
   `kind: cluster`; a new site is a new file and one more run of the same code, never a new repository.
   - **Standalone:** the host's Terraform manages only its own guests, through its own API, with its own state.
   - **Cluster:** the file lists the members and names one as `state_host`; Terraform runs there against the cluster's
     API, and each guest names the member it is placed on. A guest that HA moves to another member is not drift: its
     placement is ignored after creation. A two-member cluster needs a QDevice for quorum. The state is copied to a
     second member as well as to the backup host, so losing `state_host` means naming another member and restoring the copy.

   CI joins the tailnet (`scripts/runner-tailnet.sh`), copies the site's file and `homelab-proxmox`'s Terraform code to
   the site's host over SSH, and runs `terraform plan` or
   `apply` there. A workflow `concurrency:` group keeps a second run from starting; the backend's file lock is the second
   guard. A state mounted into the runner over SSHFS is refused: the lock does not reach the server, and a dropped
   connection can truncate the file. Losing a standalone host loses its guests with its state and leaves the other sites alone, so recovery is a fresh apply; a
   corrupt state beside live guests is covered by a ZFS snapshot of the state's directory before each apply and a copy
   on the home backup host. Task 1 checks that the plan output carries no secret: Terraform masks only values marked
   sensitive.
2. **Secret scope.** The `production` environment holds the platform's deploy secrets. A separate `proxmox` environment,
   with its own reviewers, holds the SSH key that reaches the PVE host, and the Proxmox API token stays on the host.
3. **How CI reaches the host.** The policy grants the CI tag SSH to the PVE host only; the PVE API on port 8006 is called
   from the host itself.
4. **Names for guests.** Ansible targets each guest by its tailnet name under `*.ts` (Rule 8), so the inventory never
   depends on Terraform's outputs.
5. **Tenants on guests.** The placement field, how the bump and `check-instance` treat a tenant that is not on the
   platform host, and the Gatus probe through the tailnet. This is a platform feature, scheduled after Task 1.

## Review Focus

1. The home workflows run with a platform commit that lacks a role they need: they fail at checkout or syntax check, before touching a host. (Task 1)
2. An instance with no home section: the platform's `check-instance` passes and validates nothing home-related. (Task 3)
3. An instance with a partial home section (a DB host but no app VMs): accepted, and only the DB host parts are required. (Task 3)
4. A home-side file carrying an owner string: the export's scan blocks the first push. (Task 1)
5. A tenant or app repo still pointing its deploy template at `homelab-edge`: found by the final reference search before archiving. (Task 4)

---

### Task 1: Export and populate the home repo

**Files (in `homelab-edge`):** create `scripts/export-home.sh`
**Files (in `homelab-node-home`):** `roles/db_host`, `roles/app_host`, `playbooks/db.yml`, `playbooks/app.yml`, `tools/`, `templates/app-deploy/`, `versions.yml` (home-only pins), `.github/workflows/{home-db-host,home-app-host,ci}.yml`, `scripts/` (home tests, `history-scan.sh` fetched from the platform at the pinned commit), `examples/instance-home/`, `schemas/instance-home.schema.json`, `docs/runbooks/{db-host,home-side,deploy-compose-app,proxmox-setup}.md`, `README.md`, `AGENTS.md` with `CLAUDE.md` as a symlink, `.github/dependabot.yml`

**Interfaces:**
- `scripts/export-home.sh <target dir>`: copies by an explicit include list, then runs the platform's `history-scan.sh <target dir> <owner-strings file>`; fails on any hit.
- `examples/instance-home/`: inventory fragment (groups `database`, `apps`, home variables, `db_workloads` with one fixture workload), a `home.sops.yaml` encrypted to the example's test key, all on `example.com`.
- `schemas/instance-home.schema.json`: what a home section must supply when present; each part (DB host, app VMs, Proxmox) is optional on its own.
- CI: checks out the platform at the pinned commit, overlays `examples/instance-home/` on the platform's `examples/instance/`, and runs lint, syntax checks and the home tests with no secret.

- [ ] **Step 1: Write the example fragment, the schema and its test** `scripts/instance-home-schema-test.py`: the example validates; a fragment with only a DB host validates; a DB host without its TLS variables fails naming the variable.
- [ ] **Step 2: Rewrite the four runbooks and the README in generic terms;** move owner specifics to the private config repo's `docs/`.
- [ ] **Step 3: Run** `scripts/export-home.sh /tmp/home`. Expected: the scan passes; in `/tmp/home` the CI steps pass against the overlaid example.
- [ ] **Step 4: Commit `/tmp/home` as the single first commit** on top of the licence commit; push; confirm `ci` is green with no secret configured. Tag a first release.

### Task 2: Repoint the private config repo

**Files (in `homelab-node-edge-config-private`):** `.github/workflows/db-host.yml`, `.github/workflows/app-host.yml`, `.github/dependabot.yml`

**Interfaces:** each caller's `uses:` changes from `davcs86/homelab-edge/.github/workflows/home-<name>.yml@<sha>` to `davcs86/homelab-node-home/.github/workflows/home-<name>.yml@<sha>`, with `home_ref` equal to that commit: `home_ref` names `davcs86/homelab-node-home` from here on, and the home workflows check that repository out into `home/` (no `davcs86/homelab-edge` checkout remains). `platform_ref` is unchanged. The platform's `check-instance` already requires each caller's inputs to match its pin.

- [ ] **Step 1: Change the two callers;** `check-instance` green.
- [ ] **Step 2: Owner runs** `db-host` and `app-host` in their verify modes. Expected: green.
- [ ] **Step 3: Owner runs a converge** of each. Expected: no task reports a change on the DB host or the app VMs.
- [ ] **Step 4: Confirm** the Proxmox and DB heartbeats in Gatus stay healthy through the runs (their keys are unchanged).

### Task 3: Optional home section in the config template

**Files (platform):** `scripts/check-instance.sh`, its tests, `docs/` (how to enable a home side)
**Files (`homelab-node-edge-config`):** `.github/workflows/refresh.yml`, `README.md`, the home section's files

**Interfaces:**
- `check-instance.sh`: when the instance has a home section, download `schemas/instance-home.schema.json` from the home repo at the commit the home callers pin and validate against it; with no home section and no home callers, skip silently.
- Template refresh: also copies `examples/instance-home/` from the newest home release into the template, with the home callers present but their triggers documented as optional.

- [ ] **Step 1: Write failing tests** in the platform: `test_no_home_section_is_valid`, `test_partial_home_section_is_valid`, `test_invalid_home_section_names_the_variable`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement;** release the platform.
- [ ] **Step 4: Update the template's refresh job and README;** run it once.
- [ ] **Step 5: Prove it:** create a throwaway instance from the template; `check-instance` passes with the home section emptied and again with the example values. Delete the throwaway.

### Task 4: Archive `homelab-edge`

- [ ] **Step 1: Search for remaining references** to `davcs86/homelab-edge` across the platform, home, config, config template, kit, tenant template and the four app repos (`gh api -X GET search/code -f q='"davcs86/homelab-edge" user:davcs86'`). Expected: only historical docs in the private config repo. Fix anything else with a pull request in its repo; `davcs86/xstockstrat`'s deploy template reference moves to `davcs86/homelab-node-home`.
- [ ] **Step 2: Replace `homelab-edge`'s README** with pointers to `homelab-node-edge`, `homelab-node-home`, `homelab-node-edge-config` and `homelab-node-kit`, and remove every remaining workflow.
- [ ] **Step 3: Owner removes the repository and environment secrets** from `homelab-edge` and archives it.

## Pass conditions (spec section 6)

1. The history scan finds nothing in `homelab-node-home`.
2. Its CI is green with no secret.
3. `db-host` and `app-host` are green from the private config repo against the new repo, and a converge reports no change.
4. A throwaway instance from the template passes `check-instance` with the home section empty and filled.
5. `homelab-edge` is archived and nothing references it.

## Steps only the owner can do

- Attach `homelab-node-home` to the working session with write access.
- Run and approve the home verify and converge workflows.
- Remove secrets from `homelab-edge` and archive it.
