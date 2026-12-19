# Zero-dependency TypeScript playground (Node 22.18+ native type stripping + tsc)

NODE ?= node
TSC ?= tsc

.PHONY: help doctor typecheck test check

help:
	@echo "typescript/ targets:"
	@echo "  make doctor     - Verify Node >= 22.18 and tsc availability"
	@echo "  make typecheck  - Run strict tsc --noEmit"
	@echo "  make test       - Run native Node test suite (node --test idioms/*.test.ts)"
	@echo "  make check      - Run typecheck followed by test"

doctor:
	@echo "=== typescript/ Doctor ==="
	@printf "node: "
	@if command -v $(NODE) >/dev/null 2>&1; then $(NODE) -v; else echo "MISSING"; exit 1; fi
	@printf "tsc:  "
	@if command -v $(TSC) >/dev/null 2>&1; then $(TSC) -v; else echo "MISSING"; exit 1; fi

typecheck:
	$(TSC) -p tsconfig.json --noEmit

test:
	$(NODE) --test idioms/*.test.ts

check: typecheck test
