#!/usr/bin/env bash
# Copy a local file to a remote host directory via scp.
set -euo pipefail

if [[ $# -lt 3 ]]; then
  printf 'Usage: %s <remote_dir> <local_file> <host>\n' "$0" >&2
  exit 2
fi

dir="$1"
file="$2"
host="$3"
scp "$file" "sr@${host}:/home/disk1/sr/${dir}"
