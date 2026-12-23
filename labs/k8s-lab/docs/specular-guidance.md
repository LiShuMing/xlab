# k8s-lab Target-Specific Modeling Guidance

## Required

### Goal

- Assess concurrency, state-machine convergence, watch delivery, and scheduling correctness across the `k8s-lab` mini Kubernetes control plane (`store`, `apiserver`, `informer`, `workqueue`, `controller`, `scheduler`, and `kubelet`).

### Scope

- In scope: MVCC revision/watch delivery and watcher lifecycle (`internal/store/`), optimistic concurrency and `/status` subresource isolation (`internal/apiserver/`), LIST+WATCH cache sync and relist handling (`internal/informer/`), deduplicating workqueue and shutdown draining (`internal/workqueue/`), ReplicaSet reconciliation and expectations tracking (`internal/controller/`), GPU/gang scheduling commits (`internal/scheduler/`), and kubelet pod adoption/status transitions (`internal/kubelet/`).
- Boundaries/exclusions: exclude CLI formatting, benchmark harnesses, Prometheus metric text encoding (`internal/metrics/`), and HTTP routing helpers (`internal/routing/`) unless directly involved in a control-plane safety or liveness precondition.

### Priority Questions

1. When a ReplicaSet reconciliation fails midway through creating or deleting multiple Pods, or when a watch disconnect triggers an informer relist while Pods are added or deleted, can controller expectations remain unsatisfied permanently or drop below/above the true in-flight count?
   Expected behavior: a ReplicaSet controller does not permanently stall on stale expectations and eventually converges observed Pod count to `spec.replicas` without unbounded over-provisioning.
2. When a Gang Scheduling (`PodGroup` with `MinAvailable > 1`) pass commits bindings through `apiserver.Update`, can a partial failure (`ErrConflict`, cancellation, or deleted Pod) leave a subset of Pods bound holding physical GPUs while the remaining Pods of the group can never be scheduled?
   Expected behavior: gang scheduling preserves all-or-nothing group progress without leaking permanently bound GPUs or deadlocking remaining group members, and physical GPU exclusivity (`VerifyClusterInvariants`) holds across concurrent writers.
3. When `Kubelet` runs alongside `Scheduler` (or multiple `Kubelet` instances exist for distinct nodes), can `Kubelet.syncPod` adopt or transition a Pod bound to another node, or race with `Scheduler` to bind a GPU-requesting Pod without `AssignedGPUs`?
   Expected behavior: a node's kubelet only transitions Pods scheduled to its own node (when a scheduler is active) and never violates GPU assignment invariants or double-reports startup across nodes.
4. When `Store.Watch(prefix, sinceResourceVersion)` resumes after more than `maxEvents` writes have evicted the requested revision from the bounded replay log, can a watcher silently miss intermediate events without being closed to force a relist?
   Expected behavior: a watch starting from a compacted/evicted revision either replays all intervening changes or closes immediately so the informer relists to restore cache consistency.
5. When `Store` cancels watchers concurrently (slow-consumer eviction, `stopWatcher`, `Store.Close`) or `Workqueue.ShutDown()` races with workers finishing `processing` keys that were re-marked `dirty`, can events panic, deadlock, leak goroutines, or drop dirty work prematurely?
   Expected behavior: shutdown and cancellation paths never panic or leak goroutines, and workqueue preserves single-worker-per-key mutual exclusion and deterministic draining semantics.

### Must-cover Interactions

- `internal/store/store.go` (`Create`/`Update`/`Delete`/`commit`/`appendEvent`/`Watch`/`pump`/`Close`) ↔ `internal/informer/informer.go` (`listAndWatch`/`applyEvent`/relist).
- `internal/informer/informer.go` (cache update + handler callbacks) ↔ `internal/controller/replicaset.go` (`expectations`, `reconcile`, `createPod`, `UpdateStatus`) via `internal/workqueue/queue.go`.
- `internal/scheduler/scheduler.go` (`ScheduleOnce`, `planUnitAtomic`, `api.Update`) ↔ `internal/kubelet/kubelet.go` (`syncPod`, `api.Update`, `api.UpdateStatus`) ↔ `internal/apiserver/apiserver.go` (optimistic concurrency & status subresource).
- Consider: watch channel close / relist mid-reconcile, partial failure mid-loop in multi-object writes, concurrent `ErrConflict` between controller/scheduler/kubelet/user updates, ring-buffer event eviction, and context cancellation / shutdown races.

### Assumptions

- Treat the checked-out Go source code as ground truth; use `docs/architecture.md` and `AGENTS.md` as statements of intended contracts to verify rather than assumed invariants.
- The store is intentionally single-process in-memory (no disk persistence or Raft replication); focus on in-memory MVCC, watch/relist, multi-goroutine interleavings, and multi-step API write atomicity.

## Optional

### Known Incidents and References

- `docs/architecture.md` §3.3 (watcher close race), §5 (cache key mismatch), §6.1 (cache lag over-provisioning storm), §6.2 (unconditional status update self-triggering loop).
- `AGENTS.md` hard invariants (single write path via `apiserver`, single closer `pump` for `w.ch`, level-triggered idempotent reconcile, `-race` safety).

### Suggested Starting Points

- `internal/controller/replicaset.go` (`expectations`, `reconcile`, `createPod`)
- `internal/scheduler/scheduler.go` (`ScheduleOnce`, `planUnitAtomic`, `VerifyClusterInvariants`)
- `internal/kubelet/kubelet.go` (`syncPod`)
- `internal/store/store.go` (`Watch`, `appendEvent`, `commit`, `pump`, `Close`)
- `internal/informer/informer.go` (`listAndWatch`, `applyEvent`)
- `internal/workqueue/queue.go` (`Add`, `Get`, `Done`, `ShutDown`)
