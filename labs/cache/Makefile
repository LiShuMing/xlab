.PHONY: help all test quick report clean
BUILD ?= .local/build
help:
	@echo "cache lab targets (BUILD=$(BUILD)):"
	@echo "  make all      # Build Release C++ cache_bench and cache_probe"
	@echo "  make test     # Run C++ policy contracts and Python report tests via ctest"
	@echo "  make quick    # Run quick benchmark suite (-> .local/)"
	@echo "  make report   # Run standard benchmark suite and render offline HTML/JSON report"
	@echo "  make clean    # Remove $(BUILD)"
all:
	cmake -S . -B $(BUILD) -DCMAKE_BUILD_TYPE=Release
	cmake --build $(BUILD) --parallel 2
test: all
	ctest --test-dir $(BUILD) --output-on-failure
quick:
	python3 tools/run.py --suite quick
report:
	python3 tools/run.py --suite standard
clean:
	rm -rf $(BUILD)
