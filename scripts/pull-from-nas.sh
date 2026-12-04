#!/usr/bin/env bash
# Copy files that were edited on the NAS (e.g. automations made in the HA UI)
# back into this repo, so they can be reviewed and committed. The deploy
# refuses to run while such edits exist.
#
#   scripts/pull-from-nas.sh && git diff
set -euo pipefail
cd "$(dirname "$0")/.."

NAS="${NAS:-lookatflowersofthemountain@192.168.1.181}"
STACK_DIR=/volume2/docker/eltaller

report="$(ssh "$NAS" "cd $STACK_DIR && for d in homeassistant esphome; do diff -rq -x secrets.yaml .deployed/\$d \$d; done" 2>/dev/null | grep -v '^Only in [he]' || true)"
if [[ -z "$report" ]]; then
  echo "No changes on the NAS."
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
