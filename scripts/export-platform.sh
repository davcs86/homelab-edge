#!/usr/bin/env bash
# export-platform.sh <empty target dir> [owner-strings-file]: copies the platform's tracked files, without the instance
# and the home side, then runs history-scan.sh over the copy; the owner file defaults to the instance's owner-strings.txt.
set -eu
# shellcheck disable=SC2015
[ $# -ge 1 ] && [ $# -le 2 ] || { echo "usage: export-platform.sh <target dir> [owner-strings-file]" >&2; exit 2; }
here="$(cd "$(dirname "$0")" && pwd)"
source_root="${EDGE_EXPORT_SOURCE:-$(cd "$here/.." && pwd)}"
target="$1"
instance_dir="${PLATFORM_INSTANCE_DIR:-instance}"
case "$instance_dir" in /*) ;; *) instance_dir="$source_root/$instance_dir" ;; esac
owners="${2:-$instance_dir/owner-strings.txt}"
[ -f "$owners" ] || { echo "export-platform: no owner strings at $owners; the scan must not run without them" >&2; exit 2; }
if [ -e "$target" ] && [ -n "$(ls -A "$target")" ]; then echo "export-platform: $target is not empty" >&2; exit 2; fi
mkdir -p "$target"

# What stays behind: the owner's instance, and the home side until stage 6 (README of the platform names them).
excluded=(
  instance
  roles/db_host roles/app_host playbooks/db.yml playbooks/app.yml tools templates/app-deploy
  .github/workflows/db-host.yml .github/workflows/app-host.yml
  scripts/app-deploy-template-test.py scripts/app-deploy-test.sh
  scripts/callers-test.py scripts/workflow-equivalence-test.py scripts/owner-instance-test.py
  examples/instance-home 'examples/*/secrets/h*.sops.yaml' scripts/caddy-routing-test.sh
  .github/workflows/deploy.yml .github/workflows/verify.yml .github/workflows/init-secrets.yml
  .github/workflows/node-admin.yml .github/workflows/bump-tenants.yml .github/workflows/check-instance.yml
  scripts/export scripts/platform-ci-test.py scripts/export-platform.sh scripts/export-platform-test.sh
  docs/runbooks/db-host.md docs/runbooks/home-side.md docs/runbooks/deploy-compose-app.md docs/runbooks/proxmox-setup.md
)
pathspec=(.)
for p in "${excluded[@]}"; do pathspec+=(":(exclude)$p"); done
git -C "$source_root" ls-files -z -- "${pathspec[@]}" | (cd "$source_root" && xargs -0 -I{} cp --parents {} "$target")
# The platform's own workflow set: its CI and its release (the owner's callers stay with the owner).
mkdir -p "$target/.github/workflows"
cp "$source_root/scripts/export/platform-ci.yml" "$target/.github/workflows/ci.yml"
cp "$source_root/scripts/export/release.yml" "$target/.github/workflows/release.yml"
echo "export-platform: $(find "$target" -type f | wc -l) files copied to $target"
"$here/history-scan.sh" "$target" "$owners"
