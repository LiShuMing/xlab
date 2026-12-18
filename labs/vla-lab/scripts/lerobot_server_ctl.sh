#!/usr/bin/env bash
set -euo pipefail

LEROBOT_DIR="${LEROBOT_DIR:-$HOME/xwork/lerobot}"
VENV_BIN="$LEROBOT_DIR/.venv/bin"

usage() {
  cat <<'EOF'
Usage:
  scripts/lerobot_server_ctl.sh serve <config_yaml> [task]
  scripts/lerobot_server_ctl.sh eval <policy_path> <env_type> [task] [n_episodes] [out_dir]
EOF
}

if [[ ! -d "$VENV_BIN" ]]; then
  echo "ERROR: LeRobot venv not found at $VENV_BIN (run 'make sync-lerobot' first)" >&2
  exit 1
fi

cmd="${1:-}"
case "$cmd" in
  serve)
    cfg="${2:?missing config yaml}"
    task="${3:-}"
    args=(--config_path="$cfg")
    if [[ -n "$task" ]]; then
      args+=(--sim.task="$task")
    fi
    echo "[serve] MUJOCO_GL=${MUJOCO_GL:-glfw} lerobot-env-server ${args[*]}"
    exec env MUJOCO_GL="${MUJOCO_GL:-glfw}" "$VENV_BIN/lerobot-env-server" "${args[@]}"
    ;;
  eval)
    policy="${2:?missing policy path or HF repo}"
    env_type="${3:-aloha}"
    task="${4:-}"
    episodes="${5:-5}"
    out_dir="${6:-.local/eval}"
    device="$("$VENV_BIN/python" -c 'import torch; print("cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu"))')"
    args=(
      --policy.path="$policy"
      --policy.device="$device"
      --env.type="$env_type"
      --eval.n_episodes="$episodes"
      --eval.batch_size=1
      --output_dir="$out_dir"
    )
    if [[ -n "$task" ]]; then
      args+=(--env.task="$task")
    fi
    echo "[eval] device=$device MUJOCO_GL=${MUJOCO_GL:-glfw} lerobot-eval ${args[*]}"
    exec env MUJOCO_GL="${MUJOCO_GL:-glfw}" "$VENV_BIN/lerobot-eval" "${args[@]}"
    ;;
  *)
    usage
    exit 1
    ;;
esac
