#!/usr/bin/env bash
# Check that config/ and the files that use it agree:
#
#   - config/secrets.env and config/secrets.dummy.env name the same secrets;
#   - config/secrets.env holds only 1Password references;
#   - no name is both a variable and a secret;
#   - every ${NAME} in config/templates/ and compose.yaml is defined;
#   - every ${NAME} in compose.yaml is in the compose .env template;
#   - every name defined is used by a template, compose.yaml or a script;
#   - config/devices.toml is well formed, repeats no MAC or IP, and has every
#     *_HOST address in variables.env.
#
# Needs no secrets. CI runs it.
set -euo pipefail
cd "$(dirname "$0")/.."

failed=0
fail() { echo "  $*" >&2; failed=1; }
names() { sed -nE 's/^([A-Z][A-Z0-9_]*)=.*/\1/p' "$@" | sort -u; }
placeholders() { grep -hv '^[[:space:]]*#' "$@" | grep -oE '\$\{[A-Z][A-Z0-9_]*' | cut -c3- | sort -u; }

variables="$(names config/variables.env)"
secrets="$(names config/secrets.env)"
defined="$(sort -u <<<"$variables"$'\n'"$secrets")"
templates="$(find config/templates -name '*.tmpl')"

echo "==> config/ and its users"
while read -r n; do fail "$n: in only one of secrets.env and secrets.dummy.env"; done < <(
  comm -3 <(echo "$secrets") <(names config/secrets.dummy.env) | tr -d '\t')
while read -r line; do fail "secrets.env: not a 1Password reference: ${line%%=*}"; done < <(
  grep -vE '^[[:space:]]*(#|$)' config/secrets.env | grep -vE '^[A-Z][A-Z0-9_]*="?op://' || true)
while read -r n; do fail "$n: both a variable and a secret"; done < <(
  comm -12 <(echo "$variables") <(echo "$secrets") | grep . || true)
while read -r n; do fail "$n: used but not defined in config/"; done < <(
  # shellcheck disable=SC2086 # one path per word
  comm -23 <(placeholders $templates compose.yaml) <(echo "$defined") | grep . || true)
while read -r n; do fail "$n: used in compose.yaml but missing from config/templates/.env.tmpl"; done < <(
  comm -23 <(placeholders compose.yaml) <(names config/templates/.env.tmpl) | grep . || true)
while read -r n; do
  # shellcheck disable=SC2086
  grep -qw "$n" $templates compose.yaml scripts/*.sh || fail "$n: defined but never used"
done <<<"$defined"

echo "==> config/devices.toml"
scripts/devices.py || failed=1

if [[ $failed == 1 ]]; then
  echo "config/ is INCONSISTENT" >&2
  exit 1
fi
echo "config/ OK ($(wc -l <<<"$variables") variables, $(wc -l <<<"$secrets") secrets)"
