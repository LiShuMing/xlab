#!/usr/bin/env bash
# Run a remote command on a target host via ssh.
set -euo pipefail

if [[ $# -lt 2 ]]; then
  printf 'Usage: %s <command> <host>\n' "$0" >&2
  exit 2
fi

cmd="$1"
host="$2"
# shellcheck disable=SC2029
ssh "sr@${host}" "$cmd"
