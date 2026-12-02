# Home-side repo (platform split, stage 6)

Status: short design for owner approval; planning only. Date: 2026-12-02.

Builds on `2026-12-02-platform-and-config-repos-design.md` (stage 4), which leaves the home side in `homelab-edge` as
two reusable workflows called from the private config repo.

## 1. Intent

Finish the split: the home-side code (DB host, app VMs, Proxmox tooling, the app-deploy template) moves to the public
`davcs86/homelab-node-home` with clean history, `homelab-edge` is archived, and the config template gains an optional
home section so a new person can configure a home side too.

## 2. Decisions the owner made

- The home side is its own repo, as stage 6, named `davcs86/homelab-node-home`, public, MIT.
- The config template covers home node configuration, as an optional section.
- Repositories stay under `davcs86`.

## 3. Goals, non-goals, anti-goals

Goals: the home repo holds no owner value in tree or history; its CI passes with no secret on an example; nothing
changes on the DB host, the app VMs or the Proxmox node; `homelab-edge` ends archived and read-only.

Non-goals: any change to what the home side runs; the home-VM tenant kind (kit, stage 5 phase 2); moving xstockstrat.
The home-VM tenant kind, when built, uses `home-tenant.yml` and a `home_tenants` registry, mirroring the edge's
`edge-tenant.yml` and `edge_tenants` (owner's decision); this repo's layout must leave room for them.

Anti-goals: copies of platform code in the home repo; a second private config repo.

## 4. Approach

One sensible way, the one stage 4 already set up: the same export-and-scan used for the platform, and the same thin
callers. The alternatives were ruled out earlier: keeping the code in `homelab-edge` keeps the owner's history
public, and folding it into the platform repo would force every edge-only user to carry home-side code.

## 5. Design

- **What moves:** `roles/db_host`, `roles/app_host`, `playbooks/db.yml`, `playbooks/app.yml`, `tools/pve-setup.py`
  with its tests and requirements, `templates/app-deploy/`, the home-only pins file, the two reusable workflows, the
  home tests, and the runbooks `db-host`, `home-side`, `deploy-compose-app`, `proxmox-setup`.
- **Shared code is not copied.** The home workflows keep checking out the platform at a pinned commit for the shared
  roles (`tailnet_host`, `docker`), the setup action, the runner's tailnet script and the sops and tailscale pins.
- **One private config repo.** The home side keeps reading the owner's instance: `home.sops.yaml`, the `database` and
  `apps` inventory groups, `db_workloads`, the policy. The config repo's two home callers are repointed from
  `davcs86/homelab-edge` to `davcs86/homelab-node-home` at a pinned commit, moved by Dependabot like the platform pin.
- **Example and CI.** The home repo ships `examples/instance-home/`: the home fragment of an instance on
  `example.com`. Its CI overlays that fragment on the platform's `examples/instance/` and runs the home tests with no
  secret.
- **Config template.** Its refresh job also pulls `examples/instance-home/` from the newest home release into an
  optional section, with every home value commented as "leave empty for an edge-only instance". The platform's
  `check-instance` validates the home section only when present, using a schema the home repo publishes.
- **Clean history.** One initial commit from the export, gated by the same history scan, with the owner's patterns
  applied once at creation.
- **Archive.** After the home callers run green from the new repo, `homelab-edge` gets a final README pointing at the
  four repos and is archived.

## 6. Pass conditions

1. The history scan finds nothing in `homelab-node-home`.
2. Its CI is green with no secret.
3. From the private config repo, `db-host` and `app-host` in their verify modes are green against the new repo, and a
   converge run reports no change on either host.
4. A throwaway instance from the config template passes `check-instance` both with the home section empty and filled
   with the example values.
5. `homelab-edge` is archived, and no workflow anywhere references it.

## 7. Left to the builder

The exact include list of the export; how the template marks its optional home section; whether the home repo needs
its own release tags or follows commits (Dependabot's behaviour, confirmed in stage 4, decides).
