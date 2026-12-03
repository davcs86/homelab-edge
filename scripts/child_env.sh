# shellcheck shell=bash
# Sourced by a shell suite that starts Ansible: `child_env_reexec "$0" "$@"` runs it again, once, under scripts/child_env.py's
# allow-list (plus EDGE_INSTANCE_DIR and ANSIBLE_INVENTORY); the re-run removes $EDGE_CHILD_HOME when it exits.
child_env_reexec() {
  [ -z "${EDGE_CHILD_HOME:-}" ] || return 0
  local home kv=()
  home="$(mktemp -d)"
  mapfile -d '' kv < <(python3 "$(dirname "${BASH_SOURCE[0]}")/child_env.py" "HOME=$home" "EDGE_CHILD_HOME=$home" \
    EDGE_INSTANCE_DIR ANSIBLE_INVENTORY)
  [ "${#kv[@]}" -gt 0 ] || { echo "child_env.py printed no environment" >&2; rm -rf "$home"; exit 1; }
  exec env -i "${kv[@]}" bash "$@"
}
