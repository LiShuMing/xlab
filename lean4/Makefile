# Thin wrapper around Lake for lean4/ (activate via `source tools/learning-env.sh`)

LAKE ?= lake

.PHONY: help doctor build test run clean

help:
	@echo "lean4/ targets (run 'source tools/learning-env.sh' from repo root first):"
	@echo "  make doctor  - Check lean and lake availability"
	@echo "  make build   - Build xlab-lean and xlab-tests (warnings fail build)"
	@echo "  make test    - Build and execute xlab-tests"
	@echo "  make run     - Build and execute xlab-lean"
	@echo "  make clean   - Remove .lake/build outputs"

doctor:
	@echo "=== lean4/ Doctor ==="
	@printf "lean: "
	@if command -v lean >/dev/null 2>&1; then lean --version; else echo "NOT ACTIVATED (run: bash tools/setup-learning.sh lean4 && source tools/learning-env.sh)"; fi
	@printf "lake: "
	@if command -v $(LAKE) >/dev/null 2>&1; then $(LAKE) --version; else echo "NOT ACTIVATED"; fi

build:
	$(LAKE) build xlab-lean xlab-tests

test: build
	$(LAKE) exe xlab-tests

run: build
	$(LAKE) exe xlab-lean

clean:
	$(LAKE) clean
