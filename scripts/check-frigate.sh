#!/usr/bin/env bash
# Validate frigate/config.yml with the Frigate image pinned in compose.yaml.
#
#   scripts/check-frigate.sh          frigate/ from this repo
#   scripts/check-frigate.sh <dir>    an already-staged frigate dir (deploy)
#
# Frigate's --validate-config exits 0 even for an invalid file: it then
# validates its safe-mode fallback instead. So this script reads the report.
# The "read-only, unable to migrate" error in the output is expected.
#
# Needs docker and jq.
set -euo pipefail
cd "$(dirname "$0")/.."

image="$(scripts/image-of.sh frigate)"
dir="$(cd "${1:-frigate}" && pwd)"

echo "==> Frigate config with $image"
# Dummy values for the {FRIGATE_*} placeholders. Without a network, Frigate
# can't probe the camera and keeps its default detect size.
out="$(docker run --rm --network none \
  -e CONFIG_FILE=/config/eltaller/config.yml \
  -e FRIGATE_GARAGE_CAMERA_HOST=192.0.2.1 \
  -e FRIGATE_GARAGE_CAMERA_PASSWORD=dummy \
  -e FRIGATE_LIVING_ROOM_CAMERA_HOST=192.0.2.2 \
  -e FRIGATE_LIVING_ROOM_CAMERA_PASSWORD=dummy \
  -v "$dir:/config/eltaller:ro" -w /opt/frigate \
  --entrypoint python3 "$image" -u -m frigate --validate-config 2>&1)" || {
  echo "$out"
  echo "Frigate config check FAILED to run" >&2
  exit 1
}
if grep -q "Your config file is not valid" <<<"$out"; then
  sed -n '/Config Validation Errors/,/End Config Validation Errors/p' <<<"$out"
  echo "Frigate config is INVALID" >&2
  exit 1
fi
echo "Frigate config OK"
