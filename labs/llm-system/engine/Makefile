.PHONY: all test test-cpu test-mps test-cuda bench report clean

PYTHON ?= $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; elif [ -x ../training/.venv/bin/python ]; then echo ../training/.venv/bin/python; else echo python3; fi)
TEST_DEVICE ?= auto
BENCH_DEVICE ?= auto

all: test bench report

test:
	INFER_ENGINE_TEST_DEVICE=$(TEST_DEVICE) PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

test-cpu:
	$(MAKE) test TEST_DEVICE=cpu

test-mps:
	$(MAKE) test TEST_DEVICE=mps

test-cuda:
	$(MAKE) test TEST_DEVICE=cuda

bench:
	INFER_ENGINE_BENCH_DEVICE=$(BENCH_DEVICE) PYTHONPATH=src $(PYTHON) tools/bench_suite.py

report:
	PYTHONPATH=src $(PYTHON) tools/build_report.py

clean:
	rm -rf .local/runs .local/report.html
