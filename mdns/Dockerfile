# Announces the <name>.local names over mDNS (compose.yaml: mdns).
# scripts/deploy.sh builds it on the NAS, whose Docker has only the classic
# builder. Dependabot keeps the base image current.
FROM alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk add --no-cache avahi avahi-tools dbus && rm -f /etc/avahi/services/* /etc/avahi/hosts
COPY avahi-daemon.conf /etc/avahi/avahi-daemon.conf
COPY announce.sh /announce.sh
ENTRYPOINT ["/bin/sh", "/announce.sh"]
