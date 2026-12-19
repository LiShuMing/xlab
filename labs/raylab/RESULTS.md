# `labs/raylab` Benchmark & Telemetry Results

- **Target**: `labs/raylab` (`experiments/12_object_spilling.py` + `lab.py export-bench` / `diff`)
- **Runtime**: Ray `3.0.0.dev0`, Python `3.11`, NumPy `2.2.6`, PyArrow `17.0.0` (single-node bounded cluster: `num_cpus=2`, `object_store_memory=80 MiB`)
- **Hardware**: Intel Xeon Platinum 8163 (x86_64, 96 logical threads), Linux 4.19
- **Command**: `labs/raylab/.venv/bin/python labs/raylab/lab.py run 12 --timeout 120`
- **Report Contract**: `bench-report-v1.1` under `labs/raylab/.local/runs/<run_id>/bench-report.json`

## Experiment 12: Plasma Object Spilling & Restore

16 immutable `float64` arrays (`8 MiB` each = `128 MiB` total) produced into an `80 MiB` Plasma object store with filesystem spilling enabled:

| Metric | Observed Value | Interpretation |
| --- | ---: | --- |
| `object_store_mib` | 80 | Configured Plasma capacity |
| `total_payload_mib` | 128.0 | 16 × 8 MiB logical objects |
| `produce_ms` | 1,319.14 ms | Remote task creation + spill pressure |
| `plasma_used_after_produce_mib` | 64.0 MiB | Plasma stays bounded at 80% high-watermark |
| `spilled_summary_mib` / `spill_disk_mib` | **88.0 MiB** / **88.004 MiB** | Ray fuses spilled objects into 4 spill files on disk |
| `restored_summary_mib` | **88.0 MiB** | All spilled objects transparently restored on `ray.get()` |
| `restore_ms` | **730.39 ms** | Sequential read-back + exact checksum verification (16/16 PASS) |
| `restore_throughput_mib_s` | **175.25 MiB/s** | Effective restore + verification throughput |
| `plasma_after_release_mib` | **8.0 MiB** | Memory reclaimed after dropping `ObjectRef`s + `gc.collect()` |

## Verification

- `python3 tools/lab.py test raylab` (offline stdlib suite, zero Ray dependency): **2/2 PASS** (all 13 experiment scripts `01`..`13` verified + `export-bench` / `diff` regression gate).
- Live Ray execution `lab.py run 12`: **PASS** (`17.8s` total wall time including cluster startup & clean child-process teardown).
