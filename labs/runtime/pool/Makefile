.PHONY: help test-cli bench-cli clean

CXX ?= g++
CXXFLAGS ?= -std=c++17 -O3 -Wall -Wextra -pthread

help:
	@echo "runtime/pool targets:"
	@echo "  make test-cli   # Build and run zero-dependency correctness suite (Global/MutexWS/Chase-Lev)"
	@echo "  make bench-cli  # Run 1..16 thread fork-join scaling benchmark -> bench-report-v1.1"
	@echo "  make clean      # Remove ../.local/pool_cli_bench"

../.local/pool_cli_bench: include/wstp/lockfree_ws_deque.h include/wstp/thread_pool.h src/ws_deque.cc src/thread_pool.cc bench/pool_cli_bench.cpp
	@mkdir -p ../.local/runs
	$(CXX) $(CXXFLAGS) -Iinclude -I../../libs/bench_report_cpp \
	  src/ws_deque.cc src/thread_pool.cc bench/pool_cli_bench.cpp \
	  -o ../.local/pool_cli_bench

test-cli: ../.local/pool_cli_bench
	../.local/pool_cli_bench --test-only

bench-cli: ../.local/pool_cli_bench
	@mkdir -p ../.local/runs
	python3 -c 'import json, subprocess, sys; from pathlib import Path; sys.path.insert(0, "../../libs"); from bench_report import append_ledger, collect_env_info, stamp_now, validate_report; env = collect_env_info(Path("..")); sha = env["git_sha"][:8]; out = Path("../.local/runs") / (stamp_now() + "-" + sha) / "bench-report.json"; out.parent.mkdir(parents=True, exist_ok=True); subprocess.run(["../.local/pool_cli_bench", "--json", str(out), "--git-sha", env["git_sha"], "--cpu", env["cpu"], "--os", env["os"], "--host-fp", env.get("host_fingerprint", "")], check=True); payload = json.loads(out.read_text(encoding="utf-8")); validate_report(payload); append_ledger(Path("../.local/ledger.jsonl"), out, payload)'

clean:
	rm -f ../.local/pool_cli_bench
