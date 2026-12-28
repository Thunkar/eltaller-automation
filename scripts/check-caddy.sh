#!/usr/bin/env bash
# Check Caddy's configuration with the image that caddy/Dockerfile builds.
#
#   scripts/check-caddy.sh          render it from config/
#   scripts/check-caddy.sh <dir>    an already-staged caddy dir (deploy)
#
# CADDY_IMAGE=<image> uses that image, already built from caddy/ (CI keeps it).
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
  scripts/render.py "$work" caddy
  cp -r caddy/Caddyfile caddy/clients caddy/local "$work/caddy/"
  dir="$work/caddy"
fi

echo "==> Caddy config"
# The classic builder, as on the NAS.
image="${CADDY_IMAGE:-$(DOCKER_BUILDKIT=0 docker build -q caddy 2>/dev/null)}"
# As this user, who owns the rendered file.
docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint caddy --tmpfs /data:mode=1777 \
  -v "$dir:/etc/caddy:ro" -e CADDY_ZONE -e CADDY_SUBDOMAIN -e CADDY_EXTRA_NAMES \
  -e CADDY_OVH_APPLICATION_KEY -e CADDY_OVH_APPLICATION_SECRET -e CADDY_OVH_CONSUMER_KEY \
  "$image" validate --config /etc/caddy/Caddyfile 2>&1 | grep -vE '"level":"info"|^\{.*"info"'
