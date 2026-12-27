#!/usr/bin/env bash
# Deploys main to the NAS when it changes, and reports to Telegram.
#
#   deployer.sh watch        the deployer service: when main has a new commit
#                            whose checks passed on GitHub, start its deploy
#   deployer.sh run <sha>    that deploy: scripts/deploy.sh from the commit
#
# The deploy runs in a container of its own, eltaller-deploy, outside the
# compose project. `docker compose up` can then replace the deployer service
# without stopping the deploy. `docker logs eltaller-deploy` shows the last one.
#
# $HOME, on the NAS:
#   secrets.env   the secrets a deploy needs (scripts/push-secrets.sh)
#   repo/         the checkout
#   done          the last commit that was handled
#   again         if it exists, main is deployed again, once
#   red           the last commit reported for its failed checks
set -uo pipefail

REPO=Thunkar/eltaller-automation
RUN=eltaller-deploy
cd "$HOME" || exit 1

# The bot's token is part of the URL, so it goes in through stdin.
notify() {
  curl -fsS -m 30 --retry 5 --retry-all-errors -o /dev/null -K - \
    --form-string "chat_id=$TELEGRAM_CHAT_ID" --form-string "text=$1" \
    <<<"url = \"https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/sendMessage\"" ||
    echo "could not reach Telegram: $1" >&2
}

# The result of the Validate workflow for a commit: success, failure, …
# Empty until it ends.
checks() {
  curl -fsS -m 30 "https://api.github.com/repos/$REPO/actions/workflows/main.yaml/runs?event=push&head_sha=$1" |
    jq -r '.workflow_runs[0] | select(.status == "completed") | .conclusion'
}

checkout() {
  [[ -d repo ]] || git clone -q "https://github.com/$REPO.git" repo || return
  git -C repo fetch -q origin main && git -C repo checkout -qf --detach "$1" && git -C repo clean -qfdx
}

look() {
  [[ "$(docker inspect -f '{{.State.Running}}' $RUN 2>/dev/null)" == true ]] && return
  local sha short result
  sha="$(git ls-remote "https://github.com/$REPO.git" refs/heads/main | cut -f1)"
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || return
  [[ -e again || "$sha" != "$(cat done 2>/dev/null)" ]] || return
  short="${sha:0:7}"
  result="$(checks "$sha")" || return
  [[ -n "$result" ]] || return
  if [[ "$result" != success ]]; then
    # Keep looking: someone can run the failed checks again.
    [[ "$sha" == "$(cat red 2>/dev/null)" ]] && return
    notify "Not deployed: the checks of $short did not pass ($result). https://github.com/$REPO/commit/$sha"
    echo "$sha" >red
    return
  fi
  checkout "$sha" || return
  if [[ ! -e again && "$(repo/scripts/deployed-commit.sh)" == "$(cat "$NAS_STACK_DIR/homeassistant/.deployed-commit")" ]]; then
    echo "$short changes nothing on the NAS"
    echo "$sha" >done
    return
  fi
  echo "deploying $short"
  rm -f again
  docker rm -f $RUN >/dev/null 2>&1
  # Built from the new commit, which may need new tools.
  if ! { docker build -q -t $RUN repo/deployer &&
    docker run -d --name $RUN --volumes-from deployer --user "$(id -u):$(id -g)" --group-add "$NAS_DOCKER_GID" \
      --cap-drop ALL --security-opt no-new-privileges:true \
      -e HOME -e TMPDIR -e TZ -e NAS_STACK_DIR -e TELEGRAM_BOT_TOKEN -e TELEGRAM_CHAT_ID $RUN run "$sha"; }; then
    echo "$sha" >done
    notify "The deploy of $short could not start. See: docker logs deployer"
  fi
}

# Replace the value of every secret in stdin.
conceal() {
  python3 -c '
import os, sys
text = sys.stdin.read()
for line in open("repo/config/secrets.env"):
    value = os.environ.get(line.partition("=")[0], "")
    for part in {value, *value.splitlines()}:
        if len(part) > 5:
            text = text.replace(part, "<concealed>")
print(text, end="")'
}

run() {
  local sha="$1" subject log rc
  rm -rf "${TMPDIR:?}" && mkdir -p "$TMPDIR"
  log="$TMPDIR/deploy.log"
  subject="$(git -C repo log -1 --format='%h %s')"
  NAS_LOCAL=1 ELTALLER_SECRETS="$HOME/secrets.env" timeout 45m repo/scripts/deploy.sh 2>&1 | tee "$log"
  rc=$?
  set -a
  source secrets.env
  set +a
  if [[ $rc == 0 ]]; then
    notify "Deployed $subject$(sed -n '/^warning: Home Assistant/,$p' "$log" | conceal | tail -c 1500 | sed '1s/^/\n\n/')"
  else
    notify "The deploy of $subject failed:

$(tail -n 25 "$log" | conceal | tail -c 3000)"
  fi
  echo "$sha" >done
  return $rc
}

case "${1:-}" in
  watch)
    trap 'exit 0' TERM INT
    # GitHub allows 60 anonymous API requests an hour.
    while true; do
      look
      sleep 120 & wait $!
    done
    ;;
  run) run "$2" ;;
  *) echo "usage: $0 watch | run <sha>" >&2; exit 2 ;;
esac
