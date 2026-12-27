#!/usr/bin/env bash
# Print the last commit that changed what the NAS runs, and its time. The
# Updates page compares the one on main with the one deployed (docs/updates.md).
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/lib/deployed.sh
git log -1 --format='%h %ct' --abbrev=10 -- "${DEPLOYED[@]}" config
