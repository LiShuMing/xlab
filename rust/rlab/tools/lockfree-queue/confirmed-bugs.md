# Confirmed bugs — rust/rlab/tools/lockfree-queue

Specular (`--agent=agy`) confirmed 2 bugs (1 High, 1 Medium) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-boundedmpscqueuepush-silently-drops-owned-values-on-full-queue-including-capacity-0-violating-element-conservation) | Pushing a non-copy item to a full or zero-capacity bounded queue permanently destroys it | Public API (`repro/test_bugMC-4_bounded_push_drop.sh`) | High | Calling `BoundedMpscQueue::push` with a non-`Copy` owned value when full or zero-capacity synchronously drops the value while returning `Err(QueueError::Full)`, making retry impossible and permanently losing rejected items under normal contention. Permanent item loss is substantial, though reported via `Err` and bounded to rejected pushes. |
| [Bug 2](#bug-2-has_dw_cas-capability-constant-misreports-double-word-cas-support-across-target-architectures) | The public double-word atomic capability flag misreports support on baseline 64-bit x86 and several non-x86 targets | Public API (`repro/test_bugCR-D-11_has_dw_cas_misreport.sh`) | Medium | `lockfree_queue::HAS_DW_CAS` reports `true` on baseline or `-cmpxchg16b` `x86_64` builds, risking `SIGILL` and soundness violations for external callers on non-`cx16` CPUs, and `false` on DW-CAS-capable non-`x86_64` targets, forcing fallbacks. Built-in queues are unaffected, leaving concrete downstream risk and limited fallback impact. |

## Bug 1: `BoundedMpscQueue::push` Silently Drops Owned Values on Full Queue (Including `capacity == 0`), Violating Element Conservation

**Location**: `src/mpsc.rs:69-85`, `src/lib.rs:23-31`

### Impact

Any caller pushing a non-`Copy` owned value `T` (such as heap-allocated jobs, RAII handles, messages, or boxed closures) into `lockfree_queue::mpsc::BoundedMpscQueue<T>` permanently loses that value whenever `push` encounters a full queue—including under normal multi-producer contention and on every push to a zero-capacity queue (`BoundedMpscQueue::with_capacity(0)`).

- **Observed harm**: `BoundedMpscQueue::push` consumes `item: T` by value, synchronously runs `Drop::drop` on `item` inside `push`, and returns a fieldless `Err(QueueError::Full)`. The caller receives no ownership back and cannot retry after a consumer frees a slot; the downstream consumer (`BoundedMpscQueue::pop`) permanently receives fewer items than producers submitted.
- **Recovery**: None. Once `push` returns `Err(QueueError::Full)`, the value is already destroyed. `BoundedMpscQueue` exposes no `len`, `capacity`, or `is_full` method, and even an external fullness check would remain TOCTOU-racy under concurrent producers.

### Trigger scenario

Required configuration: any `BoundedMpscQueue<T>` instantiated with a non-`Copy` owned type `T`.

**Path A — Bounded queue full (`capacity >= 1`, sequential or concurrent contention):**
1. Construct `let queue = BoundedMpscQueue::<T>::with_capacity(1);` (or `capacity = N` shared across multiple producers and a consumer).
2. Producer fills the available slot(s): `queue.push(item1)` returns `Ok(())`.
3. Producer (or a second concurrent producer losing the race for the last slot) calls `queue.push(item2)`.
4. `push` returns `Err(QueueError::Full)` while synchronously dropping `item2` inside `push`. The caller cannot retry `item2` after `queue.pop()` frees space.

**Path B — Zero-capacity queue (`capacity == 0`):**
1. Construct `let queue = BoundedMpscQueue::<T>::with_capacity(0);`.
2. Producer calls `queue.push(item1)`.
3. `push` returns `Err(QueueError::Full)` and immediately drops `item1` upon returning; `queue.pop()` returns `Err(QueueError::Empty)`.

### Root cause

In `src/mpsc.rs:69-85` (commit `5aedb70`; trace-instrumented lines `165-193` in the shared worktree):

```rust
pub fn with_capacity(capacity: usize) -> Self {
    Self {
        inner: if capacity == 0 {
            None
        } else {
            Some(ArrayQueue::new(capacity))
        },
    }
}

pub fn push(&self, item: T) -> Result<(), QueueError> {
    match &self.inner {
        Some(queue) => queue.push(item).map_err(|_| QueueError::Full),
        None => Err(QueueError::Full),
    }
}
```

The underlying primitive `crossbeam_queue::ArrayQueue::push(&self, value: T) -> Result<(), T>` (`crossbeam-queue 0.3.12`) explicitly preserves element ownership by returning `Err(value)` when full. However:
1. `QueueError` in `src/lib.rs:23-31` is a fieldless `#[derive(Debug, Clone, Copy, PartialEq, Eq)]` enum whose `Full` variant cannot carry `T`.
2. In the `Some(queue)` arm, `.map_err(|_| QueueError::Full)` binds the returned `T` to `_` and drops it immediately before returning `Err(QueueError::Full)`.
3. In the `None` arm (`capacity == 0`), `item` is moved into `push` and dropped when `Err(QueueError::Full)` is returned.
4. `BoundedMpscQueue<T>` has no `T: Copy` bound, and its wrapper discards the ownership guarantee provided by `ArrayQueue`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |
| Public API | 1/1 |
| Public API | 19/20 |

(Batch 1: `capacity = 1` sequential full push, 1/1; Batch 2: `capacity = 0` push, 1/1; Batch 3: `capacity = 2` concurrent 2-producer + 1-consumer contention over 20 trials of 100 items each, 19/20 trials lost owned items, totaling 132 of 2,000 items permanently destroyed undelivered.)

- **Test path**: `repro/test_bugMC-4_bounded_push_drop.sh`
- **Method**: Level 0 (`Public API` only; builds a temporary external Cargo crate against `shared-worktree/tools/lockfree-queue` with `CARGO_TARGET_DIR` outside the worktree; zero source modifications).
- **Command**:
```bash
timeout -k 10s 5m repro/test_bugMC-4_bounded_push_drop.sh < /dev/null 2>&1 | tee confirmation/MC-4/repro.log
```
- **Decisive verbatim output** (from `confirmation/MC-4/repro.log`):
```text
=== MC-4 Reproduction: BoundedMpscQueue::push Drops Owned Values on Full ===
[Case 1: cap=1 MC_hunt_s3_bounded trace] r1=Ok(()) r2=Err(Full) drops_immediately_after_full_push=1 undelivered_dropped_ids=[2] popped_id=1 violated=true
[Case 2: cap=0 MC_hunt_s3_bounded_cap0 trace] r1=Err(Full) drops_immediately_after_push=1 undelivered_dropped_ids=[1] pop_err=Some(Empty) violated=true
[Case 3: concurrent MPSC cap=2 sample trial 0] produced=100 delivered=94 full_errs=6 undelivered_dropped=6
[Case 3: concurrent MPSC cap=2 summary] reproduced=19/20 total_produced=2000 total_undelivered_dropped=132
[Negative Control: crossbeam_queue::ArrayQueue cap=2 retry] lossless=20/20 (0 undelivered drops)
RESULT: BUG_MC4_REPRODUCED (element conservation violated on BoundedMpscQueue::push)
```
- **Observed vs expected**:
  - *Observed*: On `capacity = 1`, the second `push` returns `Err(Full)` and immediately drops item `2` (`drops_immediately_after_full_push=1`, `undelivered_dropped_ids=[2]`). On `capacity = 0`, the first `push` returns `Err(Full)` and immediately drops item `1`. Under concurrent 2-producer + 1-consumer load (`capacity = 2`), 132 of 2,000 owned items were dropped undelivered across 19/20 trials.
  - *Expected*: A failed bounded push returns ownership of the rejected `item: T` to the caller (as `crossbeam_queue::ArrayQueue::push` and `std::sync::mpsc::SyncSender::try_send` do), enabling lossless retry and element conservation (`0` undelivered drops).
- **Negative control**: Running the identical concurrent 2-producer + 1-consumer workload on the underlying `crossbeam_queue::ArrayQueue::new(2)` with retry (`while let Err(returned) = q.push(item)`) achieved `20/20` lossless trials (`0` undelivered drops, all `2000/2000` items delivered).

### Suggested fix

Preserve ownership of the rejected `item: T` on a full bounded queue by changing `BoundedMpscQueue::push` (or introducing a generic error type such as `PushError<T>` / returning `Result<(), T>` or `Result<(), (QueueError, T)>`—mirroring `ArrayQueue::push` and `std::sync::mpsc::TrySendError<T>`):

```rust
pub fn push(&self, item: T) -> Result<(), T> {
    match &self.inner {
        Some(queue) => queue.push(item),
        None => Err(item),
    }
}
```

If API compatibility with `QueueError` must be retained on `push`, provide a value-returning `try_push(&self, item: T) -> Result<(), T>` (or `PushError::Full(T)`) and clearly document that any `Result<(), QueueError>` variant drops rejected items. Also consider whether `with_capacity(0)` should return a `Result` / panic / document its always-full rejection with ownership return.

Fix status: **Not tested** (shared worktree is read-only).

## Bug 2: `HAS_DW_CAS` Capability Constant Misreports Double-Word CAS Support Across Target Architectures

**Conditions** · Unused by built-in queues; hardware trapping was unexecuted on this host CPU, and non-x86 targets were checked via compiler configuration only

**Location**: `src/lib.rs:153-158`

### Impact

Any downstream crate querying the public capability constant `lockfree_queue::HAS_DW_CAS` to select a double-word CAS (DW-CAS) implementation receives an inaccurate answer that persists for the entire lifetime of the compiled binary:

- **False positive on baseline `x86_64` (observed live)**: On the default `x86_64-unknown-linux-gnu` target (baseline `x86-64` CPU without `cmpxchg16b`) and even when explicitly compiled with `-C target-feature=-cmpxchg16b`, `lockfree_queue::HAS_DW_CAS` evaluates to `true`, while `cfg!(target_feature = "cmpxchg16b")` and `cfg!(target_has_atomic = "128")` are both `false`. A caller gating a `cmpxchg16b` fast path on `lockfree_queue::HAS_DW_CAS` selects the DW-CAS path and unconditionally emits `lock cmpxchg16b` into a binary explicitly built without `cmpxchg16b`. On CPUs lacking the `cx16` feature (early AMD64 K8/Opteron, early Intel Nocona/Prescott, or VMs with `-cx16`), executing that path traps with `SIGILL` (and violates `#[target_feature(enable = "cmpxchg16b")]` soundness preconditions).
- **False negative on DW-CAS-capable non-`x86_64` targets (verified via `rustc --print cfg`)**: On `aarch64-unknown-linux-gnu` (64-bit, `target_has_atomic = "128"`), `s390x-unknown-linux-gnu` (64-bit, `target_has_atomic = "128"`), `i686-unknown-linux-gnu` (`target_arch = "x86"`, 32-bit, `target_has_atomic = "64"`), and `armv7-unknown-linux-gnueabihf` (`target_arch = "arm"`, 32-bit, `target_has_atomic = "64"`), `HAS_DW_CAS` evaluates to `false`, forcing callers onto fallback paths despite native hardware and compiler support.
- **Scope note**: `MpmcQueue`, `MpscQueue`, and `BoundedMpscQueue` inside `tools/lockfree-queue` delegate to `crossbeam_queue` and do not read `HAS_DW_CAS`; the impact is directly on external consumers of the `lockfree-queue` library API.

### Trigger scenario

1. **False positive (default or `-cmpxchg16b` `x86_64` build)**:
   1. A downstream Rust crate adds `lockfree-queue` as a dependency and builds for default `x86_64-unknown-linux-gnu` (or explicitly sets `RUSTFLAGS="-C target-feature=-cmpxchg16b"`).
   2. The caller checks `if lockfree_queue::HAS_DW_CAS` to decide whether to dispatch to a `cmpxchg16b`-based double-word CAS routine or a portable fallback.
   3. Because `#[cfg(target_arch = "x86_64")]` is active regardless of `target_feature = "cmpxchg16b"`, `lockfree_queue::HAS_DW_CAS` constant-folds to `true`, selecting the `cmpxchg16b` branch and compiling an unconditional call to `lock cmpxchg16b` into the baseline binary.
2. **False negative (non-`x86_64` targets with double-word atomics)**:
   1. A downstream crate compiles against `lockfree-queue` for `aarch64-unknown-linux-gnu`, `s390x-unknown-linux-gnu`, `i686-unknown-linux-gnu`, or `armv7-unknown-linux-gnueabihf`.
   2. `#[cfg(not(target_arch = "x86_64"))]` compiles `lockfree_queue::HAS_DW_CAS` to `false` even though `rustc` enables `target_has_atomic = "128"` (64-bit targets) or `target_has_atomic = "64"` (32-bit targets).

### Root cause

In `src/lib.rs:153-158` (lines 96–101 in the pre-instrumentation git snapshot `5aedb70`; lines 153–158 in the working tree):

```rust
/// Check if architecture supports double-word CAS (needed for some algorithms)
#[cfg(target_arch = "x86_64")]
pub const HAS_DW_CAS: bool = true;

#[cfg(not(target_arch = "x86_64"))]
pub const HAS_DW_CAS: bool = false;
```

The definition conflates `target_arch = "x86_64"` with double-word CAS availability:
- On `x86_64`, 128-bit CAS (`cmpxchg16b`) is an optional target feature (`target_feature = "cmpxchg16b"`), not part of the baseline `x86-64` ISA (`x86_64-unknown-linux-gnu` enables only `fxsr`, `sse`, and `sse2` by default, and does not set `target_has_atomic = "128"`).
- On other architectures, Rust already tracks native atomic widths via `target_has_atomic` (`"128"` on 64-bit `aarch64` / `s390x`; `"64"` on 32-bit `x86` / `arm`), which the `#[cfg(not(target_arch = "x86_64"))]` branch ignores entirely.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |

- **Test path**: `repro/test_bugCR-D-11_has_dw_cas_misreport.sh`
- **Method**: Level 0 (`Public API`) — builds and executes an external consumer crate depending on the unmodified `tools/lockfree-queue` crate (zero source edits), inspects the disassembly of the `-C target-feature=-cmpxchg16b` release binary with `objdump -d`, and verifies non-`x86_64` target predicates with `rustc --print cfg --target <triple>`.
- **Exact command**:
  ```bash
  set -o pipefail && \
  timeout -k 10s 5m repro/test_bugCR-D-11_has_dw_cas_misreport.sh < /dev/null 2>&1 | tee confirmation/CR-D-11/repro.log
  ```
- **Decisive verbatim output** (exit code `0`):
  ```text
  === Case 1: Default x86_64-unknown-linux-gnu (baseline x86-64, no cmpxchg16b) ===
  lockfree_queue::HAS_DW_CAS          = true
  cfg!(target_feature = "cmpxchg16b") = false
  cfg!(target_has_atomic = "128")     = false
  dispatch(HAS_DW_CAS)                = dw_cas_path_selected
  dispatch(target_feature cmpxchg16b) = fallback_path_selected
  RESULT: FALSE_POSITIVE_DETECTED

  === Case 2: Explicit x86_64 with -C target-feature=-cmpxchg16b ===
  lockfree_queue::HAS_DW_CAS          = true
  cfg!(target_feature = "cmpxchg16b") = false
  cfg!(target_has_atomic = "128")     = false
  dispatch(HAS_DW_CAS)                = dw_cas_path_selected
  dispatch(target_feature cmpxchg16b) = fallback_path_selected
  RESULT: FALSE_POSITIVE_DETECTED

  === Disassembly check on -C target-feature=-cmpxchg16b binary ===
  -- dispatch_via_lockfree_queue_const (buggy HAS_DW_CAS gate):
  0000000000014dd0 <_RNvCsiq3voiRBno0_16cr_d_11_consumer33dispatch_via_lockfree_queue_const>:
     14dd0: 48 8b 37              mov    (%rdi),%rsi
     14dd3: 48 8b 57 08           mov    0x8(%rdi),%rdx
     14dd7: e9 d4 ff ff ff        jmp    14db0 <_RNvCsiq3voiRBno0_16cr_d_11_consumer23dw_cas_cmpxchg16b_probe>
  -- dispatch_via_rustc_target_feature (control target_feature gate):
  -- cmpxchg16b instructions present in -C target-feature=-cmpxchg16b binary:
  0000000000014db0 <_RNvCsiq3voiRBno0_16cr_d_11_consumer23dw_cas_cmpxchg16b_probe>:
     14dc0: f0 48 0f c7 0f        lock cmpxchg16b (%rdi)
     14dd7: e9 d4 ff ff ff        jmp    14db0 <_RNvCsiq3voiRBno0_16cr_d_11_consumer23dw_cas_cmpxchg16b_probe>

  === Case 3: Cross-target compiler cfg verification (false negatives) ===
  target=aarch64-unknown-linux-gnu arch=aarch64 ptr_width=64bit rustc_target_has_atomic_128=true lockfree_queue_HAS_DW_CAS=false
  target=s390x-unknown-linux-gnu arch=s390x ptr_width=64bit rustc_target_has_atomic_128=true lockfree_queue_HAS_DW_CAS=false
  target=i686-unknown-linux-gnu arch=x86 ptr_width=32bit rustc_target_has_atomic_64=true lockfree_queue_HAS_DW_CAS=false
  target=armv7-unknown-linux-gnueabihf arch=arm ptr_width=32bit rustc_target_has_atomic_64=true lockfree_queue_HAS_DW_CAS=false

  SUMMARY: REPRODUCED — false positive on baseline/-cmpxchg16b x86_64 (live execution) and false negatives on 4 DW-CAS targets (4/4 via rustc --print cfg).
  ```
- **Observed vs. expected**: On default `x86_64-unknown-linux-gnu` and `-C target-feature=-cmpxchg16b`, `HAS_DW_CAS` returned `true` and dispatched unconditionally to `dw_cas_cmpxchg16b_probe` (`lock cmpxchg16b`), whereas it should return `false` and select `fallback_path_selected` (matching the control `dispatch_via_rustc_target_feature`, which returned `fallback_path_selected` and dead-code-eliminated the `cmpxchg16b` branch). On `aarch64`, `s390x`, `i686`, and `armv7`, `HAS_DW_CAS` compiles to `false` even though `rustc` reports native double-word atomic support.
- **Control (`RUSTFLAGS="-C target-feature=+cmpxchg16b"`)**:
  ```text
  lockfree_queue::HAS_DW_CAS          = true
  cfg!(target_feature = "cmpxchg16b") = true
  cfg!(target_has_atomic = "128")     = false
  dispatch(HAS_DW_CAS)                = dw_cas_path_selected
  dispatch(target_feature cmpxchg16b) = dw_cas_path_selected
  RESULT: MATCHED
  ```

### Suggested fix

Replace the `target_arch = "x86_64"` check in `src/lib.rs:153-158` with a target-capability `cfg!` expression covering both `target_has_atomic` for the target's double-word width and explicit `cmpxchg16b` on `x86_64`:

```rust
/// Check if the compilation target supports double-word CAS at compile time.
///
/// On `x86_64`, this requires `target_feature = "cmpxchg16b"` (or a target with
/// `target_has_atomic = "128"`). For runtime detection on baseline `x86_64`
/// binaries, use `std::arch::is_x86_feature_detected!("cmpxchg16b")`.
pub const HAS_DW_CAS: bool = cfg!(any(
    all(
        target_pointer_width = "64",
        any(
            target_has_atomic = "128",
            all(target_arch = "x86_64", target_feature = "cmpxchg16b"),
        ),
    ),
    all(target_pointer_width = "32", target_has_atomic = "64"),
    all(target_pointer_width = "16", target_has_atomic = "32"),
));
```

- **Tested?**: Not applied or tested in-tree (the checkout is read-only), though each predicate branch was verified against `rustc --print cfg` across `x86_64-unknown-linux-gnu` (default, `-cmpxchg16b`, `+cmpxchg16b`), `x86_64-apple-darwin`, `aarch64-unknown-linux-gnu`, `s390x-unknown-linux-gnu`, `i686-unknown-linux-gnu`, and `armv7-unknown-linux-gnueabihf`.
