# Thin wrapper around Dune for ocaml/ (activate via `source tools/learning-env.sh`)

DUNE ?= dune

.PHONY: help doctor build test run fmt clean

help:
	@echo "ocaml/ targets (run 'source tools/learning-env.sh' from repo root first):"
	@echo "  make doctor  - Check ocaml, dune, and ocamlformat availability"
	@echo "  make build   - Build library, demo, and test executables"
	@echo "  make test    - Run dune runtest"
	@echo "  make run     - Execute ocaml-lab demo"
	@echo "  make fmt     - Verify formatting via dune build @fmt"
	@echo "  make clean   - Remove _build/"

doctor:
	@echo "=== ocaml/ Doctor ==="
	@printf "ocaml:       "
	@if command -v ocaml >/dev/null 2>&1; then ocaml -version; else echo "NOT ACTIVATED (run: bash tools/setup-learning.sh ocaml && source tools/learning-env.sh)"; fi
	@printf "dune:        "
	@if command -v $(DUNE) >/dev/null 2>&1; then $(DUNE) --version; else echo "NOT ACTIVATED"; fi
	@printf "ocamlformat: "
	@if command -v ocamlformat >/dev/null 2>&1; then ocamlformat --version; else echo "not installed (optional)"; fi

build:
	$(DUNE) build

test:
	$(DUNE) runtest

run:
	$(DUNE) exec ocaml-lab

fmt:
	$(DUNE) build @fmt

clean:
	$(DUNE) clean
