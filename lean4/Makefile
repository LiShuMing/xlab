# Thin wrapper around Lake for lean4/ (auto-activates tools/learning-env.sh when installed)

SHELL := /usr/bin/env bash
LAKE ?= lake
LEARNING_ENV := ../tools/learning-env.sh
WITH_ENV = if ! command -v $(LAKE) >/dev/null 2>&1 && [ -f "$(LEARNING_ENV)" ]; then source "$(LEARNING_ENV)"; fi

.PHONY: help doctor build test run clean

help:
	@echo "lean4/ targets (auto-sources tools/learning-env.sh if installed):"
	@echo "  make doctor  - Check lean and lake availability"
	@echo "  make build   - Build xlab-lean and xlab-tests (warnings fail build)"
	@echo "  make test    - Build and execute xlab-tests"
	@echo "  make run     - Build and execute xlab-lean"
	@echo "  make clean   - Remove .lake/build outputs"

doctor:
	@set -euo pipefail; $(WITH_ENV); \
	echo "=== lean4/ Doctor ==="; \
	printf "lean: "; \
	if command -v lean >/dev/null 2>&1; then lean --version; else echo "NOT INSTALLED (run: bash tools/setup_tools.sh lean4)"; fi; \
	printf "lake: "; \
	if command -v $(LAKE) >/dev/null 2>&1; then $(LAKE) --version; else echo "NOT INSTALLED"; fi

build:
	@set -euo pipefail; $(WITH_ENV); $(LAKE) build xlab-lean xlab-tests

test: build
	@set -euo pipefail; $(WITH_ENV); $(LAKE) exe xlab-tests

run: build
	@set -euo pipefail; $(WITH_ENV); $(LAKE) exe xlab-lean

clean:
	@set -euo pipefail; $(WITH_ENV); $(LAKE) clean
