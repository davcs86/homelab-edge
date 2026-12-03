# Handoff: stage 4 Task 1 (reusable `edge-*` workflows), PR #203

Written 2026-12-03 06:45 UTC for whoever continues this pull request. Delete this file in the commit that marks
the PR ready for review; it describes a moment, not the repository.

Read this whole file before you run anything. Where it says **stop and ask**, write the question to the owner
and wait. Do not guess.

## 1. What the work is

`homelab-edge` is being split into a reusable platform repository and a private config repository (stage 4 of six;
plan: `docs/superpowers/plans/2026-12-02-stage4-platform-and-config-repos.md`, Task 1 and the second half of
Task 2). This PR is the first step and stays inside `homelab-edge`:

- The five operational workflows are now reusable (`workflow_call`) files named `edge-bump-tenants.yml`,
  `edge-deploy.yml`, `edge-init-secrets.yml`, `edge-node-admin.yml`, `edge-verify.yml`, plus a new
  `edge-check-instance.yml`.
- The old names (`bump-tenants.yml`, `deploy.yml`, `init-secrets.yml`, `node-admin.yml`, `verify.yml`,
  `check-instance.yml`) are short callers. The owner's buttons and schedules keep their names.
- `deploy` has a new mode `plan` that reports what a deploy would change and changes nothing.

Nothing may behave differently for the owner's edge, except: `deploy` now asks for a typed confirmation in every
mode, and mode `plan` exists.

## 2. State at the time of writing

| Thing | State |
|---|---|
| Branch | `claude/platform-core-architecture-jwzmk7`, head `1a49555` plus the commit that adds this file |
| PR | #203, draft, base `main` |
| `main` | `b32ea1a` (merge of #202). **Not merged into the branch yet** |
| Commits of the task | `a05d6f9` prepare, `b4f0088` pure rename, `28a7022` convert, `1a49555` plan mode |
| CI on `1a49555` | `lint`, `policy`, `tools`, `secrets`, `caddy`, `instance / check` green; `sso` was still running; **CodeQL failed** (section 4) |
| Implementer's report | Not handed in. The implementer was still running its full local suite |
| Task review | **Not done.** No reviewer has read this diff |
| Owner's runs | Not requested |

Take a fresh reading before you state any of this to the owner:

```bash
gh api repos/davcs86/homelab-edge/pulls/203 --jq '"\(.head.sha) draft=\(.draft) \(.mergeable_state)"'
gh api 'repos/davcs86/homelab-edge/commits/<sha>/check-runs?per_page=100' \
  --jq '.check_runs[]|"\(.name) \(.status) \(.conclusion)"'
```

Only `gh api` (REST) works in this environment. `gh pr …` is refused.

## 3. Design decisions already made (do not reopen)

1. A caller holds: its trigger, one `uses`, `with`, `secrets: inherit` where a secret is read, and `permissions`,
   `concurrency`, `run-name` where the old workflow had them. `scripts/callers-test.py` allows exactly those keys.
2. Two checkouts per job: the calling repository is the instance; the platform is checked out at `platform_ref`
   into `platform/`; `EDGE_INSTANCE_DIR` points at the instance.
3. Platform actions are used as `./platform/.github/actions/…` and find their files through `GITHUB_ACTION_PATH`.
4. State commits (pins, generated files) run with `git -C "$EDGE_INSTANCE_DIR"`, never in the platform tree. A guard
   fails the job if the platform tree changed after a state-writing job, or if the instance changed after `plan`.
5. `confirm` is its own first job in `edge-deploy.yml`, with no environment and no secret, required for every mode.
6. `environment` is an input; the callers pass `production`.
7. `ci.yml`'s `instance` job calls `edge-check-instance.yml`, so `CI Gate` still depends on it.
8. Owner-specific literals inside step bodies stay byte-identical in this PR. A later task (stage 3 Task 3) moves
   them. Do not tidy them here.
9. `scripts/workflow-equivalence-test.py` proves the converted step bodies equal the old ones, with a written list
   of allowed differences. Any new difference must be added to that list with a reason, never silently.
10. No `actionlint` in this task (it would be a new pin).

One decision is **back in question** because of CodeQL; see 4.2.

## 4. What is broken right now: CodeQL, 5 high and 3 medium

Read the annotations (the alerts API returns 403 here; the check run works):

```bash
id=$(gh api 'repos/davcs86/homelab-edge/commits/<sha>/check-runs?per_page=100' \
  --jq '.check_runs[]|select(.name=="CodeQL")|.id')
gh api repos/davcs86/homelab-edge/check-runs/$id/annotations \
  --jq '.[]|"\(.path):\(.start_line) \(.annotation_level) \(.message)"'
```

### 4.1 High ×5: "cache poisoning … privileged checkout of untrusted code from `inputs.platform_ref`"

Where: `edge-bump-tenants.yml` lines 55, 59, 61; `edge-check-instance.yml` line 45; `edge-deploy.yml` line 63.

Meaning: the job checks out a ref that a caller chooses, and later runs a step that can write a cache shared with
the default branch. Read those lines and find which later step uses a cache (most likely the setup action's
Python or collection cache).

What to do: fix the data flow. Acceptable directions, in order of preference:

1. The jobs that check out `platform_ref` do not write a cache (restore only, or no cache).
2. The cache key includes the resolved platform commit, so a ref cannot poison another ref's cache.

Not acceptable: dismissing the alert, a suppression comment, removing `platform_ref`, or excluding the files
from CodeQL. If neither direction clears the alert after two attempts, **stop and ask**.

### 4.2 Medium ×3: "all organization and repository secrets are passed to the workflow runner"

Where: `edge-deploy.yml:109`, `edge-init-secrets.yml:60`, `edge-node-admin.yml:72`, each at
`secrets[inputs.state_token_secret]`.

Meaning: indexing `secrets` with a dynamic name makes GitHub send every secret to the runner, because it cannot
tell which one is needed. This is a real loss of least privilege, not a false alarm.

This was decision D2 in the design note (pass the state token as a secret's **name**). The note listed two other
options. Present them to the owner and **stop and ask**; this is the owner's choice:

- **C (recommended now):** drop `secrets: inherit`; each caller passes every secret it needs by name under
  `secrets:`, and the reusable workflow declares them under `on.workflow_call.secrets`. Least privilege; the
  callers get longer; `scripts/callers-test.py` and the "allowed keys" rule must change with it.
- **A:** the reusable workflow reads one fixed secret name (for example `STATE_TOKEN`). Shortest files; the owner
  must create that environment secret before the first run.
- **Keep B:** accept the three warnings. Only with the owner's explicit word.

Whichever is chosen: keep the pre-flight that fails before anything changes on the droplet when the token is
missing or empty, and update `docs/decisions.md` and `docs/runbooks/github-push-token.md` in the same commit.

## 5. Steps to finish, in order

1. Wait for (or read) the implementer's report: its test evidence and its list of concerns. If you cannot reach
   it, run the checks of section 6 yourself.
2. Get the owner's answer on 4.2. Fix 4.1 and 4.2. Commit, push, confirm CodeQL is green on the new head.
3. Merge `main` into the branch: `git fetch origin main && git merge --no-edit origin/main`. No rebase, no
   force push. Re-run section 6.
4. Task review by a fresh reviewer that has not seen the implementation reasoning. Give it the plan's Task 1
   text, the diff `3f026c4..HEAD`, and section 3 of this file as the binding constraints. It must return two
   verdicts: matches the task, and quality. Fix every Critical or Important finding, then have the same reviewer
   check only the fix. At most five rounds; after that, list what is still open for the owner.
5. Re-read every doc the diff touches against the code: `README.md`, `docs/decisions.md`,
   `docs/context-constitution.md`, `docs/runbooks/github-push-token.md`, `docs/runbooks/recovery.md`,
   `docs/versions.md`.
6. Delete this file. Rewrite the PR body (section 7). Mark the PR ready:
   `gh api -X POST repos/davcs86/homelab-edge/pulls/203/ccr/ready_for_review`.
7. **Do not enable auto-merge and do not merge.** This PR needs the owner's runs first.

## 6. Checks to run locally

Run everything in a clean environment, from the repository root, one Docker-backed suite at a time:

```bash
env -i PATH=/tmp/venv-edge/bin:/usr/local/bin:/usr/bin:/bin HOME=<an empty scratch dir> LANG=C.UTF-8 \
  DIGITALOCEAN_TOKEN= EDGE_INSTANCE_DIR=examples/instance <command>
```

Commands that matter most for this task:

- `python3 scripts/workflow-equivalence-test.py`
- `python3 scripts/callers-test.py` (uses Docker)
- `python3 scripts/workflow-push-test.py`
- `python3 scripts/bump-image-pin-test.py`
- `python3 scripts/plan-report-test.py`
- `python3 scripts/instance-paths-test.py`
- `scripts/check-instance.sh examples/instance`
- every other step listed in `.github/workflows/ci.yml`; that file is the authority for the full list.

If Docker is down (`docker info` fails), restart the daemon before running Docker suites. A green local run does
not replace CI: report the check runs of the pushed head.

## 7. PR body for the ready-for-review version

It must contain, in plain words:

- What changed and what stays the same for the owner.
- The owner's run order: (1) PR CI green; (2) `verify` run from the PR branch; (3) merge; (4) `verify` on `main`;
  (5) `deploy` with a wrong confirmation, expected to stop in the `confirm` job before anything else; (6) `deploy`
  mode `tailnet` with the right confirmation, expected to change nothing; (7) `deploy` mode `plan`.
- Rollback: revert the merge commit; the old workflow files come back as they were.
- The question about `PUSH_TOKEN` (or its replacement after 4.2): is it still a `production` environment secret
  and not about to expire?

End the body with the two attribution lines already at the bottom of the current body.

## 8. Rules that bind every step

- Never assume a value the owner has not stated (hostname, secret name, schedule, version). Ask.
- No secret in the repository, a log, a commit message or the PR. Never print an environment variable's value.
  Never decrypt the owner's files under `instance/secrets/`; only the committed test key under `examples/instance`.
- Do not use the sandbox's `DIGITALOCEAN_TOKEN`; do not call the DigitalOcean API. Deploy and verify are the
  owner's to run.
- Public surface stays exactly 80/tcp, 443/tcp, 3478/udp.
- Pin every action by commit SHA. Never invent a SHA; if a pin you need exists nowhere in the repository,
  **stop and ask**.
- Never skip, disable or weaken a test to get green. Never push an empty commit or close and reopen the PR to
  re-run CI.
- Push only to `claude/platform-core-architecture-jwzmk7`. No force push. Commit as
  `Claude <noreply@anthropic.com>`.
- Touch only what this task needs. Comments in code state constraints only, at most two lines.
- Do not touch PRs #155 and #105.
- Comment on GitHub only when the owner asks.

## 9. What comes after this PR (not part of it)

1. Stage 3 Task 3: owner literals leave the code; it edits the `edge-*.yml` files, so it starts only after this PR
   is merged.
2. Stage 3 "Task 3b": a first-start command in the tenant manifest, mail delivery proven on the example instance,
   then `scripts/owner-instance-test.py` and the `--start-skip` in CI are deleted.
3. Stage 4 Tasks 3–8: populate `davcs86/homelab-node-edge`, the config template and the private config repository,
   then the cutover. Only one repository may be able to deploy the edge at any moment.
