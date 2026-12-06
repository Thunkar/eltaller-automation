#!/usr/bin/env bash
# Run Terraform on terraform/ with the version pinned in terraform/Dockerfile.
#
#   scripts/terraform.sh plan
#   scripts/terraform.sh apply      then writes .secrets/backup/repository
#   scripts/terraform.sh output
#
# Needs docker, .secrets/hcloud-token (a Hetzner Console API token with read
# and write access, from the project the Storage Box is in) and the backup
# ssh key from scripts/init-secrets.sh. Without the token only `init
# -backend=false`, `validate` and `fmt` work, which is what CI runs.
set -euo pipefail
cd "$(dirname "$0")/.."

image="$(sed -n 's/^FROM //p' terraform/Dockerfile)"

env=()
if [[ -f .secrets/hcloud-token ]]; then
  HCLOUD_TOKEN="$(<.secrets/hcloud-token)"
  export HCLOUD_TOKEN
  env+=(-e HCLOUD_TOKEN)
fi
if [[ -f .secrets/backup/storagebox_ed25519.pub ]]; then
  TF_VAR_backup_ssh_public_key="$(<.secrets/backup/storagebox_ed25519.pub)"
  export TF_VAR_backup_ssh_public_key
  env+=(-e TF_VAR_backup_ssh_public_key)
fi

tf() {
  local tty=()
  [[ -t 0 && -t 1 ]] && tty=(-it)
  docker run --rm "${tty[@]}" "${env[@]}" --user "$(id -u):$(id -g)" \
    -v "$PWD:/repo" -w /repo/terraform "$image" "$@"
}

# Initialize with the backend (the state in .secrets/) unless that's done, or
# the command doesn't need it.
case "${1:-}" in
  init | validate | fmt | providers | version) ;;
  *) [[ -f terraform/.terraform/terraform.tfstate ]] || tf init -input=false >/dev/null ;;
esac
tf "$@"

if [[ "${1:-}" == apply ]]; then
  repo="$(tf output -raw restic_repository)"
  (umask 077 && echo "$repo" >.secrets/backup/repository)
  echo "Wrote .secrets/backup/repository: $repo"
fi
