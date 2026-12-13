PYTHON ?= python3
PYTHONPATH := src

.PHONY: help doctor setup-datus render-config verify-mechanisms prepare-cygnus prompts run-repl run-otlp-smoke run-mcp run-e2e test clean

help:
	@echo "datus-lab targets:"
	@echo "  make test               Run offline unit tests (stdlib only)"
	@echo "  make doctor             Inspect toolchain, repos, ~/.env LLM_* readiness, sandbox, OTLP"
	@echo "  make setup-datus        Sync \$$DATUS_REPO/.venv in place via uv (zero copy)"
	@echo "  make render-config      Render isolated .local/conf/agent.yml (target=env_llm, OTLP on)"
	@echo "  make verify-mechanisms  Run Stage 2 deterministic mechanism checks (no LLM tokens)"
	@echo "  make prepare-cygnus     Export sanitized 9-column Cygnus governance CSV to .local/data/"
	@echo "  make run-repl           Start Datus REPL with allowlisted ~/.env LLM_* variables"
	@echo "  make run-otlp-smoke     Run Stage 1 single traced query against local OTLP collector"
	@echo "  make run-mcp            Start Datus stdio MCP server for codex/agy integration"
	@echo "  make run-e2e            Run full Stage 1-3 E2E suite (DB, FTS KB, MCP, live LLM+OTLP, Cygnus CSV)"
	@echo "  make prompts            Print curated Stage 1-3 verification prompts"
	@echo "  make clean              Remove generated .local/ artifacts"

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

doctor:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli doctor

setup-datus:
	./scripts/setup-datus.sh

render-config:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli render-config

verify-mechanisms:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli verify-mechanisms

prepare-cygnus:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli prepare-cygnus

run-repl:
	./scripts/run-datus.sh --datasource california_schools

run-otlp-smoke:
	./scripts/run-otlp-smoke.sh

run-mcp:
	./scripts/run-mcp.sh california_schools

run-e2e:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli run-e2e --with-visual-report

prompts:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m datus_lab.cli prompts

clean:
	rm -rf .local
