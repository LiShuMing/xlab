SHELL := /bin/bash

NANOJEV_DIR    ?= $(HOME)/work/NanoJev
CHECKPOINT_DIR ?= $(NANOJEV_DIR)/checkpoints/NanoJev-unified
DATA_DIR       ?= $(NANOJEV_DIR)/data/NanoJev-unified
UV             ?= uv
PYTHON_VERSION ?= 3.12
VENV           := .venv
PYTHON         := $(VENV)/bin/python
LOCAL_DIR      := .local

DEVICE         ?= auto
PRECISION      ?= auto
HOST           ?= 127.0.0.1
PORT           ?= 8765
WEB_PORT       ?= 8080

.PHONY: help doctor check-env setup setup-vizdoom download-model download-data test smoke smoke-http e2e e2e-games demo-router serve serve-web clean

help:
	@echo "nanojev lab targets:"
	@echo "  make doctor / check-env           # 检查本机硬件、uv/.venv、PyTorch MPS/CUDA 与 NanoJev 仓状态"
	@echo "  make setup                        # 用 uv 创建 .venv 并安装推理核心依赖"
	@echo "  make setup-vizdoom                # 额外安装可选 ViZDoom + Gymnasium 射击环境依赖"
	@echo "  make download-model               # 从 Hugging Face 下载 C-Tianyu/NanoJev (unified-games-v1)"
	@echo "  make download-data                # 可选：下载 C-Tianyu/NanoJev-Data 数据集"
	@echo "  make test                         # 运行 NanoJev 协议与适配单元测试"
	@echo "  make smoke                        # 进程内加载 checkpoint 执行三原语推理与延迟测试"
	@echo "  make serve [PORT=8765]            # 启动本地推理服务 + Web UI (默认 DEVICE=auto)"
	@echo "  make smoke-http [PORT=8765]       # 向已启动的 HTTP 服务发送三原语健康与推理验证"
	@echo "  make e2e [PORT=8765]              # 运行完整 HTTP 契约、置换不变性、MPS/CPU 对拍与扩展性 E2E"
	@echo "  make e2e-games [PORT=8765]        # 运行真实 Maze + Snake 闭环游戏 E2E（直连本地 HTTP 服务）"
	@echo "  make demo-router [PORT=8765]      # 运行 System-1 本地并行决策路由器 / 风险门禁应用示例"
	@echo "  make serve-web [WEB_PORT=8080]    # 仅启动纯静态录制回放 Web 服务"
	@echo "  make clean                        # 清理 .local/ 临时日志"

doctor: check-env

check-env:
	@echo "=== Host ==="
	@uname -a
	@if command -v sysctl >/dev/null 2>&1; then \
		echo "CPU: $$(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown)"; \
		sysctl -n hw.memsize 2>/dev/null | awk '{printf "RAM: %.1f GB\n", $$1/1024/1024/1024}'; \
	fi
	@echo "=== Python / PyTorch ==="
	@echo "uv: $$(command -v $(UV) || echo missing)"
	@if [ -x "$(PYTHON)" ]; then \
		"$(PYTHON)" -c "import sys, torch, transformers, safetensors; \
print('python      :', sys.version.split()[0]); \
print('torch       :', torch.__version__); \
print('cuda        :', torch.cuda.is_available()); \
print('mps         :', hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()); \
print('transformers:', transformers.__version__); \
print('safetensors :', safetensors.__version__)"; \
	else \
		echo "venv        : NOT CREATED (run 'make setup')"; \
	fi
	@echo "=== NanoJev Checkout ==="
	@if [ -d "$(NANOJEV_DIR)/.git" ]; then \
		echo "path        : $(NANOJEV_DIR)"; \
		echo "branch      : $$(git -C "$(NANOJEV_DIR)" branch --show-current)"; \
		echo "commit      : $$(git -C "$(NANOJEV_DIR)" log -1 --oneline)"; \
	else \
		echo "Missing NanoJev checkout at $(NANOJEV_DIR)"; \
	fi
	@echo "=== Checkpoint ==="
	@if [ -f "$(CHECKPOINT_DIR)/best.safetensors" ]; then \
		ls -lh "$(CHECKPOINT_DIR)/best.safetensors"; \
	else \
		echo "Missing checkpoint at $(CHECKPOINT_DIR) (run 'make download-model')"; \
	fi

setup:
	$(UV) sync --python $(PYTHON_VERSION) $(if $(UV_DEFAULT_INDEX),--default-index $(UV_DEFAULT_INDEX),)

setup-vizdoom:
	$(UV) sync --python $(PYTHON_VERSION) --extra vizdoom $(if $(UV_DEFAULT_INDEX),--default-index $(UV_DEFAULT_INDEX),)

download-model:
	@test -x "$(PYTHON)" || (echo "Run 'make setup' first"; exit 1)
	$(if $(HF_ENDPOINT),HF_ENDPOINT="$(HF_ENDPOINT)",) "$(PYTHON)" scripts/download_checkpoint.py --local-dir "$(CHECKPOINT_DIR)"

download-data:
	@test -x "$(PYTHON)" || (echo "Run 'make setup' first"; exit 1)
	$(if $(HF_ENDPOINT),HF_ENDPOINT="$(HF_ENDPOINT)",) "$(PYTHON)" scripts/download_checkpoint.py --dataset --local-dir "$(DATA_DIR)"

test:
	@test -d "$(NANOJEV_DIR)/scripts" || (echo "Missing $(NANOJEV_DIR)"; exit 1)
	@test -x "$(PYTHON)" || (echo "Run 'make setup' first"; exit 1)
	"$(PYTHON)" "$(NANOJEV_DIR)/scripts/test_question_contract.py" -v
	"$(PYTHON)" "$(NANOJEV_DIR)/scripts/test_device_adaptation.py" -v

smoke:
	@test -d "$(NANOJEV_DIR)/scripts" || (echo "Missing $(NANOJEV_DIR)"; exit 1)
	@test -f "$(CHECKPOINT_DIR)/best.safetensors" || (echo "Run 'make download-model' first"; exit 1)
	"$(PYTHON)" scripts/smoke_eval.py \
		--repo-dir "$(NANOJEV_DIR)" \
		--checkpoint-dir "$(CHECKPOINT_DIR)" \
		--device "$(DEVICE)" \
		--precision "$(PRECISION)"

serve:
	@test -d "$(NANOJEV_DIR)/scripts" || (echo "Missing $(NANOJEV_DIR)"; exit 1)
	@test -f "$(CHECKPOINT_DIR)/best.safetensors" || (echo "Run 'make download-model' first"; exit 1)
	"$(PYTHON)" "$(NANOJEV_DIR)/scripts/serve_decisions.py" \
		--checkpoint-dir "$(CHECKPOINT_DIR)" \
		--web-root "$(NANOJEV_DIR)/web" \
		--host "$(HOST)" \
		--port "$(PORT)" \
		--device "$(DEVICE)" \
		--precision "$(PRECISION)"

smoke-http:
	"$(PYTHON)" scripts/smoke_eval.py --url "http://$(HOST):$(PORT)"

e2e:
	@mkdir -p "$(LOCAL_DIR)"
	"$(PYTHON)" scripts/e2e_verify.py \
		--url "http://$(HOST):$(PORT)" \
		--repo-dir "$(NANOJEV_DIR)" \
		--checkpoint-dir "$(CHECKPOINT_DIR)" \
		--check-cpu-parity \
		--output "$(LOCAL_DIR)/e2e_verify_report.json"

e2e-games:
	@mkdir -p "$(LOCAL_DIR)"
	"$(PYTHON)" scripts/run_game_e2e.py \
		--repo-dir "$(NANOJEV_DIR)" \
		--url "http://$(HOST):$(PORT)" \
		--output "$(LOCAL_DIR)/game_e2e_report.json"

demo-router:
	@mkdir -p "$(LOCAL_DIR)"
	"$(PYTHON)" scripts/system1_router.py \
		--url "http://$(HOST):$(PORT)" \
		--output "$(LOCAL_DIR)/router_demo_report.json"

serve-web:
	@test -d "$(NANOJEV_DIR)/web" || (echo "Missing $(NANOJEV_DIR)/web"; exit 1)
	python3 -m http.server "$(WEB_PORT)" --bind "$(HOST)" --directory "$(NANOJEV_DIR)/web"

clean:
	rm -rf "$(LOCAL_DIR)"
