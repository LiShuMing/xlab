.PHONY: help deps deps-kqueue build test bench clean
BACKENDS ?= epoll uring
help:
	@echo "async-io lab targets (BACKENDS=$(BACKENDS)):"
	@echo "  make deps         # Bootstrap local liburing dependency"
	@echo "  make deps-kqueue  # Bootstrap optional Linux libkqueue compatibility dependency"
	@echo "  make build        # Build uring library and RingServer"
	@echo "  make test         # Run CTest and Python integration tests"
	@echo "  make bench        # Run benchmark suite across configured BACKENDS"
	@echo "  make clean        # Remove local build/ artifacts"
deps:
	bash scripts/bootstrap-liburing.sh
deps-kqueue:
	bash scripts/bootstrap-libkqueue.sh
build:
	bash scripts/build.sh
test:
	ctest --test-dir build/uring --output-on-failure
	ctest --test-dir build/server --output-on-failure
	python3 scripts/integration_test.py --build build/server --backends $(BACKENDS)
bench:
	python3 scripts/benchmark.py --build build --out results/latest --backends $(BACKENDS)
clean:
	rm -rf build
