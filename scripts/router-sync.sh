#!/usr/bin/env bash
# Make the router match config/dhcp-reservations.txt: its DHCP reservations,
# and an internet block for each device marked "lan". Also set the DNS
# servers its DHCP servers hand out: ROUTER_DNS_IPV4 and ROUTER_DNS_IPV6.
#
#   scripts/router-sync.sh                   show the differences, change nothing
#   scripts/router-sync.sh --apply           add missing entries, fix wrong ones
#   scripts/router-sync.sh --apply --prune   also delete entries not in the file
#   scripts/router-sync.sh --dhcp on|off     turn its DHCP and DHCPv6 servers on or off
#   scripts/router-sync.sh --leases          print its leases for dnsmasq
#
# Logs in to the router at ROUTER_URL with ROUTER_USERNAME and
# ROUTER_PASSWORD (scripts/lib/env.sh). Needs python3 and openssl. See
# scripts/router-sync.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export ROUTER_URL ROUTER_USERNAME ROUTER_PASSWORD ROUTER_DNS_IPV4 ROUTER_DNS_IPV6
exec python3 scripts/router-sync.py "$@"
