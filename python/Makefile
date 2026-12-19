# Unified entrypoint for active python/ modules (idioms + projects)

PYTHON ?= python3
RUFF ?= ruff

.PHONY: help doctor test test-idioms lint

help:
	@echo "python/ targets:"
	@echo "  make doctor       - Check Python, uv, and ruff availability"
	@echo "  make test         - Run zero-dep offline stdlib suites (idioms)"
	@echo "  make test-idioms  - Run python/idioms unittest suite"
	@echo "  make lint         - Run ruff check and ruff format --check on idioms & strata-review"

doctor:
	@echo "=== python/ Doctor ==="
	@printf "python3: "
	@$(PYTHON) --version
	@printf "uv:      "
	@if command -v uv >/dev/null 2>&1; then uv --version; else echo "not installed (optional)"; fi
	@printf "ruff:    "
	@if command -v $(RUFF) >/dev/null 2>&1; then $(RUFF) --version; else echo "not installed"; fi

test: test-idioms

test-idioms:
	PYTHONPATH=idioms/src $(PYTHON) -B -m unittest discover -s idioms/tests -p 'test_*.py' -v

lint:
	$(RUFF) check idioms projects/strata-review
	$(RUFF) format --check idioms projects/strata-review
