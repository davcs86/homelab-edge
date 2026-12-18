# homelab edge (archived)

This repository is archived and read-only. It was the first home of a self-hosted headscale control plane and public
entry point for a homelab behind CGNAT. Its code moved, and nothing is deployed from here any more: its workflows are
removed.

Where the work lives now:

- **`<github-owner>/homelab-platform`**: the platform (the edge node, tenants, SSO, monitoring) and its reusable
  workflows. Platform changes go there.
- **`<github-owner>/homelab-proxmox`**: the home side (Proxmox hosts, their guests, the database and app hosts) and
  its reusable workflows.
- **`<github-owner>/homelab-platform-config`**: the template for an instance's configuration. An instance (its
  inventory, SOPS secrets, node files and the workflows that call the two repositories above) lives in a repository
  made from it; the owner's own is private.

What stays here is history: the code, `docs/` and `instance/docs/` as they were at the last commit before the archive.
The earlier README, with the architecture diagram and the rebuild steps, is in this file's git history.
