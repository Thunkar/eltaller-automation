#!/usr/bin/env bash
# Create the local secrets files in .secrets/ (gitignored) from the templates,
# generating every value that can be random. Never overwrites a value that
# already exists, so it is safe to re-run after adding a device: it only
# fills in the new keys.
#
#   scripts/init-secrets.sh && $EDITOR .secrets/*   # then scripts/deploy.sh
#
# .secrets/ exists only on this machine: back it up in your password manager.
# Losing a device's api_key_<name> means reflashing it over USB: the key also
# authenticates its OTA updates. Losing .secrets/backup/restic-password means
# losing the offsite backup: nothing can decrypt it without that password.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .secrets
chmod 700 .secrets

rand() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "${1:-24}"; }

# fill <template> <target>: append keys from the template missing in target.
fill() {
  local template="$1" target="$2"
  touch "$target"
  chmod 600 "$target"
  grep -E '^[a-z_0-9]+:' "$template" | while IFS=: read -r key _; do
    grep -qE "^$key:" "$target" && continue
    case "$key" in
      api_key_*) value="$(openssl rand -base64 32)" ;;
      fallback_ap_password) value="$(rand 24)" ;;
      backup_webhook_id) value="$(rand 32)" ;;
      wifi_ssid | wifi_password) value="CHANGE_ME" ;;
      *) value="$(sed -nE "s/^$key:[[:space:]]*//p" "$template")" ;;
    esac
    echo "$key: $value" >>"$target"
    echo "  + $key"
  done
}

echo ".secrets/homeassistant.yaml"
fill homeassistant/secrets.example.yaml .secrets/homeassistant.yaml
echo ".secrets/esphome.yaml"
fill esphome/secrets.example.yaml .secrets/esphome.yaml

# Compose .env: variables that compose.yaml requires.
echo ".secrets/stack.env"
( umask 077; touch .secrets/stack.env )
stack_var() {
  grep -q "^$1=" .secrets/stack.env && return
  echo "$1=$2" >>.secrets/stack.env
  echo "  + $1"
}
stack_var ESPHOME_DASHBOARD_PASSWORD "$(rand 24)"
stack_var PORTAINER_TRUSTED_ORIGINS CHANGE_ME # its reverse proxy origin: https://host

# Offsite backup (backup/, terraform/): restic's password, the ssh key the
# NAS logs in to the Storage Box with, and the repository location, which
# scripts/terraform.sh apply writes once the box exists.
echo ".secrets/backup/"
mkdir -p .secrets/backup
chmod 700 .secrets/backup
if [[ ! -f .secrets/backup/restic-password ]]; then
  (umask 077 && rand 48 >.secrets/backup/restic-password)
  echo "  + restic-password (save it in your password manager now)"
fi
if [[ ! -f .secrets/backup/storagebox_ed25519 ]]; then
  ssh-keygen -q -t ed25519 -N "" -C eltaller-backup -f .secrets/backup/storagebox_ed25519
  echo "  + storagebox_ed25519"
fi
if [[ ! -f .secrets/backup/repository ]]; then
  (umask 077 && echo CHANGE_ME >.secrets/backup/repository)
  echo "  + repository (scripts/terraform.sh apply fills it in)"
fi

if grep -q CHANGE_ME .secrets/*.yaml .secrets/stack.env .secrets/backup/repository; then
  echo
  echo "Edit the CHANGE_ME values:"
  grep -l CHANGE_ME .secrets/*.yaml .secrets/stack.env .secrets/backup/repository
fi
echo "Review home_latitude/home_longitude/home_elevation in .secrets/homeassistant.yaml too."
