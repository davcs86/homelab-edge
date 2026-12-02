# Stage 3: Config Boundary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Everything specific to the owner sits under `instance/`, the code passes CI on an `example.com` instance with no secret, and an edge with no home side deploys and verifies cleanly.

**Architecture:** One variable names the instance directory; every script, playbook and workflow resolves paths through it. `instance/` holds the owner's inventory, secrets, policy, tenants and docs; `examples/instance/` is a complete fixture. Platform tests run on the example; a separate `check-instance` validates the owner's instance without asserting its values. Home-facing features become inventory switches, and the single SOPS file is split per owner without changing a value.

**Tech Stack:** Ansible, Python 3, bash, SOPS with age, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-02-bump-matrix-and-config-boundary-design.md` section 5. Requires stages 1 and 2 merged; paths below are as those stages leave them.

## Global Constraints

- CLAUDE.md rules 1-8. No secret value in a log, commit, test fixture of the owner's instance, or `fail_msg`.
- EDGE-01: pin lines keep their exact form in every versions file.
- EDGE-10: Gatus `external-endpoints` keys of the owner's instance (`home_proxmox-heartbeat`, `home_db-heartbeat`, the pgBackRest and backup heartbeats) must not change.
- The owner's edge must not change: after each task, a deploy from `instance/` reports no difference and `verify` is green.
- There is one copy of each test. A platform test asserts the example's values; nothing asserts the owner's values.
- One PR per task, each followed by a deploy.
- The instance directory variable is `EDGE_INSTANCE_DIR`, default `instance`, relative to the repo root.

## Review Focus

1. `EDGE_INSTANCE_DIR` unset, relative and absolute: every script, playbook and workflow resolves the same directory. (Task 1)
2. An instance with every home-facing switch off: no unit fails, no secret is demanded for a disabled feature, and no Gatus endpoint targets a home peer. (Task 4)
3. Turning a switch on later: `init-secrets` `fill_missing` creates exactly that feature's secrets and touches nothing else. (Task 4)
4. The SOPS split interrupted half-way: the old file is still intact and a rerun completes; no state where a key exists in neither place. (Task 5)
5. A file added later that hard-codes `instance/…` or an owner string: CI fails on the pull request. (Tasks 1 and 6)

## File Structure after this stage

```
instance/inventory/{hosts.yml,known_hosts,group_vars/...}     owner's values; generated.yml; tenant-versions.yml
instance/secrets/{platform,home}.sops.yaml, tenants/<name>.sops.yaml, ci-authkey.sops.yaml, deploy-authkey.sops.yaml
instance/policy/policy.hujson
instance/tenants/{registry.yml,<name>/manifest.yml}
instance/docs/                                                owner's runbook specifics, tenant-versions.md, design history
instance/.sops.yaml
examples/instance/                                            same layout on example.com, with a committed test age key
versions.yml                                                  core pins (platform)
roles/db_host/versions.yml                                    home-only pins
scripts/instance.py, scripts/instance.sh                      the only place the instance path is resolved
scripts/check-instance.sh                                     validates any instance
```

---

### Task 1: The instance directory

**Files:**
- Create: `scripts/instance.py`, `scripts/instance.sh`, `scripts/instance-paths-test.py`
- Move with `git mv`: `inventories/prod/*` to `instance/inventory/`, `secrets/*` to `instance/secrets/`, `.sops.yaml` to `instance/.sops.yaml`, `policy/` to `instance/policy/`, `tenants/` to `instance/tenants/`; the registry out of `group_vars` into `instance/tenants/registry.yml`
- Split: `versions.yml` into root `versions.yml` (core), `instance/inventory/group_vars/all/tenant-versions.yml` (tenant images), `roles/db_host/versions.yml` (home-only); `docs/versions.md` rows likewise, tenant rows to `instance/docs/tenant-versions.md`
- Modify: `ansible.cfg`, every playbook that loads a secrets file, `roles/stack/tasks/main.yml`, `roles/deploy_key`, `roles/do_infra`, `.github/actions/setup/action.yml`, every workflow, and every script the survey lists as hard-coding a path (`init_secrets.py`, `secret_keys.py`, `bump_image_pin.py` defaults, `bump-tenant.sh`, `runner-tailnet.sh`, `caddy-routing-test.sh`, `policy-test.sh`, all `*-test.py`, `tools/pve-setup.py`), `.github/dependabot.yml`, `CLAUDE.md` rule 4 and its context guide

**Interfaces:**
- Produces:
  - `scripts/instance.py`: `instance_dir() -> Path` (reads `EDGE_INSTANCE_DIR`, default `instance`, resolved against the repo root), and `inventory_dir()`, `vars_dir()`, `secrets_dir()`, `tenants_dir()`, `policy_file()`, `core_versions()`, `tenant_versions()`.
  - `scripts/instance.sh`: sourced; exports `EDGE_INSTANCE_DIR` as an absolute path and the same derived paths as shell variables.
  - Ansible variable `instance_dir`, set once (extra-var from the workflows, default from the environment) and used wherever a playbook or role names an instance file.
  - `tenant_model.build(vars, root)` reads the registry from `tenants_dir()/registry.yml`.

- [ ] **Step 1: Write the failing test** `scripts/instance-paths-test.py`:

```python
def test_no_path_into_the_instance_outside_the_resolver(self):
    # grep tracked files outside instance/ and examples/ for: inventories/prod, secrets/edge.sops.yaml,
    # "instance/inventory", "instance/secrets", group_vars/all/main.yml
    self.assertEqual(offenders, [])       # allowed: scripts/instance.py, scripts/instance.sh, ansible.cfg, docs
def test_resolver_honours_the_variable(self): ...   # unset -> <root>/instance; relative; absolute
def test_shell_and_python_agree(self): ...          # source instance.sh, compare with instance.py for the same env
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Move the files and route every reader through the resolver.** Make no other change in this task.
- [ ] **Step 4: Run** every job of `ci.yml` locally and `ansible-playbook --syntax-check` on each playbook. Expected: pass. `scripts/tenant-snapshot.py diff` between `main` and this branch prints nothing.
- [ ] **Step 5: Commit** `refactor(instance): one instance directory, resolved in one place`. Owner deploys: no difference; `verify` green.

### Task 2: The example instance and the two CI modes

**Files:**
- Create: `examples/instance/` (complete: inventory on `example.com`, `policy/policy.hujson` with only `tag:edge`, `tag:ci`, `tag:deploy` and the admin and member grants, `tenants/registry.yml` with the three fixture tenants from `scripts/tenant-fixtures/` moved here, secrets files, `.sops.yaml`, `secrets/TEST-KEY.md` and `secrets/test-age-key.txt`), `scripts/check-instance.sh`, `scripts/example-secrets.py` (regenerates the example's SOPS files from fake values with the test key)
- Modify: `.github/workflows/ci.yml`, every `scripts/*-test.py` and `caddy-routing-test.sh`, `scripts/policy-test.sh`, `.gitleaks.toml` or the "No plaintext secrets" CI step (allow exactly `examples/instance/secrets/test-age-key.txt`)

**Interfaces:**
- Produces:
  - `scripts/check-instance.sh [<instance dir>]`: schema of the registry and manifests, `tenant_model.build`, the secret-key test, the policy tests, a full render of Caddyfile, Gatus, Authelia and compose, `ansible-playbook --syntax-check`. Exit 0 means the instance is valid. It never compares a value with a literal.
  - CI jobs: `platform` (all tests, `EDGE_INSTANCE_DIR=examples/instance`), `platform-home-on` (same, with the example's home switches on; enabled in Task 4), `instance` (`scripts/check-instance.sh instance`).
- Every test that asserts an owner value asserts the example's instead: the LDAP base `dc=example,dc=com`, zones `public.example.com` and `private.example.com`, the fixture tenants' names, `ghcr.io/example/...` images.

- [ ] **Step 1: Build the example and its test key;** write `examples/instance/secrets/TEST-KEY.md` stating the key protects only fake values.
- [ ] **Step 2: Point each test at the example and replace owner values with example values.** Tests about the owner's real tenants (commsgun's JSON fixture from stage 1, xstockstrat probe names) either move to the fixture tenants or become `check-instance` rendering. List each moved or retired assertion in the PR.
- [ ] **Step 3: Write `scripts/check-instance.sh`** and the three CI jobs.
- [ ] **Step 4: Run** all three jobs locally with every repository secret unset. Expected: pass.
- [ ] **Step 5: Commit** `test(instance): platform tests on an example instance; check-instance for the owner's`.

### Task 3: Owner-specific literals leave the code

**Files:**
- Modify: `roles/stack/templates/ntfy-server.yml.j2`, `scripts/init_secrets.py`, `.github/workflows/init-secrets.yml`, `.github/workflows/node-admin.yml`, `playbooks/node-admin.yml`, `scripts/policy-test.sh`, `playbooks/provision.yml`, `.github/workflows/deploy.yml`, `roles/stack/templates/headscale-config.yaml.j2`, `roles/stack/templates/gatus-config.yaml.j2`, `.github/workflows/verify.yml`, `playbooks/verify-tailnet.yml`, `roles/monitoring/tasks/main.yml`, instance and example inventories
- Create: `scripts/owner-strings-test.py`, `instance/owner-strings.txt`

**Interfaces:**
- New inventory variables: `ntfy_admin_user`; `edge_derp_region_name`; `edge_monitors` (list of probes and heartbeats: `{name, group, kind: http|tcp|heartbeat, url|host|token_key, interval, conditions}`). The edge host name is read from the inventory wherever `edge-sfo3-01` is a literal.
- Secrets: `ntfy_david_password_bcrypt` becomes `ntfy_admin_password_bcrypt`, and the workflow input `NTFY_DAVID_PASSWORD` becomes `NTFY_ADMIN_PASSWORD`. Until Task 5 renames the stored key, `init_secrets.py` and the template accept the old key name as a fallback; Task 5 removes the fallback.
- `node-admin.yml`: the user is a text input; the playbook fails with a clear message when it is not in `headscale_users`.
- `init_secrets.py`: no tenant, app or person name as a literal; generated keys come from enabled features, the tenant model, `db_workloads` and the OIDC client list.
- Gatus: machine probes, the Proxmox probe and home heartbeats render from `edge_monitors`; app public probes render from `edge_sites`. The owner's instance lists them with today's exact `name` and `group`.
- `verify.yml`: app checks loop over `edge_sites` of the instance; the retired commsgun private-name check in `verify-tailnet.yml` is removed.
- `scripts/owner-strings-test.py`: reads patterns from `<instance>/owner-strings.txt` (one regular expression per line) and fails when a tracked file outside `instance/`, the home-side paths (`roles/db_host`, `roles/app_host`, `playbooks/db.yml`, `playbooks/app.yml`, `tools/`, `templates/app-deploy`) and `docs/` matches. Docs join the search in Task 6.

- [ ] **Step 1: Write `instance/owner-strings.txt`** (domain, email, user names, host names, tenant and app names, GHCR owner) and the failing test.
- [ ] **Step 2: Run** `python3 scripts/owner-strings-test.py`. Expected: FAIL, listing the survey's hits.
- [ ] **Step 3: Replace each literal** per the interfaces above; add the values to the owner's inventory and example values to the example.
- [ ] **Step 4: Run** the three CI jobs, the owner-strings test, and the snapshot diff. Expected: pass; Gatus endpoint names and `external-endpoints` keys unchanged for the owner's instance.
- [ ] **Step 5: Commit** `refactor(instance): owner-specific names move to inventory`. Owner adds the `NTFY_ADMIN_PASSWORD` secret first, then deploys: no difference.

### Task 4: Home-facing features as switches

**Files:**
- Modify: `roles/backup/tasks/main.yml`, `roles/backup/templates/edge-backup.sh.j2`, `roles/backup/templates/edge-backup-verify.sh.j2`, `playbooks/site.yml` (the `pgbackrest_repo` role conditional), `roles/pgbackrest_repo/tasks/main.yml`, `roles/stack/tasks/main.yml` ("Gatus secrets", "Back up before the digest change"), `roles/stack/templates/Caddyfile.j2` (app snippets only when an app site exists), `roles/stack/templates/gatus-config.yaml.j2`, `scripts/init_secrets.py`, `scripts/init-secrets-test.py`, `scripts/edge-backup-test.py`, `scripts/gatus-config-test.py`, `playbooks/backup-now.yml`, instance and example inventories, platform docs for each switch

**Interfaces:**
- Switches: `backup_remote_enabled` (bool), `pgbackrest_repo_enabled` (bool), `edge_monitors` (list, may be empty), `edge_sites` (list, may be empty). The owner's instance sets the two booleans `true`; the example sets them `false` and has a second vars file, `examples/instance/home-on.yml`, that turns everything on for the `platform-home-on` job.
- With `backup_remote_enabled: false`: the script takes, encrypts, keeps and drills the backup locally and exits 0 without contacting any host; `backup_age_recipients` is still required; the Gatus `nightly-backup` heartbeat is still pushed.
- With `pgbackrest_repo_enabled: false`: nothing of that role is installed and none of its secrets is read or generated.
- `init_secrets.py --fill-missing`: creates the pgBackRest PKI as a whole set when the feature is on and absent; no longer refuses when the feature is off and the PKI is absent.

- [ ] **Step 1: Write failing tests:**

```python
# edge-backup-test.py
def test_local_only_backup_succeeds_without_a_remote(self): ...     # no rsync or ssh invoked; archive and drill present; exit 0
def test_remote_backup_is_unchanged_when_enabled(self): ...
# gatus-config-test.py (example, switches off)
def test_no_endpoint_targets_a_home_peer(self): ...                 # no heartbeat group "home", no tcp/http probe outside the edge and its tenants
# init-secrets-test.py
def test_fill_missing_skips_a_disabled_feature(self): ...           # no pgbackrest_* created; exit 0
def test_fill_missing_creates_the_set_when_the_feature_is_enabled(self): ...
def test_overwrite_generates_only_enabled_features(self): ...
```

  and extend `scripts/tenant-stack-test.py` with `test_core_starts_healthy_with_every_switch_off` (core compose project from the example) and a `systemd-analyze verify` over the rendered backup units.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement the switches;** enable the `platform-home-on` CI job.
- [ ] **Step 4: Run** all CI jobs and the snapshot diff for the owner's instance. Expected: pass; no difference for the owner.
- [ ] **Step 5: Commit** `feat(instance): remote backup, pgBackRest repo, home monitors and app sites are switches`. Owner deploys: no difference; `verify` green.

### Task 5: SOPS split per owner

**Files:**
- Modify: `scripts/init_secrets.py` (new mode `--split`), `.github/workflows/init-secrets.yml` (mode `split`), `playbooks/site.yml` and every playbook's "Load secrets", `scripts/secret_keys.py`, `scripts/secrets-keys-test.py`, `scripts/init-secrets-test.py`, `scripts/tenant_model.py` (a tenant's secrets come from its own file under their logical names), `instance/.sops.yaml` (path rule covers `secrets/**`), `instance/tenants/registry.yml` (drop every `secret_keys` override), `secrets/README.md` moved to platform docs and rewritten, the example's secrets regenerated in the new layout

**Interfaces:**
- Files: `platform.sops.yaml`, `home.sops.yaml`, `tenants/<name>.sops.yaml`; `ci-authkey` and `deploy-authkey` unchanged.
- Placement rule, as a table in `scripts/init_secrets.py` (`OWNER_OF: dict[str, str]`, pattern to file): tenant keys by the tenant model to the tenant's file with the `<tenant>_` prefix removed (`commsgun_admin_api_token` becomes `admin_api_token`; `resend_api_key` stays; `authelia_client_secret_<tenant>` and its `_pbkdf2` twin stay in the platform file, because Authelia owns them); `db_role_*`, `db_tls_*`, `app_gate_*`, `gatus_heartbeat_pve_token`, `gatus_heartbeat_db_token` to home; all `pgbackrest_*` including the CA key, and everything else, to platform. `ntfy_david_password_bcrypt` is renamed `ntfy_admin_password_bcrypt`.
- Ansible: `edge_secrets` stays one dictionary for the core (platform and home files merged); each tenant's secrets load as `tenant_secrets[<name>]`. The filter becomes `tenant | tenant_render(tenant_secrets[tenant.name], edge_secrets, vars)`: a tenant's own secrets come from its file, and `${oidc.<client>.secret}` still resolves from the platform file.
- `init_secrets.py --split <instance dir>`: decrypts the old file in memory, builds the new documents, compares a SHA-256 of each value under its old and new name, writes the new files with `encrypt_to`, verifies each by decrypting it again, and only then deletes the old file. It prints file names and key counts only.

- [ ] **Step 1: Write failing tests** in `scripts/init-secrets-test.py` (throwaway key, as the file already does):

```python
def test_split_moves_every_key_exactly_once(self): ...            # union of new files' keys == old keys under the rename map
def test_split_changes_no_value(self): ...                        # decrypt both sides, compare
def test_split_prints_only_counts(self): ...                      # no value substring in stdout or stderr
def test_split_is_restartable(self): ...                          # kill after the first write; rerun completes; old file removed last
def test_split_refuses_an_unplaced_key(self): ...                 # a key matching no rule: exit non-zero, key named, nothing written
def test_fill_missing_works_per_file_after_the_split(self): ...
```

  and in `secrets-keys-test.py`: `test_a_tenant_key_missing_from_its_file_fails`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the mode, the loaders, the scanner and the model change; remove Task 3's old-name fallback.
- [ ] **Step 4: Run** all CI jobs on the example (already split). Expected: pass.
- [ ] **Step 5: Commit** `feat(secrets): one SOPS file per owner; split mode`.
- [ ] **Step 6: Owner runs** Actions → init-secrets with mode `split`, which commits the new files. Then deploy: no difference; `verify` green. The `instance` CI job passes on the committed split.

### Task 6: Docs sweep and the standing search

**Files:**
- Modify: `README.md`, `CLAUDE.md`, `AGENTS.md`, `docs/context-constitution.md`, `docs/context-constitution-findings.md`, `docs/decisions.md`, `docs/versions.md`, generic runbooks (`tailnet-devices`, `acme-token`, `recovery`, `alerts`, `onboard-service`, `github-push-token`)
- Move to `instance/docs/`: `docs/superpowers/`, `docs/runbooks/commsgun.md`, `docs/runbooks/happybabytracker.md`, `docs/runbooks/sso.md`, `context-scrubber-findings.md`, and the entries of `docs/decisions.md` and the constitution that concern one tenant or the owner's home side
- Modify: `scripts/owner-strings-test.py` (docs are no longer excluded), `.agents/context-forge.json`

**Interfaces:**
- Platform docs use `example.com`, `<tenant>` and the fixture tenants' names. `CLAUDE.md` keeps its "How to Act" block and rules; its context guide points owner-specific rows at `instance/docs/`.
- The home-side runbooks (`db-host`, `home-side`, `deploy-compose-app`, `proxmox-setup`) stay in place with the home code until stage 6 and remain excluded from the search.

- [ ] **Step 1: Extend the owner-strings test to docs.** Run: FAIL with the remaining hits.
- [ ] **Step 2: Rewrite and move.** Re-read each touched doc against the code.
- [ ] **Step 3: Run** the owner-strings test, `yamllint`, markdown checks, all CI jobs. Expected: pass.
- [ ] **Step 4: Commit** `docs(instance): platform docs are generic; the owner's history lives in the instance`.

## Pass conditions (spec section 6)

1. `scripts/owner-strings-test.py` passes: nothing of the owner's outside `instance/` and the home-side paths.
2. CI is green with no repository secret on the example, switches off and on.
3. After each task, the owner's deploy reports no difference and `verify` is green.
4. The split run reports equal key counts; a deploy afterwards changes nothing.
5. `test_core_starts_healthy_with_every_switch_off`, `test_no_endpoint_targets_a_home_peer` and `test_local_only_backup_succeeds_without_a_remote` pass in CI.

## Steps only the owner can do

- Add the `NTFY_ADMIN_PASSWORD` secret to the `production` environment before Task 3 merges.
- Approve the deploy after each task.
- Run `init-secrets` in `split` mode (Task 5).
