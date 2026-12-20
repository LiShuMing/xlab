#!/usr/bin/env bash
set -euo pipefail

LEROBOT_DIR="${LEROBOT_DIR:-$HOME/xwork/lerobot}"
OPENVLA_DIR="${OPENVLA_DIR:-$HOME/xwork/openvla}"
LEROBOT_REPO="${LEROBOT_REPO:-https://github.com/huggingface/lerobot.git}"
OPENVLA_REPO="${OPENVLA_REPO:-https://github.com/openvla/openvla.git}"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"

usage() {
  cat <<'EOF'
Usage: scripts/setup.sh [--check | --clone | --pull | --sync-lerobot | --sync-openvla | --all]

Options:
  --check         检查宿主工具链、GPU/MPS、两仓提交与 .venv 状态
  --clone         只浅克隆 lerobot 与 openvla 主干（--depth 1 --single-branch）
  --pull          快进拉取两仓主干最新提交
  --sync-lerobot  基于 uv.lock 构建 lerobot 仿真与 VLA 隔离虚拟环境
  --sync-openvla  在 OPENVLA_DIR 下用 uv 构建轻量 Python 3.10 调试环境（跳过 tensorflow/flash-attn）
  --all           依次执行 --clone + --sync-lerobot + --sync-openvla + --check
EOF
}

clone_shallow() {
  local url="$1"
  local dst="$2"
  if [[ -d "$dst/.git" ]]; then
    echo "[skip] already cloned: $dst ($(git -C "$dst" log -1 --oneline))"
  else
    mkdir -p "$(dirname "$dst")"
    echo "[clone] $url -> $dst (single-branch, depth=1)"
    git clone --depth 1 --single-branch "$url" "$dst"
  fi
}

pull_shallow() {
  local dst="$1"
  if [[ ! -d "$dst/.git" ]]; then
    echo "[warn] missing repo: $dst (run --clone first)"
    return 1
  fi
  local branch
  branch="$(git -C "$dst" branch --show-current)"
  echo "[pull] $dst ($branch)"
  git -C "$dst" fetch --depth 1 origin "$branch"
  git -C "$dst" merge --ff-only "origin/$branch"
  git -C "$dst" log -1 --oneline
}

sync_lerobot() {
  if [[ ! -d "$LEROBOT_DIR/.git" ]]; then
    echo "ERROR: LEROBOT_DIR not found: $LEROBOT_DIR (run --clone first)" >&2
    exit 1
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "ERROR: uv not found in PATH" >&2
    exit 1
  fi

  local extras=(
    --extra aloha
    --extra pusht
    --extra metaworld
    --extra smolvla
    --extra pi
    --extra diffusion
    --extra evaluation
    --extra remote
  )
  if [[ "$(uname -s)" == "Linux" ]]; then
    extras+=(--extra libero)
  fi

  echo "[sync] uv sync --frozen --python $PYTHON_VERSION ${extras[*]} (in $LEROBOT_DIR)"
  (cd "$LEROBOT_DIR" && uv sync --frozen --python "$PYTHON_VERSION" "${extras[@]}")
}

sync_openvla() {
  if [[ ! -d "$OPENVLA_DIR/.git" ]]; then
    echo "ERROR: OPENVLA_DIR not found: $OPENVLA_DIR (run --clone first)" >&2
    exit 1
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "ERROR: uv not found in PATH" >&2
    exit 1
  fi

  local openvla_py_ver="${OPENVLA_PYTHON_VERSION:-3.10}"
  echo "[sync] creating lightweight OpenVLA .venv (Python $openvla_py_ver) in $OPENVLA_DIR"
  uv venv --python "$openvla_py_ver" "$OPENVLA_DIR/.venv"
  uv pip install --python "$OPENVLA_DIR/.venv/bin/python" \
    "torch>=2.2.0,<2.5.0" "torchvision>=0.17.0,<0.20.0" \
    "transformers==4.40.1" "tokenizers==0.19.1" "timm==0.9.10" \
    "draccus==0.8.0" "einops" "pillow" "numpy<2" "rich" \
    "sentencepiece==0.1.99" "huggingface_hub<0.26" "accelerate>=0.25.0" \
    "peft==0.11.1" "json-numpy" "jsonlines" "setuptools"
  uv pip install --python "$OPENVLA_DIR/.venv/bin/python" --no-deps --no-build-isolation -e "$OPENVLA_DIR"
}

check_env() {
  echo "=== Host ==="
  uname -a
  echo "=== Tooling ==="
  for bin in git uv ffmpeg cmake pkg-config; do
    printf "  %-12s: %s\n" "$bin" "$(command -v "$bin" || echo 'NOT FOUND')"
  done
  echo "=== Repos ==="
  for pair in "lerobot:$LEROBOT_DIR" "openvla:$OPENVLA_DIR"; do
    local name="${pair%%:*}"
    local dir="${pair#*:}"
    if [[ -d "$dir/.git" ]]; then
      printf "  %-12s: %s [%s] %s\n" \
        "$name" "$dir" "$(git -C "$dir" branch --show-current)" "$(git -C "$dir" log -1 --oneline)"
    else
      printf "  %-12s: MISSING (%s)\n" "$name" "$dir"
    fi
  done
  echo "=== LeRobot Venv ==="
  if [[ -x "$LEROBOT_DIR/.venv/bin/python" ]]; then
    "$LEROBOT_DIR/.venv/bin/python" - <<'PY'
import sys, torch, mujoco, lerobot
device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
print(f"  python={sys.version.split()[0]} lerobot={lerobot.__version__} torch={torch.__version__} device={device} mujoco={mujoco.__version__}")
PY
  else
    echo "  NOT READY ($LEROBOT_DIR/.venv/bin/python missing)"
  fi
  echo "=== OpenVLA Lightweight Venv ==="
  if [[ -x "$OPENVLA_DIR/.venv/bin/python" ]]; then
    "$OPENVLA_DIR/.venv/bin/python" - <<'PY'
import sys, timm, torch, transformers
device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
print(f"  python={sys.version.split()[0]} torch={torch.__version__} device={device} transformers={transformers.__version__} timm={timm.__version__}")
PY
  else
    echo "  NOT READY ($OPENVLA_DIR/.venv/bin/python missing; run 'make sync-openvla')"
  fi
}

if [[ $# -eq 0 ]]; then
  usage
  exit 1
fi

case "$1" in
  --check) check_env ;;
  --clone)
    clone_shallow "$LEROBOT_REPO" "$LEROBOT_DIR"
    clone_shallow "$OPENVLA_REPO" "$OPENVLA_DIR"
    ;;
  --pull)
    pull_shallow "$LEROBOT_DIR"
    pull_shallow "$OPENVLA_DIR"
    ;;
  --sync-lerobot) sync_lerobot ;;
  --sync-openvla) sync_openvla ;;
  --all)
    clone_shallow "$LEROBOT_REPO" "$LEROBOT_DIR"
    clone_shallow "$OPENVLA_REPO" "$OPENVLA_DIR"
    sync_lerobot
    sync_openvla
    check_env
    ;;
  -h|--help) usage ;;
  *)
    echo "Unknown option: $1" >&2
    usage
    exit 1
    ;;
esac
