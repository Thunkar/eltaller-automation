#!/bin/sh
# Isolates the Docker networks of the services that the internet can reach.
# Their containers can answer connections, but can't open one to the NAS, the
# LAN, Tailscale or another Docker network.
#
#   ISOLATED     bridge interfaces to isolate
#   NO_INTERNET  those that can't open connections to the internet either
#
# Two chains hold the rules: ELTALLER-IN (traffic to the NAS itself, from
# INPUT) and ELTALLER-FWD (everything else, from DOCKER-USER, which Docker
# keeps for such rules). A rule for an interface that doesn't exist yet is
# fine. The loop puts the rules back if DSM or Docker removes them.
#
#   rules.sh        apply the rules and keep them
#   rules.sh check  exit 1 if a rule is missing
set -eu
ipt="${IPTABLES:-iptables-legacy}"
PRIVATE="10.0.0.0/8 100.64.0.0/10 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16"

rules() {
  echo "*filter"
  echo ":ELTALLER-IN - [0:0]"
  echo ":ELTALLER-FWD - [0:0]"
  for i in $ISOLATED; do
    echo "-A ELTALLER-IN -i $i -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN"
    echo "-A ELTALLER-IN -i $i -j DROP"
    # Containers on the same network reach each other.
    echo "-A ELTALLER-FWD -i $i -o $i -j RETURN"
    echo "-A ELTALLER-FWD -i $i -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN"
    for net in $PRIVATE; do
      echo "-A ELTALLER-FWD -d $net -i $i -j DROP"
    done
  done
  for i in $NO_INTERNET; do
    echo "-A ELTALLER-FWD -i $i -j DROP"
  done
  echo "COMMIT"
}

# Each jump must be the first rule: an earlier ACCEPT would skip ours.
first() { [ "$($ipt -w 10 -S "$1" 1 2>/dev/null)" = "-A $1 -j $2" ]; }

ok() {
  first INPUT ELTALLER-IN && first DOCKER-USER ELTALLER-FWD || return 1
  want=$(rules | grep -c '^-A')
  have=$({ $ipt -w 10 -S ELTALLER-IN; $ipt -w 10 -S ELTALLER-FWD; } 2>/dev/null | grep -c '^-A')
  [ "$want" = "$have" ]
}

jump() {
  first "$1" "$2" && return
  while $ipt -w 10 -D "$1" -j "$2" 2>/dev/null; do :; done
  $ipt -w 10 -I "$1" 1 -j "$2"
}

apply() {
  # One transaction: it replaces both chains at once, and no other chain.
  rules | "$ipt-restore" -w 10 --noflush
  jump INPUT ELTALLER-IN
  jump DOCKER-USER ELTALLER-FWD
}

if [ "${1:-}" = check ]; then ok; exit; fi

trap 'exit 0' TERM INT
apply
echo "isolated: $ISOLATED; without internet: $NO_INTERNET"
while sleep 15 & wait $!; do
  ok || { echo "rules missing: applying them again"; apply; }
done
