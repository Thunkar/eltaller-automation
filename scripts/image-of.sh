#!/usr/bin/env bash
# Print the image (tag@digest) pinned in compose.yaml for a service.
#   scripts/image-of.sh homeassistant
# It reads the line itself: the NAS's Compose can't read the file without a
# value for every variable.
set -euo pipefail
cd "$(dirname "$0")/.."
sed -n "/^  $1:\$/,/^  [a-z]/s/^    image: *//p" compose.yaml | grep .
