#!/usr/bin/env bash
# Install repository-local Git hooks (.githooks/) without touching global config.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOKS_DIR="${REPO_ROOT}/.githooks"

usage() {
  cat <<'EOF'
Usage: bash tools/install-hooks.sh [--check]

Configures repo-local `core.hooksPath` to `.githooks` and ensures hook scripts
are executable. Pass `--check` to verify installation without modifying Git config.
To disable later: `git config --local --unset core.hooksPath`.
EOF
}

CHECK_ONLY=0
if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  usage
  exit 0
elif [[ "${1:-}" == "--check" ]]; then
  CHECK_ONLY=1
elif [[ $# -gt 0 ]]; then
  echo "Unknown argument: $1" >&2
  usage >&2
  exit 2
fi

for hook in pre-commit commit-msg; do
  hook_path="${HOOKS_DIR}/${hook}"
  if [[ ! -f "${hook_path}" ]]; then
    echo "Missing hook script: ${hook_path}" >&2
    exit 1
  fi
done

if [[ "${CHECK_ONLY}" -eq 1 ]]; then
  current="$(git -C "${REPO_ROOT}" config --local --get core.hooksPath || true)"
  if [[ "${current}" != ".githooks" ]]; then
    echo "Hooks not active: core.hooksPath=${current:-<unset>} (expected .githooks)" >&2
    exit 1
  fi
  for hook in pre-commit commit-msg; do
    if [[ ! -x "${HOOKS_DIR}/${hook}" ]]; then
      echo "Hook is not executable: ${HOOKS_DIR}/${hook}" >&2
      exit 1
    fi
  done
  echo "OK: repo-local Git hooks active (core.hooksPath=.githooks)"
  exit 0
fi

chmod +x "${HOOKS_DIR}/pre-commit" "${HOOKS_DIR}/commit-msg"
git -C "${REPO_ROOT}" config --local core.hooksPath .githooks

echo "Installed repo-local Git hooks: core.hooksPath=.githooks"
echo "Active hooks: pre-commit (formatting + hygiene), commit-msg (Gmail identity + <=2048B)"
echo "To disable later: git config --local --unset core.hooksPath"
