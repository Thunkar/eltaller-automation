# Load this installation's variables and secrets into the environment.
# Every entry script sources this first, before it changes directory:
#
#   source "$(dirname "$0")/lib/env.sh"
#
# By default it runs the calling script again under `op run`, with
# config/variables.env and the secrets that config/secrets.env references in
# 1Password. The 1Password app asks for approval. op run also masks secret
# values in the script's output. If the file
# ~/.config/eltaller/op-service-account-token exists, op uses that token
# and asks for no approval (docs/secrets-and-variables.md).
#
#   ELTALLER_SECRETS=dummy   load config/secrets.dummy.env instead, without
#                            1Password (CI and the checks)
#   ELTALLER_SECRETS=<file>  load the secrets from this file instead: the copy
#                            that the NAS keeps (scripts/push-secrets.sh)
#   ELTALLER_NO_MASKING=1    no masking: op run then leaves the terminal to
#                            the script, for commands that ask questions
#
# It does nothing when the environment is already loaded (ELTALLER_ENV is
# set), so scripts can call each other.

if [[ -z "${ELTALLER_ENV:-}" ]]; then
  _eltaller_config="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../config" && pwd)"
  export ELTALLER_ENV=1
  if [[ -n "${ELTALLER_SECRETS:-}" ]]; then
    set -a
    source "$_eltaller_config/variables.env"
    if [[ "$ELTALLER_SECRETS" == dummy ]]; then
      source "$_eltaller_config/secrets.dummy.env"
    else
      source "$ELTALLER_SECRETS"
    fi
    set +a
  else
    command -v op >/dev/null || {
      echo "1Password CLI (op) not found: see docs/secrets-and-variables.md" >&2
      exit 1
    }
    # With a service account token on this machine, op asks for no approval.
    _eltaller_token="${XDG_CONFIG_HOME:-$HOME/.config}/eltaller/op-service-account-token"
    if [[ -z "${OP_SERVICE_ACCOUNT_TOKEN:-}" && -f "$_eltaller_token" ]]; then
      [[ "$(stat -c %a "$_eltaller_token")" == 600 ]] || {
        echo "$_eltaller_token must be mode 600: run chmod 600 on it" >&2
        exit 1
      }
      OP_SERVICE_ACCOUNT_TOKEN="$(<"$_eltaller_token")"
      export OP_SERVICE_ACCOUNT_TOKEN
    fi
    _eltaller_op=(op run --env-file "$_eltaller_config/variables.env" --env-file "$_eltaller_config/secrets.env")
    [[ -n "${ELTALLER_NO_MASKING:-}" ]] && _eltaller_op+=(--no-masking)
    exec "${_eltaller_op[@]}" -- "$0" "$@"
  fi
  unset _eltaller_config
fi
