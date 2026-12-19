# Zero-dependency Java 21 LTS playground (auto-discovers ~/.local/opt/jdk-21)

SHELL := /usr/bin/env bash
OUT_DIR := .local/classes
SRC_FILES := $(sort $(wildcard src/xlab/idioms/*.java))
TEST_FILES := $(sort $(wildcard test/xlab/idioms/*.java))

# Pick JDK 21+ from explicit XLAB_JDK_HOME/JAVA_HOME, PATH, or user-local ~/.local/opt/jdk-21.
FIND_JDK = \
	jdk_bin=""; \
	for cand in "$${XLAB_JDK_HOME:-}" "$${JAVA_HOME:-}" "$$HOME/.local/opt/jdk-21"; do \
		if [ -n "$$cand" ] && [ -x "$$cand/bin/javac" ]; then \
			ver=$$("$$cand/bin/javac" -version 2>&1 | awk '{print $$2}' | cut -d. -f1); \
			if [ "$${ver:-0}" -ge 21 ] 2>/dev/null; then jdk_bin="$$cand/bin"; break; fi; \
		fi; \
	done; \
	if [ -z "$$jdk_bin" ] && command -v javac >/dev/null 2>&1; then \
		ver=$$(javac -version 2>&1 | awk '{print $$2}' | cut -d. -f1); \
		if [ "$${ver:-0}" -ge 21 ] 2>/dev/null; then jdk_bin="$$(dirname "$$(command -v javac)")"; fi; \
	fi; \
	if [ -z "$$jdk_bin" ]; then \
		echo "ERROR: JDK 21+ not found (install via: bash tools/setup_tools.sh jdk)" >&2; \
		exit 1; \
	fi

.PHONY: help doctor build test clean

help:
	@echo "java/idioms targets (zero-dep Java 21 LTS):"
	@echo "  make doctor  - Verify JDK 21+ javac and java availability"
	@echo "  make build   - Compile src/ and test/ with javac --release 21 -Xlint:all -Werror"
	@echo "  make test    - Build and run deterministic java -ea test suite"
	@echo "  make clean   - Remove .local/classes/"

doctor:
	@set -euo pipefail; $(FIND_JDK); \
	echo "=== java/idioms Doctor ==="; \
	printf "jdk_bin: %s\n" "$$jdk_bin"; \
	"$$jdk_bin/javac" -version; \
	"$$jdk_bin/java" -version 2>&1 | head -n 2

build:
	@set -euo pipefail; $(FIND_JDK); \
	mkdir -p "$(OUT_DIR)"; \
	"$$jdk_bin/javac" --release 21 -Xlint:all -Werror -d "$(OUT_DIR)" $(SRC_FILES) $(TEST_FILES)

test: build
	@set -euo pipefail; $(FIND_JDK); \
	"$$jdk_bin/java" -ea -cp "$(OUT_DIR)" xlab.idioms.IdiomsTest

clean:
	rm -rf "$(OUT_DIR)"
