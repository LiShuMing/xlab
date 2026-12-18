#!/usr/bin/env bash
# Install repository-local Git hooks (.githooks/) without touching global config.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOKS_DIR="${REPO_ROOT}/.githooks"

usage() {
  cat <<'EOF'
Usage: bash tools/install-hooks.sh [--check] [--chain-global]

Configures repo-local `core.hooksPath` to `.githooks` and ensures hook scripts
are executable.
  --check         Verify installation without modifying Git config.
  --chain-global  Record the host's global `core.hooksPath` (if any) into
                  repo-local `xlab.chainedGlobalHooksPath` so `.githooks/`
                  forwards to global hooks after local checks pass.

To disable later:
  git config --local --unset core.hooksPath
  git config --local --unset xlab.chainedGlobalHooksPath
EOF
}

CHECK_ONLY=0
CHAIN_GLOBAL=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h)
      usage
      exit 0
      ;;
    --check)
      CHECK_ONLY=1
      ;;
    --chain-global)
      CHAIN_GLOBAL=1
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

for hook in pre-commit commit-msg; do
  hook_path="${HOOKS_DIR}/${hook}"
  if [[ ! -f "${hook_path}" ]]; then
    echo "Missing hook script: ${hook_path}" >&2
    exit 1
  fi
done

GLOBAL_HOOKS_PATH="$(git config --global --get core.hooksPath || true)"

if [[ "${CHECK_ONLY}" -eq 1 ]]; then
  current="$(git -C "${REPO_ROOT}" config --local --get core.hooksPath || true)"
  if [[ "${current}" != ".githooks" ]]; then
    echo "Hooks not active: core.hooksPath=${current:-<unset>} (expected .githooks)" >&2
    if [[ -n "${GLOBAL_HOOKS_PATH}" ]]; then
      echo "Note: global core.hooksPath is currently set to ${GLOBAL_HOOKS_PATH}; run with --chain-global to preserve it." >&2
    fi
    exit 1
  fi
  for hook in pre-commit commit-msg; do
    if [[ ! -x "${HOOKS_DIR}/${hook}" ]]; then
      echo "Hook is not executable: ${HOOKS_DIR}/${hook}" >&2
      exit 1
    fi
  done
  chained="$(git -C "${REPO_ROOT}" config --local --get xlab.chainedGlobalHooksPath || true)"
  if [[ -n "${chained}" ]]; then
    echo "OK: repo-local Git hooks active (core.hooksPath=.githooks, chained=${chained})"
  else
    echo "OK: repo-local Git hooks active (core.hooksPath=.githooks)"
  fi
  exit 0
fi

chmod +x "${HOOKS_DIR}/pre-commit" "${HOOKS_DIR}/commit-msg"
git -C "${REPO_ROOT}" config --local core.hooksPath .githooks

if [[ "${CHAIN_GLOBAL}" -eq 1 ]]; then
  if [[ -n "${GLOBAL_HOOKS_PATH}" && "${GLOBAL_HOOKS_PATH}" != ".githooks" && "${GLOBAL_HOOKS_PATH}" != "${HOOKS_DIR}" ]]; then
    git -C "${REPO_ROOT}" config --local xlab.chainedGlobalHooksPath "${GLOBAL_HOOKS_PATH}"
    echo "Chained global hooks path recorded: ${GLOBAL_HOOKS_PATH}"
  else
    git -C "${REPO_ROOT}" config --local --unset xlab.chainedGlobalHooksPath >/dev/null 2>&1 || true
    echo "No distinct global core.hooksPath found; chaining not needed."
  fi
elif [[ -n "${GLOBAL_HOOKS_PATH}" && "${GLOBAL_HOOKS_PATH}" != ".githooks" && "${GLOBAL_HOOKS_PATH}" != "${HOOKS_DIR}" ]]; then
  echo "Notice: global core.hooksPath (${GLOBAL_HOOKS_PATH}) is overridden locally by .githooks."
  echo "Re-run with --chain-global if you want .githooks/ to forward to global hooks."
fi

echo "Installed repo-local Git hooks: core.hooksPath=.githooks"
echo "Active hooks: pre-commit (formatting + hygiene), commit-msg (Gmail identity + <=2048B)"
echo "To disable later: git config --local --unset core.hooksPath"
