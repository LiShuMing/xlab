# Parallel Counting Benchmark Results (`x86_64` Xeon 48C/96T)

> Hardware profile: Linux 4.19 x86_64, Intel Xeon Platinum 8163 (48 physical cores / 96 logical threads, 64B L1 cache line), GCC 9.2.1 (`-O3`), `MAX_THREADS=128`, `repeats=3` median (`make -C labs/counting REPORT_SUITE=manycore report`).
> Raw `bench-report-v1.1` JSON lives under `.local/runs/manycore-96t/bench-report.json` and `.local/ledger.jsonl`.

## 1. Pure-Write Scaling (`1` → `96` threads, `batch=1024`, `cl=64B`)

| Implementation | T=1 (Mops/s) | T=4 (Mops/s) | T=16 (Mops/s) | T=48 (Mops/s) | T=96 (Mops/s) | T=96 vs `01_atomic` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `01_atomic` | 99.88 | 40.63 | 39.05 | 27.50 | 29.28 | 1.00x |
| `02_stat_perthread` | 482.52 | 1,921.92 | 7,765.17 | 22,531.06 | **29,445.32** | **1,005.6x** |
| `03_stat_end` | 468.93 | 1,853.53 | 7,439.72 | 21,585.46 | 27,161.42 | 927.6x |
| `04_lim_simple` | 322.98 | 1,192.57 | 1,210.06 | 733.13 | 852.59 | 29.1x |
| `05_lim_atomic` | 72.43 | 283.01 | 763.07 | 721.94 | 801.15 | 27.4x |
| `06_lim_sig` (`SIGUSR1`) | 233.36 | 866.52 | 1,240.01 | 801.10 | 935.92 | 32.0x |
| `07_striped` (64 stripes) | 99.40 | 388.09 | 1,589.39 | 4,682.87 | 392.81 | 13.4x (stripe collision >64T) |
| **`08_lim_membarrier`** (`membarrier(2)`) | **230.05** | **716.89** | 517.08 | 270.60 | 277.96 | 9.5x (zero signals) |

Key findings on dual-socket Xeon 8163:

- **1,005x scaling gap**: `01_atomic` degrades from `99.88` to `29.28 Mops/s` (`3,278 ns/op`) under 96-thread MESI ping-pong, while cache-line-aligned `02_stat_perthread` scales to **29.45 Bops/s**.
- **64-stripe saturation cliff**: `07_striped` scales cleanly up to 48T (`4.68 Bops/s`, 170x), then drops sharply at 96T (`392.8 Mops/s`, `fair=0.006`) once thread count exceeds the fixed 64-stripe table and induces cross-socket contention.
- **Linux `membarrier(2)` fast path**: defining `SYS_membarrier` (`324` on x86_64) unlocks `MEMBARRIER_CMD_PRIVATE_EXPEDITED` even under glibc 2.17 headers, lifting `08_lim_membarrier` T=1 throughput **5.33x** (`43.17 → 230.05 Mops/s`, `4.35 ns/op`), matching `06_lim_sig` (`233.36 Mops/s`) without `SIGUSR1` async-signal hazards.

## 2. False Sharing Matrix (`02_stat_perthread`, 16 threads, x86_64)

| Alignment | Throughput (Mops/s) | Latency (ns/op) | Fairness (min/max) | vs `cl8` |
| --- | ---: | ---: | ---: | ---: |
| `cl8` (8B, packed) | 369.51 | 43.30 | 0.58 | 1.00x |
| **`cl64` (64B, x86 L1 line)** | **7,742.72** | **2.07** | **0.97** | **20.95x** |
| `cl128` (128B) | 7,549.17 | 2.12 | 0.80 | 20.43x |

## 3. Exact Limit Stealing Slow Path (8 threads, `limit=500,000`, `batch=1024`)

- `04_lim_simple` (approximate): `6.18 Mops/s`, `fair=0.782`
- `05_lim_atomic` (exact atomic): `1.17 Mops/s`, `fair=0.695`
- `06_lim_sig` (exact `SIGUSR1`): `1.28 Mops/s`, `fair=0.765`
- `08_lim_membarrier` (exact `membarrier(2)`): `1.20 Mops/s`, **`fair=0.937`**

## Verification

- `make -C labs/counting test`: PASS (all 8 implementations)
- `make -C labs/counting bin/tsan_08_lim_membarrier && ./labs/counting/bin/tsan_08_lim_membarrier`: PASS (0 TSan warnings)
- `python3 tools/lab.py lint counting` & `python3 tools/lab.py test counting`: PASS (4/4 incl. live `lab-viewer`)
