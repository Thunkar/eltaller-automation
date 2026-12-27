#!/usr/bin/env bash
# Deploy this repo to the NAS. The NAS runs this itself when main changes
# (deployer/deployer.sh, with NAS_LOCAL=1). From another machine, it is for
# trying things out, and for when the NAS can't do it.
#
#   scripts/deploy.sh            deploy the committed config (tree must be clean)
#   scripts/deploy.sh --force    also overwrite files edited on the NAS (DISCARDS UI edits)
#   scripts/deploy.sh --dirty    allow uncommitted changes (for trying things out)
#
#   1. stage   tracked files + the files rendered from config/templates/ into a
#              temp dir
#   2. check   HA check_config + esphome config + the backup profiles + Frigate on exactly
#              those files, with the images compose.yaml pins and the real secrets
#   3. ship    tar over ssh into a throwaway root container on the NAS running
#              scripts/remote-apply.sh: refuse if files were edited on the NAS,
#              copy, record what was deployed. Runtime state is never touched.
#   4. up      docker compose up, building the assistant's image on the NAS;
#              restart HA, Immich, Frigate or the backup service if only their config
#              changed
#   5. health  wait for HA to answer
#   6. http    apply homeassistant/http.yaml through HA's API
#   7. voice   apply voice/house.yaml and run voice/tests.yaml
#              (scripts/voice-sync.sh). --force also overwrites voice settings
#              changed in the UIs.
#
# Needs: docker, jq, python3 and uv. From another machine, also the 1Password
# CLI and key-based ssh to the NAS. Values come from config/ and 1Password
# (scripts/lib/env.sh).
set -euo pipefail
source "$(dirname "$0")/lib/env.sh"
source "$(dirname "$0")/lib/deployed.sh"
cd "$(dirname "$0")/.."

# On a Mac, tar adds a ._name file next to every file that has extended
# attributes. HA read them as its config and did not start (2026-12-26).
export COPYFILE_DISABLE=1

NAS="$NAS_SSH_USER@$NAS_HOST"
STACK_DIR="$NAS_STACK_DIR"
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
if [[ "${NAS_LOCAL:-}" == 1 ]]; then
  nas() { bash -c "$*"; }
else
  nas() { ssh -o BatchMode=yes "$NAS" "$@" 2> >(grep -vE 'post-quantum|store now, decrypt later|server may need to be upgraded|openssh.com/pq' >&2); }
fi

if [[ $dirty == 0 && -n "$(git status --porcelain)" ]]; then
  echo "Uncommitted changes. Commit them first (or pass --dirty to try them out)." >&2
  exit 1
fi
if [[ -n "$(git rev-list '@{u}..HEAD' 2>/dev/null)" ]]; then
  echo "warning: HEAD is not pushed yet; push so git stays the source of truth."
fi

if [[ "${NAS_LOCAL:-}" != 1 && "$(nas "$DOCKER inspect -f '{{.State.Running}}' eltaller-deploy 2>/dev/null || true")" == true ]]; then
  echo "The NAS is deploying main now. Follow it with: docker logs -f eltaller-deploy" >&2
  exit 1
fi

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
git ls-files -co --exclude-standard "${DEPLOYED[@]}" | tar -cT - | tar -x -C "$tree"
# The secrets.yaml files, the compose .env, backup/secrets/ dnsmasq/*.conf and
# caddy/sites.caddy.
scripts/render.py "$tree"
cp scripts/remote-apply.sh "$stage/"

# --- 2. check ---------------------------------------------------------------
scripts/check-updates.py
mkdir -p "$work/check"
cp -r "$tree/homeassistant" "$tree/esphome" "$work/check/"
scripts/check-homeassistant.sh "$work/check/homeassistant"
scripts/check-esphome.sh -d "$work/check/esphome"
scripts/check-backup.sh "$tree/backup"
scripts/check-frigate.sh "$tree/frigate"
scripts/check-dnsmasq.sh "$tree/dnsmasq"
scripts/check-caddy.sh "$tree/caddy"

# --- 3. ship ----------------------------------------------------------------
log "applying on $NAS_HOST:$STACK_DIR"
owner="$NAS_UID"
ha_before="$(nas "$DOCKER inspect -f '{{.Id}}' homeassistant 2>/dev/null || true")"
backup_before="$(nas "$DOCKER inspect -f '{{.Id}}' backup 2>/dev/null || true")"
immich_before="$(nas "$DOCKER inspect -f '{{.Id}}' immich 2>/dev/null || true")"
files_before="$(nas "$DOCKER inspect -f '{{.Id}}' files 2>/dev/null || true")"
frigate_before="$(nas "$DOCKER inspect -f '{{.Id}}' frigate 2>/dev/null || true")"
dnsmasq_before="$(nas "$DOCKER inspect -f '{{.Id}}' dnsmasq 2>/dev/null || true")"
caddy_before="$(nas "$DOCKER inspect -f '{{.Id}}' caddy 2>/dev/null || true")"
incubator_before="$(nas "$DOCKER inspect -f '{{.Id}}' voice-incubator 2>/dev/null || true")"
commit="$(scripts/deployed-commit.sh)"
if [[ $dirty == 1 ]]; then commit="${commit/ /+local }"; fi
out="$(tar -C "$stage" -cz . | nas "$DOCKER run --rm -i --network none \
  -v $STACK_DIR:/stack -e FORCE=$force -e OWNER=$owner -e COMMIT='$commit' \
  --entrypoint bash $esphome_image -c \
  'mkdir /in && tar --no-same-owner -xz -C /in && bash /in/remote-apply.sh /in/tree /stack'")" || {
  echo "$out"
  exit 1
}
echo "$out" | grep -vE '^(HA|BACKUP|IMMICH|FILES|FRIGATE|DNSMASQ|CADDY|INCUBATOR)_CHANGED='
ha_changed="$(sed -n 's/^HA_CHANGED=//p' <<<"$out")"
backup_changed="$(sed -n 's/^BACKUP_CHANGED=//p' <<<"$out")"
immich_changed="$(sed -n 's/^IMMICH_CHANGED=//p' <<<"$out")"
files_changed="$(sed -n 's/^FILES_CHANGED=//p' <<<"$out")"
frigate_changed="$(sed -n 's/^FRIGATE_CHANGED=//p' <<<"$out")"
dnsmasq_changed="$(sed -n 's/^DNSMASQ_CHANGED=//p' <<<"$out")"
caddy_changed="$(sed -n 's/^CADDY_CHANGED=//p' <<<"$out")"
incubator_changed="$(sed -n 's/^INCUBATOR_CHANGED=//p' <<<"$out")"

# --- 4. up ------------------------------------------------------------------
log "docker compose up"
# --build rebuilds the assistant's image; its cached layers make that quick
# when assistant/ is unchanged.
nas "cd $STACK_DIR && $DOCKER compose pull -q --ignore-buildable && $DOCKER compose up -d --build --remove-orphans"
ha_after="$(nas "$DOCKER inspect -f '{{.Id}}' homeassistant")"
backup_after="$(nas "$DOCKER inspect -f '{{.Id}}' backup")"
immich_after="$(nas "$DOCKER inspect -f '{{.Id}}' immich")"
files_after="$(nas "$DOCKER inspect -f '{{.Id}}' files")"
frigate_after="$(nas "$DOCKER inspect -f '{{.Id}}' frigate")"
dnsmasq_after="$(nas "$DOCKER inspect -f '{{.Id}}' dnsmasq")"
caddy_after="$(nas "$DOCKER inspect -f '{{.Id}}' caddy")"
incubator_after="$(nas "$DOCKER inspect -f '{{.Id}}' voice-incubator")"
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
# Immich reads immich/config.yaml when it starts.
if [[ "$immich_changed" == 1 && "$immich_before" == "$immich_after" ]]; then
  log "Immich config changed: restarting it"
  nas "$DOCKER restart immich" >/dev/null
fi
# FileBrowser reads files/config.yaml when it starts.
if [[ "$files_changed" == 1 && "$files_before" == "$files_after" ]]; then
  log "FileBrowser config changed: restarting it"
  nas "$DOCKER restart files" >/dev/null
fi
# Frigate reads frigate/config.yml when it starts.
if [[ "$frigate_changed" == 1 && "$frigate_before" == "$frigate_after" ]]; then
  log "Frigate config changed: restarting it"
  nas "$DOCKER restart frigate" >/dev/null
fi
# dnsmasq reads its configuration when it starts.
if [[ "$dnsmasq_changed" == 1 && "$dnsmasq_before" == "$dnsmasq_after" ]]; then
  log "dnsmasq config changed: restarting it"
  nas "$DOCKER restart dnsmasq" >/dev/null
fi
# Caddy reads its configuration when it starts.
if [[ "$caddy_changed" == 1 && "$caddy_before" == "$caddy_after" ]]; then
  log "Caddy config changed: restarting it"
  nas "$DOCKER restart caddy" >/dev/null
fi
# Voice Incubator applies voice/incubator-patch.py to its code when it
# starts. A restart keeps the code it patched before, so recreate it.
if [[ "$incubator_changed" == 1 && "$incubator_before" == "$incubator_after" ]]; then
  log "Voice Incubator patch changed: recreating it"
  nas "cd $STACK_DIR && $DOCKER compose up -d --force-recreate voice-incubator" >/dev/null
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
  nas "$DOCKER exec -i homeassistant python3 /tmp/ha-http-config.py $1" <<<"$HA_TOKEN"
}
result="$(ha_http apply)"
if [[ "$result" == restarting ]]; then
  log "HTTP settings changed: Home Assistant is restarting with them"
  sleep 15
  wait_for_ha
  log "HTTP settings: $(ha_http promote)"
else
  log "HTTP settings: $result"
fi

# --- 7. Voice settings (voice/house.yaml) -----------------------------------
# HA's entity names and aliases, Voice Incubator's commands, Soniox's context:
# scripts/voice-sync.py. It refuses when they changed in a UI since the last
# apply, unless --force.
log "voice settings"
# A recreated Voice Incubator loads its models before its API answers.
for _ in $(seq 1 60); do
  curl -fs -o /dev/null "http://$NAS_HOST:8099/api/store" && break
  sleep 5
done
voice_args=(--deploy)
[[ $force == 1 ]] && voice_args+=(--force)
scripts/voice-sync.sh "${voice_args[@]}"

errors="$(nas "$DOCKER logs --since 5m homeassistant 2>&1" | grep -E "ERROR|Invalid config" | tail -20 || true)"
if [[ -n "$errors" ]]; then
  echo "warning: Home Assistant logged errors in the last 5 minutes:"
  echo "$errors"
fi
