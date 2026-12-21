#!/usr/bin/env bash
# Compile ESPHome firmware on this machine and upload it, over the air or over serial.
#
#   scripts/flash-esphome.sh <device> [device ...]    (file names without .yaml)
#   scripts/flash-esphome.sh --serial <port> <device> over a serial adapter
#
# Uses the ESPHome image pinned in compose.yaml and the real secrets from
# 1Password (scripts/lib/env.sh). This machine must be on the same LAN as the devices.
# The build cache lives in ~/.cache/eltaller-esphome.
#
# A brand-new ESP32 or ESP8266 has to be flashed over serial once, with
# --serial (e.g. /dev/ttyUSB0). Other chips: see docs/tuya-flashing.md.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

port=OTA
serial=()
if [[ "${1:-}" == --serial ]]; then
  [[ -c "${2:-}" ]] || { echo "not a serial port: ${2:-}" >&2; exit 2; }
  port="$2"
  serial=(--device "$port")
  shift 2
fi
[[ $# -gt 0 ]] || { echo "usage: $0 [--serial <port>] <device> [device ...]" >&2; exit 2; }
image="$(scripts/image-of.sh esphome)"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/eltaller-esphome"
mkdir -p "$cache"

tmp="$(mktemp -d)"
dir="$tmp/esphome"
trap 'docker run --rm -v "$dir:/c" --entrypoint sh "$image" -c "rm -rf /c/* /c/.[!.]*"; rm -rf "$tmp"' EXIT
mkdir "$dir"
cp -r esphome/. "$dir/"
scripts/render.py "$tmp" esphome

failed=()
for d in "$@"; do
  if [[ ! "$d" =~ ^[a-z0-9-]+$ || ! -f "esphome/$d.yaml" ]]; then
    echo "unknown device: $d" >&2
    failed+=("$d")
    continue
  fi
  echo "==> compiling and flashing $d"
  docker run --rm --network host "${serial[@]}" -v "$dir:/config" -v "$cache:/config/.esphome" \
    "$image" run "/config/$d.yaml" --no-logs --device "$port" || failed+=("$d")
done

if [[ ${#failed[@]} -gt 0 ]]; then
  echo "failed: ${failed[*]}" >&2
  exit 1
fi
