#!/usr/bin/env bash
# Print the image (tag@digest) pinned in compose.yaml for a service.
#   scripts/image-of.sh homeassistant
set -euo pipefail
cd "$(dirname "$0")/.."
# The .env vars are only needed to render the file, not for the image name.
ESPHOME_DASHBOARD_PASSWORD="${ESPHOME_DASHBOARD_PASSWORD:-x}" \
PORTAINER_TRUSTED_ORIGINS="${PORTAINER_TRUSTED_ORIGINS:-x}" \
  docker compose -f "${COMPOSE_FILE:-compose.yaml}" config --format json \
  | jq -er --arg s "$1" '.services[$s].image'
