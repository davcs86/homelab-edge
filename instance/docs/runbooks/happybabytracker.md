# happybabytracker (family tracker)

Parents track their children's feeding, sleep, growth and health in a web app. The admin account only creates parents and
issues invite and reset links; it can never see a child. Two containers on the edge behind Caddy. Since SSO P6 the UI is an
internet name, signed in with SSO (§ 10):

| Name | Container | Host port | Use |
|---|---|---|---|
| `happybaby.public.<domain>` (route `ui`, label `happybaby`, in `instance/tenants/registry.yml`) | `happybabytracker-ui` | `127.0.0.1:9212` | the only thing a browser talks to (its `ORIGIN`), behind Caddy's `happybabytracker_general` and its two login zones on the six password routes (`POST` `/login`, `/invite/*`, `/reset/*`, `/account`, `/account/link-sso`, `/admin/account/link-sso`: 5 a minute, 30 an hour per address); also serves `/healthz` and `/healthz/api` for Gatus |
| none (the tenant's compose network `happybabytracker`) | `happybabytracker-api` | not published (9210) | reached by the UI only, as `http://happybabytracker-api:9210` |

The UI answers `400` on every path except the health paths when the request's host is not its `ORIGIN`, so it is usable on
one name at a time. `ORIGIN` and `PUBLIC_ORIGIN` (the host of the invite and reset links), like every other variable of
the two containers, are declared in `instance/tenants/happybabytracker/manifest.yml`; the deploy's `tenant` role writes them to
`/opt/edge/tenants/happybabytracker/happybabytracker-api.env` and `happybabytracker-ui.env`, beside the tenant's own
compose file `/opt/edge/tenants/happybabytracker/compose.yml` (Compose project `happybabytracker`).
`happybaby.private.<domain>` is retired: it no longer resolves on the tailnet, and the `*.private` site answers it `404`.

The service's own docs: `README.md` and `docs/superpowers/specs/` in `davcs86/happybabytracker`. Traps: `docs/decisions.md`.
Secret shapes: `instance/secrets/README.md`.

Commands below run from the repository root; `sops` needs `SOPS_AGE_SSH_PRIVATE_KEY_FILE=~/keys/sops_admin` (as in
`instance/secrets/README.md` § Read a value locally).

## 1. First deploy

Before the deploy, in this repository:

1. **Generated secrets.** Run **Actions → init-secrets** with `fill_missing` (never `overwrite`) on the branch that holds
   the code, or on `main` once it is merged. It adds `happybabytracker_internal_api_token`,
   `happybabytracker_session_seal_key` and `happybabytracker_vapid_private_key` and keeps every existing key (the OIDC
   client secret is an SSO key: `instance/secrets/README.md`). The run needs approval on the `production`
   environment, which `docs/runbooks/github-push-token.md` restricts to `main`: on any other branch it is blocked until the
   branch is allowed (`docs/runbooks/commsgun.md` § 2 step 3 describes the same constraint and what to read first).
2. **No admin secret.** The admin lives in the app's database and the CLI creates it (step 4); SOPS holds no admin
   username or password since the env admin was retired (the app imported it once, SSO spec § 3).
3. **Deploy.** Run **Actions → deploy** (`tailnet`). Merging the PR that brought the code deployed nothing. The tenant role
   starts the containers under `--wait`, but the API has no healthcheck and runs `restart: unless-stopped`, so a bad secret or a
   username that collides with a parent makes the API refuse to start and crash-loop while the deploy may still pass. After the
   deploy, check `curl http://127.0.0.1:9212/healthz/api` from the edge, the Gatus probe `happybabytracker-api-public`, and
   `sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml logs happybabytracker-api`. If the app's part
   fails, the rest of the deploy still runs and the play ends with `Tenants that failed to deploy: happybabytracker…`
   (the entry names unusable secrets by key, see below; otherwise read the tenant role's failing task above it), and a
   re-run after the fix is enough. If the deploy fails in the stack role, follow `docs/runbooks/recovery.md` § "After a
   deploy that failed part-way" before re-running.
4. **Create the admin** (an empty database only). On a new host the deploy creates the volume `edge_happybabytracker-data`
   itself (the registry adopts it by name); there is no manual volume step. The API refuses to start while its database
   holds no admin, so on a fresh volume it restarts until this runs, or until a restore (§ 5) brings the database back. Choose the username: 3 to 32 of `a-z`, `0-9`, `.`, `_`, `-`, permanent, never
   a parent's. Then `read -rs PW`, type a password (16 to 256 characters), and:

   ```sh
   printf '%s\n' "$PW" | ssh david_admin@edge "sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml run --rm -T happybabytracker-api admin create <username>"
   unset PW
   ```

   It exits 0, and the API starts at its next restart. Keep the password yourself; nothing else holds it.

   The app's first start creates `happybabytracker.db` in its volume, and the backup job fails, headscale part included,
   whenever that file is missing (`edge-backup` stops before it writes the archive). The deploy starts the stack before it installs the
   timer, so this holds after any successful deploy; do not remove the volume `edge_happybabytracker-data` without
   starting the app again before the next 00:00 or 12:00 UTC.

Verify from any device (the name is public). Replace `<domain>`:

```sh
for p in healthz healthz/api login; do curl -sS -o /dev/null -w "$p %{http_code}\n" "https://happybaby.public.<domain>/$p"; done
```

Each prints `200`. Then check:

- **The old name is gone.** From a tailnet device,
  `curl -sS -o /dev/null -w '%{http_code}\n' --resolve "happybaby.private.<domain>:443:$(tailscale ip -4 edge)" https://happybaby.private.<domain>/healthz`
  prints `404` (without `--resolve` it prints `000`: the name has no DNS record any more).
- **Gatus.** `https://status.private.<domain>`, group `public`: `happybabytracker-ui-public` (`/healthz`, certificate
  lifetime too) and `happybabytracker-api-public` (`/healthz/api`) are green.
- **The API is not published.** `ssh david_admin@edge 'sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml ps happybabytracker-api happybabytracker-ui'`
  shows both running and a port mapping only for the UI (`127.0.0.1:9212->9212`).
- **Backup.** `ssh david_admin@edge 'systemctl list-timers edge-backup.timer'` shows the next run at 00:00 or 12:00 UTC (up
  to 10 minutes later). To prove it now:
  `ssh david_admin@edge 'sudo systemctl start edge-backup.service; sudo journalctl -u edge-backup.service --since -15min --no-pager -o cat'`
  ends with `happybabytracker database happybabytracker.db: integrity ok` and `restore drill OK`, and the service finishes
  without a failure (it then pushes the heartbeat).
- **Sign in.** Open `https://happybaby.public.<domain>/login`: in `local` or `both` with the admin's username and password
  (step 4, or § 4 after a reset); in `oidc` with **Sign in with SSO** once the admin is linked (§ 10). The admin lands on
  the Parents page.

If a secret is missing or unusable, the tenant role refuses it at "Secrets are usable" before it writes any file for
happybabytracker; the rest of the deploy goes on, and the play fails at its end with
`Tenants that failed to deploy: happybabytracker: <problems>`. The problems name keys, never values. Check the values
without printing them (this prints each key's length and whether it holds a forbidden character):

```sh
for fk in tenants/happybabytracker:internal_api_token tenants/happybabytracker:session_seal_key tenants/happybabytracker:vapid_private_key platform:authelia_client_secret_happybabytracker; do
  f=${fk%%:*} k=${fk#*:}
  printf '%s: ' "$k"
  sops decrypt --extract "[\"$k\"]" "instance/secrets/$f.sops.yaml" | python3 -c 'import sys; v = sys.stdin.read(); print(len(v), "characters;", "BAD (quote, backslash or line break)" if any(c in v for c in "\x27\\\r\n") else "no forbidden character")'
done
```

| Problem | Cause | Limit |
|---|---|---|
| `secret <key> is missing` | a key is not in SOPS | the four keys above |
| `<key> holds a character an env file cannot carry` | a quote, backslash or line break | — |
| `secret <key> is shorter than 32 characters` | the internal token or the seal key is too short | 32 or more (generated ones are 48) |
| `secret happybabytracker_vapid_private_key does not match its pattern` | not 43 unpadded base64url characters | `^[A-Za-z0-9_-]{43}$` |

The limits are the manifest's (`secrets` in `instance/tenants/happybabytracker/manifest.yml`). An `auth_mode` other than `local`,
`oidc` or `both` (§ 10) stops the deploy earlier, at "Tenant model", before anything is written. The client secret's
`_pbkdf2` twin, Authelia's copy, is checked by "OIDC client hashes are present and fit a single-quoted line" (SSO block).

## 2. Add a parent

1. Sign in as the admin and open **Parents**. Enter a username (3 to 32 characters of `a-z`, `0-9`, `.`, `_`, `-`;
   permanent) and a display name, then **Add parent**.
2. The page shows an invite link once, in that response only: copy it now and send it to the parent. It works once and
   expires in 72 hours. If it is lost, press **Reset link** on the parent's row: for a parent who has not set a password
   yet, that issues a new invite.
3. The parent opens the link and chooses a password (at least 12 characters). Status **Active** on the Parents page confirms it.

The admin can also disable and enable parents. The API refuses to disable a parent who is the only active guardian of a
child, and says only that, with no name or count.

## 3. Reset a password

On the Parents page press **Reset link** on the parent's row and send the link. It works once and expires in 1 hour;
using it signs that parent out everywhere. A parent who is signed in changes their own password in the app. Nobody,
the admin included, can read a password.

Check: the parent opens the link, sets a new password and signs in with it; the old password is refused.

## 4. Reset the admin password; rotate the internal token

**Admin password.** The CLI is the only writer (the env admin was retired). Run `read -rs PW`, type or paste the new
password (16 to 256 characters) and press Enter, then, with the admin's username (shown on the admin's **Account** page):

```sh
printf '%s\n' "$PW" | ssh david_admin@edge "sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml run --rm -T happybabytracker-api admin reset-password <username>"
unset PW
```

The password travels on stdin only, never in a command line or a log. The CLI exits 0 on success, 1 on a refusal (such
as no admin with that username) and 2 on a usage error, and ends that admin's sessions. Keep the new password yourself.
The same form runs the CLI's other verbs, `create <username>` (only while no admin exists, § 1 step 4) and
`unlink-sso <username>` (`docs/runbooks/sso.md`). The one-off container takes no port, does not restart and does not
answer to the name `happybabytracker-api`, so the UI keeps reaching the running API; the two share the database as two
SQLite writers. The admin username is permanent.

Check (in `local` or `both`; § 10): the old admin password is refused at `/login`, the new one works, and the admin's
session opened before it is back at `/login`.

**Internal token.** Replace `happybabytracker_internal_api_token` in SOPS (at least 32 characters, no quote, backslash or
line break):

```sh
sops set instance/secrets/tenants/happybabytracker.sops.yaml '["internal_api_token"]' "\"$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')\""
```

Commit, merge, run **Actions → deploy** (`tailnet`): it rewrites both env files and recreates both containers; the data
volume is kept, and no session ends. Never rotate `happybabytracker_vapid_private_key` casually (section 7).

## 5. Restore the data

`docs/runbooks/recovery.md` § Restore happybabytracker.

## 6. Backups

The edge backup job covers this app twice a day (00:00 and 12:00 UTC, up to 10 minutes later): `edge-backup` snapshots
`happybabytracker.db` into the same `age`-encrypted archive as headscale, copies it to the backup host and the restore drill
checks the archived database with `PRAGMA integrity_check`. The Gatus heartbeat is still named `nightly-backup` although it
now runs twice a day (the pushers use that name: EDGE-10); it alerts after 14 hours of silence. The backup host's SSH key
is pinned (`backup_host_known_hosts`, `StrictHostKeyChecking=yes`), so the archives, which hold health data, go only to
that host; a rebuilt backup VM needs its new key there (`docs/decisions.md`).

## 7. The VAPID key (Web Push)

The deploy renders `happybabytracker_vapid_private_key` into `happybabytracker-api.env` as `VAPID_PRIVATE_KEY`, with
`VAPID_SUBJECT` set to the UI's origin (`https://happybaby.public.<domain>`), always as a pair (the API refuses to start
with only one of the two). Before it writes the file, the tenant role checks the key against the manifest's pattern:
43 unpadded base64url characters. `HBT_ALLOW_FAKE_PUSH` is a test switch and is never rendered on the edge.

An API image older than the app's reminders release (plan 6) does not read either variable, so Web Push stays off until
that image is deployed. From then on the API logs a `channels` line with `push` `on` at every start:

```sh
ssh david_admin@edge 'sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml logs happybabytracker-api | grep channels | tail -n 1'
```

and a parent's **Account → Notifications** page (`/account/notifications`) no longer says "Web Push is not configured on this server.". Each
parent turns notifications on per device there; on iPhone and iPad only from the app added to the Home Screen (iOS and
iPadOS 16.4 or later). The app's `docs/runbooks/reminders.md` covers a reminder that did not arrive.

Changing the key stops delivery to every registered device: each parent must turn notifications off and on again on each
device. `init-secrets` `fill_missing` never replaces it; `overwrite` does, so avoid `overwrite` once the app is live.

To turn Web Push off, remove both `VAPID_*` entries from service `api`'s `env` in `instance/tenants/happybabytracker/manifest.yml`
and deploy; devices stay registered.

## 7a. The US provider lookup (NPI_SEARCH)

The setting `npi_search` in happybabytracker's registry entry, `instance/tenants/registry.yml` (`true`
there; the manifest's default is `false`), renders `NPI_SEARCH='1'` into `happybabytracker-api.env`; `false` renders no
line, which turns the lookup off. The API accepts only `1` or unset and refuses to start with any other value, so never
set the variable another way. With it on, the API searches the US national provider registry (NPPES) at
`https://npiregistry.cms.hhs.gov` over the droplet's open outbound HTTPS; no secret and no egress rule is needed. An API
image older than happybabytracker #25 (plan 10) ignores the variable.

To turn it off: set `npi_search: false` there, merge, run **Actions → deploy** (`tailnet`); the deploy rewrites
`happybabytracker-api.env` and recreates the API container. After the first deploy with it on, check one search by hand
in the visit form ("Find a US provider"): the app's smoke test never calls the real registry.

## 8. Image updates

The `bump-tenants` workflow opens one PR (branch `bump/happybabytracker`) that pins both `happybabytracker_api_image`
and `happybabytracker_ui_image`: daily, or at once from **Actions → bump-tenants → Run workflow** with `tenant`
`happybabytracker` (optional `digests`, `api=sha256:…,ui=sha256:…`, to pin instead of the newest). It proposes nothing
when the two images' revision labels differ or are missing, so the API and the UI never ship from different commits.
Merging deploys nothing: run **Actions → deploy** (`tailnet`) afterwards. A docs- or CI-only merge in `happybabytracker`
also produces a bump PR that changes nothing on the edge. Before the deploy that brings the first SSO-capable image
(§ 4), take an `edge-backup` archive (section 1, Backup): its migration is forward-only, so once it has run never pin an
older digest. Pin format and rationale: `instance/docs/tenant-versions.md`. Check: after the deploy,
`ssh david_admin@edge 'sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml ps happybabytracker-api happybabytracker-ui'` shows both
running and the Gatus probes stay green.

## 9. Logs

The containers log JSON lines of ids and enumerated facts, never a name, username, note, value or secret:

```sh
ssh david_admin@edge 'sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml logs --since 1h happybabytracker-api happybabytracker-ui'
```

Invite and reset tokens travel in the URL path (`/invite/<token>`, `/reset/<token>`). Since SSO P6 the name logs to the
`*.public` site's Caddy access log, `/var/log/caddy/public.access.log`, which drops query strings (the SSO callback's `code`
and `state` included), `Referer` and redirect `Location`, and rewrites the two token paths to `/invite/` and `/reset/`;
Caddy's `redacted_requests` logger (stderr, the `caddy` container's Docker log) does the same. Lines the `*.private` log wrote
before the move keep the path until they age out (`roll_keep_for` 720 hours); the owner accepted that (a token works once
and expires in 72 hours or 1 hour). Nothing is shipped from the edge to OTEL: no log shipper exists in `roles/`,
`inventories/` or `playbooks/`. Whoever adds one must scrub `/invite/*` and `/reset/*` before anything is exported, because
the app's own rule is that those tokens never reach OTEL.

Query the access log by host, path, status and client, never by token:

```sh
ssh david_admin@edge "sudo jq -c 'select(.request.host==\"happybaby.public.<domain>\") | {uri:.request.uri, status, ua:.request.headers[\"User-Agent\"][0]}' /var/log/caddy/public.access.log | tail -n 20"
```

## 10. SSO

**Modes.** The setting `auth_mode` in happybabytracker's registry entry, `instance/tenants/registry.yml`
(`local`, `both`, `oidc`: the manifest's enum, so the deploy refuses anything else), becomes the API's `AUTH_MODE`. Switching is a one-line PR and **Actions → deploy**; no app login.
What each mode allows (the app's spec 5.5):

| | `local` | `both` | `oidc` |
|---|---|---|---|
| Password login | yes | yes | refused (`mode_refused`) |
| SSO login | refused | yes | yes |
| Invite redeemed with a password | yes | yes | refused; the token stays usable |
| Invite redeemed with SSO | refused; the token stays usable | yes | yes |
| Reset link | yes | yes | refused (break-glass only, in `both`) |
| Re-auth and **Link SSO** | refused | yes | refused |

Break-glass while the portal is down: switch to `both` and sign in with the password. A parent who joined by SSO has no
password: the admin presses **Reset link**, which for them issues an invite (72 h) that they redeem with a password in `both`.

**The relying party.** The UI is Authelia's `happybabytracker` client (`https://auth.public.<domain>`, `client_secret_basic`
+ PKCE), with `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` (SOPS `authelia_client_secret_happybabytracker`;
rotation: `docs/runbooks/sso.md` § 9.9) and `SESSION_SEAL_KEY` (SOPS `happybabytracker_session_seal_key`, which encrypts
the OIDC transaction cookie; rotating it only fails SSO attempts in flight) in `happybabytracker-ui.env`. It reaches the
portal through Caddy on the host (`extra_hosts`). The deploy never renders `OIDC_SCOPES` (the app's default `openid profile` is enough) or
`OIDC_AUTO_PROVISION`, which the UI refuses even when empty.

**Linking.** In `both` only, from **My profile → Link SSO** (a parent) or the admin's **Account → Link SSO**: enter the
local password, sign in again at the portal (it forces re-authentication), then confirm "You are linking …". A second link
of the same portal account, or of an account that is already linked, is refused ("already linked"). One browser profile per
portal account (`docs/runbooks/sso.md` § 2.6).

**A new parent.** The admin adds the parent (§ 2) after creating the person in lldap with group `happybabytracker`
(`docs/runbooks/sso.md` § 3); a guardian can grant them kids before they redeem. In `oidc` the invite page offers only
**Continue with single sign-on**; the parent confirms the link and lands on their kids, with no app password.

**Unlink and offboard.** The admin unlinks or disables a parent on **Parents**; either deletes their sessions, push
subscriptions and ntfy topic. Until then an offboarded parent's sessions slide on and their devices keep getting reminders
(`docs/runbooks/sso.md` § 4). The admin's own link: `admin unlink-sso <username>` (§ 4's CLI form).

**The origin move.** Installed apps, push subscriptions and the push-device cookie belong to the old origin, so each existing
parent opens **Account → Notifications** on `happybaby.public.<domain>`, enables push, deletes the old device's row and
removes the old installed app. A device enabled on the new origin whose old row is kept gets every reminder twice.

**Diagnose an SSO failure.** `/auth/callback` always answers 200, so its status in the access log proves nothing. Read, in order:

```sh
T='sudo docker compose -f /opt/edge/tenants/happybabytracker/compose.yml' C='sudo docker compose -f /opt/edge/compose.yml'
$T logs --since 15m happybabytracker-ui | grep '"sso refused"'                 # the UI's code
$T logs --since 15m happybabytracker-api | grep -E 'oidc|identities|reauth|redeem'   # route and status
$C logs --since 15m authelia | grep -iE 'happybabytracker|error' | tail          # token-endpoint errors
```

The UI's codes: `discovery` (the portal or its JWKS unreachable or refused; run the probe below), `idp_error` (the portal
refused, e.g. a person outside the group), `state`, `exchange` (the token endpoint; Authelia's log names the reason),
`id_token`, `auth_time` (no fresh re-authentication on a link or invite), `not_linked`, `mode_refused`, `already_linked`,
`reauth_required` (more than 5 minutes between the password and the confirmation), `binding`, `not_found` (a used, expired
or reset invite), `oidc_not_configured`. The discovery probe, from inside the UI container:

```sh
sudo docker exec "$(sudo docker ps -qf label=com.docker.compose.service=happybabytracker-ui)" node -e \
  'fetch("https://auth.public.<domain>/.well-known/openid-configuration").then(r=>r.json()).then(j=>console.log(j.issuer, new URL(j.jwks_uri).origin))'
```

It prints the issuer twice, exactly. Signing keys: the UI refetches the portal's key set once it is 300 s old and fails
closed, so a rotated key is picked up within 300 s (`docs/runbooks/sso.md` § 9.8).

## 11. Back to the core project (rollback)

The app runs as the tenant project `happybabytracker`; before that, its two services were part of the core project. On
the way in, the cutover deploy removed the core's network `edge_happybabytracker` before the tenant started, and
`/opt/edge/happybabytracker/` (the old env files) once it was up and healthy: the registry entry's `retire_networks`
and `retire_paths`. Both were removed since, with the code that read them (the change that drops `retire_networks`
from `schemas/tenant-registry.schema.json`, titled "refactor(tenant): drop the migrations' one-time retire settings
and the old CA name"). The order below is `docs/runbooks/onboard-service.md`'s "Roll back a move out of the core",
which says why each step is where it is.

Fix forward first: a failed tenant deploy leaves the core and the other tenants running, and a bad image is undone by
reverting the last `bump/happybabytracker` pull request (`git revert -m 1 <merge>`; #184, the latest, reverted cleanly
on 2026-12-02). Whatever you
do, the data stays on `edge_happybabytracker-data`: nothing below removes or recreates it, and the tenant is brought
down without `-v`.

1. **Rollback.** On a branch, revert the removal as one commit (the newest commit
   `git log -S retire_networks --oneline -- schemas/tenant-registry.schema.json` lists), then the move as another: pull
   request #182, merge commit `3d70d4e`, so `git revert -m 1 3d70d4e`. That revert conflicts (tested 2026-12-02) in 18
   files, listed in `docs/runbooks/onboard-service.md`: the core's Caddyfile, compose and Gatus templates and its tasks,
   the backup role, the inventory and several tests and docs. Resolve toward happybabytracker's pre-move wiring in the core
   (`git show 3d70d4e^1:<path>`) plus today's version of everything else; the branch must pass `ci` before you run
   **Actions → deploy** (`tailnet`). The move's revert takes the manifest, the registry entry and the core wiring; the
   tenant role's departed-tenant tasks and the dead-man's tenant check came in an earlier pull request and stay, and
   the deploy needs them here. Before the core starts, the deploy brings down every tenant project that is no longer in
   the registry (`docker compose -p <name> -f /opt/edge/tenants/<name>/compose.yml down`, never `-v`) and removes its
   directory, so port 9212 is free. The core then recreates both containers on the same volume
   `edge_happybabytracker-data`, its network and `/opt/edge/happybabytracker/`.
2. **Moving it out again.** Revert step 1's move-revert commit only (the removal stays reverted, so the registry entry
   returns with its `retire_networks` and `retire_paths` and the code reads them); deploy. The tenant's deploy removes
   the core's network before the tenant starts and the env directory once it is healthy.
3. **Clean up again**, in a later PR once step 2 is verified: revert step 1's removal-revert commit; deploy. Its tasks
   are then no-ops.

The edge dead-man (`edge-deadman`) and node-admin `diagnose-boot` check the tenant project the same way as the core one.
