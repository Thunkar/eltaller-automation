#!/usr/bin/env bash
# Look for newer versions of everything pinned in this repo, with Renovate
# (.github/renovate.json5). It works on a copy and changes nothing.
#
#   scripts/updates-lookup.sh <report file>
#
# Needs docker. GITHUB_COM_TOKEN, if set, reads releases on GitHub. Without
# it, GitHub refuses those lookups, and the report lists them as problems.
set -euo pipefail
cd "$(dirname "$0")/.."

out="$(realpath -m "$1")"
image="$(sed -nE 's/^ *RENOVATE_IMAGE: *//p' .github/workflows/updates.yaml)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/repo" "$work/out"
git ls-files -co --exclude-standard | while read -r f; do [[ -e "$f" ]] && echo "$f"; done |
  tar -cT - | tar -x -C "$work/repo"
# Renovate runs as its own user.
chmod -R a+rX "$work"
chmod 777 "$work/out"

docker run --rm -v "$work/repo:/repo:ro" -v "$work/out:/out" -w /repo \
  -e GITHUB_COM_TOKEN -e LOG_LEVEL=warn \
  -e RENOVATE_PLATFORM=local -e RENOVATE_DRY_RUN=lookup \
  -e RENOVATE_REPORT_TYPE=file -e RENOVATE_REPORT_PATH=/out/report.json \
  "$image"
cp "$work/out/report.json" "$out"
