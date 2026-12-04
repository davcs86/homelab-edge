#!/usr/bin/env bash
# history-scan.sh <tree> [owner-strings-file]: fails on an owner pattern (one extended regular expression a line, any case), an SSH public key, an age recipient or SOPS
# ciphertext anywhere in <tree> outside examples/instance*/secrets/ (the examples' throwaway SSH and age public keys are
# exempt too, under examples/instance/ and examples/instance-home/ only), and gitleaks (pinned in versions.yml, scripts/install-gitleaks.sh; must be on
# PATH) fails on any credential its rules know. Prints file, line and class, never the match.
set -u
# shellcheck disable=SC2015
[ $# -ge 1 ] && [ $# -le 2 ] || { echo "usage: history-scan.sh <tree> [owner-strings-file]" >&2; exit 2; }
tree="$1"; owners="${2:-}"
[ -d "$tree" ] || { echo "history-scan: $tree is not a directory" >&2; exit 2; }
if [ -n "$owners" ] && [ ! -f "$owners" ]; then echo "history-scan: $owners is not a file" >&2; exit 2; fi

declare -A shapes=(
  [ssh-public-key]='ssh-(ed25519|rsa) AAAA|ecdsa-sha2-nistp[0-9]+ AAAA'
  [age-recipient]='age1[a-z0-9]{50,}'
  [sops-ciphertext]='ENC\[AES256_GCM'
)
found=0
cfg="$(cd "$(dirname "$0")" && pwd)/gitleaks.toml"; tree="$(cd "$tree" && pwd)"
cd "$tree" || exit 2
files() { find . -type f -not -path './.git/*' -not -path './examples/instance/secrets/*' -not -path './examples/instance-home/secrets/*' -print0; }
# The example instance carries throwaway public keys with no private half; ciphertext has no such exemption.
exempt() { [ "$1" != sops-ciphertext ] && [[ "$2" == ./examples/instance/* || "$2" == ./examples/instance-home/* ]]; }

for class in "${!shapes[@]}"; do
  while IFS= read -r -d '' f; do
    exempt "$class" "$f" && continue
    if grep -I -n -E -q -e "${shapes[$class]}" -- "$f" 2>/dev/null; then
      while IFS=: read -r n _; do echo "FOUND $class: ${f#./}:$n"; done < <(grep -I -n -E -e "${shapes[$class]}" -- "$f")
      found=1
    fi
  done < <(files)
done

if [ -n "$owners" ]; then
  patterns="$(grep -v -E '^[[:space:]]*(#|$)' "$owners")"
  if [ -n "$patterns" ]; then
    while IFS= read -r -d '' f; do
      if grep -I -n -i -E -q -f <(printf '%s\n' "$patterns") -- "$f" 2>/dev/null; then
        while IFS=: read -r n _; do echo "FOUND owner-string: ${f#./}:$n"; done < <(grep -I -n -i -E -f <(printf '%s\n' "$patterns") -- "$f")
        found=1
      fi
    done < <(files)
  fi
fi

command -v gitleaks >/dev/null || { echo "history-scan: gitleaks is not on PATH (scripts/install-gitleaks.sh <dir>)" >&2; exit 2; }
if ! gitleaks dir --no-banner --redact --no-color --exit-code 1 -c "$cfg" -- "$tree" >&2; then
  echo "FOUND gitleaks: see the rule and file above"; found=1
fi

if [ "$found" -ne 0 ]; then echo "history-scan: findings above; nothing was printed of the matches"; exit 1; fi
echo "history-scan: nothing found in $(basename "$tree")"
