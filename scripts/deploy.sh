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
#   2. check   scripts/check-*.sh on exactly those files, with the images
#              compose.yaml pins and the real secrets
#   3. ship    tar over ssh into a throwaway root container on the NAS running
#              scripts/remote-apply.sh: refuse if files were edited on the NAS,
#              copy, record what was deployed. Runtime state is never touched.
#   4. up      docker compose up, building our own images on the NAS; restart
#              each service of which only the config changed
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
source "$(dirname "$0")/lib/nas.sh"
source "$(dirname "$0")/lib/deployed.sh"
cd "$(dirname "$0")/.."

# On a Mac, tar adds a ._name file next to every file that has extended
# attributes. HA read them as its config and did not start (2026-12-26).
export COPYFILE_DISABLE=1

STACK_DIR="$NAS_STACK_DIR"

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
# These services read their config only when they start. Each one is named after
# its folder here, except voice-incubator (scripts/remote-apply.sh).
container_ids() {
  nas "$DOCKER inspect -f '{{.Name}} {{.Id}}' homeassistant backup immich files frigate dnsmasq caddy voice-incubator"
}
before="$(container_ids 2>/dev/null || true)"
commit="$(scripts/deployed-commit.sh)"
if [[ $dirty == 1 ]]; then commit="${commit/ /+local }"; fi
out="$(tar -C "$stage" -cz . | nas "$DOCKER run --rm -i --network none \
  -v $STACK_DIR:/stack -e FORCE=$force -e OWNER=$owner -e COMMIT='$commit' \
  --entrypoint bash $esphome_image -c \
  'mkdir /in && tar --no-same-owner -xz -C /in && bash /in/remote-apply.sh /in/tree /stack'")" || {
  echo "$out"
  exit 1
}
grep -v '^CHANGED=' <<<"$out"
changed="$(sed -n 's/^CHANGED=//p' <<<"$out")"

# --- 4. up ------------------------------------------------------------------
log "docker compose up"
# --build builds our own images. Cached layers make that quick when nothing
# changed.
nas "cd $STACK_DIR && $DOCKER compose pull -q --ignore-buildable && $DOCKER compose up -d --build --remove-orphans"
after="$(container_ids)"
for service in $changed; do
  # Compose already recreated it.
  [[ "$(grep "^/$service " <<<"$before")" == "$(grep "^/$service " <<<"$after")" ]] || continue
  log "the config of $service changed: restarting it"
  if [[ $service == voice-incubator ]]; then
    # It patches its own code when it starts. A restart keeps the code it
    # patched before, so recreate it.
    nas "cd $STACK_DIR && $DOCKER compose up -d --force-recreate voice-incubator" >/dev/null
  else
    # This stops a backup in progress. The next run picks up where it left off.
    nas "$DOCKER restart $service" >/dev/null
  fi
done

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
  # It listens only on the NAS's localhost, so ask from its container.
  nas "$DOCKER exec voice-incubator python3 -c 'from urllib.request import urlopen; urlopen(\"http://127.0.0.1:8099/api/store\")'" 2>/dev/null && break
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
