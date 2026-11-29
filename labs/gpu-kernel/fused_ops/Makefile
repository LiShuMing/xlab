NVCC ?= $(if $(CUDA_HOME),$(CUDA_HOME)/bin/nvcc,nvcc)
ARCH ?= native
CUDA_FLAGS := -O3 -std=c++17 -arch=$(ARCH) -lineinfo
BIN := bin/cuda_fused_ops-$(ARCH)

.PHONY: build test sanitize clean

build: $(BIN)

$(BIN): kernels.cu Makefile
	@mkdir -p bin
	$(NVCC) $(CUDA_FLAGS) -o $@ $<

test: $(BIN)
	./$(BIN) --test

sanitize: $(BIN)
	compute-sanitizer --error-exitcode 1 --tool memcheck ./$(BIN) --test --small
	compute-sanitizer --error-exitcode 1 --tool racecheck ./$(BIN) --test --small

clean:
	rm -rf bin
