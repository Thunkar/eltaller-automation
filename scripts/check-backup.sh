#!/usr/bin/env bash
# Validate the backup profiles with the resticprofile image pinned in
# compose.yaml, and print the restic commands they produce.
#
#   scripts/check-backup.sh          backup/ from this repo
#   scripts/check-backup.sh <dir>    an already-staged backup dir (deploy)
#
# resticprofile ignores keys it doesn't know (a typo such as keep-dialy is
# simply dropped), so read the printed commands after changing a profile.
#
# Needs docker and jq.
set -euo pipefail
cd "$(dirname "$0")/.."

image="$(scripts/image-of.sh backup)"
dir="$(cd "${1:-backup}" && pwd)"

echo "==> resticprofile with $image"
rp() { docker run --rm -v "$dir:/resticprofile:ro" "$image" "$@"; }
if ! out="$({ rp show && rp --dry-run backup && rp --dry-run check; } 2>&1)"; then
  echo "$out"
  echo "Backup profiles are INVALID" >&2
  exit 1
fi
grep 'dry-run:' <<<"$out" | sed 's/.*dry-run: /  /'
echo "Backup profiles OK"
