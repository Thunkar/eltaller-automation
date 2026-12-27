#!/usr/bin/env bash
# Runs ON the NAS, as root, inside a throwaway container started by
# scripts/deploy.sh. Applies a staged tree to the stack dir.
#
#   remote-apply.sh <staged tree> <stack dir>      env: FORCE=0|1, OWNER=<uid>,
#                                                COMMIT=<what the tree is>
#
# <stack>/.deployed is an exact copy of what was last deployed. Comparing it
# with the live files shows what was edited on the NAS (UI edits), and which
# files were deleted from git.
set -euo pipefail

NEW="$1"
STACK="$2"
DEPLOYED="$STACK/.deployed"
MANAGED_DIRS=(homeassistant esphome backup immich files assistant mdns camera-cloud heat-pump-gate firewall deployer agent dnsmasq caddy frigate voice)
# Files that only the NAS writes, never git: the deploy neither replaces nor
# removes them. It seeds each one with an empty list if it is missing.
NAS_OWNED=(homeassistant/automations.yaml)

# Drift: deployed files changed on the NAS since the last deploy. Lines about
# files only in the live dir are runtime state (.storage, db, …): not ours.
if [[ -d "$DEPLOYED" ]]; then
  drift=""
  for d in "${MANAGED_DIRS[@]}"; do
    [[ -d "$DEPLOYED/$d" ]] || continue # not deployed yet
    drift+="$(diff -rq "$DEPLOYED/$d" "$STACK/$d" 2>&1 | grep -v "^Only in $STACK/$d" || true)"
  done
  if [[ -n "$drift" ]]; then
    echo "Files changed on the NAS since the last deploy:"
    echo "${drift//$STACK\//}"
    if [[ "${FORCE:-0}" == 1 ]]; then
      echo "--force: overwriting them."
    else
      echo "Refusing to overwrite. Run scripts/pull-from-nas.sh, commit, deploy again."
      echo "(Or deploy with --force to discard the NAS changes.)"
      exit 1
    fi
  fi
fi

ha_changed=1
if [[ -d "$DEPLOYED/homeassistant" ]] && diff -rq "$DEPLOYED/homeassistant" "$NEW/homeassistant" >/dev/null; then
  ha_changed=0
fi
backup_changed=1
if [[ -d "$DEPLOYED/backup" ]] && diff -rq "$DEPLOYED/backup" "$NEW/backup" >/dev/null; then
  backup_changed=0
fi
immich_changed=1
if [[ -d "$DEPLOYED/immich" ]] && diff -rq "$DEPLOYED/immich" "$NEW/immich" >/dev/null; then
  immich_changed=0
fi
files_changed=1
if [[ -d "$DEPLOYED/files" ]] && diff -rq "$DEPLOYED/files" "$NEW/files" >/dev/null; then
  files_changed=0
fi
frigate_changed=1
if [[ -d "$DEPLOYED/frigate" ]] && diff -rq "$DEPLOYED/frigate" "$NEW/frigate" >/dev/null; then
  frigate_changed=0
fi
dnsmasq_changed=1
if [[ -d "$DEPLOYED/dnsmasq" ]] && diff -rq "$DEPLOYED/dnsmasq" "$NEW/dnsmasq" >/dev/null; then
  dnsmasq_changed=0
fi
caddy_changed=1
if [[ -d "$DEPLOYED/caddy" ]] && diff -rq "$DEPLOYED/caddy" "$NEW/caddy" >/dev/null; then
  caddy_changed=0
fi
incubator_changed=1
if cmp -s "$DEPLOYED/voice/incubator-patch.py" "$NEW/voice/incubator-patch.py" &&
  cmp -s "$DEPLOYED/voice/incubator_echo.py" "$NEW/voice/incubator_echo.py"; then
  incubator_changed=0
fi

# Files deployed before but deleted from git.
if [[ -d "$DEPLOYED" ]]; then
  comm -23 \
    <(cd "$DEPLOYED" && find . -type f | sort) \
    <(cd "$NEW" && find . -type f | sort) |
    while read -r f; do
      [[ " ${NAS_OWNED[*]} " == *" ${f#./} "* ]] && continue
      echo "removing ${f#./} (deleted from git)"
      rm -f "$STACK/$f"
    done
fi

cp -a "$NEW/." "$STACK/"
for f in "${NAS_OWNED[@]}"; do
  [[ -e "$STACK/$f" ]] || { echo "[]" >"$STACK/$f" && chown "$OWNER" "$STACK/$f"; }
done
rm -rf "$DEPLOYED"
cp -a "$NEW" "$DEPLOYED"
# HA's Updates page compares this with main (docs/updates.md).
echo "${COMMIT:?}" >"$STACK/homeassistant/.deployed-commit"

# Explicit modes (the NAS's shared-folder ACLs can make copies world-readable).
# Config is readable by the NAS user (pull-from-nas.sh needs it), secrets are
# root-only, except .env which the NAS user's `docker compose` must read.
chmod 755 "$STACK" "$DEPLOYED"
chmod 644 "$STACK/compose.yaml"
for root in "$STACK" "$DEPLOYED"; do
  chmod 600 "$root/.env" "$root/homeassistant/secrets.yaml" "$root/esphome/secrets.yaml"
  # ssh refuses a config or key that others can write or read.
  chmod 755 "$root/backup" "$root/backup/notify.sh" "$root/backup/dsm-config.sh" "$root/backup/dsm-updates.sh"
  chmod 644 "$root/backup/profiles.yaml" "$root/backup/ssh_config"
  chmod 700 "$root/backup/secrets"
  chmod 600 "$root/backup/secrets/"*
  # Immich runs as the NAS user.
  chmod 755 "$root/immich"
  chmod 644 "$root/immich/config.yaml"
  # FileBrowser runs as the NAS user.
  chmod 755 "$root/files"
  chmod 644 "$root/files/config.yaml"
  # Frigate runs as root. pull-from-nas.sh reads its UI edits as the NAS user.
  chmod 755 "$root/frigate"
  chmod 644 "$root/frigate/config.yml"
  # The NAS user's `docker compose` reads this folder to build the image.
  chmod 644 "$root/dnsmasq/"*
  # The same, and Caddy runs as `nobody`.
  chmod -R u=rwX,go=rX "$root/caddy"
done
chown "${OWNER:?}" "$STACK/.env"

echo "applied"
echo "HA_CHANGED=$ha_changed"
echo "BACKUP_CHANGED=$backup_changed"
echo "IMMICH_CHANGED=$immich_changed"
echo "FILES_CHANGED=$files_changed"
echo "FRIGATE_CHANGED=$frigate_changed"
echo "DNSMASQ_CHANGED=$dnsmasq_changed"
echo "CADDY_CHANGED=$caddy_changed"
echo "INCUBATOR_CHANGED=$incubator_changed"
