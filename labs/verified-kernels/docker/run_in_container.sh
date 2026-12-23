#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOCAL_DIR="${LAB_DIR}/.local"
IMAGE_TAG="${VK_IMAGE_TAG:-xlab-verified-kernels:rattle-dev}"
WORKDIR_IN_CONTAINER="${VK_CONTAINER_WORKDIR:-/workspace/lab}"
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check|--dry-run)
      DRY_RUN=1
      shift
      ;;
    --workdir)
      WORKDIR_IN_CONTAINER="$2"
      shift 2
      ;;
    --)
      shift
      break
      ;;
    *)
      break
      ;;
  esac
done

if [[ $# -eq 0 ]]; then
  set -- bash -c 'echo "container_ready=yes"; bash --version | head -n1; ldd --version | head -n1; stat --version | head -n1; gcc --version | head -n1; rustc --version; rustup target list --installed | grep musl; ls -lh /usr/local/bin/bazel'
fi

mkdir -p \
  "${LOCAL_DIR}/container-home" \
  "${LOCAL_DIR}/bazel-cache" \
  "${LOCAL_DIR}/cargo-home" \
  "${LOCAL_DIR}/logs"

DOCKER_ARGS=(
  docker run --rm
  --user "$(id -u):$(id -g)"
  -v "${LAB_DIR}:/workspace/lab"
  -w "${WORKDIR_IN_CONTAINER}"
  -e "HOME=/workspace/lab/.local/container-home"
  -e "XDG_CACHE_HOME=/workspace/lab/.local/container-home/.cache"
  -e "BAZEL_OUTPUT_USER_ROOT=/workspace/lab/.local/bazel-cache"
  -e "RUSTUP_HOME=/usr/local/rustup"
  -e "CARGO_HOME=/workspace/lab/.local/cargo-home"
  -e "PATH=/usr/local/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
)

for proxy_var in HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy; do
  if [[ -n "${!proxy_var:-}" ]]; then
    DOCKER_ARGS+=(-e "${proxy_var}=${!proxy_var}")
  fi
done

if [[ -t 0 && -t 1 ]]; then
  DOCKER_ARGS+=(-it)
fi

DOCKER_ARGS+=("${IMAGE_TAG}" "$@")

if [[ "${DRY_RUN}" -eq 1 ]]; then
  printf '%q ' "${DOCKER_ARGS[@]}"
  printf '\n'
  exit 0
fi

exec "${DOCKER_ARGS[@]}"
