# Run commands on the NAS. Source it after scripts/lib/env.sh:
#
#   nas "<command>"     over ssh, or directly when NAS_LOCAL=1: then this
#                       already runs on the NAS (deployer/deployer.sh)
DOCKER=/usr/local/bin/docker # Synology keeps docker out of the ssh PATH

nas() {
  if [[ "${NAS_LOCAL:-}" == 1 ]]; then
    bash -c "$*"
  else
    # Without ssh's warnings about the NAS's old key exchange.
    ssh -o BatchMode=yes "$NAS_SSH_USER@$NAS_HOST" "$@" \
      2> >(grep -vE 'post-quantum|store now, decrypt later|server may need to be upgraded|openssh.com/pq' >&2)
  fi
}
