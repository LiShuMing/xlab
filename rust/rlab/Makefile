# Unified Makefile for the rust/rlab workspace

CARGO ?= cargo

.PHONY: help doctor test test-idioms clippy clippy-idioms fmt doc bench

help:
	@echo "rust/rlab targets:"
	@echo "  make doctor         - Check rustc, cargo, clippy, and rustfmt versions"
	@echo "  make test-idioms    - Run zero-dependency idioms crate unit + doc tests"
	@echo "  make test           - Run full workspace tests"
	@echo "  make clippy-idioms  - Run strict clippy on idioms crate"
	@echo "  make clippy         - Run strict clippy across workspace (--all-targets -D warnings)"
	@echo "  make fmt            - Check formatting via cargo fmt --all -- --check"
	@echo "  make doc            - Build crate docs without dependencies"
	@echo "  make bench          - Run workspace benchmarks"

doctor:
	@echo "=== rust/rlab Doctor ==="
	@printf "rustc:   "
	@rustc --version
	@printf "cargo:   "
	@$(CARGO) --version
	@printf "clippy:  "
	@$(CARGO) clippy --version
	@printf "rustfmt: "
	@$(CARGO) fmt --version

test-idioms:
	$(CARGO) test -p idioms

test:
	$(CARGO) test --workspace

clippy-idioms:
	$(CARGO) clippy -p idioms --all-targets -- -D warnings

clippy:
	$(CARGO) clippy --workspace --all-targets -- -D warnings

fmt:
	$(CARGO) fmt --all -- --check

doc:
	$(CARGO) doc -p idioms --no-deps

bench:
	$(CARGO) bench --workspace
