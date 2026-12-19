# Syntax & ShellCheck wrapper for shell/

SHELL_SCRIPTS := $(shell find bin docker fio mysql -maxdepth 3 -type f -name '*.sh' ! -path '*/vendor/*' 2>/dev/null | sort)

.PHONY: help doctor lint

help:
	@echo "shell/ targets:"
	@echo "  make doctor  - Check bash and optional shellcheck availability"
	@echo "  make lint    - Syntax-check all shell/**/*.sh with bash -n (+ shellcheck if installed)"

doctor:
	@echo "=== shell/ Doctor ==="
	@printf "bash:       "
	@bash --version | head -n1
	@printf "shellcheck: "
	@if command -v shellcheck >/dev/null 2>&1; then shellcheck --version | sed -n '2p'; else echo "not installed (optional)"; fi
	@echo "scripts:    $(words $(SHELL_SCRIPTS)) .sh files"

lint:
	@for f in $(SHELL_SCRIPTS); do \
		bash -n "$$f" || exit 1; \
	done
	@echo "bash -n: $(words $(SHELL_SCRIPTS)) scripts ok"
	@if command -v shellcheck >/dev/null 2>&1; then \
		shellcheck -S warning $(SHELL_SCRIPTS); \
		echo "shellcheck -S warning: $(words $(SHELL_SCRIPTS)) scripts ok"; \
	else \
		echo "SKIP: shellcheck not installed"; \
	fi
