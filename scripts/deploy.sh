#!/usr/bin/env bash
# Deploy this repo to the NAS, from this machine.
#
#   scripts/deploy.sh            deploy the committed config (tree must be clean)
#   scripts/deploy.sh --force    also overwrite files edited on the NAS (DISCARDS UI edits)
#   scripts/deploy.sh --dirty    allow uncommitted changes (for trying things out)
#
#   1. stage   tracked files + secrets from .secrets/ into a temp dir
#   2. check   HA check_config + esphome config + the backup profiles on exactly
#              those files, with the images compose.yaml pins and the real secrets
#   3. ship    tar over ssh into a throwaway root container on the NAS running
#              scripts/remote-apply.sh: refuse if files were edited on the NAS,
#              copy, record what was deployed. Runtime state is never touched.
#   4. up      docker compose up; restart HA or the backup service if only
#              their config changed
#   5. health  wait for HA to answer
#   6. http    apply homeassistant/http.yaml through HA's API (needs .secrets/ha-token)
#
# Needs: docker + jq locally, key-based ssh to the NAS.
set -euo pipefail
cd "$(dirname "$0")/.."

NAS="${NAS:-lookatflowersofthemountain@192.168.1.181}"
NAS_HOST="${NAS#*@}"
STACK_DIR=/volume2/docker/eltaller
DOCKER=/usr/local/bin/docker # Synology keeps docker out of the ssh PATH

force=0
dirty=0
for arg in "$@"; do
  case "$arg" in
    --force) force=1 ;;
    --dirty) dirty=1 ;;
    *) echo "usage: $0 [--force] [--dirty]" >&2; exit 2 ;;
  esac
done

log() { echo "==> $*"; }
nas() { ssh -o BatchMode=yes "$NAS" "$@" 2> >(grep -vE 'post-quantum|store now, decrypt later|server may need to be upgraded|openssh.com/pq' >&2); }

if [[ $dirty == 0 && -n "$(git status --porcelain)" ]]; then
  echo "Uncommitted changes. Commit them first (or pass --dirty to try them out)." >&2
  exit 1
fi
if [[ -n "$(git rev-list '@{u}..HEAD' 2>/dev/null)" ]]; then
  echo "warning: HEAD is not pushed yet; push so git stays the source of truth."
fi
for f in .secrets/homeassistant.yaml .secrets/esphome.yaml .secrets/stack.env \
  .secrets/backup/repository .secrets/backup/restic-password .secrets/backup/storagebox_ed25519; do
  [[ -f "$f" ]] || { echo "missing $f (run scripts/init-secrets.sh)" >&2; exit 1; }
done

# --- 1. stage ---------------------------------------------------------------
work="$(mktemp -d)"
esphome_image="$(scripts/image-of.sh esphome)"
cleanup() {
  # The check containers leave root-owned files behind.
  docker run --rm -v "$work:/w" --entrypoint sh "$esphome_image" -c 'rm -rf /w/* /w/.[!.]*' >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

stage="$work/stage"
tree="$stage/tree"
mkdir -p "$tree"
log "staging $(git rev-parse --short HEAD)$([[ $dirty == 1 ]] && echo ' + local changes')"
# dashboards/home.yaml is only an export of the UI-edited main dashboard (see
# scripts/dashboard.sh). HA doesn't read it, so it would only cause restarts.
git ls-files -co --exclude-standard homeassistant esphome backup compose.yaml \
  ':!homeassistant/dashboards/home.yaml' | tar -cT - | tar -x -C "$tree"
rm -f "$tree"/{homeassistant,esphome}/secrets.example.yaml
install -m 600 .secrets/homeassistant.yaml "$tree/homeassistant/secrets.yaml"
install -m 600 .secrets/esphome.yaml "$tree/esphome/secrets.yaml"
install -m 600 .secrets/stack.env "$tree/.env"
# The backup service's secrets. Its webhook id is the one HA's secrets.yaml has.
mkdir -p "$tree/backup/secrets"
for f in repository restic-password storagebox_ed25519; do
  install -m 600 ".secrets/backup/$f" "$tree/backup/secrets/$f"
done
sed -n 's/^backup_webhook_id:[[:space:]]*//p' .secrets/homeassistant.yaml >"$tree/backup/secrets/ha-webhook-id"
[[ -s "$tree/backup/secrets/ha-webhook-id" ]] || { echo "backup_webhook_id missing from .secrets/homeassistant.yaml (run scripts/init-secrets.sh)" >&2; exit 1; }
chmod 600 "$tree/backup/secrets/ha-webhook-id"
cp scripts/remote-apply.sh "$stage/"

# --- 2. check ---------------------------------------------------------------
mkdir -p "$work/check"
cp -r "$tree/homeassistant" "$tree/esphome" "$work/check/"
scripts/check-homeassistant.sh "$work/check/homeassistant"
scripts/check-esphome.sh -d "$work/check/esphome"
scripts/check-backup.sh "$tree/backup"

# --- 3. ship ----------------------------------------------------------------
log "applying on $NAS_HOST:$STACK_DIR"
owner="$(nas id -u)"
ha_before="$(nas "$DOCKER inspect -f '{{.Id}}' homeassistant 2>/dev/null || true")"
backup_before="$(nas "$DOCKER inspect -f '{{.Id}}' backup 2>/dev/null || true")"
out="$(tar -C "$stage" -cz . | nas "$DOCKER run --rm -i --network none \
  -v $STACK_DIR:/stack -e FORCE=$force -e OWNER=$owner \
  --entrypoint bash $esphome_image -c \
  'mkdir /in && tar --no-same-owner -xz -C /in && bash /in/remote-apply.sh /in/tree /stack'")" || {
  echo "$out"
  exit 1
}
echo "$out" | grep -vE '^(HA|BACKUP)_CHANGED='
ha_changed="$(sed -n 's/^HA_CHANGED=//p' <<<"$out")"
backup_changed="$(sed -n 's/^BACKUP_CHANGED=//p' <<<"$out")"

# --- 4. up ------------------------------------------------------------------
log "docker compose up"
nas "cd $STACK_DIR && $DOCKER compose pull -q && $DOCKER compose up -d --remove-orphans"
ha_after="$(nas "$DOCKER inspect -f '{{.Id}}' homeassistant")"
backup_after="$(nas "$DOCKER inspect -f '{{.Id}}' backup")"
if [[ "$ha_changed" == 1 && "$ha_before" == "$ha_after" ]]; then
  log "Home Assistant config changed: restarting it"
  nas "$DOCKER restart homeassistant" >/dev/null
fi
# The schedules are installed when the container starts. A restart stops a
# run in progress; the next run picks up where it left off.
if [[ "$backup_changed" == 1 && "$backup_before" == "$backup_after" ]]; then
  log "backup config changed: restarting the backup service"
  nas "$DOCKER restart backup" >/dev/null
fi

# --- 5. health --------------------------------------------------------------
wait_for_ha() {
  for _ in $(seq 1 60); do
    curl -fs -o /dev/null "http://$NAS_HOST:8123/manifest.json" && return 0
    sleep 5
  done
  echo "Home Assistant did not come up within 5 minutes:" >&2
  nas "$DOCKER logs --tail 60 homeassistant" >&2
  return 1
}
log "waiting for Home Assistant"
sleep 5
wait_for_ha
log "Home Assistant is up: http://$NAS_HOST:8123"

# --- 6. HTTP settings (homeassistant/http.yaml) ------------------------------
# HA keeps these in .storage; apply them through its API. A changed config
# restarts HA as a trial, confirmed here once HA answers again (HA reverts
# it by itself after 5 minutes otherwise).
ha_http() {
  nas "$DOCKER exec -i homeassistant sh -c 'cat > /tmp/ha-http-config.py'" <scripts/ha-http-config.py
  nas "$DOCKER exec -i homeassistant python3 /tmp/ha-http-config.py $1" <.secrets/ha-token
}
if [[ -f .secrets/ha-token ]]; then
  result="$(ha_http apply)"
  if [[ "$result" == restarting ]]; then
    log "HTTP settings changed: Home Assistant is restarting with them"
    sleep 15
    wait_for_ha
    log "HTTP settings: $(ha_http promote)"
  else
    log "HTTP settings: $result"
  fi
else
  echo "warning: .secrets/ha-token missing, homeassistant/http.yaml NOT applied (see README)."
fi

errors="$(nas "$DOCKER logs --since 5m homeassistant 2>&1" | grep -E "ERROR|Invalid config" | tail -20 || true)"
if [[ -n "$errors" ]]; then
  echo "warning: Home Assistant logged errors in the last 5 minutes:"
  echo "$errors"
fi
