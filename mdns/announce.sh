#!/bin/sh
# Announce every DSM reverse proxy name that ends in .local, with the NAS's
# address. DSM's own avahi-daemon publishes them: avahi-publish asks it over
# D-Bus. scripts/nas-proxy.py creates the proxy entries.
#
# The script exits when the names change or a publisher stops (avahi-daemon
# restarted). Docker then starts the container again.
set -eu
FILE=/proxy/ReverseProxy.json

names() {
  jq -r '.[] | objects | .frontend.fqdn // empty | ascii_downcase | select(endswith(".local"))' "$FILE" | sort -u
}

current=$(names)
pids=""
for name in $current; do
  avahi-publish -a -R "$name" "$NAS_HOST" &
  pids="$pids $!"
done
trap 'kill $pids 2>/dev/null; exit 0' TERM INT
echo "announcing as $NAS_HOST:" $current

while sleep 30 & wait $!; do
  for pid in $pids; do
    kill -0 "$pid" 2>/dev/null || { echo "a publisher stopped"; kill $pids 2>/dev/null; exit 1; }
  done
  [ "$(names)" = "$current" ] || { echo "the proxy names changed"; kill $pids 2>/dev/null; exit 0; }
done
