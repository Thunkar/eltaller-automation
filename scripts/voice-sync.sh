#!/usr/bin/env bash
# Make the house's voice settings match voice/house.yaml, and test them with
# voice/tests.yaml. See scripts/voice-sync.py.
#
#   scripts/voice-sync.sh              show the differences, change nothing
#   scripts/voice-sync.sh --apply      make the live settings match the file, then test
#   scripts/voice-sync.sh --pull       write the live settings into the file
#   scripts/voice-sync.sh --test       run the tests only
#   scripts/voice-sync.sh --deploy     what scripts/deploy.sh runs
#
# Uses HA_TOKEN, MUSIC_ASSISTANT_HA_TOKEN and, to change a Music Assistant
# player, MUSIC_ASSISTANT_USERNAME and MUSIC_ASSISTANT_PASSWORD
# (scripts/lib/env.sh). Needs uv, which installs the script's packages.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export NAS_HOST NAS_SSH_USER NAS_DOCKER_DIR HA_TOKEN MUSIC_ASSISTANT_HA_TOKEN
export MUSIC_ASSISTANT_USERNAME MUSIC_ASSISTANT_PASSWORD
exec uv run --quiet --script scripts/voice-sync.py "$@"
