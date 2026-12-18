SHELL := /bin/bash

LLAMA_DIR   ?= $(HOME)/work/llama.cpp
BUILD_DIR   ?= $(LLAMA_DIR)/build
DEBUG_DIR   ?= $(LLAMA_DIR)/build-debug
CUDA_HOME   ?= /usr/local/cuda
NVCC        ?= $(CUDA_HOME)/bin/nvcc
NSYS        ?= $(CUDA_HOME)/bin/nsys
NCU         ?= $(CUDA_HOME)/bin/ncu
CUDA_ARCH   ?= 120
JOBS        ?= $(shell nproc --ignore=12 2>/dev/null || echo 12)
LOCAL_DIR   := .local
MODEL       ?=
NGL         ?= 99

.PHONY: help doctor check-env list-models build build-debug inspect-gguf fit-params bench bench-cpu ablation profile-nsys profile-ncu clean

help:
	@echo "llama-cpp lab targets:"
	@echo "  make doctor / check-env                 # 体检 GPU / CUDA / 内存 / llama.cpp 源码"
	@echo "  make list-models                        # 查看 $$HOME/.MODELS 本机模型位置索引"
	@echo "  make build [CUDA_ARCH=120]              # 编译 RelWithDebInfo (CUDA + AVX-512)"
	@echo "  make build-debug [CUDA_ARCH=120]        # 编译 Debug (llama-cli/debug/test-backend-ops)"
	@echo "  make inspect-gguf MODEL=<path.gguf>     # 零依赖解析 GGUF 头部元数据"
	@echo "  make fit-params   MODEL=<path.gguf>     # 自动拟合显存最优 -ngl / -c / -ot"
	@echo "  make bench        MODEL=<path.gguf>     # Lab 1: GPU Prefill/Decode/FA 扫参"
	@echo "  make bench-cpu    MODEL=<path.gguf>     # Lab 1: CPU AVX-512 线程扩展性"
	@echo "  make ablation     MODEL=<path.gguf>     # Lab 3: CUDA Graphs & Fusion 消融"
	@echo "  make profile-nsys MODEL=<path.gguf>     # Lab 5: nsys 时间线采样 (-> .local/)"
	@echo "  make profile-ncu  MODEL=<path.gguf>     # Lab 5: ncu mmvq 热点采样 (-> .local/)"
	@echo "  make clean                              # 清理本 lab .local/ 报告与日志"

doctor: check-env

check-env:
	@echo "=== Host & Kernel ==="
	@uname -a
	@echo "=== Memory ==="
	@free -h
	@echo "=== GPU ==="
	@nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv 2>/dev/null || echo "nvidia-smi not found"
	@echo "=== CUDA ==="
	@echo "PATH nvcc     : $$(which nvcc 2>/dev/null || echo none)"
	@echo "CUDA_HOME nvcc: $(NVCC)"
	@$(NVCC) --version 2>/dev/null | tail -n 2 || echo "NVCC not executable"
	@echo "nsys          : $$(test -x $(NSYS) && echo $(NSYS) || echo not found)"
	@echo "ncu           : $$(test -x $(NCU) && echo $(NCU) || echo not found)"
	@echo "=== llama.cpp Checkout ==="
	@test -d "$(LLAMA_DIR)" && git -C "$(LLAMA_DIR)" log -1 --oneline || echo "Missing $(LLAMA_DIR)"
	@test -x "$(BUILD_DIR)/bin/llama-bench" && echo "Build status  : READY ($(BUILD_DIR)/bin)" || echo "Build status  : NOT BUILT"

list-models:
	@test -f "$(HOME)/.MODELS" && cat "$(HOME)/.MODELS" || echo "No $(HOME)/.MODELS found"

build:
	@test -d "$(LLAMA_DIR)" || (echo "ERROR: LLAMA_DIR not found: $(LLAMA_DIR)"; exit 1)
	PATH="$(CUDA_HOME)/bin:$$PATH" cmake -S "$(LLAMA_DIR)" -B "$(BUILD_DIR)" \
	  -DCMAKE_BUILD_TYPE=RelWithDebInfo \
	  -DGGML_CUDA=ON \
	  -DCUDAToolkit_ROOT="$(CUDA_HOME)" \
	  -DCMAKE_CUDA_COMPILER="$(NVCC)" \
	  -DCMAKE_CUDA_ARCHITECTURES="$(CUDA_ARCH)" \
	  -DGGML_NATIVE=ON
	cmake --build "$(BUILD_DIR)" -j "$(JOBS)"

build-debug:
	@test -d "$(LLAMA_DIR)" || (echo "ERROR: LLAMA_DIR not found: $(LLAMA_DIR)"; exit 1)
	PATH="$(CUDA_HOME)/bin:$$PATH" cmake -S "$(LLAMA_DIR)" -B "$(DEBUG_DIR)" \
	  -DCMAKE_BUILD_TYPE=Debug \
	  -DGGML_CUDA=ON \
	  -DCUDAToolkit_ROOT="$(CUDA_HOME)" \
	  -DCMAKE_CUDA_COMPILER="$(NVCC)" \
	  -DCMAKE_CUDA_ARCHITECTURES="$(CUDA_ARCH)"
	cmake --build "$(DEBUG_DIR)" --target llama-cli llama-debug test-backend-ops -j "$(JOBS)"

inspect-gguf:
	@test -n "$(MODEL)" || (echo "Usage: make inspect-gguf MODEL=/path/to/model.gguf"; exit 1)
	python3 scripts/inspect_gguf.py "$(MODEL)"

fit-params:
	@test -n "$(MODEL)" || (echo "Usage: make fit-params MODEL=/path/to/model.gguf"; exit 1)
	"$(BUILD_DIR)/bin/llama-fit-params" --model "$(MODEL)"

bench:
	@test -n "$(MODEL)" || (echo "Usage: make bench MODEL=/path/to/model.gguf"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	"$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" \
	  -p 512,2048 -n 128 -d 0,4096 -fa 0,1 -b 512,2048 -o md | tee "$(LOCAL_DIR)/bench-gpu.md"

bench-cpu:
	@test -n "$(MODEL)" || (echo "Usage: make bench-cpu MODEL=/path/to/model.gguf"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	"$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -dev none \
	  -t 1,4,8,12,16,24 -p 128 -n 32 -r 2 -o md | tee "$(LOCAL_DIR)/bench-cpu.md"

ablation:
	@test -n "$(MODEL)" || (echo "Usage: make ablation MODEL=/path/to/model.gguf"; exit 1)
	@mkdir -p "$(LOCAL_DIR)"
	@echo "=== Baseline (Graphs=ON, Fusion=ON) ===" | tee "$(LOCAL_DIR)/ablation.md"
	"$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 512 -n 128 -r 5 -o md | tee -a "$(LOCAL_DIR)/ablation.md"
	@echo "=== GGML_CUDA_DISABLE_GRAPHS=1 ===" | tee -a "$(LOCAL_DIR)/ablation.md"
	GGML_CUDA_DISABLE_GRAPHS=1 "$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 512 -n 128 -r 5 -o md | tee -a "$(LOCAL_DIR)/ablation.md"
	@echo "=== GGML_CUDA_DISABLE_FUSION=1 ===" | tee -a "$(LOCAL_DIR)/ablation.md"
	GGML_CUDA_DISABLE_FUSION=1 "$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 512 -n 128 -r 5 -o md | tee -a "$(LOCAL_DIR)/ablation.md"

profile-nsys:
	@test -n "$(MODEL)" || (echo "Usage: make profile-nsys MODEL=/path/to/model.gguf"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/nsys"
	GGML_CUDA_DISABLE_GRAPHS=1 "$(NSYS)" profile --trace=cuda,osrt --stats=true \
	  -o "$(LOCAL_DIR)/nsys/llama_no_graph" \
	  "$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 512 -n 64 -r 1
	"$(NSYS)" profile --trace=cuda,osrt --cuda-graph-trace=node --stats=true \
	  -o "$(LOCAL_DIR)/nsys/llama_with_graph" \
	  "$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 512 -n 64 -r 1

profile-ncu:
	@test -n "$(MODEL)" || (echo "Usage: make profile-ncu MODEL=/path/to/model.gguf"; exit 1)
	@mkdir -p "$(LOCAL_DIR)/ncu"
	GGML_CUDA_DISABLE_GRAPHS=1 "$(NCU)" --set full -k "regex:mul_mat_vec_q" -c 5 \
	  -o "$(LOCAL_DIR)/ncu/mmvq_profile" \
	  "$(BUILD_DIR)/bin/llama-bench" -m "$(MODEL)" -ngl "$(NGL)" -fa 1 -p 0 -n 16 -r 1

clean:
	rm -rf "$(LOCAL_DIR)"
