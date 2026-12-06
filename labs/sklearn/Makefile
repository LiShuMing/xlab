.PHONY: setup doctor list all test lint clean

setup:
	./setup.sh

doctor:
	./run.sh doctor

list:
	./run.sh list

all:
	./run.sh run all

test:
	./run.sh test

lint:
	ruff check .

clean:
	rm -rf results tmp cache __pycache__ .pytest_cache .ruff_cache
