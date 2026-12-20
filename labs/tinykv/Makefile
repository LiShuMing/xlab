.PHONY: help all test test-san bench-cli clean

CXX           ?= g++
BUILD         ?= .local/build
BUILD_SAN     ?= .local/build-san
GTEST_DIR     ?=
BENCHMARK_DIR ?=
CMAKE_ARGS    ?=
EXTRA_CMAKE   := $(if $(GTEST_DIR),-DVELA_GTEST_SOURCE_DIR=$(GTEST_DIR),) \
                 $(if $(BENCHMARK_DIR),-DVELA_BENCHMARK_SOURCE_DIR=$(BENCHMARK_DIR),)

help:
	@echo "tinykv lab targets (BUILD=$(BUILD), CMAKE_ARGS=$(CMAKE_ARGS)):"
	@echo "  make all        # Build Release library and unit tests"
	@echo "  make test       # Build and run Release CTest suite"
	@echo "  make test-san   # Build and run Debug CTest suite with ASAN + UBSAN"
	@echo "  make bench-cli  # Build and run zero-dependency MemTable benchmark -> bench-report-v1.1"
	@echo "  make clean      # Remove $(BUILD), $(BUILD_SAN), and .local/tinykv_cli_bench"

all:
	cmake -S . -B "$(BUILD)" -DCMAKE_BUILD_TYPE=Release $(EXTRA_CMAKE) $(CMAKE_ARGS)
	cmake --build "$(BUILD)" --parallel 2

test: all
	ctest --test-dir "$(BUILD)" --output-on-failure --no-tests=error --timeout 60

test-san:
	cmake -S . -B "$(BUILD_SAN)" -DCMAKE_BUILD_TYPE=Debug -DTINYKV_SANITIZE=ON $(EXTRA_CMAKE) $(CMAKE_ARGS)
	cmake --build "$(BUILD_SAN)" --parallel 2
	ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
	  ctest --test-dir "$(BUILD_SAN)" --output-on-failure --no-tests=error --timeout 120

bench-cli:
	@mkdir -p .local/runs
	$(CXX) -std=c++17 -O3 -Wall -Wextra -pthread \
	  -Iinclude -I../libs/bench_report_cpp \
	  src/memtable/arena.cpp src/memtable/skiplist.cpp src/memtable/memtable.cpp \
	  src/util/coding.cpp src/wal/wal.cpp src/sstable/sstable.cpp src/db/lsm_store.cpp \
	  bench/memtable/memtable_cli_bench.cpp \
	  -o .local/tinykv_cli_bench
	python3 -c 'import json, subprocess, sys; from pathlib import Path; sys.path.insert(0, "../libs"); from bench_report import append_ledger, collect_env_info, stamp_now, validate_report; env = collect_env_info(Path(".")); sha = env["git_sha"][:8]; out = Path(".local/runs") / (stamp_now() + "-" + sha) / "bench-report.json"; out.parent.mkdir(parents=True, exist_ok=True); subprocess.run([".local/tinykv_cli_bench", "--n", "20000", "--repeats", "7", "--json", str(out), "--git-sha", env["git_sha"], "--cpu", env["cpu"], "--os", env["os"], "--host-fp", env.get("host_fingerprint", "")], check=True); payload = json.loads(out.read_text(encoding="utf-8")); validate_report(payload); append_ledger(Path(".local/ledger.jsonl"), out, payload)'

clean:
	rm -rf "$(BUILD)" "$(BUILD_SAN)" .local/tinykv_cli_bench
