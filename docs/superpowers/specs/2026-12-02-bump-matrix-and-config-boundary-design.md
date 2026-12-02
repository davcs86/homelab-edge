# One bump workflow and the config boundary (platform split, stages 2 and 3)

Status: draft for owner approval; planning only, nothing is implemented in this session. Date: 2026-12-02.

Follows `2026-11-30-tenant-manifest-design.md` (stage 1) and prepares
`2026-12-02-platform-and-config-repos-design.md` (stage 4). Both stages happen in this repo, against the live edge.

## 1. Intent

Stage 4 copies the platform into a clean public repo and the owner's values into a private one. That copy is only
mechanical if, beforehand, this repo already has two properties:

- **Stage 2:** tenant image bumps are driven by the tenant registry, not by one workflow file per tenant.
- **Stage 3:** everything specific to the owner sits in one directory, the code works for an instance that is not the
  owner's, and an edge can be deployed by someone who has no home side at all.

## 2. What the survey found (2026-12-02)

- `bump-commsgun.yml` and `bump-happybabytracker.yml` are identical except for names, cron and repo URL;
  `bump-webhooks-mcp.yml` is the same logic for one image without the same-commit guard.
- Owner-specific literals in code: the ntfy admin user `david` and its secret names, the headscale users in
  `node-admin.yml` and `policy-test.sh`, the host name `edge-sfo3-01` in `provision.yml` and `deploy.yml`, a DERP
  region name, `xstockstrat` in Gatus probes, `verify.yml`, `init_secrets.py` and about 50 test assertions, the GHCR
  owner in bump workflows and tests, and the real domain in three tests.
- About 30 scripts, playbooks and workflows hard-code `inventories/prod/...`, `secrets/edge.sops.yaml` or `versions.yml`.
- Home-side assumptions in the edge:
  - **Backup host:** `edge-backup.sh` always rsyncs to it. Without one, every backup run fails, `verify` fails at
    `backup-now.yml`, and a deploy fails whenever an Authelia or lldap digest changes (the pre-change backup).
  - **DB host:** the `pgbackrest_repo` role is unconditional and needs five SOPS keys; `pgbackrest_backups_enabled`
    only switches the timers.
  - **Monitoring:** Proxmox, DB and app VM probes and heartbeats are hard-coded in the Gatus template and need three
    heartbeat tokens. A missing peer never fails a deploy but alerts for ever.
  - **App VMs:** tolerated at deploy time, but `verify.yml` hard-codes the xstockstrat names.
  - **`init_secrets.py`:** always generates the pgBackRest PKI and names xstockstrat keys; `fill_missing` refuses to
    run when that PKI is absent.

## 3. Goals, non-goals, anti-goals

Goals

- One bump workflow; adding a tenant adds no workflow file.
- A search for the owner's strings outside the instance directory finds nothing.
- CI passes on an example instance with `example.com` values and no repository secret.
- An instance with every home-facing feature off deploys and verifies cleanly, with no standing alert.
- The owner's edge does not change: each step is proven by a deploy that reports no difference.

Non-goals

- Creating repositories, vendoring manifests from tenant repos, Dependabot for the platform pin (stage 4).
- Moving home-side code (stage 6). Its files move with the instance directory only where they are configuration.
- Any change to what the edge runs.

Anti-goals

- A second copy of a test, one for the example and one for the owner's values.
- A feature switch that leaves a half-configured service running.
- Rewriting a secret's value while moving it between files.

## 4. Stage 2: one bump workflow

- The registry entry of each tenant gains its source repository and, per image, the name of its pin variable and its
  image repository: `images: {api: {pin: commsgun_api_image, repository: ghcr.io/<owner>/commsgun-api}}`. This is the
  data the three workflows hard-code today. The registry names the pin variable as a plain string, so the matrix job
  can read it without rendering Jinja; the tenant role looks the variable up. Stage 1's sketch is updated to match.
- During stages 1 and 2 the registry is in inventory; from stage 3 it is `instance/tenants/registry.yml`.
- One workflow, `bump-tenants.yml`: a first job reads the registry and emits a matrix; one job per tenant runs the
  existing `scripts/bump_image_pin.py` for each of its images.
- The same-commit guard becomes general: all of a tenant's images must carry the same source commit. A one-image
  tenant passes trivially, so webhooks-mcp gains the guard for free.
- Unchanged on purpose: one branch `bump/<tenant>` rebuilt from `main`, the rejected-PR check, the behind-`main`
  rebuild, starting `ci` on the branch, the workflow token only, and the pin-line format (EDGE-01).
- Pull request titles stay byte-identical for the three existing tenants, because the title is the key of the
  rejected and already-proposed checks: the one-image form for webhooks-mcp, the `api … / ui …` form for the other
  two. In the body only the line naming the workflow changes.
- One schedule replaces three. A manual run takes a tenant name and optional digests.
- `scripts/bump-image-pin-test.py` stops asserting three file names and crons and asserts the matrix against the
  registry instead. `scripts/workflow-push-test.py` needs no change.
- Docs: `docs/versions.md`, the context guide row in `CLAUDE.md`, and each tenant repo's release notes that name its
  bump workflow.

Pass condition: with a newer image published for each tenant, one run opens the same three pull requests the old
workflows would, with identical titles and diffs and bodies that differ only in the workflow's name; a mismatched
pair is refused with the same message; a bump the owner already rejected is not proposed again.

## 5. Stage 3: the config boundary

### 5.1 One instance directory

The repo is reshaped to the layout stage 4 will split along, so the later move is one directory:

```
instance/                    the owner's instance: becomes the private config repo
  inventory/  secrets/  policy/  tenants/  docs/
examples/instance/           a complete example on example.com: becomes the config template
(everything else)            the platform
```

Every script, playbook, workflow and the setup action takes the instance directory from one variable, defaulting to
`instance/`. No path into it is written anywhere else.

`versions.yml` is split in this step, along the line stage 4 needs:

| Pins | File | Rationale rows |
|---|---|---|
| Core (headscale, Caddy, Gatus, ntfy, Authelia, lldap, Docker, sops, tailscale) | `versions.yml` at the platform root | `docs/versions.md` |
| Tenant images | `instance/inventory/group_vars/all/tenant-versions.yml` | `instance/docs/tenant-versions.md`, which the bump guard reads |
| Home-only (PostgreSQL, PgBouncer, TimescaleDB, DB-host pgBackRest) | Beside the home roles | A home section, until stage 6 |

Pin lines keep their exact form in every file (EDGE-01), and CLAUDE.md rule 4 names the three files.

### 5.2 The example instance and CI

- `examples/instance/` is a full instance: inventory, policy, a tenant registry with fixture tenants, and SOPS files
  encrypted to a throwaway age key that is committed beside them and labelled as a test key. CI can then exercise
  every decrypt and render path with no secret. (Author's call.) Stage 4's clean-history scan exempts exactly that
  directory, `examples/instance/secrets/`, and nothing else.
- CI runs in two modes:
  - **Platform tests** run against the example. Every test that today asserts a real value (the domain, the LDAP
    base, xstockstrat host names, the GHCR owner) asserts the example's value instead. There is one copy of each test.
  - **`check-instance`** runs against `instance/`: schema, manifest validation, policy tests, the secret-key test and a
    full render. It asserts that the instance is valid, never what its values are. This is the job stage 4 turns into
    a reusable workflow.
- The example is exercised twice: with every home-facing feature off, and with all of them on.

### 5.3 Owner-specific literals leave the code

| Today in code | Becomes |
|---|---|
| ntfy admin user `david`, `ntfy_david_password_bcrypt`, `NTFY_DAVID_PASSWORD` | `ntfy_admin_user` in inventory; secret `ntfy_admin_password_bcrypt`; input `NTFY_ADMIN_PASSWORD` |
| `options: [david, david_admin]` in `node-admin.yml`; users in `policy-test.sh` | A text input checked against `headscale_users`; the test reads the same list |
| `edge-sfo3-01` in `provision.yml` and `deploy.yml`; the DERP region name | Read from the inventory host name and a variable |
| `policy/policy.hujson` | Moves whole into the instance. The example ships the structural minimum: `tag:edge`, `tag:ci`, `tag:deploy` and the admin and member grants |
| xstockstrat probes in the Gatus template; names in `verify.yml` | Generated from `edge_sites` and a new `edge_monitors` list in inventory |
| xstockstrat and tenant key names in `init_secrets.py` | Derived from the instance: enabled features, the tenant registry, `db_workloads`, the OIDC clients |
| GHCR owner in bump workflows and tests | The registry (stage 2) |
| Owner values in runbooks and the README | Generic text in platform docs; the owner's specifics in `instance/docs/` |
| Tenant and app names in `CLAUDE.md`, `AGENTS.md`, the context constitution and `docs/decisions.md` | Rewritten in generic terms; entries about one tenant move to `instance/docs/` |
| `docs/superpowers/` and the commsgun, happybabytracker and SSO runbooks | Move whole to `instance/docs/`; they are the owner's history, not platform docs |

Renaming the ntfy secret is a key rename only, done in the same run as the split of 5.5.

### 5.4 Home-facing features become switches

Each is a variable in inventory, off in the example. When off, the edge installs nothing for it, requires no secret
for it, and raises no alert about it.

| Switch | When off |
|---|---|
| `backup_remote_enabled` | Backups are still taken, encrypted and drilled, but kept only on the droplet; nothing is sent. The backup recipient is still required. The run, `verify` and the pre-change backup all succeed. |
| `pgbackrest_repo_enabled` | The role is skipped; its packages, certificates and server are absent. `pgbackrest_backups_enabled` remains the timer switch within it. |
| `edge_monitors` (a list, may be empty) | No Proxmox, DB or app VM probe or heartbeat is rendered, and no heartbeat token is required. |
| `edge_sites` (may be empty) | No app site, no app snippet in the Caddyfile, no app check in `verify`. |

`init_secrets.py` generates only what the enabled features need, and `fill_missing` no longer refuses when a disabled
feature's certificates are absent. Turning a feature on later is `fill_missing` plus a deploy.

A local-only backup protects against a bad upgrade, not against losing the droplet; the platform docs say so where
the switch is described.

### 5.5 SOPS split per owner

```
instance/secrets/platform.sops.yaml          core: deSEC, ntfy, admin console, SSO, edge-side pgBackRest PKI
instance/secrets/tenants/<name>.sops.yaml    one per tenant; keys are the manifest's logical names
instance/secrets/home.sops.yaml              DB roles and TLS, app VM gate keys, home heartbeat tokens
instance/secrets/ci-authkey.sops.yaml, deploy-authkey.sops.yaml   unchanged
```

- A key lives in the file of the side that owns the feature; the other side may read it. The whole pgBackRest PKI,
  CA key included, is in the platform file, because the edge's repo feature owns that CA and signs the DB host's
  certificates with it; `fill_missing` can therefore turn the feature on later. The database's own TLS CA is home.
- The split is one run of `init-secrets` in a new mode: decrypt in memory, write the new files, re-encrypt to the same
  recipients, commit. No value is generated or changed, and nothing is printed but key counts.
- Proof without revealing values: the run compares, in memory, a digest of every value before and after under its old
  and new key name, and fails on any difference.
- Stage 1's `secret_keys` overrides (legacy names such as `resend_api_key`) are dropped here, since each tenant file
  now uses the manifest's names directly.
- `scripts/secret_keys.py` and `secrets-keys-test.py` learn the files, so a missing key still fails on the pull request.

### 5.6 Order of work

1. Instance directory variable; move the owner's files under `instance/`.
2. Example instance; the two CI modes.
3. Literals out of code (5.3).
4. Feature switches (5.4).
5. SOPS split and key renames (5.5).
6. Docs sweep.

One pull request per step, each followed by a deploy.

## 6. Pass conditions

1. Stage 2's condition in section 4.
2. A search for the owner's domain, email, user names, host names, tenant and app names and GHCR owner finds nothing
   in what the platform repo will carry. Excluded from the search: `instance/`; the home-side code that stays here
   until stage 6 (`roles/db_host`, `roles/app_host`, their playbooks, `tools/`, `templates/app-deploy`).
3. CI is green with no repository secret, on the example with all home-facing features off and again with all on.
4. After each step of 5.6, a deploy from `instance/` reports no difference on the droplet, and `verify` is green.
5. The split run reports equal key counts and no value difference; a deploy afterwards changes nothing.
6. On the example with every feature off, in CI on the runner and with no droplet: the rendered Gatus configuration
   has no endpoint aimed at a home peer; the backup script runs to success with no remote, in the Docker-like tree
   `edge-backup-test.py` already uses; the rendered systemd units pass `systemd-analyze verify`; and the core compose
   project starts healthy.

## 6a. Steps only the owner can do

These are plan steps handed to the owner, in order where it matters:

- Add the ntfy admin password under its new secret name before the pull request that renames it merges.
- Approve each deploy; there is one after every step of 5.6.
- Run `init-secrets` in the split mode.
- Merge the release-note pull requests in the three tenant repos, which an agent can open once those repos are
  attached with write access.

## 7. Left to the builder

- The shape of `edge_monitors` entries and how Gatus `external-endpoints` keys are preserved for the owner's existing
  pushers (EDGE-10: those keys must not change).
- How the "no difference" deploy is measured for tasks that are not check-safe.
- The exact contents of the example instance and its fixture tenants.
- Whether the six steps of 5.6 split further.
