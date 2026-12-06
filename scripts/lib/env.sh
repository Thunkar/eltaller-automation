# Load this installation's variables and secrets into the environment.
# Every entry script sources this first, before it changes directory:
#
#   source "$(dirname "$0")/lib/env.sh"
#
# By default it runs the calling script again under `op run`, with
# config/variables.env and the secrets that config/secrets.env references in
# 1Password. The 1Password app asks for approval. op run also masks secret
# values in the script's output.
#
#   ELTALLER_SECRETS=dummy   load config/secrets.dummy.env instead, without
#                            1Password (CI and the checks)
#   ELTALLER_NO_MASKING=1    no masking: op run then leaves the terminal to
#                            the script, for commands that ask questions
#
# It does nothing when the environment is already loaded (ELTALLER_ENV is
# set), so scripts can call each other.

if [[ -z "${ELTALLER_ENV:-}" ]]; then
  _eltaller_config="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../config" && pwd)"
  export ELTALLER_ENV=1
  if [[ "${ELTALLER_SECRETS:-}" == dummy ]]; then
    set -a
    source "$_eltaller_config/variables.env"
    source "$_eltaller_config/secrets.dummy.env"
    set +a
  else
    command -v op >/dev/null || {
      echo "1Password CLI (op) not found: see docs/secrets-and-variables.md" >&2
      exit 1
    }
    _eltaller_op=(op run --env-file "$_eltaller_config/variables.env" --env-file "$_eltaller_config/secrets.env")
    [[ -n "${ELTALLER_NO_MASKING:-}" ]] && _eltaller_op+=(--no-masking)
    exec "${_eltaller_op[@]}" -- "$0" "$@"
  fi
  unset _eltaller_config
fi
