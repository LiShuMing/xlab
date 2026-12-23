SHELL := /usr/bin/env bash
.PHONY: help doctor tracks test test-rattle bench-compare lint rootfs install-bazelisk smoke clone-rattle bootstrap smoke-cat smoke-cat-direct export-bench image docker-bootstrap docker-smoke-cat clean clean-all

PYTHON ?= python3
IMAGE_TAG ?= xlab-verified-kernels:rattle-dev
GOPROXY ?=
LAB_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
LOCAL_DIR := $(LAB_DIR)/.local

help:
	@echo "labs/verified-kernels targets:"
	@echo "  doctor            Check host hardware, OCI rootfs, Docker fallback, and .local/rattle"
	@echo "  tracks            Show Phase 0-3 ordered experiment tracks via lab.py"
	@echo "  test              Run zero-Docker, zero-network offline unit tests"
	@echo "  test-rattle       Compile, execute, and contract-audit Phase 1-2 `.rt` examples"
	@echo "  bench-compare     Run Rattle dev / -O3 vs C++20 -O3 head-to-head on TinyKV WAL & HashMap"
	@echo "  lint              Run ruff check/format and bash -n syntax checks"
	@echo "  rootfs            Fetch & verify rust:1-bookworm OCI rootfs via bootstrap.py (no Docker)"
	@echo "  install-bazelisk  Build static bazelisk into .local/bin/bazel using host Go (opt-in network)"
	@echo "  smoke             Run ./env.sh toolchain + CPU affinity + .local/bazelrc smoke"
	@echo "  clone-rattle      Shallow-fetch pinned anthropics/rattle commit into .local/rattle"
	@echo "  bootstrap         Run Rattle ./bootstrap.sh inside OCI rootfs (logs to .local/logs/bootstrap.log)"
	@echo "  smoke-cat         Run bazel run //tests/programs/cat inside OCI rootfs after bootstrap"
	@echo "  smoke-cat-direct  Compile and run tests/programs/cat directly via build/rattle (zero BCR network)"
	@echo "  export-bench      Emit validated bench-report-v1.1 JSON + ledger entry via lab.py"
	@echo "  image             [Fallback] Build rust:1-bullseye + Bazelisk Docker image"
	@echo "  docker-bootstrap  [Fallback] Run Rattle ./bootstrap.sh inside Docker container"
	@echo "  docker-smoke-cat  [Fallback] Run //tests/programs/cat inside Docker container"
	@echo "  clean             Remove .local/bench and .local/logs"
	@echo "  clean-all         Remove entire .local/ directory (including rootfs, rattle, and caches)"

doctor:
	$(PYTHON) lab.py doctor

tracks:
	$(PYTHON) lab.py tracks

test:
	$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

test-rattle:
	$(PYTHON) lab.py run-examples

bench-compare:
	$(PYTHON) lab.py bench-compare --repeats 5

lint:
	ruff check bootstrap.py lab.py tools tests
	ruff format --check bootstrap.py lab.py tools tests
	bash -n env.sh docker/run_in_container.sh

rootfs:
	$(PYTHON) bootstrap.py

install-bazelisk:
	@set -euo pipefail; mkdir -p "$(LOCAL_DIR)/bin"; \
	bazelisk_ver=$$($(PYTHON) -c 'import json; print(json.load(open("source-reference.json"))["container"]["bazelisk_version"])'); \
	GOBIN="$(LOCAL_DIR)/bin" CGO_ENABLED=0 $${GOPROXY:+GOPROXY="$${GOPROXY}"} go install "github.com/bazelbuild/bazelisk@$${bazelisk_ver}"; \
	mv -f "$(LOCAL_DIR)/bin/bazelisk" "$(LOCAL_DIR)/bin/bazel"; \
	chmod 0755 "$(LOCAL_DIR)/bin/bazel"; \
	ls -lh "$(LOCAL_DIR)/bin/bazel"

smoke:
	./env.sh

clone-rattle:
	@set -euo pipefail; mkdir -p "$(LOCAL_DIR)/rattle"; \
	repo=$$($(PYTHON) -c 'import json; print(json.load(open("source-reference.json"))["upstream_repo"])'); \
	commit=$$($(PYTHON) -c 'import json; print(json.load(open("source-reference.json"))["commit"])'); \
	if [ ! -d "$(LOCAL_DIR)/rattle/.git" ]; then \
		git -C "$(LOCAL_DIR)/rattle" init; \
		git -C "$(LOCAL_DIR)/rattle" remote add origin "$${repo}"; \
	fi; \
	git -c protocol.version=0 -C "$(LOCAL_DIR)/rattle" fetch --depth 1 origin "$${commit}" && \
	git -C "$(LOCAL_DIR)/rattle" checkout --detach "$${commit}"

bootstrap:
	@mkdir -p "$(LOCAL_DIR)/logs"
	@if [ ! -f "$(LOCAL_DIR)/rattle/rattle/bootstrap.sh" ]; then \
		echo "Missing .local/rattle/rattle/bootstrap.sh; run 'make clone-rattle' first." >&2; \
		exit 1; \
	fi
	./env.sh --workdir /lab/.local/rattle/rattle -- \
		bash -c './bootstrap.sh 2>&1 | tee /lab/.local/logs/bootstrap.log'

smoke-cat:
	./env.sh --workdir /lab/.local/rattle/rattle -- \
		bash -c 'printf "hello from verified-kernels\n" | bazel run //tests/programs/cat'

smoke-cat-direct:
	@set -euo pipefail; \
	rattle_bin=$$($(PYTHON) -c 'import sys; sys.path.insert(0, "tools"); import doctor; p=doctor.resolve_rattle_binary(); assert p, "rattle binary not found"; print(p)'); \
	stdlib_dir=$$($(PYTHON) -c 'import sys; sys.path.insert(0, "tools"); import doctor; p=doctor.resolve_rattle_stdlib(); assert p, "rattle stdlib not found"; print(p)'); \
	cat_src="$${stdlib_dir}/../tests/programs/cat/src/main.rt"; \
	out="$(LOCAL_DIR)/tmp/cat-smoke"; rm -rf "$${out}"; mkdir -p "$${out}"; \
	"$${rattle_bin}" build --unproved --crate-name cat --output "$${out}/cat" \
		--library-crates core,os,access,heap,global,alloc,std \
		"core=$${stdlib_dir}/core/src/lib.rt" \
		"os=$${stdlib_dir}/os/src/lib.rt,core" \
		"access=$${stdlib_dir}/access/src/lib.rt,core,os" \
		"heap=$${stdlib_dir}/heap/src/lib.rt,core,os,access" \
		"global=$${stdlib_dir}/global/src/lib.rt,core,os,access,heap" \
		"alloc=$${stdlib_dir}/alloc/src/lib.rt,core,os,access,heap,global" \
		"std=$${stdlib_dir}/std/src/lib.rt,core,os,access,heap,global,alloc" \
		"cat=$${cat_src},core,std"; \
	printf "hello from verified-kernels\n" | "$${out}/cat"; \
	rm -rf "$${out}"

export-bench:
	$(PYTHON) lab.py export-bench --demo-offline --out "$(LOCAL_DIR)/bench/phase0-offline-smoke.json"

image:
	@set -euo pipefail; \
	base_image=$$($(PYTHON) -c 'import json; d=json.load(open("source-reference.json"))["container"]; print(d["base_image"] + "@" + d["base_digest"])'); \
	go_builder=$$($(PYTHON) -c 'import json; d=json.load(open("source-reference.json"))["container"]; print(d["go_builder_image"] + "@" + d["go_builder_digest"])'); \
	bazelisk_ver=$$($(PYTHON) -c 'import json; print(json.load(open("source-reference.json"))["container"]["bazelisk_version"])'); \
	docker build \
		--build-arg "GO_BUILDER_IMAGE=$${go_builder}" \
		--build-arg "BASE_IMAGE=$${base_image}" \
		--build-arg "BAZELISK_VERSION=$${bazelisk_ver}" \
		$${GOPROXY:+--build-arg "GOPROXY=$${GOPROXY}"} \
		$${RUSTUP_DIST_SERVER:+--build-arg "RUSTUP_DIST_SERVER=$${RUSTUP_DIST_SERVER}"} \
		$${RUSTUP_UPDATE_ROOT:+--build-arg "RUSTUP_UPDATE_ROOT=$${RUSTUP_UPDATE_ROOT}"} \
		$${HTTP_PROXY:+--build-arg "HTTP_PROXY=$${HTTP_PROXY}"} \
		$${HTTPS_PROXY:+--build-arg "HTTPS_PROXY=$${HTTPS_PROXY}"} \
		$${NO_PROXY:+--build-arg "NO_PROXY=$${NO_PROXY}"} \
		$${http_proxy:+--build-arg "http_proxy=$${http_proxy}"} \
		$${https_proxy:+--build-arg "https_proxy=$${https_proxy}"} \
		$${no_proxy:+--build-arg "no_proxy=$${no_proxy}"} \
		-t "$(IMAGE_TAG)" -f docker/Dockerfile docker

docker-bootstrap:
	@mkdir -p "$(LOCAL_DIR)/logs"
	@if [ ! -f "$(LOCAL_DIR)/rattle/rattle/bootstrap.sh" ]; then \
		echo "Missing .local/rattle/rattle/bootstrap.sh; run 'make clone-rattle' first." >&2; \
		exit 1; \
	fi
	./docker/run_in_container.sh --workdir /workspace/lab/.local/rattle/rattle -- \
		bash -c './bootstrap.sh 2>&1 | tee /workspace/lab/.local/logs/bootstrap.log'

docker-smoke-cat:
	./docker/run_in_container.sh --workdir /workspace/lab/.local/rattle/rattle -- \
		bash -c 'printf "hello from verified-kernels\n" | bazel run //tests/programs/cat'

clean:
	rm -rf "$(LOCAL_DIR)/bench" "$(LOCAL_DIR)/logs"

clean-all:
	rm -rf "$(LOCAL_DIR)"
