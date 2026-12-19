UNAME_S  := $(shell uname -s)
UNAME_M  := $(shell uname -m)

CC       ?= $(shell command -v clang >/dev/null 2>&1 && echo clang || echo cc)
CFLAGS   ?= -std=c11 -O3 -Wall -Wextra -Wpedantic -pthread -Icommon
LDFLAGS  ?= -pthread -lm

IMPLS    := 01_atomic 02_stat_perthread 03_stat_end 04_lim_simple 05_lim_atomic 06_lim_sig 07_striped 08_lim_membarrier
COMMON_H := common/counter.h common/os_platform.h

BIN_DIR  ?= bin
RUN_DIR  := $(if $(filter /%,$(BIN_DIR)),$(BIN_DIR),./$(BIN_DIR))
TESTS    := $(addprefix $(BIN_DIR)/test_,$(IMPLS))
BENCHES  := $(addprefix $(BIN_DIR)/bench_,$(IMPLS))
TSAN_BINS:= $(addprefix $(BIN_DIR)/tsan_,$(IMPLS))

# False-sharing matrix (works on both ARM64 and x86_64)
FS_SPECIAL := \
	$(BIN_DIR)/bench_02_stat_cl8 \
	$(BIN_DIR)/bench_02_stat_cl64 \
	$(BIN_DIR)/bench_02_stat_cl128

# ARM64-only LL/SC vs LSE specialty targets
ifeq ($(filter arm64 aarch64,$(UNAME_M)),$(UNAME_M))
ARM_SPECIAL := \
	$(BIN_DIR)/bench_01_atomic_llsc \
	$(BIN_DIR)/bench_01_atomic_lse
else
ARM_SPECIAL :=
endif

# macOS symbols have leading underscore and use LLVM objdump flag
ifeq ($(UNAME_S),Darwin)
OBJDUMP_SYM_FLAG := --disassemble-symbols=_counter_add
else
OBJDUMP_SYM_FLAG := --disassemble=counter_add
endif

DURATION_MS ?= 400
WARMUP_MS   ?= 200
REPEATS     ?= 1

.PHONY: help all test test-tsan bench bench-scaling bench-arm-atomics bench-false-sharing bench-rw-mix bench-batch report disasm clean

help:
	@echo "counting lab targets (CC=$(CC), BIN_DIR=$(BIN_DIR)):"
	@echo "  make all                  # Compile all 7 counter tests and benchmarks"
	@echo "  make test                 # Run correctness & invariant stress tests for all 7 counters"
	@echo "  make test-tsan            # Run ThreadSanitizer tests for all 7 counters"
	@echo "  make bench                # Run full benchmark suite (scaling/false-sharing/rw-mix/batch)"
	@echo "  make report               # Run quick/standard CSV suite and emit .local/bench-report.json"
	@echo "  make disasm               # Disassemble hot counter_add paths"
	@echo "  make clean                # Remove $(BIN_DIR)"

all: $(TESTS) $(BENCHES) $(FS_SPECIAL) $(ARM_SPECIAL)

$(BIN_DIR):
	@mkdir -p $(BIN_DIR)

$(BIN_DIR)/test_%: impl/%.c tests/test_invariants.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -o $@ impl/$*.c tests/test_invariants.c $(LDFLAGS)

$(BIN_DIR)/bench_%: impl/%.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -DARCH_TAG='"native"' -o $@ impl/$*.c bench/bench_runner.c $(LDFLAGS)

$(BIN_DIR)/tsan_%: impl/%.c tests/test_invariants.c $(COMMON_H) | $(BIN_DIR)
	$(CC) -std=c11 -O1 -g -fsanitize=thread -Wall -Wextra -pthread -Icommon -o $@ impl/$*.c tests/test_invariants.c $(LDFLAGS)

# ARM64 LL/SC (ARMv8.0, override Apple Clang default apple-m1 CPU) vs LSE (ARMv8.1+)
$(BIN_DIR)/bench_01_atomic_llsc: impl/01_atomic.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -mcpu=generic -march=armv8-a+nolse -mno-outline-atomics -DARCH_TAG='"v8.0-llsc"' -o $@ impl/01_atomic.c bench/bench_runner.c $(LDFLAGS)

$(BIN_DIR)/bench_01_atomic_lse: impl/01_atomic.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -march=armv8.1-a -DARCH_TAG='"v8.1-lse"' -o $@ impl/01_atomic.c bench/bench_runner.c $(LDFLAGS)

# False Sharing matrix: 8B vs 64B vs 128B alignment
$(BIN_DIR)/bench_02_stat_cl8: impl/02_stat_perthread.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -DCACHE_LINE_SIZE=8 -DARCH_TAG='"cl8"' -o $@ impl/02_stat_perthread.c bench/bench_runner.c $(LDFLAGS)

$(BIN_DIR)/bench_02_stat_cl64: impl/02_stat_perthread.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -DCACHE_LINE_SIZE=64 -DARCH_TAG='"cl64"' -o $@ impl/02_stat_perthread.c bench/bench_runner.c $(LDFLAGS)

$(BIN_DIR)/bench_02_stat_cl128: impl/02_stat_perthread.c bench/bench_runner.c $(COMMON_H) | $(BIN_DIR)
	$(CC) $(CFLAGS) -DCACHE_LINE_SIZE=128 -DARCH_TAG='"cl128"' -o $@ impl/02_stat_perthread.c bench/bench_runner.c $(LDFLAGS)

test: $(TESTS)
	@for impl in $(IMPLS); do "$(RUN_DIR)/test_$$impl"; done

test-tsan: $(TSAN_BINS)
	@for impl in $(IMPLS); do "$(RUN_DIR)/tsan_$$impl"; done

bench-scaling: $(BENCHES)
	@echo "=== Experiment 1: Pure-Write Scaling (1, 2, 4, 8, 10, 14 threads) ==="
	@for impl in $(IMPLS); do \
		for th in 1 2 4 8 10 14; do \
			"$(RUN_DIR)/bench_$$impl" --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		done; \
		echo "---"; \
	done

bench-arm-atomics: $(ARM_SPECIAL)
	@if [ -z "$(ARM_SPECIAL)" ]; then echo "Skipping ARM64 LL/SC vs LSE on $(UNAME_M)"; exit 0; fi
	@echo "=== Experiment 2: ARM64 LL/SC (v8.0) vs LSE (v8.1+) ==="
	@for th in 1 2 4 8 10 14; do \
		"$(RUN_DIR)/bench_01_atomic_llsc" --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		"$(RUN_DIR)/bench_01_atomic_lse"  --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
	done

bench-false-sharing: $(FS_SPECIAL)
	@echo "=== Experiment 3: Cache-Line False Sharing (8B vs 64B vs 128B) ==="
	@for th in 1 2 4 8 10; do \
		"$(RUN_DIR)/bench_02_stat_cl8"   --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		"$(RUN_DIR)/bench_02_stat_cl64"  --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		"$(RUN_DIR)/bench_02_stat_cl128" --threads $$th --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
	done

bench-rw-mix: $(BIN_DIR)/bench_01_atomic $(BIN_DIR)/bench_02_stat_perthread $(BIN_DIR)/bench_04_lim_simple $(BIN_DIR)/bench_07_striped
	@echo "=== Experiment 4: Read/Write Mix Crossover (8 threads, read=0%, 0.1%, 1%, 10%) ==="
	@for pct in 0 0.1 1 10; do \
		for impl in 01_atomic 02_stat_perthread 04_lim_simple 07_striped; do \
			"$(RUN_DIR)/bench_$$impl" --threads 8 --read-pct $$pct --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		done; \
		echo "---"; \
	done

bench-batch: $(BIN_DIR)/bench_04_lim_simple $(BIN_DIR)/bench_05_lim_atomic $(BIN_DIR)/bench_06_lim_sig $(BIN_DIR)/bench_08_lim_membarrier
	@echo "=== Experiment 5: Limit Counter Batch-Size Scaling (8 threads) ==="
	@for b in 256 1024 8192 65536; do \
		for impl in 04_lim_simple 05_lim_atomic 06_lim_sig 08_lim_membarrier; do \
			"$(RUN_DIR)/bench_$$impl" --threads 8 --batch $$b --duration-ms $(DURATION_MS) --warmup-ms $(WARMUP_MS) --repeats $(REPEATS); \
		done; \
		echo "---"; \
	done

bench-limit-steal: $(BIN_DIR)/bench_04_lim_simple $(BIN_DIR)/bench_05_lim_atomic $(BIN_DIR)/bench_06_lim_sig $(BIN_DIR)/bench_08_lim_membarrier
	@echo "=== Experiment 6: Exact Limit Stealing Slow Path (8 threads, limit=500000, batch=1024) ==="
	@for impl in 04_lim_simple 05_lim_atomic 06_lim_sig 08_lim_membarrier; do \
		"$(RUN_DIR)/bench_$$impl" --threads 8 --limit 500000 --batch 1024 --duration-ms $(DURATION_MS) --warmup-ms 20 --repeats $(REPEATS) --json; \
	done

bench: bench-scaling bench-arm-atomics bench-false-sharing bench-rw-mix bench-batch

REPORT_SUITE ?= quick
REPORT_OUT   ?= .local/runs/latest/bench-report.json

report: $(BENCHES)
	python3 tools/report.py --run --bin-dir "$(BIN_DIR)" --suite "$(REPORT_SUITE)" --output "$(REPORT_OUT)"

disasm: $(ARM_SPECIAL) $(BIN_DIR)/bench_02_stat_perthread $(BIN_DIR)/bench_05_lim_atomic $(BIN_DIR)/bench_06_lim_sig
	@echo "=== Disassembly: counter_add ($(UNAME_S)/$(UNAME_M)) ==="
	@for b in $(notdir $(ARM_SPECIAL)) bench_02_stat_perthread bench_05_lim_atomic bench_06_lim_sig; do \
		echo ">>> $$b"; \
		objdump -d $(OBJDUMP_SYM_FLAG) $(BIN_DIR)/$$b; \
	done

clean:
	rm -rf $(BIN_DIR)
