#!/usr/bin/env bash
# Plants one finding of each class in a temp tree; the scan must fail on each, name the file and class, and print no match.
# shellcheck disable=SC2015,SC2001
set -u
here="$(cd "$(dirname "$0")" && pwd)"
scan="$here/history-scan.sh"
fails=0
check() { # name expected-rc tree [owner-file]
  local out rc
  out="$("$scan" "$3" ${4:+"$4"} 2>&1)"; rc=$?
  if [ "$rc" -ne "$2" ]; then echo "FAIL: $1 (rc $rc, want $2)"; echo "$out" | sed 's/^/  /'; fails=$((fails + 1)); return; fi
  if [ "$2" -ne 0 ] && ! grep -q -F "$5" <<<"$out"; then echo "FAIL: $1 (output lacks '$5')"; fails=$((fails + 1)); return; fi
  if grep -q -E 'planted-domain|AAAAC3NzaC1lZDI1NTE5AAAAIPLANTED|ENC\[AES256_GCM,data|ghp_aZ3k' <<<"$out"; then echo "FAIL: $1 printed a match"; fails=$((fails + 1)); return; fi
  echo "PASS: $1"
}
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
mk() { rm -rf "$tmp/t"; mkdir -p "$tmp/t/examples/instance/secrets" "$tmp/t/docs"; echo "nothing here" > "$tmp/t/docs/a.md"; }
ssh="ssh-ed25519 A""AAAC3NzaC1lZDI1NTE5AAAAIPLANTED"; enc="EN""C[AES256_GCM,data:xx,iv:yy]"  # split: this file must not match its own scan
printf 'planted-domain.example\n# a comment\n\n' > "$tmp/owner.txt"

mk; check "a clean tree passes" 0 "$tmp/t" "$tmp/owner.txt"
mk; echo "host: planted-domain.example" > "$tmp/t/docs/b.md"; check "an owner string fails" 1 "$tmp/t" "$tmp/owner.txt" "docs/b.md"
mk; echo "host: PLANTED-DOMAIN.example" > "$tmp/t/docs/b.md"; check "an owner string fails in any case" 1 "$tmp/t" "$tmp/owner.txt" "docs/b.md"
mk; echo "host: planted-domain.example" > "$tmp/t/docs/b.md"; check "without the owner file only shapes are checked" 0 "$tmp/t"
mk; echo "k: $ssh" > "$tmp/t/docs/b.md"; check "an SSH public key fails" 1 "$tmp/t" "" "ssh-public-key"
mk; echo "r: age1$(printf 'q%.0s' $(seq 58))" > "$tmp/t/docs/b.md"; check "an age recipient fails" 1 "$tmp/t" "" "age-recipient"
mk; echo "v: $enc" > "$tmp/t/docs/b.md"; check "SOPS ciphertext fails" 1 "$tmp/t" "" "sops-ciphertext"
mk; echo "v: $enc" > "$tmp/t/examples/instance/secrets/edge.sops.yaml"
check "the example's secrets directory is exempt" 0 "$tmp/t" "$tmp/owner.txt"
mk; echo "planted-domain.example" > "$tmp/t/examples/instance/secrets/README.md"; check "a value in the exempt directory is not scanned" 0 "$tmp/t" "$tmp/owner.txt"
mk; mkdir -p "$tmp/t/.git"; echo "planted-domain.example" > "$tmp/t/.git/x"; check "the .git directory is not scanned" 0 "$tmp/t" "$tmp/owner.txt"
mk; mkdir -p "$tmp/t/examples/instance/inventory"; echo "k: $ssh" > "$tmp/t/examples/instance/inventory/x.yml"
check "a throwaway key in the example instance is exempt" 0 "$tmp/t"
mk; mkdir -p "$tmp/t/examples/instance/inventory"; echo "v: $enc" > "$tmp/t/examples/instance/inventory/x.yml"
check "ciphertext in the example instance outside secrets/ is not exempt" 1 "$tmp/t" "" "sops-ciphertext"
mk; mkdir -p "$tmp/t/examples/instance/inventory"; echo "planted-domain.example" > "$tmp/t/examples/instance/inventory/x.yml"
check "an owner string in the example instance is not exempt" 1 "$tmp/t" "$tmp/owner.txt" "owner-string"
mk; mkdir -p "$tmp/t/examples/instance-home/secrets"; echo "v: $enc" > "$tmp/t/examples/instance-home/secrets/edge.sops.yaml"
check "the home example's secrets directory is exempt" 0 "$tmp/t" "$tmp/owner.txt"
mk; mkdir -p "$tmp/t/examples/instance-home/inventory"; echo "k: $ssh" > "$tmp/t/examples/instance-home/inventory/x.yml"
check "a throwaway key in the home example is exempt" 0 "$tmp/t"
mk; mkdir -p "$tmp/t/examples/instance-home/inventory"; echo "planted-domain.example" > "$tmp/t/examples/instance-home/inventory/x.yml"
check "an owner string in the home example is not exempt" 1 "$tmp/t" "$tmp/owner.txt" "owner-string"
mk; mkdir -p "$tmp/t/examples/instance-other/inventory"; echo "k: $ssh" > "$tmp/t/examples/instance-other/inventory/x.yml"
check "a throwaway key in any other examples directory is not exempt" 1 "$tmp/t" "" "ssh-public-key"
mk; echo "token: ghp_$(printf 'aZ3kQ9xLm2Rt7vB5nC8wD1eF4gH6jK0pSyUq' | cut -c1-36)" > "$tmp/t/docs/b.md"; check "a credential gitleaks knows fails" 1 "$tmp/t" "" "gitleaks"
mk; "$scan" 2>/dev/null; rc=$?; [ "$rc" -eq 2 ] && echo "PASS: no tree is a usage error" || { echo "FAIL: no tree gave rc $rc"; fails=$((fails + 1)); }
mk; "$scan" "$tmp/t" "$tmp/missing.txt" >/dev/null 2>&1; rc=$?; [ "$rc" -eq 2 ] && echo "PASS: a named owner file that is missing is an error" || { echo "FAIL: missing owner file gave rc $rc"; fails=$((fails + 1)); }
[ "$fails" -eq 0 ] || { echo "history-scan-test: $fails failed"; exit 1; }
echo "history-scan-test: all passed"
