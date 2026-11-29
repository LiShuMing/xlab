# DBSP roadmap

Status: candidate work only. Nothing in this file is implemented, scheduled,
supported or measured. It records requested capabilities and the criteria that
would make them acceptable; `README.md` and `VERIFICATION.md` remain the
description of current behavior. Each item needs its own design note under
`docs/design/` before implementation.

## Persist operator traces and resume after restart

Status: **implemented** in [design 0018](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0018-dbsp-trace-checkpoint.md)
(`dbsp/verify/checkpoint.py`, `vela-dbsp-trace-v1`). The section below is
retained as historical design context; current behavior is documented in
[README.md](README.md) and [design 0018](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0018-dbsp-trace-checkpoint.md).

Recorded: 2026-11-08, requested by the owner after reviewing restart behavior.

### Request

Persist the incremental operator traces so a restart continues incremental
verification from the committed epoch instead of rebuilding every operator.

### Current behavior

- Each epoch publishes an Arrow result, its report, and `committed.json` with
  the identity, snapshot vector, epoch, `commit_id` and artifact checksums
  (`dbsp/verify/commit.py`). Source snapshots live in `source/`.
- A restart rebuilds the circuits, re-reads the whole committed snapshot vector
  through `IcebergSource.read`, and replays it as one delta
  (`Verifier.step(restored, restored, -1)`), then compares the reconstructed
  sink state with the committed Arrow result (`dbsp/cli.py` `verify`). The cost
  is recorded as `cold_rebuild_ms`.
- `Verifier.step` still executes the original SQL in DuckDB every epoch, and
  its baseline (`Verifier.previous`) is memory only.
- `README.md` states the restart path "does not load a persistent operator
  checkpoint".

The in-memory state that a trace would have to contain, from
`dbsp/core/ivm.py`:

| State | Content |
| --- | --- |
| `Node.state` | Materialized bag of every circuit node |
| `Source.state` | Current full contents of each source table |
| `Join.left_index`, `Join.right_index` | Partitions retained per join key |
| `Group.groups`, `Group.outputs` | Group members and the previous output; `TopK` inherits |
| `Verifier.previous` | Reference baseline used to derive signed deltas |

`Node.delta` and `Node.metrics` are per-step values and need no storage.

### Proposed approach

1. Serialize data, not object graphs. Operators hold `project`, `predicate`
   and `transform` callables, including lambdas, so pickling the circuit is not
   an option. Rebuild the structure from the SQL/plan and inject state into
   nodes addressed by a stable topological path.
2. Encode bags with the existing `json_scalar` encoding and add a decoder with
   `Decimal(38)` precision checks. Bag keys are tuples of
   int/bool/str/date/None/Decimal; floating-point source data remains rejected.
   Decoding must preserve dictionary insertion order, because same-key `TopK`
   ordering is insertion-dependent.
3. Put the trace in the existing `committed.json` manifest instead of a second
   pointer, so one atomic replace keeps the Arrow result and the trace in the
   same commit. Write the candidate under the current `writer_lock`, fsync it,
   verify its checksum, then replace the pointer.
4. Record the SQL/plan identity, `implementation_identity()`, dependency
   versions and `commit_id` in the trace header. A mismatch must fail with the
   mismatching field named and require a new output directory.
5. Verify the loaded state against the committed Arrow result (`result_bag`)
   instead of replaying the source, and fail on any difference.

### Acceptance criteria

- A restart continues at `committed["epoch"] + 1`, and the report proves the
  loading path ran (for example `resumed_from_checkpoint`, `checkpoint_sha256`
  and zero replayed source rows). A replay fallback that hides the loaded path
  does not satisfy this.
- For the same inputs, results, signed deltas and ORDER BY keys equal the
  current replay path, and `commit_id` matches for the same identity, snapshot
  vector and epoch, which is how it is derived today.
- Coverage includes empty input, duplicate rows, NULLs, numeric boundaries and
  batch edges, for both the reference replay path and the loaded path.
- Injected process exits (`after_compute`, `after_result`, `before_manifest`,
  `after_manifest`, and around the trace write) leave exactly one readable and
  consistent result/trace pair; a restart either reuses it or repeats the
  epoch.
- Changed SQL, plan, implementation, dependency version or trace format is
  rejected explicitly, never silently repaired.
- Round-trip encoder tests for None, `Decimal(38)`, date, negative weights and
  duplicate rows; real Iceberg restart tests for zero-epoch and multi-epoch
  resumes; Ruff, `tools/check_tests.py`, `tools/check_repository.py` and an
  out-of-checkout wheel install pass.
- Measured trace size and load time are reported. No speedup is claimed before
  it is measured.

### Non-goals

- No concurrent writers, remote catalogue or shared storage; this stays a local
  single-writer verifier.
- No cross-version compatibility: a format or dependency change invalidates
  old traces.
- No change to the supported SQL subset, operator semantics, value rules or
  result comparison.
- No reuse of the VelaDB checkpoint format; the modules stay independent.

### Open questions

- Store `Join` indexes, or rebuild them from the retained source and node
  states at load time?
- Keep one trace per epoch or only the latest, and does retention follow the
  current policy that source history and orphaned candidates are retained
  rather than deleted?
- Chunked writing and peak memory when a trace is larger than available memory.
- Can `Verifier.previous` always be derived from the committed Arrow result, or
  must it be stored to preserve delta semantics?
