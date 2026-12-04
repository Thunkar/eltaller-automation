#!/usr/bin/env bash
# Compile ESPHome firmware on this machine and upload it over the air.
#
#   scripts/flash-esphome.sh <device> [device ...]    (file names without .yaml)
#
# Uses the ESPHome image pinned in compose.yaml and the real secrets from
# .secrets/esphome.yaml. This machine must be on the same LAN as the devices.
# The build cache lives in ~/.cache/eltaller-esphome.
#
# A brand-new device has to be flashed over USB once (e.g. compile here with
# `docker run … compile`, then flash the .bin with web.esphome.io).
set -euo pipefail
cd "$(dirname "$0")/.."

[[ $# -gt 0 ]] || { echo "usage: $0 <device> [device ...]" >&2; exit 2; }
image="$(scripts/image-of.sh esphome)"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/eltaller-esphome"
mkdir -p "$cache"

dir="$(mktemp -d)"
trap 'docker run --rm -v "$dir:/c" --entrypoint sh "$image" -c "rm -rf /c/* /c/.[!.]*"; rm -rf "$dir"' EXIT
cp -r esphome/. "$dir/"
rm -f "$dir/secrets.example.yaml"
install -m 600 .secrets/esphome.yaml "$dir/secrets.yaml"

failed=()
for d in "$@"; do
  if [[ ! "$d" =~ ^[a-z0-9-]+$ || ! -f "esphome/$d.yaml" ]]; then
    echo "unknown device: $d" >&2
    failed+=("$d")
    continue
  fi
  echo "==> compiling and flashing $d"
  docker run --rm --network host -v "$dir:/config" -v "$cache:/config/.esphome" \
    "$image" run "/config/$d.yaml" --no-logs --device OTA || failed+=("$d")
done

if [[ ${#failed[@]} -gt 0 ]]; then
  echo "failed: ${failed[*]}" >&2
  exit 1
fi
