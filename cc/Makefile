# Unified entrypoint for the cc/ Active Triad (cclab + algo + ccbench).

CXX ?= g++
MODE ?= debug

.PHONY: help doctor test algo-smoke algo-test-oi algo-test-algo ccbench-doctor ccbench-list cclab-test fmt-check

help:
	@echo "cc/ Active Triad (cclab + algo + ccbench) targets:"
	@echo "  make doctor            - Inspect C++ compiler, CMake/Ninja, clang-format, submodules"
	@echo "  make test              - Run offline runnable smoke checks (algo smoke)"
	@echo "  make algo-smoke        - Build & execute representative cc/algo self-tests (MODE=$(MODE))"
	@echo "  make algo-test-oi      - Build & execute cc/algo/src/oi self-tests"
	@echo "  make algo-test-algo    - Build & execute core cc/algo/src/algo data structure tests"
	@echo "  make ccbench-doctor    - Check cc/ccbench build prerequisites"
	@echo "  make ccbench-list      - List available cc/ccbench benchmarks"
	@echo "  make cclab-test        - Run portable cc/cclab tests (requires googletest)"
	@echo "  make fmt-check         - Run clang-format --dry-run on active triad sources if installed"

doctor:
	@echo "=== cc/ Toolchain Doctor ==="
	@printf "CXX (%s): " "$(CXX)"
	@if command -v $(CXX) >/dev/null 2>&1; then $(CXX) --version | head -n1; else echo "MISSING"; fi
	@printf "cmake: "
	@if command -v cmake >/dev/null 2>&1; then cmake --version | head -n1; else echo "MISSING"; fi
	@printf "ninja: "
	@if command -v ninja >/dev/null 2>&1; then ninja --version; else echo "not installed (Make fallback)"; fi
	@printf "clang-format: "
	@if command -v clang-format >/dev/null 2>&1; then clang-format --version; else echo "not installed"; fi
	@printf "submodule googletest: "
	@if [ -f thirdparty/googletest/CMakeLists.txt ]; then echo "initialized"; else echo "uninitialized (git submodule update --init -- cc/thirdparty/googletest)"; fi
	@printf "submodule benchmark:  "
	@if [ -f thirdparty/benchmark/CMakeLists.txt ]; then echo "initialized"; else echo "uninitialized (git submodule update --init -- cc/thirdparty/benchmark)"; fi

test: algo-smoke

algo-smoke:
	$(MAKE) -C algo CXX=$(CXX) MODE=$(MODE) smoke

algo-test-oi:
	$(MAKE) -C algo CXX=$(CXX) MODE=$(MODE) test-oi

algo-test-algo:
	$(MAKE) -C algo CXX=$(CXX) MODE=$(MODE) test-algo

ccbench-doctor:
	$(MAKE) -C ccbench doctor

ccbench-list:
	$(MAKE) -C ccbench list

cclab-test:
	bash cclab/build.sh RELEASE

fmt-check:
	@if ! command -v clang-format >/dev/null 2>&1; then \
		echo "SKIP: clang-format not found on PATH"; \
		exit 0; \
	fi
	@find ccbench/bench algo/src/oi algo/src/algo cclab/src cclab/test \
		-type f \( -name '*.cc' -o -name '*.cpp' -o -name '*.h' -o -name '*.hpp' \) \
		-exec clang-format --dry-run --Werror --style=file {} +
