CXX ?= g++
MODE ?= debug
STD ?= auto
EXTRA_CXXFLAGS ?=
LDFLAGS ?= -pthread

ifeq ($(STD),auto)
STD_FLAG := $(shell $(CXX) -std=c++20 -x c++ -fsyntax-only /dev/null 2>/dev/null && echo -std=c++20 || ($(CXX) -std=c++2a -x c++ -fsyntax-only /dev/null 2>/dev/null && echo -std=c++2a || echo -std=c++17))
else
STD_FLAG := -std=$(STD)
endif

ifeq ($(MODE),debug)
MODE_FLAGS := -O0 -g -fno-omit-frame-pointer -Wall -Wextra
else ifeq ($(MODE),release)
MODE_FLAGS := -O2 -DNDEBUG -Wall
else ifeq ($(MODE),asan)
MODE_FLAGS := -O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -fno-sanitize-recover=all -Wall -Wextra
else
$(error Unknown MODE '$(MODE)'. Expected: debug, release, or asan)
endif

CXXFLAGS = $(STD_FLAG) $(MODE_FLAGS) $(EXTRA_CXXFLAGS)

# Support calling this Makefile with -f from subdirectories.
MAKEFILE_PATH := $(abspath $(lastword $(MAKEFILE_LIST)))
MAKEFILE_DIR := $(dir $(MAKEFILE_PATH))
CURRENT_DIR := $(abspath .)

ifeq ($(MAKEFILE_DIR),$(CURRENT_DIR)/)
BASE_DIR :=
else
BASE_DIR := $(MAKEFILE_DIR)
endif

BIN_ROOT := $(BASE_DIR)bin
BIN_DIR := $(BIN_ROOT)/$(MODE)
SRC_LEETCODE_DIR := $(BASE_DIR)src/leetcode
SRC_HACKERRANK_DIR := $(BASE_DIR)src/hackerrank
SRC_ALGO_DIR := $(BASE_DIR)src/algo
SRC_LCR_DIR := $(BASE_DIR)src/lcr
SRC_DAILYPROGRAMMER_DIR := $(BASE_DIR)src/dailyprogrammer
SRC_MSJD_DIR := $(BASE_DIR)src/msjd
SRC_OI_DIR := $(BASE_DIR)src/oi

SMOKE_TARGETS := oi_prefix_sum algo_dsu algo_fenwick leetcode_1102 lcr_161
OI_TEST_TARGETS := oi_prefix_sum oi_ternary_search oi_tree_difference oi_segment_tree_rollback_dsu_test
ALGO_TEST_TARGETS := algo_dsu algo_fenwick algo_sparse_table algo_monotonic_queue algo_segment_tree algo_rosetta_walkv

.PHONY: help doctor test smoke test-oi test-algo algo_all new clean

# Pattern rules (build into bin/<MODE>/)
leetcode_%: $(SRC_LEETCODE_DIR)/leetcode_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

lcr_%: $(SRC_LCR_DIR)/lcr_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

hackerrank_%: $(SRC_HACKERRANK_DIR)/hackerrank_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

algo_%: $(SRC_ALGO_DIR)/algo_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

concurrent_%: $(SRC_ALGO_DIR)/concurrent/concurrent_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

dp_%: $(SRC_DAILYPROGRAMMER_DIR)/dp_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

jd_%: $(SRC_MSJD_DIR)/jd_%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

oi%: $(SRC_OI_DIR)/oi%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $(BIN_DIR)/$@ $< $(LDFLAGS)

# Build and execute targets
run_leetcode_%: leetcode_%
	$(BIN_DIR)/leetcode_$* $(ARGS)

run_lcr_%: lcr_%
	$(BIN_DIR)/lcr_$* $(ARGS)

run_hackerrank_%: hackerrank_%
	$(BIN_DIR)/hackerrank_$* $(ARGS)

run_algo_%: algo_%
	$(BIN_DIR)/algo_$* $(ARGS)

run_concurrent_%: concurrent_%
	$(BIN_DIR)/concurrent_$* $(ARGS)

run_dp_%: dp_%
	$(BIN_DIR)/dp_$* $(ARGS)

run_jd_%: jd_%
	$(BIN_DIR)/jd_$* $(ARGS)

run_oi%: oi%
	$(BIN_DIR)/oi$* $(ARGS)

smoke: $(SMOKE_TARGETS)
	@for t in $(SMOKE_TARGETS); do \
		echo "=== RUN $$t ($(MODE)) ==="; \
		$(BIN_DIR)/$$t || exit 1; \
	done
	@echo "smoke: $(words $(SMOKE_TARGETS)) targets passed ($(MODE), $(STD_FLAG))"

test: smoke

test-oi: $(OI_TEST_TARGETS)
	@for t in $(OI_TEST_TARGETS); do \
		echo "=== RUN $$t ($(MODE)) ==="; \
		$(BIN_DIR)/$$t || exit 1; \
	done
	@echo "test-oi: $(words $(OI_TEST_TARGETS)) targets passed ($(MODE))"

test-algo: $(ALGO_TEST_TARGETS)
	@for t in $(ALGO_TEST_TARGETS); do \
		echo "=== RUN $$t ($(MODE)) ==="; \
		$(BIN_DIR)/$$t || exit 1; \
	done
	@echo "test-algo: $(words $(ALGO_TEST_TARGETS)) targets passed ($(MODE))"

algo_all: $(patsubst $(SRC_ALGO_DIR)/algo_%.cc,algo_%,$(wildcard $(SRC_ALGO_DIR)/algo_*.cc))

$(BIN_DIR)/%: $(SRC_ALGO_DIR)/%.cc
	@mkdir -p $(BIN_DIR)
	$(CXX) $(CXXFLAGS) -o $@ $< $(LDFLAGS)

doctor:
	@echo "=== cc/algo Doctor ==="
	@printf "CXX:      "
	@$(CXX) --version | head -n1
	@echo "STD_FLAG: $(STD_FLAG)"
	@echo "MODE:     $(MODE) ($(MODE_FLAGS))"
	@printf "ASan:     "
	@if printf 'int main(){return 0;}\n' | $(CXX) -x c++ -fsanitize=address,undefined -o /dev/null - 2>/dev/null; then \
		echo "available"; \
	else \
		echo "unavailable"; \
	fi
	@echo "Sources:  algo=$$(ls -1 $(SRC_ALGO_DIR)/algo_*.cc 2>/dev/null | wc -l | tr -d ' '), oi=$$(ls -1 $(SRC_OI_DIR)/oi*.cc 2>/dev/null | wc -l | tr -d ' '), leetcode=$$(ls -1 $(SRC_LEETCODE_DIR)/leetcode_*.cc 2>/dev/null | wc -l | tr -d ' '), lcr=$$(ls -1 $(SRC_LCR_DIR)/lcr_*.cc 2>/dev/null | wc -l | tr -d ' ')"

new:
	@if [ -z "$(TYPE)" ] || [ -z "$(NAME)" ]; then \
		echo "Usage: make new TYPE=algo|oi|leetcode|lcr NAME=<name>" >&2; \
		exit 2; \
	fi
	@case "$(TYPE)" in \
		algo) target="$(SRC_ALGO_DIR)/algo_$(NAME).cc"; run_cmd="make run_algo_$(NAME)" ;; \
		oi) target="$(SRC_OI_DIR)/oi_$(NAME).cc"; run_cmd="make run_oi_$(NAME)" ;; \
		leetcode) target="$(SRC_LEETCODE_DIR)/leetcode_$(NAME).cc"; run_cmd="make run_leetcode_$(NAME)" ;; \
		lcr) target="$(SRC_LCR_DIR)/lcr_$(NAME).cc"; run_cmd="make run_lcr_$(NAME)" ;; \
		*) echo "Unsupported TYPE='$(TYPE)'. Use algo, oi, leetcode, or lcr." >&2; exit 2 ;; \
	esac; \
	if [ -e "$$target" ]; then \
		echo "Refusing to overwrite existing $$target" >&2; \
		exit 1; \
	fi; \
	printf '%s\n' \
		'// Topic: $(NAME)' \
		'// Time: O(...)  Space: O(...)' \
		'#include "../include/fwd.h"' \
		'' \
		'namespace {' \
		'' \
		'int SolveExample(int x) {' \
		'    return x * 2;' \
		'}' \
		'' \
		'}  // namespace' \
		'' \
		'int main() {' \
		'    assert(SolveExample(21) == 42);' \
		'    cout << "[PASS] $(TYPE)_$(NAME)" << endl;' \
		'    return 0;' \
		'}' > "$$target"; \
	echo "Created $$target (run: $$run_cmd)"

clean:
	rm -rf $(BIN_ROOT)

help:
	@echo "cc/algo targets (MODE=debug|release|asan, STD=auto|c++20|c++2a|c++17):"
	@echo "  doctor             - Check compiler, C++ standard, ASan, and file counts"
	@echo "  smoke / test       - Build and execute representative targets across categories"
	@echo "  test-oi            - Build and execute src/oi/ self-tests"
	@echo "  test-algo          - Build and execute core src/algo/ data structure tests"
	@echo "  new TYPE=... NAME= - Scaffold a new algo|oi|leetcode|lcr file"
	@echo "  leetcode_<n>       - Build (e.g., make leetcode_1102)"
	@echo "  lcr_<n>            - Build (e.g., make lcr_161)"
	@echo "  algo_<name>        - Build (e.g., make algo_dsu)"
	@echo "  oi_<name>          - Build (e.g., make oi_prefix_sum)"
	@echo "  run_<target>       - Build and run (e.g., MODE=asan make run_oi_prefix_sum)"
	@echo "  algo_all           - Build all src/algo/algo_*.cc targets"
	@echo "  clean              - Remove bin/ outputs"
