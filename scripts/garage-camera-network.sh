#!/usr/bin/env bash
# Show the garage camera's network settings over ONVIF, or move it to DHCP.
#
#   scripts/garage-camera-network.sh           show the settings, change nothing
#   scripts/garage-camera-network.sh --dhcp    use DHCP
#
# See scripts/garage-camera-network.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export GARAGE_CAMERA_HOST CAMERA_GATEWAY_HOST GARAGE_CAMERA_PASSWORD
exec python3 scripts/garage-camera-network.py "$@"
