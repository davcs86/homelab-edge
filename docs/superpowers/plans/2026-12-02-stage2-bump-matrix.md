# Stage 2: One Tenant Bump Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One workflow, driven by the tenant registry, replaces `bump-webhooks-mcp.yml`, `bump-commsgun.yml` and `bump-happybabytracker.yml`, opening the same pull requests they open today.

**Architecture:** The registry gains each tenant's source repository and image repositories. A first workflow job asks the tenant model for a matrix; one job per tenant runs a script that holds the logic now copied across three workflow files. `scripts/bump_image_pin.py` is unchanged.

**Tech Stack:** GitHub Actions, bash, Python 3 (unittest with the existing fake registry, git and gh).

**Spec:** `docs/superpowers/specs/2026-12-02-bump-matrix-and-config-boundary-design.md` section 4. Requires stage 1 (`docs/superpowers/plans/2026-12-02-stage1-tenant-manifest.md`) merged.

## Global Constraints

- EDGE-01: pin lines in `versions.yml` keep their exact form; only `scripts/bump_image_pin.py` edits them.
- The workflow uses the workflow token only: no environment, no `PUSH_TOKEN`, no app token (`scripts/workflow-push-test.py` enforces this).
- Merging a bump deploys nothing.
- Branch is `bump/<tenant>`, rebuilt from `main` and force-pushed; `ci` is started on it explicitly.
- Pull request titles are byte-identical to today's for the three tenants:
  - one image: `Bump <tenant> to sha256:<first 12 hex>…`
  - two images: `Bump <tenant> to api sha256:<12>… / ui sha256:<12>…`
- In the body, only the line naming the workflow changes, to `the bump-tenants workflow`.
- The guard's messages keep their wording: `<tenant> images are from different commits or unlabelled (…); nothing proposed.`, `this bump was rejected (PR closed without merging: <url>); not proposed again.`, `these digests are already proposed: <url>`.

## Review Focus

1. A registry entry with one image: the same-commit guard passes trivially and the one-image title and body are used. (Task 2)
2. One image changed and its sibling unchanged: the sibling's commit is read from its `docs/versions.md` row and compared by 7-character prefix, as today. (Task 2)
3. A bump the owner closed without merging, with the same title: never proposed again. (Task 2)
4. Two tenants bumping in the same run: each on its own branch, neither touching the other's pin lines. (Task 3)
5. A tenant in the registry with no `source` or no image `repository`: the matrix job fails naming the tenant, before any job runs. (Task 1)

---

### Task 1: Registry fields and the bump matrix

**Files:**
- Modify: `schemas/tenant-registry.schema.json`, `scripts/tenant_model.py`, `scripts/tenant-manifest-test.py`, `inventories/prod/group_vars/all/tenants.yml`, `scripts/tenant-fixtures/registry.yml`

**Interfaces:**
- Registry entry gains `source: <owner>/<repo>` and, per image, `repository`:

```yaml
- name: commsgun
  source: davcs86/commsgun
  images:
    api: {pin: commsgun_api_image, repository: ghcr.io/davcs86/commsgun-api}
    ui:  {pin: commsgun_ui_image,  repository: ghcr.io/davcs86/commsgun-ui}
```

- Produces `tenant_model.bump_matrix(vars: dict, root: Path) -> list[dict]`, each `{tenant, source, images: [{name, pin, repository}]}` in registry order and manifest image order, and the command `python3 scripts/tenant_model.py bump-matrix` printing that list as one line of JSON.

- [ ] **Step 1: Write failing tests:** `test_bump_matrix_lists_every_tenant_with_its_images` (fixture: three entries, image order preserved) and `test_bump_matrix_refuses_a_tenant_without_source_or_repository` (`TenantError` naming the tenant).
- [ ] **Step 2: Run** `python3 scripts/tenant-manifest-test.py`. Expected: FAIL.
- [ ] **Step 3: Implement**, and fill the three real registry entries (`davcs86/webhooks-mcp` with image `main: {pin: webhooks_mcp_image, repository: ghcr.io/davcs86/webhooks-mcp}`).
- [ ] **Step 4: Run.** Expected: pass; `python3 scripts/tenant_model.py bump-matrix` prints three tenants.
- [ ] **Step 5: Commit** `feat(bump): registry names each tenant's source and image repositories`.

### Task 2: The bump script

**Files:**
- Create: `scripts/bump-tenant.sh`
- Modify: `scripts/bump-image-pin-test.py` (new class `Tenant`; keep `Edits`, `RepoFiles`, `Lookups`, `Cli` unchanged), `.github/workflows/ci.yml` (shellcheck already covers `scripts/*.sh`)

**Interfaces:**
- Consumes: one matrix item as JSON in `TENANT_JSON`; optional `DIGESTS` (`name=sha256:…,name=sha256:…`); `GH_TOKEN`, `GITHUB_REPOSITORY`, `GITHUB_SHA`, `GITHUB_STEP_SUMMARY`, `RUNNER_TEMP`.
- Produces: `scripts/bump-tenant.sh` with no arguments. It runs `scripts/bump_image_pin.py --var <pin> --image <repository> [--digest …]` per image, applies the same-commit guard across all images, then the existing pull-request logic: find this repository's PRs for `bump/<tenant>`; reuse an open one with the same title unless it is behind `main`; refuse a title that was closed unmerged; otherwise rebuild the branch, force-push, open or update the PR and start `ci`. Every function and message is moved from the current workflow files without rewording.
- Body for one image: the lines `Previous:` and `New:`; for several: `<NAME> previous:` and `<NAME> new:` per image with the name upper-cased, and ` (unchanged)` after an unchanged one. Source line: `https://github.com/<source>/commit/<revision>`.

- [ ] **Step 1: Write failing tests** in class `Tenant`, reusing the file's `FakeRegistry` and its fake `git` and `gh`:

```python
def test_single_image_title_and_body(self): ...        # "Bump webhooks-mcp to sha256:919c35d14adf…"; body has "Previous:" and "New:"
def test_pair_title_and_body(self): ...                # "Bump commsgun to api sha256:… / ui sha256:…"; "API previous:" … "UI new:"
def test_pair_from_different_commits_proposes_nothing(self): ...   # exit 0, the guard's warning text, no push
def test_unchanged_sibling_commit_comes_from_the_docs_row(self): ... # 7-char prefix compare
def test_unlabelled_image_proposes_nothing(self): ...
def test_already_proposed_digests_only_start_ci_when_missing(self): ...
def test_open_pr_behind_main_is_rebuilt(self): ...
def test_rejected_title_is_not_proposed_again(self): ...
def test_fork_branches_of_the_same_name_are_ignored(self): ...
def test_body_names_the_bump_tenants_workflow(self): ...
def test_titles_match_the_old_workflows_byte_for_byte(self):
    # run the old workflow's PR step (read from git show main:.github/workflows/bump-commsgun.yml) and the new
    # script on the same fake registry; compare titles
```

- [ ] **Step 2: Run** `python3 scripts/bump-image-pin-test.py`. Expected: the new class fails.
- [ ] **Step 3: Implement** `scripts/bump-tenant.sh`.
- [ ] **Step 4: Run** the test and `shellcheck scripts/bump-tenant.sh`. Expected: pass.
- [ ] **Step 5: Commit** `feat(bump): one script for every tenant's image bump`.

### Task 3: The workflow, and retiring the three

**Files:**
- Create: `.github/workflows/bump-tenants.yml`
- Delete: `.github/workflows/bump-webhooks-mcp.yml`, `.github/workflows/bump-commsgun.yml`, `.github/workflows/bump-happybabytracker.yml`
- Modify: `scripts/bump-image-pin-test.py` (class `Workflow` asserts the new file), `docs/versions.md`, `CLAUDE.md` (context guide row "Bumping or adding a pin"), `docs/runbooks/github-push-token.md` (the paragraph naming the three workflows), `docs/runbooks/onboard-service.md`

**Interfaces:**
- `bump-tenants.yml`: triggers `schedule` (`23 15 * * *`) and `workflow_dispatch` with inputs `tenant` (optional, default all) and `digests` (optional). Top-level `permissions: contents: read`. Job `matrix` (runs on `main` only) outputs `python3 scripts/tenant_model.py bump-matrix`, filtered by `tenant` when given. Job `bump` uses `strategy.matrix.include` from it with `fail-fast: false`, `concurrency: bump-${{ matrix.tenant }}` with `cancel-in-progress: true`, permissions `contents: write`, `pull-requests: write`, `actions: write`, checkout with `persist-credentials: false`, then `scripts/bump-tenant.sh`.

- [ ] **Step 1: Rewrite class `Workflow`** in the test: triggers are schedule and dispatch only; permissions are read by default and write only in `bump`; no environment and only the workflow token; the matrix comes from `tenant_model.py bump-matrix`; `fail-fast` is false; concurrency is per tenant; no file `bump-<tenant>.yml` exists.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Add the workflow, delete the three, update the docs.**
- [ ] **Step 4: Run** `python3 scripts/bump-image-pin-test.py`, `python3 scripts/workflow-push-test.py`, `yamllint -s .`. Expected: pass.
- [ ] **Step 5: Commit** `feat(bump): bump-tenants replaces the three per-tenant workflows`.
- [ ] **Step 6: After merge, the owner runs** Actions → bump-tenants once by hand. Expected: for a tenant with no newer image, "pins are up to date"; for one with a newer image, a PR whose title matches the old format.

### Task 4: Tenant repositories' release notes

Docs only, one PR per repo, opened once the repo is attached with write access. Replace the per-tenant workflow name with `bump-tenants` and the manual trigger with **Actions → bump-tenants → Run workflow** (input `tenant`):

- `davcs86/commsgun`: `README.md` (the paragraph naming `bump-commsgun`), `docs/context-constitution.md` CG-07.
- `davcs86/happybabytracker`: `README.md`, `docs/runbooks/updating-milestone-catalog.md`, `docs/runbooks/updating-vaccine-schedules.md` (each names `bump-happybabytracker` twice).
- `davcs86/webhooks-mcp`: `docs/release.md` step 1.

- [ ] **Step 1: Edit each file; re-read it against `bump-tenants.yml`.**
- [ ] **Step 2: Commit** `docs: the edge bumps every tenant from one workflow` in each repo and open the PR.

## Pass condition (spec section 4)

With a newer image published for each tenant, one run opens the same three pull requests the old workflows would: identical titles and diffs, bodies differing only in the workflow's name; a mismatched pair is refused with the same message; a rejected bump is not proposed again. `test_titles_match_the_old_workflows_byte_for_byte` and the owner's manual run are the evidence.
