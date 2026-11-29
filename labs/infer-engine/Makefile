.PHONY: all test test-cpu test-cuda bench report clean

PYTHON ?= python3
TEST_DEVICE ?= auto

all: test bench report

test:
	INFER_ENGINE_TEST_DEVICE=$(TEST_DEVICE) PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

test-cpu:
	$(MAKE) test TEST_DEVICE=cpu

test-cuda:
	$(MAKE) test TEST_DEVICE=cuda

bench:
	PYTHONPATH=src $(PYTHON) tools/bench_suite.py

report:
	PYTHONPATH=src $(PYTHON) tools/build_report.py

clean:
	rm -rf .local/runs .local/report.html
