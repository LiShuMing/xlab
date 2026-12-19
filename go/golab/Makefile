# Makefile for go/golab (Go 1.26 idioms + standalone LeetCode katas)

GO ?= go
SRC_DIR := src/leetcode
OUTPUT_DIR := bin

LEETCODE_FILES := $(wildcard $(SRC_DIR)/leetcode_*.go)
LEETCODE_BINS := $(patsubst $(SRC_DIR)/leetcode_%.go,$(OUTPUT_DIR)/leetcode_%,$(LEETCODE_FILES))

.PHONY: help doctor test vet lint fmt bench all list clean

help:
	@echo "go/golab targets:"
	@echo "  make doctor         - Verify Go version and optional golangci-lint"
	@echo "  make test           - Run race-enabled idiom tests (go test -race -count=1 ./idioms/...)"
	@echo "  make vet            - Run go vet ./idioms/..."
	@echo "  make lint           - Run go vet + golangci-lint (when installed)"
	@echo "  make fmt            - Check gofmt formatting (fails if unformatted)"
	@echo "  make bench          - Run idiom microbenchmarks"
	@echo "  make leetcode_<id>  - Build and run a standalone kata (example: make leetcode_433)"
	@echo "  make list           - List available LeetCode files"
	@echo "  make clean          - Remove built kata binaries"

doctor:
	@echo "=== go/golab Doctor ==="
	@printf "go:            "
	@if command -v $(GO) >/dev/null 2>&1; then $(GO) version; else echo "MISSING"; exit 1; fi
	@printf "golangci-lint: "
	@if command -v golangci-lint >/dev/null 2>&1; then golangci-lint --version | head -n1; else echo "not installed (optional)"; fi

test:
	$(GO) test -race -count=1 -v ./idioms/...

vet:
	$(GO) vet ./idioms/...

lint: vet
	@if command -v golangci-lint >/dev/null 2>&1; then \
		golangci-lint run ./idioms/...; \
	else \
		echo "SKIP: golangci-lint not installed (install: bash ../../tools/setup_tools.sh golangci-lint)"; \
	fi

fmt:
	@unformatted=$$(gofmt -l idioms src); \
	if [ -n "$$unformatted" ]; then \
		echo "Unformatted Go files:"; \
		echo "$$unformatted"; \
		exit 1; \
	fi; \
	echo "gofmt: ok"

bench:
	$(GO) test -run='^$$' -bench=. -benchmem ./idioms/...

all: $(LEETCODE_BINS)

$(OUTPUT_DIR)/leetcode_%: $(SRC_DIR)/leetcode_%.go
	@mkdir -p $(OUTPUT_DIR)
	$(GO) build -o $@ $<

leetcode_%: $(OUTPUT_DIR)/leetcode_%
	./$(OUTPUT_DIR)/$@

list:
	@echo "Available LeetCode problems:"
	@for f in $(LEETCODE_FILES); do echo "  - $$f"; done

clean:
	rm -rf $(OUTPUT_DIR)
