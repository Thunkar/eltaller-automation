#!/bin/sh
# Announce every DSM reverse proxy name that ends in .local, with the NAS's
# addresses. DSM's own avahi-daemon publishes them: avahi-publish asks it over
# D-Bus. scripts/nas-proxy.py creates the proxy entries.
#
# Each name gets the NAS's IPv6 address too, the one avahi announces for the
# NAS itself. Without it, clients wait ~7 s for their IPv6 query to time out.
# The NAS's own name (vault.local) is skipped: avahi announces it already.
#
# The script exits when the names or the IPv6 address change, or when a
# publisher stops (avahi-daemon restarted). Docker then starts it again.
set -eu
FILE=/proxy/ReverseProxy.json

# The NAS's own mDNS name, such as vault.local.
self=$(avahi-resolve -a "$NAS_HOST" | cut -f2 | tr 'A-Z' 'a-z')
[ -n "$self" ] || { echo "avahi has no name for $NAS_HOST"; exit 1; }

names() {
  jq -r --arg self "$self" '.[] | objects | .frontend.fqdn // empty | ascii_downcase
    | select(endswith(".local") and . != $self)' "$FILE" | sort -u
}

# The NAS's IPv6 address, or nothing.
ipv6() {
  avahi-resolve -6 -n "$self" 2>/dev/null | cut -f2 || true
}

current=$(names)
v6=$(ipv6)
pids=""
for name in $current; do
  for address in "$NAS_HOST" $v6; do
    avahi-publish -a -R "$name" "$address" &
    pids="$pids $!"
  done
done
trap 'kill $pids 2>/dev/null; exit 0' TERM INT
echo "announcing as $NAS_HOST ${v6:-(no IPv6)}:" $current

while sleep 30 & wait $!; do
  for pid in $pids; do
    kill -0 "$pid" 2>/dev/null || { echo "a publisher stopped"; kill $pids 2>/dev/null; exit 1; }
  done
  [ "$(names)" = "$current" ] || { echo "the proxy names changed"; kill $pids 2>/dev/null; exit 0; }
  [ "$(ipv6)" = "$v6" ] || { echo "the IPv6 address changed"; kill $pids 2>/dev/null; exit 0; }
done
