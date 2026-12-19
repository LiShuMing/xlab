# Microbenchmark workflow for cc/ccbench (all build & JSON outputs stay under .local/).

CMAKE ?= cmake
MODE ?= Release
FETCH ?= OFF
USE_NATIVE ?= OFF
JSON ?= 0
FILTER ?=
ARGS ?=
JOBS ?= $(shell nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)

BUILD_DIR := .local/build/$(MODE)
RESULTS_DIR := .local/results
GENERATOR := $(shell command -v ninja >/dev/null 2>&1 && echo Ninja || echo "Unix Makefiles")

BENCHMARK_SOURCES := $(sort $(wildcard bench/bench_*.cpp))
BENCHMARK_NAMES := $(notdir $(BENCHMARK_SOURCES:.cpp=))

.PHONY: help doctor list configure build run new clean all $(BENCHMARK_NAMES)

help:
	@echo "cc/ccbench microbenchmark targets:"
	@echo "  make doctor                                 - Verify compiler, CMake/Ninja, and Google Benchmark"
	@echo "  make list                                   - List available benchmarks"
	@echo "  make configure [MODE=Release] [FETCH=OFF]   - Configure CMake under $(BUILD_DIR)"
	@echo "  make build [MODE=Release]                   - Build all benchmarks"
	@echo "  make run NAME=<bench> [FILTER=...] [JSON=1] - Build and run one benchmark"
	@echo "  make <bench_name>                           - Shorthand to build and run one benchmark"
	@echo "  make new NAME=<topic>                       - Scaffold bench/bench_<topic>.cpp"
	@echo "  make clean                                  - Remove .local/build outputs"
	@echo ""
	@echo "Variables: MODE=Release|Debug|ASAN|UBSAN|LSAN  FETCH=ON|OFF  USE_NATIVE=ON|OFF  JSON=0|1"

doctor:
	@echo "=== cc/ccbench Doctor ==="
	@printf "cmake:     "
	@if command -v $(CMAKE) >/dev/null 2>&1; then $(CMAKE) --version | head -n1; else echo "MISSING"; fi
	@printf "generator: %s\n" "$(GENERATOR)"
	@printf "c++:       "
	@if command -v c++ >/dev/null 2>&1; then c++ --version | head -n1; else echo "MISSING"; fi
	@printf "benchmark: "
	@if [ -f ../thirdparty/benchmark/CMakeLists.txt ]; then \
		echo "READY (cc/thirdparty/benchmark submodule)"; \
	else \
		echo "NOT INITIALIZED (run: git submodule update --init -- cc/thirdparty/benchmark, or pass FETCH=ON)"; \
	fi
	@echo "benchmarks: $(words $(BENCHMARK_NAMES)) files"

list:
	@echo "Available benchmarks ($(words $(BENCHMARK_NAMES))):"
	@for name in $(BENCHMARK_NAMES); do echo "  - $$name"; done

configure:
	@mkdir -p $(BUILD_DIR)
	$(CMAKE) -S . -B $(BUILD_DIR) -G "$(GENERATOR)" \
		-DCMAKE_BUILD_TYPE=$(MODE) \
		-DXLAB_FETCH_DEPENDENCIES=$(FETCH) \
		-DUSE_NATIVE=$(USE_NATIVE) \
		-DCMAKE_EXPORT_COMPILE_COMMANDS=ON

build: configure
	$(CMAKE) --build $(BUILD_DIR) --target bench --parallel $(JOBS)

run: configure
	@if [ -z "$(NAME)" ]; then \
		echo "Usage: make run NAME=bench_string [FILTER=...] [JSON=1]" >&2; \
		exit 2; \
	fi
	$(CMAKE) --build $(BUILD_DIR) --target $(NAME) --parallel $(JOBS)
	@extra_args=""; \
	if [ -n "$(FILTER)" ]; then extra_args="$$extra_args --benchmark_filter=$(FILTER)"; fi; \
	if [ "$(JSON)" = "1" ]; then \
		mkdir -p $(RESULTS_DIR); \
		ts=$$(date +%Y%m%d-%H%M%S); \
		out="$(RESULTS_DIR)/$(NAME)-$$ts.json"; \
		echo "Writing JSON results to $$out"; \
		extra_args="$$extra_args --benchmark_out=$$out --benchmark_out_format=json"; \
	fi; \
	./$(BUILD_DIR)/bench/$(NAME) $$extra_args $(ARGS)

$(BENCHMARK_NAMES):
	$(MAKE) run NAME=$@ MODE=$(MODE) FETCH=$(FETCH) USE_NATIVE=$(USE_NATIVE) FILTER="$(FILTER)" JSON=$(JSON) ARGS="$(ARGS)"

all: $(BENCHMARK_NAMES)

new:
	@if [ -z "$(NAME)" ]; then \
		echo "Usage: make new NAME=<topic>   (creates bench/bench_<topic>.cpp)" >&2; \
		exit 2; \
	fi
	@target="bench/bench_$(NAME).cpp"; \
	if [ -e "$$target" ]; then \
		echo "Refusing to overwrite existing $$target" >&2; \
		exit 1; \
	fi; \
	printf '%s\n' \
		'#include <benchmark/benchmark.h>' \
		'' \
		'#include <cstdint>' \
		'#include <vector>' \
		'' \
		'static void BM_Baseline(benchmark::State& state) {' \
		'    const auto n = static_cast<size_t>(state.range(0));' \
		'    std::vector<uint64_t> data(n, 1);' \
		'    for (auto _ : state) {' \
		'        uint64_t sum = 0;' \
		'        for (uint64_t x : data) {' \
		'            sum += x;' \
		'        }' \
		'        benchmark::DoNotOptimize(sum);' \
		'    }' \
		'    state.SetBytesProcessed(state.iterations() * static_cast<int64_t>(n * sizeof(uint64_t)));' \
		'}' \
		'BENCHMARK(BM_Baseline)->RangeMultiplier(4)->Range(1 << 10, 1 << 18);' \
		'' \
		'BENCHMARK_MAIN();' > "$$target"; \
	echo "Created $$target (run: make bench_$(NAME))"

clean:
	rm -rf .local/build build_RELEASE build_DEBUG
