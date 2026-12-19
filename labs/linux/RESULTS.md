# `labs/linux` (`kernel-lens`) Benchmark Results

- **Target**: `labs/linux/kernel-lens` (Rust Linux kernel diagnostics & micro-benchmarks)
- **Hardware**: Intel Xeon Platinum 8163 (x86_64, 96 logical threads, 503 GiB RAM), Linux 4.19, Rust 1.94 (`--release`)
- **Command**: `python3 tools/lab.py bench linux` (`python3 labs/linux/tools/bench_report_export.py`)
- **Report Contract**: `bench-report-v1.1` under `labs/linux/.local/runs/<run_id>/bench-report.json`

## Baseline Micro-Benchmarks

| Benchmark | Key Metrics | Notes |
| --- | --- | --- |
| `cpu` | **413.37 M iters/s** | Single-thread integer ALU tight loop |
| `memory` | **6.70 GiB/s** | Sequential buffer copy throughput |
| `scheduler` | **mean 9.57 us**, **p50 9.35 us**, **p95 9.67 us**, **p99 12.25 us** | Cross-thread pipe ping-pong round-trip latency with quantile histogram |
| `tcp-loopback` | **4.17 GiB/s** | Loopback `127.0.0.1` TCP stream throughput |

## Verification

- `cargo test --manifest-path labs/linux/kernel-lens/Cargo.toml --offline --locked`: **21/21 PASS** (12 unit + 4 CLI benchmark + 5 fixture tests).
- `bench_report_export.py` validates and records every run to `labs/linux/.local/ledger.jsonl` for cross-run diffing via `labs/lab-viewer`.
