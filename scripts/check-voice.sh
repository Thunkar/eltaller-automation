#!/usr/bin/env bash
# Run voice/tests.yaml against voice/house.yaml, without the house: in the
# Voice Incubator image pinned in compose.yaml, with our patches to it.
#
#   scripts/check-voice.sh
#
# scripts/check-voice.py says what it covers. Needs docker and the internet.
set -euo pipefail
cd "$(dirname "$0")/.."

image="$(scripts/image-of.sh voice-incubator)"
echo "==> voice tests with $image"
docker run --rm -v "$PWD:/repo:ro" -v "$PWD/voice:/eltaller:ro" --entrypoint python3 "$image" /repo/scripts/check-voice.py
