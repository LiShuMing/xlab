.PHONY: help all test test-san clean

BUILD      ?= .local/build
BUILD_SAN  ?= .local/build-san
CMAKE_ARGS ?=

help:
	@echo "tinykv lab targets (BUILD=$(BUILD), CMAKE_ARGS=$(CMAKE_ARGS)):"
	@echo "  make all        # Build Release library and unit tests"
	@echo "  make test       # Build and run Release CTest suite"
	@echo "  make test-san   # Build and run Debug CTest suite with ASAN + UBSAN"
	@echo "  make clean      # Remove $(BUILD) and $(BUILD_SAN)"

all:
	cmake -S . -B "$(BUILD)" -DCMAKE_BUILD_TYPE=Release $(CMAKE_ARGS)
	cmake --build "$(BUILD)" --parallel 2

test: all
	ctest --test-dir "$(BUILD)" --output-on-failure --no-tests=error --timeout 60

test-san:
	cmake -S . -B "$(BUILD_SAN)" -DCMAKE_BUILD_TYPE=Debug -DTINYKV_SANITIZE=ON $(CMAKE_ARGS)
	cmake --build "$(BUILD_SAN)" --parallel 2
	ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
	  ctest --test-dir "$(BUILD_SAN)" --output-on-failure --no-tests=error --timeout 120

clean:
	rm -rf "$(BUILD)" "$(BUILD_SAN)"
