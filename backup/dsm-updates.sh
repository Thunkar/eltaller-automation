#!/bin/sh
# Look for updates of DSM and its packages, for HA's Updates page
# (docs/updates.md). It installs nothing.
#
# backup/dsm-config.sh runs it every night as root: DSM answers this only to
# root. HA reads the result from its config folder.
set -eu

out=/volume2/docker/eltaller/homeassistant/.dsm-updates.json
version() { sed -n "s/^$1=\"\(.*\)\"/\1/p" /etc/VERSION; }

dsm="$(version productversion)-$(version buildnumber)"
small="$(version smallfixnumber)"
[ "${small:-0}" = 0 ] || dsm="$dsm Update $small"
# What Control Panel asks. `synoupgrade --check` prints only its own name when
# there is no update, so a failure could look the same.
check="$(timeout 120 /usr/syno/bin/synowebapi --exec api=SYNO.Core.Upgrade.Server method=check version=2 \
  need_auto_smallupdate=true need_promotion=true ignore_cache=true 2>&1)" || true
updates="$(timeout 120 /usr/syno/bin/synopkg checkupdateall)"
packages="$(for info in /var/packages/*/INFO; do
  name="$(sed -n 's/^package="\(.*\)"/\1/p' "$info")"
  jq -n --arg n "$name" --arg v "$(sed -n 's/^version="\(.*\)"/\1/p' "$info")" '{($n): $v}'
done | jq -s add)"

jq -n --argjson checked "$(date +%s)" --arg dsm "$dsm" --arg check "$check" \
  --argjson updates "$updates" --argjson packages "$packages" \
  '{checked: $checked, dsm: $dsm, dsm_check: $check, updates: $updates, packages: $packages}' >"$out.new"
mv "$out.new" "$out"
