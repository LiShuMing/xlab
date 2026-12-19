# `labs/daft` Benchmark Results

- **Target**: `labs/daft` (Daft `0.7.26` native columnar execution engine via isolated rootfs `./env.sh`)
- **Hardware**: Intel Xeon Platinum 8163 (x86_64, 4 pinned CPUs via `taskset`, `RAYON_NUM_THREADS=4`), Python `3.11.18`, PyArrow `20.0.0`, NumPy `2.2.6`
- **Workload**: `100,000` rows across 4 Parquet partitions (`timing` mode, 2 repeats per variant, median reported)
- **Command**: `(cd labs/daft && ./env.sh python lab.py run --case all --mode timing --repeats 2 --threads 4) && python3 labs/daft/lab.py export-bench`
- **Report Contract**: `bench-report-v1.1` under `labs/daft/.local/runs/<run_id>/bench-report.json`

## Compute & Batch Scaling (100k Rows, `RAYON_NUM_THREADS=4`)

| Case | Variant | Median Query (ms) | Throughput (rows/s) | Peak PSS (MiB) | Relative Speed |
| --- | --- | ---: | ---: | ---: | ---: |
| `compute` | `builtin` (Rust expression) | **13.65** | **7,327,248** | 108.62 | **1.00x (baseline)** |
| `compute` | `batch` (`@daft.func.batch(1024)`) | 102.93 | 971,559 | 119.31 | 7.54x slower |
| `compute` | `row` (`@daft.func` per-row Python) | 533.77 | 187,348 | 116.65 | **39.11x slower** |
| `batch` | `batch-64` | 1,202.61 | 83,152 | 124.13 | 81.05x slower than `batch-16384` |
| `batch` | `batch-1024` | 100.12 | 998,793 | 119.30 | 6.75x slower than `batch-16384` |
| `batch` | `batch-16384` | **14.84** | **6,739,744** | 108.93 | **Within 1.09x of Rust `builtin`** |
| `state` | `stateless-thread` | 1,406.07 | 71,120 | 119.21 | Re-init every batch |
| `state` | `stateful-thread` | **139.75** | **715,582** | 119.84 | **10.06x faster** than stateless |
| `state` | `stateful-process` | 969.68 | 103,127 | 317.82 | IPC + 2.65x higher peak PSS |

## Bug Fix & Verification

- Fixed `labs/daft/bootstrap.py::extract_layer` failing on symlinked temp roots (missing `root = root.resolve()` before `is_relative_to(root)`).
- `python3 tools/lab.py test daft` (`test_bootstrap.py` + `test_lab.py`): **10/10 PASS**.
- Live Daft timing sweep: **24/24 PASS**, exported & validated to `bench-report-v1.1` + `labs/daft/.local/ledger.jsonl`.
