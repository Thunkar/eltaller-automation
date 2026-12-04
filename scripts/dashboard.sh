#!/usr/bin/env bash
# Sync the main dashboard between HA (UI-edited, stored in .storage) and
# homeassistant/dashboards/home.yaml in git. Needs .secrets/ha-token.
#
#   scripts/dashboard.sh pull   export the live dashboard into the repo
#   scripts/dashboard.sh push   replace the live dashboard with the repo copy
set -euo pipefail
cd "$(dirname "$0")/.."

NAS="${NAS:-lookatflowersofthemountain@192.168.1.181}"
DOCKER=/usr/local/bin/docker
FILE=homeassistant/dashboards/home.yaml

[[ $# -eq 1 && ( $1 == pull || $1 == push ) ]] || { echo "usage: $0 pull|push" >&2; exit 2; }
[[ -f .secrets/ha-token ]] || { echo ".secrets/ha-token missing (see README)" >&2; exit 1; }

# Same as scripts/deploy.sh: hide the NAS's post-quantum ssh warnings.
nas() { ssh -o BatchMode=yes "$NAS" "$@" 2> >(grep -vE 'post-quantum|store now, decrypt later|server may need to be upgraded|openssh.com/pq' >&2); }

nas "$DOCKER exec -i homeassistant sh -c 'cat > /tmp/ha-dashboard.py'" <scripts/ha-dashboard.py
if [[ $1 == pull ]]; then
  tmp="$(mktemp)"
  trap 'rm -f "$tmp"' EXIT
  nas "$DOCKER exec -i homeassistant python3 /tmp/ha-dashboard.py export" <.secrets/ha-token >"$tmp"
  mv "$tmp" "$FILE"
  trap - EXIT
  echo "exported the main dashboard to $FILE"
else
  { cat .secrets/ha-token; echo; cat "$FILE"; } | nas "$DOCKER exec -i homeassistant python3 /tmp/ha-dashboard.py import"
fi
