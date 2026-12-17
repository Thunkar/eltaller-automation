# Stands in for IMOU's cloud for the garage camera (compose.yaml:
# camera-cloud). scripts/deploy.sh builds it on the NAS, whose Docker has only
# the classic builder. Dependabot keeps the base image current.
FROM alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
# iptables-legacy: the NAS's kernel has no nf_tables.
RUN apk add --no-cache python3 openssl iptables iptables-legacy
COPY cloud.py start.sh /
ENTRYPOINT ["/bin/sh", "/start.sh"]
