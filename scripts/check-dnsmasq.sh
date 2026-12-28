#!/usr/bin/env bash
# Check dnsmasq's configuration with the image that dnsmasq/Dockerfile builds.
#
#   scripts/check-dnsmasq.sh          render it from config/
#   scripts/check-dnsmasq.sh <dir>    an already-staged dnsmasq dir (deploy)
#
# Needs docker.
set -euo pipefail
# Dummy secrets unless a caller (the deploy) already loaded the real ones.
export ELTALLER_SECRETS="${ELTALLER_SECRETS:-dummy}"
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

if [[ -n "${1:-}" ]]; then
  dir="$(cd "$1" && pwd)"
else
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  scripts/render.py "$work" dnsmasq
  dir="$work/dnsmasq"
fi

echo "==> dnsmasq config"
# The classic builder, as on the NAS.
image="$(DOCKER_BUILDKIT=0 docker build -q dnsmasq 2>/dev/null)"
docker run --rm --network none -v "$dir:/etc/dnsmasq:ro" "$image" --test
