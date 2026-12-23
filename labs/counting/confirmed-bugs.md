# Confirmed bugs — labs/counting

Specular confirmed 10 bugs (2 Critical, 4 High, 4 Medium) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-unbounded-signal-theft-spin-wait-deadlock-on-silent-thread-exit-esrch-or-masked-sigusr1-in-06_lim_sigc) | POSIX signal-based limit counter deadlocks permanently when a worker masks the theft signal or exits unregistered | Public API (`repro/test_bugMC-2_sig_theft_deadlock.c`) | Critical | Slow-path `counter_add` or `counter_sub` in `06_lim_sig.c` permanently deadlocks holding `g_gblcnt_mutex` when a registered thread masks `SIGUSR1` (allowed by `common/counter.h`) or exits without unregistering, blocking all readers, registrations, and slow-path updates across the counter until process restart. |
| [Bug 2](#bug-2-ignored-sys_membarrier-failure-collapses-asymmetric-barrier-and-corrupts-counter-state-in-08_lim_membarrierc) | Linux membarrier limit counter corrupts counts and bypasses limits permanently when runtime barrier calls fail | Reproduced (`repro/test_bugMC-3_membarrier_fail.c`) | Critical | Runtime `SYS_membarrier` failure (e.g., post-init `seccomp` filtering) is ignored by `08_lim_membarrier.c`, collapsing fast/slow-path mutual exclusion and causing silent lost updates, double-counting, failed `counter_sub` drains, and permanent unsigned-underflow limit bypass across the counter until full re-initialization. |
| [Bug 3](#bug-3-duplicate-counter_thread_registertid-on-an-active-slot-overwrites-live-state-leaking-reserve-and-losing-counts) | Re-registering an active thread slot permanently loses counts and leaks capacity in slot-based counters | Public API (`repro/test_bugMC-4_dup_register.sh`) | High | Calling `counter_thread_register` on an already-active slot in five slot-based counters permanently loses accumulated local counts and leaks `g_globalreserve`, causing false `counter_add` rejections below `limit` for unrelated threads until full re-initialization; bounded to callers misusing registration lifecycle. |
| [Bug 4](#bug-4-cross-thread-counter_thread_unregisterother_tid-detaches-live-owners-slot-leaving-orphaned-counts-and-leaked-reserve-in-inactive-slot) | Unregistering another thread's slot or using stale state after re-initialization permanently loses counts and leaks capacity | Public API (`repro/test_bugMC-5_cross_unreg.sh`) | High | Cross-thread `counter_thread_unregister` or post-reinit updates with stale `tl_tid` across five slot-based counters silently orphan counts in inactive slots and permanently leak `g_globalreserve`, causing false `counter_add` rejections for unrelated threads until full re-initialization; bounded to callers violating slot-ownership lifecycle. |
| [Bug 5](#bug-5-un-restored-process-wide-sigusr1-handler-and-non-atomic-tl_tid-read-in-signal-handler-06_lim_sigc) | POSIX signal-based limit counter permanently clobbers process signal handling after cleanup and uses unsafe handler state | Public API (`repro/test_bugCR-D-3_sigusr1_clobber.c`) | High | Normal `counter_global_init`/`counter_global_destroy` in `06_lim_sig.c` permanently clobbers the process-wide `SIGUSR1` handler without restoration, silently breaking host signal handlers or `SIG_DFL` termination for the rest of the process lifetime, while non-atomic `tl_tid` access in the handler introduces C11 UB and unsafe `-fPIC` TLS calls. |
| [Bug 6](#bug-6-signed-32-bit-spin-counter-overflow-in-flush_local_count_locked-08_lim_membarrierc-06_lim_sigc) | Prolonged worker stalls overflow the wait counter in signal and membarrier limit counters, disabling yield backoff | Controlled timing (`repro/test_bugCR-D-4_spin_overflow.sh`) | Medium | In `08_lim_membarrier.c` and `06_lim_sig.c`, prolonged single-thread stalls past `INT_MAX` wait iterations overflow the signed spin counter in `flush_local_count_locked`, aborting UBSan builds or disabling `os_thread_yield` backoff for over two billion tight-spin iterations under `-O3`, starving co-scheduled threads. |
| [Bug 7](#bug-7-missing-tid-and-tl_tid-bounds-checks-allow-out-of-bounds-g_slots-access-across-slot-based-counters) | Invalid thread IDs or unregistered updates corrupt global memory and crash slot-based counters | Public API (`repro/test_bugCR-D-8_bounds.sh`) | High | Invalid `tid` values or unregistered `counter_add`/`counter_sub` calls across six slot-based counters access `g_slots` out of bounds, corrupting adjacent `.bss` globals (`g_slot_ptrs`, `g_gblcnt_mutex`), permanently losing counts, and crashing processes with `SIGSEGV`; bounded to callers violating documented registration and `tid` preconditions. |
| [Bug 8](#bug-8-unregisteredstale-tl_stripe-updates-skipped-by-counter_read-and-64-vs-128-stripe-aliasing-in-07_stripedc) | Striped counter aliases threads above 64 into severe contention and hides unregistered updates from reads | Public API (`repro/test_bugCR-D-9_striped.sh`) | Medium | Hardcoding 64 stripes for 128 threads in `07_striped.c` causes severe cache-line contention for valid `tid >= 64` while preserving count conservation; unregistered or post-reinit stale-TLS calls also silently hide updates from `counter_read` until another thread raises `g_max_stripe`. |
| [Bug 9](#bug-9-posix-os_sleep_ms-ignores-nanosleep-eintr-interruption-commonos_platformh) | POSIX sleep helper returns early on signal interruption, truncating sleeps during signal-based counter theft | Public API (`repro/test_bugCR-D-10_os_sleep_eintr.sh`) | Medium | POSIX `os_sleep_ms` in `common/os_platform.h` omits `EINTR` retry on `nanosleep`, so any caught signal—including `06_lim_sig.c` `SIGUSR1` reservation theft—permanently truncates the sleep call and leaves `errno` set, distorting warmup or sampling windows without corrupting counter state. |
| [Bug 10](#bug-10-os_thread_create-placed-inside-assert-is-stripped-under--dndebug-teststest_invariantsc) | Building the invariant test suite with assertions disabled strips thread creation and crashes every test binary | Public API (`repro/test_bugCR-D-13_ndebug_assert_thread_create.sh`) | Medium | Wrapping `os_thread_create` inside `assert` in `tests/test_invariants.c` strips all thread creation under `-DNDEBUG`, causing `os_thread_join` to crash all eight invariant test binaries with `SIGSEGV` (or skip thread execution); impact is confined to release-mode test execution, not library code. |

## Bug 1: Unbounded Signal-Theft Spin-Wait Deadlock on Silent Thread Exit (`ESRCH`) or Masked `SIGUSR1` in `06_lim_sig.c`

**Conditions** · Signal masking follows the public contract, whereas silent thread exit violates caller lifecycle guidance

**Location**: impl/06_lim_sig.c:109-113, impl/06_lim_sig.c:116-144, impl/06_lim_sig.c:203-213

### Impact

A slow-path `counter_add` or `counter_sub` call that invokes `flush_local_count_locked` permanently deadlocks while holding `g_gblcnt_mutex` and burning 100% CPU in an unbounded spin/yield loop. Because `g_gblcnt_mutex` is never released, the entire counter instance locks up permanently:

- The flushing `counter_add` / `counter_sub` call never returns (even when sufficient global capacity exists).
- Every concurrent or subsequent `counter_read()`, `counter_thread_register()`, `counter_thread_unregister()`, and slow-path `counter_add()` / `counter_sub()` call blocks forever on `g_gblcnt_mutex`.
- Even the stalled victim thread cannot unblock the system by calling `counter_thread_unregister()` or hitting its own slow path, because both paths block on `g_gblcnt_mutex`.
- The hang does not self-recover.

Two distinct conditions trigger this deadlock:
1. **Inherited or thread-local `SIGUSR1` mask (fully compliant with `common/counter.h`)**: standard POSIX multithreaded applications that block `SIGUSR1` via `pthread_sigmask(SIG_BLOCK, ...)` before spawning worker threads (or inherit a blocked `SIGUSR1` mask from a parent process) deadlock deterministically.
2. **Abnormal / silent thread exit without unregistering**: if a registered worker holding a local reservation terminates without calling `counter_thread_unregister()` (e.g., via `pthread_exit`, `pthread_cancel`, or an early error return), `pthread_kill` returns `ESRCH` (for an unjoined exited thread on Linux/glibc; calling `pthread_kill` after `pthread_join` is POSIX undefined behavior), which is ignored, causing the same permanent spin-wait deadlock.

### Trigger scenario

Required configuration: POSIX build (`OS_HAS_POSIX_SIGNALS == 1`, Linux or macOS) linked with `impl/06_lim_sig.c` and any finite limit (e.g., `counter_global_init(100, 32)`).

#### Path A — Inherited blocked `SIGUSR1` (strictly `common/counter.h`-compliant)
1. Main thread blocks `SIGUSR1` via `pthread_sigmask(SIG_BLOCK, ...)` (standard POSIX idiom before spawning worker threads) and calls `counter_global_init(100, 32)`.
2. Worker `T1` spawns (inheriting `SIGUSR1` masked), calls `counter_thread_register(0)`, and calls `counter_add(1)`. `T1` receives a local reservation (`g_slots[0].counter = 1`, `g_slots[0].countermax = 32`, `g_globalreserve = 32`, remaining unreserved capacity = `68`).
3. Worker `T2` calls `counter_thread_register(1)` and `counter_add(70)` (valid because `1 + 70 = 71 <= 100`).
4. `T2` misses the fast path, acquires `g_gblcnt_mutex`, sees `100 - 0 - 32 = 68 < 70`, and calls `flush_local_count_locked(1)`.
5. `T2` stores `g_slots[0].theft = THEFT_REQ`, sends `pthread_kill(g_slots[0].pthread_id, SIGUSR1)`, and spins forever in `while (pending > 0)` because `SIGUSR1` remains pending/blocked on `T1` and `flush_local_count_sig` never executes.
6. Any caller of `counter_read()` (`T3`) or `T1` attempting `counter_thread_unregister(0)` blocks forever on `g_gblcnt_mutex`.

#### Path B — Silent worker exit (`ESRCH`)
1. `counter_global_init(100, 32)` initializes the counter with default unmasked `SIGUSR1`.
2. Worker `T1` calls `counter_thread_register(0)` and `counter_add(1)` (acquiring `countermax = 32`), then exits without calling `counter_thread_unregister(0)` (remaining unjoined).
3. Worker `T2` calls `counter_thread_register(1)` and `counter_add(70)`, enters `flush_local_count_locked(1)` under `g_gblcnt_mutex`, and calls `pthread_kill(g_slots[0].pthread_id, SIGUSR1)`.
4. `pthread_kill` returns `ESRCH` (3), which `flush_local_count_locked` discards on both initial send and every periodic resend; `T2` spins forever while `T3`'s `counter_read()` blocks permanently on `g_gblcnt_mutex`.

### Root cause

In `impl/06_lim_sig.c` (uninstrumented `HEAD` commit `74e4801`):

1. **Missing `SIGUSR1` unblock during registration (`impl/06_lim_sig.c:175-195`, `:203-213`)**: `counter_global_init` installs `flush_local_count_sig` via `sigaction(SIGUSR1, &sa, NULL)` (`:176-180`), and `counter_thread_register` activates the slot (`:203-213`), but neither unblocks `SIGUSR1` via `pthread_sigmask(SIG_UNBLOCK, ...)`. Because `common/counter.h` is an implementation-agnostic interface across 8 backends and imposes no signal-mask requirement, any worker inheriting a blocked `SIGUSR1` never runs `flush_local_count_sig`. Meanwhile, the fast path (`:253`, `:288`) continues to execute when `theft == THEFT_REQ`, and `fastpath_exit` (`:229-236`) only advances `THEFT_ACK -> THEFT_READY`, never `THEFT_REQ -> THEFT_READY`.
2. **Discarded `pthread_kill` return value and unbounded spin-wait under global mutex (`impl/06_lim_sig.c:109-113`, `:116-144`)**:
   - At `:110`, `pthread_kill(g_slots[i].pthread_id, SIGUSR1)` discards its return value and unconditionally marks `signaled[i] = true; pending++;` (`:111-112`).
   - In the polling loop `while (pending > 0)` (`:116-144`), the periodic resend at `:133-135` (`else if (st == THEFT_REQ && (rounds % 2048 == 0))`) calls `pthread_kill` again while discarding its return value, and performs no liveness probe at all when `st == THEFT_ACK`.
   - Because the loop has no error check, no bound, and holds `g_gblcnt_mutex` (`:264`, `:298`), both `ESRCH` and undeliverable masked `SIGUSR1` turn `flush_local_count_locked` into a permanent system-wide deadlock.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 6/6 |

- **Test file**: `repro/test_bugMC-2_sig_theft_deadlock.c`
- **Source modifications**: None (compiled directly against read-only worktree `impl/06_lim_sig.c` without `-DTLA_TRACE`, verified via `gcc -E` to match `HEAD` commit `74e4801`).
- **Exact build and run command**:
```bash
SRC=confirmation/shared-worktree
OUT=confirmation/MC-2
REPRO=repro/test_bugMC-2_sig_theft_deadlock.c
timeout -k 10s 30s gcc -std=c11 -O2 -Wall -Wextra -Wpedantic -pthread -I"$SRC/common" "$SRC/impl/06_lim_sig.c" "$REPRO" -o "$OUT/test_bugMC-2_sig_theft_deadlock" -pthread < /dev/null && \
timeout -k 10s 60s "$OUT/test_bugMC-2_sig_theft_deadlock" < /dev/null | tee "$OUT/repro.log"
```
- **Decisive verbatim output** (full log in `confirmation/MC-2/repro.log`):
```text
=== MC-2 Reproduction: 06_lim_sig (os=linux arch=x86_64) ===
[Control trial 1] PASS: counter_add(70)=1 in 8 us, counter_read()=71 (expected 71)
[Control trial 2] PASS: counter_add(70)=1 in 8 us, counter_read()=71 (expected 71)
[Control trial 3] PASS: counter_add(70)=1 in 8 us, counter_read()=71 (expected 71)
[Scenario A-masked trial 1 t=500ms] t2_done=0 t3_read_done=0 t2_cpu_ms=652 (+500) t1_hb=602398 t1_sigusr1_pending=1 t1_unreg=(started=0,done=0)
[Scenario A-masked trial 1 t=1000ms] t2_done=0 t3_read_done=0 t2_cpu_ms=1152 (+500) t1_hb=1072547 t1_sigusr1_pending=1 t1_unreg=(started=0,done=0)
[Scenario A-masked trial 1 t=1500ms] t2_done=0 t3_read_done=0 t2_cpu_ms=1652 (+500) t1_hb=1072559 t1_sigusr1_pending=1 t1_unreg=(started=1,done=0)
[Scenario A-masked trial 1 t=2000ms] t2_done=0 t3_read_done=0 t2_cpu_ms=2152 (+500) t1_hb=1072559 t1_sigusr1_pending=1 t1_unreg=(started=1,done=0)
[Scenario A-masked trial 1] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 t1_unreg_started=1 t1_unreg_done=0 t1_sigusr1_pending=1 t2_cpu_advances=4/4 t1_hb_advances=3/2)
[Scenario A-masked trial 2] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 t1_unreg_started=1 t1_unreg_done=0 t1_sigusr1_pending=1 t2_cpu_advances=4/4 t1_hb_advances=2/2)
[Scenario A-masked trial 3] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 t1_unreg_started=1 t1_unreg_done=0 t1_sigusr1_pending=1 t2_cpu_advances=4/4 t1_hb_advances=3/2)
[Scenario B-ESRCH trial 1 t=500ms] t2_done=0 t3_read_done=0 t2_cpu_ms=652 (+500) pthread_kill(t1,0)=ESRCH(3)
[Scenario B-ESRCH trial 1 t=1000ms] t2_done=0 t3_read_done=0 t2_cpu_ms=1152 (+500) pthread_kill(t1,0)=ESRCH(3)
[Scenario B-ESRCH trial 1 t=1500ms] t2_done=0 t3_read_done=0 t2_cpu_ms=1652 (+500) pthread_kill(t1,0)=ESRCH(3)
[Scenario B-ESRCH trial 1 t=2000ms] t2_done=0 t3_read_done=0 t2_cpu_ms=2152 (+500) pthread_kill(t1,0)=ESRCH(3)
[Scenario B-ESRCH trial 1] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 pthread_kill_rc=3(ESRCH) t2_cpu_advances=4/4)
[Scenario B-ESRCH trial 2] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 pthread_kill_rc=3(ESRCH) t2_cpu_advances=4/4)
[Scenario B-ESRCH trial 3] RESULT: DEADLOCK=YES (t2_done=0 t3_read_done=0 pthread_kill_rc=3(ESRCH) t2_cpu_advances=4/4)

=== SUMMARY ===
Control (unmasked registered worker): 3/3 completed cleanly
Scenario A (Level 0, inherited masked SIGUSR1): 3/3 permanent deadlock
Scenario B (Level 0, silent thread exit / ESRCH): 3/3 permanent deadlock
```

- **Observed vs. expected**:
  - **Control (negative control, unmasked registered worker)**: 3/3 completed cleanly in **8 µs** (`counter_add(70)=1`, `counter_read()=71`).
  - **Path A (inherited masked `SIGUSR1`, 3/3)**: After 2000 ms (> 250,000× the 8 µs control latency), `T1` ran > 1,072,000 heartbeat iterations with `SIGUSR1` pending (`t1_sigusr1_pending=1`) before blocking forever inside `counter_thread_unregister(0)` (`t1_unreg_started=1, t1_unreg_done=0`), `T2` burned +500 ms CPU per 500 ms interval (`4/4` intervals, `t2_cpu_ms=2152`) without completing `counter_add(70)` (`t2_done=0`), and `T3`'s `counter_read()` never returned (`t3_read_done=0`).
  - **Path B (silent exit / `ESRCH`, 3/3)**: With `pthread_kill(t1, 0) == ESRCH (3)`, `T2` burned +500 ms CPU per 500 ms interval (`4/4` intervals, `t2_cpu_ms=2152`) without completing `counter_add(70)` (`t2_done=0`), and `T3`'s `counter_read()` never returned (`t3_read_done=0`).

### Suggested fix

*(Not tested in-tree; shared source worktree is read-only.)*

1. **Unblock `SIGUSR1` on thread registration (`impl/06_lim_sig.c:203-213`)**: Inside `counter_thread_register(int tid)` (before setting `g_slots[tid].active = true`), explicitly unblock `SIGUSR1` for the calling thread:
   ```c
   sigset_t unblock;
   sigemptyset(&unblock);
   sigaddset(&unblock, SIGUSR1);
   pthread_sigmask(SIG_UNBLOCK, &unblock, NULL);
   ```
   Optionally register a `pthread_key_t` destructor during `counter_global_init` (associated via `pthread_setspecific` in `counter_thread_register`) so threads that terminate via `pthread_exit` or `pthread_cancel` without calling `counter_thread_unregister` automatically invoke `counter_thread_unregister(tid)` before their TCB is torn down (also avoiding POSIX UB from signaling a reclaimed `pthread_t` after `pthread_join`).
2. **Check `pthread_kill` return values and handle `ESRCH` (`impl/06_lim_sig.c:109-144`)**: Check the return value of `pthread_kill` at `:110` and `:134` (and periodically probe `pthread_kill(g_slots[i].pthread_id, 0)` when `st == THEFT_ACK`). If `pthread_kill` returns `ESRCH`, the target thread is gone and can no longer execute the fast path: fold its `counter`/`countermax` into `g_globalcount`/`g_globalreserve`, mark `g_slots[i].active = false`, reset `theft = THEFT_IDLE`, and decrement `pending` rather than spinning forever.

## Bug 2: Ignored `SYS_membarrier` Failure Collapses Asymmetric Barrier and Corrupts Counter State in `08_lim_membarrier.c`

**Conditions** · Requires barrier calls to succeed at startup and fail later at runtime, such as under post-init sandboxing

**Location**: `impl/08_lim_membarrier.c:83-101, 139-159, 230-293`

### Impact

When `syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0)` fails at runtime after `counter_global_init()` has registered `membarrier` support (`g_use_membarrier == true`), callers of `counter_read()`, `counter_add()`, and `counter_sub()` observe silent data corruption and permanent loss of the `[0, limit]` bound guarantee:

1. **Lost updates**: A concurrent fast-path `counter_add(1)` (or `counter_sub(1)`) returns `true`, yet its update is overwritten by the flusher zeroing `s->counter`, causing `counter_read()` to diverge from the sum of accepted operations (`expected=996 observed=995`, `diff=-1`).
2. **Double-counting and immediate bound overshoot**: When the worker stores `c + delta` (or `c - delta`) to `s->counter` after the flusher has already folded `c` into `g_globalcount` and zeroed `s->counter` and `s->countermax`, `c` is counted twice and `counter_read()` jumps above `limit` (`limit=1000`, `expected=996`, `observed=1016`, `diff=+20`).
3. **Permanent, unrecoverable corruption and unbounded limit bypass**: Once `s->counter > 0` while `s->countermax == 0`, two permanent failures cascade:
   - `flush_local_count_locked()` (`impl/08_lim_membarrier.c:128`) skips any slot with `countermax == 0`, so subsequent `counter_sub(observed)` calls cannot reclaim the stranded local count and falsely return `false` (`counter_sub(1016)=false remaining=1016`).
   - On the worker's fast path (`impl/08_lim_membarrier.c:240`), `cmax - c >= delta` evaluates `0 - 21` in unsigned `uint64_t` arithmetic, underflowing to `UINT64_MAX - 20`. Every subsequent fast-path `counter_add()` on that slot succeeds unconditionally, driving `counter_read()` arbitrarily far past `limit` (`1016 -> 1037 -> 1058 -> 1079 -> 1100 -> ...`).

The state never self-heals.

### Trigger scenario

Preconditions: Linux host with `SYS_membarrier` private-expedited registration available at startup (no TSan), followed by runtime `SYS_membarrier(MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0)` failure (for example, installing a standard `seccomp`-BPF sandbox filter returning `EPERM` after `counter_global_init()`, or executing in a sandbox/checkpoint-restore environment where a child/restored `mm_struct` does not preserve `membarrier_state`).

1. Main thread calls `counter_global_init(1000, 1024)`. `init_membarrier_support()` invokes `syscall(SYS_membarrier, MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED, 0)`, which returns `0` and sets `g_use_membarrier = true`.
2. The process installs a `seccomp`-BPF filter that denies `SYS_membarrier` with `EPERM` (matching post-initialization privilege drop in Linux services/sandboxes).
3. Worker thread (tid 0) registers and runs `counter_add(1)` 20 times, acquiring local budget (`counter = 20`, `countermax > 20`).
4. Concurrently:
   - **Worker (tid 0)** writes cold application memory (queuing DRAM RFOs in its FIFO store buffer) and calls fast-path `counter_add(1)` (or `counter_sub(1)`): stores `s->counting = 1` (stays buffered behind prior stores), executes compiler-only `fastpath_asymmetric_barrier()`, loads `s->theft == MB_THEFT_IDLE`, and loads `c = 20`, `cmax`.
   - **Flusher (tid 1)** calls `counter_add(975)`, exceeds unreserved global budget, acquires `g_gblcnt_mutex`, and enters `flush_local_count_locked(1)`: sets `g_slots[0].theft = MB_THEFT_REQ`, calls `slowpath_asymmetric_barrier()` whose `syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0)` returns `-1` (`EPERM`) and is ignored, then loads `g_slots[0].counting == 0` (since tid 0's `counting = 1` store has not drained and no IPI was delivered).
5. Flusher folds `c = 20` into `g_globalcount`, subtracts `cmax` from `g_globalreserve`, and zeroes `g_slots[0].counter = 0` and `g_slots[0].countermax = 0` while Worker concurrently writes `g_slots[0].counter = 21` (or `19` for `counter_sub`), permanently corrupting the counter.

### Root cause

In `impl/08_lim_membarrier.c` (clean `HEAD` `74e4801` line numbers):

- `init_membarrier_support()` (`impl/08_lim_membarrier.c:73-81`) checks `SYS_membarrier` only once during `counter_global_init()`, setting `g_use_membarrier = true` on success.
- `fastpath_asymmetric_barrier()` (`impl/08_lim_membarrier.c:93-101`) checks `g_use_membarrier` and, when `true`, emits only `atomic_signal_fence(memory_order_seq_cst)` (zero hardware memory barrier instructions).
- `slowpath_asymmetric_barrier()` (`impl/08_lim_membarrier.c:83-91`) casts the return value of `syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0)` to `(void)` and returns immediately without checking for errors:
  ```c
  if (atomic_load_explicit(&g_use_membarrier, memory_order_relaxed)) {
      (void)syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0);
      return;
  }
  ```

The Dekker mutual exclusion between worker fast path (`counting = 1; barrier; read theft`) and flusher slow path (`theft = MB_THEFT_REQ; barrier; read counting`) relies on the slow-path `SYS_membarrier` issuing an IPI full memory barrier to every CPU running threads of the process. When `SYS_membarrier` returns an error (such as `-1` / `EPERM`), no IPI is sent to peer CPUs, so neither side forces the worker CPU's store buffer to drain before the flusher observes `counting == 0`. Both threads therefore enter their critical sections on `g_slots[i].counter` and `g_slots[i].countermax` simultaneously (`impl/08_lim_membarrier.c:146-159` vs `:234-245` and `:267-277`). Once a late worker store leaves `counter > 0` with `countermax == 0`, `flush_local_count_locked()` (`:128`) skips the slot and `counter_add()` (`:240`) suffers unsigned `cmax - c` underflow, making the corruption permanent.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/5 (plain hot-cache `add`) |
| Public API | 5/5 (pure-C 128 MiB streaming writes, `add`) |
| Public API | 3/5 (pure-C 128 MiB streaming writes, `sub`) |
| Controlled timing | 5/5 (`clflushopt` + cross-socket CPU pinning, `add`) |
| Controlled timing | 3/5 (`clflushopt` + cross-socket CPU pinning, `sub`) |

- **Test path**: `repro/test_bugMC-3_membarrier_fail.c`
- **Source modification**: None (compiled directly against unmodified `impl/08_lim_membarrier.c`, without `-DTLA_TRACE`).
- **Build & run commands (Level 0 — `Public API`)**:
  ```bash
  SRC=confirmation/shared-worktree
  OUT=confirmation/MC-3/test_bugMC-3
  REPRO=repro/test_bugMC-3_membarrier_fail.c

  gcc -std=c11 -O3 -Wall -Wextra -pthread -I"$SRC/common" -o "$OUT" "$SRC/impl/08_lim_membarrier.c" "$REPRO" -pthread
  timeout -k 10s 60s "$OUT" --mode stream --op add --rounds 50000 < /dev/null
  timeout -k 10s 60s "$OUT" --mode stream --op sub --rounds 50000 < /dev/null
  ```
- **Decisive verbatim output (`Public API`, `stream`, `op=add`, trial 1)**:
  ```text
  config: mode=stream op=add seccomp=1 rounds=50000 pre_mb=0(e=0) post_mb=-1(e=1)
  BUG_VIOLATION iter=1278 base=0 setup=20 worker=1 flusher=975 expected=996 observed=995 limit=1000 (diff=-1)
  BUG_VIOLATION iter=1927 base=0 setup=20 worker=1 flusher=975 expected=996 observed=1016 limit=1000 (diff=20)
  PERMANENT_CORRUPTION iter=1928 counter_sub(1016)=false remaining=1016 (limit=1000)
  BUG_VIOLATION iter=1928 base=1016 setup=20 worker=1 flusher=0 expected=1037 observed=1037 limit=1000 (diff=0)
  BUG_VIOLATION iter=1929 base=1037 setup=20 worker=1 flusher=0 expected=1058 observed=1058 limit=1000 (diff=0)
  BUG_VIOLATION iter=1930 base=1058 setup=20 worker=1 flusher=0 expected=1079 observed=1079 limit=1000 (diff=0)
  BUG_VIOLATION iter=1931 base=1079 setup=20 worker=1 flusher=0 expected=1100 observed=1100 limit=1000 (diff=0)
  SUMMARY: mode=stream op=add seccomp=1 violations=6
  ```
- **Decisive verbatim output (`Public API`, `stream`, `op=sub`, trial 1)**:
  ```text
  config: mode=stream op=sub seccomp=1 rounds=50000 pre_mb=0(e=0) post_mb=-1(e=1)
  BUG_VIOLATION iter=889 base=0 setup=20 worker=-1 flusher=975 expected=994 observed=1014 limit=1000 (diff=20)
  PERMANENT_CORRUPTION iter=890 counter_sub(1014)=false remaining=1014 (limit=1000)
  BUG_VIOLATION iter=890 base=1014 setup=20 worker=-1 flusher=0 expected=1033 observed=1033 limit=1000 (diff=0)
  SUMMARY: mode=stream op=sub seccomp=1 violations=6
  ```
- **Expected vs. observed**:
  - Expected: `observed == expected`, `0 <= observed <= limit (1000)`, and `counter_sub(observed)` returns `true` draining back to `0`.
  - Observed: lost update (`observed=995` vs `expected=996`), double-count exceeding limit (`observed=1016 > 1000` for `add`, `observed=1014 > 1000` for `sub`), failed drain (`counter_sub(1016)=false`), and unbounded subsequent growth past `limit` (`1037 -> 1058 -> 1079 -> 1100`).
- **Negative controls (identical workload without `seccomp`, `SYS_membarrier` succeeds with `post_mb=0(e=0)`)**:
  - `--control --mode stream --op add --rounds 50000`: `0/5` violations across 250,000 rounds.
  - `--control --mode clflush --op add --rounds 50000`: `0/5` violations across 250,000 rounds.

### Suggested fix

Do not ignore the return value of `syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0)` in `slowpath_asymmetric_barrier()`.

Crucially, simply flipping `g_use_membarrier = false` and executing a local `atomic_thread_fence(memory_order_seq_cst)` is **not sufficient** for any worker already in flight that observed `g_use_membarrier == true` and emitted only `atomic_signal_fence`: a local fence on the flusher CPU does not drain remote CPUs' store buffers.

A sound fix in `slowpath_asymmetric_barrier()`:
1. Check `if (syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0) == 0) return;`.
2. On failure with `errno == EPERM`, attempt re-registration (`MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED`) and retry `MEMBARRIER_CMD_PRIVATE_EXPEDITED` (recovers from lost registration in non-inheriting `fork()`/CRIU/sandbox environments).
3. If still failing, attempt `syscall(SYS_membarrier, MEMBARRIER_CMD_GLOBAL, 0)` (does not require prior registration).
4. If no process-wide barrier syscall succeeds, **fail closed** (e.g., `abort()` with a diagnostic message, matching `liburcu` / Folly asymmetric fence semantics), because mutual exclusion with already-in-flight compiler-barrier fast paths cannot be restored without a process-wide barrier.

*(Not tested / not patched in this read-only confirmation worktree.)*

## Bug 3: Duplicate `counter_thread_register(tid)` on an Active Slot Overwrites Live State, Leaking Reserve and Losing Counts

**Conditions** · Triggered by same-thread re-registration or duplicate thread IDs; cross-thread reuse violates documented uniqueness rules

**Location**: `impl/05_lim_atomic.c` (also `impl/03_stat_end.c`, `impl/04_lim_simple.c`, `impl/06_lim_sig.c`, `impl/08_lim_membarrier.c`)

### Impact

Calling `counter_thread_register(tid)` on an already-active slot permanently loses all local counts accumulated in that slot and—across all four limit counters—permanently leaks its reserved capacity from `g_globalreserve`:

- **Permanent count loss (`03_stat_end`, `04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, `08_lim_membarrier`)**: Callers of `counter_read()` observe a sudden drop (e.g., from `11` to `0`) because counts stored in `g_slots[tid]` are zeroed without being folded into `g_globalcount` or `g_finalcount`. Even after all threads unregister, the lost counts are never recovered.
- **Permanent capacity leak and false rejections (`04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, `08_lim_membarrier`)**: Because `g_slots[tid]`'s `countermax` is zeroed without subtracting it from `g_globalreserve`, the available budget `g_globalcountmax - g_globalcount - g_globalreserve` is permanently reduced by the overwritten `countermax`. Subsequent `counter_add()` calls return `false` well below the configured `limit` (e.g., failing at `2/3` or `51/100`), violating `exact_limit = true` on `05_lim_atomic`, `06_lim_sig`, and `08_lim_membarrier`. Neither `flush_local_count_locked()` nor `counter_thread_unregister()` can reclaim the leaked reserve; only a full `counter_global_init()` resets the state.
- **Scope**: Affects both cross-thread duplicate `tid` registration and same-thread re-registration without an intervening `counter_thread_unregister(tid)`. (In `06_lim_sig` and `08_lim_membarrier`, the overwrite also resets `theft`, `counting`, and `pthread_id` on the live slot.)

### Trigger scenario

Configuration: any of `03_stat_end`, `04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, or `08_lim_membarrier`, compiled with standard C11/pthreads (`-std=c11 -O2 -pthread`) and zero source modifications.

#### Sequence A — Cross-thread duplicate `tid` (minimal reserve leak, `limit=3, batch=2`)
1. Initialize via `counter_global_init(3, 2)`.
2. Thread `t1` calls `counter_thread_register(0)`.
3. Thread `t1` calls `counter_add(1)` — enters the slow path, increments `g_globalcount` to `1`, and `balance_count_locked(0)` reserves `new_max = (3 - 1) / 2 = 1`, setting `g_globalreserve = 1` and slot `0`'s `countermax = 1`.
4. While `t1` is still active on slot `0`, thread `t2` calls `counter_thread_register(0)` — unconditionally zeroes slot `0` (`counter = 0`, `countermax = 0`), leaving `g_globalreserve = 1`.
5. After `t1` and `t2` unregister slot `0`, thread `t3` registers `tid = 1` and attempts `counter_add(1)` twice: the first succeeds (`counter_read() == 2`), and the second returns `false` because `g_globalcountmax - g_globalcount - g_globalreserve = 3 - 2 - 1 = 0`.

#### Sequence B — Count loss + reserve leak (cross-thread or same-thread, `limit=100, batch=64`)
1. Initialize via `counter_global_init(100, 64)` (or `(0, 64)` for `03_stat_end`).
2. Thread `t1` calls `counter_thread_register(0)`, `counter_add(1)`, and `counter_add(10)`. On limit counters, `balance_count_locked(0)` reserves `49` and moves `1` to slot `0`, then fast-path `counter_add(10)` brings local `counter = 11`, `countermax = 49`, `g_globalcount = 0`, `g_globalreserve = 49` (`counter_read() == 11`). On `03_stat_end`, `g_slots[0].value == 11` and `g_finalcount == 0`.
3. Either thread `t2` or the same thread `t1` calls `counter_thread_register(0)` without an intervening `counter_thread_unregister(0)`.
4. `counter_read()` immediately drops from `11` to `0`, and on all four limit counters a fresh thread `t3` on `tid = 1` can only add `51` before `counter_add(1)` permanently returns `false` (`49` units of `limit = 100` leaked).

### Root cause

In all five slot-based implementations, `counter_thread_register(int tid)` acquires the global mutex (`g_gblcnt_mutex` or `g_final_mutex`) and unconditionally zeroes the slot fields without checking whether `g_slots[tid].active` (or `g_slot_ptrs[tid] != NULL`) is already set:

- `impl/05_lim_atomic.c` (`HEAD` `74e4801`): locks `g_gblcnt_mutex`, executes `atomic_store_explicit(&g_slots[tid].cm, 0, memory_order_relaxed); g_slots[tid].active = true;`, and unlocks. Any non-zero `(c, cmax)` packed in `g_slots[tid].cm` is discarded instead of being folded via `globalize_count_locked(tid)` (or rejected).
- `impl/04_lim_simple.c`: locks `g_gblcnt_mutex` and unconditionally stores `0` to `g_slots[tid].counter` and `g_slots[tid].countermax` without checking `g_slots[tid].active`.
- `impl/06_lim_sig.c`: sets `tl_tid = tid`, locks `g_gblcnt_mutex`, and unconditionally zeroes `theft`, `counting`, `counter`, `countermax` and overwrites `pthread_id` without checking `g_slots[tid].active`.
- `impl/08_lim_membarrier.c`: sets `tl_tid = tid`, locks `g_gblcnt_mutex`, and unconditionally zeroes `theft`, `counting`, `counter`, `countermax` without checking `g_slots[tid].active`.
- `impl/03_stat_end.c`: locks `g_final_mutex`, unconditionally stores `0` to `g_slots[tid].value`, and sets `g_slot_ptrs[tid] = &g_slots[tid].value` without checking `g_slot_ptrs[tid] != NULL` or folding the prior value into `g_finalcount`.

By contrast, `counter_thread_unregister(int tid)` in all five files explicitly checks `if (g_slots[tid].active)` (or `if (g_slot_ptrs[tid] != NULL)`) under the same mutex before calling `globalize_count_locked(tid)` / folding into `g_finalcount`. Once `counter_thread_register(tid)` wipes `countermax` to `0`, the invariant `sum(countermax) == g_globalreserve` (documented in `impl/04_lim_simple.c`) is permanently broken: `globalize_count_locked` and `flush_local_count_locked` only subtract the slot's current `countermax` (`0`), leaving the lost reservation stuck in `g_globalreserve` forever.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test files**: `repro/test_bugMC-4_dup_register.c`, `repro/test_bugMC-4_dup_register.sh`
- **Method**: Level 0 (`Public API`) — calls only the public functions in `common/counter.h`; **no source modifications**.
- **Command**:
```bash
timeout -k 10s 2m repro/test_bugMC-4_dup_register.sh < /dev/null
```
- **Decisive verbatim output** (full log in `confirmation/MC-4/repro.log`):
```text
=== MC-4 Level 0 Reproduction (CC=cc) ===
Repo HEAD: 74e4801

--- Affected implementations (expect exit 1 = BUG_TRIGGERED) ---
[05_lim_atomic] Case 1 (MC exact trace, limit=3, batch=2): before=1 after_dup=1 probe_ok=1/2 final_read=2/3 -> BUG_TRIGGERED (reserve leaked)
[05_lim_atomic] Case 2 (cross-thread dup register, limit=100): before=11 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[05_lim_atomic] Case 3 (same-thread dup register, limit=100): before=11 after_dup=0 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[05_lim_atomic] Control (paired unreg->rereg, limit=100): after_rereg=11 ok_more=89 final_read=100/100 -> CONTROL_PASS
  -> exit_code=1
[03_stat_end] Case 2 (cross-thread dup register, limit=0): before=11 after_unreg=0 (lost=11) max_reachable=0/0 -> BUG_TRIGGERED
[03_stat_end] Case 3 (same-thread dup register, limit=0): before=11 after_dup=0 after_unreg=0 (lost=11) max_reachable=0/0 -> BUG_TRIGGERED
[03_stat_end] Control (paired unreg->rereg, limit=0): after_rereg=11 ok_more=0 final_read=11/0 -> CONTROL_PASS
  -> exit_code=1
[04_lim_simple] Case 1 (MC exact trace, limit=3, batch=2): before=1 after_dup=1 probe_ok=1/2 final_read=2/3 -> BUG_TRIGGERED (reserve leaked)
[04_lim_simple] Case 2 (cross-thread dup register, limit=100): before=11 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[04_lim_simple] Case 3 (same-thread dup register, limit=100): before=11 after_dup=0 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[04_lim_simple] Control (paired unreg->rereg, limit=100): after_rereg=11 ok_more=89 final_read=100/100 -> CONTROL_PASS
  -> exit_code=1
[06_lim_sig] Case 1 (MC exact trace, limit=3, batch=2): before=1 after_dup=1 probe_ok=1/2 final_read=2/3 -> BUG_TRIGGERED (reserve leaked)
[06_lim_sig] Case 2 (cross-thread dup register, limit=100): before=11 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[06_lim_sig] Case 3 (same-thread dup register, limit=100): before=11 after_dup=0 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[06_lim_sig] Control (paired unreg->rereg, limit=100): after_rereg=11 ok_more=89 final_read=100/100 -> CONTROL_PASS
  -> exit_code=1
[08_lim_membarrier] Case 1 (MC exact trace, limit=3, batch=2): before=1 after_dup=1 probe_ok=1/2 final_read=2/3 -> BUG_TRIGGERED (reserve leaked)
[08_lim_membarrier] Case 2 (cross-thread dup register, limit=100): before=11 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[08_lim_membarrier] Case 3 (same-thread dup register, limit=100): before=11 after_dup=0 after_unreg=0 (lost=11) max_reachable=51/100 -> BUG_TRIGGERED
[08_lim_membarrier] Control (paired unreg->rereg, limit=100): after_rereg=11 ok_more=89 final_read=100/100 -> CONTROL_PASS
  -> exit_code=1
```
- **Observed vs. expected**:
  - Case 1 (`limit=3, batch=2`): observed `probe_ok=1/2`, `final_read=2/3`; expected `probe_ok=2/2`, `final_read=3/3`.
  - Cases 2 & 3 (`limit=100, batch=64`): observed `after_unreg=0 (lost=11)` across all five implementations and `max_reachable=51/100` across all four limit counters; expected `after_unreg=11 (lost=0)` and `max_reachable=100/100`.
- **Controls** (reported separately from the batch table above):
  - Paired `counter_thread_unregister(0)` before re-registering `tid=0` passes (`after_rereg=11`, `final_read=100/100`) on all five affected implementations.
  - Non-affected implementations (`01_atomic`, `02_stat_perthread`, `07_striped`) preserve all `11` counts (`lost=0`) in both Cases 2 and 3.
- **Repeatability**: 5 consecutive executions of `test_bugMC-4_dup_register.sh` triggered `5/5` affected implementations on every run (`5/5` trials).

### Suggested fix

Under the already-held global mutex inside `counter_thread_register(int tid)` in all five affected files (`03_stat_end.c`, `04_lim_simple.c`, `05_lim_atomic.c`, `06_lim_sig.c`, `08_lim_membarrier.c`):

1. Validate `tid >= 0 && tid < MAX_THREADS` before indexing `g_slots[tid]`.
2. Check whether the slot is already active (`g_slots[tid].active` / `g_slot_ptrs[tid] != NULL`):
   - **Same-thread re-registration (`tl_tid == tid`)**: return early without zeroing the slot (making same-thread `counter_thread_register(tid)` idempotent, matching `counter_thread_unregister(tid)` and `02_stat_perthread.c`).
   - **Cross-thread duplicate `tid` (`g_slots[tid].active && tl_tid != tid`)**: fail fast (e.g., abort/assert or change the API to return `bool`/`int` error) rather than silently clobbering another active thread's live slot and leaking `g_globalreserve`. Note that in `06_lim_sig.c` and `08_lim_membarrier.c`, `tl_tid = tid` is currently assigned before locking `g_gblcnt_mutex`; check `tl_tid == tid` (or compare `pthread_equal(g_slots[tid].pthread_id, pthread_self())`) before overwriting `tl_tid`.

*Not tested* (read-only shared worktree; no source changes applied).

## Bug 4: Cross-Thread `counter_thread_unregister(other_tid)` Detaches Live Owner's Slot, Leaving Orphaned Counts and Leaked Reserve in Inactive Slot

**Conditions** · Affects slot-based counters and requires callers to violate documented thread-ownership or re-initialization lifecycle rules

**Location**: `impl/05_lim_atomic.c:134-142`

### Impact

When any thread invokes `counter_thread_unregister(tid)` with a `tid` owned by another live thread — or when `counter_global_init()` resets slot activity while a thread retains a stale thread-local `tl_tid` — subsequent `counter_add()` or `counter_sub()` calls by the owning thread silently corrupt counter accounting across all five slot-based implementations (`impl/03_stat_end.c`, `impl/04_lim_simple.c`, `impl/05_lim_atomic.c`, `impl/06_lim_sig.c`, and `impl/08_lim_membarrier.c`):

- **Permanent count loss (`counter_read()`)**: Updates placed into the deactivated slot are skipped by `counter_read()`, causing `counter_read()` to return an understated value (e.g., `0` after a successful `counter_add(1)`). The owner's later `counter_thread_unregister(tid)` also skips the slot because `active == false` (`g_slot_ptrs[tid] == NULL`), so the lost count never recovers.
- **Permanent global reserve leak and false rejections (`04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, `08_lim_membarrier`)**: Calling `balance_count_locked(tid)` on an inactive slot adds `new_max` to `g_globalreserve` while `flush_local_count_locked()` skips inactive slots. For exact-limit implementations (`05_lim_atomic`, `06_lim_sig`, `08_lim_membarrier`, where `exact_limit = true`), unrelated validly registered threads are permanently rejected (`counter_add(1)` returns `false`) well below `limit` (e.g., only `6` of `9` remaining units can be added for `limit = 10, batch = 8`). Even re-registering slot `0` via a fresh thread does not recover the leaked reserve because `counter_thread_register(0)` zeroes the slot without subtracting the stale `countermax` from `g_globalreserve`.
- **No crash or error signal**: On `impl/05_lim_atomic.c`, the entire failure executes with zero undefined behavior and zero ThreadSanitizer data-race warnings; the corruption is completely silent until a caller checks `counter_read()` or hits premature limit rejection.

Note: `common/counter.h:6-11,45-46` documents that each worker thread should unregister its own slot (`注销当前线程的槽位 tid`), so cross-thread unregistration and post-reinit operations without re-registration violate caller-side lifecycle comments; however, the public C API accepts an arbitrary `int tid`, performs no ownership check despite maintaining `tl_tid`, and violates its own mutex-protected `sum(countermax) == g_globalreserve` invariant under `g_gblcnt_mutex`.

### Trigger scenario

Configuration: Any of `impl/03_stat_end.c`, `impl/04_lim_simple.c`, `impl/05_lim_atomic.c`, `impl/06_lim_sig.c`, or `impl/08_lim_membarrier.c` compiled cleanly against `common/counter.h`, initialized with `counter_global_init(10, 8)`.

1. Thread `t1` calls `counter_thread_register(0)` → `g_slots[0].active = true` (`g_slot_ptrs[0] = &g_slots[0].value` in `03_stat_end.c`) and `t1`'s `tl_tid = 0`.
2. Thread `t2` (which does not own slot `0`, `tl_tid == -1`) calls `counter_thread_unregister(0)` — either concurrently while `t1` is entering the slow path of `counter_add(1)` or immediately before `t1` calls `counter_add(1)`. `g_slots[0].active` becomes `false` (`g_slot_ptrs[0] = NULL`), while `t1`'s `tl_tid` remains `0`.
3. Thread `t1` executes `counter_add(1)` (returns `true`):
   - In `04/05/06/08`: the slow path acquires `g_gblcnt_mutex`, increments `g_globalcount` to `1`, and calls `balance_count_locked(0)` on inactive slot `0`, setting `g_globalreserve = 4`, `g_globalcount = 0`, `g_slots[0].counter = 1`, and `g_slots[0].countermax = 4` while `g_slots[0].active == false`.
   - In `03_stat_end`: `counter_add(1)` stores `1` into `g_slots[0].value` while `g_slot_ptrs[0] == NULL`.
4. Any caller calls `counter_read()` → observes `0` instead of `1`.
5. Thread `t1` calls `counter_thread_unregister(0)` and exits → `if (g_slots[0].active)` (`if (g_slot_ptrs[0] != NULL)`) is false, so slot `0` is skipped and `counter_read()` still returns `0`.
6. Thread `t3` registers `tid = 1` and attempts `10` calls to `counter_add(1)` → on `04/05/06/08`, only `6` succeed before `g_globalcountmax - g_globalcount - g_globalreserve = 10 - 6 - 4 = 0`, `flush_local_count_locked()` skips inactive slot `0`, and `counter_add(1)` returns `false` with `counter_read() == 6 < 10`.
7. Thread `t4` registers `tid = 0` and attempts `10` calls to `counter_add(1)` → `0` succeed on `04/05/06/08` because `g_globalreserve == 4` remains permanently leaked.

The symmetric slow path in `counter_sub(1)` (after seeding the counter to `5`) exhibits the same defect (`counter_read() == 3` vs expected `4` on `04/05/06/08`, and `5` vs `4` on `03_stat_end`, leaking `g_globalreserve = 3`), as does re-initializing with `counter_global_init(10, 8)` while `t1` retains `tl_tid == 0`.

### Root cause

All line numbers below refer to clean HEAD (`74e4801`):

1. **Missing ownership validation in `counter_thread_unregister(int tid)`**:
   - `impl/05_lim_atomic.c:134-142`, `impl/04_lim_simple.c:106-114`, `impl/06_lim_sig.c:215-223`, `impl/08_lim_membarrier.c:220-228`, and `impl/03_stat_end.c:66-75` all deactivate `g_slots[tid]` (or `g_slot_ptrs[tid]`) using the caller-supplied `tid` parameter without verifying `tid == tl_tid` (or bounds `0 <= tid < MAX_THREADS`), and then clear only the *caller's* `tl_tid = -1`. Consequently, a non-owning thread detaches the live owner's slot while leaving the owner's `tl_tid` pointing at `tid`. (In contrast, upstream `perfbook` derives the slot index from `smp_thread_id()`, and `impl/02_stat_perthread.c:65-68` ignores the `tid` parameter.)
2. **Unchecked `balance_count_locked(tid)` on inactive slots under `g_gblcnt_mutex`**:
   - In `impl/05_lim_atomic.c:166-179,200-213`, `impl/04_lim_simple.c:129-160`, `impl/06_lim_sig.c:264-311`, and `impl/08_lim_membarrier.c:248-293`, the `counter_add` and `counter_sub` slow paths already hold `g_gblcnt_mutex` yet invoke `balance_count_locked(tid)` without checking `g_slots[tid].active`. `balance_count_locked(tid)` adds `new_max` to `g_globalreserve`, deducts `move` from `g_globalcount`, and writes `(move, new_max)` into the inactive slot, breaking the documented mutex-protected invariant `sum(countermax) == g_globalreserve` over active slots (`impl/04_lim_simple.c:23-28`).
   - Because `counter_read()` (`05_lim_atomic.c:219-225`, etc.), `flush_local_count_locked()` (`05_lim_atomic.c:63-66`, etc.), and `counter_thread_unregister()` (`05_lim_atomic.c:136`) all skip slots with `!g_slots[i].active`, any count and reserve placed into an inactive slot are permanently orphaned and leaked.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 25/25 |
| Public API | 25/25 |
| Public API | 25/25 |

*(The three Level-0 `Public API` batches above correspond to 5 trials on each of the 5 affected implementations for `Case1a(cross-unreg+add)`, `Case1b(cross-unreg+sub)`, and `Case2(post-reinit stale tl_tid)`, respectively.)*

- **Test files**: `repro/test_bugMC-5_cross_unreg.c`, `repro/test_bugMC-5_cross_unreg.sh`
- **Source modifications**: None (compiled directly against unmodified `impl/*.c` and `common/*.h` without `-DTLA_TRACE`).
- **Exact command**:
  ```bash
  timeout -k 10s 2m repro/test_bugMC-5_cross_unreg.sh < /dev/null | tee confirmation/MC-5/repro.log
  ```
- **Decisive verbatim output**:
  ```text
  [03_stat_end] Case1a(cross-unreg+add, limit=10, batch=8): t1_add_ok=1 read_before_t1_unreg=0 read_after_t1_unreg=0 (expected=1) | t3_ok=10/9 read_after_t3=10 | t4_reuse0_ok=10 read_after_t4=20 logical_total=21 -> BUG_TRIGGERED
  [03_stat_end] Case1b(cross-unreg+sub, seed=5, limit=10): t1_sub_ok=1 read_after_sub=5 read_after_unreg=5 (expected=4) | t3_ok=10/6 read_after_t3=15 -> BUG_TRIGGERED
  [03_stat_end] Case2(post-reinit stale tl_tid): t1_add_ok=1 read_after_add=0 (expected=1) | t3_ok=10/9 read_after_t3=10 -> BUG_TRIGGERED
  [03_stat_end] SUMMARY: Case1a(cross-unreg+add)=5/5 Case1b(cross-unreg+sub)=5/5 Case2(post-reinit)=5/5 Control=PASS
  [04_lim_simple] Case1a(cross-unreg+add, limit=10, batch=8): t1_add_ok=1 read_before_t1_unreg=0 read_after_t1_unreg=0 (expected=1) | t3_ok=6/9 read_after_t3=6 | t4_reuse0_ok=0 read_after_t4=6 logical_total=7 -> BUG_TRIGGERED
  [04_lim_simple] Case1b(cross-unreg+sub, seed=5, limit=10): t1_sub_ok=1 read_after_sub=3 read_after_unreg=3 (expected=4) | t3_ok=4/6 read_after_t3=7 -> BUG_TRIGGERED
  [04_lim_simple] SUMMARY: Case1a(cross-unreg+add)=5/5 Case1b(cross-unreg+sub)=5/5 Case2(post-reinit)=5/5 Control=PASS
  [05_lim_atomic] Case1a(cross-unreg+add, limit=10, batch=8): t1_add_ok=1 read_before_t1_unreg=0 read_after_t1_unreg=0 (expected=1) | t3_ok=6/9 read_after_t3=6 | t4_reuse0_ok=0 read_after_t4=6 logical_total=7 -> BUG_TRIGGERED
  [05_lim_atomic] Case1b(cross-unreg+sub, seed=5, limit=10): t1_sub_ok=1 read_after_sub=3 read_after_unreg=3 (expected=4) | t3_ok=4/6 read_after_t3=7 -> BUG_TRIGGERED
  [05_lim_atomic] SUMMARY: Case1a(cross-unreg+add)=5/5 Case1b(cross-unreg+sub)=5/5 Case2(post-reinit)=5/5 Control=PASS
  [06_lim_sig] Case1a(cross-unreg+add, limit=10, batch=8): t1_add_ok=1 read_before_t1_unreg=0 read_after_t1_unreg=0 (expected=1) | t3_ok=6/9 read_after_t3=6 | t4_reuse0_ok=0 read_after_t4=6 logical_total=7 -> BUG_TRIGGERED
  [06_lim_sig] SUMMARY: Case1a(cross-unreg+add)=5/5 Case1b(cross-unreg+sub)=5/5 Case2(post-reinit)=5/5 Control=PASS
  [08_lim_membarrier] Case1a(cross-unreg+add, limit=10, batch=8): t1_add_ok=1 read_before_t1_unreg=0 read_after_t1_unreg=0 (expected=1) | t3_ok=6/9 read_after_t3=6 | t4_reuse0_ok=0 read_after_t4=6 logical_total=7 -> BUG_TRIGGERED
  [08_lim_membarrier] SUMMARY: Case1a(cross-unreg+add)=5/5 Case1b(cross-unreg+sub)=5/5 Case2(post-reinit)=5/5 Control=PASS
  [05_lim_atomic TSan] exit_code=1 (1 = bug triggered with 0 TSan warnings)
  === Overall: 5/5 affected implementations triggered MC-5 ===
  ```
- **Observed vs expected**: Expected after `t1`'s `counter_add(1)` is `counter_read() == 1` and `t3_ok == 9` (reaching `limit = 10` on `exact_limit` counters). Observed is `counter_read() == 0` (even after `t1` calls `counter_thread_unregister(0)`) and `t3_ok == 6` (`t4_reuse0_ok == 0`, final `counter_read() == 6`, `logical_total == 7 < 10`).
- **Controls**:
  - Well-behaved self-unregister (`Control(self-unreg)`) passed on all 5 affected implementations (`r1=1, t3_ok=9, r2=10` on `04/05/06/08`; `r1=1, t3_ok=10, r2=11` on `03_stat_end`).
  - `impl/02_stat_perthread.c` (which ignores `tid` in `counter_thread_unregister`) was unaffected by cross-thread unregister (`Case1a=0/5`, `Case1b=0/5`, `read_before_t1_unreg=1`, `read_after_t1_unreg=1`).
  - ThreadSanitizer run on `05_lim_atomic` triggered all cases (`exit_code=1`) with zero data-race warnings.

### Suggested fix

1. **Enforce ownership in `counter_thread_unregister(int tid)`** across `impl/{03_stat_end,04_lim_simple,05_lim_atomic,06_lim_sig,08_lim_membarrier}.c` (zero fast-path cost):
   - Return early (or fail fast with an assertion/error) if `tl_tid < 0 || tl_tid >= MAX_THREADS || tid != tl_tid`, so a thread can only deactivate its own registered slot and never detaches a live owner's slot.
2. **Guard `balance_count_locked(tid)` with `g_slots[tid].active` under `g_gblcnt_mutex`** in `impl/{04_lim_simple,05_lim_atomic,06_lim_sig,08_lim_membarrier}.c` (zero fast-path cost):
   - In the `counter_add` and `counter_sub` slow paths, only call `balance_count_locked(tid)` when `g_slots[tid].active` is `true` (otherwise leave the update in `g_globalcount` without allocating local reserve to an inactive slot).
3. **Reset `tl_tid = -1` in `counter_global_init()`** (for the calling thread) and consider guarding `counter_thread_register(tid)` when overwriting a slot so stale state cannot silently orphan reserve.

*Not tested* (read-only source worktree; fix was not applied).

## Bug 5: Un-restored Process-Wide `SIGUSR1` Handler and Non-Atomic `tl_tid` Read in Signal Handler (`06_lim_sig.c`)

**Conditions** · Non-atomic thread-state access is undefined behavior and can invoke unsafe lazy thread-local allocation in shared libraries

**Location**: `impl/06_lim_sig.c:59,68,175-180,197,204,222`

### Impact

在 POSIX 平台（Linux / macOS）上链接 `impl/06_lim_sig.c` 的进程调用标准生命周期接口 `counter_global_init()` 与 `counter_global_destroy()` 后，**进程级 `SIGUSR1` 信号处理配置被永久覆写且永不恢复**：

- **已观测到的实时危害（确定性复现）**：
  - 若宿主进程事先注册了自定义 `SIGUSR1` 处理器（例如配置重载、诊断转储或测试信号同步），在 `counter_global_destroy()` 返回后，原有处理器不会被恢复，后续发往该进程的 `SIGUSR1` 会被 `flush_local_count_sig` 静默吞掉，原有处理器永远不再被触发；
  - 若进程依赖默认 `SIG_DFL` 行为（收到 `SIGUSR1` 终止进程），在 `counter_global_destroy()` 返回后，`SIGUSR1` 同样被永久静默吞掉而不再终止进程；
  - 在计数器活跃期间（`init` 与 `destroy` 之间），非计数器的 `SIGUSR1` 也不会链式转发给先前处理器。
- **附带条件性危害与标准未定义行为**：
  - `counter_global_init()` 未检查 `sigaction(SIGUSR1, &sa, NULL)` 返回值；在受限沙箱/seccomp 等导致 `sigaction` 失败的环境中不会报错，后续慢路径 `pthread_kill(..., SIGUSR1)` 将触发 `SIG_DFL` 直接杀死进程或因 `SIG_IGN` 永久死锁；
  - `tl_tid` 声明为普通非原子 `static OS_TLS int` 并在异步信号处理器 `flush_local_count_sig` 中直接读取，违反 C11 §7.14.1.1p5（在异步信号处理器中访问既非 lock-free `_Atomic` 也非 `volatile sig_atomic_t` 的线程存储期对象属于未定义行为）；在 `-fPIC` 动态库构建下，该读取还会生成 `__tls_get_addr` 调用，若未注册线程收到被接管的 `SIGUSR1`，可能在信号上下文中触发非异步信号安全的惰性 TLS 分配。

### Trigger scenario

前置条件：POSIX 平台（`OS_HAS_POSIX_SIGNALS == 1`，Linux 或 macOS）编译并链接 `impl/06_lim_sig.c`。

1. 宿主进程通过 `sigaction(SIGUSR1, &app_sa, NULL)` 安装自定义 `SIGUSR1` 处理器 `app_sigusr1_handler`（或保持默认 `SIG_DFL`）。
2. 调用方按 `common/counter.h:6-10` 契约执行完整生命周期：
   - 调用 `counter_global_init(64, 16)`；
   - 启动工作线程执行 `counter_thread_register(tid)`、`counter_add(1)`、`counter_thread_unregister(tid)` 并 `join`；
   - 调用 `counter_global_destroy()`。
3. 在 `counter_global_destroy()` 返回后，向进程发送 `SIGUSR1`（如 `raise(SIGUSR1)` 或 `kill(getpid(), SIGUSR1)`）。
4. 原有 `app_sigusr1_handler` 不再执行（或 `SIG_DFL` 不再终止进程），`SIGUSR1` 被残留的 `flush_local_count_sig` 静默吞掉。

### Root cause

在 `impl/06_lim_sig.c`（未插桩 `HEAD` `74e4801` 行号；插桩工作树对应行号分别为 `:63`, `:75`, `:331-336`, `:353`, `:367`, `:459`）中存在三处耦合缺陷：

1. **未保存旧处理器且未检查 `sigaction` 返回值（`impl/06_lim_sig.c:175-180`）**：
   `counter_global_init()` 直接执行 `sigaction(SIGUSR1, &sa, NULL)`，将 `oldact` 设为 `NULL` 丢弃了进程原有的 `SIGUSR1` 配置，也未检查返回值。
2. **销毁函数为空实现，从未恢复信号配置（`impl/06_lim_sig.c:197`）**：
   `void counter_global_destroy(void) {}` 为空操作，导致 `flush_local_count_sig` 在销毁后仍永久驻留为进程级 `SIGUSR1` 处理器。
3. **异步信号处理器读取非原子 `tl_tid`（`impl/06_lim_sig.c:59, 68, 204, 222`）**：
   `tl_tid` 定义为 `static OS_TLS int tl_tid = -1;`（`OS_TLS` 为 `_Thread_local`），在 `counter_thread_register`（`:204`）和 `counter_thread_unregister`（`:222`，且缺少 `atomic_signal_fence`）中以普通非原子写更新，却在异步信号处理器 `flush_local_count_sig`（`:68`）中直接读取，违反 C11 §7.14.1.1p5 对异步信号安全访问的要求。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **复现测试文件**：`repro/test_bugCR-D-3_sigusr1_clobber.c`
- **源码改动**：无（纯 Level 0 Public API，直接编译只读 `shared-worktree` 原始源码，未启用 `-DTLA_TRACE`）。
- **编译与执行命令**：
  ```bash
  WORKDIR=confirmation/CR-D-3
  SRC=confirmation/shared-worktree
  REPRO=repro/test_bugCR-D-3_sigusr1_clobber.c

  gcc -std=c11 -O3 -Wall -Wextra -Wpedantic -pthread -I"$SRC/common" "$SRC/impl/06_lim_sig.c" "$REPRO" -o "$WORKDIR/test_bugCR-D-3_06_lim_sig" -pthread -lm
  timeout -k 5s 30s "$WORKDIR/test_bugCR-D-3_06_lim_sig" 5 < /dev/null
  ```
- **关键实测输出（受影响实现 `06_lim_sig`）**：
  ```text
  --- Affected: 06_lim_sig ---
  === CR-D-3 Repro (impl=06_lim_sig, trials=5) ===
  [trial 1][custom-handler] count=64 handler_restored=NO app_handler_hits_before=1 app_handler_hits_after=1 (expected=3) => BUG_TRIGGERED
  [trial 1][SIG_DFL]        killed_by_SIGUSR1=NO child_exit_code=42 (expected=killed_by_SIGUSR1) => BUG_TRIGGERED
  ...
  [trial 5][custom-handler] count=64 handler_restored=NO app_handler_hits_before=1 app_handler_hits_after=1 (expected=3) => BUG_TRIGGERED
  [trial 5][SIG_DFL]        killed_by_SIGUSR1=NO child_exit_code=42 (expected=killed_by_SIGUSR1) => BUG_TRIGGERED
  SUMMARY impl=06_lim_sig custom_handler_clobbered=5/5 sig_dfl_clobbered=5/5
  EXIT_CODE=1
  ```
- **对比预期行为**：调用 `counter_global_destroy()` 后，`sigaction(SIGUSR1, NULL, &after_sa)` 应恢复为 `app_sigusr1_handler`，后续两次 `SIGUSR1`（`raise` + `kill`）应使 `app_handler_hits_after` 从 `1` 增至 `3`；在 `SIG_DFL` 子进程中，`raise(SIGUSR1)` 应按默认行为以 `SIGUSR1` 终止子进程，而非返回退出码 `42`。
- **阴性对照（`impl/05_lim_atomic.c`）**：使用完全相同的复现程序编译链接 `impl/05_lim_atomic.c` 执行 5 轮，全部通过：
  ```text
  --- Control: 05_lim_atomic ---
  === CR-D-3 Repro (impl=05_lim_atomic, trials=5) ===
  [trial 1][custom-handler] count=64 handler_restored=YES app_handler_hits_before=1 app_handler_hits_after=3 (expected=3) => OK
  [trial 1][SIG_DFL]        killed_by_SIGUSR1=YES child_exit_code=-1 (expected=killed_by_SIGUSR1) => OK
  ...
  SUMMARY impl=05_lim_atomic custom_handler_clobbered=0/5 sig_dfl_clobbered=0/5
  EXIT_CODE=0
  ```

### Suggested fix

在 `impl/06_lim_sig.c` 中进行以下最小修复（说明：由于当前为只读共享工作树，该补丁尚未直接在源码树内应用测试）：

1. **保存与恢复 `SIGUSR1` 配置并检查 `sigaction` 返回值**：
   - 增加模块静态状态 `static struct sigaction g_prev_sigusr1;` 与 `static bool g_sigusr1_installed = false;`（在 `g_gblcnt_mutex` 保护下管理，避免连续多次 `counter_global_init()` 覆写已保存的 `g_prev_sigusr1`）。
   - 在 `counter_global_init()` 中，仅当 `!g_sigusr1_installed` 时调用 `sigaction(SIGUSR1, &sa, &g_prev_sigusr1)`，检查返回值（失败时显式报错/中止，例如 `perror("sigaction"); abort();`，或扩展返回状态码），成功后置 `g_sigusr1_installed = true`。
   - 在 `counter_global_destroy()` 中，加锁检查 `if (g_sigusr1_installed)`，调用 `sigaction(SIGUSR1, &g_prev_sigusr1, NULL)` 恢复原处理器并置 `g_sigusr1_installed = false`。
2. **修复 `tl_tid` 异步信号安全访问**：
   - 将 `tl_tid` 改为 `static OS_TLS _Atomic int tl_tid = -1;`（满足 `ATOMIC_INT_LOCK_FREE == 2` 时为 C11 §7.14.1.1p5 允许的 lock-free atomic，或使用 `volatile sig_atomic_t`），在 `counter_thread_register`（`:204`）和 `counter_thread_unregister`（`:222`）中使用 `atomic_store_explicit(&tl_tid, ..., memory_order_relaxed)` 配合 `atomic_signal_fence(memory_order_seq_cst)`，在 `flush_local_count_sig`（`:68`）中使用 `atomic_load_explicit(&tl_tid, memory_order_relaxed)`。

## Bug 6: Signed 32-Bit Spin Counter Overflow in `flush_local_count_locked` (`08_lim_membarrier.c`, `06_lim_sig.c`)

**Conditions** · Requires roughly 25 minutes of native single-thread stalling; reproduction compressed yield latency while running all iterations

正在运行 `test_bugCR-D-4_spin_overflow.sh`（并行执行 `08_lim_membarrier` 与 `06_lim_sig` 的 `-O3` 及 UBSan 复现用例），等待后台任务完成后整理最终证据与结论。
**Location**: `impl/08_lim_membarrier.c:198-205`, `impl/06_lim_sig.c:225-300` (`HEAD` `74e4801`: `impl/08_lim_membarrier.c:145-152`, `impl/06_lim_sig.c:115-144`)

### Impact

When a slow-path `counter_add()` or `counter_sub()` caller enters `flush_local_count_locked()` while another active worker holding local reservation (`countermax > 0`) stalls past `INT_MAX` (`2,147,483,647`) wait iterations:

- **Sanitizer / trapping builds (`-fsanitize=undefined -fno-sanitize-recover=all`)**: The process immediately aborts with C11 signed integer overflow undefined behavior at `2147483647 + 1` in both `08_lim_membarrier.c` and `06_lim_sig.c`, terminating all callers without recovery.
- **Production `-O3` builds (`Makefile` default `-std=c11 -O3`)**: Under GCC 9.2.1 two's-complement wraparound, the signed 32-bit counter (`spins` in `08_lim_membarrier.c`, `rounds` in `06_lim_sig.c`) wraps from `INT_MAX` (`2,147,483,647`) to `INT_MIN` (`-2,147,483,648 < 256`). This **completely disables `os_thread_yield()` (`sched_yield()`) backoff for `2,147,483,904` (`2^31 + 255`) consecutive iterations** while holding `g_gblcnt_mutex`, reverting the flusher to tight `os_cpu_relax()` (`pause`) busy-spinning (~148 s observed on Xeon Platinum 8163 for `08_lim_membarrier.c`), starving co-scheduled threads on the same CPU, and in `06_lim_sig.c` continuing to emit `pthread_kill(..., SIGUSR1)` resends without yielding between rounds. Every subsequent `2^32` iterations repeats the overflow and backoff blackout.
- **Conditional optimizing-compiler hazard**: Because C11 §6.5/5 makes signed overflow undefined behavior, optimizing compilers using strict-overflow assumptions are permitted to assume a monotonically incremented `int` starting at `0` never becomes `< 256` again or to miscompile the wait loop.

### Trigger scenario

#### Path A — `impl/06_lim_sig.c` (`rounds` overflow)
1. Initialize the limit counter with `counter_global_init(100, 64)`.
2. Thread 1 calls `counter_thread_register(1)` and `counter_add(1)`, obtaining a non-zero local reservation (`countermax > 0`).
3. Thread 1 masks `SIGUSR1` via `pthread_sigmask(SIG_BLOCK, &set, NULL)` (or is paused per-thread in a debugger / otherwise blocked from delivering `SIGUSR1`) for the duration of `INT_MAX` wait rounds.
4. Thread 0 calls `counter_thread_register(0)` and `counter_add(100)`, exhausting unreserved global headroom and entering `flush_local_count_locked(0)`.
5. `flush_local_count_locked(0)` sets `g_slots[1].theft = THEFT_REQ`, sends `SIGUSR1`, and loops `while (pending > 0)` executing `rounds++`. After `2,147,483,392` (`INT_MAX - 255`) calls to `os_thread_yield()`, `rounds` reaches `INT_MAX` and the next `rounds++` overflows signed 32-bit `int`.

#### Path B — `impl/08_lim_membarrier.c` (`spins` overflow)
1. Initialize the limit counter with `counter_global_init(100, 64)`.
2. Thread 1 calls `counter_thread_register(1)` and `counter_add(1)` (obtaining `countermax > 0`), then executes fast-path `counter_add(1)` / `counter_sub(1)`.
3. While Thread 1 is inside the fast-path critical window (`g_slots[1].counting == 1`), a single-thread stall occurs on Thread 1 (for example, an asynchronous signal handler such as `SIGUSR2`/`SIGPROF` blocking, or a per-thread debugger pause; note that process-wide `SIGSTOP` halts both threads and does not advance `spins`).
4. Thread 0 calls `counter_thread_register(0)` and `counter_add(100)`, entering `flush_local_count_locked(0)`, issuing `slowpath_asymmetric_barrier()`, and looping `while (atomic_load_explicit(&g_slots[1].counting, memory_order_acquire) != 0)` with `if (++spins < 256)`.
5. After `2,147,483,392` (`INT_MAX - 255`) calls to `os_thread_yield()`, `spins` reaches `INT_MAX` and `++spins` overflows signed 32-bit `int` to `INT_MIN` (`-2,147,483,648`), re-entering the `< 256` branch for `2^31 + 255` consecutive tight `os_cpu_relax()` iterations before `os_thread_yield()` resumes.

### Root cause

Both `flush_local_count_locked()` wait loops increment an unbounded signed 32-bit `int` counter and compare it with a signed `< 256` threshold to switch between `os_cpu_relax()` and `os_thread_yield()`:

- `impl/08_lim_membarrier.c:198-205` (`HEAD:145-152`):
  ```c
  int spins = 0;
  while (atomic_load_explicit(&g_slots[i].counting, memory_order_acquire) != 0) {
      if (++spins < 256) {
          os_cpu_relax();
      } else {
          os_thread_yield();
      }
  }
  ```
- `impl/06_lim_sig.c:225-299` (`HEAD:115-144`):
  ```c
  int rounds = 0;
  while (pending > 0) {
      rounds++;
      ...
          } else if (st == THEFT_REQ && (rounds % 2048 == 0)) {
              pthread_kill(g_slots[i].pthread_id, SIGUSR1);
          }
      ...
      if (pending > 0) {
          if (rounds < 256) {
              os_cpu_relax();
          } else {
              os_thread_yield();
          }
      }
  }
  ```

Neither counter saturates at `256` nor uses an unsigned/64-bit type. GCC 9.2.1 `-std=c11 -O3` compiles both checks into signed 32-bit instructions (`addl $1, %ebx; cmpl $255, %ebx; jg .L9` in `08_lim_membarrier.c`, and `addl $1, 12(%rsp); ... cmpl $255, 12(%rsp); jg .L14` in `06_lim_sig.c`). Once the counter increments past `INT_MAX`, signed overflow UB occurs and two's-complement wraparound makes the value negative (`INT_MIN`), failing the signed `> 255` jump to `sched_yield` for the next `2^31 + 255` iterations.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/2 |
| Controlled timing | 4/4 |

- **Test files**: `repro/test_bugCR-D-4_spin_overflow.sh`, `repro/test_bugCR-D-4_spin_overflow.c`
- **Source modifications**: None. Both `impl/08_lim_membarrier.c` and `impl/06_lim_sig.c` are compiled unmodified directly from the read-only checkout.
- **Timing control**: The harness uses public `counter_*` APIs plus standard POSIX thread/signal APIs (`SIGUSR2` pause for `08_lim_membarrier.c`; `pthread_sigmask(SIG_BLOCK, SIGUSR1)` for `06_lim_sig.c`), and interposes `sched_yield()` with a POSIX-compliant return-`0` counter so all `2,147,483,647` real loop iterations execute in seconds/minutes instead of ~25 minutes of Linux 4.19 `sched_yield()` syscall overhead (`695.9 ns/call` measured on this host).
- **Exact command**:
  ```bash
  timeout -k 10s 9m repro/test_bugCR-D-4_spin_overflow.sh < /dev/null 2>&1 | tee confirmation/CR-D-4/repro.log
  ```
- **Decisive verbatim output** (full log at `confirmation/CR-D-4/repro.log`):
  ```text
  --- [Level 0] Public API baseline (tests/test_invariants.c under UBSan) ---
  PASS 08_lim_membarrier  (os=linux arch=x86_64 ref=count_lim_sig.c (membarrier) limit=1 exact=1 cl=64)
  PASS 06_lim_sig         (os=linux arch=x86_64 ref=count_lim_sig.c    limit=1 exact=1 cl=64)

  === [1/4] 08_lim_membarrier (-O3 yield-dropout + resume) [exit=0] ===
  [08_lim_membarrier] Caught worker 1 with counting==1 on attempt 1 (yield_calls=295966)
  [08_lim_membarrier  25266 ms] yield_calls=2101768027 (+19933639 / 200ms)
  [08_lim_membarrier  26069 ms] OVERFLOW: sched_yield() FROZE at 2147483392 (expected INT_MAX-255=2147483392)
  [08_lim_membarrier  30282 ms] still in tight pause spin (yield_calls=2147483392, delta=0)
  [08_lim_membarrier 170691 ms] still in tight pause spin (yield_calls=2147483392, delta=0)
  [08_lim_membarrier 174492 ms] RESUMED sched_yield() after 148423 ms non-yielding tight spin: yield_calls=2167408675 (+19925283)
  [08_lim_membarrier] RESULT: saw_freeze=1 frozen_at=2147483392 expected=2147483392 saw_resume=1 freeze_duration_ms=148423

  === [2/4] 08_lim_membarrier (UBSan signed overflow trap) [exit=1] ===
  [08_lim_membarrier] Caught worker 1 with counting==1 on attempt 6 (yield_calls=301448)
  [08_lim_membarrier  25278 ms] yield_calls=2118906044 (+17753754 / 200ms)
  confirmation/shared-worktree/impl/08_lim_membarrier.c:200:16: runtime error: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'

  === [3/4] 06_lim_sig (-O3 yield-dropout + active SIGUSR1 resend) [exit=0] ===
  [06_lim_sig 270671 ms] yield_calls=2067262633 (+5027994/500ms) sigusr1_kills=1009406 (+2455/500ms)
  [06_lim_sig 279672 ms] OVERFLOW: sched_yield() FROZE at 2147483392 (expected INT_MAX-255=2147483392), sigusr1_kills=1051448 (+1698/500ms)
  [06_lim_sig 281173 ms] yield_calls FROZEN at 2147483392 (delta=0) while sigusr1_kills=1056497 (+1702/500ms — active tight spin without yielding!)
  [06_lim_sig 283173 ms] yield_calls FROZEN at 2147483392 (delta=0) while sigusr1_kills=1063203 (+1621/500ms — active tight spin without yielding!)
  [06_lim_sig] RESULT: saw_freeze=1 frozen_at=2147483392 expected=2147483392 kills_during_freeze=15116

  === [4/4] 06_lim_sig (UBSan signed overflow trap) [exit=1] ===
  [06_lim_sig 410729 ms] yield_calls=2133879638 (+3024382/500ms) sigusr1_kills=1041934 (+1477/500ms)
  confirmation/shared-worktree/impl/06_lim_sig.c:227:15: runtime error: signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'

  === FINAL CHECK ===
  REPRODUCED: CR-D-4 confirmed in both impl/08_lim_membarrier.c and impl/06_lim_sig.c (-O3 and UBSan).
  ```
- **Observed vs expected**: Expected behavior is that once the spin loop crosses 255 iterations, `os_thread_yield()` remains permanently active without signed integer overflow. Instead, UBSan aborts at `2147483647 + 1` in both implementations, and `-O3` freezes `sched_yield()` at exactly `2,147,483,392` (`INT_MAX - 255`) — entering a 148,423 ms non-yielding tight-spin phase in `08_lim_membarrier.c` and continuing `15,116` `pthread_kill(SIGUSR1)` calls with `0` `sched_yield()` calls in `06_lim_sig.c`.

### Suggested fix

Use saturating or unsigned 64-bit counters so neither loop can trigger signed overflow or revert to `< 256` tight spinning (not applied or tested in the read-only checkout):

- In `impl/08_lim_membarrier.c` (`flush_local_count_locked`):
  ```c
  unsigned int spins = 0;
  while (atomic_load_explicit(&g_slots[i].counting, memory_order_acquire) != 0) {
      if (spins < 256U) {
          ++spins;
          os_cpu_relax();
      } else {
          os_thread_yield();
      }
  }
  ```
- In `impl/06_lim_sig.c` (`flush_local_count_locked`):
  ```c
  uint64_t rounds = 0;
  while (pending > 0) {
      rounds++;
      ...
      } else if (st == THEFT_REQ && ((rounds & 2047ULL) == 0)) {
          pthread_kill(g_slots[i].pthread_id, SIGUSR1);
      }
      ...
      if (pending > 0) {
          if (rounds < 256ULL) {
              os_cpu_relax();
          } else {
              os_thread_yield();
          }
      }
  }
  ```

## Bug 7: Missing `tid` and `tl_tid` Bounds Checks Allow Out-of-Bounds `g_slots` Access Across Slot-Based Counters

**Conditions** · Requires callers to violate documented thread-ID range or thread-registration preconditions

**Location**: `impl/02_stat_perthread.c:56-96`, `impl/03_stat_end.c:57-90`, `impl/04_lim_simple.c:97-160`, `impl/05_lim_atomic.c:126-213`, `impl/06_lim_sig.c:203-311`, `impl/08_lim_membarrier.c:209-293`

### Impact

Calling `counter_thread_register(tid)` or `counter_thread_unregister(tid)` with `tid < 0` or `tid >= MAX_THREADS` (`128`), or calling `counter_add()`/`counter_sub()` on an unregistered or already-unregistered thread (`tl_tid == -1`), directly reads and writes out of bounds on the file-scope static array `g_slots[MAX_THREADS]` (and `g_slot_ptrs[MAX_THREADS]` in `03_stat_end.c`). All six slot-based counter implementations are affected; the corrupted state is permanent until re-initialization or process termination.

Observed harm in plain `-O3` builds (no sanitizers, matching `Makefile` `CFLAGS`):
- **Immediate `SIGSEGV` on `counter_read()` in `03_stat_end.c`**: A single unregistered `counter_add(1)` or post-unregister `counter_sub(1)` writes to `g_slots[-1]`, which lands inside the preceding `g_slot_ptrs` array (`g_slot_ptrs[124]`), causing the next `counter_read()` to dereference `0x1` or `0xffffffffffffffff` and crash (`exit=139`).
- **Silent `.bss` corruption and permanent count loss in `04_lim_simple.c`, `05_lim_atomic.c`, `06_lim_sig.c`, and `08_lim_membarrier.c`**: Calling `counter_sub(1)` after `counter_thread_unregister(0)` writes through `g_slots[-1]` (overlapping `g_gblcnt_mutex` in `.bss`) and moves `g_globalcount` into `g_slots[-1]` during `balance_count_locked(-1)`, causing subsequent `counter_read()` calls to return `0` instead of the 10 previously registered increments.
- **`SIGSEGV` on out-of-range `tid` across all six implementations**: Calling `counter_thread_register(1000000)` crashes immediately in `03_stat_end`, `04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, and `08_lim_membarrier` (`exit=139`), and in `02_stat_perthread` poisons `g_max_tid = 1000000` so the next `counter_read()` walks off `.bss` and crashes (`exit=139`). Calling `counter_thread_unregister(1000000)` also crashes with `SIGSEGV` in `03_stat_end`, `04_lim_simple`, `05_lim_atomic`, `06_lim_sig`, and `08_lim_membarrier`.
- **Under ASan/UBSan**: Even off-by-one `tid = MAX_THREADS` (`128`), `tid = -1`, and unregistered/post-unregister `counter_add`/`counter_sub` trigger immediate `runtime error: index -1|128 out of bounds` and `AddressSanitizer: global-buffer-overflow` (except `02_stat_perthread`'s `counter_thread_unregister`, which ignores `tid`).

### Trigger scenario

No special topology, concurrency, or fault injection is required. Any single-threaded caller linked against one of the six slot-based implementations triggers the defect via the public API in `common/counter.h`:

1. **Unregistered or post-unregister update (`tl_tid == -1`)**:
   1. Call `counter_global_init(1000, 64)`.
   2. Either call `counter_add(1)` directly without calling `counter_thread_register()`, **or** execute `counter_thread_register(0)`, `counter_add(10)`, `counter_thread_unregister(0)`, and then `counter_sub(1)`.
   3. Call `counter_read()`.
2. **Out-of-range `tid` on register (`tid < 0` or `tid >= MAX_THREADS`)**:
   1. Call `counter_global_init(1000, 64)`.
   2. Call `counter_thread_register(MAX_THREADS)` (or `-1`, or `1000000`).
   3. Call `counter_read()` (which additionally triggers the out-of-bounds scan in `02_stat_perthread.c`).
3. **Out-of-range `tid` on unregister (`tid < 0` or `tid >= MAX_THREADS`)**:
   1. Call `counter_global_init(1000, 64)`.
   2. Call `counter_thread_unregister(MAX_THREADS)` (or `1000000`).

### Root cause

In all six slot-based implementations, per-thread state lives in a fixed-size static array `g_slots[MAX_THREADS]` (`MAX_THREADS = 128`, `common/counter.h:17`), and each thread's slot index is stored in `static OS_TLS int tl_tid = -1;`, which is initialized to `-1` and reset to `-1` by `counter_thread_unregister()`. None of the public entry points validate `0 <= tid < MAX_THREADS` before indexing `g_slots[tid]` (or `g_slot_ptrs[tid]`):

- `impl/02_stat_perthread.c:56-96`: `counter_thread_register(tid)` stores `tl_tid = tid` and advances `g_max_tid` via CAS without clamping or checking `tid < MAX_THREADS`; `counter_read()` (:92-94) loops `for (int i = 0; i <= max_tid; i++)` over `g_slots[i]`. `counter_add()` (:75-77) and `counter_sub()` (:82-84) index `g_slots[tl_tid]` unconditionally. (`counter_thread_unregister` at :65-68 ignores `tid` and only sets `tl_tid = -1`.)
- `impl/03_stat_end.c` (`HEAD:57-90`; worktree `:61-234`): `counter_thread_register(tid)` writes `g_slots[tid].value` and `g_slot_ptrs[tid]`; `counter_thread_unregister(tid)` indexes `g_slot_ptrs[tid]`; `counter_add()` and `counter_sub()` index `g_slots[tl_tid].value`. Because `g_slot_ptrs` is placed immediately before `g_slots` in `.bss`, `g_slots[-1]` aliases `g_slot_ptrs[124]`.
- `impl/04_lim_simple.c` (`HEAD:97-160`; worktree `:101-406`): `counter_thread_register`, `counter_thread_unregister`, `counter_add`, and `counter_sub` (plus `globalize_count_locked` / `balance_count_locked`) index `g_slots[tid]` without bounds checks; `g_slots[-1]` aliases memory overlapping `g_gblcnt_mutex`.
- `impl/05_lim_atomic.c` (`HEAD:126-213`; worktree `:153-710`): `counter_thread_register`, `counter_thread_unregister`, `counter_add`, and `counter_sub` (plus `globalize_count_locked` / `balance_count_locked`) index `g_slots[tid].cm` and `g_slots[tid].active` without bounds checks.
- `impl/06_lim_sig.c` (`HEAD:203-311`; worktree `:359-887`): Only the asynchronous signal handler `flush_local_count_sig` (`HEAD:69`; worktree `:76`) checks `if (tid < 0 || tid >= MAX_THREADS) return;`. All public entry points (`counter_thread_register`, `counter_thread_unregister`, `counter_add`, `counter_sub`) directly dereference `&g_slots[tid]` without validation.
- `impl/08_lim_membarrier.c` (`HEAD:209-293`; worktree `:291-803`): All public entry points (`counter_thread_register`, `counter_thread_unregister`, `counter_add`, `counter_sub`) directly dereference `&g_slots[tid]` without validation.

By contrast, `impl/01_atomic.c` ignores `tid`, and `impl/07_striped.c:27-54` initializes `tl_stripe = 0` and masks `tid & (NUM_STRIPES - 1)`, preventing out-of-bounds access.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 29/30 |
| Public API | 11/12 |
| Public API | 13/24 |

The three measured batches on the six affected implementations (all at Level 0, pure public API, with zero source modifications, compiled without `-DTLA_TRACE`) are:
1. **ASan+UBSan (`29/30`)**: 5 invalid public-API modes × 6 implementations. Every mode triggers UBSan out-of-bounds indexing except `02_stat_perthread` `oob_unreg_high` (which ignores `tid`).
2. **ASan-only (`11/12`)**: 2 modes (`unregistered_add`, `oob_reg_high`) × 6 implementations. 11/12 fail with `AddressSanitizer: global-buffer-overflow` or `AddressSanitizer: SEGV` (`02_stat_perthread` `unregistered_add` hits un-redzoned `.bss` padding under ASan-only, returning `ok=1 read=0`, while UBSan catches it as `index -1 out of bounds`).
3. **Plain `-O3` (`13/24` crashes + `8/24` silent corruption/lost counts)**: 4 modes (`unregistered_add`, `post_unreg_sub`, `oob_reg_segv`, `oob_unreg_segv`) × 6 implementations compiled with exact `Makefile` flags (`-std=c11 -O3 -Wall -Wextra -Wpedantic -pthread`). 13/24 terminate with `SIGSEGV` (`exit=139`); in `04`/`05`/`06`/`08`, `post_unreg_sub` also silently drops the 10 valid counts (`read=0`).

- **Test files**: `repro/test_bugCR-D-8_bounds.c`, `repro/test_bugCR-D-8_bounds.sh`
- **Source modifications**: None (compiled directly against unmodified `impl/*.c` and `common/counter.h` in `shared-worktree`, without `-DTLA_TRACE`).
- **Command**:

```bash
repro/test_bugCR-D-8_bounds.sh
```

- **Decisive verbatim output** (full log in `confirmation/CR-D-8/repro.log`):

```text
=== Part 2: Affected implementations under ASan+UBSan (Level 0 Public API) ===
[02_stat_perthread]
  unregistered_add   -> exit=1
    .../impl/02_stat_perthread.c:76:20: runtime error: index -1 out of bounds for type 'stat_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/02_stat_perthread.c:93:16: runtime error: index 128 out of bounds for type 'stat_slot_t [128]'
[03_stat_end]
  unregistered_add   -> exit=1
    .../impl/03_stat_end.c:165:20: runtime error: index -1 out of bounds for type 'end_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/03_stat_end.c:67:5: runtime error: index 128 out of bounds for type 'end_slot_t [128]'
  oob_unreg_high     -> exit=1
    .../impl/03_stat_end.c:113:20: runtime error: index 128 out of bounds for type 'uint64_t *[128]'
[04_lim_simple]
  unregistered_add   -> exit=1
    .../impl/04_lim_simple.c:206:18: runtime error: index -1 out of bounds for type 'lim_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/04_lim_simple.c:107:5: runtime error: index 128 out of bounds for type 'lim_slot_t [128]'
[05_lim_atomic]
  unregistered_add   -> exit=1
    .../impl/05_lim_atomic.c:259:24: runtime error: index -1 out of bounds for type 'lim_atomic_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/05_lim_atomic.c:159:5: runtime error: index 128 out of bounds for type 'lim_atomic_slot_t [128]'
[06_lim_sig]
  unregistered_add   -> exit=1
    .../impl/06_lim_sig.c:531:33: runtime error: index -1 out of bounds for type 'lim_sig_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/06_lim_sig.c:386:5: runtime error: index 128 out of bounds for type 'lim_sig_slot_t [128]'
[08_lim_membarrier]
  unregistered_add   -> exit=1
    .../impl/08_lim_membarrier.c:399:32: runtime error: index -1 out of bounds for type 'lim_mb_slot_t [128]'
  oob_reg_high       -> exit=1
    .../impl/08_lim_membarrier.c:314:5: runtime error: index 128 out of bounds for type 'lim_mb_slot_t [128]'
ASan+UBSan summary (affected impls): triggered=29/30

=== Part 3: ASan-only global-buffer-overflow verification (Level 0 Public API) ===
[02_stat_perthread]
  oob_reg_high       -> exit=1
    0x000000406740 is located 0 bytes to the right of global variable 'g_slots' defined in '.../impl/02_stat_perthread.c:25:20' (0x404740) of size 8192
    SUMMARY: AddressSanitizer: global-buffer-overflow .../impl/02_stat_perthread.c:93 in counter_read
[03_stat_end]
  unregistered_add   -> exit=1
    ==220848==ERROR: AddressSanitizer: SEGV on unknown address 0x000000000001 (pc 0x000000401539 bp 0x7ffc9dbfa9e0 sp 0x7ffc9dbfa9d0 T0)
    SUMMARY: AddressSanitizer: SEGV .../impl/03_stat_end.c:262 in counter_read
[04_lim_simple]
  unregistered_add   -> exit=1
    0x000000404980 is located 24 bytes to the right of global variable 'g_gblcnt_mutex' defined in '.../impl/04_lim_simple.c:36:19' (0x404940) of size 40
    SUMMARY: AddressSanitizer: global-buffer-overflow .../impl/04_lim_simple.c:206 in counter_add
[06_lim_sig]
  unregistered_add   -> exit=1
    0x0000004059c4 is located 60 bytes to the left of global variable 'g_slots' defined in '.../impl/06_lim_sig.c:57:23' (0x405a00) of size 8192
    SUMMARY: AddressSanitizer: global-buffer-overflow .../impl/06_lim_sig.c:536 in counter_add
ASan-only summary (affected impls): triggered=11/12

=== Part 5: Plain -O3 build (no sanitizers, matching Makefile CFLAGS) ===
[02_stat_perthread]
  oob_reg_segv       -> exit=139
[03_stat_end]
  unregistered_add   -> exit=139
  post_unreg_sub     -> exit=139
  oob_reg_segv       -> exit=139
  oob_unreg_segv     -> exit=139
[04_lim_simple]
  post_unreg_sub     -> exit=0
    [04_lim_simple] post_unreg_sub returned ok=1 read=0
  oob_reg_segv       -> exit=139
  oob_unreg_segv     -> exit=139
[05_lim_atomic]
  post_unreg_sub     -> exit=0
    [05_lim_atomic] post_unreg_sub returned ok=1 read=0
  oob_reg_segv       -> exit=139
  oob_unreg_segv     -> exit=139
[06_lim_sig]
  post_unreg_sub     -> exit=0
    [06_lim_sig] post_unreg_sub returned ok=1 read=0
  oob_reg_segv       -> exit=139
  oob_unreg_segv     -> exit=139
[08_lim_membarrier]
  post_unreg_sub     -> exit=0
    [08_lim_membarrier] post_unreg_sub returned ok=1 read=0
  oob_reg_segv       -> exit=139
  oob_unreg_segv     -> exit=139
Plain -O3 non-zero/SIGSEGV summary (affected impls): crashed=13/24
```

- **Observed vs. expected**: Expected behavior is either rejecting invalid `tid` / unregistered operations safely (e.g., fail-fast `abort()` / error return without corrupting memory, and never advancing `g_max_tid >= MAX_THREADS`) rather than silently corrupting adjacent `.bss` globals (`g_slot_ptrs`, `g_gblcnt_mutex`), dropping previously registered counts (`read=0` instead of `10`), or dereferencing garbage pointers (`SIGSEGV`).
- **Negative controls (separate from table above)**:
  - Part 1 (`valid` lifecycle: `register(0)` -> `add(10)` -> `sub(3)` -> `read()==7` -> `unregister(0)`): **8/8** implementations pass under ASan+UBSan (`exit=0`, `v=7`).
  - Part 4 (`01_atomic` and `07_striped` under all 5 invalid modes): **10/10** pass under ASan+UBSan with zero out-of-bounds errors (`exit=0`).

### Suggested fix

1. **Cold lifecycle and read paths (zero fast-path benchmark impact)**:
   - In `counter_thread_register(int tid)` and `counter_thread_unregister(int tid)` across all six files, validate `if (tid < 0 || tid >= MAX_THREADS)` up front (fail fast with `abort()` or return early without touching `g_slots` / `g_slot_ptrs` / `g_max_tid` / `tl_tid`).
   - In `impl/02_stat_perthread.c` `counter_read()`, clamp `max_tid` to `MAX_THREADS - 1` (or ensure `counter_thread_register()` never publishes `tid >= MAX_THREADS`).
2. **Hot fast paths (`counter_add` / `counter_sub`)**:
   - At minimum, add `if (tid < 0 || tid >= MAX_THREADS) { return false; }` (or fail-fast `assert(tid >= 0 && tid < MAX_THREADS)` / `abort()` when preserving the branchless `-O3` microbenchmark disassembly documented in `README.md:84-88`, optionally controlled by a compile-time macro).

This fix has **not** been applied or tested (investigation ran against the read-only shared worktree).

## Bug 8: Unregistered/Stale `tl_stripe` Updates Skipped by `counter_read` and 64-vs-128 Stripe Aliasing in `07_striped.c`

**Conditions** · Aliasing preserves count accuracy; silent count omission and phantom counts occur only when callers violate registration rules

**Location**: `impl/07_striped.c:18,26-27,52-85`

### Impact

1. **Contract-compliant callers (`tid ∈ [64, 127]`, `MAX_THREADS = 128`) — broken uncontended engineering control (observed live harm)**:
   - `common/counter.h:16-17` defines `MAX_THREADS = 128` specifically to support 96/128-core multi-socket servers with unique `tid ∈ [0, 128)`, and `impl/07_striped.c:4-5, 66` (`README.md:27, 41, 115`) specifies `07_striped` as an uncontended per-thread local atomic-add control against `01_atomic` (cross-core contention) and `02_stat_perthread` (non-RMW).
   - Because `NUM_STRIPES` is hardcoded to `64` (`impl/07_striped.c:18`), any valid `tid >= 64` permanently aliases onto stripe `tid - 64`. Two pinned threads with valid unique IDs `(tid=0, tid=64)` collapse from **206.5–210.3 Mops/s** down to **43.3–44.6 Mops/s** (**4.69×–4.86× slowdown**, matching contended `01_atomic` at 42.6–45.8 Mops/s). In an 80-thread run (`tid = 0..79`), the 32 aliased threads (`0..15, 64..79`) run **1.96× slower** than the 48 unaliased threads (`16..63`).
   - **Count conservation is unaffected by aliasing**: because `counter_add` / `counter_sub` use `atomic_fetch_add_explicit` / `atomic_fetch_sub_explicit`, concurrent updates to an aliased stripe remain C11 race-free and `counter_read()` returns the exact sum once threads are quiescent (verified on 128 threads: `2560000 == 2560000`).
2. **Contract-violating callers (unregistered updates, post-reset stale `tl_stripe`, or negative `tid`) — silent lost updates and phantom counts (conditional on lifecycle/domain misuse)**:
   - `common/counter.h:6-10, 16` requires every thread to call `counter_thread_register(tid)` with `tid ∈ [0, MAX_THREADS)` before `counter_add`/`counter_sub` in each `counter_global_init()` epoch.
   - If a caller omits `counter_thread_register()` (or reuses a thread after `counter_thread_unregister()` + `counter_global_init()` without re-registering), `counter_add()` / `counter_sub()` still return `true` and mutate `g_stripes[tl_stripe]`, while `counter_read()` silently skips those updates because `g_max_stripe < tl_stripe` (initially `-1`). Later, if any other thread registers a `tid` with `(tid & 63) >= tl_stripe`, the previously invisible updates abruptly materialize as phantom counts in `counter_read()`.
   - Passing a negative `tid` (e.g., `-1`) is silently masked via `tid & 63` to stripe `63` without validation, aliasing valid `tid = 63` and expanding `g_max_stripe` to `63` (forcing every `counter_read()` to scan all 64 stripes).

### Trigger scenario

#### Scenario A — 64-vs-128 stripe aliasing (strictly contract-compliant)
1. Call `counter_global_init(0, 0)` on a host with ≥ 2 cores (or a 96/128-core server with `nthreads > 64`).
2. Start Thread A pinned to CPU 0 calling `counter_thread_register(0)` and Thread B pinned to CPU 1 calling `counter_thread_register(64)` (both valid unique IDs in `[0, MAX_THREADS)` where `MAX_THREADS = 128`).
3. Both threads concurrently execute `counter_add(1)` in a tight loop (`15,000,000` iterations each), then call `counter_thread_unregister` and join.
4. Both threads map to `g_stripes[0]` and contend on the same cache line for the entire run. (Equivalently, launch 80 threads with `tid = 0..79` on an 88-core host: `tid 0..15` collide pairwise with `tid 64..79` on stripes `0..15`, while `tid 16..63` run uncontended.)

#### Scenario B — Unregistered / stale `tl_stripe` silently skipped by `counter_read()` (contract-violating)
1. **Unregistered**: Call `counter_global_init(0, 0)`. On a worker thread, skip `counter_thread_register()`, call `counter_add(100)` (returns `true`) and `counter_sub(30)` (returns `true`). Call `counter_read()` → returns `0` instead of `70`. Then have another thread call `counter_thread_register(0)` → `counter_read()` jumps from `0` to `70`.
2. **Stale TLS across reset**: In Round 1, call `counter_global_init(0, 0)`, register `tid = 5` on Thread W (`tl_stripe = 5`), call `counter_add(10)`, call `counter_thread_unregister(5)` (no-op; `tl_stripe` remains `5`), and `counter_global_destroy()`. In Round 2, call `counter_global_init(0, 0)` (`g_max_stripe = -1`), have another thread register `tid = 0` and call `counter_add(7)` (`g_max_stripe = 0`). On Thread W, call `counter_add(1000)` without re-registering → returns `true`, writes `g_stripes[5] = 1000`, yet `counter_read()` returns `7` (skipping stripe `5`). When a third thread later registers `tid = 5`, `counter_read()` jumps from `7` to `1007`.

### Root cause

- **Stripe count mismatch and unvalidated masking** (`impl/07_striped.c:18, 52-60` vs. `common/counter.h:16-17`): `common/counter.h:17` sets `MAX_THREADS` to `128`, and all other per-thread implementations (`02`–`06`, `08`) size `g_slots[MAX_THREADS]`. `impl/07_striped.c:18` instead hardcodes `#define NUM_STRIPES 64`, and `counter_thread_register(int tid)` computes `int idx = tid & (NUM_STRIPES - 1);` (`:53`) without validating `0 <= tid < MAX_THREADS`. Thus valid `tid ∈ [64, 127]` wrap onto stripes `0..63` and negative `tid` wrap into `[0, 63]`.
- **Inconsistent `g_max_stripe` vs. `tl_stripe` initialization and no-op unregister** (`impl/07_striped.c:26-27, 43, 62-85`): `g_max_stripe` starts at `-1` (`:26`) and is reset to `-1` by `counter_global_init()` (`:43`), while `tl_stripe` defaults to `0` (`:27`) and `counter_thread_unregister()` (`:62-64`) is a no-op that leaves `tl_stripe` at its previous stripe index. `counter_add()` (`:67-70`) and `counter_sub()` (`:72-75`) unconditionally write `g_stripes[tl_stripe].value` and return `true`, while `counter_read()` (`:78-85`) only sums stripes `0 .. g_max_stripe`. Whenever `tl_stripe > g_max_stripe`, updates succeed silently in memory but are invisible to `counter_read()` until `g_max_stripe` later reaches or exceeds `tl_stripe`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

*(Table reports the 5 measured trials of the contract-compliant `(tid=0, tid=64)` stripe-aliasing contention check on `impl/07_striped.c`; the deterministic single-run checks — 80-thread many-core aliasing, unregistered skip, stale-TLS skip, and negative-`tid` masking — also reproduced 1/1 in the same Public API run.)*

- **Test paths**:
  - `repro/test_bugCR-D-9_striped.c`
  - `repro/test_bugCR-D-9_striped.sh`
- **Method**: Level 0 (`Public API`) — no source modifications, no internal symbol access.
- **Exact command**:
```bash
timeout -k 10s 120s repro/test_bugCR-D-9_striped.sh < /dev/null
```
- **Decisive verbatim output (`impl/07_striped.c`)**:
```text
=== impl=07_striped (os=linux arch=x86_64 ncpu=88 MAX_THREADS=128) ===
[Case 1: Unregistered] add(100)->1 read=0; sub(30)->1 read=0
[Case 1: Unregistered] after another thread registers tid=0: read=70 (phantom count revealed)
[Case 2: Stale TLS] round1_read=10; round2 add(1000)->1 read_before_tid5=7 (expected 1007 if visible, 7 if skipped); read_after_tid5=1007
[Case 3a: 128-thread conservation] nthreads=128 expected=2560000 observed=2560000 match=YES
[Case 3b: 2-thread pinned contention (CPU 0 & CPU 1, 15000000 iters/thread)]
  trial 1: tid=(0,1) 208.9 Mops/s (143.6 ms) vs tid=(0,64) 43.6 Mops/s (688.5 ms) -> slowdown=4.79x
  trial 2: tid=(0,1) 209.4 Mops/s (143.2 ms) vs tid=(0,64) 43.6 Mops/s (687.3 ms) -> slowdown=4.80x
  trial 3: tid=(0,1) 209.6 Mops/s (143.2 ms) vs tid=(0,64) 44.6 Mops/s (672.1 ms) -> slowdown=4.69x
  trial 4: tid=(0,1) 210.3 Mops/s (142.6 ms) vs tid=(0,64) 43.3 Mops/s (692.5 ms) -> slowdown=4.86x
  trial 5: tid=(0,1) 206.5 Mops/s (145.3 ms) vs tid=(0,64) 43.6 Mops/s (687.5 ms) -> slowdown=4.73x
  summary: trials_with_>=2x_contention_slowdown=5/5
[Case 3c: 80-thread manycore (ncpu=88)] avg_unaliased(tid 16..63)=16.1 Mops/s, avg_aliased(tid 0..15,64..79)=8.2 Mops/s (ratio=1.96x), fairness(min/max)=0.137
[Case 4: Negative tid=-1] add(42)->1 read=42 (masked to stripe (-1)&63=63)
```
- **Observed vs. expected**:
  - Expected for `tid=(0,64)` (both valid in `[0, 128)`): uncontended throughput matching `tid=(0,1)` (~209 Mops/s, ~1.0× ratio), and equal average throughput across `tid 0..79` at 80 threads. Observed: `tid=(0,64)` collapses to 43.3–44.6 Mops/s (4.69×–4.86× slower, 5/5 trials) and aliased threads at 80 threads run 1.96× slower than unaliased threads.
  - Expected for unregistered/stale calls: fail fast (assert/reject) or remain consistent with `counter_read()`. Observed: `counter_add`/`counter_sub` return `1` while `counter_read()` returns `0` (Case 1) or `7` instead of `1007` (Case 2), then abruptly expose the hidden counts once `g_max_stripe` advances.
- **Controls (separate from measured batch table)**:
  - Negative control `impl/02_stat_perthread.c` (`g_slots[MAX_THREADS]` = 128): `tid=(0,1)` 980.9–1036.7 Mops/s vs. `tid=(0,64)` 912.0–1020.7 Mops/s (0.96×–1.11×, `0/5` trials with ≥ 2× slowdown); 80-thread many-core ratio `1.06x` (333.7 vs. 316.1 Mops/s).
  - Contended baseline `impl/01_atomic.c`: `tid=(0,1)` 42.7–45.8 Mops/s vs. `tid=(0,64)` 42.6–43.7 Mops/s (0.99×–1.07×), confirming `07_striped` with `tid=(0,64)` degenerates to single-line cross-core contention.

### Suggested fix

1. Size stripes to match `MAX_THREADS` (`#define NUM_STRIPES MAX_THREADS` with `_Static_assert((NUM_STRIPES & (NUM_STRIPES - 1)) == 0, "NUM_STRIPES must be power of two")`), so every valid `tid ∈ 0, MAX_THREADS)` receives a dedicated cache-line-aligned stripe with zero aliasing on 96/128-core servers.
2. Validate `tid` in `counter_thread_register(int tid)` (e.g., `assert(tid >= 0 && tid < MAX_THREADS)` or explicit bounds check) instead of silently masking negative or out-of-range signed `tid`.
3. Align TLS lifecycle tracking with `02_stat_perthread.c`: initialize `tl_stripe = -1`, reset `tl_stripe = -1` in `counter_thread_unregister()`, and guard (or assert in debug builds / track an init epoch) against unregistered or stale-TLS `counter_add`/`counter_sub` so updates can never be silently written to a stripe above `g_max_stripe`.

*Fix status*: Not tested in the source tree (`shared-worktree` is read-only).

## Bug 9: POSIX `os_sleep_ms()` Ignores `nanosleep` `EINTR` Interruption (`common/os_platform.h`)

**Conditions** · Affects POSIX platforms only; Windows sleep is not interrupted by signals

**Location**: common/os_platform.h:174-183

### Impact

On POSIX platforms (Linux and macOS), any caller of `os_sleep_ms(uint32_t ms)` in `common/os_platform.h:174-183` wakes up prematurely whenever a caught signal is delivered to the sleeping thread, without sleeping the remaining duration and leaving `errno == EINTR` set.

- **Observed harm**: When linked with the signal-theft limit counter (`impl/06_lim_sig.c`), a registered thread holding a local reservation (`countermax > 0`) that calls `os_sleep_ms(500)` returns after ~1.1 ms (`errno = EINTR`) as soon as another thread's `counter_add()` triggers slow-path reservation theft via `pthread_kill(..., SIGUSR1)` — losing >99% of the requested sleep duration. Because `os_sleep_ms()` returns `void` and does not retry, the truncation is permanent for that call.
- **Conditional consequence**: Any caller using `os_sleep_ms()` for warmup or sampling window timing (the documented purpose in `common/os_platform.h:173`, such as `bench/bench_runner.c` referenced by `Makefile:63-64`) is also prematurely truncated by any process-delivered caught signal (e.g., `SIGUSR1`, `SIGALRM`, `SIGWINCH`, `SIGPROF`). On Windows (`Sleep(ms)`), POSIX signal interruption does not occur, creating a cross-platform semantic divergence.

### Trigger scenario

1. Build and run on a POSIX target (`OS_LINUX` or `OS_MACOS`) linking `impl/06_lim_sig.c` with `common/os_platform.h` and `common/counter.h`.
2. Initialize the counter via `counter_global_init(200000, 64)` (installs `flush_local_count_sig` for `SIGUSR1` with `SA_RESTART`).
3. Thread `T0` calls `counter_thread_register(0)`, executes `counter_add(1)` (acquiring a nonzero local reservation `countermax > 0`), and then calls `os_sleep_ms(500)`.
4. Concurrently, thread `T1` calls `counter_thread_register(1)` and performs normal `counter_add(1)` operations up to the counter limit (`200000`).
5. When `T1` exhausts unreserved global budget, `flush_local_count_locked()` sends `pthread_kill(g_slots[0].pthread_id, SIGUSR1)` to `T0`.
6. `flush_local_count_sig` runs on `T0` and returns; `nanosleep(&req, NULL)` inside `os_sleep_ms(500)` fails immediately with `-1` / `errno = EINTR` and `os_sleep_ms()` returns ~499 ms early.

### Root cause

In `common/os_platform.h:93-102` and `common/os_platform.h:174-183`:

- `<errno.h>` is not included on POSIX targets.
- `os_sleep_ms()` calls `nanosleep(&req, NULL);` at line 181, discarding the return value, passing `NULL` for the remaining-time `rem` argument, and omitting any `EINTR` retry loop.
- Although `counter_global_init()` in `impl/06_lim_sig.c` (`HEAD:179`, working tree `impl/06_lim_sig.c:335`) installs the `SIGUSR1` handler with `sa.sa_flags = SA_RESTART;`, POSIX (`nanosleep(2)` / `signal(7)`) explicitly specifies that `nanosleep(2)` is **never** automatically restarted by `SA_RESTART`. Consequently, `SIGUSR1` sent by `flush_local_count_locked()` (`HEAD:110, 134`, working tree `impl/06_lim_sig.c:202`) always aborts `nanosleep()` with `EINTR`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test files**:
  - `repro/test_bugCR-D-10_os_sleep_eintr.c`
  - `repro/test_bugCR-D-10_os_sleep_eintr.sh`
- **Method**: Level 0 (`Public API`) — links unmodified `impl/06_lim_sig.c` (without `-DTLA_TRACE`) and `common/os_platform.h`; no source modifications, no failpoints, no synthetic `pthread_kill()`.
- **Exact command**:
```bash
timeout -k 10s 60s repro/test_bugCR-D-10_os_sleep_eintr.sh < /dev/null 2>&1 | tee confirmation/CR-D-10/repro.log
```
- **Decisive verbatim output (affected code)**:
```text
=== [1] Affected code: impl/06_lim_sig.c + common/os_platform.h:os_sleep_ms() (5 trials) ===
impl=06_lim_sig mode=bug sleep_ms=500 threshold_ms=400 trials=5
  trial 1/5: elapsed_ms=1.13 (expected ~500.00) errno=4 (EINTR) t1_adds=199999 final_count=200000 -> TRUNCATED (BUG)
  trial 2/5: elapsed_ms=1.08 (expected ~500.00) errno=4 (EINTR) t1_adds=199999 final_count=200000 -> TRUNCATED (BUG)
  trial 3/5: elapsed_ms=1.18 (expected ~500.00) errno=4 (EINTR) t1_adds=199999 final_count=200000 -> TRUNCATED (BUG)
  trial 4/5: elapsed_ms=1.04 (expected ~500.00) errno=4 (EINTR) t1_adds=199999 final_count=200000 -> TRUNCATED (BUG)
  trial 5/5: elapsed_ms=1.14 (expected ~500.00) errno=4 (EINTR) t1_adds=199999 final_count=200000 -> TRUNCATED (BUG)
SUMMARY: impl=06_lim_sig mode=bug truncated=5/5
```
- **Observed vs. expected**: `os_sleep_ms(500)` returned after `1.04`–`1.18 ms` with `errno=4 (EINTR)` in 5/5 trials instead of blocking for `~500.00 ms`.
- **Controls (reported separately)**:
  - **Negative control A** (`impl/05_lim_atomic.c`, identical concurrent theft workload without `SIGUSR1`): `500.00 ms`, `500.04 ms`, `500.07 ms` (`errno=0`, `truncated=0/3`).
  - **Negative control B** (`impl/06_lim_sig.c`, no concurrent theft): `500.04 ms`, `500.01 ms`, `500.04 ms` (`errno=0`, `truncated=0/3`).

### Suggested fix

Include `<errno.h>` in the POSIX `#else` header block of `common/os_platform.h:93-102`, pass `&rem` to `nanosleep()`, and loop while interrupted by `EINTR` (preserving `errno` if desired):

```c
#include <errno.h>
```

```c
static inline void os_sleep_ms(uint32_t ms) {
#if OS_WINDOWS
    Sleep(ms);
#else
    struct timespec req, rem;
    req.tv_sec = (time_t)(ms / 1000U);
    req.tv_nsec = (long)((ms % 1000U) * 1000000UL);
    int saved_errno = errno;
    while (nanosleep(&req, &rem) == -1 && errno == EINTR) {
        req = rem;
    }
    errno = saved_errno;
#endif
}
```

- **Fix verification**: Tested in `fix-check` mode of `repro/test_bugCR-D-10_os_sleep_eintr.sh` under the same `impl/06_lim_sig.c` concurrent theft workload — `SIGUSR1` still interrupted `nanosleep()` (`errno=4 (EINTR)`), and the retry loop slept the full duration in 3/3 trials (`500.10 ms`, `500.10 ms`, `500.10 ms`, `truncated=0/3`).

## Bug 10: `os_thread_create()` Placed Inside `assert()` Is Stripped Under `-DNDEBUG` (`tests/test_invariants.c`)

**Conditions** · Confined to the test suite when compiled with release assertion-disabling flags; counter library code is unaffected

**Location**: tests/test_invariants.c:103, tests/test_invariants.c:136, tests/test_invariants.c:162, tests/test_invariants.c:210, tests/test_invariants.c:239

### Impact
Any caller that builds and runs the invariant test suite (`make test` or direct compilation of `tests/test_invariants.c`) with the standard ISO C release macro `-DNDEBUG` suffers an immediate, non-recoverable crash across all 8 counter implementations (`01_atomic` through `08_lim_membarrier`). No worker threads are ever spawned, and `os_thread_join()` dereferences uninitialized `os_thread_t` stack memory in `pthread_join()`, crashing every test binary with `SIGSEGV` (exit code 139) and failing `make test`. On platforms or stack layouts where an uninitialized `os_thread_t` does not fault inside `pthread_join()` (or `WaitForSingleObject()` on Windows), the test either hangs indefinitely or silently skips all thread execution and fails invariant checks with zero work done.

### Trigger scenario
1. Configuration: standard C11 release build with `-DNDEBUG` passed via the `Makefile`'s overridable `CFLAGS` (`Makefile:5` defines `CFLAGS ?= -std=c11 -O3 -Wall -Wextra -Wpedantic -pthread -Icommon`), or direct compilation of `tests/test_invariants.c` with `-DNDEBUG`.
2. Run `make test` with `-DNDEBUG` included in `CFLAGS` (e.g., `make -C <repo> BIN_DIR=<out> CFLAGS="-std=c11 -O3 -DNDEBUG -Wall -Wextra -Wpedantic -pthread -Icommon" test`).
3. When each `test_<impl>` binary executes `main()` (`tests/test_invariants.c:263`) → `test_pure_add_conservation(8, 50000)` (`tests/test_invariants.c:265`), the stripped `assert(os_thread_create(...))` at `tests/test_invariants.c:103` leaves `th[0..7]` uninitialized, and `os_thread_join(th[0])` at `tests/test_invariants.c:109` crashes in `pthread_join()`.

### Root cause
`tests/test_invariants.c:15` includes `<assert.h>` without `#undef NDEBUG`, and wraps all five worker thread creation calls directly inside `assert(...)`:
- `tests/test_invariants.c:103` (`test_pure_add_conservation`): `assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);`
- `tests/test_invariants.c:136` (`test_thread_lifecycle_churn`): `assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);`
- `tests/test_invariants.c:162` (`test_mixed_add_sub_read`): `assert(os_thread_create(&th[i], worker_add_and_sub, &args[i]) == 0);`
- `tests/test_invariants.c:210` (`test_limit_enforcement`, fill phase): `assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);`
- `tests/test_invariants.c:239` (`test_limit_enforcement`, drain phase): `assert(os_thread_create(&th[i], worker_drain_sub, &args[i]) == 0);`

Per ISO C11 §7.2, when `NDEBUG` is defined, `assert(...)` expands to `((void)0)` without evaluating its argument. Consequently:
1. All five `os_thread_create()` calls are completely removed at preprocessing time (`pthread_create` disappears from the compiled binary, and all three `static` worker functions `worker_pure_add`, `worker_add_and_sub`, `worker_drain_sub` become unused).
2. The stack arrays `os_thread_t th[MAX_THREADS]` / `os_thread_t th[6]` (`:97`, `:131`, `:156`, `:200`) remain uninitialized.
3. Subsequent `os_thread_join(th[i])` calls (`:109`, `:140`, `:168`, `:216`, `:245`) invoke `pthread_join(t, NULL)` (`common/os_platform.h:344`) on uninitialized `pthread_t` values, triggering immediate `SIGSEGV` inside `libpthread`.
4. All actual invariant checks in `tests/test_invariants.c` (`:115-120`, `:145-149`, `:173-178`, `:220-230`, `:249-258`) use explicit `if (...) { fprintf(stderr, ...); exit(1); }` rather than `assert()`, and neither `tests/test_invariants.c` nor `Makefile` guards against `-DNDEBUG`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 8/8 |

- **Test path**: `repro/test_bugCR-D-13_ndebug_assert_thread_create.sh`
- **Method**: Level 0 (`Public API`) — builds and runs the unmodified repository through its documented `Makefile` `test` target with `BIN_DIR` redirected outside the read-only checkout and `CFLAGS` adding `-DNDEBUG`.
- **Source modification**: None.
- **Exact command**:
```bash
timeout -k 10s 2m repro/test_bugCR-D-13_ndebug_assert_thread_create.sh < /dev/null
```
- **Decisive verbatim output** (from `confirmation/CR-D-13/repro.log`):
```text
=== Compiler diagnostics under -DNDEBUG (Makefile CFLAGS + -DNDEBUG) ===
tests/test_invariants.c:77:14: warning: ‘worker_drain_sub’ defined but not used [-Wunused-function]
tests/test_invariants.c:52:14: warning: ‘worker_add_and_sub’ defined but not used [-Wunused-function]
tests/test_invariants.c:34:14: warning: ‘worker_pure_add’ defined but not used [-Wunused-function]

=== Preprocessor verification: all 5 assert(os_thread_create(...)) sites under -DNDEBUG ===
1:static void test_pure_add_conservation(int nthreads, uint64_t iters) {
11:       ((void) (0))
35:        os_thread_join(th[i]);
55:static void test_thread_lifecycle_churn(void) {
68:           ((void) (0))
90:            os_thread_join(th[i]);
108:static void test_mixed_add_sub_read(int nthreads, uint64_t iters) {
118:       ((void) (0))
142:        os_thread_join(th[i]);
166:static void test_limit_enforcement(counter_info_t info) {
190:           ((void) (0))
214:            os_thread_join(th[i]);
263:           ((void) (0))
287:            os_thread_join(th[i]);

=== Symbol verification: pthread_create vs pthread_join in compiled test_01_atomic ===
--- default binary ---
                 U pthread_create@GLIBC_2.2.5
                 U pthread_join@GLIBC_2.2.5
--- -DNDEBUG binary ---
                 U pthread_join@GLIBC_2.2.5

=== Trigger: make test under -DNDEBUG (all 8 implementations) ===
/bin/sh: line 1: 20394 Segmentation fault      "confirmation/CR-D-13/repro-artifacts/bin-ndebug/test_$impl"
... (8/8 binaries segfault)
make: *** [test] Error 139
MAKE_TEST_NDEBUG_EXIT=2

=== Per-implementation execution under -DNDEBUG (1 trial each, 8/8 total) ===
impl=01_atomic          exit=139 output=<none>
impl=02_stat_perthread  exit=139 output=<none>
impl=03_stat_end        exit=139 output=<none>
impl=04_lim_simple      exit=139 output=<none>
impl=05_lim_atomic      exit=139 output=<none>
impl=06_lim_sig         exit=139 output=<none>
impl=07_striped         exit=139 output=<none>
impl=08_lim_membarrier  exit=139 output=<none>
NDEBUG_TRIGGERED=8/8

Program received signal SIGSEGV, Segmentation fault.
0x00007ffff78c5f81 in pthread_join () from /lib64/libpthread.so.0
#0  0x00007ffff78c5f81 in pthread_join () from /lib64/libpthread.so.0
#1  0x000000000040126b in os_thread_join (t=<optimized out>) at confirmation/shared-worktree/common/os_platform.h:344
#2  test_pure_add_conservation (nthreads=nthreads@entry=8, iters=iters@entry=50000) at confirmation/shared-worktree/tests/test_invariants.c:109
#3  0x00000000004016d0 in main () at confirmation/shared-worktree/tests/test_invariants.c:265
```
- **Observed vs. expected**: Under `-DNDEBUG`, `pthread_create` is stripped from the binaries and 8/8 test executables crash with `SIGSEGV` (exit 139) at `os_thread_join()` (`tests/test_invariants.c:109`). Expected behavior is that all 8 implementations spawn worker threads, run all four invariant test functions, and exit 0 with `PASS <impl> ...`.
- **Negative control** (same `make test` command without `-DNDEBUG`): builds with zero compiler warnings, retains `pthread_create@GLIBC_2.2.5`, and passes 8/8 implementations (`CONTROL_EXIT=0`, printing `PASS 01_atomic` through `PASS 08_lim_membarrier`).

### Suggested fix
Replace the five `assert(os_thread_create(...) == 0);` statements in `tests/test_invariants.c` (`:103`, `:136`, `:162`, `:210`, `:239`) with an unconditional checked helper (matching the explicit `if (...) { fprintf(stderr, ...); exit(1); }` style already used throughout `tests/test_invariants.c`), and drop the then-unused `#include <assert.h>`:

```c
static void must_create_thread(os_thread_t* t, os_thread_fn_t fn, void* arg) {
    int rc = os_thread_create(t, fn, arg);
    if (rc != 0) {
        fprintf(stderr, "FAIL os_thread_create: rc=%d\n", rc);
        exit(1);
    }
}
```

Not tested in-tree (source checkout is read-only).

