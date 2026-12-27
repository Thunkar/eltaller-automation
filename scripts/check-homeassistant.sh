#!/usr/bin/env bash
# Validate the Home Assistant config with HA's own checker, using the exact
# image pinned in compose.yaml (so a Dependabot bump is tested against it).
#
#   scripts/check-homeassistant.sh            config from homeassistant/, dummy secrets
#                                             (config/secrets.dummy.env)
#   scripts/check-homeassistant.sh <dir>      an already-rendered config dir (deploy)
#
# Needs docker, jq and python3.
set -euo pipefail
# Dummy secrets unless a caller (the deploy) already loaded the real ones.
export ELTALLER_SECRETS="${ELTALLER_SECRETS:-dummy}"
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

image="$(scripts/image-of.sh homeassistant)"

if [[ $# -ge 1 ]]; then
  cfg="$1"
else
  tmp="$(mktemp -d)"
  cfg="$tmp/homeassistant"
  # The container writes root-owned files (.storage, deps); remove them from inside it.
  trap 'docker run --rm -v "$cfg:/config" --entrypoint sh "$image" -c "rm -rf /config/* /config/.[!.]*"; rm -rf "$tmp"' EXIT
  mkdir "$cfg"
  cp -r homeassistant/. "$cfg/"
  scripts/render.py "$tmp" homeassistant
fi

# automations.yaml is not in git (the NAS owns it): check against an empty one.
[[ -e "$cfg/automations.yaml" ]] || echo "[]" >"$cfg/automations.yaml"

echo "==> check_config with $image"
out="$(docker run --rm -v "$cfg:/config" --entrypoint python "$image" \
  -m homeassistant --script check_config --config /config 2>&1)" && rc=0 || rc=$?
echo "$out"
# check_config exits non-zero only for some errors. Invalid automations and
# scripts are just logged ("ERROR:... could not be validated and has been
# disabled") with exit code 0, so fail on any logged error too. A component
# that fails to load is only a warning ("Component error: ...").
if [[ $rc -ne 0 ]] || grep -qE "^(ERROR|CRITICAL):|Invalid config|Failed config|Component error:" <<<"$out"; then
  echo "Home Assistant config is INVALID" >&2
  exit 1
fi
echo "Home Assistant config OK"
