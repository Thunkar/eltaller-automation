#!/bin/sh
# Starts the stand-in for IMOU's cloud (cloud.py). The IMOU cameras use this
# container as their gateway. These rules send all of their internet traffic
# to the container itself, and the kernel forwards nothing (ip_forward is 0).
set -eu

# The camera accepts any certificate, so a new self-signed one does.
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj /CN=easy4ipcloud.com \
  -keyout /tmp/key.pem -out /tmp/cert.pem 2>/dev/null

iptables-legacy -t nat -F PREROUTING
# CAMERA_HOSTS: the cameras' addresses, separated by spaces.
for camera in $CAMERA_HOSTS; do
  for proto in tcp udp; do
    iptables-legacy -t nat -A PREROUTING -s "$camera" ! -d "$LAN_SUBNET" \
      -p "$proto" -j DNAT --to-destination "$OWN_IP"
  done
done

exec python3 -u /cloud.py
