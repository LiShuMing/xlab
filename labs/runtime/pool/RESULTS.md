# Work-Stealing Thread Pool Results

> Hardware profile: x86_64 Intel Xeon Platinum 8163 (48C/96T), GCC 9.2.1 (`-O3`), Release + ThreadSanitizer verified (`python3 tools/lab.py bench runtime`).
> Raw `bench-report-v1.1` JSON artifacts live under `labs/runtime/.local/runs/<run_id>/`.

## Unbalanced Fork-Join Scaling (8 roots × 4,000 child tasks = 32,000 tasks)

| Mode | Threads | Median (ms) | Throughput (kops/s) | Speedup vs `global_queue` | Steals | CAS Failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `global_queue` | 16 | 43.88 | 729.5 | 1.00x | 0 | 0 |
| `mutex_ws` | 16 | 11.17 | 2865.9 | 3.93x | 107.8k | 0 |
| **`chase_lev_lf`** | **16** | **7.34** | **4362.6** | **5.98x** | **122.4k** | **8,888** |

## Key Engineering Improvements

1. True lock-free Chase-Lev deque (`include/wstp/lockfree_ws_deque.h`) with cache-line-padded `top_`/`bottom_`/`array_`, release/acquire + `seq_cst` ordering, and dynamic array growth with safe retirement.
2. Zero-future `Post(Task)` + `thread_local` owner self-push + adaptive spin/yield/CV park (replacing fixed 100µs sleep).
3. Real per-worker cache-line-aligned telemetry counters powering `GetStats()`.

## Verification

- `python3 tools/lab.py test runtime`: PASS (Release)
- ThreadSanitizer (`-fsanitize=thread`): PASS (0 warnings across concurrent push/pop/steal stress tests)

## Reproduce & Compare

```bash
python3 tools/lab.py bench runtime
python3 tools/lab.py diff runtime --baseline <base.json> --candidate <cand.json>
```
