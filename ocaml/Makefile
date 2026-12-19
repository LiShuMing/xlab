# Thin wrapper around Dune for ocaml/ (auto-activates tools/learning-env.sh when installed)

SHELL := /usr/bin/env bash
DUNE ?= dune
LEARNING_ENV := ../tools/learning-env.sh
WITH_ENV = if ! command -v $(DUNE) >/dev/null 2>&1 && [ -f "$(LEARNING_ENV)" ]; then source "$(LEARNING_ENV)"; fi

.PHONY: help doctor build test run fmt clean

help:
	@echo "ocaml/ targets (auto-sources tools/learning-env.sh if installed):"
	@echo "  make doctor  - Check ocaml, dune, and ocamlformat availability"
	@echo "  make build   - Build library, demo, and test executables"
	@echo "  make test    - Run dune runtest"
	@echo "  make run     - Execute ocaml-lab demo"
	@echo "  make fmt     - Verify formatting via dune build @fmt"
	@echo "  make clean   - Remove _build/"

doctor:
	@set -euo pipefail; $(WITH_ENV); \
	echo "=== ocaml/ Doctor ==="; \
	printf "ocaml:       "; \
	if command -v ocaml >/dev/null 2>&1; then ocaml -version; else echo "NOT INSTALLED (run: bash tools/setup_tools.sh ocaml)"; fi; \
	printf "dune:        "; \
	if command -v $(DUNE) >/dev/null 2>&1; then $(DUNE) --version; else echo "NOT INSTALLED"; fi; \
	printf "ocamlformat: "; \
	if command -v ocamlformat >/dev/null 2>&1; then ocamlformat --version; else echo "not installed (optional)"; fi

build:
	@set -euo pipefail; $(WITH_ENV); $(DUNE) build

test:
	@set -euo pipefail; $(WITH_ENV); $(DUNE) runtest

run:
	@set -euo pipefail; $(WITH_ENV); $(DUNE) exec ocaml-lab

fmt:
	@set -euo pipefail; $(WITH_ENV); $(DUNE) build @fmt

clean:
	@set -euo pipefail; $(WITH_ENV); $(DUNE) clean
