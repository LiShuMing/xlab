CC ?= cc
CFLAGS ?= -O2

.PHONY: all clean test test-bootstrap bench

all: xc

xc: xc.c
	$(CC) $(CFLAGS) -o xc xc.c

clean:
	rm -f xc

# Verify 1-layer, 2-layer, and 3-layer self-hosting bootstrap against hello.c (fibonacci 0..10):
#   layer 1: ./xc ./hello.c
#   layer 2: ./xc ./xc.c ./hello.c
#   layer 3: ./xc ./xc.c ./xc.c ./hello.c
test: xc
	@out1="$$(./xc ./hello.c)" && echo "$$out1" | grep -q "fibonacci(10) = 89" || (echo "layer1 failed"; exit 1)
	@out2="$$(./xc ./xc.c ./hello.c)" && echo "$$out2" | grep -q "fibonacci(10) = 89" || (echo "layer2 failed"; exit 1)
	@out3="$$(./xc ./xc.c ./xc.c ./hello.c)" && echo "$$out3" | grep -q "fibonacci(10) = 89" || (echo "layer3 failed"; exit 1)
	@echo "PASS self-hosting bootstrap (layers 1, 2, 3 -> fibonacci(10) = 89)"

test-bootstrap: test

bench: xc
	@python3 ./bench_bootstrap.py
