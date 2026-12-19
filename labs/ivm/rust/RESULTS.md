# Rust IVM Benchmark Results

> Hardware profile: x86_64 Intel Xeon Platinum 8163 (48C/96T), Rust 1.94.0 (`--release --offline --locked`), zero external crate dependencies (`python3 tools/lab.py bench ivm`).
> Raw `bench-report-v1.1` JSON artifacts live under `labs/ivm/.local/runs/<run_id>/`.

## 1. TimeSeries `apply_batch` (`O(|delta| log N)`) & Radix Range Query vs Full Scan (`|delta| = 16`)

| Scale | Incremental `apply_batch` (µs) | Radix Range Query (µs) | Full Scan Query (µs) | Query Speedup | Radix Nodes Visited |
| --- | ---: | ---: | ---: | ---: | ---: |
| `N = 1,000` | 48.56 | 0.82 | 6.65 | 8.1x | 20 |
| `N = 10,000` | 53.53 | 1.36 | 41.77 | 30.7x | 26 |
| `N = 50,000` | **61.84** | **1.73** | 305.42 | **177.0x** | 30 |

## 2. `Spine` Indexed Bilinear Incremental Join vs Full ZSet Join (`|delta| = 16`)

| Scale | Incremental `step` (µs) | Full `ZSet::join` (µs) | Speedup | Spine Layers | Compactions |
| --- | ---: | ---: | ---: | ---: | ---: |
| `N = 500` | 61.92 | 944.63 | 15.3x | 6 | 36 |
| `N = 1,500` | 104.60 | 6,738.16 | 64.4x | 6 | 36 |
| `N = 3,000` | **175.91** | 24,554.41 | **139.6x** | 6 | 36 |

## Key Engineering Improvements

1. Eliminated `O(N)` `self.input.clone()` in `TimeSeries::apply_batch` using staged `O(|delta| log N)` validation + tree-first commit, keeping full error atomicity while scaling nearly flat from 1k → 50k events (`48.6 → 61.8 µs`).
2. Added zero-dependency `Spine<K, V>` (binomial-heap geometric compaction) and `IncrementalJoin<K, V1, V2>` implementing `Δ(L ⋈ R) = (ΔL ⋈ R_old) + (L_old ⋈ ΔR) + (ΔL ⋈ ΔR)` with 50-batch differential verification against independent full join scans.

## Verification

- `cargo fmt -- --check` & `cargo clippy --offline --locked --all-targets -- -D warnings`: PASS
- `cargo test --offline --locked` & `--release`: PASS (23/23 integration + doc tests)
- `python3 -m unittest discover -s pyivm -p 'test_*.py' -v`: PASS (23/23)
- `python3 -m pytest dbsp/test_dbsp.py`: PASS
