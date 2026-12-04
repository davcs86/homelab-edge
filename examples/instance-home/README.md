# The example instance with home peers

`examples/instance` plus the home-facing features switched on: the `database` and `apps` host groups, the home tags in the
policy, the app sites, OIDC clients and SSO groups, `edge_monitors` (probes and heartbeats), `backup_remote_enabled` and
`pgbackrest_repo_enabled`. The platform's tests with a home-bound subject run here as the `platform-home-on` job; everything
else runs on `../instance` and is skipped here nowhere.

Every value is invented, as there. `secrets/` is encrypted to the test key committed once, at
`../instance/secrets/test-age-key.txt` (`../instance/secrets/TEST-KEY.md`); this directory holds no private key. Regenerate
its secrets with `scripts/example-secrets.py --home`. Keep its inventory in step with `../instance`: the only
differences are the home entries.
