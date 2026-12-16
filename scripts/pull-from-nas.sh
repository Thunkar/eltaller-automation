#!/usr/bin/env bash
# Copy files that were edited on the NAS (e.g. scripts made in the HA UI, or
# zones drawn in Frigate's UI)
# back into this repo, so they can be reviewed and committed. The deploy
# refuses to run while such edits exist.
#
# Also exports the main dashboard, which is edited in the UI and lives in
# HA's .storage (see scripts/dashboard.sh).
#
#   scripts/pull-from-nas.sh && git diff
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

NAS="$NAS_SSH_USER@$NAS_HOST"
STACK_DIR="$NAS_STACK_DIR"

scripts/dashboard.sh pull

report="$(ssh "$NAS" "cd $STACK_DIR && for d in homeassistant esphome frigate; do diff -rq -x secrets.yaml .deployed/\$d \$d; done" 2>/dev/null | grep -vE '^Only in (homeassistant|esphome|frigate)' || true)"
if [[ -z "$report" ]]; then
  echo "No file changes on the NAS. Check 'git diff' for dashboard changes."
  exit 0
fi

while read -r line; do
  if [[ "$line" =~ ^Files\ \.deployed/(.+)\ and\ (.+)\ differ$ ]]; then
    f="${BASH_REMATCH[2]}"
    echo "pulling $f"
    ssh -n "$NAS" "cat $STACK_DIR/$f" >"$f"
  elif [[ "$line" =~ ^Only\ in\ \.deployed/(.*):\ (.+)$ ]]; then
    echo "deleted on the NAS: ${BASH_REMATCH[1]}/${BASH_REMATCH[2]} (delete it here too if intended)"
  else
    echo "$line"
  fi
done <<<"$report"
echo "Review with 'git diff', then commit and push."
