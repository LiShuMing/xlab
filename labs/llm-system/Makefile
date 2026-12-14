.PHONY: setup test test-engine test-engine-cpu test-engine-mps test-engine-cuda \
        test-training test-bridge test-mechanisms bench-engine bench-bridge bench-mechanisms \
        report doctor clean

PYTHON ?= $(shell if [ -x training/.venv/bin/python ]; then echo training/.venv/bin/python; elif [ -x engine/.venv/bin/python ]; then echo engine/.venv/bin/python; else echo python3; fi)
TEST_DEVICE ?= auto
BENCH_DEVICE ?= auto

setup:
	$(MAKE) -C training setup

test: test-engine test-training test-bridge test-mechanisms

test-engine:
	$(MAKE) -C engine test TEST_DEVICE=$(TEST_DEVICE)

test-engine-cpu:
	$(MAKE) -C engine test-cpu

test-engine-mps:
	$(MAKE) -C engine test-mps

test-engine-cuda:
	$(MAKE) -C engine test-cuda

test-training:
	$(MAKE) -C training test

test-bridge:
	LLM_SYSTEM_TEST_DEVICE=$(TEST_DEVICE) PYTHONPATH=engine/src:training/src:bridge/src $(PYTHON) -m unittest discover -s bridge/tests -v

test-mechanisms:
	LLM_SYSTEM_TEST_DEVICE=$(TEST_DEVICE) PYTHONPATH=engine/src:mechanisms/src $(PYTHON) -m unittest discover -s mechanisms/tests -v

bench-engine:
	$(MAKE) -C engine bench BENCH_DEVICE=$(BENCH_DEVICE)

bench-bridge:
	PYTHONPATH=engine/src:training/src:bridge/src $(PYTHON) bridge/bench_qwen3_rollout.py

bench-mechanisms:
	PYTHONPATH=engine/src:mechanisms/src $(PYTHON) mechanisms/bench_mechanisms.py

report:
	$(MAKE) -C engine report

doctor:
	$(MAKE) -C training doctor

clean:
	$(MAKE) -C engine clean
	rm -rf .local/bridge_bench.json
