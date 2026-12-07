#!/usr/bin/env bash
# Make the router's DHCP reservations match config/dhcp-reservations.txt.
#
#   scripts/router-dhcp.sh                   show the differences, change nothing
#   scripts/router-dhcp.sh --apply           add missing reservations, fix wrong ones
#   scripts/router-dhcp.sh --apply --prune   also delete reservations not in the file
#
# Logs in to the router at ROUTER_URL with ROUTER_USERNAME and
# ROUTER_PASSWORD (scripts/lib/env.sh).
# Needs python3 and openssl. See scripts/router-dhcp.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export ROUTER_URL ROUTER_USERNAME ROUTER_PASSWORD
exec python3 scripts/router-dhcp.py "$@"
