#!/usr/bin/env bash
# Print the image (tag@digest) pinned in compose.yaml for a service.
#   scripts/image-of.sh homeassistant
set -euo pipefail
cd "$(dirname "$0")/.."
# No interpolation: the image names use no variables, so none need a value.
docker compose -f "${COMPOSE_FILE:-compose.yaml}" config --no-interpolate --format json \
  | jq -er --arg s "$1" '.services[$s].image'
