#!/usr/bin/env bash
# Copy the secrets that a deploy needs from 1Password to the NAS, for its
# deployer (README.md, "Deploying").
#
#   scripts/push-secrets.sh            after you add a secret, before you merge
#                                      the change that uses it
#   scripts/push-secrets.sh --deploy   after you change a value: also deploy
#                                      main again
#
# It sends only the secrets that config/templates/ and scripts/deploy.sh use,
# never the router's or Hetzner's.
#
# Needs the 1Password CLI, and key-based ssh to the NAS.
set -euo pipefail
[[ $# == 0 || "$*" == --deploy ]] || { echo "usage: $0 [--deploy]" >&2; exit 2; }
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

# What scripts/deploy.sh uses itself: HA's API and scripts/voice-sync.py.
used="$(printf '%s\n' HA_TOKEN MUSIC_ASSISTANT_USERNAME MUSIC_ASSISTANT_PASSWORD)
$(grep -rhoE '\$\{[A-Z][A-Z0-9_]*' config/templates | cut -c3-)"
names="$(comm -12 <(sort -u <<<"$used") <(sed -nE 's/^([A-Z][A-Z0-9_]*)=.*/\1/p' config/secrets.env | sort -u))"

for name in $names; do
  printf '%s=%q\n' "$name" "${!name:?}"
done | ssh -o BatchMode=yes "$NAS_SSH_USER@$NAS_HOST" "umask 077 && mkdir -p $NAS_DOCKER_DIR/deployer &&
  chmod 700 $NAS_DOCKER_DIR/deployer && cd $NAS_DOCKER_DIR/deployer && cat > secrets.new && mv secrets.new secrets.env${1:+ && touch again}"
echo "copied $(wc -l <<<"$names") secrets to the NAS"
