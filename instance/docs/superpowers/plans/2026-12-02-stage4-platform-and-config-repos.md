# Stage 4: Platform Repo, Config Repo and Cutover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The edge platform lives in the public `davcs86/homelab-node-edge` with clean history, the owner's instance in the private `davcs86/homelab-node-edge-config-private`, and deploys run from the config repo with no change on the droplet.

**Architecture:** Workflows first become reusable (`workflow_call`) with thin local callers inside `homelab-edge`, so the logic is proven before anything moves. The platform tree is then copied to the new repo as one commit, the instance directory to the private repo, and the callers are repointed at a pinned platform commit. Tenant manifests move to their own repos and are vendored by the bump. The home side stays in `homelab-edge` as reusable workflows until stage 6.

**Tech Stack:** GitHub Actions reusable workflows, Dependabot, Ansible, SOPS with age, bash, Python 3.

**Spec:** `docs/superpowers/specs/2026-12-02-platform-and-config-repos-design.md`. Requires stages 1-3 merged; paths are as stage 3 leaves them (`instance/`, `examples/instance/`, `scripts/instance.py`).

## Global Constraints

- Repositories: `davcs86/homelab-node-edge` (platform, public), `davcs86/homelab-node-edge-config` (template, public), `davcs86/homelab-node-edge-config-private` (instance, private, GitHub Free). All MIT.
- The platform repo holds no secret and no environment; its CI uses only `examples/instance/`.
- The platform repo's history starts from one commit; nothing of `homelab-edge`'s history is imported.
- Only one repository may be able to deploy the edge at any moment.
- The config repo pins the platform by commit; Dependabot moves the pin to the commit of the newest platform release tag.
- In the private config repo: deploy secrets are repository secrets, there is no `production` environment, `main` is unprotected, and workflows push state with their own token (spec 6.9, the owner's decision).
- `deploy` requires a typed confirmation input equal to the instance's edge host name.
- Merging a bump deploys nothing. EDGE-01 and EDGE-10 still hold.
- This session can write only to `homelab-edge`; each new repo must be attached with write access before its task starts.

## Review Focus

1. A caller workflow whose `uses:` pin differs from another caller's, or from the `platform_ref` input: `check-instance` fails and names both. (Task 1)
2. `deploy` run with a wrong or empty confirmation: it stops before any secret is used. (Task 1)
3. A tenant image whose source commit has no `edge-tenant.yml`: the bump proposes nothing and says why. (Task 5)
4. The plan-mode deploy on a task that is not check-safe: it reports "would run" and executes nothing on the droplet. (Task 2)
5. The history scan meeting an owner string in a file added after stage 3: the first push is blocked. (Task 3)

---

### Task 1: Reusable workflows with local callers (in `homelab-edge`)

**Files:**
- Rename and convert to `on: workflow_call`: `.github/workflows/deploy.yml` to `edge-deploy.yml`, `verify.yml` to `edge-verify.yml`, `init-secrets.yml` to `edge-init-secrets.yml`, `node-admin.yml` to `edge-node-admin.yml`, `bump-tenants.yml` to `edge-bump-tenants.yml`; create `edge-check-instance.yml` from the `instance` CI job
- Create thin callers under the old names: `deploy.yml`, `verify.yml`, `init-secrets.yml`, `node-admin.yml`, `bump-tenants.yml`, `check-instance.yml`
- Modify: `.github/actions/setup/action.yml`, `scripts/workflow-push-test.py`, `scripts/check-instance.sh`, `docs/runbooks/github-push-token.md`
- Create: `scripts/callers-test.py`

**Interfaces:**
- Each reusable workflow takes inputs `platform_repository` (default: the repository that defines it), `platform_ref` (required), and its own inputs (`mode`, `rotate_deploy_key`, `tenant`, `digests`, `confirm`, …); secrets arrive with `secrets: inherit`.
- Each reusable workflow checks out two trees: the caller's repository at `.` as the instance (`EDGE_INSTANCE_DIR` points at it, or at `instance/` while both live in one repo: input `instance_path`, default `.`), and `platform_repository` at `platform_ref` into `platform/`. All platform code runs from `platform/`.
- State commits use a `state_token` secret when the caller provides one, else the workflow token. `homelab-edge` keeps passing `PUSH_TOKEN`; the private config repo passes nothing.
- `edge-deploy.yml` input `confirm`: the first step fails unless it equals the inventory's edge host name; it runs before any step that reads a secret.
- A caller is at most the trigger, one `uses:`, `with:` and `secrets: inherit`. In this task the callers use `./.github/workflows/edge-<name>.yml` and pass `platform_ref: ${{ github.sha }}`, `instance_path: instance`.
- `scripts/check-instance.sh` gains: every caller in `<instance>/.github/workflows/` names the same platform commit, and `platform_ref` equals it.

- [ ] **Step 1: Write failing tests** in `scripts/callers-test.py`:

```python
def test_callers_are_thin(self): ...                 # each caller: one job, key `uses`, no `steps`, `secrets: inherit`
def test_reusable_workflows_take_platform_ref(self): ...
def test_deploy_confirms_before_any_secret(self): ... # first step checks `confirm`; no `secrets.` reference earlier
def test_two_trees_are_checked_out(self): ...
def test_mismatched_pins_fail_check_instance(self): ... # fixture instance with two different SHAs -> non-zero, both named
```

  and update `scripts/workflow-push-test.py` for the renamed files and the `state_token` rule (still: no app token; `PUSH_TOKEN` only in callers of the three state-committing workflows).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Convert the workflows and add the callers.**
- [ ] **Step 4: Run** the tests, `yamllint`, `actionlint` if available. Expected: pass.
- [ ] **Step 5: Commit** `refactor(ci): reusable workflows with thin callers`. The owner runs `verify`, then `deploy` (tailnet) with the confirmation: both green, no difference.

### Task 2: Plan-mode deploy

**Files:**
- Modify: `.github/workflows/edge-deploy.yml` (mode `plan`), `playbooks/site.yml` and roles where a task is not check-safe (`command`/`shell` tasks get `check_mode: false` only when read-only, otherwise a `when: not ansible_check_mode` and a debug "would run"), `docs/runbooks/recovery.md`
- Create: `scripts/plan-report.py`, `scripts/plan-report-test.py`

**Interfaces:**
- `mode: plan` runs `ansible-playbook playbooks/site.yml --check --diff` over the tailnet and pipes the JSON callback output to `scripts/plan-report.py`, which prints one line per task that reports `changed`, with host and task name, and exits 1 when the list is non-empty unless `--allow <file>` lists that task. Secrets never appear: diffs of `no_log` tasks are already suppressed, and the report prints task names only.
- A committed allow-list `plan-allow.txt` in the platform names tasks that always report changed in check mode, each with a one-line reason.

- [ ] **Step 1: Write failing tests** in `scripts/plan-report-test.py`: a fixture callback JSON with one changed task exits 1 and names it; with that task allowed, exits 0; a `no_log` task's diff is never printed.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the mode and the report; walk the playbook once in check mode against the edge and make each non-check-safe task either read-only or skipped with a "would run" debug.
- [ ] **Step 4: Owner runs** `deploy` with `mode: plan` right after a normal deploy. Expected: an empty change list (or only allow-listed tasks).
- [ ] **Step 5: Commit** `feat(deploy): plan mode reports what a deploy would change`.

### Task 3: Populate the platform repo

**Files (in `davcs86/homelab-node-edge`):** everything in `homelab-edge` except `instance/`, the home-side paths (`roles/db_host`, `roles/app_host`, `playbooks/db.yml`, `playbooks/app.yml`, `tools/`, `templates/app-deploy`, their workflows, tests and runbooks) and `.git`. Plus:
- Create: `scripts/export-platform.sh` (in `homelab-edge`), `scripts/history-scan.sh`, `.github/workflows/release.yml`, `.github/dependabot.yml`
- Modify: `README.md` (what the platform is, how to create an instance), `ci.yml` (job `platform` only: `platform-home-on` and `examples/instance-home/` go to the home repo, stage 6)

**Interfaces:**
- `scripts/export-platform.sh <target dir>`: copies the platform tree by an explicit include list, then runs `scripts/history-scan.sh <target dir> <instance dir>/owner-strings.txt` and fails on any hit.
- `scripts/history-scan.sh`: fails on a match of any owner pattern, any `ssh-ed25519 AAAA` or `age1` recipient, any `ENC[AES256_GCM` ciphertext, outside `examples/instance/secrets/`; then runs the secret scanner the repo already uses. In the platform's own CI it runs without owner patterns (shapes only).
- `release.yml`: on a manual run with a version, checks `ci` is green on `main`, then creates tag `vX.Y.Z` and a GitHub release with the commit list since the previous tag.

- [ ] **Step 1: Write `scripts/history-scan.sh` and its test** `scripts/history-scan-test.sh` (a temp tree with a planted domain, a planted recipient and planted ciphertext each fail; the example's secrets directory passes).
- [ ] **Step 2: Run** `scripts/export-platform.sh /tmp/platform`. Expected: the scan passes; in `/tmp/platform`, `EDGE_INSTANCE_DIR=examples/instance` and every CI script passes.
- [ ] **Step 3: Commit `/tmp/platform` as the single first commit** on top of the repo's existing licence commit, push, and confirm `ci` is green there with no secret configured.
- [ ] **Step 4: Tag `v0.1.0`** with `release.yml`.

### Task 4: Populate the config template and the private config repo

**Files (in `davcs86/homelab-node-edge-config`):** the contents of the platform's `examples/instance/` at the repo root; `.github/workflows/{deploy,verify,init-secrets,node-admin,bump-tenants,check-instance}.yml` as callers of `davcs86/homelab-node-edge/.github/workflows/edge-<name>.yml@<sha of v0.1.0>`; `.github/dependabot.yml` (ecosystem `github-actions`, weekly, cooldown 14 days); `.github/workflows/refresh.yml`; `README.md` (setup guide).

**Files (in `davcs86/homelab-node-edge-config-private`):** the contents of `homelab-edge`'s `instance/` at the repo root; the same six callers; `db-host.yml` and `app-host.yml` callers (Task 6); `.github/dependabot.yml`.

**Interfaces:**
- `refresh.yml` in the template: weekly; copies `examples/instance/` (all but `.github/`) from the newest platform release; commits with the workflow token when something changed.
- Both repos' callers pass `platform_ref` equal to the pinned commit; `check-instance.yml` runs on every pull request and push.
- Setup guide: create a private repo from the template; fill the values `schemas/instance.schema.json` requires; add the deploy secrets; run `init-secrets`; run `deploy` in `provision`, then `bootstrap`, then `tailnet` mode.

- [ ] **Step 1: Add `schemas/instance.schema.json` to the platform** (required instance values; checked by `check-instance.sh`) with a test on the example, and release `v0.1.1`.
- [ ] **Step 2: Populate the template repo;** confirm `check-instance` is green there. The owner ticks "Template repository".
- [ ] **Step 3: Populate the private repo** from `instance/`. Do not add secrets yet. Confirm `check-instance` is green (it needs none).
- [ ] **Step 4: Prove the template:** create a throwaway private repo from it, run `check-instance`, delete it. Expected: green with `example.com` values (spec pass condition 6).

### Task 5: Manifests in tenant repos, vendored by the bump

**Files:**
- Platform: `scripts/bump-tenant.sh`, `scripts/bump-image-pin-test.py`, `scripts/tenant_model.py` (registry `manifest` records `{path, source, commit}`), `schemas/tenant-registry.schema.json`, `docs/runbooks/onboard-service.md`
- Each of `davcs86/commsgun`, `davcs86/happybabytracker`, `davcs86/webhooks-mcp`: create `edge-tenant.yml` (the manifest from the config repo, unchanged), `scripts/edge-manifest-test.sh`, a CI step running it; modify the docs that name `homelab-edge` as where bumps land and where the env contract is declared

**Interfaces:**
- Bump: after pinning, read the images' source commit, fetch `edge-tenant.yml` from `https://raw.githubusercontent.com/<source>/<commit>/edge-tenant.yml`, write it to `tenants/<tenant>/manifest.yml`, set `manifest.commit` in the registry, and include both in the pull request. If the file is absent at that commit: propose nothing, with the message `<tenant> has no edge-tenant.yml at <commit>; nothing proposed.` A private source uses a token from the secret `TENANT_READ_TOKEN` when set.
- Tenant contract test: `scripts/edge-manifest-test.sh` downloads `schemas/tenant-manifest.schema.json` from the platform at a release tag pinned in the script and validates `edge-tenant.yml` against it; it also asserts every container port in the manifest is one the Dockerfile exposes.

- [ ] **Step 1: Write failing tests** in `scripts/bump-image-pin-test.py` class `Tenant`: `test_manifest_is_vendored_from_the_image_commit`, `test_missing_manifest_proposes_nothing`, `test_manifest_change_appears_in_the_pr_diff`, `test_private_source_uses_the_read_token`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run:** pass. Release the platform.
- [ ] **Step 5: Open one PR per tenant repo** adding `edge-tenant.yml`, the test and the doc changes (`README.md`, `CLAUDE.md` rule on the edge contract, `docs/release.md`, `docs/contracts.md` C7/C8 wording, the constitutions' evidence paths: the edge repos are now `davcs86/homelab-node-edge` and the owner's private config repo, bumps land in the config repo).
- [ ] **Step 6: After those merge and publish images,** a `bump-tenants` run in the config repo proposes pins plus the vendored manifest with no content change.

### Task 6: Home side as reusable workflows (in `homelab-edge`)

**Files:**
- Convert: `.github/workflows/db-host.yml` to reusable `home-db-host.yml`, `app-host.yml` to `home-app-host.yml`
- Create in the private config repo: callers `db-host.yml`, `app-host.yml`, pinned to a commit of `davcs86/homelab-edge`
- Modify: `playbooks/db.yml`, `playbooks/app.yml` (shared roles come from the platform tree), home tests

**Interfaces:**
- The home workflows check out three trees: the caller (instance) at `.`, the home repo at `home_ref` into `home/` (`davcs86/homelab-edge` until stage 6's cutover, then `davcs86/homelab-node-home`), and `davcs86/homelab-node-edge` at `platform_ref` into `platform/`. `ANSIBLE_ROLES_PATH` is `home/roles:platform/roles`; the setup action, `scripts/runner-tailnet.sh` and the sops and tailscale pins come from `platform/`.
- Inputs `home_ref` and `platform_ref`; secrets inherited from the config repo.

- [ ] **Step 1: Write the failing test** `scripts/home-callers-test.py`: three checkouts, the roles path, no copy of `roles/tailnet_host` or `roles/docker` left in the home tree after Task 7.
- [ ] **Step 2: Implement.** **Step 3: Run:** pass.
- [ ] **Step 4: Commit** `refactor(home): db-host and app-host as reusable workflows over three trees`.

### Task 7: Cutover

No code beyond removals; this is the runbook, executed with the owner. Record each step's output in `instance/docs/cutover-2026.md` in the private repo.

- [ ] **Step 1: Freeze.** In `homelab-edge`, disable the `deploy`, `init-secrets`, `node-admin` and `bump-tenants` workflows (Actions → workflow → Disable).
- [ ] **Step 2: Sync state.** Copy `instance/` once more into the private repo so `generated.yml`, `known_hosts` and the auth-key files are current; `git diff --stat` between the two trees is empty.
- [ ] **Step 3: Owner adds the deploy secrets** to the private repo (DigitalOcean tokens, deploy SSH key, SOPS key) as repository secrets.
- [ ] **Step 4: `check-instance`** in the private repo. Expected: green.
- [ ] **Step 5: `deploy` with `mode: plan`** from the private repo. Expected: an empty change list.
- [ ] **Step 6: `deploy` (tailnet) and `verify`** from the private repo. Expected: green; the state commit lands in the private repo.
- [ ] **Step 7: `db-host` and `app-host`** from the private repo in their verify modes. Expected: green.
- [ ] **Step 8: Strip `homelab-edge`:** remove everything Task 3 exported and `instance/`; keep the home-side paths, the two reusable home workflows and their tests. Replace `README.md` with pointers to the three new repos. Close PR #166's successors as needed.
- [ ] **Step 9: Confirm** no workflow in `homelab-edge` references an edge secret (`scripts/home-callers-test.py`), and delete the `production` environment's edge secrets there.

Rollback before Step 8: disable the private repo's workflows, copy the state files back into `homelab-edge`'s `instance/`, re-enable its workflows.

### Task 8: Dependabot and the first platform bump

- [ ] **Step 1: Release a trivial platform change** (a docs line) as the next tag.
- [ ] **Step 2: Wait for, or trigger, Dependabot** in the private repo. Expected: one pull request moving every caller to the new tag's commit; `check-instance` green on it. If Dependabot does not rewrite commit-pinned reusable-workflow references as needed (to confirm here, spec section 8), add `scripts/bump-platform.sh` to the platform and a caller that opens the same pull request with a token allowed to edit workflow files, and record the reason in `docs/decisions.md`.
- [ ] **Step 3: Merge it and run `deploy` with `mode: plan`.** Expected: an empty change list.

## Pass conditions (spec section 7)

1. `scripts/history-scan.sh` finds nothing in the platform repo.
2. The platform's CI is green using only `examples/instance/`, with no secret configured.
3. The plan-mode deploy from the private repo reports no change.
4. `deploy` and `verify` from the private repo are green; the state commit lands there.
5. A platform bump and a tenant bump pull request are each opened by automation and pass `check-instance`.
6. A throwaway instance from the template passes `check-instance`.
7. After Task 7 Step 8, no workflow in `homelab-edge` can reach the edge.

## Steps only the owner can do

- Attach the new repos to the working session with write access.
- Tick "Template repository" on `homelab-node-edge-config`.
- Add the deploy secrets to the private repo (Task 7 Step 3).
- Disable and re-enable workflows; approve each deploy.
- Merge the three tenant-repo pull requests of Task 5.
