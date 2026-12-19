#!/usr/bin/env bash
# Check the dnsmasq configuration that dnsmasq/start.sh writes from config/,
# with the NAS's DHCP off and on. Needs docker. CI runs it with the dummy
# secrets.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

# The classic builder, as on the NAS.
image="$(DOCKER_BUILDKIT=0 docker build -q dnsmasq 2>/dev/null)"
for dhcp in off on; do
  echo "==> dnsmasq, NAS_DHCP=$dhcp"
  docker run --rm --network none -v "$PWD/config:/config:ro" \
    -e NAS_HOST="$NAS_HOST" -e ROUTER_URL="$ROUTER_URL" \
    -e UPSTREAM_DNS="$ROUTER_DNS_IPV4,$ROUTER_DNS_IPV6" -e NAS_DHCP="$dhcp" \
    "$image" check
done
