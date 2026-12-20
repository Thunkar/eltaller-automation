#!/usr/bin/env bash
# Make a client certificate for a phone or computer (docs/services.md,
# "Client certificates").
#
#   scripts/client-cert.sh <device>     such as phone-grego
#
# It signs the certificate with the house's authority, whose key is in
# 1Password (item client-ca). It writes the public part to
# caddy/clients/devices/<device>.pem: commit it and deploy. It saves the file
# to install on the device, and its password, as the new 1Password item
# client-cert-<device>.
#
# Needs openssl, python3 and the 1Password app, which asks for approval.
set -euo pipefail
cd "$(dirname "$0")/.."

device="${1:-}"
[[ "$device" =~ ^[a-z0-9-]+$ ]] || { echo "usage: $0 <device> (a-z, 0-9 and -)" >&2; exit 2; }
pem="caddy/clients/devices/$device.pem"
[[ ! -e "$pem" ]] || { echo "$pem exists: delete it, and its 1Password item, first" >&2; exit 1; }

unset OP_SERVICE_ACCOUNT_TOKEN # it can't create items
umask 077
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT

op read -o "$work/ca.key" op://eltaller/client-ca/key >/dev/null
openssl req -new -newkey rsa:2048 -nodes -subj "/O=eltaller/CN=$device" \
  -keyout "$work/key" -out "$work/csr" 2>/dev/null
openssl x509 -req -in "$work/csr" -CA caddy/clients/ca.pem -CAkey "$work/ca.key" \
  -days 1825 -out "$work/pem" 2>/dev/null -extfile <(
    printf '%s\n' basicConstraints=critical,CA:FALSE keyUsage=critical,digitalSignature extendedKeyUsage=clientAuth)
openssl verify -purpose sslclient -CAfile caddy/clients/ca.pem "$work/pem" >/dev/null

# 3DES and SHA-1, because older Android versions read nothing newer. The file's
# real protection is 1Password.
P12_PASSWORD="$(openssl rand -hex 8)"
export P12_PASSWORD
openssl pkcs12 -export -inkey "$work/key" -in "$work/pem" -certfile caddy/clients/ca.pem \
  -name "eltaller $device" -passout env:P12_PASSWORD \
  -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1 -out "$work/$device.p12"

python3 -c '
import json, os, sys
print(json.dumps({"title": f"client-cert-{sys.argv[1]}", "category": "SECURE_NOTE", "fields": [
    {"id": "password", "label": "password", "type": "CONCEALED", "value": os.environ["P12_PASSWORD"]}]}))' "$device" |
  op item create --vault eltaller --format json - "certificate[file]=$work/$device.p12" >/dev/null
install -m 644 "$work/pem" "$pem"
echo "made $pem, valid until $(openssl x509 -in "$pem" -noout -enddate | cut -d= -f2), and the 1Password item client-cert-$device"
