# The example instance

A complete instance on `example.com` that the platform's tests run against (`EDGE_INSTANCE_DIR=examples/instance`). Every
name, address, key and secret here is invented: addresses are documentation ranges, the SSH keys are throwaway public halves
whose private halves were never kept, and `secrets/` is encrypted to a committed test key that protects only fake values
(`secrets/TEST-KEY.md`). Its tenants are the platform's fixture tenants: `ok`, `ok-mcp` and `ok-files`.

Validate any instance, this one included, with `scripts/check-instance.sh <instance dir>`.

## Entries Task 4 removes

Until the home-facing features become switches (stage 3, Task 4), today's code renders them unconditionally, so this
example carries invented home peers for them. Task 4 turns them off here and moves them to a vars file for the
`platform-home-on` job:

- `inventory/hosts.yml`: the `database` group (`db`) and the `apps` group (`app`, `app-staging`); their `known_hosts` lines;
  `inventory/group_vars/apps/main.yml`.
- `inventory/group_vars/all/main.yml`: `app_tailnet_host`, `staging_tailnet_host`, `staging_public_hostname`,
  `public_app_hostname`, `pve_tailnet_host`, the backup host (`backup_tailnet_*`, `backup_host_known_hosts`,
  `backup_remote_*`), `edge_sites`, `edge_monitors` (now `[]`; the probes and heartbeats are in `home-on.yml`), the app OIDC clients and SSO groups (`app`, `app-staging`), `db_*` and `pgbackrest_*`.
- `policy/policy.hujson`: the tags `tag:app`, `tag:app-staging`, `tag:db`, `tag:backup`, `tag:pve` with their grants and tests.
- `secrets/edge.sops.yaml`: the keys only those features read (`db_*`, `pgbackrest_*`, `app_gate_*`, the app clients'
  `authelia_client_secret_app*`, `gatus_heartbeat_pve_token`, `gatus_heartbeat_db_token`).
