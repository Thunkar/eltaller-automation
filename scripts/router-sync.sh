#!/usr/bin/env bash
# Make the router match config/dhcp-reservations.txt: its DHCP reservations,
# and an internet block for each device marked "lan".
#
#   scripts/router-sync.sh                   show the differences, change nothing
#   scripts/router-sync.sh --apply           add missing entries, fix wrong ones
#   scripts/router-sync.sh --apply --prune   also delete entries not in the file
#
# Logs in to the router at ROUTER_URL with ROUTER_USERNAME and
# ROUTER_PASSWORD (scripts/lib/env.sh). Needs python3 and openssl. See
# scripts/router-sync.py.
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."
export ROUTER_URL ROUTER_USERNAME ROUTER_PASSWORD
exec python3 scripts/router-sync.py "$@"
