#!/usr/bin/env bash
# Show or set the garage camera's network settings over ONVIF: a static
# GARAGE_CAMERA_HOST, with camera-cloud (CAMERA_GATEWAY_HOST) as its gateway.
#
#   scripts/garage-camera-network.sh            show the settings, change nothing
#   scripts/garage-camera-network.sh --apply    set them
#   scripts/garage-camera-network.sh --online   DHCP again, for the IMOU app
#
# Run it after a reset of the camera. See scripts/garage-camera-network.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export GARAGE_CAMERA_HOST CAMERA_GATEWAY_HOST GARAGE_CAMERA_PASSWORD
exec python3 scripts/garage-camera-network.py "$@"
