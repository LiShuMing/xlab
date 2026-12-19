# `labs/interpreter` Benchmark Results

- **Target**: `labs/interpreter/self-hosting/xc.c` (self-hosting C subset interpreter)
- **Hardware**: Intel Xeon Platinum 8163 (x86_64, 96 logical threads), Linux 4.19, GCC 9.2.1 (`-O2`)
- **Workload**: `hello.c` (`fibonacci(0..10)` verifying `fibonacci(10) = 89`)
- **Command**: `python3 tools/lab.py bench interpreter` (`make -C labs/interpreter/self-hosting bench`)
- **Report Contract**: `bench-report-v1.1` under `labs/interpreter/.local/runs/<run_id>/bench-report.json`

## Self-Hosting Bootstrap Scaling (Layers 1..3)

After removing the hardcoded `debug = 1; assembly = 1;` flags and adding `/* ... */` block-comment support to `xc.c`'s lexer, all three bootstrap layers execute cleanly and produce `fibonacci(10) = 89`:

| Layer | Command | Wall Time (ms) | Slowdown vs Layer 1 | Verified |
| --- | --- | ---: | ---: | :---: |
| `layer1_direct` | `./xc ./hello.c` | 0.90 | 1.00x | PASS |
| `layer2_self_host` | `./xc ./xc.c ./hello.c` | 5.21 | 5.79x | PASS |
| `layer3_double_self_host` | `./xc ./xc.c ./xc.c ./hello.c` | 334.34 | 371.49x | PASS |

## Observations

- Layer 2 adds `~5.8x` overhead over native execution (interpreting the `xc.c` lexer/parser/VM once and running `hello.c`).
- Layer 3 compounds interpreter dispatch across two nested VM layers (`~64x` over Layer 2, `~371x` over Layer 1), providing a sensitive regression benchmark for future VM dispatch optimizations (computed-goto / threaded code, superinstructions, or register bytecode).
