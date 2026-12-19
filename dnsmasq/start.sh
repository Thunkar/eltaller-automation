#!/bin/sh
# Writes dnsmasq's configuration and starts it.
#
#   NAS_HOST      the NAS's address: the DNS server that clients get
#   ROUTER_URL    http://<the router's address>: the gateway that clients get
#   UPSTREAM_DNS  where other names are looked up, comma-separated
#   NAS_DHCP      on: serve DHCP and announce the DNS server over IPv6 too.
#                 off: DNS only. The router and the NAS must never both serve
#                 DHCP (docs/services.md, "DNS and DHCP").
#
#   start.sh        run
#   start.sh check  check the configuration and stop
set -eu
CONF=/tmp/dnsmasq.conf
RESERVATIONS=/config/dhcp-reservations.txt
router=${ROUTER_URL#*://}
net=${NAS_HOST%.*}
# name MAC IP, one line for each reservation
reserved=$(awk '!/^[[:space:]]*(#|$)/ {print $1, $2, $3}' "$RESERVATIONS")

{
  # With no interface option, dnsmasq answers only clients on the NAS's own
  # networks, over IPv4 and IPv6.
  echo "local-service"
  echo "user=root"
  echo "group=root"
  # The container's filesystem is read-only, except /tmp.
  echo "pid-file=/tmp/dnsmasq.pid"
  echo "no-hosts"
  echo "no-resolv"
  echo "cache-size=10000"
  # Names without a dot, and reverse lookups of private addresses, stay here.
  echo "domain-needed"
  echo "bogus-priv"
  for s in $(echo "$UPSTREAM_DNS" | tr , ' '); do echo "server=$s"; done
  # <device>.ehome: the domain the router used. .local belongs to mDNS.
  echo "domain=ehome"
  echo "local=/ehome/"
  echo "local=/local/"
  echo "$reserved" | while read -r name _ ip; do echo "host-record=$name.ehome,$ip"; done

  if [ "$NAS_DHCP" = on ]; then
    # The router's pool, and its lease time.
    echo "dhcp-range=$net.2,$net.254,255.255.255.0,24h"
    echo "dhcp-option=option:router,$router"
    echo "dhcp-option=option:dns-server,$NAS_HOST"
    echo "dhcp-authoritative"
    echo "dhcp-leasefile=/data/dnsmasq.leases"
    echo "$reserved" | while read -r name mac ip; do echo "dhcp-host=$mac,$ip,$name"; done
    # IPv6: devices make their own addresses, and the router announces the
    # prefix and the way out. The NAS announces the DNS server: its link-local
    # address, which stays the same when Digi changes the prefix. A router
    # lifetime of 0 says that the NAS is not a way out.
    echo "enable-ra"
    echo "dhcp-range=::,constructor:eth0,ra-stateless"
    echo "ra-param=eth0,0,0"
    echo "dhcp-option=option6:dns-server,[fe80::]"
  fi
} >"$CONF"

case "$NAS_DHCP" in on | off) ;; *) echo "NAS_DHCP must be on or off" >&2; exit 1 ;; esac
dnsmasq --test -C "$CONF"
[ "${1:-}" = check ] && exit
exec dnsmasq --keep-in-foreground --log-facility=- -C "$CONF"
