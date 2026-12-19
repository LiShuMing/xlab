#!/usr/bin/env bash
# Unified user-local dependency & linter installer for xlab (Linux x86_64/arm64 & macOS).
# Installs user-local tools into $XLAB_TOOLS_BIN (~/.local/bin) with no sudo or shell-profile edits.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS_BIN="${XLAB_TOOLS_BIN:-$HOME/.local/bin}"
DRY_RUN=0
FORCE=0
WITH_LEARNING=0

SHELLCHECK_VERSION="0.10.0"
GOLANGCI_LINT_VERSION="2.15.0"
CLANG_FORMAT_VERSION="18.1.8"
JDK_HOME_TARGET="${XLAB_JDK_HOME:-$HOME/.local/opt/jdk-21}"

usage() {
  cat <<'EOF'
Usage: bash tools/setup_tools.sh [options] <target>...

Targets:
  linters         Install shellcheck, golangci-lint, clang-format, and ruff into $XLAB_TOOLS_BIN
  submodules      Initialize pinned cc/thirdparty/{googletest,benchmark} Git submodules
  learning        Install isolated OCaml 5.5.2 + Dune + Lean 4.35.0 via tools/setup-learning.sh
  all             Run linters + submodules (add --with-learning to also bootstrap OCaml/Lean 4)
  shellcheck      Install shellcheck (prefers uv shellcheck-py, falls back to static release tarball)
  golangci-lint   Install golangci-lint v2 (prefers go install, falls back to static release tarball)
  clang-format    Install clang-format via uv tool / pipx / pip --user
  ruff            Install pinned ruff version from tools/modules.toml
  ocaml           Install isolated OCaml + Dune via tools/setup-learning.sh ocaml
  lean4           Install isolated Lean 4 + Lake via tools/setup-learning.sh lean4
  jdk             Install user-local Temurin JDK 21 LTS into $XLAB_JDK_HOME (~/.local/opt/jdk-21)

Options:
  --prefix <dir>    Target bin directory (default: $XLAB_TOOLS_BIN or ~/.local/bin)
  --dry-run         Print planned commands without downloading or modifying files
  --force           Reinstall tools even if already present in target prefix
  --with-learning   Include OCaml/Lean 4 when running the `all` target
  -h, --help        Show this help text
EOF
}

log() {
  printf '[setup_tools] %s\n' "$*"
}

die() {
  printf '[setup_tools] ERROR: %s\n' "$*" >&2
  exit 1
}

run_cmd() {
  printf '+ %s\n' "$*"
  if [[ "$DRY_RUN" == "1" ]]; then
    return 0
  fi
  "$@"
}

detect_platform() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"
  case "$os" in
    Linux)  HOST_OS="linux" ;;
    Darwin) HOST_OS="darwin" ;;
    *)      die "Unsupported OS: $os (expected Linux or Darwin)" ;;
  esac
  case "$arch" in
    x86_64|amd64)  HOST_ARCH="x86_64"; GO_ARCH="amd64" ;;
    aarch64|arm64) HOST_ARCH="aarch64"; GO_ARCH="arm64" ;;
    *)             die "Unsupported arch: $arch" ;;
  esac
}

find_uv() {
  if command -v uv >/dev/null 2>&1; then
    command -v uv
  elif [[ -x "$HOME/.local/bin/uv" ]]; then
    printf '%s\n' "$HOME/.local/bin/uv"
  fi
}

find_go() {
  if command -v go >/dev/null 2>&1; then
    command -v go
  elif [[ -x "$HOME/go-sdk/bin/go" ]]; then
    printf '%s\n' "$HOME/go-sdk/bin/go"
  fi
}

pinned_ruff_version() {
  python3 "$REPO_ROOT/tools/ci_scope.py" --ruff-version 2>/dev/null || printf '0.17.6\n'
}

ensure_bin_dir() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf '+ mkdir -p %s\n' "$TOOLS_BIN"
    return 0
  fi
  mkdir -p "$TOOLS_BIN"
}

install_uv_tool() {
  local pkg_name="$1" pkg_spec="$2" bin_name="$3"
  if [[ "$FORCE" == "0" && -x "$TOOLS_BIN/$bin_name" ]]; then
    log "${bin_name} already present at $TOOLS_BIN/$bin_name (use --force to reinstall)"
    return 0
  fi
  ensure_bin_dir
  local uv_bin
  uv_bin="$(find_uv || true)"
  log "Installing ${pkg_spec} -> ${TOOLS_BIN}/${bin_name}"
  if [[ -n "$uv_bin" ]]; then
    local -a extra=()
    if [[ "$FORCE" == "1" ]]; then
      extra+=(--force)
    fi
    if [[ "$DRY_RUN" == "1" ]]; then
      printf '+ UV_TOOL_BIN_DIR=%s %s tool install %s%s\n' \
        "$TOOLS_BIN" "$uv_bin" "${extra[*]:+${extra[*]} }" "$pkg_spec"
      return 0
    fi
    UV_TOOL_BIN_DIR="$TOOLS_BIN" "$uv_bin" tool install ${extra[@]+"${extra[@]}"} "$pkg_spec"
  elif command -v pipx >/dev/null 2>&1; then
    run_cmd env PIPX_BIN_DIR="$TOOLS_BIN" pipx install --force "$pkg_spec"
  else
    run_cmd python3 -m pip install --user "$pkg_spec"
  fi
  if [[ "$DRY_RUN" == "0" && -x "$TOOLS_BIN/$bin_name" ]]; then
    "$TOOLS_BIN/$bin_name" --version | sed -n '1,2p'
  elif [[ "$DRY_RUN" == "0" ]]; then
    log "Installed ${pkg_name}; verify ${bin_name} is on PATH."
  fi
}

install_shellcheck() {
  if [[ "$FORCE" == "0" && -x "$TOOLS_BIN/shellcheck" ]]; then
    log "shellcheck already present at $TOOLS_BIN/shellcheck (use --force to reinstall)"
    return 0
  fi
  local uv_bin
  uv_bin="$(find_uv || true)"
  if [[ -n "$uv_bin" ]]; then
    install_uv_tool "shellcheck-py" "shellcheck-py" "shellcheck"
    return 0
  fi
  ensure_bin_dir
  local url="https://github.com/koalaman/shellcheck/releases/download/v${SHELLCHECK_VERSION}/shellcheck-v${SHELLCHECK_VERSION}.${HOST_OS}.${HOST_ARCH}.tar.xz"
  log "Installing shellcheck v${SHELLCHECK_VERSION} -> ${TOOLS_BIN}/shellcheck"
  if [[ "$DRY_RUN" == "1" ]]; then
    printf '+ curl -fsSL %s | tar -xJ && install -m 755 shellcheck %s/shellcheck\n' \
      "$url" "$TOOLS_BIN"
    return 0
  fi
  local tmpdir
  tmpdir="$(mktemp -d)"
  trap 'rm -rf -- "$tmpdir"' RETURN
  curl --fail --location --retry 2 --connect-timeout 15 --max-time 300 \
    --output "$tmpdir/shellcheck.tar.xz" "$url"
  tar -xJf "$tmpdir/shellcheck.tar.xz" -C "$tmpdir"
  install -m 755 "$tmpdir/shellcheck-v${SHELLCHECK_VERSION}/shellcheck" "$TOOLS_BIN/shellcheck"
  "$TOOLS_BIN/shellcheck" --version | sed -n '1,2p'
}

install_golangci_lint() {
  if [[ "$FORCE" == "0" && -x "$TOOLS_BIN/golangci-lint" ]]; then
    log "golangci-lint already present at $TOOLS_BIN/golangci-lint (use --force to reinstall)"
    return 0
  fi
  ensure_bin_dir
  local go_bin
  go_bin="$(find_go || true)"
  if [[ -n "$go_bin" ]]; then
    log "Installing golangci-lint v2 via go install -> ${TOOLS_BIN}/golangci-lint"
    if [[ "$DRY_RUN" == "1" ]]; then
      printf '+ GOBIN=%s %s install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v%s\n' \
        "$TOOLS_BIN" "$go_bin" "$GOLANGCI_LINT_VERSION"
      return 0
    fi
    if GOBIN="$TOOLS_BIN" "$go_bin" install \
      "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v${GOLANGCI_LINT_VERSION}"; then
      "$TOOLS_BIN/golangci-lint" --version | head -n 1
      return 0
    fi
    log "go install failed for v${GOLANGCI_LINT_VERSION}; falling back to release tarball"
  fi
  local url="https://github.com/golangci/golangci-lint/releases/download/v${GOLANGCI_LINT_VERSION}/golangci-lint-${GOLANGCI_LINT_VERSION}-${HOST_OS}-${GO_ARCH}.tar.gz"
  log "Installing golangci-lint v${GOLANGCI_LINT_VERSION} -> ${TOOLS_BIN}/golangci-lint"
  if [[ "$DRY_RUN" == "1" ]]; then
    printf '+ curl -fsSL %s | tar -xz && install -m 755 golangci-lint %s/golangci-lint\n' \
      "$url" "$TOOLS_BIN"
    return 0
  fi
  local tmpdir
  tmpdir="$(mktemp -d)"
  trap 'rm -rf -- "$tmpdir"' RETURN
  curl --fail --location --retry 2 --connect-timeout 15 --max-time 300 \
    --output "$tmpdir/golangci-lint.tar.gz" "$url"
  tar -xzf "$tmpdir/golangci-lint.tar.gz" -C "$tmpdir"
  install -m 755 \
    "$tmpdir/golangci-lint-${GOLANGCI_LINT_VERSION}-${HOST_OS}-${GO_ARCH}/golangci-lint" \
    "$TOOLS_BIN/golangci-lint"
  "$TOOLS_BIN/golangci-lint" --version | head -n 1
}

install_clang_format() {
  install_uv_tool "clang-format" "clang-format==${CLANG_FORMAT_VERSION}" "clang-format"
}

install_ruff() {
  local ruff_ver
  ruff_ver="$(pinned_ruff_version)"
  install_uv_tool "ruff" "ruff==${ruff_ver}" "ruff"
}

install_submodules() {
  log "Initializing pinned C++ submodules (googletest + benchmark)"
  local -a git_args=(-C "$REPO_ROOT")
  if [[ "${XLAB_GIT_PROTOCOL_V0:-0}" == "1" ]]; then
    git_args+=(-c protocol.version=0)
  fi
  if [[ "${XLAB_GIT_USE_SSH:-0}" == "1" ]]; then
    git_args+=(-c 'url.git@github.com:.insteadOf=https://github.com/')
  fi
  run_cmd git "${git_args[@]}" submodule update --init -- \
    cc/thirdparty/googletest cc/thirdparty/benchmark
}

install_learning() {
  local target="$1"
  log "Delegating ${target} toolchain setup to tools/setup-learning.sh"
  run_cmd bash "$REPO_ROOT/tools/setup-learning.sh" "$target"
}

install_jdk() {
  if [[ "$FORCE" == "0" && -x "$JDK_HOME_TARGET/bin/javac" ]]; then
    log "JDK already present at $JDK_HOME_TARGET (use --force to reinstall)"
    return 0
  fi
  local adopt_os="$HOST_OS" adopt_arch="$HOST_ARCH"
  if [[ "$adopt_os" == "darwin" ]]; then
    adopt_os="mac"
  fi
  if [[ "$adopt_arch" == "x86_64" ]]; then
    adopt_arch="x64"
  fi
  local url="${XLAB_ADOPTIUM_URL:-https://api.adoptium.net/v3/binary/latest/21/ga/${adopt_os}/${adopt_arch}/jdk/hotspot/normal/eclipse}"
  log "Installing Temurin JDK 21 LTS -> ${JDK_HOME_TARGET}"
  if [[ "$DRY_RUN" == "1" ]]; then
    printf '+ mkdir -p %s && curl -fsSL %s | tar -xz --strip-components=1 -C %s\n' \
      "$JDK_HOME_TARGET" "$url" "$JDK_HOME_TARGET"
    return 0
  fi
  local tmpdir
  tmpdir="$(mktemp -d)"
  trap 'rm -rf -- "$tmpdir"' RETURN
  curl --fail --location --retry 2 --connect-timeout 15 --max-time 600 \
    --output "$tmpdir/jdk21.tar.gz" "$url"
  mkdir -p "$JDK_HOME_TARGET"
  tar -xzf "$tmpdir/jdk21.tar.gz" --strip-components=1 -C "$JDK_HOME_TARGET"
  "$JDK_HOME_TARGET/bin/javac" -version
}

TARGETS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix)
      [[ $# -ge 2 ]] || { usage >&2; exit 2; }
      TOOLS_BIN="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --with-learning)
      WITH_LEARNING=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      printf 'Unknown option: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
    *)
      TARGETS+=("$1")
      shift
      ;;
  esac
done

if [[ "${#TARGETS[@]}" -eq 0 ]]; then
  usage >&2
  exit 2
fi

detect_platform

for target in "${TARGETS[@]}"; do
  case "$target" in
    linters)
      install_shellcheck
      install_golangci_lint
      install_clang_format
      install_ruff
      ;;
    submodules)
      install_submodules
      ;;
    learning)
      install_learning all
      ;;
    ocaml|lean4)
      install_learning "$target"
      ;;
    jdk)
      install_jdk
      ;;
    shellcheck)
      install_shellcheck
      ;;
    golangci-lint)
      install_golangci_lint
      ;;
    clang-format)
      install_clang_format
      ;;
    ruff)
      install_ruff
      ;;
    all)
      install_shellcheck
      install_golangci_lint
      install_clang_format
      install_ruff
      install_submodules
      if [[ "$WITH_LEARNING" == "1" ]]; then
        install_learning all
      else
        log "Skipped OCaml/Lean 4 bootstrap (pass --with-learning or run: bash tools/setup_tools.sh learning)"
      fi
      ;;
    *)
      printf 'Unknown target: %s\n' "$target" >&2
      usage >&2
      exit 2
      ;;
  esac
done

log "Done. Ensure ${TOOLS_BIN} is on PATH and run: python3 tools/check_toolchains.py"
