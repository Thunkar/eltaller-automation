#!/usr/bin/env bash
# Run Terraform on terraform/ with the version pinned in terraform/Dockerfile.
#
#   scripts/terraform.sh plan
#   scripts/terraform.sh apply      then stores the repository location in 1Password
#   scripts/terraform.sh output
#
# The state holds the Storage Box's password, so it lives in 1Password: the
# Document terraform-state in the eltaller vault. Each run downloads it into
# a temporary directory, and uploads it again if the run changed it. A lock
# keeps two runs from overwriting each other's state.
#
# Needs docker and the 1Password CLI. With ELTALLER_SECRETS=dummy (CI) there
# is no token and no state: only `init -backend=false`, `validate` and `fmt`
# work.
set -euo pipefail
export ELTALLER_NO_MASKING=1 # apply asks for confirmation
source "$(dirname "$0")/lib/env.sh"
cd "$(dirname "$0")/.."

image="$(sed -n 's/^FROM //p' terraform/Dockerfile)"
export HCLOUD_TOKEN="$HETZNER_API_TOKEN"
export TF_VAR_backup_ssh_public_key="$BACKUP_SSH_PUBLIC_KEY"
export TF_VAR_storage_box_type="$HETZNER_STORAGE_BOX_TYPE"
export TF_VAR_location="$HETZNER_LOCATION"

state="$(mktemp -d)"
trap 'rm -rf "$state"' EXIT

tf() {
  local tty=()
  [[ -t 0 && -t 1 ]] && tty=(-it)
  docker run --rm "${tty[@]}" --user "$(id -u):$(id -g)" \
    -e HCLOUD_TOKEN -e TF_VAR_backup_ssh_public_key -e TF_VAR_storage_box_type -e TF_VAR_location \
    -v "$PWD:/repo" -v "$state:/state" -w /repo/terraform "$image" "$@"
}

# Writes go through the 1Password app, which asks for approval: the service
# account token, if there is one, can only read (docs/secrets-and-variables.md).
op_write() { env -u OP_SERVICE_ACCOUNT_TOKEN op "$@"; }

real=0
[[ "${ELTALLER_SECRETS:-}" != dummy ]] && real=1
doc=(terraform-state --vault eltaller)

if [[ $real == 1 ]]; then
  mkdir -p terraform/.terraform
  exec 9>terraform/.terraform/eltaller-state.lock
  flock -n 9 || { echo "another scripts/terraform.sh is running" >&2; exit 1; }
  if op item get "${doc[@]}" >/dev/null 2>&1; then
    op document get "${doc[@]}" --out-file "$state/terraform.tfstate" >/dev/null
  fi
fi
before="$(sha256sum "$state/terraform.tfstate" 2>/dev/null || true)"

# Initialize unless that's done, or the command doesn't need it.
case "${1:-}" in
  init | validate | fmt | providers | version) ;;
  *) [[ -f terraform/.terraform/terraform.tfstate ]] || tf init -input=false >/dev/null ;;
esac
tf "$@" && rc=0 || rc=$?

# Save the state even if the command failed: a failed apply can still have
# created resources.
if [[ $real == 1 && -f "$state/terraform.tfstate" ]] &&
  [[ "$(sha256sum "$state/terraform.tfstate")" != "$before" ]]; then
  if [[ -n "$before" ]]; then
    saved="$(op_write document edit "${doc[@]}" "$state/terraform.tfstate" >/dev/null && echo 1 || true)"
  else
    saved="$(op_write document create "$state/terraform.tfstate" --vault eltaller \
      --title terraform-state --file-name terraform.tfstate >/dev/null && echo 1 || true)"
  fi
  if [[ "$saved" == 1 ]]; then
    echo "Saved the Terraform state to 1Password (terraform-state)."
  else
    (umask 077 && cp "$state/terraform.tfstate" terraform/.terraform/terraform.tfstate.unsaved)
    echo "Could not save the Terraform state to 1Password. It is in" >&2
    echo "terraform/.terraform/terraform.tfstate.unsaved: upload it as terraform-state." >&2
    exit 1
  fi
fi

if [[ $real == 1 && $rc == 0 && "${1:-}" == apply ]]; then
  repo="$(tf output -raw restic_repository)"
  if [[ "$repo" != "$BACKUP_REPOSITORY" ]]; then
    op_write item edit backup --vault eltaller "repository[text]=$repo" >/dev/null
    echo "Stored the restic repository in 1Password (backup/repository): $repo"
  fi
fi
exit $rc
