#!/bin/sh
# Announce each http://<name>.local of caddy/local/sites.caddy over mDNS, with
# Caddy's address. Runs a private Avahi, which avahi-publish reaches over a
# private D-Bus.
#
# avahi-daemon's own hosts file can't do this: it takes one name per address.
#
# Each name also gets this container's IPv6 address. Without one, clients wait
# ~7 s for their IPv6 query to time out. Nothing listens there, so they go on
# to Caddy's IPv4 address at once. Caddy's .local sites have IPv4 only, and so
# nobody can reach them from the internet over IPv6.
#
# The script exits when the names or the IPv6 address change, or when a
# process stops. Docker then starts it again.
set -eu

names() { sed -nE 's#^http://([a-z0-9-]+\.local) \{$#\1#p' /sites/sites.caddy; }
ipv6() { ip -6 addr show dev eth0 scope global | sed -nE 's#^ *inet6 ([0-9a-f:]+)/.*#\1#p' | head -1; }

pids=""
trap 'kill $pids 2>/dev/null; wait; exit 0' TERM INT

DBUS_SYSTEM_BUS_ADDRESS=$(dbus-daemon --session --fork --print-address)
export DBUS_SYSTEM_BUS_ADDRESS

# The router announces the IPv6 prefix a few seconds after the start.
tries=0
until v6=$(ipv6) && [ -n "$v6" ] || [ $tries -ge 10 ]; do tries=$((tries + 1)); sleep 1; done
current=$(names)
[ -n "$current" ] || { echo "no names in sites.caddy"; exit 1; }

avahi-daemon --no-drop-root --no-chroot --no-rlimits &
pids=$!
until avahi-daemon --check && avahi-resolve -n eltaller-mdns.local >/dev/null 2>&1; do
  kill -0 "$pids" || exit 1
  sleep 1
done
for name in $current; do
  for address in "$CADDY_HOST" $v6; do
    avahi-publish -a -R "$name" "$address" &
    pids="$pids $!"
  done
done
echo "announcing as $CADDY_HOST ${v6:-(no IPv6)}:" $current

while sleep 30 & wait $!; do
  for pid in $pids; do
    kill -0 "$pid" 2>/dev/null || { echo "a process stopped"; kill $pids 2>/dev/null; exit 1; }
  done
  [ "$(names)" = "$current" ] || { echo "the names changed"; kill $pids 2>/dev/null; exit 0; }
  [ "$(ipv6)" = "$v6" ] || { echo "the IPv6 address changed"; kill $pids 2>/dev/null; exit 0; }
done
