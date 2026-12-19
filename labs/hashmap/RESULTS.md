# HashMap Benchmark Results

> Hardware profile: x86_64 Intel Xeon Platinum 8163 (48C/96T, AVX2 + AVX-512), GCC 9.2.1 (C++17), single-threaded quick suite (`python3 tools/lab.py bench hashmap`).
> Raw `bench-report-v1` JSON artifacts and interactive HTML live under `.local/results/<run_id>/`.

## Baseline Summary (`std` vs `linear` vs `swiss`, quick suite — 72 jobs / 216 samples)

| Workload | `std` (ns/op) | `linear` (ns/op) | `swiss` SIMD (ns/op) | `swiss` vs `std` | `swiss` vs `linear` | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `build-reserved/uint64` | 105.58 | 18.51 | **12.62** | **8.37x** | 1.47x | 7-bit H2 metadata + 16-way SSE2 group probing |
| `churn/uint64` | 70.90 | 34.99 | **14.17** | **5.00x** | **2.47x** | Abseil empty-slot elision (`A + B <= 16`) avoids tombstone buildup |
| `lookup/short256` (0% hit) | 46.68 | 40.01 | **14.67** | **3.18x** | **2.73x** | `linear` mean_probes=2.60 (max 24) vs `swiss` mean_probes=1.004 (max 2) |

## Verification

- `python3 tools/lab.py lint hashmap`: PASS (`ruff check` + `ruff format --check`)
- `python3 tools/lab.py test hashmap`: PASS (8/8 unittest including live `lab-viewer` render)
- `ctest --output-on-failure`: PASS (17/17 C++ tests including 1.2M differential ops at load factors `0.5 / 0.75 / 0.85 / 0.9` + NUL/churn)

## Reproduce & Compare

```bash
python3 tools/lab.py bench hashmap
python3 tools/lab.py diff hashmap --baseline <base.json> --candidate <cand.json>
```
