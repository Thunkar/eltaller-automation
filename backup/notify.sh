#!/bin/sh
# Report a backup or check run to Home Assistant (packages/backup.yaml).
#
#   notify.sh <backup|check> <success|failed>
#
# resticprofile runs this after each scheduled command. On a failure it sets
# ERROR and ERROR_STDERR, which are sent along. After a backup, the sizes come
# from resticprofile's status file, which is already written by then. The
# data is form-encoded so that no JSON escaping is needed. A failure to reach
# HA is only logged: HA alerts on its own when no successful run has been
# reported for too long.
set -u

command="$1"
status="$2"
webhook_id="$(cat /resticprofile/secrets/ha-webhook-id)"
error="${ERROR_STDERR:-${ERROR:-}}"

# stat <key>: a number from this command's entry in the status file.
stat() {
  sed -n "s/.*\"$command\":{[^}]*\"$1\":\([0-9]*\).*/\1/p" /state/status.json 2>/dev/null
}

curl -fsS -m 30 -o /dev/null \
  --data-urlencode "command=$command" \
  --data-urlencode "status=$status" \
  --data-urlencode "error=$(printf '%s' "$error" | tail -c 1000)" \
  --data-urlencode "bytes_added=$(stat bytes_added)" \
  --data-urlencode "bytes_total=$(stat bytes_total)" \
  --data-urlencode "files_new=$(stat files_new)" \
  "http://127.0.0.1:8123/api/webhook/$webhook_id" ||
  echo "notify.sh: could not reach Home Assistant" >&2
exit 0
