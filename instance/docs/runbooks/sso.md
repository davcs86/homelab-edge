# SSO (Authelia): platform admin reference

> **Status: program closed 2026-12-01. P1 deployed; xstockstrat staging on SSO (`oidc`) since 2026-11-29 (P2); prod deferred (P3); webhooks-mcp on SSO (`oauth`) since 2026-11-30 (P4); commsgun on SSO (`oidc`) and Authelia mailing through commsgun since
> 2026-12-01 (P5); happybabytracker on SSO (`oidc`) since 2026-12-01 (P6).** Authelia, lldap, the nine OIDC clients, their backups and probes are deployed; xstockstrat prod
> still runs its local login (P3 deferred). happybabytracker: `docs/runbooks/happybabytracker.md` § 10. Code: `roles/stack/templates/authelia-config.yml.j2`,
> `compose.yml.j2` (`authelia`, `lldap`), `roles/stack/tasks/main.yml` (SSO block and sync), `scripts/sso_sync.py`. Decision
> record: `docs/decisions.md` § Design decisions, "SSO is Authelia", and § Known traps, "SSO P1"; full design, spike record and
> open items: `docs/superpowers/specs/2026-11-23-authelia-sso-respec.md`. Edge commands and operations: § 9.

Authelia on the edge (`https://auth.public.<domain>`) is the one login (password + passkey or TOTP) and the one OAuth/OIDC
token issuer for the homelab apps. It proves who a person is and gates which apps they may open; each app owns its users and
roles. People and passwords live in lldap (admin UI, tailnet-only: `https://lldap.private.<domain>`). DigitalOcean
xstockstrat deployments never use SSO (`AUTH_MODE=local`).

## 1. Model

| Concept | Lives in | Owner | Notes |
|---|---|---|---|
| Person (username, display name, email, groups) | lldap only (never SOPS or this repo) | platform admin, in lldap's UI | One account per person. lldap lets every user change their own email and display name (verified on the pinned image, 2026-12-02); no check here depends on a person's email. Every person is in `sso_people`. |
| Password | lldap only (never SOPS) | the person | Set and reset with **Forgot password**; the link lasts 1 h. |
| `sub` (UUID) | Authelia's SQLite and the person's `sso-sub` attribute in lldap | the deploy | Minted by Authelia at the person's first OIDC authorization, not at a portal login (SSO spec P1 record, Step 6); each deploy copies it to lldap, and restores either copy from the other, so links survive losing one database (§ 9.4). |
| Second factor (passkey / TOTP) | Authelia SQLite | the person | Any TOTP app (e.g. Authy) works. Another device needs an existing one; losing every device needs an admin. |
| App access | the person's groups | platform admin | One group per app; a person holds any number. |
| App account, role, link to the `sub` | each app's database | each app's admin | Never in Authelia. xstockstrat roles: `manage-users.py update-roles`. |
| Role, in a tenant whose manifest lists `roles` | the person's lldap groups `<tenant>-<role>` | platform admin, in lldap's UI | The deploy creates the groups; the app reads them from the `groups` claim, or, with `ldap: true`, from the person's `memberOf` (§ 9.10). |
| Directory account of a tenant with `ldap: true` | lldap user `svc-<tenant>`, its password in SOPS | the deploy | Read-only (`lldap_strict_readonly` only); the tenant's API binds as it over LDAPS (§ 9.10). Not a person: never in `sso_people`. |

| Group | Opens |
|---|---|
| `sso_people` | the portal itself (everyone; removing it is how a person is disabled) |
| `xstockstrat` | xstockstrat (prod) web + MCP (the Claude.ai connector) |
| `xstockstrat-staging` | xstockstrat-staging web + MCP |
| `webhooks-mcp` | webhooks-mcp `/mcp` (only this group's clients get the `webhooks-mcp` scope the app checks) |
| `commsgun` | commsgun dashboard |
| `happybabytracker` | happybabytracker (parent or admin, as the app's own account says) |

**Role groups and the `groups` claim.** A tenant whose manifest lists `roles` gets one lldap group per role, named
`<tenant>-<role>` (role `admin` of tenant `ok` is `ok-admin`). A role group opens nothing at the portal: the person also
needs the tenant's own group (the table above), so give both. An OIDC client declared with `groups: true` may ask for
Authelia's `groups` scope, and no other client can (the request fails with `invalid_scope`). The claim lists **every**
group the person is in, `sso_people` and other tenants' groups included: Authelia 4.39.28 cannot filter it per client,
so the app keeps only its own `<tenant>-` groups. A web client gets it in the ID token and from userinfo (the tenant
kit's sign-in reads the ID token's `groups` and falls back to userinfo); an MCP client only in its JWT access token (it
has no `openid` scope, and userinfo refuses a token without one). Only a tenant manifest can ask: `groups` on an
`authelia_oidc_clients` entry is ignored. Authelia reads the
groups when it issues a token, so a change shows at the next login, or at an MCP client's next token refresh.

Each app runs `AUTH_MODE=oidc`. Switching an app to `both` turns its local login back on (public, behind Caddy's login
limits) for linking or break-glass; switch it back afterwards. Gatus and Proxmox stay outside SSO (a later phase). headscale
device login never uses SSO.

## 2. Hard rules

1. **Never rename or reuse a username, and never change a pinned `sub`.** Every app link is keyed on `(issuer, sub)`; a
   reused username would inherit the old person's links. Change the display name or email instead; for a rename, § 7.
2. **Never rename `auth.public.<domain>`, and never rotate lldap's `key_seed`.** The hostname is every link's issuer and every
   passkey's RP ID; stored passwords depend on the seed.
3. **Group membership opens the door; the app grants the role.** A person in a group but not linked in that app is refused
   there until they link (§ 5). In a tenant that lists `roles`, the role groups are the grant (§ 1).
4. **Authelia's and lldap's SQLite are backed up twice a day and must stay so.** lldap's is the only copy of people and
   passwords; each `sub`, once a deploy has copied it, survives the loss of either database, not both (§ 8).
5. **Passwords never go into SOPS or this repo.** lldap is their only writer.
6. **One browser profile per account** for anyone with several (`david`, `david_admin`, `david_claude`): the portal cookie
   is shared, so one profile would land you in an app as the wrong account.

## 3. Add a person

1. Decide the username (permanent, § 2.1), email and groups. Usernames starting with `svc-` belong to the deploy's
   directory accounts (§ 9.10): give people, and service accounts you make by hand, other names.
2. In lldap's UI (`https://lldap.private.<domain>`, signed in as lldap's `admin`: § 9.3), create the user with that username,
   display name and email, no password, and add them to `sso_people` and their app groups.
3. At `https://auth.public.<domain>` they press **Forgot password**, set a password from the emailed link (valid 1 h), log
   in, and enrol a passkey or TOTP app with an emailed code. Both emails go through commsgun (app `authelia`,
   `docs/runbooks/commsgun.md` § 10); if it is down, § 9.2 is the fallback. For a new
   account this first enrolment rests on the mailbox alone; enrol with the person to close that.
4. In each app, link (§ 5).
5. Deploy: it copies their new `sub` into lldap (until then it exists only in Authelia and its backup).

## 4. Change access, password, second factor, or remove a person

| Change | Steps | Takes effect |
|---|---|---|
| Grant an app | add the group in lldap's UI; the person links in that app (§ 5) | after linking |
| Grant or change a role (tenant with `roles`) | add or remove the person's `<tenant>-<role>` group in lldap's UI; they also need the tenant's group | next login; an MCP client at its next token refresh |
| Revoke an app | remove the group in lldap's UI; disable the user in that app (webhooks-mcp has none) | new logins at once; app sessions end when disabled in the app; **webhooks-mcp:** a group removal does not end it (refresh survives it, spike S4); remove `david_claude` from `sso_people` instead: access ends within 6 min (SSO spec § 4.11) |
| Reset a password | the person uses **Forgot password** | at once; login still needs the second factor |
| Lost every device | `authelia storage user totp delete <user>` / `authelia storage user webauthn delete <user> --all` (§ 9.1), then re-enrol **with the admin present** (with no device left, the emailed code alone would suffice) | next login |
| Unban after regulation | `authelia storage bans user revoke <user>` (§ 9.1) | at once; bans also expire after 5 min |
| Change email | edit it in lldap's UI | at once for Authelia's emails; xstockstrat keeps its own copy, commsgun and happybabytracker store none; nothing syncs it |
| Remove a person | remove `sso_people` and their app groups in lldap's UI (no login, no reset); in every app disable them (xstockstrat, in each environment: deactivate them on `/config-ui/users`, then `manage-users.py unlink-sso <email>`; commsgun: `docker compose run --rm -T commsgun-admin admin disable <username>`; happybabytracker: the admin disables or unlinks the parent, which also deletes their push subscriptions and ntfy topic: until then medication reminders keep reaching their devices; if the person is happybabytracker's admin, `docker compose run --rm -T happybabytracker-api admin unlink-sso <username>` and `admin reset-password <username>`, since the admin is never deleted; webhooks-mcp: nothing beyond the group); clear their `sso-sub` in lldap (or a later deploy re-applies it); their Authelia identifier stays: Authelia 4.39.28 has no identifier delete, and it is harmless (out of `sso_people`, ignored by the reconcile, usernames never reused; owner, 2026-11-27) | at once for new logins; refresh tokens per spike S24, app-side refusal otherwise (webhooks-mcp has none: access ends within 6 min, SSO spec § 4.11) |
| Change an xstockstrat role | `manage-users.py update-roles <email> --roles …` against that environment | web: at the next access-JWT refresh, up to `jwt.access_ttl_seconds` (default 900 s); MCP: within ~60 s |

## 5. Linking app accounts

Linking is always explicit. No app matches by email or username, and none creates accounts on first login (no app
implements auto-provisioning; never set `OIDC_AUTO_PROVISION`, which commsgun and happybabytracker refuse even as `false`).
A tenant that lists `roles` is the exception by design: its app creates the account at the first login of a person in
one of its role groups, and refuses anyone in none (tenant kit spec § 6.6).
Where a local login is needed, switch the app to `both` for the window. For xstockstrat a `both` window cuts every
Authelia-connected MCP connector off until it is back on `oidc` (its MCP uses the built-in OAuth server in `both`);
reconnect each one afterwards (§ 6).

- **xstockstrat (each environment):** the person signs in with their local password, presses **Link SSO**, re-authenticates,
  and confirms the account. A new person is first created with `manage-users.py create-user` (every xstockstrat user keeps a
  password). An unlinked SSO login or MCP token is refused with `not linked`.
- **commsgun / happybabytracker admin:** the admin signs in locally, re-authenticates and presses **Link SSO**.
- **happybabytracker parents:** an existing parent links like the admin; a new parent is created by the admin, whose invite
  link is redeemed with SSO in `oidc` (a password redemption works only in `local`/`both`; reset links only in `local`/`both`). The admin can unlink a parent's SSO identity; unlinking also deletes
  their push subscriptions and ntfy topic.
- **webhooks-mcp:** no accounts and nothing to link: group `webhooks-mcp` grants the scope it checks.

## 6. xstockstrat cutover (once per environment)

Staging: done 2026-11-29 (SSO spec § 11, P2 record). Production: deferred until the prod app runs (P3).

Gates before the first `both` (xstockstrat 345 design § 6); each is a hard stop:
- the login zones cover `POST /accounts/api/sso/confirm` (SSO spec § 4.3): in `Caddyfile.j2` `public_routes` for both
  xstockstrat sites, sharing one counter with `POST /api/auth/login`, pinned in `caddy-routing-test.sh`;
- spike S17 shows a fresh `auth_time` on `prompt=login` + `max_age=1`;
- the web client is registered with `openid profile email` and the claims policy (SSO spec § 4.6);
- the seeded admin row has the owner's password (step 1; staging met 2026-11-28);
- `identity/jwt.access_ttl_seconds` is at least 660 (default 900): Link SSO refuses to start below it (xstockstrat feature 370).

1. Before the first SSO login, the seeded admin row (`admin@localhost`, `services/xstockstrat-identity/migrations/002_seed_admin.up.sql`)
   gets the owner's password with `manage-users.py reset-password` if it is not known.
2. In that environment's config set `ui/oidc.issuer`, `ui/oidc.client_id`, `ui/oidc.client_secret` (copied from the edge's
   SOPS), `ui/oidc.mcp_client_id` and `ui/oidc.mcp_client_id_readonly` (the Claude.ai clients), and `agent/oidc.issuer` (the same issuer; empty or invalid, every `oidc` MCP call answers 503), then
   `manage-users.py set-auth-mode both --environment <production|staging> --reason …` (345 FR-17). xstockstrat's own
   runbook, `docs/runbooks/authelia-sso-cutover.md` (added by 345), has the exact steps. From here until step 4, MCP
   connectors use the built-in OAuth server.
3. Sign in with the password, **Link SSO**, sign out, sign in with SSO. Stop Authelia briefly: the password login still works.
4. `set-auth-mode oidc`. Until then MCP stays on xstockstrat's built-in OAuth server (in `local` and `both`).
5. Connect the Claude.ai connector to Authelia with the pre-registered client IDs (xstockstrat
   `docs/runbooks/mcp-tools.md`, 345 FR-13); it signs in as the same person. Leave the two
   `ui/oidc.mcp_client_id_claude_code*` keys empty: the edge registers no Claude Code client (SSO spec § 4.6).

Rollback at any point: `manage-users.py set-auth-mode local --environment … --reason …`, run over the tailnet without
a login. The built-in server registers clients dynamically: clear each
connector's pre-registered client ID, then reconnect; paste it back when returning to `oidc`.

## 6b. webhooks-mcp cutover

1. Deploy in `static+oauth` (done, PR #154; the `webhooks_mcp_auth_mode` variable it used was removed with the key). The env file then set
   `AUTH_MODE`, `OAUTH_ISSUER=https://auth.public.<domain>` (no trailing slash) and
   `OAUTH_RESOURCE=https://webhooks-mcp.public.<domain>/mcp` (path exactly `/mcp`) together, and `static` removes all three
   (webhooks-mcp contract C4). Both the static key and Authelia tokens work. Caddy also proxies
   `/.well-known/oauth-protected-resource/mcp`, and the container reaches the portal through `extra_hosts` (`host-gateway`).
2. Move every `MCP_AUTH_KEY` consumer: the Claude.ai connector signs in as `david_claude` (the only consumer in the
   access logs; manual `curl` tests use the static key only in this window).
3. `oauth` (done 2026-11-30, PR #156) and the key retired from the template and `init_secrets.py` (PR #158) and from SOPS (#172). Rollback now: revert the PRs, run **init-secrets** with
   `fill_missing` (the old key is gone, so a new one is made) and deploy; a new key means any static client needs it.

`SEED_USER_ID` (the `user_id` that owns seeded and legacy rows) is unaffected: linking keeps every `user_id`.

## 7. A username must change anyway

1. Create the new person (§ 3); they get a new `sub` at first login.
2. In each app, unlink the old identity and link the new one (§ 5): xstockstrat `manage-users.py unlink-sso <email>`;
   commsgun `docker compose -f /opt/edge/tenants/commsgun/compose.yml run --rm -T commsgun-admin admin unlink <username>`; happybabytracker parents through the
   admin's unlink, its admin through `docker compose run --rm -T happybabytracker-api admin unlink-sso <username>`;
   webhooks-mcp nothing to unlink (give the new person group `webhooks-mcp`).
3. Remove the old person (§ 4: `sso-sub` cleared, Authelia identifier left); the old username is never reused.

## 8. Outages and recovery

| Situation | Effect | Action |
|---|---|---|
| Authelia down | no new SSO logins; open app sessions keep working; MCP calls work until their access token expires (webhooks-mcp: 5 min, plus a 60 s grace, since refresh needs Authelia); after 3600 s every MCP call fails (SSO spec § 3 signing keys) | Gatus alerts via ntfy; fix and restart. Break-glass: switch the app to `both` and use its local login. A happybabytracker parent who joined by SSO has no password: the admin presses **Reset link**, which for a parent without one issues an invite link (72 h); with the app in `both` the parent opens it, sets a password and signs in with it. For xstockstrat that ends MCP access through Authelia at once: its MCP moves to the built-in server (§ 6 rollback). |
| Authelia restarted | portal sessions end (they are in memory); app sessions and refresh tokens survive | none |
| Authelia SQLite lost | second factors and refresh tokens gone; `sub`s re-applied from lldap before it serves | Restore from the edge backup (`docs/runbooks/recovery.md`) **before anyone logs in**. Without one: redeploy and re-enrol everyone with an admin present; app links survive. |
| lldap down | no logins and no resets | Gatus alerts; fix and restart. Break-glass as for Authelia down. |
| lldap SQLite lost | people and passwords gone | Restore from the edge backup. Without one: recreate each person by hand with the same username; the next deploy copies each `sub` back from Authelia; everyone resets their password. Both databases lost without backups: people relink in every app (§ 7). |
| commsgun down | no reset or enrolment emails (Gatus `commsgun-smtp`); logins unaffected | fix commsgun; if it stays down, switch Authelia to the file notifier by PR and deploy, and relay by hand (§ 9.2) |

headscale, SSH and the tailnet do not depend on Authelia; the break-glass path in `docs/runbooks/recovery.md` is unchanged.

## 9. Edge operations

Run these on the edge as `david_admin` over the tailnet. Identifiers, emails and secrets print to your terminal only:
never paste them into a PR, an issue, a commit or a log (the repo is public).

### 9.1 Authelia's CLI

```sh
C='sudo docker compose -f /opt/edge/compose.yml'
$C exec -T authelia authelia storage user totp delete <user> --config /config/configuration.yml
$C exec -T authelia authelia storage user webauthn delete <user> --all --config /config/configuration.yml
$C exec -T authelia authelia storage bans user list --config /config/configuration.yml
$C exec -T authelia authelia storage bans user revoke <user> --config /config/configuration.yml
# every identifier (username, service, sector_id, identifier); the root filesystem is read-only, so the file goes under /data
$C exec -T authelia sh -c 'rm -f /data/.admin-export.yml; authelia storage user identifiers export --file /data/.admin-export.yml --config /config/configuration.yml >/dev/null; cat /data/.admin-export.yml; rm -f /data/.admin-export.yml'
```

A person's `sub` is their row with `service: openid` and an empty `sector_id`; an empty store prints "no data to export"
instead. With Authelia stopped, use `run --rm --no-deps -T authelia` in place of `exec -T authelia`. Never run
`identifiers add` by hand: the deploy's reconcile is its only writer (§ 9.4). 4.39.28 has no identifier delete, and `add`
refuses a username that already has a row.

### 9.2 The file notifier (fallback)

Since P5 Authelia mails through commsgun. Its template and tasks read the server, login, sender, TLS name and CA only
from the inventory's `sso_smtp`: the address and TLS name are literals that repeat commsgun's link `authelia-smtp` and its
SMTP TLS set (`scripts/check-instance.sh` keeps them equal), the rest are commsgun's own SOPS keys, read from its file
`secrets/tenants/commsgun.sops.yaml` as `tenant_secrets.commsgun.app_key_authelia`, `.senders.authelia.default_sender` and
`.smtp_tls_ca_crt` (written as `authelia/config/certs/authelia-smtp-ca.crt`).

The file notifier is the fallback while commsgun stays down: a PR replaces the `notifier.smtp` block in
`roles/stack/templates/authelia-config.yml.j2` with `filesystem: {filename: /data/notification.txt}`,
then deploy; revert the PR once commsgun is back. With it, Authelia writes reset links and one-time codes to `/data/notification.txt` in its volume. After the person presses the
button, read it and pass on only the link or the code, over a channel you trust:

```sh
sudo cat /var/lib/docker/volumes/edge_authelia-data/_data/notification.txt
```

The backup copies only `db.sqlite3`, never this file.

### 9.3 lldap's `admin`

Sign in at `https://lldap.private.<domain>` as `admin` with the SOPS value `lldap_admin_password`:

```sh
SOPS_AGE_SSH_PRIVATE_KEY_FILE=~/keys/sops_admin sops decrypt --extract '["lldap_admin_password"]' instance/secrets/platform.sops.yaml
```

lldap reads that value only at its first start, and every deploy signs in with it. To change it, change it in lldap's UI
and in SOPS together, then deploy; a mismatch stops the deploy at "Stop on a failed lldap ensure" (`lldap login failed`).
`admin` is not in `sso_people`, so it never logs in at the portal.

### 9.4 What each deploy does to lldap and Authelia

In `roles/stack/tasks/main.yml` order, all before "Start the stack" unless noted:

1. When an existing `authelia` or `lldap` container runs an image other than its pin: run `edge-backup.service`, then stop
   Authelia (both migrate their databases on start; rollback is a restore). Otherwise Authelia keeps serving throughout.
2. Create both containers and their volumes, and give each volume's `_data` to uid 10001 (`0700`).
3. Start lldap. Authelia exits at start until its bind account exists, so it starts only in step 6.
4. `edge-sso-sync ensure` (`scripts/sso_sync.py`): creates each missing group of `sso_groups`, each tenant's group with
   an OIDC client and each role group `<tenant>-<role>` (the model's `role_groups`); creates `sso-sub` as a single,
   hidden, not user-editable `STRING`, and refuses (exit 2) if one exists in any other shape; creates the bind account
   `authelia` (`authelia@ldap.invalid`) if missing, adds it to `lldap_password_manager`, refuses if it is in any
   of those groups, and sets its password from SOPS (`authelia_ldap_bind_password`) with `lldap_set_password`: the
   password in that exec's environment, the admin side as the script's session token, which it then revokes by logging out
   (Docker's exec events record argv, not env). The logout ends every lldap UI session of `admin` open at that moment.
   It also ensures each LDAP tenant's directory account and its access group (§ 9.10), and deletes an account no tenant
   asks for any more.
5. `edge-sso-sync reconcile`: `storage migrate up`, an export, then for each `sso_people` member (usernames case-insensitive):
   a `sub` only in Authelia is copied to lldap (`copied_to_lldap`), one only in lldap is added to Authelia
   (`added_to_authelia`), equal ones are left (`unchanged` counts the `sso_people` members nothing was done for). Two different values, an lldap value that is not a
   version-4 UUID, or one `sub` for two usernames, are `mismatched`: nothing is written for anyone and the deploy stops (§ 9.5).
6. "Start the stack" starts Authelia if it is not running.
7. Authelia restarts when `configuration.yml` differs from the last applied one (portal sessions end, § 8); then the deploy
   checks `/api/health` and the discovery issuer through Caddy on `auth.public.<domain>`.
8. With a tenant that sets `ldap: true`: before step 1, a missing directory key stops the deploy naming the tenants and
   the key; lldap starts in step 3 with LDAPS and that tenant's link, and restarts after step 6 when its LDAPS pair differs
   from the last applied one (§ 9.10).

Beyond the directory accounts (§ 9.10), it never creates, changes or deletes any other user or membership, never deletes a group, attribute or identifier,
and the reconcile ignores users outside `sso_people`. lldap treats group names that differ only in case as one group,
and so does the ensure: a group made by hand as `OK-Admin` counts as `ok-admin`, keeps its name and is not created
again. A role dropped from a manifest leaves its group and its members in
lldap: remove the group in lldap's UI once the app no longer reads it. Its summaries print usernames and counts only.

### 9.5 A failed reconcile (exit 2)

"Sub reconcile summary" lists the usernames under `mismatched`; the deploy stops at "Stop on a failed sub reconcile". Compare
the person's export row (§ 9.1) with their `sso-sub` in lldap's UI. The right value is the one the apps' links hold: that is
Authelia's, which every token carried, unless Authelia's database was replaced and the person logged in before a deploy
reconciled it (then lldap's is). A value that is not a version-4 UUID is always wrong. The reconcile also refuses, writing
nothing, when one `sub` would belong to two usernames (Authelia's storage keeps each identifier unique): one of them holds
it in lldap by mistake, so correct or clear that person's `sso-sub`.

- lldap's is wrong: set their `sso-sub` in lldap's UI to the export's value, or clear it (the next deploy copies
  Authelia's), then deploy.
- Authelia's is wrong: 4.39.28 cannot delete or replace an identifier, so restore Authelia's database from an archive
  older than the wrong row (`docs/runbooks/recovery.md` § Restore Authelia, lldap or commsgun), then deploy.

### 9.6 The bind account

`authelia` is a user the deploy owns (the other ones are the directory accounts, § 9.10). Never add it to `sso_people` or an app group (the ensure refuses to continue) and
never set its password in lldap's UI (each deploy sets it back from SOPS).

### 9.7 Consent

Every client has `consent_mode: explicit` (owner, 2026-11-27): every authorization, web logins included, shows Authelia's
consent page. That is intended, not a misconfiguration.

### 9.8 Rotate the JWKS key

The config renders one RS256 key (`authelia_oidc_jwks_key`). The first RS256 key in `jwks` signs; any later one is only
published, so earlier tokens still verify. Each step is a PR (template, `authelia.env` line, its assert and the tests) and a
deploy, which restarts Authelia:

1. **Add and publish:** a second SOPS key holding a new RSA 2048 PKCS#8 PEM (`openssl genpkey -algorithm RSA -pkeyopt
   rsa_keygen_bits:2048`, as `init_secrets.py` makes it), rendered as the first `jwks` entry, the old key after it.
2. **Wait 1 h** (the access-token lifetime): every token the old key signed has expired.
3. **Retire:** remove the old entry and its SOPS key.

`TODO(verify)` at each app's cutover: an app that caches the JWKS and does not refetch on an unknown `kid` refuses the new
tokens until its cache expires. happybabytracker: settled by its spec (5.5): its key set is refetched once it is 300 s old
and fails closed, so a new key is picked up within 300 s, well inside step 2.

### 9.9 Rotate an OIDC client secret

A planned outage per client: from the deploy that loads the new hash until the app holds the new plain value, that client's
logins fail. In P1 no app holds a secret yet.

1. On a branch, remove both halves: `sops unset instance/secrets/platform.sops.yaml '["authelia_client_secret_<client>"]'` and the same
   for `authelia_client_secret_<client>_pbkdf2`. Run **init-secrets** with `fill_missing` on that branch
   (`docs/runbooks/commsgun.md` § 2, step 3): it creates the pair whole. Merge.
2. Deploy: Authelia restarts with the new hash.
3. Give the app the plain value: xstockstrat copies it into its config service (`ui/oidc.client_secret`, § 6 step 2);
   commsgun reads `authelia_client_secret_commsgun` from the deploy (`OIDC_CLIENT_SECRET` in its `commsgun-ui.env`; the env-file
   change recreates the UI); happybabytracker likewise reads `authelia_client_secret_happybabytracker` from the deploy
   (`OIDC_CLIENT_SECRET` in its `happybabytracker-ui.env`; the env-file change recreates the UI).

### 9.10 Directory accounts (tenants with `ldap: true`)

A tenant whose manifest sets `ldap: true` signs people in by binding to lldap as them, over LDAPS (the tenant kit's
`ldap` source). What it needs from the platform, and what the deploy gives it:

- **Its API on a link.** The registry entry's `edge_links` item `{name, subnet, core_service: lldap, tenant}` is a
  network that only lldap and the tenant's service `api` join; the deploy refuses `ldap: true` without one. Authelia keeps
  its own plain LDAP on the `authelia` network, which no tenant joins.
- **Five values on `api`, and on no other service:** `LDAP_URL=ldaps://lldap:6360`, `LDAP_BASE_DN` (`lldap_base_dn`),
  `LDAP_BIND_DN=uid=svc-<tenant>,ou=people,<base DN>`, `LDAP_BIND_PASSWORD` (SOPS `lldap_bind_password_<tenant>`, with
  `-` as `_`) and `LDAP_CA_FILE=/etc/ssl/ldap-ca.pem`, the CA certificate mounted read-only. A manifest may not set any of
  the five itself.
- **Its account.** `edge-sso-sync ensure` creates `svc-<tenant>` in `lldap_strict_readonly` only, and on every deploy
  sets its password from SOPS and its email to `svc-<tenant>@ldap.invalid`; it creates the tenant's own group if the
  tenant has no OIDC client. A user is the deploy's directory account only when it has that name and is in
  `lldap_strict_readonly` and no other group (only an administrator sets groups; the email is set, never trusted).
- **Names starting with `svc-` belong to the deploy.** A hand-made `svc-` account is never deleted, but one that has
  exactly a tenant's derived name and is in `lldap_strict_readonly` alone is taken over by the deploy (it sets its email
  and password). Name your own service accounts otherwise. The
  account can read every person and every group in the directory, not only this tenant's (accepted, owner,
  2026-12-02), and sees no password. It is not in `sso_people`, so it never logs in at the portal.
- **What the account can change, with its bind password alone** (verified on the pinned image, 2026-12-02): its own
  email and display name (lldap's API on 17170) and its own password (on 17170, or an LDAP password change over 6360 or
  3890). It cannot change any other user, add or remove any group membership (its own included), create or delete a user
  (itself included), or change any attribute over LDAP. So a compromised tenant can break its own directory sign-in by
  changing that password, or hold an email address in its account's email (nobody else can be given it meanwhile); the
  next deploy puts both back. If its tenant is removed meanwhile, that account is left, not deleted (Removal, below).
- **Refusals (exit 2, nothing written).** A user already named `svc-<tenant>` that is in any other group (a person in
  `sso_people`, an account someone added to a group) or in no group (also what a deploy interrupted between creating the
  account and adding it leaves) is never adopted: in lldap's UI delete the leftover, or rename the person, or remove the
  extra membership, then deploy. Another user holding `svc-<tenant>@ldap.invalid` as their email (lldap keeps emails
  unique) is refused naming that user: change their email in lldap's UI. So never add a `svc-` account to a group.
- **Ports (accepted by the owner, 2026-12-02).** On its link the API also reaches lldap's plain LDAP (3890) and its web
  UI and API (17170), with no filtering: lldap listens for LDAP and LDAPS on one address, and Docker networks have no
  per-port rule. The owner accepted the rights listed above (its own email, display name and password; nothing about
  anyone else, no group, no deletion), knowing that every deploy puts its email and password back (decisions.md,
  "Tenants sign in through the directory over verified LDAPS"). Nothing is published.
- **Recovery.** If the tenant's sign-ins answer "unavailable" because its account's password was changed, deploy: the
  ensure sets it back from SOPS. If the API itself is suspect, rotate `lldap_bind_password_<tenant>` (below) and deploy.
  An own account (a `svc-` name in `lldap_strict_readonly` alone) that took another tenant's marker email gets its own
  back first in the same run, and is deleted then if no tenant asks for it any more, so that never stops a deploy.
- **The first LDAP tenant.** Before its first deploy, look in lldap's UI for users whose names start with `svc-` (one
  named `svc-<tenant>` in `lldap_strict_readonly` alone would be taken over; one in any other group stops the deploy).
  After it, read `created_ldap_accounts`, `deleted_ldap_accounts` and `left_ldap_accounts` in "Lldap ensure summary".
- **Rotation.** Change `lldap_bind_password_<tenant>` in SOPS (or `sops unset` it and run **init-secrets**
  `fill_missing`) and deploy: the ensure sets the new password, then the tenant role rewrites the API's env file and
  Compose recreates it. Directory sign-ins answer "unavailable" in between.
- **Removal.** When a tenant drops `ldap: true` or leaves the registry, the next deploy deletes `svc-<tenant>` only if
  it is in `lldap_strict_readonly` alone and still holds its email `svc-<tenant>@ldap.invalid`; every other `svc-` user (a
  person, a hand-made account, a leftover, or an abandoned account whose email was changed) is left alone and listed under
  `left_ldap_accounts` in "Lldap ensure summary". That list can include a removed tenant's account whose email was
  changed (the deploy cannot tell it from a hand-made `svc-` account in `lldap_strict_readonly`): it still reads the
  directory with a password its former tenant knew, so delete it in lldap's UI. Delete any other listed account once
  you know whose it is. Sessions and tokens a person already holds in the tenant last until
  their next sign-in attempt (accepted, owner; the kit's README).
  - Its SOPS key `lldap_bind_password_<tenant>` stays until the owner removes it (`sops unset`); after the last LDAP
    tenant, so do the four `lldap_ldaps_*` keys, the CA key among them.
  - A tenant that drops `ldap: true` but stays keeps its CA file `files/api/ldap-ca.pem` (a public certificate) in its
    directory on the edge.
  - The link's Docker network `edge_<link>` is left behind, as for any removed link (`docker network rm` it by hand).
- **The certificate.** `lldap_ldaps_{ca,server}_{crt,key}` in SOPS: an ECDSA P-256 CA valid 10 years and a server
  certificate valid 3 years for `lldap`, created whole by **init-secrets** `fill_missing` once a tenant sets `ldap: true`
  (the same generator and rules as commsgun's SMTP set, `docs/runbooks/commsgun.md` § 10). The CA key stays in SOPS only,
  for reissuing. LDAPS is on only while a tenant sets `ldap: true`; the deploy writes the pair to
  `/opt/edge/lldap/ldaps/` and restarts lldap when it changes (lldap reads it only at start). Read the expiry dates with
  `sops decrypt --extract '["lldap_ldaps_server_crt"]' instance/secrets/platform.sops.yaml | openssl x509 -noout -enddate` (and
  `…_ca_crt`). No probe alerts on it. To renew: on a branch, `sops unset` the four keys, run **init-secrets**
  `fill_missing` on it, merge and deploy; lldap and each LDAP tenant's API restart on the new files.
