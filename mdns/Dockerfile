# Announces DSM's <name>.local reverse proxy names over mDNS (compose.yaml:
# mdns). scripts/deploy.sh builds it on the NAS, whose Docker has only the
# classic builder. Dependabot keeps the base image current.
FROM alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk add --no-cache avahi-tools jq
COPY announce.sh /announce.sh
# compose.yaml runs it as the NAS user: DSM's D-Bus refuses users the NAS
# doesn't know, such as nobody.
ENTRYPOINT ["/bin/sh", "/announce.sh"]
