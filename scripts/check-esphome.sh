#!/usr/bin/env bash
# Validate ESPHome device configs with the ESPHome image pinned in compose.yaml.
#
#   scripts/check-esphome.sh                 all devices, dummy secrets
#                                            (config/secrets.dummy.env)
#   scripts/check-esphome.sh -d <dir>        an already-rendered esphome dir (deploy)
#   scripts/check-esphome.sh [-d dir] --compile [device ...]
#                                            full compile (slow, minutes per device)
#
# Devices are the top-level esphome/*.yaml files except secrets.
set -euo pipefail
# Dummy secrets unless a caller (the deploy) already loaded the real ones.
export ELTALLER_SECRETS="${ELTALLER_SECRETS:-dummy}"
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

image="$(scripts/image-of.sh esphome)"
cmd=config
dir=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d) dir="$2"; shift 2 ;;
    --compile) cmd=compile; shift ;;
    *) break ;;
  esac
done

if [[ -z "$dir" ]]; then
  tmp="$(mktemp -d)"
  dir="$tmp/esphome"
  # The container writes root-owned build files (.esphome, and __pycache__ in
  # the local components); remove them from inside it.
  trap 'docker run --rm -v "$dir:/config" --entrypoint sh "$image" -c "rm -rf /config/* /config/.[!.]*"; rm -rf "$tmp"' EXIT
  mkdir "$dir"
  cp -r esphome/. "$dir/"
  scripts/render.py "$tmp" esphome
fi

if [[ $# -gt 0 ]]; then
  devices=("$@")
else
  devices=()
  shopt -s nullglob
  for f in "$dir"/*.yaml; do
    n="$(basename "$f" .yaml)"
    [[ "$n" == secrets* ]] && continue
    devices+=("$n")
  done
fi

failed=()
for d in "${devices[@]}"; do
  [[ "$d" =~ ^[a-z0-9-]+$ ]] || { echo "bad device name: $d" >&2; exit 2; }
  echo "==> esphome $cmd $d ($image)"
  if ! docker run --rm -v "$dir:/config" "$image" "$cmd" "/config/$d.yaml" >"$dir/.check-$d.log" 2>&1; then
    cat "$dir/.check-$d.log"
    failed+=("$d")
  fi
  rm -f "$dir/.check-$d.log"
done

if [[ ${#failed[@]} -gt 0 ]]; then
  echo "ESPHome config INVALID: ${failed[*]}" >&2
  exit 1
fi
echo "ESPHome configs OK (${#devices[@]} devices)"
