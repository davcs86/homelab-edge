#!/usr/bin/env bash
# export-platform.sh on a throwaway git repository: the instance and the home side stay behind, an owner string in what
# is copied stops the export, and a non-empty target or a missing owner file is refused.
# shellcheck disable=SC2015,SC2001
set -u
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
fails=0
ok() { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fails=$((fails + 1)); }
src="$tmp/src"; mkdir -p "$src/instance" "$src/roles/db_host" "$src/roles/stack" "$src/tools" "$src/docs" "$src/scripts" "$src/scripts/export" "$src/.github/workflows"
echo a > "$src/instance/x"; echo a > "$src/roles/db_host/x"; echo a > "$src/roles/stack/x"; echo a > "$src/tools/x"
echo a > "$src/scripts/s.sh"; echo platform-ci > "$src/scripts/export/platform-ci.yml"; echo release > "$src/scripts/export/release.yml"
echo owner-ci > "$src/.github/workflows/ci.yml"; echo home > "$src/.github/workflows/home-app-host.yml"; echo reusable > "$src/.github/workflows/platform-deploy.yml"
printf 'planted-domain\\.example\n' > "$src/instance/owner-strings.txt"
git -C "$src" init -q && git -C "$src" add -A && git -C "$src" -c user.name=t -c user.email=t@t commit -qm x

out="$(PLATFORM_INSTANCE_DIR=instance EDGE_EXPORT_SOURCE="$src" "$here/export-platform.sh" "$tmp/out" 2>&1)"; rc=$?
[ "$rc" -eq 0 ] && ok "a clean tree exports" || { bad "a clean tree exports ($rc)"; echo "$out" | sed 's/^/  /'; }
[ -f "$tmp/out/roles/stack/x" ] && [ -f "$tmp/out/scripts/s.sh" ] && ok "platform files are copied" || bad "platform files are copied"
[ "$(cat "$tmp/out/.github/workflows/ci.yml")" = platform-ci ] && [ "$(cat "$tmp/out/.github/workflows/release.yml")" = release ] && ok "the platform's CI and release replace the owner's" || bad "the platform's CI and release replace the owner's"
[ -f "$tmp/out/.github/workflows/platform-deploy.yml" ] && ok "a reusable workflow is copied" || bad "a reusable workflow is copied"
for p in .github/workflows/home-app-host.yml scripts/export instance roles/db_host tools; do [ ! -e "$tmp/out/$p" ] && ok "$p stays behind" || bad "$p stays behind"; done

echo "see planted-domain.example" > "$src/docs/n.md"; git -C "$src" add -A && git -C "$src" -c user.name=t -c user.email=t@t commit -qm y
out="$(PLATFORM_INSTANCE_DIR=instance EDGE_EXPORT_SOURCE="$src" "$here/export-platform.sh" "$tmp/out2" 2>&1)"; rc=$?
[ "$rc" -eq 1 ] && grep -q "FOUND owner-string: docs/n.md" <<<"$out" && ok "an owner string in a copied file stops the export" || bad "owner string stops export ($rc)"
PLATFORM_INSTANCE_DIR=instance EDGE_EXPORT_SOURCE="$src" "$here/export-platform.sh" "$tmp/out" >/dev/null 2>&1; [ $? -eq 2 ] && ok "a non-empty target is refused" || bad "a non-empty target is refused"
rm "$src/instance/owner-strings.txt"
PLATFORM_INSTANCE_DIR=instance EDGE_EXPORT_SOURCE="$src" "$here/export-platform.sh" "$tmp/out3" >/dev/null 2>&1; [ $? -eq 2 ] && ok "no owner file is refused" || bad "no owner file is refused"
[ "$fails" -eq 0 ] || { echo "export-platform-test: $fails failed"; exit 1; }
echo "export-platform-test: all passed"
