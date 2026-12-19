#!/usr/bin/env bash
# Make the router match this repo: an internet block for each device with
# internet = false in config/devices.toml, its DHCP servers off, and the NAS as
# the DNS server it announces.
#
#   scripts/router-sync.sh            show the differences, change nothing
#   scripts/router-sync.sh --apply    make the changes
#   scripts/router-sync.sh --dhcp-on  give DHCP and DNS back to the router,
#                                     for when the NAS is off
#
# Needs python3 and openssl. See scripts/router-sync.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export ROUTER_HOST ROUTER_USERNAME ROUTER_PASSWORD
exec python3 scripts/router-sync.py "$@"
