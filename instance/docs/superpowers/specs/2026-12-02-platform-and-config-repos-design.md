# Platform repo, config repo and cutover (platform split, stage 4)

Status: draft for owner approval; planning only, nothing is implemented in this session. Date: 2026-12-02.

Builds on `2026-11-30-tenant-manifest-design.md` (stage 1) and assumes stages 2 and 3 are done: one bump workflow, and
every personal value already confined to inventory, policy and SOPS files, with scripts and playbooks taking the
instance directory as a parameter. Stages 2 and 3 have no design document yet; they need one before this stage can be
planned. Repository names are the ones the owner created on 2026-12-02, all MIT-licensed.

## 1. Intent

Make the edge platform something another person can stand up with their own values, and get the owner's personal
configuration out of a public repository. Code goes to a public platform repo with clean history; values, secrets and
deploy state go to a private config repo that calls the platform at a pinned commit.

## 2. Repositories

| # | Repo | Visibility | Created in | Holds |
|---|---|---|---|---|
| 1 | `davcs86/homelab-platform` | Public | Stage 4 | Edge roles and playbooks, generic tenant role, schemas, scripts, reusable workflows, an example instance, docs |
| 2 | `davcs86/homelab-platform-config` | Public template | Stage 4 | A copy of the platform's example instance: thin caller workflows, `example.com` inventory, empty tenant registry, setup guide |
| 3 | `davcs86/homelab-platform-config-private` | **Private** | Stage 4 | The owner's instance: inventory, SOPS files, policy, tenant registry and vendored manifests, deploy state, environment secrets |
| 4 | `davcs86/homelab-tenant-kit` | Public | Stage 5 | Shared libraries, scaffolder, skills (kit design doc) |
| 5 | `davcs86/homelab-tenant-template` | Public template | Stage 5 | Starting point for a tenant (kit design doc) |
| 6 | `davcs86/homelab-proxmox` | Public | Stage 6 | DB host, app VMs, Proxmox tooling, with clean history |

Existing repos: `homelab-edge` keeps only the home-side code after cutover and is archived at stage 6. The tenant repos
are not created or moved. The three edge tenants (commsgun, happybabytracker, webhooks-mcp) each receive one pull
request in this stage that adds their manifest (6.4). xstockstrat is a home-VM app, not an edge tenant: it is not in
the tenant registry and is untouched.

One account outside GitHub is needed, at stage 5: an npm scope for the kit's packages.

## 3. Decisions the owner made

- A new platform repo, because this repo's public history already holds the domain, email, keys and ciphertext.
- The platform repo stays public; the stack is fixed (DigitalOcean, deSEC, headscale, Caddy, Ansible).
- SOPS with age remains the source of truth for secrets.
- The config repo pins the platform by commit, moved by a bump pull request, as images are pinned today.
- The home side becomes its own repo as stage 6.
- Bump pull requests stay reviewed pins; merging deploys nothing.

## 4. Goals, non-goals, anti-goals

Goals

- The platform repo contains no value specific to one person, in its tree or its history.
- A stranger can create a config repo from the template, fill it in, and deploy an edge.
- The cutover changes nothing on the running droplet.
- Every deploy, and every state commit a deploy makes, happens in the config repo.

Non-goals

- Moving the home side to a clean repo (stage 6), the kit and tenant template (stage 5).
- Changing what the edge runs. This stage moves code and configuration only.
- Pluggable providers.

Anti-goals

- A secret, or a way to reach one, in the public platform repo. It has no environments and no deploy secrets.
- Two repositories able to deploy the same droplet at the same time.
- Importing this repo's git history into the platform repo.

## 5. Approaches: how the config repo consumes the platform

**A. Reusable workflows called at a pinned commit (chosen).** The config repo's workflows are a few lines each and call
the platform's workflows with `uses: davcs86/homelab-platform/.github/workflows/<name>.yml@<sha>`. One pin moves code and
workflow logic together; the config repo holds no logic to drift.

**B. Platform as an Ansible collection, workflows owned by the config repo.** The pin is clean for roles, but every
instance carries its own copy of the workflow logic (bootstrap, firewall open and close, commit-back), which is where
most of this repo's hard-won traps live.

**C. Git submodule.** One pin, but workflow files cannot live in a submodule, so the logic is copied as in B, and
submodules add checkout friction.

A is chosen (author's pick, the owner having handed over this choice): it is the only one where a fix to deploy logic
reaches every instance through the same reviewed pin bump.

## 6. Design

### 6.1 Platform repo

```
roles/ playbooks/ scripts/ schemas/      as today, edge only, parameterised by the instance directory
.github/workflows/                       reusable: deploy, verify, init-secrets, node-admin, bump-tenants, check-instance
.github/workflows/ci.yml                 the platform's own CI, on the example instance; uses no secret
.github/actions/                         shared setup action
examples/instance/                       a complete example instance on example.com; the source of the config template
versions.yml                             pins of the core (headscale, Caddy, Gatus, ntfy, Authelia, lldap, packages)
docs/                                    generic runbooks, decisions, the context constitution
AGENTS.md                                agent rules, with CLAUDE.md as a symlink
```

- Core pins stay with the platform, with their rationale in `docs/versions.md`. An instance receives a core bump
  through a platform pin bump, already tested by the platform's CI.
- Non-personal defaults (rate limits, body limits, ports, schedules) ship with the platform. An instance overrides
  only what it wants to.
- `schemas/instance.schema.json` lists what an instance must supply (domain, ACME email, admin keys, region and size,
  backup recipients, and so on) and is checked by `check-instance`.
- The platform's CI renders, lints and tests against `examples/instance/`, so every pull request proves the platform
  works for values that are not the owner's.

### 6.2 Config repo

```
inventory/hosts.yml, group_vars/, known_hosts     instance values and pinned host keys
inventory/group_vars/all/generated.yml            deploy state, committed by the deploy workflow
inventory/group_vars/all/tenant-versions.yml      tenant image pins (same line format as today, EDGE-01)
tenants/registry.yml                              the tenant registry of stage 1
tenants/<name>/manifest.yml                       vendored manifest, with its source repo and commit recorded
policy/policy.hujson                              tailnet policy
secrets/platform.sops.yaml                        split per owner in stage 3
secrets/tenants/<name>.sops.yaml
secrets/home.sops.yaml
secrets/ci-authkey.sops.yaml, deploy-authkey.sops.yaml
.sops.yaml                                        age recipients
.github/workflows/*.yml                           thin callers, each pinned to one platform commit
```

A caller, in full:

```yaml
name: deploy
on: {workflow_dispatch: {inputs: {mode: {type: choice, options: [tailnet, bootstrap, provision]}}}}
jobs:
  deploy:
    uses: davcs86/homelab-platform/.github/workflows/deploy.yml@<sha>
    with: {mode: "${{ inputs.mode }}"}
    secrets: inherit
```

- The deploy secrets (DigitalOcean tokens, deploy SSH key, SOPS key) live here and nowhere else, in the form 6.9
  settles.
- The reusable workflow checks out two trees: the calling config repo, and the platform at the same commit the caller
  pinned. `check-instance` fails if the callers do not all name one commit.
- State commits (`generated.yml`, `known_hosts`, the rotated auth keys, SOPS files written by `init-secrets`) are
  pushed to the config repo by the workflow itself (6.9).

### 6.3 Config template repo

It is a published copy of `examples/instance/` plus the caller workflows. It refreshes itself: a scheduled workflow in
the template repo copies the example instance from the newest platform release using its own workflow token, and
Dependabot moves its caller pins. The platform repo therefore needs no token for it and stays free of secrets.

The template covers the edge, including the edge's own settings about home peers (backup host, heartbeats, the
pgBackRest repo, app VM upstreams). Home node configuration proper (DB host settings and workloads, the app VM group,
the home SOPS file) is added at stage 6: the home repo ships its own example fragment and the template's refresh job
pulls from both. That section is optional, so an edge-only instance leaves it empty. This relies on stage 3 making
the edge's home-facing features switchable. Creating an instance is: use the template (as a private repo), fill in the values
the schema requires, add the environment secrets, run `init-secrets`, then `deploy` in `provision` and `bootstrap`
modes, which is today's rebuild-from-scratch path.

### 6.4 Bumps

| Bump | Runs in | Opens a pull request that |
|---|---|---|
| Platform | Config repo, by Dependabot | Moves every caller to the commit of the newest platform release |
| Tenants | Config repo, one matrix job per registry entry | Pins new image digests and replaces the vendored manifest with the one at the images' source commit |
| Core images | Platform repo | Pins a core image in the platform's `versions.yml`; reaches instances through a platform bump |

- A platform release is a tag on the platform's `main`, made after its CI is green. Dependabot's GitHub Actions
  updater handles references to reusable workflows and is allowed to change workflow files, which the workflow token
  is not; this repo already uses it with a 14-day cooldown. A broken `main` never reaches an instance, because only
  tags are followed. How Dependabot rewrites a commit-pinned reference is to be confirmed when planning.
- Each edge tenant's manifest lives at `platform-tenant.yml` in the root of its repo, with a contract test against the
  platform's schema. This stage opens that pull request in each of the three tenant repos. When the images' source
  commit has no manifest, the bump proposes nothing and says why, as it does today for images from different commits.
- The tenant bump reads each image's source-commit label, as today, and fetches the manifest from the tenant's repo
  at that commit. Images and manifest therefore come from one commit, the reviewer sees the manifest change as a
  diff, and a deploy or a rebuild never needs to reach a tenant repo.
- A tenant whose repo is private needs a read token in the config repo; the owner's three are public today.
- Every bump pull request runs `check-instance`: schema, manifest validation, policy tests, the secret-key test, and a
  full render of the edge configuration. Merging deploys nothing.

### 6.5 Clean history

The platform repo starts from one initial commit made from the stage 3 tree. The example instance's test key and
its ciphertext under `examples/instance/secrets/` are the one exemption. Before the first push, a scan must find
nothing else: the owner's domain, email addresses, tailnet names, SSH public keys, age recipients and any SOPS ciphertext,
plus a secret scanner over the tree. The scan becomes a permanent CI job in the platform repo, with the patterns held
in the private config repo's knowledge only as far as the public job can be generic (key and ciphertext shapes); the
owner-specific strings are checked once, at creation, from the config repo.

### 6.6 The home side until stage 6

`homelab-edge` keeps `roles/db_host`, `roles/app_host`, `playbooks/db.yml`, `playbooks/app.yml`, `tools/pve-setup.py`
and `templates/app-deploy`, and loses everything else at cutover. Its `db-host` and `app-host` workflows become
reusable, and the config repo gets two more thin callers pinned to a commit of `homelab-edge`. The home side thus
reads the same inventory and SOPS files as the edge, from the one private place they live, with no extra token.
What the home playbooks share with the edge (the `tailnet_host` and `docker` roles, the setup action, the runner's
tailnet script, the sops and tailscale pins) is not copied: the home workflows check out the platform at a pinned
commit as a third tree and use it from there. Pins that only the home side uses (PostgreSQL, PgBouncer, TimescaleDB,
pgBackRest for the DB host) stay with the home code. Stage 6 moves that code to a clean repo and repoints the two
callers. (Author's calls.)

### 6.7 Cutover

Only one repository may be able to deploy at any moment.

1. Freeze: disable `deploy`, `init-secrets`, `node-admin` and the bump workflows in `homelab-edge`.
2. Create the private config repo from the template. Copy in the inventory, policy, SOPS files, `known_hosts`,
   `generated.yml` and vendored manifests. The age recipients do not change, so the same keys decrypt.
3. The owner adds the deploy secrets to the config repo.
4. Run `check-instance`, then `deploy` in a new check mode that reports what would change and changes nothing.
   The pass condition is an empty change list.
5. Run `deploy` (tailnet) and `verify` from the config repo.
6. Remove the edge code and edge workflows from `homelab-edge`, leaving 6.6. Point its README at the new repos.
7. In each tenant repo, update the release notes that name `homelab-edge` as the place bumps land.

Rollback before step 6: disable the config repo's workflows, copy the state files back, re-enable the workflows in
`homelab-edge`. The droplet is untouched by either direction, because step 4 proved the two trees render the same.

### 6.8 What only the owner can do

The six repositories exist (created 2026-12-02, MIT). Remaining: add the deploy secrets to the private config repo, and
enable the template flag on `homelab-platform-config` and `homelab-tenant-template`.

### 6.9 GitHub plan for the private config repo

Today's protections exist because `homelab-edge` is public. For a private repository on a personal account, GitHub's
documentation (read 2026-12-02) says:

| Protection used today | Free | Pro | Notes |
|---|---|---|---|
| Environment secrets | No | Yes | "you must use GitHub Pro, GitHub Team, or GitHub Enterprise" |
| Deployment branch restriction on `production` | No | Yes | |
| Required reviewers on an environment | No | No | Enterprise only for private repositories |
| Repository rulesets | No | No | Team and Enterprise only; classic branch protection is the Pro equivalent |

So the model of `docs/runbooks/github-push-token.md` cannot be copied as it is:

- On Pro, environment secrets and the `main`-only restriction carry over, and the ruleset becomes a classic branch
  protection rule that the owner's push token bypasses. The reviewer click is lost; in a single-owner repository it
  was a self-approval, and a typed confirmation input on `deploy` replaces it.
- On Free, secrets become repository secrets readable by a workflow on any branch, and `main` cannot be protected.
  The only writers are the owner and the bump jobs, but the push token would no longer be confined to `main`.

**Owner's decision: the Free plan.** As the sole developer, the owner does not treat these protections as hard
requirements in a private repository. Consequences, accepted:

- The deploy secrets are repository secrets. There is no `production` environment in the config repo.
- `main` is unprotected, so state commits are pushed with the workflow's own token and the separate push token is no
  longer needed. `docs/runbooks/github-push-token.md` does not carry over.
- `deploy` asks for a typed confirmation input in place of the reviewer click.
- If a second person ever gets write access, this section is revisited first.

## 7. Pass conditions

1. The history scan of 6.5 finds nothing in the platform repo.
2. The platform's CI is green using only `examples/instance/`, with no secret configured in that repo.
3. From the config repo, the check-mode deploy reports no change against the running droplet.
4. `deploy` and `verify` from the config repo are green, and the state commit lands in the config repo.
5. A platform bump pull request and a tenant bump pull request are each opened by their workflow and pass
   `check-instance`.
6. A second, throwaway instance created from the config template passes `check-instance` with `example.com` values.
7. After step 6 of the cutover, no workflow in `homelab-edge` can reach the edge.

## 8. Left to the builder

- How the reusable workflow learns the platform commit it was called at (an input checked against the `uses:` pin, or
  a context value), and how `production` environment secrets reach a called workflow; both to be confirmed against
  current GitHub behaviour when planning.
- The exact split between platform defaults and required instance values.
- The mechanics of the check-mode deploy for tasks that are not check-safe today.
- Which runbooks become generic platform docs and which notes stay with the instance.
