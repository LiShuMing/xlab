SHELL := /bin/bash

LEROBOT_DIR ?= $(HOME)/xwork/lerobot
OPENVLA_DIR ?= $(HOME)/xwork/openvla
LEROBOT_PY  ?= $(LEROBOT_DIR)/.venv/bin/python
OPENVLA_PY  ?= $(OPENVLA_DIR)/.venv/bin/python
MUJOCO_GL   ?= $(shell uname -s | grep -q Darwin && echo glfw || echo egl)
LOCAL_DIR   := .local

ENV         ?= all
STEPS       ?= 30
POLICY      ?=
TASK        ?=
EPISODES    ?= 5
TOPIC       ?= t1

.PHONY: help doctor check-env clone pull sync-lerobot sync-openvla smoke-sim bench-latency openvla-anatomy openvla-flow openvla-topic openvla-study lerobot-train lerobot-train-buggy lerobot-ablation lerobot-videos lerobot-fm-train lerobot-fm-ablation lerobot-fm-diag lerobot-fm-videos blackbox-demo blackbox-compare eval-policy serve-env clean

help:
	@echo "vla-lab targets (LEROBOT_DIR=$(LEROBOT_DIR), OPENVLA_DIR=$(OPENVLA_DIR)):"
	@echo "  make doctor / check-env                   # 体检 Python/uv/GPU/MuJoCo 与两仓状态"
	@echo "  make clone                                # 浅克隆 lerobot 与 openvla 主干（跳过已有目录）"
	@echo "  make pull                                 # 拉取 lerobot 与 openvla 最新主干提交"
	@echo "  make sync-lerobot                         # 在 LEROBOT_DIR 下用 uv sync 构建仿真+VLA 隔离环境"
	@echo "  make sync-openvla                         # 在 OPENVLA_DIR 下用 uv 构建轻量 Python 3.10 调试环境"
	@echo "  make openvla-flow                         # 运行 OpenVLA 0->1 全景零下载调试脚本（4 步张量流）"
	@echo "  make openvla-topic [TOPIC=t1..t6]         # 运行 OpenVLA 指定专题离线实验脚本"
	@echo "  make openvla-study                        # 一键运行 OpenVLA 全部 6 专题实验并输出汇总 (-> .local/)"
	@echo "  make lerobot-train [STEPS=7000]           # LeRobot 专题 1: PushT Keypoints Diffusion EMA 训练 (-> .local/topic01/)"
	@echo "  make lerobot-train-buggy [STEPS=3000]     # LeRobot 专题 1: 复现漏配 ENV 归一化对照组 (-> .local/topic01/)"
	@echo "  make lerobot-ablation [EPISODES=20]       # LeRobot 专题 1: 16 组 DDPM/DDIM 步数 + Action Chunk 视野消融"
	@echo "  make lerobot-videos                       # LeRobot 专题 1: 导出 seed 1000..1005 高清对比回放 MP4"
	@echo "  make lerobot-fm-train [STEPS=7000]        # LeRobot 专题 2: 同底座 Flow Matching EMA 训练 (-> .local/topic02_fm/)"
	@echo "  make lerobot-fm-ablation [EPISODES=20]    # LeRobot 专题 2: Euler 步数 + Action Chunk 消融及与 DDIM 横向对比"
	@echo "  make lerobot-fm-diag [EPISODES=20]        # LeRobot 专题 2: 60 回合跨 RNG 稳定性 + 噪声发散度 + x1=0 诊断"
	@echo "  make lerobot-fm-videos                    # LeRobot 专题 2: 导出 FM-2 / FM-10 (seed 1000..1005) 对比回放 MP4"
	@echo "  make smoke-sim [ENV=all|aloha|pusht|metaworld] [STEPS=30]"
	@echo "                                            # 运行 LeRobot 仿真闭环冒烟并导出实测录像 (-> .local/)"
	@echo "  make bench-latency [ENV=aloha]            # 延迟注入与 Action Chunking 抖动微实验 (-> .local/)"
	@echo "  make openvla-anatomy                      # OpenVLA 256-bin 动作离散化误差实测 + 两代 VLA 源码对照"
	@echo "  make blackbox-demo                        # MuJoCo 六维接触力仿真 -> Parquet+MP4 黑匣子录制与异常切片检索"
	@echo "  make blackbox-compare                     # 纯位控盲打 vs 500Hz 恒力导纳双臂对拍 + 并排 HUD 录像与对比报告"
	@echo "  make eval-policy POLICY=<repo_or_dir> ENV=<aloha|pusht|metaworld|libero> [TASK=...] [EPISODES=5]"
	@echo "                                            # 调用 lerobot-eval 评测指定策略权重"
	@echo "  make serve-env CONFIG=<yaml> [TASK=...]   # 启动 LeRobot Zenoh 远程仿真环境服务端"
	@echo "  make clean                                # 清理本 lab .local/ 生成报告与视频"

doctor: check-env

check-env:
	LEROBOT_DIR="$(LEROBOT_DIR)" OPENVLA_DIR="$(OPENVLA_DIR)" bash scripts/setup.sh --check

clone:
	LEROBOT_DIR="$(LEROBOT_DIR)" OPENVLA_DIR="$(OPENVLA_DIR)" bash scripts/setup.sh --clone

pull:
	LEROBOT_DIR="$(LEROBOT_DIR)" OPENVLA_DIR="$(OPENVLA_DIR)" bash scripts/setup.sh --pull

sync-lerobot:
	LEROBOT_DIR="$(LEROBOT_DIR)" OPENVLA_DIR="$(OPENVLA_DIR)" bash scripts/setup.sh --sync-lerobot

sync-openvla:
	LEROBOT_DIR="$(LEROBOT_DIR)" OPENVLA_DIR="$(OPENVLA_DIR)" bash scripts/setup.sh --sync-openvla

smoke-sim:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	MUJOCO_GL="$(MUJOCO_GL)" "$(LEROBOT_PY)" scripts/lerobot_sim_smoke.py \
	  --env "$(ENV)" --steps "$(STEPS)" --out-dir "$(LOCAL_DIR)/smoke"

bench-latency:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	MUJOCO_GL="$(MUJOCO_GL)" "$(LEROBOT_PY)" scripts/lerobot_latency_exp.py \
	  --env "$(if $(filter all,$(ENV)),aloha,$(ENV))" --out "$(LOCAL_DIR)/latency-report.md"

openvla-anatomy:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	"$(LEROBOT_PY)" scripts/openvla_anatomy.py \
	  --openvla-dir "$(OPENVLA_DIR)" --lerobot-dir "$(LEROBOT_DIR)" --out "$(LOCAL_DIR)/vla-compare.md"

openvla-flow:
	@test -x "$(OPENVLA_PY)" || (echo "ERROR: missing $(OPENVLA_PY); run 'make sync-openvla' first"; exit 1)
	OPENVLA_DIR="$(OPENVLA_DIR)" "$(OPENVLA_PY)" openvla-study/debug_openvla_flow.py

openvla-topic:
	@test -x "$(OPENVLA_PY)" || (echo "ERROR: missing $(OPENVLA_PY); run 'make sync-openvla' first"; exit 1)
	@case "$(TOPIC)" in \
	  t1) script="t1_action_tokenizer.py" ;; \
	  t2) script="t2_vision_and_forward.py" ;; \
	  t3) script="t3_rlds_oxe_pipeline.py" ;; \
	  t4) script="t4_fsdp_training_strategy.py" ;; \
	  t5) script="t5_lora_deploy_eval.py" ;; \
	  t6) script="t6_architecture_evolution.py" ;; \
	  *) echo "ERROR: TOPIC must be one of t1..t6 (got '$(TOPIC)')"; exit 1 ;; \
	esac; \
	OPENVLA_DIR="$(OPENVLA_DIR)" "$(OPENVLA_PY)" "openvla-study/$$script"

openvla-study:
	@test -x "$(OPENVLA_PY)" || (echo "ERROR: missing $(OPENVLA_PY); run 'make sync-openvla' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	OPENVLA_DIR="$(OPENVLA_DIR)" "$(OPENVLA_PY)" openvla-study/run_all.py \
	  --out "$(LOCAL_DIR)/openvla-study-summary.md"

lerobot-train:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic01"
	"$(LEROBOT_PY)" lerobot-study/t1_diffusion_train.py \
	  --steps "$(if $(filter 30,$(STEPS)),7000,$(STEPS))" \
	  --out-dir "$(LOCAL_DIR)/topic01/checkpoints/pretrained_model" \
	  --curve-out "$(LOCAL_DIR)/topic01/train_curve.json"

lerobot-train-buggy:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic01"
	"$(LEROBOT_PY)" lerobot-study/t1_diffusion_train.py \
	  --steps "$(if $(filter 30,$(STEPS)),3000,$(STEPS))" --no-env-norm \
	  --out-dir "$(LOCAL_DIR)/topic01/checkpoints_no_env_norm/pretrained_model" \
	  --curve-out "$(LOCAL_DIR)/topic01/train_curve_no_env_norm.json"

lerobot-ablation:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic01"
	"$(LEROBOT_PY)" lerobot-study/t1_diffusion_ablation.py \
	  --ckpt "$(LOCAL_DIR)/topic01/checkpoints/pretrained_model" \
	  --episodes "$(if $(filter 5,$(EPISODES)),20,$(EPISODES))" \
	  --out "$(LOCAL_DIR)/topic01/ablation.json"

lerobot-videos:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic01"
	"$(LEROBOT_PY)" lerobot-study/t1_diffusion_ablation.py \
	  --ckpt "$(LOCAL_DIR)/topic01/checkpoints/pretrained_model" \
	  --record-videos --video-dir "$(LOCAL_DIR)/topic01/videos"

lerobot-fm-train:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic02_fm"
	"$(LEROBOT_PY)" lerobot-study/t2_flow_matching_train.py \
	  --steps "$(if $(filter 30,$(STEPS)),7000,$(STEPS))" \
	  --out-dir "$(LOCAL_DIR)/topic02_fm/checkpoints/pretrained_model" \
	  --curve-out "$(LOCAL_DIR)/topic02_fm/train_curve.json"

lerobot-fm-ablation:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic02_fm"
	"$(LEROBOT_PY)" lerobot-study/t2_flow_matching_ablation.py \
	  --ckpt "$(LOCAL_DIR)/topic02_fm/checkpoints/pretrained_model" \
	  --episodes "$(if $(filter 5,$(EPISODES)),20,$(EPISODES))" \
	  --out "$(LOCAL_DIR)/topic02_fm/ablation.json" \
	  --baseline-json lerobot-study/results/topic01_ablation.json

lerobot-fm-diag:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic02_fm"
	"$(LEROBOT_PY)" lerobot-study/t2_flow_matching_ablation.py \
	  --ckpt "$(LOCAL_DIR)/topic02_fm/checkpoints/pretrained_model" \
	  --baseline-ckpt "$(LOCAL_DIR)/topic01/checkpoints/pretrained_model" \
	  --episodes "$(if $(filter 5,$(EPISODES)),20,$(EPISODES))" \
	  --run-diagnostics --diag-out "$(LOCAL_DIR)/topic02_fm/diagnostics.json"

lerobot-fm-videos:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/topic02_fm"
	"$(LEROBOT_PY)" lerobot-study/t2_flow_matching_ablation.py \
	  --ckpt "$(LOCAL_DIR)/topic02_fm/checkpoints/pretrained_model" \
	  --record-videos --video-steps 2,10 --video-dir "$(LOCAL_DIR)/topic02_fm/videos"

blackbox-demo:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	MUJOCO_GL="$(MUJOCO_GL)" "$(LEROBOT_PY)" scripts/mujoco_force_blackbox.py \
	  --out-dir "$(LOCAL_DIR)/blackbox"

blackbox-compare:
	@test -x "$(LEROBOT_PY)" || (echo "ERROR: missing $(LEROBOT_PY); run 'make sync-lerobot' first"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	MUJOCO_GL="$(MUJOCO_GL)" "$(LEROBOT_PY)" scripts/mujoco_force_blackbox.py \
	  --mode compare --out-dir "$(LOCAL_DIR)/blackbox-compare"

eval-policy:
	@test -n "$(POLICY)" || (echo "Usage: make eval-policy POLICY=<hf_id_or_path> ENV=<aloha|pusht|metaworld|libero> [TASK=...] [EPISODES=5]"; exit 1)
	LEROBOT_DIR="$(LEROBOT_DIR)" MUJOCO_GL="$(MUJOCO_GL)" \
	  bash scripts/lerobot_server_ctl.sh eval "$(POLICY)" "$(if $(filter all,$(ENV)),aloha,$(ENV))" "$(TASK)" "$(EPISODES)" "$(LOCAL_DIR)/eval"

serve-env:
	@test -n "$(CONFIG)" || (echo "Usage: make serve-env CONFIG=docker/sim/configs/libero.yaml [TASK=libero_spatial]"; exit 1)
	LEROBOT_DIR="$(LEROBOT_DIR)" MUJOCO_GL="$(MUJOCO_GL)" \
	  bash scripts/lerobot_server_ctl.sh serve "$(CONFIG)" "$(TASK)"

clean:
	rm -rf "$(LOCAL_DIR)"
