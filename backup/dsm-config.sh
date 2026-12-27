#!/bin/sh
# Export DSM's own settings (users, shared folders, network, file services,
# Task Scheduler, ...) as a .dss file, for DSM's Configuration Backup restore.
#
# DSM's Task Scheduler runs this as root every night at 02:45: synoconfbkp
# is root-only. The exports land in the docker folder, so the offsite backup
# at 03:00 takes them along. The last 7 are kept. docs/services.md has the
# task's setup.
set -eu

dir=/volume2/docker/dsm-config
file="$dir/dsm-$(date +%F).dss"

mkdir -p "$dir"
chmod 700 "$dir"
/usr/syno/bin/synoconfbkp export --filepath="$file"
[ -s "$file" ] || { echo "synoconfbkp wrote no file: $file" >&2; exit 1; }
chmod 600 "$file"

# Keep the 7 newest exports.
ls -1t "$dir"/dsm-*.dss | tail -n +8 | while read -r old; do rm -f "$old"; done

# For HA's Updates page. The export above matters more: go on if this fails.
sh "$(dirname "$0")/dsm-updates.sh" || echo "dsm-updates.sh failed" >&2
