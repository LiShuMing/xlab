# k8s-lab Benchmark Results

> Hardware profile: x86_64 Intel Xeon Platinum 8163 (48C/96T), Go 1.26.2, zero external dependencies (`python3 tools/lab.py bench k8s-lab`).
> Raw `bench-report-v1.1` JSON artifacts live under `.local/runs/<run_id>/`.

## Control-Plane Primitives (`go test -bench=. -benchmem` & `--bench-json`)

| Benchmark | Latency (ns/op) | Allocs/op | Bytes/op |
| --- | ---: | ---: | ---: |
| `store_put_get_update` (MVCC + DeepCopy) | 989.8 (`go bench`) / 1214.5 (`demo`) | 6 | 1047 B |
| `store_list_256` (prefix scan + sort + copy) | 96,774 | 258 | 75,264 B |
| `workqueue_dedup_cycle` (`Add/Get/Done`) | 217.2 (`go bench`) / 224.1 (`demo`) | **0** | **0 B** |
| `workqueue_burst_dedup` (64 adds → 16 keys) | 6,248 | **0** | **0 B** |

## End-to-End ReplicaSet Convergence (`kubelet` startupDelay=0, 2 workers, `RateLimitingQueue`)

| Scenario | Convergence Time (ms) | Reconcile P99 (µs) | Notes |
| --- | ---: | ---: | --- |
| `scale_20_pods` | 2.40 | 162.1 | Full apiserver → store → informer → workqueue → controller → kubelet loop |
| `scale_60_pods` | 5.22 | 1802.5 | Includes expectations gating & status subresource convergence |
| `self_heal_5_pods` | 1.59 | — | Kill 5 of 60 Pods → automatic replacement & Ready status |

## LLM Serving Cluster Routing Simulation (`internal/routing`, 400 reqs, seed=42)

- Best prefix cache hit rate: **86.0%** (`prefix_aware`)
- PD-disaggregated decode P99 ITL: **15.0 ms** (isolating long prefill bursts from decode workers)

## Verification

- `gofmt -l .` & `go vet ./...`: PASS
- `go test -race -cover -count=3 ./...`: PASS across all 11 packages; every `internal/*` package achieves **80.5%–98.0%** statement coverage (`apis 98.0%`, `workqueue 96.7%`, `routing 94.9%`, `informer 93.8%`, `metrics 90.8%`, `controller 88.1%`, `store 87.0%`, `kubelet 86.6%`, `scheduler 85.2%`, `apiserver 80.5%`).

## Reproduce & Compare

```bash
python3 tools/lab.py bench k8s-lab
python3 tools/lab.py diff k8s-lab --baseline <base.json> --candidate <cand.json>
```
