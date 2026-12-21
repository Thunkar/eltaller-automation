#!/bin/sh
# Announce each http://<name>.local of caddy/local/sites.caddy over mDNS, with
# Caddy's address. Runs a private Avahi, which avahi-publish reaches over a
# private D-Bus.
#
# avahi-daemon's own hosts file can't do this: it takes one name per address.
#
# The names get Caddy's IPv4 address only. Caddy has no IPv6 address, and a
# Linux client (systemd-resolved) keeps only one of an A and an AAAA answer: an
# IPv6 address where nothing listens made its connections fail at random.
#
# The script exits when the names change or when a process stops. Docker then
# starts it again.
set -eu

names() { sed -nE 's#^http://([a-z0-9-]+\.local) \{$#\1#p' /sites/sites.caddy; }

pids=""
trap 'kill $pids 2>/dev/null; wait; exit 0' TERM INT

DBUS_SYSTEM_BUS_ADDRESS=$(dbus-daemon --session --fork --print-address)
export DBUS_SYSTEM_BUS_ADDRESS

current=$(names)
[ -n "$current" ] || { echo "no names in sites.caddy"; exit 1; }

avahi-daemon --no-drop-root --no-chroot --no-rlimits &
pids=$!
until avahi-daemon --check && avahi-resolve -n eltaller-mdns.local >/dev/null 2>&1; do
  kill -0 "$pids" || exit 1
  sleep 1
done
for name in $current; do
  avahi-publish -a -R "$name" "$CADDY_HOST" &
  pids="$pids $!"
done
echo "announcing as $CADDY_HOST:" $current

while sleep 30 & wait $!; do
  for pid in $pids; do
    kill -0 "$pid" 2>/dev/null || { echo "a process stopped"; kill $pids 2>/dev/null; exit 1; }
  done
  [ "$(names)" = "$current" ] || { echo "the names changed"; kill $pids 2>/dev/null; exit 0; }
done
