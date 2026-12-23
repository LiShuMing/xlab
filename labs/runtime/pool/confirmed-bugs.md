# Confirmed bugs — labs/runtime/pool

Specular confirmed 13 bugs (6 Critical, 3 High, 4 Medium) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-unlocked-submitworkstealing--submitchaselev-vs-stop-toctou-orphans-accepted-tasks) | Concurrent external submission during work-stealing pool shutdown orphans tasks and hangs futures | Public API (`repro/test_bugMC-1_submit_stop_orphan.cpp`) | Critical | Concurrent external `Submit()` or `Post()` racing with `Stop()` in work-stealing modes silently orphans accepted tasks after workers exit, leaving callers permanently deadlocked in `future.get()` with no recovery while the pool lives. Silent loss of accepted work and caller deadlock constitute severe correctness and availability failure. |
| [Bug 2](#bug-2-submit---post-stop-race-resolves-future-with-broken_promise-instead-of-stdruntime_error) | Concurrent submission during shutdown resolves futures with broken-promise errors in all modes | Public API (`repro/test_bugMC-2_submit_stop_broken_promise.sh`) | High | Concurrent `Submit()` and `Stop()` across all modes can resolve returned futures with `std::future_error(broken_promise)` instead of the documented `std::runtime_error`, bypassing `catch (const std::runtime_error&)` handlers. The unexpected exception breaks caller error handling during shutdown, though impact is bounded to rejected submissions. |
| [Bug 3](#bug-3-idle-worker-unyielding-park_mutex_-spin-storm-when-pending_tasks_--0-or-stopped_) | Idle work-stealing workers enter unyielding CPU spin storms during partial load or shutdown drain | Public API (`repro/test_bugMC-4_idle_spin_storm.cpp`) | High | Submitting fewer tasks than worker threads or draining `Stop()` in work-stealing modes locks idle workers into an unyielding 100% CPU mutex spin storm, slowing active tasks by up to 3.5x and `QueueSize()` by ~150x. Substantial pool-wide performance degradation occurs under normal partial load, recovering once tasks finish. |
| [Bug 4](#bug-4-missing-pending_tasks_-rollback-when-pushbottom-throws-permanently-wedges-stop) | Allocation failures during work-stealing task pushes permanently deadlock pool shutdown and destruction | Public API (`repro/test_bugMC-6_push_throw_stop_deadlock.sh`) | Critical | An allocation or length exception thrown by `PushBottom()` during work-stealing `Post()` or `Submit()` permanently leaks `pending_tasks_`, causing `Stop()` and `~ThreadPool()` to deadlock indefinitely while all workers spin at 100% CPU. Unrecoverable shutdown deadlock and sustained CPU exhaustion constitute severe availability loss. |
| [Bug 5](#bug-5-worker-task-invoking-poolstop-self-join-throws-with-stopped_--true-and-unjoined-workers--deadlocks-shutdown) | Stopping a pool from a worker task aborts the process or deadlocks work-stealing shutdown | Public API (`repro/test_bugMC-7_worker_stop.sh`) | Critical | A worker task calling `Stop()` (or releasing the last `ThreadPool` handle) poisons `stopped_` before joining, deterministically aborting the process via `std::terminate()` in `~ThreadPool()` across all modes or permanently deadlocking work-stealing shutdown with 100% CPU livelock. Unrecoverable process crash or shutdown deadlock severely breaks availability. |
| [Bug 6](#bug-6-recursive-submit--blocking-futureget-without-work-helping-causes-thread-pool-starvation-deadlock) | Recursive tasks waiting on child futures permanently deadlock the pool and shutdown in all modes | Public API (`repro/test_bugMC-8_recursive_submit_deadlock.sh`) | Critical | Recursive `Submit()` with blocking `future.get()` inside worker tasks (including the documented Fork-Join example) permanently deadlocks all scheduling modes once workers fill, starving all subsequent external tasks and hanging `Stop()` and `~ThreadPool()`. Unrecoverable pool-wide deadlock with no self-recovery represents severe availability loss. |
| [Bug 7](#bug-7-uncaught-exceptions-in-post-tasks-skip-pending_tasks_-decrement-and-trigger-stdterminate) | Uncaught exceptions in fire-and-forget posted tasks immediately abort the process in all modes | Public API (`repro/test_bugCR-D-9_post_uncaught_exception.sh`) | Critical | Any uncaught exception thrown by a task submitted via `ThreadPool::Post()` escapes the worker thread across all scheduling modes and execution paths, skipping completion accounting and immediately aborting the entire process via `std::terminate()`. Unrecoverable whole-process crash with loss of all in-flight tasks severely breaks availability. |
| [Bug 8](#bug-8-raw-pointer-memory-leaks-in-lockfreewsdequepushbottom-and-grow-on-stdbad_alloc) | Out-of-memory errors during lock-free deque growth permanently leak tasks, arrays, and captured resources | Public API (`repro/test_bugCR-D-10_bad_alloc_leak.sh`) | Medium | When `LockFreeWSDeque::Grow()` throws `std::bad_alloc` during direct `PushBottom()` or recursive `kLockFreeChaseLev` submission, raw-pointer `Task` and doubled `CircularArray` allocations permanently leak and captured-resource destructors never run. Impact is bounded to memory and resource leaks under allocation failure without corrupting live deque operations. |
| [Bug 9](#bug-9-multi-argument-threadpoolsubmit-uses-stdbind-silently-copying-references-and-breaking-move-only-arguments) | Multi-argument submission silently drops reference mutations and fails to compile with move-only arguments | Public API (`repro/test_bugCR-D-12_submit_std_bind.sh`) | High | Multi-argument `ThreadPool::Submit()` across all modes silently mutates and discards internal copies for lvalue-reference parameters without warning and fails to compile with move-only arguments. Silent loss of expected caller mutations and broken move-only support cause substantial, bounded correctness and API usability harm. |
| [Bug 10](#bug-10-unsynchronized-snapshot-drift-and-accounting-mismatch-in-lockfreewsdequesize-getstats-and-workerloopchaselev) | Concurrent queue-size and statistics queries report phantom depths, inverted counts, and undercounted lock-free steals | Reproduced (`repro/test_bugCR-D-13_snapshot_accounting.cpp`) | Medium | Concurrent calls to `LockFreeWSDeque::Size()`, `ThreadPool::QueueSize()`, and `GetStats()` return unbounded phantom depths, `completed > submitted` snapshots risking unsigned underflow, and permanently undercounted `steal_attempts` in `kLockFreeChaseLev`. Downstream monitoring, backpressure, and benchmarks receive wrong values, while core task execution remains intact. |
| [Bug 11](#bug-11-double-stdthreadhardware_concurrency-invocation-in-threadpool-constructor-risks-worker_stats_-size-mismatch) | Automatic thread-count sizing can undersize worker statistics and overflow heap memory in all modes | Controlled timing (`repro/test_bugCR-D-14_double_hw_concurrency.cpp`) | Critical | Constructing `ThreadPool(0, mode)` when `std::thread::hardware_concurrency()` decreases between its two constructor calls allocates an undersized `worker_stats_` array, causing permanent out-of-bounds heap writes by workers and out-of-bounds reads in `GetStats()` across all modes. Active heap memory corruption and crashes severely compromise memory integrity and availability. |
| [Bug 12](#bug-12-wstp_cacheline_padding-and-wstp_cacheline_align-macro-name-collisions-unqualified-symbols-and-padding-bugs) | Public cache-line macros fail to compile externally or repeatedly and misalign or over-pad structs | Public API (`repro/test_bugCR-D-15_cache_padding_macros.sh`) | Medium | Public `cache_padding.h` macros fail to compile outside `namespace wstp` or on repeated struct use, waste 64 bytes on 64-byte multiples, and misalign the documented example to offset 68. Impact is limited to external macro consumers and struct layout padding, leaving `ThreadPool` runtime unaffected. |
| [Bug 13](#bug-13-200us-park_cv_wait_for-timeout-causes-continuous-idle-wakeup-storm-and-victim-mutex-scan-churn) | Idle multi-worker work-stealing pools burn nearly one CPU core and inflate statistics counters | Public API (`repro/test_bugCR-D-16_idle_wakeup_storm.cpp`) | Medium | Leaving a multi-worker work-stealing `ThreadPool` idle causes its 200 µs parking timeout to continuously burn ~85%–99% of one CPU core and permanently inflate `GetStats()` counters by over 500x. Sustained idle CPU waste and corrupted telemetry create limited performance and observability impact without affecting task correctness. |

## Bug 1: Unlocked SubmitWorkStealing / SubmitChaseLev vs Stop() TOCTOU Orphans Accepted Tasks

**Location**: `src/thread_pool.cc:117-208`, `src/thread_pool.cc:520-532`, `src/thread_pool.cc:761-767`, `src/thread_pool.cc:858-872`, `src/thread_pool.cc:1141-1149` (`HEAD` `f2d2f59`: `src/thread_pool.cc:96-114`, `179-192`, `240-246`, `270-285`, `360-368`)

### Impact

When an external caller invokes `ThreadPool::Submit()` or `ThreadPool::Post()` concurrently with `ThreadPool::Stop()` on a pool configured in `ScheduleMode::kLockFreeChaseLev` or `ScheduleMode::kMutexWorkStealing`, accepted tasks can be permanently orphaned in a per-worker inbox (`deques_[idx]`) after every worker thread has exited and been joined by `Stop()`.

Observed consequences while the `ThreadPool` object remains alive:
- **Hanging futures / deadlock**: Every `std::future` returned by an orphaned `Submit()` call remains permanently unready (`wait_for(...) == std::future_status::timeout`) because `deques_[idx]` continues holding the `std::shared_ptr<std::packaged_task>`. Any caller awaiting `future.get()` before the `ThreadPool` is destroyed deadlocks indefinitely.
- **Silent loss of accepted tasks and corrupted pool accounting**: `pool.QueueSize()` remains non-zero after `Stop()` returns (and stays unchanged even after subsequent `Stop()` calls), `pool.GetStats().total_tasks_submitted` permanently exceeds `total_tasks_completed`, and the accepted task body never executes.
- **No self-recovery**: All worker threads have already exited and been joined, and subsequent `Stop()` calls are no-ops because `stopped_` is already `true`. Only destroying the `ThreadPool` (`~ThreadPool()`) frees `deques_`, dropping the unexecuted `Task` and breaking any awaiting `packaged_task` promise with `std::future_errc::broken_promise`.

`ScheduleMode::kGlobalQueue` is unaffected because `SubmitGlobalQueue()` re-checks `stopped_` under `global_queue_->mu`, the same mutex held by `Stop()`.

### Trigger scenario

Requires a `ThreadPool` constructed with `ScheduleMode::kLockFreeChaseLev` or `ScheduleMode::kMutexWorkStealing` (e.g., 2 worker threads) and concurrent external submission (`Submit()` or `Post()`) racing with `Stop()`:

1. The pool is running with `stopped_ == false`, empty deques/inboxes, and `pending_tasks_ == 0`.
2. An external producer thread calls `pool.Submit(fn)` (or `pool.Post(fn)`), passes the unlocked `stopped_.load(std::memory_order_acquire)` checks in `Submit()`/`Post()`, enters `SubmitChaseLev()` or `SubmitWorkStealing()`, and passes its unlocked `if (stopped_.load(std::memory_order_acquire)) return;` guard.
3. The producer is stalled or preempted before executing `pending_tasks_.fetch_add(1, std::memory_order_release)`.
4. Another thread calls `pool.Stop()`, acquires `stop_mutex_` and `global_queue_->mu`, sets `stopped_ = true`, unlocks `global_queue_->mu`, notifies `park_cv_`, and enters the `worker.join()` loop.
5. Every worker thread checks its own deque/inbox and peer queues, finds them empty, observes `stopped_.load(acquire) && pending_tasks_.load(acquire) == 0` with `!any_left`, breaks out of its loop, and exits.
6. `Stop()` finishes joining all workers and returns with `IsStopped() == true` and zero live workers.
7. The external producer resumes, increments `submitted_count_` and `pending_tasks_` to `1`, pushes the task (holding the `shared_ptr<packaged_task>`) into `deques_[idx]`, and calls `WakeOneWaiter()` with no live workers left to wake.

### Root cause

`ThreadPool::Stop()` (`src/thread_pool.cc:96-114` at `f2d2f59`; `src/thread_pool.cc:117-208`) only serializes its `stopped_` transition (`false -> true`) under `global_queue_->mu`, which `SubmitGlobalQueue()` acquires (`src/thread_pool.cc:135-148` at `f2d2f59`) but neither `SubmitWorkStealing()` (`src/thread_pool.cc:179-192` at `f2d2f59`; `src/thread_pool.cc:520-532`) nor `SubmitChaseLev()` (`src/thread_pool.cc:270-285` at `f2d2f59`; `src/thread_pool.cc:858-872`) acquires.

Both work-stealing submission functions perform an unsynchronized check-then-act sequence:
- Read `stopped_.load(std::memory_order_acquire)` (unlocked).
- Increment `submitted_count_` (and `round_robin_` in `SubmitWorkStealing`).
- Increment `pending_tasks_.fetch_add(1, std::memory_order_release)`.
- Push the task into `deques_[idx]->PushBottom(std::move(task))`.

Because workers in `WorkerLoopWorkStealing()` (`src/thread_pool.cc:240-246` at `f2d2f59`) and `WorkerLoopChaseLev()` (`src/thread_pool.cc:360-368` at `f2d2f59`) terminate as soon as `stopped_ == true && pending_tasks_ == 0 && !any_left`, there is a TOCTOU window between the producer's `stopped_` read and its `pending_tasks_.fetch_add(1)` update. Neither `SubmitWorkStealing()`/`SubmitChaseLev()` nor `Stop()` detects or drains a task pushed after all workers have exited.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/10 |
| Public API | 3/10 |
| Controlled timing | 0/10 |
| Public API | 6/10 |
| Public API | 17/20 |

- **Test path**: `repro/test_bugMC-1_submit_stop_orphan.cpp`
- **Method**: Level 0 (`Public API` only; no source modifications, no internal calls, default OS scheduling).
- **Exact compile and execution command** (final 20-trial affected-mode + 10-trial control run):

```bash
SRC=confirmation/shared-worktree
OUT=confirmation/MC-1
REPRO=repro/test_bugMC-1_submit_stop_orphan.cpp
LIBSTDCXX_DIR=$(dirname $(readlink -f $(g++ -print-file-name=libstdc++.so.6)))
g++ -std=c++17 -O3 -Wall -Wextra -pthread \
  -I"$SRC/include" "$SRC/src/ws_deque.cc" "$SRC/src/thread_pool.cc" "$REPRO" \
  -Wl,-rpath,"$LIBSTDCXX_DIR" -o "$OUT/test_bugMC-1_submit_stop_orphan" && \
timeout -k 10s 240s "$OUT/test_bugMC-1_submit_stop_orphan" 5 1500 48 8 < /dev/null | tee "$OUT/repro_final.log"
```

- **Decisive verbatim output** (exit code `0`; full log in `confirmation/MC-1/repro_final.log`):

```text
=== API=Submit() Mode=kLockFreeChaseLev (trials=5, max_rounds=1500, producers=48, workers=2, ops=8) ===
  [Trial 2/5] TRIGGERED at round=1433: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=18 completed=17 orphaned=1 hanging_futures=1 executed_among_hanging=0 broken_promise_after_pool_dtor=1
  [Trial 4/5] TRIGGERED at round=153: is_stopped=true QueueSize=3 (after 100ms+2nd Stop: 3) submitted=3 completed=0 orphaned=3 hanging_futures=3 executed_among_hanging=0 broken_promise_after_pool_dtor=3
  [Trial 5/5] TRIGGERED at round=780: is_stopped=true QueueSize=2 (after 100ms+2nd Stop: 2) submitted=35 completed=33 orphaned=2 hanging_futures=2 executed_among_hanging=0 broken_promise_after_pool_dtor=2
SUMMARY API=Submit() Mode=kLockFreeChaseLev: 3/5 trials reproduced

=== API=Submit() Mode=kMutexWorkStealing (trials=5, max_rounds=1500, producers=48, workers=2, ops=8) ===
  [Trial 1/5] TRIGGERED at round=1392: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=1 completed=0 orphaned=1 hanging_futures=1 executed_among_hanging=0 broken_promise_after_pool_dtor=1
  [Trial 2/5] TRIGGERED at round=727: is_stopped=true QueueSize=10 (after 100ms+2nd Stop: 10) submitted=10 completed=0 orphaned=10 hanging_futures=10 executed_among_hanging=0 broken_promise_after_pool_dtor=10
  [Trial 3/5] TRIGGERED at round=120: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=1 completed=0 orphaned=1 hanging_futures=1 executed_among_hanging=0 broken_promise_after_pool_dtor=1
  [Trial 5/5] TRIGGERED at round=155: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=6 completed=5 orphaned=1 hanging_futures=1 executed_among_hanging=0 broken_promise_after_pool_dtor=1
SUMMARY API=Submit() Mode=kMutexWorkStealing: 4/5 trials reproduced

=== API=Post() Mode=kLockFreeChaseLev (trials=5, max_rounds=1500, producers=48, workers=2, ops=8) ===
  [Trial 1/5] TRIGGERED at round=220: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=27 completed=26 orphaned=1
  [Trial 2/5] TRIGGERED at round=412: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=41 completed=40 orphaned=1
  [Trial 3/5] TRIGGERED at round=307: is_stopped=true QueueSize=2 (after 100ms+2nd Stop: 2) submitted=39 completed=37 orphaned=2
  [Trial 4/5] TRIGGERED at round=492: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=39 completed=38 orphaned=1
  [Trial 5/5] TRIGGERED at round=557: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=34 completed=33 orphaned=1
SUMMARY API=Post() Mode=kLockFreeChaseLev: 5/5 trials reproduced

=== API=Post() Mode=kMutexWorkStealing (trials=5, max_rounds=1500, producers=48, workers=2, ops=8) ===
  [Trial 1/5] TRIGGERED at round=54: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=25 completed=24 orphaned=1
  [Trial 2/5] TRIGGERED at round=501: is_stopped=true QueueSize=4 (after 100ms+2nd Stop: 4) submitted=27 completed=23 orphaned=4
  [Trial 3/5] TRIGGERED at round=204: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=34 completed=33 orphaned=1
  [Trial 4/5] TRIGGERED at round=175: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=47 completed=46 orphaned=1
  [Trial 5/5] TRIGGERED at round=131: is_stopped=true QueueSize=1 (after 100ms+2nd Stop: 1) submitted=1 completed=0 orphaned=1
SUMMARY API=Post() Mode=kMutexWorkStealing: 5/5 trials reproduced

FINAL: Submit[ChaseLev=3/5, MutexWS=4/5, GlobalQueue(ctrl)=0/5] Post[ChaseLev=5/5, MutexWS=5/5, GlobalQueue(ctrl)=0/5]
```

- **Observed vs. expected**:
  - **Expected**: Every task submitted while racing with `Stop()` is either cleanly rejected (returning an immediately-ready `std::future` with an exception) or completely executed before `Stop()` returns, leaving `QueueSize() == 0`, `submitted == completed`, and every returned future immediately ready (as asserted by `SubmissionRacingWithStopResolvesEveryFuture` in `tests/test_thread_pool.cc:196-217`).
  - **Observed**: Up to 10 accepted tasks remained in `deques_[idx]` (`QueueSize` unchanged after 100 ms and a second `Stop()`), `executed_among_hanging == 0`, their `Submit()` futures stayed in `timeout` until `~ThreadPool()` destroyed `deques_` and triggered `broken_promise`.
- **Negative control**: `ScheduleMode::kGlobalQueue` recorded `0/5` on `Submit()` and `0/5` on `Post()` in the same run (and `0/5` in every earlier batch), confirming that locking `stopped_` against enqueue eliminates the race.

### Suggested fix

Use a lock-free protocol or shared/reader lock (e.g., `std::shared_mutex` or an atomic in-flight-submitter counter / combined state word with a stop bit) to serialize `Stop()`'s transition against external submission entry in `SubmitWorkStealing()` and `SubmitChaseLev()`:

1. **Zero-lock hot path option (atomic state/counter)**: Combine `stopped` (high bit) and `in_flight_external_submits` (low bits) into one `std::atomic<uint64_t>` (or increment `pending_tasks_` optimistically *before* checking `stopped_`, and if `stopped_.load(std::memory_order_seq_cst)` is then observed true, decrement `pending_tasks_` and reject without pushing — paired with `stopped_.exchange(true, std::memory_order_seq_cst)` in `Stop()` and a `seq_cst` read of `pending_tasks_` before worker exit).
   - Specifically, with the optimistic `pending_tasks_` protocol (Dekker ordering):
     - Producer does `pending_tasks_.fetch_add(1, std::memory_order_seq_cst)`, then checks `stopped_.load(std::memory_order_seq_cst)`. If stopped, it executes `pending_tasks_.fetch_sub(1, std::memory_order_release)` and returns without pushing (dropping the `Task` immediately so any `packaged_task` promise resolves instead of hanging). Otherwise it increments `submitted_count_`, pushes into `deques_[idx]`, and calls `WakeOneWaiter()`.
     - `Stop()` stores `stopped_.exchange(true, std::memory_order_seq_cst)` (which synchronizes with workers), and workers perform a `seq_cst` check of `pending_tasks_ == 0` after observing `stopped_ == true`. Because every accepted producer incremented `pending_tasks_` before `stopped_` was observed false, no worker can exit while an accepted producer has not yet pushed and completed its task.
2. **Alternative (`std::shared_mutex`)**: External `SubmitWorkStealing()`/`SubmitChaseLev()` take a `shared_lock` while checking `stopped_` and incrementing `pending_tasks_` (or pushing), and `Stop()` takes an exclusive `unique_lock` when setting `stopped_ = true`.

This suggested fix has **not** been tested on the source tree (read-only shared worktree).

## Bug 2: Submit() -> Post() Stop Race Resolves Future with broken_promise Instead of std::runtime_error

**Prior report** · Partly reported

**Location**: `include/wstp/thread_pool.h:160-231` (baseline `HEAD` lines 125–160), `src/thread_pool.cc:274-285` (baseline `HEAD` lines 123–126, 136–144, 179–182, 270–273)

### Impact

A caller invoking `ThreadPool::Submit()` concurrently with `ThreadPool::Stop()` (or `~ThreadPool()`) can receive a `std::future` that throws `std::future_error` (`std::future_errc::broken_promise`, `what() = "std::future_error: Broken promise"`) on `future.get()` instead of either returning the task's result or throwing `std::runtime_error("cannot submit to stopped pool")`.

Because `std::future_error` derives from `std::logic_error` rather than `std::runtime_error`, it bypasses `catch (const std::runtime_error&)` handlers written against the documented shutdown contract (`DESIGN.md:24`, `README.md:222`). The broken-promise state is permanent and unrecoverable for that future, affects both `Submit(F&&)` and `Submit(F&&, Args&&...)`, occurs for both external callers and worker threads performing recursive submissions, and affects all three scheduling backends (`kGlobalQueue`, `kMutexWorkStealing`, and `kLockFreeChaseLev`).

### Trigger scenario

Configuration: Any `wstp::ThreadPool` (`kGlobalQueue`, `kMutexWorkStealing`, or `kLockFreeChaseLev`), with at least one worker thread.

1. **Thread A (external caller or worker task)** calls `pool.Submit(fn)` (or `pool.Submit(fn, args...)`). It reads `stopped_.load(std::memory_order_acquire)` and observes `false`.
2. **Thread A** allocates `std::make_shared<std::packaged_task<R()>>(...)` and obtains `std::future<R> future = task->get_future()`.
3. **Thread B** calls `pool.Stop()`, acquires `stop_mutex_` and `global_queue_->mu`, and sets `stopped_` from `false` to `true` via `compare_exchange_strong`.
4. **Thread A** calls `Post([task]() { (*task)(); })`. Either `Post()` itself or the dispatched backend (`SubmitGlobalQueue()`, `SubmitWorkStealing()`, or `SubmitChaseLev()`) loads `stopped_ == true` and returns `void` without enqueuing or invoking `task`.
5. Returning from `Post()` and `Submit()` destroys the only `std::shared_ptr<std::packaged_task>` holding the uninvoked task, which stores `std::future_errc::broken_promise` into the future's shared state.
6. **Thread A** calls `future.get()`, throwing `std::future_error: Broken promise`, which escapes any `catch (const std::runtime_error&)` handler.

### Root cause

In baseline `HEAD` (`f2d2f59`, identical to the non-traced `#else` path in `shared-worktree`), both `ThreadPool::Submit()` overloads perform an unsynchronized pre-check of `stopped_` and then delegate to the `void`-returning `Post()` API:

- `include/wstp/thread_pool.h:160-178` (`HEAD:125-140`) and `include/wstp/thread_pool.h:211-231` (`HEAD:143-160`): check `stopped_.load(std::memory_order_acquire)` unlocked to return a `std::promise` populated with `std::runtime_error("cannot submit to stopped pool")`, then allocate `std::shared_ptr<PackagedTask>`, call `Post([task]() { (*task)(); })`, and return `future`.
- `src/thread_pool.cc:274-285` (`HEAD:123-134`): `Post(Task task)` takes `task` by value, re-checks `stopped_.load(std::memory_order_acquire)`, and returns `void` on `true`, silently dropping `task`.
- `src/thread_pool.cc:352-360` (`HEAD:136-144`, `SubmitGlobalQueue`), `src/thread_pool.cc:520-522` (`HEAD:179-182`, `SubmitWorkStealing`), and `src/thread_pool.cc:858-860` (`HEAD:270-273`, `SubmitChaseLev`): each backend also re-checks `stopped_` (under `global_queue_->mu` in `SubmitGlobalQueue`, unlocked in the work-stealing backends) and returns `void`, again silently dropping `task`.

Because `Submit()` performs heap allocation (`std::make_shared<PackagedTask>`) and `std::function` construction between its unlocked `stopped_` check and `Post()` / `Submit*()`, there is a wide race window with `Stop()`. Once `Post()` returns `void` without reporting rejection, `Submit()` has no way to fulfill the future with `std::runtime_error`, and destroying the uninvoked `std::packaged_task` sets `std::future_errc::broken_promise`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 165/180 |

- **Test path**: `repro/test_bugMC-2_submit_stop_broken_promise.sh`
- **Method**: Level 0 (`Public API`) — unmodified source from `shared-worktree` compiled without `-DWSTP_TLA_TRACE`, calling only public `wstp::ThreadPool::Submit()` and `wstp::ThreadPool::Stop()` with no delays, hooks, or source edits.
- **Exact command**:
  ```bash
  timeout -k 10s 2m bash repro/test_bugMC-2_submit_stop_broken_promise.sh < /dev/null 2>&1 | tee confirmation/MC-2/repro_level0.log; echo "EXIT_CODE=${PIPESTATUS[0]}"
  ```
- **Decisive verbatim output** (full log at `confirmation/MC-2/repro_level0.log`):
  ```text
  === Negative Control: Sequential Submit before/after Stop() ===
  [CONTROL][kGlobalQueue] ok=2 runtime_error=2 broken_promise=0 other=0
  [CONTROL][kMutexWorkStealing] ok=2 runtime_error=2 broken_promise=0 other=0
  [CONTROL][kLockFreeChaseLev] ok=2 runtime_error=2 broken_promise=0 other=0

  === Level 0 (Public API): External Concurrent Submit() vs Stop() ===
  [LEVEL0][kGlobalQueue][Submit(f)] triggered_trials=19/20 ok=1348 runtime_error=158606 broken_promise=46 escaped_runtime_catch=46 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")
  [LEVEL0][kGlobalQueue][Submit(f,args...)] triggered_trials=19/20 ok=1747 runtime_error=158208 broken_promise=45 escaped_runtime_catch=45 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")
  [LEVEL0][kMutexWorkStealing][Submit(f)] triggered_trials=20/20 ok=1378 runtime_error=158564 broken_promise=58 escaped_runtime_catch=58 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")
  [LEVEL0][kMutexWorkStealing][Submit(f,args...)] triggered_trials=17/20 ok=1320 runtime_error=158638 broken_promise=42 escaped_runtime_catch=42 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")
  [LEVEL0][kLockFreeChaseLev][Submit(f)] triggered_trials=18/20 ok=1367 runtime_error=158591 broken_promise=42 escaped_runtime_catch=42 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")
  [LEVEL0][kLockFreeChaseLev][Submit(f,args...)] triggered_trials=19/20 ok=10445 runtime_error=149513 broken_promise=42 escaped_runtime_catch=42 other=0
    sample std::future_error: what="std::future_error: Broken promise" code=4 ("Broken promise")

  === Level 0 (Public API): Worker Recursive Submit() vs External Stop() ===
  [LEVEL0-RECURSIVE][kGlobalQueue] triggered_trials=19/20 ok=1 runtime_error=39980 broken_promise=19 escaped_runtime_catch=19 other=0
  [LEVEL0-RECURSIVE][kMutexWorkStealing] triggered_trials=15/20 ok=5 runtime_error=39980 broken_promise=15 escaped_runtime_catch=15 other=0
  [LEVEL0-RECURSIVE][kLockFreeChaseLev] triggered_trials=19/20 ok=1 runtime_error=39980 broken_promise=19 escaped_runtime_catch=19 other=0

  RESULT: BUG REPRODUCED (total broken_promise futures = 328 across 6/6 external batches)
  EXIT_CODE=1
  ```
- **Observed vs. expected**:
  - *Negative control* (sequential `Submit()` before/after `Stop()`): all pre-stop futures returned `42` and all post-stop futures threw `std::runtime_error` (`broken_promise=0`).
  - *Concurrent runs*: 165/180 trials (112/120 external across all 3 modes × 2 overloads, plus 53/60 recursive worker submits across all 3 modes) produced 328 futures throwing `std::future_error: Broken promise` (`code=4`) while the `ThreadPool` was still alive, and all 328 escaped `catch (const std::runtime_error&)`. Expected behavior per `DESIGN.md:24` and `README.md:222` is that every submitted future either produces the callable's return value or throws `std::runtime_error("cannot submit to stopped pool")`.

### Suggested fix

Add an internal boolean-returning enqueue helper (e.g., `bool TryPost(Task task)` delegating to `bool SubmitGlobalQueue(Task)`, `bool SubmitWorkStealing(Task)`, and `bool SubmitChaseLev(Task)`) that returns `false` whenever the task is rejected due to `stopped_` being `true` (and have public `Post()` simply call `(void)TryPost(std::move(task))`). In both `ThreadPool::Submit()` overloads, check the return value of `TryPost(...)`: if it returns `false`, return a `std::future` populated with `std::make_exception_ptr(std::runtime_error("cannot submit to stopped pool"))` instead of returning the abandoned `packaged_task`'s future. (Not tested in this read-only worktree.)

## Bug 3: Idle-Worker Unyielding park_mutex_ Spin Storm When pending_tasks_ > 0 or stopped_

**Location**: `src/thread_pool.cc:248-266`, `src/thread_pool.cc:370-388`

### Impact

In both `ScheduleMode::kMutexWorkStealing` and `ScheduleMode::kLockFreeChaseLev`, whenever fewer than `num_threads_` tasks are executing (even a single task) or `Stop()` is draining in-flight tasks, all `N - 1` idle workers lock into an unyielding 100% CPU tight-spin loop for the entire duration of the executing task(s), hammering every `WSDeque::mutex_` and the global `park_mutex_` on every iteration without calling `std::this_thread::yield()` or parking.

Observed live consequences on an 8-thread pool running a single 150 ms CPU-bound task (pure non-blocking compute) or draining that task during `Stop()`:
- **~7.5x CPU burn**: Process CPU usage reaches **1,099–1,151 ms** within 150 ms wall time (**7.32x–7.67x** active CPU cores) instead of ~150 ms (**1.00x** core in `kGlobalQueue`), with `1.1–2.5 million` mutex-acquiring `steal_attempts` per 150 ms while `idle_spins` stays frozen at `<= 16 * (N - 1)` (`112`) and `park_count` stays `0` during drain.
- **2.8x–3.5x task wall-clock slowdown under core sharing**: Running the same single fixed-work task on an 8-thread pool pinned to 2 CPU cores (`taskset -c 0,1`) increases caller `future.get()` latency from **275.14 ms** (`kGlobalQueue`) to **768.48 ms** (`kMutexWorkStealing`, up to 1006.58 ms) and **956.10 ms** (`kLockFreeChaseLev`, up to 1019.66 ms) because 7 unyielding idle workers starve the 1 executing worker.
- **~150x–164x `QueueSize()` contention latency**: Concurrent `pool.QueueSize()` calls slow from **0.02 us/call** (`kGlobalQueue`) to **3.29 us/call** (`kMutexWorkStealing`) and **3.04 us/call** (`kLockFreeChaseLev`) while idle workers hammer every `WSDeque::mutex_`.

The pool recovers only once all in-flight tasks complete and `pending_tasks_` drops back to `0` (and `!stopped_`); no guard or backoff mitigates the spin storm while any task remains in flight or during shutdown drain.

### Trigger scenario

Required configuration: `ThreadPool(N, ScheduleMode::kMutexWorkStealing)` or `ThreadPool(N, ScheduleMode::kLockFreeChaseLev)` with `N >= 2` (tested with `N = 8`).

**Path A — In-flight task (`pending_tasks_ > 0` while all deques are empty):**
1. Caller submits 1 task (e.g., a 150 ms pure CPU-bound task) via `pool.Submit(...)` or `pool.Post(...)`. `SubmitWorkStealing` / `SubmitChaseLev` increments `pending_tasks_` to `1` and pushes the task.
2. Worker 0 pops and executes `task()`. All deques are now empty, while `pending_tasks_` remains `1` until `task()` returns.
3. Within 200 us, any parked idle workers wake from `park_cv_.wait_for(..., 200us, ...)`, find all deques empty, and execute 16 empty rounds (`empty_rounds` = `1..16`), incrementing `idle_spins` and calling `std::this_thread::yield()`.
4. On round 17 (`++empty_rounds == 17 > 16`), each idle worker acquires `park_mutex_`, observes `pending_tasks_ > 0`, and executes `continue;` — bypassing `park_cv_.wait_for(...)` and bypassing `empty_rounds = 0;`.
5. On every subsequent iteration (`empty_rounds` = `18, 19, ...`), `++empty_rounds <= 16` is permanently false. All `N - 1` idle workers tight-spin without yielding or parking, locking `my_deque`, every peer's `deques_[victim]`, and `park_mutex_` on every iteration until Worker 0 finishes `task()`.

**Path B — Shutdown drain (`stopped_ == true` while any task is executing):**
1. Worker 0 is executing an in-flight task (`pending_tasks_ == 1`, all deques empty).
2. Caller invokes `pool.Stop()`, which sets `stopped_ = true`, notifies `park_cv_`, and blocks in `worker.join()`.
3. Idle workers cannot exit at `if (stopped_ && pending_tasks_ == 0)` because `pending_tasks_ == 1`. After 16 yields, they hit `if (pending_tasks_ > 0 || stopped_) continue;`, bypass `empty_rounds = 0;`, and tight-spin at 100% CPU for the entire shutdown drain.

### Root cause

In both `ThreadPool::WorkerLoopWorkStealing` (`src/thread_pool.cc`, `HEAD` lines 248–266; `#else` lines 769–788 in `shared-worktree`) and `ThreadPool::WorkerLoopChaseLev` (`HEAD` lines 370–388; `#else` lines 1151–1170 in `shared-worktree`):

```cpp
if (++empty_rounds <= 16) {
    stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
    std::this_thread::yield();
    continue;
}

std::unique_lock lock(park_mutex_);
if (pending_tasks_.load(std::memory_order_acquire) > 0 ||
    stopped_.load(std::memory_order_acquire)) {
    continue;
}
waiting_workers_.fetch_add(1, std::memory_order_acq_rel);
stats.park_count.fetch_add(1, std::memory_order_relaxed);
park_cv_.wait_for(lock, std::chrono::microseconds(200), [this]() {
    return pending_tasks_.load(std::memory_order_acquire) > 0 ||
           stopped_.load(std::memory_order_acquire);
});
waiting_workers_.fetch_sub(1, std::memory_order_acq_rel);
empty_rounds = 0;
```

Two interacting defects cause the spin storm:
1. **`pending_tasks_` counts executing tasks, not only queued tasks**: `pending_tasks_` is incremented before push (`HEAD:189,275`) and decremented only *after* `task()` returns (`HEAD:213,235,312,323,355`). Thus any single running task keeps `pending_tasks_ > 0` even when all deques are completely empty, preventing idle workers from parking. Likewise, during `Stop()` drain, `stopped_ == true` unconditionally prevents parking even while idle workers must wait for in-flight tasks to finish.
2. **Early `continue;` bypasses `empty_rounds = 0;` and omits any yield/backoff**: When `pending_tasks_ > 0 || stopped_` triggers `continue;` (`HEAD:257,379`), execution jumps back to the top of `while (true)` without resetting `empty_rounds = 0` and without calling `std::this_thread::yield()` or sleeping. Because `empty_rounds` is now `>= 17`, `if (++empty_rounds <= 16)` is permanently skipped on every future empty round, turning the backoff loop into an unthrottled tight spin that repeatedly locks `WSDeque::mutex_` (`src/ws_deque.cc:52,77`) across all `N` deques plus the single global `park_mutex_` (`HEAD:254,376`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |

(20/20 across affected work-stealing configurations: 5/5 in-flight + 5/5 `Stop()` drain in `kMutexWorkStealing`, and 5/5 in-flight + 5/5 `Stop()` drain in `kLockFreeChaseLev`. Negative control `kGlobalQueue` triggered 0/5 in-flight and 0/5 `Stop()` drain.)

- **Test file**: `repro/test_bugMC-4_idle_spin_storm.cpp`
- **Method**: Level 0 (`Public API` only; compiled against unmodified `#else` production paths of `src/thread_pool.cc` and `src/ws_deque.cc`, no source modifications).
- **Exact compile & run commands**:
```bash
REPO=confirmation/shared-worktree
WORKDIR=confirmation/MC-4
REPRO=repro/test_bugMC-4_idle_spin_storm.cpp
LIBSTDCXX_DIR=$(dirname $(readlink -f $(g++ -print-file-name=libstdc++.so.6)))

timeout -k 10s 2m g++ -std=c++17 -O3 -Wall -Wextra -pthread \
  -I"$REPO/include" \
  "$REPO/src/ws_deque.cc" "$REPO/src/thread_pool.cc" "$REPRO" \
  -Wl,-rpath,"$LIBSTDCXX_DIR" \
  -o "$WORKDIR/test_bugMC-4_idle_spin_storm" < /dev/null

timeout -k 10s 2m "$WORKDIR/test_bugMC-4_idle_spin_storm" < /dev/null | tee "$WORKDIR/repro.log"

timeout -k 10s 2m taskset -c 0,1 "$WORKDIR/test_bugMC-4_idle_spin_storm" --fixed-work < /dev/null | tee "$WORKDIR/repro_fixed_work.log"
```

- **Decisive verbatim output** (from `confirmation/MC-4/repro.log`):
```text
=== Scenario A: In-flight single task (pending_tasks_=1, empty deques, N=8, 150ms) ===
  kGlobalQueue         trial=1 wall=150.1ms cpu=150.1ms cores=1.00x steal_attempts=0 idle_spins=0 park_count=1 storm=NO
  -> kGlobalQueue         triggered: 0/5
  kMutexWorkStealing   trial=1 wall=150.0ms cpu=1122.7ms cores=7.48x steal_attempts=1758178 idle_spins=131 park_count=3 storm=YES
  -> kMutexWorkStealing   triggered: 5/5
  kLockFreeChaseLev    trial=1 wall=150.0ms cpu=1138.8ms cores=7.59x steal_attempts=1836021 idle_spins=125 park_count=4 storm=YES
  -> kLockFreeChaseLev    triggered: 5/5

=== Scenario B: Stop() draining single task (stopped_=true, pending_tasks_=1, N=8, 150ms) ===
  kGlobalQueue         trial=1 wall=150.1ms cpu=150.3ms cores=1.00x steal_attempts=0 idle_spins=0 park_count=0 storm=NO
  -> kGlobalQueue         triggered: 0/5
  kMutexWorkStealing   trial=1 wall=150.1ms cpu=1134.0ms cores=7.56x steal_attempts=1776124 idle_spins=112 park_count=0 storm=YES
  kMutexWorkStealing   trial=3 wall=150.2ms cpu=1141.4ms cores=7.60x steal_attempts=2191063 idle_spins=96 park_count=0 storm=YES
  -> kMutexWorkStealing   triggered: 5/5
  kLockFreeChaseLev    trial=2 wall=150.1ms cpu=1135.3ms cores=7.56x steal_attempts=2431688 idle_spins=112 park_count=0 storm=YES
  kLockFreeChaseLev    trial=4 wall=150.1ms cpu=1099.4ms cores=7.32x steal_attempts=2471616 idle_spins=112 park_count=0 storm=YES
  -> kLockFreeChaseLev    triggered: 5/5

=== Scenario C: Caller QueueSize() latency under idle-worker mutex hammering (N=8) ===
  kGlobalQueue         avg QueueSize() latency = 0.02 us/call
  kMutexWorkStealing   avg QueueSize() latency = 3.29 us/call
  kLockFreeChaseLev    avg QueueSize() latency = 3.04 us/call

=== Summary ===
In-flight spin storm: GlobalQueue(control)=0/5, MutexWS=5/5, ChaseLev=5/5
Stop-drain spin storm: GlobalQueue(control)=0/5, MutexWS=5/5, ChaseLev=5/5
RESULT: BUG_REPRODUCED
```

- **Decisive verbatim output under 2-core CPU limit** (from `confirmation/MC-4/repro_fixed_work.log`):
```text
=== Fixed-Work Single-Task Wall Latency (N=8 threads, 80000000 iters) ===
  kGlobalQueue         mean_wall=275.14 ms
  kMutexWorkStealing   mean_wall=768.48 ms
  kLockFreeChaseLev    mean_wall=956.10 ms
```

- **Observed vs expected**: Expected idle workers to park (or yield/back off with minimal CPU overhead, ~1.0x core for 1 running task, as in the `kGlobalQueue` control). Observed all 7 idle workers stop yielding after `idle_spins == 112` (`7 * 16`), never park (`park_count == 0` during drain), burn ~7.5x CPU cores, execute 1.7–2.5 million steal attempts in 150 ms, slow `QueueSize()` by ~150x–164x, and slow single-task `future.get()` wall latency by 2.8x–3.5x on 2 cores.

### Suggested fix

1. **Separate queued-task count from in-flight count** (e.g., maintain `queued_tasks_` incremented on push and decremented immediately upon pop/steal before `task()` executes, keeping `pending_tasks_` for shutdown drain completion), and gate `park_cv_` wake/park checks on `queued_tasks_ > 0` (plus a shutdown exit condition when `stopped_ && pending_tasks_ == 0`) so idle workers can actually park on `park_cv_` while other workers execute long tasks or while `Stop()` drains an in-flight task with empty queues.
2. **Always reset `empty_rounds = 0;` and back off on early park-check abort**: On the `if (...) continue;` branch inside `WorkerLoopWorkStealing` (`src/thread_pool.cc:255-258`) and `WorkerLoopChaseLev` (`src/thread_pool.cc:377-380`), reset `empty_rounds = 0;` (and unlock `park_mutex_` before calling `std::this_thread::yield()` or a short bounded wait when `queued_tasks_ == 0`) so workers can never permanently bypass the yield backoff loop.

Status of fix: **Not tested** (the target worktree is read-only).

## Bug 4: Missing pending_tasks_ Rollback When PushBottom() Throws Permanently Wedges Stop()

**Conditions** · Requires transient memory exhaustion or capacity overflow during a work-stealing push with the exception caught

**Location**: `src/thread_pool.cc:188-190, 274-283`, `src/ws_deque.cc:21-24`, `include/wstp/lockfree_ws_deque.h:55, 151-155`

### Impact

In both `ScheduleMode::kMutexWorkStealing` and `ScheduleMode::kLockFreeChaseLev`, if any call to `ThreadPool::Post()` or `ThreadPool::Submit()` fails with `std::bad_alloc` (or `std::length_error`) inside `WSDeque::PushBottom()` or `LockFreeWSDeque::PushBottom()` and the caller catches the exception, the pool's internal `pending_tasks_` counter is permanently leaked by `+1` while no task is enqueued. Even after memory pressure subsides and every accepted task drains to `QueueSize() == 0`, worker threads can never exit their shutdown check and instead spin continuously at 100% CPU without parking or yielding. Every subsequent call to `ThreadPool::Stop()` or pool destruction (`~ThreadPool()`) deadlocks permanently in `worker.join()` with no recovery.

Observed harm: permanent shutdown deadlock (`Stop()` never returns) and unbounded 100% CPU busy-spinning by all worker threads once `Stop()` is called, plus permanent drift between `GetStats().total_tasks_submitted` and `total_tasks_completed`. `ScheduleMode::kGlobalQueue` is not affected because `SubmitGlobalQueue()` pushes to the queue before incrementing `pending_tasks_`.

### Trigger scenario

Required configuration: `wstp::ThreadPool` in `ScheduleMode::kMutexWorkStealing` or `ScheduleMode::kLockFreeChaseLev` (any `num_threads >= 1`; `num_threads = 2` used below) under transient memory pressure (e.g., container/cgroup limit or `RLIMIT_AS`).

1. Workers are busy executing existing tasks while external or recursive calls to `Post()` / `Submit()` fill a deque up to its current capacity (or in `kLockFreeChaseLev`, a worker recursively submits via `Post()` / `Submit()`).
2. A transient memory limit prevents the next allocation inside `WSDeque::PushBottom()` (`std::vector<Task> grown(capacity_ * 2)`) or `LockFreeWSDeque::PushBottom()` (`new Task(...)` or `Grow()`'s `new CircularArray(old->capacity * 2)` / `retired_.push_back(old)`).
3. `SubmitWorkStealing()` or `SubmitChaseLev()` increments `submitted_count_` and `pending_tasks_` before calling `PushBottom()`, which throws `std::bad_alloc`.
4. The caller (external producer or worker task) catches `std::bad_alloc`. Memory pressure subsides and all actually enqueued tasks run to completion (`QueueSize() == 0`).
5. The caller invokes `pool.Stop()` (or destroys `pool`). `stopped_` becomes `true`, but `pending_tasks_` remains `>= 1` forever.
6. Every worker fails `stopped_ && pending_tasks_ == 0`, skips parking because `pending_tasks_ > 0 || stopped_`, stops yielding once `empty_rounds > 16`, and spins forever while `Stop()` blocks indefinitely in `worker.join()`.

### Root cause

In `src/thread_pool.cc` (`HEAD` `f2d2f59`; corresponding to the `#else` non-traced branches in the checkout):

- `ThreadPool::SubmitWorkStealing()` (`src/thread_pool.cc:188-190` in `HEAD`; lines `528-530` in worktree) increments `submitted_count_` and `pending_tasks_` before calling `deques_[idx]->PushBottom(std::move(task))` with no `try/catch` or RAII rollback:
  ```cpp
  submitted_count_.fetch_add(1, std::memory_order_relaxed);
  pending_tasks_.fetch_add(1, std::memory_order_release);
  deques_[idx]->PushBottom(std::move(task));
  ```
- `ThreadPool::SubmitChaseLev()` (`src/thread_pool.cc:274-283` in `HEAD`; lines `861-870` in worktree) does the same before calling either `lf_deques_[g_tls_worker_id]->PushBottom(std::move(task))` (worker-local path) or `deques_[idx]->PushBottom(std::move(task))` (external inbox path).
- Both `PushBottom()` implementations can throw before publishing the task:
  - `WSDeque::PushBottom()` (`src/ws_deque.cc`, `HEAD` lines `21-24`, worktree lines `24-28`) throws `std::length_error` on capacity overflow and `std::bad_alloc` when `std::vector<Task> grown(capacity_ * 2)` fails to allocate.
  - `LockFreeWSDeque::PushBottom()` (`include/wstp/lockfree_ws_deque.h`, `HEAD` lines `55, 151-155`, worktree lines `114, 412-416`) allocates `new Task(std::move(task))` on every push and allocates `new CircularArray(old->capacity * 2)` plus `retired_.push_back(old)` in `Grow()`, each capable of throwing `std::bad_alloc`. (If `Grow()` throws, the raw `ptr` allocated on line 55 is also leaked.)
- `pending_tasks_` is only ever decremented when a worker completes a dequeued task (`src/thread_pool.cc:213, 235, 312, 323, 355` in `HEAD`).
- Both `WorkerLoopWorkStealing()` (`src/thread_pool.cc:240-258` in `HEAD`) and `WorkerLoopChaseLev()` (`src/thread_pool.cc:360-380` in `HEAD`) exit only when `stopped_ && pending_tasks_ == 0`. With `pending_tasks_ >= 1` permanently, workers never break out of the loop, never park (the pre-park check `pending_tasks_ > 0 || stopped_` triggers `continue`), and stop yielding after `empty_rounds` exceeds 16. `ThreadPool::Stop()` (`src/thread_pool.cc:108-112` in `HEAD`) blocks forever in `worker.join()`.
- By contrast, `SubmitGlobalQueue()` (`src/thread_pool.cc:145-147` in `HEAD`) calls `global_queue_->queue.push(std::move(task))` *before* incrementing `submitted_count_` and `pending_tasks_`, avoiding the leak.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |

- **Test path**: `repro/test_bugMC-6_push_throw_stop_deadlock.sh`
- **Method**: Level 0 (`Public API`) — pure black-box execution using only public `ThreadPool` APIs (`Post`, `Submit`, `Stop`, `IsStopped`, `QueueSize`, `GetStats`) and OS `setrlimit(RLIMIT_AS, ...)` to induce transient allocation failure in `PushBottom()`, compiled against unmodified sources without `-DWSTP_TLA_TRACE`.
- **Source modifications**: None.
- **Exact command**:
  ```bash
  timeout -k 10s 120s bash repro/test_bugMC-6_push_throw_stop_deadlock.sh < /dev/null 2>&1 | tee confirmation/MC-6/repro.log
  ```
- **Per-path breakdown** (5 trials per path, 20/20 total):
  - `MutexWS_External_Post_OOM`: 5/5 deadlocked
  - `MutexWS_External_Submit_OOM`: 5/5 deadlocked
  - `ChaseLev_External_Post_OOM`: 5/5 deadlocked
  - `ChaseLev_WorkerRecursive_Post_OOM`: 5/5 deadlocked
- **Key verbatim output** (from Trial 1 and Summary in `confirmation/MC-6/repro.log`):
  ```text
  --- Trial 1/5 ---
  [MutexWS_External_Post_OOM] after OOM-capped Post(): caught_bad_alloc=1 (VmSize_before=163896 KiB)
  [MutexWS_External_Post_OOM] pre-Stop: QueueSize=0 completed=16386 submitted=16387 (expected_no_leak=16386)
  [MutexWS_External_Post_OOM] DEADLOCK_OBSERVED after 1000ms (5000x 200us park timeout): Stop_returned=0 IsStopped=1->1 QueueSize=0->0 submitted=16387 completed=16386 (leak=1) steal_attempts=1054987->5110533 (+4055546) idle_spins_delta=0 park_count_delta=0
  [MutexWS_External_Submit_OOM] after OOM-capped Submit(): caught_bad_alloc=1 (VmSize_before=163896 KiB)
  [MutexWS_External_Submit_OOM] pre-Stop: QueueSize=0 completed=16386 submitted=16387 (expected_no_leak=16386)
  [MutexWS_External_Submit_OOM] DEADLOCK_OBSERVED after 1000ms (5000x 200us park timeout): Stop_returned=0 IsStopped=1->1 QueueSize=0->0 submitted=16387 completed=16386 (leak=1) steal_attempts=1047438->5061167 (+4013729) idle_spins_delta=0 park_count_delta=0
  [ChaseLev_External_Post_OOM] after OOM-capped Post(): caught_bad_alloc=1 (VmSize_before=163912 KiB)
  [ChaseLev_External_Post_OOM] pre-Stop: QueueSize=0 completed=16386 submitted=16387 (expected_no_leak=16386)
  [ChaseLev_External_Post_OOM] DEADLOCK_OBSERVED after 1000ms (5000x 200us park timeout): Stop_returned=0 IsStopped=1->1 QueueSize=0->0 submitted=16387 completed=16386 (leak=1) steal_attempts=841747->4062258 (+3220511) idle_spins_delta=0 park_count_delta=0
  [ChaseLev_WorkerRecursive_Post_OOM] after worker-local recursive Post() under RLIMIT_AS: caught_bad_alloc=1 enqueued=1048575 (VmSize_before=163308 KiB)
  [ChaseLev_WorkerRecursive_Post_OOM] pre-Stop: QueueSize=0 completed=1048577 submitted=1048578 (expected_no_leak=1048577)
  [ChaseLev_WorkerRecursive_Post_OOM] DEADLOCK_OBSERVED after 1000ms (5000x 200us park timeout): Stop_returned=0 IsStopped=1->1 QueueSize=0->0 submitted=1048578 completed=1048577 (leak=1) steal_attempts=1122605->4207740 (+3085135) idle_spins_delta=0 park_count_delta=0
  ...
  === Summary ===
  MutexWS_External_Post_OOM:         5/5 deadlocked
  MutexWS_External_Submit_OOM:       5/5 deadlocked
  ChaseLev_External_Post_OOM:        5/5 deadlocked
  ChaseLev_WorkerRecursive_Post_OOM: 5/5 deadlocked
  Control_MutexWS_NoOOM:             PASS (Stop returned) (code=20)
  Control_ChaseLev_NoOOM:            PASS (Stop returned) (code=20)
  Control_GlobalQueue_OOM:           PASS (Stop returned) (code=20)
  ```
- **Observed vs expected behavior**: After catching `std::bad_alloc` and draining all accepted tasks (`QueueSize == 0`, `completed == enqueued`), `Stop()` should return cleanly within milliseconds. Instead, `Stop()` remains blocked after 1000 ms (5,000× the 200 µs worker park timeout) while `IsStopped() == true`, `QueueSize() == 0`, `submitted - completed == 1`, and worker threads continue actively executing their loop (`steal_attempts` increases by 1.7M–5.0M in 800 ms, with `idle_spins_delta == 0` and `park_count_delta == 0`).
- **Negative controls**:
  - `Control_MutexWS_NoOOM`: identical workload without `RLIMIT_AS` — `Stop()` returned in `1ms` (`submitted=16386, completed=16386`).
  - `Control_ChaseLev_NoOOM`: identical workload without `RLIMIT_AS` — `Stop()` returned in `1ms` (`submitted=16386, completed=16386`).
  - `Control_GlobalQueue_OOM`: `ScheduleMode::kGlobalQueue` under `RLIMIT_AS` (`caught_bad_alloc=1`, `enqueued=16013`) — `Stop()` returned in `1ms` (`submitted=16015, completed=16015`, zero leak).

### Suggested fix

Wrap `PushBottom()` in `SubmitWorkStealing()` and `SubmitChaseLev()` with exception rollback (e.g., `try { ... } catch (...) { pending_tasks_.fetch_sub(1, std::memory_order_release); submitted_count_.fetch_sub(1, std::memory_order_relaxed); throw; }` or an RAII scope guard) so `pending_tasks_` is still incremented *before* `PushBottom()` (preserving the shutdown-drain synchronization invariant that workers do not observe an enqueued task while `pending_tasks_ == 0`) while rolling back on any thrown exception. Additionally, in `LockFreeWSDeque::PushBottom()` (`include/wstp/lockfree_ws_deque.h:55-63`), manage `ptr` with `std::unique_ptr<Task>` until `arr->Put(b, ptr.release())` (and similarly protect `grown` in `Grow()` until `retired_.push_back(old)` succeeds) so a throwing `Grow()` does not leak the `Task` or `CircularArray` heap allocations.

*Fix tested*: No (read-only confirmation checkout; fix not applied or compiled).

## Bug 5: Worker Task Invoking pool.Stop() Self-Join Throws with stopped_ = true and Unjoined Workers / Deadlocks Shutdown

**Location**: `src/thread_pool.cc:92-94`, `src/thread_pool.cc:96-114`

### Impact

When any task executing on a `ThreadPool` worker thread invokes `pool.Stop()` (directly, or indirectly by releasing the last owning handle to a `ThreadPool` and running `~ThreadPool()`), the pool enters an unrecoverable failure state with two deterministic, process-breaking outcomes:

1. **Process abort via `std::terminate()` (`SIGABRT`) across all scheduling modes (`kGlobalQueue`, `kMutexWorkStealing`, `kLockFreeChaseLev`)**: When worker 0 (any mode) or any worker in `kGlobalQueue` calls `pool.Stop()`, self-joining throws `std::system_error(std::errc::resource_deadlock_would_occur)` (`EDEADLK`) *after* `stopped_` has already been flipped to `true`.
   - If the task was submitted via `Post()` without catching the exception, the uncaught exception escapes the worker thread entry function and immediately terminates the process.
   - Even if the task was submitted via `Submit()` (where `std::packaged_task` catches the `std::system_error` into the returned `std::future`) and the external caller catches the exception and subsequently calls `pool.Stop()` to shut down cleanly, the external `pool.Stop()` silently returns without joining any remaining workers, and `~ThreadPool()` unconditionally triggers `std::terminate()` (`SIGABRT`) when destroying the still-joinable `std::thread` elements of `workers_`.
2. **Permanent shutdown deadlock + 100% CPU livelock in work-stealing modes (`kMutexWorkStealing`, `kLockFreeChaseLev`)**: When any worker `i > 0` calls `pool.Stop()`, `workers_[0].join()` blocks forever while worker 0 spins continuously at 100% CPU waiting for `pending_tasks_ == 0` (which cannot reach 0 until worker `i` returns from `Stop()`). Any external caller invoking `pool.Stop()` or `~ThreadPool()` then blocks forever waiting on `stop_mutex_`.

Neither failure recovers; there is no mask or downstream repair mechanism.

### Trigger scenario

#### Scenario A — Self-join poisons `stopped_` and aborts in `~ThreadPool()` (all 3 `ScheduleMode` values)
Configuration: `wstp::ThreadPool pool(N, mode)` with `N >= 1` (`N = 1` or `N = 2` in any mode; any worker in `kGlobalQueue`, or worker 0 in `kMutexWorkStealing` / `kLockFreeChaseLev`).

1. External caller submits a task via `pool.Submit([&pool]() { pool.Stop(); })` (or `pool.Post(...)`).
2. Worker `w` (worker 0 in any mode, or any worker `w` in `kGlobalQueue`) dequeues and executes the task, calling `pool.Stop()`.
3. `Stop()` acquires `stop_mutex_` and `global_queue_->mu`, CAS-flips `stopped_` from `false` to `true`, notifies waiting workers, and iterates `workers_[0..N-1]` calling `worker.join()`. (In `kGlobalQueue`, workers `0..w-1` exit on `stopped_ && queue.empty()` and are joined.)
4. At `workers_[w].join()`, the worker attempts to join itself, throwing `std::system_error(EDEADLK)` while `stopped_` remains `true` and `workers_[w..N-1]` remain joinable.
5. `std::packaged_task` captures the `std::system_error` into the future; the external caller catches it from `fut.get()`, sees `pool.IsStopped() == true`, and calls `pool.Stop()`.
6. External `pool.Stop()` fails `stopped_.compare_exchange_strong(false, true)` and returns without joining `workers_[w..N-1]`.
7. `pool` goes out of scope; `~ThreadPool()` calls `Stop()` (again a no-op), and destroying `workers_` invokes `std::thread::~thread()` on joinable threads, terminating the process with `std::terminate()` (`SIGABRT`).

#### Scenario B — Cross-worker circular deadlock and livelock (`kMutexWorkStealing` and `kLockFreeChaseLev`, `N >= 2`)
Configuration: `wstp::ThreadPool pool(2, mode)` with `mode` in `{kMutexWorkStealing, kLockFreeChaseLev}`.

| Step | Worker 0 | Worker 1 | External thread |
|---|---|---|---|
| 1 | Runs Task 0 (`pending_tasks_ = 2`) and finishes, decrementing `pending_tasks_` to `1` | Runs Task 1 (`pending_tasks_ >= 1`) | Waits for Task 0 (`f0.get()`) |
| 2 | Loops in `WorkerLoop*` checking `stopped_ && pending_tasks_ == 0` | Enters `pool.Stop()`, locks `stop_mutex_`, sets `stopped_ = true`, calls `workers_[0].join()` | Sees `pool.IsStopped() == true` |
| 3 | Sees `stopped_ == true` and `pending_tasks_ == 1 != 0`; hits `continue` in `park_mutex_` pre-check and spins at 100% CPU forever | Blocked forever inside `workers_[0].join()` while holding `stop_mutex_` | Calls `pool.Stop()` / `~ThreadPool()` and blocks forever on `stop_mutex_` |

### Root cause

In `src/thread_pool.cc` (`HEAD` `f2d2f59` lines 92–114; working-tree `#else` lines 107–109 and 117–208):

1. **Missing caller-identity guard in `ThreadPool::Stop()`**: `ThreadPool` already tracks pool worker threads via `thread_local const ThreadPool* g_tls_pool` and `WorkerTlsGuard` (`HEAD` `src/thread_pool.cc:15-30`), yet `Stop()` never checks `g_tls_pool == this` (or `worker.get_id() == std::this_thread::get_id()`) before flipping `stopped_` and calling `worker.join()`.
2. **Irreversible CAS gates the join loop**: `Stop()` sets `stopped_` from `false` to `true` via `stopped_.compare_exchange_strong(expected, true, ...)` (`HEAD` line 100) *before* joining `workers_` (lines 108–112). If any `worker.join()` throws `std::system_error(EDEADLK)`, `stopped_` remains `true` permanently while the current and subsequent worker threads remain joinable. Every subsequent `Stop()` call—including `~ThreadPool()` (`HEAD` lines 92–94)—fails the CAS and skips the join loop altogether, leaving joinable `std::thread` objects to call `std::terminate()` during `workers_` destruction.
3. **Circular exit dependency in work-stealing loops**: In `WorkerLoopWorkStealing` (`HEAD` `src/thread_pool.cc:247-278`) and `WorkerLoopChaseLev` (`HEAD` `src/thread_pool.cc:352-379`), `pending_tasks_.fetch_sub(1)` runs only *after* `task()` returns, and workers exit only when `stopped_ && pending_tasks_ == 0`. When worker `i > 0` calls `Stop()`, worker `i` blocks in `workers_[0].join()` before decrementing `pending_tasks_`, while worker 0 cannot exit until `pending_tasks_ == 0`. Moreover, the park pre-check (`if (pending_tasks_ > 0 || stopped_) continue;`) prevents worker 0 from sleeping once `stopped_ == true`, turning the deadlock into a permanent 100% CPU spin livelock.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 21/21 |

- **Reproduction files**: `repro/test_bugMC-7_worker_stop.cc`, `repro/test_bugMC-7_worker_stop.sh`
- **Method**: Level 0 (`Public API`) only. Compiled unmodified source (`src/ws_deque.cc`, `src/thread_pool.cc` without `-DWSTP_TLA_TRACE`, matching `HEAD` `f2d2f59`) with `g++ -std=c++17 -O2 -Wall -Wextra -pthread`. No source modifications, failpoints, or state injection were used.
- **Exact command**:
```bash
timeout -k 10s 120s repro/test_bugMC-7_worker_stop.sh < /dev/null 2>&1 | tee confirmation/MC-7/repro.log; exit "${PIPESTATUS[0]}"
```
- **Decisive verbatim output** (full log at `confirmation/MC-7/repro.log`):
```text
=== MC-7 Reproduction Suite (Level 0: Pure Public API) ===
[CONTROL] PASS: external Stop() + ~ThreadPool() succeeded cleanly in all 3 modes
[CHILD] CaseA start: mode=kGlobalQueue threads=2
[CHILD] Caught expected std::system_error from worker Stop(): code=35 (Resource deadlock avoided) what="Resource deadlock avoided"
[CHILD] After failed worker Stop(): pool.IsStopped()=true
[CHILD] External pool.Stop() returned (CAS failed, join loop skipped); leaving scope to invoke ~ThreadPool()...
[CHILD] std::terminate() invoked! (unjoined std::thread in ~ThreadPool or uncaught worker exception)
[PARENT] CaseA_SubmitSelfJoin[kGlobalQueue,N=2,trial=1] => REPRODUCED (child terminated by SIGABRT / std::terminate)
...
[CHILD] CaseA start: mode=kLockFreeChaseLev threads=2
[CHILD] Caught expected std::system_error from worker Stop(): code=35 (Resource deadlock avoided) what="Resource deadlock avoided"
[CHILD] After failed worker Stop(): pool.IsStopped()=true
[CHILD] External pool.Stop() returned (CAS failed, join loop skipped); leaving scope to invoke ~ThreadPool()...
[CHILD] std::terminate() invoked! (unjoined std::thread in ~ThreadPool or uncaught worker exception)
[PARENT] CaseA_SubmitSelfJoin[kLockFreeChaseLev,N=2,trial=3] => REPRODUCED (child terminated by SIGABRT / std::terminate)
[CHILD] CaseB start: mode=kMutexWorkStealing threads=2
[CHILD] Worker entered Stop(): pool.IsStopped()=true; calling external pool.Stop()...
[PARENT] CaseB_CrossWorkerDeadlock[kMutexWorkStealing,N=2,trial=1] => REPRODUCED DEADLOCK/LIVELOCK after 1508ms (threads=3, running=1, cpu_ticks_mid=75, cpu_ticks_end=150, delta_ticks=75; park_timeout=0.2ms, waited=7540x park_timeout)
...
[CHILD] CaseB start: mode=kLockFreeChaseLev threads=2
[CHILD] Worker entered Stop(): pool.IsStopped()=true; calling external pool.Stop()...
[PARENT] CaseB_CrossWorkerDeadlock[kLockFreeChaseLev,N=2,trial=1] => REPRODUCED DEADLOCK/LIVELOCK after 1509ms (threads=3, running=1, cpu_ticks_mid=75, cpu_ticks_end=150, delta_ticks=75; park_timeout=0.2ms, waited=7545x park_timeout)
...
[CHILD] CaseC(Post) start: mode=kLockFreeChaseLev threads=1
[CHILD] std::terminate() invoked! (unjoined std::thread in ~ThreadPool or uncaught worker exception)
[PARENT] CaseC_PostSelfJoin[kLockFreeChaseLev,N=1] => REPRODUCED (child terminated by SIGABRT / std::terminate)

=== SUMMARY ===
CaseA (Submit self-join -> EDEADLK + ~ThreadPool SIGABRT): sigabrt=12 deadlock=0 total=12
CaseB (Work-stealing worker>0 -> Stop() circular deadlock): deadlock=6 sigabrt=0 total=6
CaseC (Post self-join -> uncaught EDEADLK SIGABRT):         sigabrt=3 total=3
OVERALL Level-0 Public API triggers: 21/21
```
- **Observed vs. expected behavior**:
  - *Observed*: Calling `pool.Stop()` from a worker either leaves `stopped_ == true` with unjoined threads so a subsequent external `Stop()` / `~ThreadPool()` aborts the process with `SIGABRT` (`std::terminate()`, 12/12 on `Submit` + 3/3 on `Post`), or permanently deadlocks shutdown while worker 0 burns 100% CPU (`delta_ticks=75` in 750ms across `threads=3, running=1`, after `7500x+` the 200µs park timeout, 6/6 across `kMutexWorkStealing` and `kLockFreeChaseLev`).
  - *Expected*: `Stop()` is documented as thread-safe and idempotent; calling it from a worker thread should fail fast cleanly (without poisoning `stopped_` or wedging shutdown) or initiate asynchronous stop without joining on the worker thread, and a subsequent external `Stop()` / `~ThreadPool()` must always join all `joinable()` worker threads cleanly without calling `std::terminate()`.
- **Negative control**: Calling `pool.Stop()` twice from an external thread followed by `~ThreadPool()` passed cleanly in all 3 modes (`[CONTROL] PASS`).

### Suggested fix

1. **Reject worker-thread `Stop()` before mutating `stopped_`**: At the top of `ThreadPool::Stop()`, check `if (g_tls_pool == this)` and throw `std::system_error(std::make_error_code(std::errc::resource_deadlock_would_occur), "cannot call ThreadPool::Stop() from a pool worker thread")` *before* acquiring `stop_mutex_` or flipping `stopped_` (alternatively, if async stop-request from workers is desired, flip `stopped_` and notify waiters without joining, leaving joining to an external `Stop()` / `~ThreadPool()`).
2. **Decouple joining from the one-shot `stopped_` CAS**: Move the `for (auto& worker : workers_) { if (worker.joinable()) worker.join(); }` loop *outside* the `if (stopped_.compare_exchange_strong(...))` block (still under `stop_mutex_`), so any subsequent external `Stop()` / `~ThreadPool()` always joins any still-joinable worker threads even if a prior attempt did not finish joining.

*(Not tested in source — this confirmation ran against a read-only shared worktree.)*

## Bug 6: Recursive Submit() + Blocking future.get() Without Work-Helping Causes Thread-Pool Starvation Deadlock

**Prior report** · Partly reported

**Conditions** · Internal contributor notes advise against blocking inside tasks, but public documentation prescribes this fork-join pattern

**Location**: include/wstp/thread_pool.h:130-231, README.md:306-322

### Impact

When tasks executing inside `wstp::ThreadPool` recursively submit subtasks via `ThreadPool::Submit()` and block on the returned `std::future::get()`, the pool permanently deadlocks as soon as all `num_threads_` worker threads simultaneously wait on queued child tasks. This affects every scheduling mode (`ScheduleMode::kGlobalQueue`, `ScheduleMode::kMutexWorkStealing`, and `ScheduleMode::kLockFreeChaseLev`) and never recovers on its own:

- **Observed live harm**:
  - Queued child tasks remain stuck in the queue (`QueueSize() >= 1`, `total_tasks_submitted > total_tasks_completed`) with unresolved `std::future`s forever.
  - Parent tasks and any external callers waiting on the parent `std::future::get()` hang indefinitely.
  - Complete pool starvation: unrelated external tasks submitted afterward (`pool.Submit(...)`) sit queued forever and never execute.
  - Shutdown deadlock: `ThreadPool::Stop()` (and `~ThreadPool()`) hangs permanently inside `worker.join()` because the blocked worker threads never return to their worker loop to observe `stopped_`.
- **Direct user-facing breakage**: The canonical Fork-Join `parallel_sum` example published in `README.md:304-322` deadlocks reliably even on 1-, 2-, and 4-worker pools.

### Trigger scenario

No special fault injection or race timing is required. Any of the following normal public-API sequences triggers the permanent deadlock across all three `ScheduleMode` values (`kGlobalQueue`, `kMutexWorkStealing`, `kLockFreeChaseLev`):

**Minimal 1-worker sequence (deterministic at depth 1):**
1. Construct `wstp::ThreadPool pool(1, mode)`.
2. Submit a parent task via `auto parent = pool.Submit(...)`.
3. Worker 0 pops and begins executing the parent task.
4. Inside the parent task, Worker 0 calls `auto child = pool.Submit([] { return 42; })`, pushing the child task onto `global_queue_`, `deques_[0]`, or `lf_deques_[0]` and incrementing `pending_tasks_` to 2.
5. Inside the parent task, Worker 0 calls `child.get()`, blocking the sole OS worker thread on `std::future`'s internal wait state.
6. No worker thread remains available to pop or steal the queued child task. Both `child.get()` and `parent.get()` hang forever; subsequent `pool.Submit(...)` calls starve; `pool.Stop()` hangs inside `worker.join()`.

**Multi-worker sequence (2 or 4 workers, matching the verbatim `README.md:308-322` Fork-Join example):**
1. Construct `wstp::ThreadPool pool(N, mode)` with `N = 2` or `N = 4`.
2. Submit the recursive `parallel_sum(0, 1000000)` task from `README.md:308-322` (which submits `left = pool.Submit(parallel_sum, begin, mid)`, recurses on `right`, and blocks on `left.get()`), or submit `N` concurrent recursive tasks that each submit subtasks and block on `child.get()`.
3. As workers steal upper-level `left` subtasks and descend recursively, all `N` workers simultaneously reach `left.get()` while deeper child tasks remain queued across the deques/global queue.
4. All `N` OS worker threads block permanently inside `std::future::get()`, leaving zero workers to drain the remaining queued subtasks.

### Root cause

1. **Plain blocking `std::future` without work-helping**: Both `ThreadPool::Submit(F&&)` and `ThreadPool::Submit(F&&, Args&&...)` in `include/wstp/thread_pool.h:130-231` (lines `124-160` in uninstrumented commit `f2d2f59`) wrap the callable in `std::packaged_task`, submit it via `Post()`, and return a plain `std::future<ReturnType>`. Neither `Submit()` nor `ThreadPool` provides a work-helping future or a wait-and-help method (e.g., `WaitFor(future)` / `RunOnePendingTask()`) that lets a waiting worker execute queued tasks instead of blocking its OS thread.
2. **Synchronous fixed-worker execution loops**: `WorkerLoopGlobalQueue` (`src/thread_pool.cc:368-444`), `WorkerLoopWorkStealing` (`src/thread_pool.cc:535-790`), and `WorkerLoopChaseLev` (`src/thread_pool.cc:875-1172`) execute each popped `task()` synchronously on a fixed array of `num_threads_` OS threads and only return to pop/steal or observe `stopped_` after `task()` finishes.
3. **Unchecked recursive submission and misleading public contract**: `Post()` / `SubmitWorkStealing()` / `SubmitChaseLev()` explicitly detect nested worker calls via `g_tls_pool == this` (`src/thread_pool.cc:523-531`) to route recursive child tasks onto the worker's own deque, and `README.md:304-322` documents blocking `left.get()` inside recursive `pool.Submit(...)` tasks without work-helping or any guard/warning.
4. **Blocking shutdown join**: `ThreadPool::Stop()` (`src/thread_pool.cc:117-208`) joins every worker thread (`worker.join()` at lines 189–193), so once all workers are blocked in `std::future::get()`, shutdown also deadlocks.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 28/28 |

- **Test file**: `repro/test_bugMC-8_recursive_submit_deadlock.sh`
- **Method**: Level 0 (`Public API`) — pure public `ThreadPool` API, no source edits, no sleep/timing hooks injected into pool logic.
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-8_recursive_submit_deadlock.sh confirmation/shared-worktree < /dev/null 2>&1 | tee confirmation/MC-8/repro.log
  ```
- **Decisive verbatim output** (from `confirmation/MC-8/repro.log`):
  ```text
  === 2. Detailed Liveness Proof (1 worker, kLockFreeChaseLev, MC-8 trace) ===
  [LIVENESS t= 100ms] stopped=0 queue_size=1 submitted=2 completed=0 child_executed=0 parent_ready=0 worker(tid=229962 state="S (sleeping)" wchan=0)
  [LIVENESS t= 500ms] stopped=0 queue_size=1 submitted=2 completed=0 child_executed=0 parent_ready=0 worker(tid=229962 state="S (sleeping)" wchan=0)
  [LIVENESS t=1000ms] stopped=0 queue_size=1 submitted=2 completed=0 child_executed=0 parent_ready=0 worker(tid=229962 state="S (sleeping)" wchan=0)
  [LIVENESS t=2000ms] stopped=0 queue_size=1 submitted=2 completed=0 child_executed=0 parent_ready=0 worker(tid=229962 state="S (sleeping)" wchan=0)
  [LIVENESS PROBE] probe_timeout_500ms=1 probe_executed=0 queue_size=2 submitted=3 completed=0
  [LIVENESS STOP] stop_called=1 is_stopped=1 stop_returned_after_500ms=0 worker(tid=229962 state="S (sleeping)" wchan=0)

  === 4. Public API Batch B: Verbatim README.md:308-322 Fork-Join parallel_sum ===
  [TRIAL README-ForkJoin][kGlobalQueue threads=1 N=4000 #1] DEADLOCKED: wait_timeout=1 queue_size=2 submitted=3 completed=0
  [TRIAL README-ForkJoin][kGlobalQueue threads=2 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=18 submitted=20 completed=0
  [TRIAL README-ForkJoin][kGlobalQueue threads=4 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=31 submitted=35 completed=0
  [TRIAL README-ForkJoin][kMutexWorkStealing threads=1 N=4000 #1] DEADLOCKED: wait_timeout=1 queue_size=2 submitted=3 completed=0
  [TRIAL README-ForkJoin][kMutexWorkStealing threads=2 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=18 submitted=20 completed=0
  [TRIAL README-ForkJoin][kMutexWorkStealing threads=4 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=31 submitted=35 completed=0
  [TRIAL README-ForkJoin][kLockFreeChaseLev threads=1 N=4000 #1] DEADLOCKED: wait_timeout=1 queue_size=2 submitted=3 completed=0
  [TRIAL README-ForkJoin][kLockFreeChaseLev threads=2 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=18 submitted=20 completed=0
  [TRIAL README-ForkJoin][kLockFreeChaseLev threads=4 N=1000000 #1] DEADLOCKED: wait_timeout=1 queue_size=31 submitted=35 completed=0

  === SUMMARY ===
  Controls passed:               3/3
  Detailed liveness proof:       CONFIRMED (1/1)
  Batch A (1W depth-1):          9/9 deadlocked
  Batch B (README parallel_sum): 9/9 deadlocked
  Batch C (2W concurrent):       9/9 deadlocked
  Total Public API reproduced:   28/28
  ```
- **Observed vs. expected behavior**:
  - **Observed**: In the detailed liveness check, `queue_size=1`, `submitted=2`, `completed=0`, and `child_executed=0` persist unchanged for 2000 ms (> 3900× the 0.505 ms `kLockFreeChaseLev` control latency and 10,000× the 200 µs `park_cv_.wait_for` timeout) while worker thread `tid=229962` remains alive in `S (sleeping)` blocked inside `future.get()`. A subsequent external probe task also never executes (`probe_timeout_500ms=1`, `queue_size=2`), and `pool->Stop()` hangs (`stop_returned_after_500ms=0`). All 9/9 single-worker trials, 9/9 verbatim `README.md` Fork-Join trials (1, 2, and 4 workers), and 9/9 2-worker concurrent trials deadlock.
  - **Expected**: Every submitted task completes and resolves its future, or the waiting worker helps drain queued tasks so recursive fork-join completes without starving the pool.
- **Negative controls (reported separately)**: With `num_threads = 2` and a single depth-1 recursive `Submit` + `future.get()` (so one free worker remains to execute the child), all 3/3 controls complete cleanly in ~0.5 ms and `Stop()` returns immediately:
  ```text
  [CONTROL][kGlobalQueue] PASS: num_threads=2 depth=1 result=42 elapsed=0.668ms submitted=2 completed=2 queue_size=0
  [CONTROL][kMutexWorkStealing] PASS: num_threads=2 depth=1 result=42 elapsed=0.470ms submitted=2 completed=2 queue_size=0
  [CONTROL][kLockFreeChaseLev] PASS: num_threads=2 depth=1 result=42 elapsed=0.505ms submitted=2 completed=2 queue_size=0
  ```

### Suggested fix

Add work-helping support for worker-side waits (not tested here; reproduction ran against the read-only checkout):

1. Provide a pool-aware wait helper on `ThreadPool`, such as `template <typename T> T Wait(std::future<T>& fut)` (or a thin `TaskFuture<T>` wrapper returned by `Submit()` whose `.get()` delegates to `ThreadPool::Wait()`):
   - When called from outside the pool (`g_tls_pool != this`), call `fut.get()` directly.
   - When called from a pool worker (`g_tls_pool == this`), loop while `fut.wait_for(std::chrono::seconds(0)) != std::future_status::ready`: try to pop one task from the worker's own deque (LIFO, matching Chase-Lev fork-join locality) or inbox, then steal from peers (or pop from `global_queue_` in `kGlobalQueue` mode), execute that task inline (updating `pending_tasks_` and worker stats), and yield/park briefly only if no runnable work exists.
2. Update `README.md:304-322` to use the work-helping wait API (or, if blocking `std::future::get()` inside tasks is intentionally unsupported, replace the `README.md:304-322` example with non-blocking continuation/external-wait fork-join and explicitly document the deadlock limitation in `README.md`'s "Known Limitations" and `ThreadPool::Submit()` comments).

## Bug 7: Uncaught Exceptions in Post() Tasks Skip pending_tasks_ Decrement and Trigger std::terminate()

**Location**: src/thread_pool.cc:69,78,83,171-175,212-215,234-237,311-314,322-325,354-357

### Impact
Any caller that submits a callable throwing an exception through the public fire-and-forget API `ThreadPool::Post(Task)` immediately crashes the entire host process via `std::terminate()` (`SIGABRT`, signal 6). The process cannot recover, all in-flight tasks on all worker threads are abruptly lost, and stack unwinding bypasses both `pending_tasks_.fetch_sub(1, std::memory_order_release)` and `stats.completed.fetch_add(1, std::memory_order_relaxed)`.

All three scheduling modes (`ScheduleMode::kGlobalQueue`, `ScheduleMode::kMutexWorkStealing`, and `ScheduleMode::kLockFreeChaseLev`) and all six task execution paths (local pop, inbox pop, and peer work-stealing) are affected identically. Conditional consequence: if a partial fix only caught exceptions at the outer `std::thread` lambda without decrementing `pending_tasks_` per task, `pending_tasks_` would stay permanently non-zero, causing `ThreadPool::Stop()` in work-stealing modes (`src/thread_pool.cc:240-245`, `360-368`) to deadlock indefinitely while surviving workers wait for `pending_tasks_ == 0`.

### Trigger scenario
Configuration: default C++17 build of `wstp::ThreadPool` in any `ScheduleMode` (`kGlobalQueue`, `kMutexWorkStealing`, or `kLockFreeChaseLev`), with 1 or more worker threads and no special flags.

1. Caller constructs `wstp::ThreadPool pool(num_threads, mode)`.
2. Caller submits a callable that throws an exception via `pool.Post([]() { throw std::runtime_error("..."); })`, either externally (reaching `WorkerLoopGlobalQueue`, `WorkerLoopWorkStealing` local pop, or `WorkerLoopChaseLev` local inbox pop), recursively from a worker (reaching `WorkerLoopChaseLev` local `my_lf` pop), or while the owning worker is busy so a peer steals the task (reaching `WorkerLoopWorkStealing` or `WorkerLoopChaseLev` peer steal paths).
3. The worker pops or steals the `Task` and invokes `task()`.
4. The exception unwinds out of the `if (task)` block—skipping `pending_tasks_.fetch_sub(1)` and `stats.completed.fetch_add(1)`—unwinds `WorkerTlsGuard`, exits `WorkerLoop*`, and escapes the `std::thread` entry lambda.
5. Per C++17 `[thread.thread.constr]/5`, the runtime invokes `std::terminate()`, aborting the entire process with `SIGABRT`.

### Root cause
Unlike `ThreadPool::Submit()` (`include/wstp/thread_pool.h:168-178,220-231` in the worktree; `HEAD` `130-162`), which wraps the callable in `std::packaged_task` (catching thrown exceptions and storing them in the associated `std::future`), the public `ThreadPool::Post(Task)` API (`include/wstp/thread_pool.h:45`, `src/thread_pool.cc:123-134` at `HEAD`) enqueues the raw `std::function<void()>` directly without any exception wrapper.

Inside `src/thread_pool.cc` (`HEAD` commit `f2d2f593c6f959f1e6f548dd78d2bdcd42a3c606`), none of the six `task()` invocation sites wrap `task()` in `try/catch` or decrement `pending_tasks_` in a RAII scope guard:
- `WorkerLoopGlobalQueue` (`src/thread_pool.cc:171-175`, worktree `426-442`)
- `WorkerLoopWorkStealing` local `my_deque.PopBottom()` (`src/thread_pool.cc:212-215`, worktree `575-589`)
- `WorkerLoopWorkStealing` peer `deques_[victim]->StealTop()` (`src/thread_pool.cc:234-237`, worktree `633-647`)
- `WorkerLoopChaseLev` local `my_lf.PopBottom()` (`src/thread_pool.cc:311-314`, worktree `906-920`)
- `WorkerLoopChaseLev` local `my_inbox.PopBottom()` (`src/thread_pool.cc:322-325`, worktree `945-959`)
- `WorkerLoopChaseLev` peer steal (`src/thread_pool.cc:354-357`, worktree `1011-1025`)

Likewise, none of the three worker `std::thread` entry lambdas in `ThreadPool::InitWorkers()` (`src/thread_pool.cc:69,78,83`, worktree `84,93,98`) catch exceptions (`InitWorkers()` only wraps thread *construction* in `try/catch`, not the spawned thread bodies). Consequently, any exception thrown inside `task()` bypasses task completion accounting and escapes the worker thread function, violating the thread-entry exception contract in `AGENTS.md:258` and triggering `std::terminate()`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 30/30 |

- **Test path**: `repro/test_bugCR-D-9_post_uncaught_exception.sh`
- **Method**: Level 0 (`Public API`, zero source modifications). Compiles a standalone C++17 harness against the unmodified `#else` (non-trace) code in `src/thread_pool.cc` and `src/ws_deque.cc` using the exact `Makefile` compiler and rpath flags, and runs 5 isolated `fork()`ed child trials for each of the 6 execution sites (30 trials total) with the default `std::terminate` handler, plus 1 diagnostic child per site with a `std::set_terminate` observer to inspect `GetStats()` at termination.
- **Exact command**:
```bash
timeout -k 10s 2m repro/test_bugCR-D-9_post_uncaught_exception.sh < /dev/null 2>&1 | tee confirmation/CR-D-9/repro.log; echo "EXIT_CODE=${PIPESTATUS[0]}"
```
- **Decisive verbatim output**:
```text
=== Level 0 Public API Reproduction (default std::terminate, 5 trials per site) ===
[REPRO] site1_global_queue           (src/thread_pool.cc:171-175) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site1_global_queue | "
[REPRO] site2_ws_local_pop           (src/thread_pool.cc:212-215) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site2_ws_local_pop | "
[REPRO] site3_ws_peer_steal          (src/thread_pool.cc:234-237) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site3_ws_peer_steal | "
[REPRO] site4_chase_lev_local_lf     (src/thread_pool.cc:311-314) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site4_chase_lev_local_lf | "
[REPRO] site5_chase_lev_local_inbox  (src/thread_pool.cc:322-325) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site5_chase_lev_local_inbox | "
[REPRO] site6_chase_lev_peer_steal   (src/thread_pool.cc:354-357) triggered=5/5 signal=SIGABRT(6) sample_stderr="terminate called after throwing an instance of 'std::runtime_error' |   what():  CR-D-9_site6_chase_lev_peer_steal | "

=== Accounting & Site Proof at std::terminate() (1 diagnostic trial per site) ===
[DIAG]  site1_global_queue           signaled=1 sig=6 output="DIAG_TERMINATE case=site1_global_queue submitted=1 completed=0 local_pops=0 successful_steals=0 queue_size=0 | "
[DIAG]  site2_ws_local_pop           signaled=1 sig=6 output="DIAG_TERMINATE case=site2_ws_local_pop submitted=1 completed=0 local_pops=1 successful_steals=0 queue_size=0 | "
[DIAG]  site3_ws_peer_steal          signaled=1 sig=6 output="DIAG_TERMINATE case=site3_ws_peer_steal submitted=2 completed=0 local_pops=0 successful_steals=2 queue_size=0 | "
[DIAG]  site4_chase_lev_local_lf     signaled=1 sig=6 output="DIAG_TERMINATE case=site4_chase_lev_local_lf submitted=2 completed=1 local_pops=2 successful_steals=0 queue_size=0 | "
[DIAG]  site5_chase_lev_local_inbox  signaled=1 sig=6 output="DIAG_TERMINATE case=site5_chase_lev_local_inbox submitted=1 completed=0 local_pops=1 successful_steals=0 queue_size=0 | "
[DIAG]  site6_chase_lev_peer_steal   signaled=1 sig=6 output="DIAG_TERMINATE case=site6_chase_lev_peer_steal submitted=2 completed=0 local_pops=1 successful_steals=1 queue_size=0 | "

SUMMARY: Public API triggered=30/30 across all 6 sites; diag_verified=6/6
EXIT_CODE=0
```
- **Observed vs. expected**: Observed—every `Post()` throwing task across all 6 execution sites aborts the process with `SIGABRT(6)` (`terminate called after throwing an instance of 'std::runtime_error'`) and leaves `completed < submitted` (decrement skipped). Expected—per `AGENTS.md:258`, worker threads must catch all exceptions (logging or reporting them without escaping the thread function), decrement `pending_tasks_` and update completion counters unconditionally, keep the worker loop alive for subsequent tasks, and allow `Stop()` to drain and exit cleanly.
- **Negative control (`Submit()`)**: Executed in the same run across all three modes (`kGlobalQueue`, `kMutexWorkStealing`, `kLockFreeChaseLev`). `Submit()` caught the thrown `std::runtime_error` inside `std::packaged_task`, rethrew it cleanly on `future.get()`, executed a follow-up task returning `42`, stopped cleanly, and reported balanced stats:
```text
=== Negative Control: ThreadPool::Submit() with throwing task ===
[CONTROL] mode=kGlobalQueue       caught=true follow_up=42 submitted=2 completed=2
[CONTROL] mode=kMutexWorkStealing caught=true follow_up=42 submitted=2 completed=2
[CONTROL] mode=kLockFreeChaseLev  caught=true follow_up=42 submitted=2 completed=2
```

### Suggested fix
Introduce a single helper method `ThreadPool::RunTask(Task& task, WorkerCounters& stats)` used at all six execution sites in `src/thread_pool.cc`, wrapping `task()` in `try { task(); } catch (const std::exception& e) { ... } catch (...) { ... }` and performing `pending_tasks_.fetch_sub(1, std::memory_order_release)` and `stats.completed.fetch_add(1, std::memory_order_relaxed)` unconditionally after the `try/catch` (or via a `noexcept` RAII scope guard). In addition, wrap the three worker `std::thread` entry lambdas in `ThreadPool::InitWorkers()` (`src/thread_pool.cc:69,78,83`) with a defensive `try { WorkerLoop*(i); } catch (...) { ... }` so no internal exception can ever escape a worker thread entry point.

This fix was not applied or tested because the target checkout is a shared read-only worktree.

## Bug 8: Raw Pointer Memory Leaks in LockFreeWSDeque::PushBottom() and Grow() on std::bad_alloc

**Conditions** · Full array-leak path also used a replaceable global allocator failpoint; task leaks occurred under operating-system memory limits

**Location**: `include/wstp/lockfree_ws_deque.h:55,60,151,155` (original `HEAD` `f2d2f59`; corresponding `#else` lines `114,119,412,416` in the instrumented worktree)

### Impact

When `LockFreeWSDeque::PushBottom()` needs to grow the circular buffer and any allocation inside `Grow()` fails with `std::bad_alloc`, the caller catches an exception under memory pressure while the deque permanently leaks heap memory and drops destructor execution:

1. **Permanent `Task` and captured-resource leak on any `Grow()` `std::bad_alloc`**: The heap-allocated `Task` (`sizeof(Task)` = 32 bytes) is never deleted and `~Task()` never runs, even after `~LockFreeWSDeque()` executes. Any resource owned by the moved callable—such as a `std::shared_ptr<std::packaged_task<...>>` created by `ThreadPool::Submit()`, a RAII guard, or an owned buffer—remains permanently pinned alive with non-zero reference count.
2. **Permanent `CircularArray` and doubled-buffer leak on `retired_.push_back(old)` `std::bad_alloc`**: In addition to leaking the `Task`, `Grow()` permanently leaks the newly constructed `CircularArray` (`sizeof(CircularArray)` = 24 bytes) together with its entire `2 * old->capacity * sizeof(std::atomic<Task*>)` pointer array (e.g., 16,384 bytes when growing from 1024 to 2048 slots, or tens of MiB at larger capacities).

Both leaks are permanent for the lifetime of the process; no subsequent deque operation or destructor recovers them, and repeated retries under memory pressure compound the leak.

### Trigger scenario

Two public entry points reach the defect on unmodified code:

1. **Direct `LockFreeWSDeque` public API**:
   1. Construct `wstp::LockFreeWSDeque deque;` (default `initial_capacity = 1024`) in a process subject to an OS memory limit (`RLIMIT_AS` / cgroup) or allocator pressure.
   2. Push tasks via `deque.PushBottom(...)` without draining until `b - t == capacity - 1` (e.g., `2,097,151` tasks at capacity `2^21`, where the next buffer growth requests `2^22 * 8` = 32 MiB while `new Task` requests 32 bytes from existing heap/tcache).
   3. Call `deque.PushBottom(std::move(task))` where `task` owns a tracked resource (e.g., `std::shared_ptr<TrackedResource>`).
   4. `new Task(std::move(task))` succeeds; `Grow()` throws `std::bad_alloc` at `new CircularArray(...)`, `std::make_unique<std::atomic<Task*>[]>(cap)`, or `retired_.push_back(old)`.
   5. Caller catches `std::bad_alloc` and later destroys `deque`. The rejected `Task` (and, on `retired_.push_back(old)` failure, `grown` + its buffer) remains leaked and `~Task()` never runs.

2. **Indirect `ThreadPool` public API (`ScheduleMode::kLockFreeChaseLev`)**:
   1. Construct `wstp::ThreadPool pool(1, wstp::ScheduleMode::kLockFreeChaseLev);`.
   2. From inside a worker task (`g_tls_pool == this`), recursively submit child tasks via `pool.Post(...)` / `pool.Submit(...)` (routed through `SubmitChaseLev()` at `src/thread_pool.cc:865` to `lf_deques_[g_tls_worker_id]->PushBottom(...)`) until `Grow()` throws `std::bad_alloc`.
   3. The worker catches `std::bad_alloc`, leaving the `Task` and its captured `std::shared_ptr<PackagedTask>` / resource permanently leaked.

### Root cause

In `include/wstp/lockfree_ws_deque.h` (`HEAD` `f2d2f59`; identical logic in the shared worktree's `#else` branch at lines `114-122`, `378-386`, `411-419` and `#ifdef WSTP_TLA_TRACE` branch at lines `69-95`, `398-409`):

- **`PushBottom()` (`HEAD:54-64`, worktree `114-122`)**:
  - Line `55` (`worktree:114`) allocates `auto* ptr = new Task(std::move(task));` into a raw pointer with no RAII wrapper.
  - Line `60` (`worktree:119`) calls `arr = Grow(arr, t, b);` before `arr->Put(b, ptr)` (`HEAD:62`) or `bottom_.store(b + 1, ...)` (`HEAD:63`).
  - If `Grow()` throws `std::bad_alloc`, stack unwinding exits `PushBottom()` without deleting `ptr` or publishing it into `arr`, so neither `PopBottom()`/`StealTop()` nor `~LockFreeWSDeque()` (`HEAD:36-48`) ever sees or deletes `ptr`.
- **`Grow()` (`HEAD:150-158`, worktree `411-419`)**:
  - Line `151` (`worktree:412`) allocates `auto* grown = new CircularArray(old->capacity * 2);` into a raw pointer with no RAII wrapper. Inside `CircularArray::CircularArray(size_t cap)`, line `135` (`worktree:381`) allocates `buffer(std::make_unique<std::atomic<Task*>[]>(cap))`.
  - Line `155` (`worktree:416`) calls `retired_.push_back(old);`, which allocates whenever `retired_.size() == retired_.capacity()` (always true on the first `Grow()` and on each vector capacity doubling).
  - If `retired_.push_back(old)` throws `std::bad_alloc`, `array_.store(grown, ...)` (`HEAD:156`) is not reached; `grown` is never deleted and never stored in `array_` or `retired_`, permanently leaking both the `CircularArray` object and its `buffer` array alongside `ptr`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |
| Public API (`ThreadPool` `kLockFreeChaseLev`) | 5/5 |
| Controlled timing | 15/15 |

- **Test path**: `repro/test_bugCR-D-10_bad_alloc_leak.sh`
- **Source modification**: None (compiled directly against unmodified `shared-worktree` headers and sources).
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugCR-D-10_bad_alloc_leak.sh < /dev/null 2>&1 | tee confirmation/CR-D-10/repro.log
  ```
- **Decisive verbatim output (Level 0 — `Public API` under OS `RLIMIT_AS`, zero allocator overrides)**:
  ```text
  === LEVEL 0: Public API under OS RLIMIT_AS (no custom operator new, no SUT edits) ===
  LEVEL0_DIRECT trial=1 caught_bad_alloc=1 failed_at=2097151 deque_size=2097151 probes_created=12 probes_destroyed=11 leaked_probes=1 expired_immediately=0 expired_after_deque_dtor=0 use_count_after_dtor=1
  LEVEL0_DIRECT trial=2 caught_bad_alloc=1 failed_at=2097151 deque_size=2097151 probes_created=12 probes_destroyed=11 leaked_probes=1 expired_immediately=0 expired_after_deque_dtor=0 use_count_after_dtor=1
  LEVEL0_DIRECT trial=3 caught_bad_alloc=1 failed_at=2097151 deque_size=2097151 probes_created=12 probes_destroyed=11 leaked_probes=1 expired_immediately=0 expired_after_deque_dtor=0 use_count_after_dtor=1
  LEVEL0_DIRECT trial=4 caught_bad_alloc=1 failed_at=2097151 deque_size=2097151 probes_created=12 probes_destroyed=11 leaked_probes=1 expired_immediately=0 expired_after_deque_dtor=0 use_count_after_dtor=1
  LEVEL0_DIRECT trial=5 caught_bad_alloc=1 failed_at=2097151 deque_size=2097151 probes_created=12 probes_destroyed=11 leaked_probes=1 expired_immediately=0 expired_after_deque_dtor=0 use_count_after_dtor=1
  SUMMARY_LEVEL0_DIRECT: 5/5 reproduced
  LEVEL0_THREADPOOL_SUBMIT trial=1 caught_bad_alloc=1 failed_at=2097151 expired_on_catch=0 use_count_on_catch=1
  LEVEL0_THREADPOOL_SUBMIT trial=2 caught_bad_alloc=1 failed_at=2097151 expired_on_catch=0 use_count_on_catch=1
  LEVEL0_THREADPOOL_SUBMIT trial=3 caught_bad_alloc=1 failed_at=2097151 expired_on_catch=0 use_count_on_catch=1
  LEVEL0_THREADPOOL_SUBMIT trial=4 caught_bad_alloc=1 failed_at=2097151 expired_on_catch=0 use_count_on_catch=1
  LEVEL0_THREADPOOL_SUBMIT trial=5 caught_bad_alloc=1 failed_at=2097151 expired_on_catch=0 use_count_on_catch=1
  SUMMARY_LEVEL0_THREADPOOL: 5/5 reproduced
  ```
- **Decisive verbatim output (Level 1 — `Controlled timing` via standard C++ replaceable global `operator new` failpoint, `cap=1024`, verifying all three throwing allocation sites and exact leaked byte counts)**:
  ```text
  === LEVEL 1: Deterministic C++ replaceable operator new failpoint (cap=1024, no SUT edits) ===
  Reference sizes: sizeof(Task)=32 B, 2*cap*sizeof(atomic<Task*>)=16384 B
  SITE_A_NEW_CIRCULAR_ARRAY          fail_alloc=2 caught_bad_alloc=1 leaked_probes=1 expired_after_dtor=0 leaked_allocs=1 leaked_bytes=32 sizes=[32]
  SITE_B_MAKE_UNIQUE_BUFFER          fail_alloc=3 caught_bad_alloc=1 leaked_probes=1 expired_after_dtor=0 leaked_allocs=1 leaked_bytes=32 sizes=[32]
  SITE_C_RETIRED_PUSH_BACK           fail_alloc=4 caught_bad_alloc=1 leaked_probes=1 expired_after_dtor=0 leaked_allocs=3 leaked_bytes=16440 sizes=[32,24,16384]
  SUMMARY_LEVEL1_SITE_A (PushBottom ptr leak on new CircularArray): 5/5 reproduced
  SUMMARY_LEVEL1_SITE_B (PushBottom ptr leak on make_unique buffer): 5/5 reproduced
  SUMMARY_LEVEL1_SITE_C (PushBottom ptr + Grow grown+buffer leak on retired_.push_back): 5/5 reproduced
  ```
- **Observed vs. expected behavior**:
  - **Expected**: On `std::bad_alloc` during `Grow()`, `PushBottom()` leaves no leaked heap allocations (`leaked_allocs=0`, `leaked_bytes=0`) and destroys the rejected `Task` (`leaked_probes=0`, `expired_immediately=1`, `expired_after_deque_dtor=1`).
  - **Observed**: Under pure OS `RLIMIT_AS` (`Level 0`), `LockFreeWSDeque::PushBottom()` permanently leaks the rejected `Task` and its captured `TrackedResource` (`leaked_probes=1`, `expired_after_deque_dtor=0`, `use_count_after_dtor=1`). Under exact allocation-site failpoints (`Level 1`), failing `new CircularArray` or `make_unique<std::atomic<Task*>[]>` leaks 32 B (`Task`) + captured resource, and failing `retired_.push_back(old)` leaks 16,440 B across 3 allocations (`32` B `Task`, `24` B `CircularArray`, `16384` B `buffer`) + captured resource.
- **Negative controls** (reported separately from the table above):
  - `CONTROL_LOCKFREE_NO_OOM`: `probes_created=5000 probes_destroyed=5000 leaked_probes=0` (normal `LockFreeWSDeque` growth without OOM frees all tasks on destruction).
  - `CONTROL_WSDEQUE_RLIMIT`: `caught_bad_alloc=1 failed_at=2097152 probes_created=12 probes_destroyed=12 leaked_probes=0 expired_immediately=1 expired_after_deque_dtor=1` (sibling `WSDeque` under identical `RLIMIT_AS` OOM cleans up the rejected task immediately).
  - `CONTROL_NO_BAD_ALLOC` and `CONTROL_FAIL_NEW_TASK` (Level 1): `5/5` pass with `leaked_probes=0`, `leaked_allocs=0`, `leaked_bytes=0`.

### Suggested fix

Hold both heap allocations in `std::unique_ptr` until every throwing operation has succeeded, releasing ownership only immediately before the non-throwing atomic publication (or allocate `Task` after `Grow()` succeeds):

```cpp
// In LockFreeWSDeque::PushBottom(Task task):
int64_t b = bottom_.load(std::memory_order_relaxed);
int64_t t = top_.load(std::memory_order_acquire);
CircularArray* arr = array_.load(std::memory_order_relaxed);
if (b - t >= static_cast<int64_t>(arr->capacity) - 1) {
    arr = Grow(arr, t, b);
}
auto ptr = std::make_unique<Task>(std::move(task));
arr->Put(b, ptr.release());
bottom_.store(b + 1, std::memory_order_release);
```

```cpp
// In LockFreeWSDeque::Grow(CircularArray* old, int64_t top, int64_t bottom):
auto grown = std::make_unique<CircularArray>(old->capacity * 2);
for (int64_t i = top; i < bottom; ++i) {
    grown->Put(i, old->Get(i));
}
retired_.push_back(old);
CircularArray* raw = grown.release();
array_.store(raw, std::memory_order_release);
return raw;
```

- **Fix verification status**: Not tested (confirmation ran read-only against unmodified source).

## Bug 9: Multi-Argument ThreadPool::Submit() Uses std::bind, Silently Copying References and Breaking Move-Only Arguments

**Location**: `include/wstp/thread_pool.h:155-156` (pre-instrumentation `HEAD` `f2d2f59`, definition lines 142-160; instrumented working copy lines 223-224, definition lines 180-231)

### Impact

Any caller of the public multi-argument overload `wstp::ThreadPool::Submit(F&& f, Args&&... args)` experiences two concrete failures (plus unnecessary copies for movable arguments), independent of `ScheduleMode` (`kGlobalQueue`, `kMutexWorkStealing`, or `kLockFreeChaseLev`):

1. **Silent data loss on lvalue-reference parameters (`T&`)**: Submitting a callable taking a non-const lvalue reference with a bare lvalue argument compiles cleanly under `-Wall -Wextra`, runs to completion, and returns a normal result through `std::future`, yet all mutations are applied to a hidden internal copy inside `std::bind` that is destroyed when the task finishes. The caller's variable remains permanently unmodified with no compile-time or runtime diagnostic. By contrast, C++ standard concurrency primitives (`std::async`, `std::thread`) reject bare lvalue binding to `T&` at compile time, requiring explicit `std::ref`.
2. **Hard compilation failure on move-only arguments**: Passing a move-only object (such as `std::unique_ptr<T>`) by value (`T`) or rvalue reference (`T&&`) via `std::move(...)` fails to compile even though `Submit`'s own signature (`std::invoke_result_t<F, Args...>`) accepts the call and the single-argument overload `Submit(F&&)` supports move-only task state.
3. **Unexpected extra copy on movable-and-copyable rvalues**: Passing `std::move(obj)` to a by-value parameter invokes the copy constructor when the task executes, even though each submitted `std::packaged_task` runs at most once.

### Trigger scenario

No special timing, thread count, or `ScheduleMode` configuration is required; the issue triggers deterministically on the first call to `ThreadPool::Submit(F&& f, Args&&... args)` under C++17/C++20:

1. **Silent lost mutation (runtime)**:
   1. Construct a `wstp::ThreadPool` in any mode (`kGlobalQueue`, `kMutexWorkStealing`, or `kLockFreeChaseLev`).
   2. Declare `int caller_var = 10;` (or `std::vector<int> out = {1, 2, 3};`).
   3. Call `auto fut = pool.Submit([](int& v) { v = 42; return v; }, caller_var);`.
   4. Call `int ret = fut.get();` and inspect `caller_var`. The call compiles with zero warnings, `ret` is `42`, and `caller_var` is still `10`.
2. **Move-only argument rejection (compile time)**:
   1. Create `auto ptr = std::make_unique<int>(42);`.
   2. Call `pool.Submit([](std::unique_ptr<int> p) { return *p; }, std::move(ptr));` or `pool.Submit([](std::unique_ptr<int>&& p) { return *p; }, std::move(ptr));`.
   3. Compilation fails inside `std::packaged_task` / `std::_Bind`.

### Root cause

In `include/wstp/thread_pool.h:50-51` and `include/wstp/thread_pool.h:180-231` (`HEAD` lines 142-160), the multi-argument `ThreadPool::Submit` declares its return type using the undecayed `Args...` (`std::invoke_result_t<F, Args...>`), but constructs the `std::packaged_task<ReturnType()>` using `std::bind`:

```cpp
using ReturnType = std::invoke_result_t<F, Args...>;
using PackagedTask = std::packaged_task<ReturnType()>;

auto task = std::make_shared<PackagedTask>(
        std::bind(std::forward<F>(f), std::forward<Args>(args)...));
```

`std::bind` stores decayed copies (`std::decay_t<Args>...`) of its bound arguments and—because bind wrappers are designed to be reusable across multiple invocations—forwards those stored members to `f` as **lvalues** (`std::get<I>(bound_args)` without `std::move`):

- When `f` expects `T&` and the caller passes a bare lvalue `x`, `std::invoke_result_t<F, T&>` succeeds, `std::bind` silently copies `x` into its internal storage, and `operator()()` binds `T&` to that internal copy rather than to `x` (or rejecting it at compile time as `std::thread`/`std::async` do when invoking with rvalues).
- When `f` expects a move-only `T` by value or `T&&`, `std::invoke_result_t<F, T>` succeeds, `std::bind` moves the argument into internal storage, and `std::packaged_task` then fails to instantiate because invoking `std::_Bind&()` passes the stored `std::unique_ptr<T>` as an lvalue (`std::unique_ptr<T>&`), which is neither copy-constructible nor bindable to `std::unique_ptr<T>&&`.
- Even for movable-and-copyable rvalues passed with `std::move`, `std::bind` passes the stored value as an lvalue, forcing a copy on invocation despite single-shot execution.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 7/7 |

- **Test script**: `repro/test_bugCR-D-12_submit_std_bind.sh`
- **Method**: Level 0 (`Public API` only; no source edits, no timing hooks, no state injection)
- **Command**:
  ```bash
  timeout -k 10s 2m repro/test_bugCR-D-12_submit_std_bind.sh < /dev/null
  ```
- **Decisive verbatim output** (full log in `confirmation/CR-D-12/repro.log`):
  ```text
  === Compiling Part 1 (Runtime Repro, -Wall -Wextra) ===
  Part 1 compiled cleanly with exit code 0

  === Running Part 1 ===
  --- Part 1a: Lvalue reference (int&) silently copies & discards mutation ---
  [mode=kGlobalQueue] task_returned=42 caller_var=10  => BUG TRIGGERED (mutation applied to discarded internal copy)
  [mode=kMutexWorkStealing] task_returned=42 caller_var=10  => BUG TRIGGERED (mutation applied to discarded internal copy)
  [mode=kLockFreeChaseLev] task_returned=42 caller_var=10  => BUG TRIGGERED (mutation applied to discarded internal copy)

  --- Part 1b: Lvalue reference (std::vector<int>&) silently deep-copies & discards push_back ---
  observed_in_task_size=4 caller_vec_size=3  => BUG TRIGGERED (deep copy mutated and discarded)

  --- Part 1c: std::move(rvalue) copied on invocation inside std::bind ---
  result=7 copies=1 moves=2  => BUG TRIGGERED (unexpected copy of moved rvalue arg)
  ...
  === Part 2a: Compile move-only std::unique_ptr<int> by value with ThreadPool::Submit ===
  Exit code: 1 (non-zero = BUG TRIGGERED: fails to compile)
  <toolchain-lib> error: no type named ‘type’ in ‘class std::result_of<std::_Bind<main()::<lambda(std::unique_ptr<int, std::default_delete<int> >)>(std::unique_ptr<int, std::default_delete<int> >)>&()>’

  === Part 2b: Compile move-only std::unique_ptr<int>&& by rvalue ref with ThreadPool::Submit ===
  Exit code: 1 (non-zero = BUG TRIGGERED: fails to compile)
  <toolchain-lib> error: no type named ‘type’ in ‘class std::result_of<std::_Bind<main()::<lambda(std::unique_ptr<int, std::default_delete<int> >&&)>(std::unique_ptr<int, std::default_delete<int> >)>&()>’
  ```
- **Observed vs. expected**:
  - *Lvalue reference*: Observed silent compilation (`-Wall -Wextra`, exit 0) and lost mutations (`task_returned=42`, `caller_var=10`; `observed_in_task_size=4`, `caller_vec_size=3`). Expected: either compile-time rejection matching `std::async`/`std::thread` (requiring explicit `std::ref`) or reference forwarding—never silent mutation of a discarded copy.
  - *Move-only arguments*: Observed compile failure (exit 1) for both by-value `std::unique_ptr<int>` and rvalue-reference `std::unique_ptr<int>&&`. Expected: compiles and runs, transferring ownership into the task and returning `42`.
  - *Moved rvalue argument*: Observed `copies=1` on invocation. Expected: `copies=0` (move-only transfer into single-shot task).
- **Controls (separate from the table above)**:
  - `std::ref(caller_var)` mutates `caller_var` to `77`, and 1-arg `Submit([p = std::move(up)]() { return *p; })` compiles and returns `99`, isolating the fault to `std::bind` in the multi-argument overload.
  - `std::async` with the exact same move-only calls compiles and prints `[control std::async move-only] by_val=42 by_rval_ref=84`, and `std::async` with bare `int&` fails at compile time (`Exit code: 1`, `no type named 'type' in 'struct std::__invoke_result<main()::<lambda(int&)>, int>'`).

### Suggested fix

Add `#include <tuple>` to `include/wstp/thread_pool.h`, match `std::async`/`std::thread`'s decayed-argument signature (`std::invoke_result_t<std::decay_t<F>, std::decay_t<Args>...>`), and replace `std::bind(...)` with a `mutable` move-capturing lambda using `std::make_tuple` and `std::apply` (C++17-compatible; C++20 can also use init-capture packs):

```cpp
template <typename F, typename... Args>
std::future<std::invoke_result_t<std::decay_t<F>, std::decay_t<Args>...>>
ThreadPool::Submit(F&& f, Args&&... args) {
    using ReturnType = std::invoke_result_t<std::decay_t<F>, std::decay_t<Args>...>;
    if (stopped_.load(std::memory_order_acquire)) {
        std::promise<ReturnType> p;
        p.set_exception(
                std::make_exception_ptr(std::runtime_error("cannot submit to stopped pool")));
        return p.get_future();
    }

    using PackagedTask = std::packaged_task<ReturnType()>;
    auto task = std::make_shared<PackagedTask>(
            [fn = std::forward<F>(f),
             bound_args = std::make_tuple(std::forward<Args>(args)...)]() mutable -> ReturnType {
                return std::apply(std::move(fn), std::move(bound_args));
            });
    std::future<ReturnType> future = task->get_future();
    Post([task]() { (*task)(); });
    return future;
}
```

- **Tested**: Yes, verified in an isolated temporary header override outside `shared-worktree` using `g++ -std=c++17 -O3 -Wall -Wextra -pthread`:
  - Move-only `std::unique_ptr<int>` by value (`42`) and by `&&` (`84`) both compile and pass.
  - Explicit `std::ref(x)` mutates `x` in place (`10 -> 77`).
  - `std::move(Tracker)` executes with `copies=0, moves=3`.
  - Value arguments and `std::function<int(int, int)>` pass.
  - Bare `int&` without `std::ref` is rejected at compile time (`FIX_BARE_REF_COMPILE_EXIT=1`, `no type named 'type' in 'struct std::invoke_result<main()::<lambda(int&)>, int>'`), matching `std::async`.

## Bug 10: Unsynchronized Snapshot Drift and Accounting Mismatch in LockFreeWSDeque::Size(), GetStats(), and WorkerLoopChaseLev

**Location**: `include/wstp/lockfree_ws_deque.h:120-124`, `src/thread_pool.cc:333-348`, `src/thread_pool.cc:392-398`, `src/thread_pool.cc:408-421` (uninstrumented HEAD; lines `356-360`, `967-997`, `1174-1180`, `1190-1203` in the instrumented worktree)

### Impact

Three distinct observation and accounting defects affect callers of `LockFreeWSDeque` and `ThreadPool`:

1. **Unbounded phantom queue depth (`LockFreeWSDeque::Size()` and `ThreadPool::QueueSize()`):** Concurrent readers can observe arbitrarily inflated sizes far exceeding both true occupancy and deque capacity (observed up to `30,309` on a capacity-4 `LockFreeWSDeque` and `1,834` on a capacity-1024 `ThreadPool` deque when at most `1` task was ever queued). Callers using `Size()` or `QueueSize()` for load shedding, backpressure, or capacity monitoring receive false spike readings. The underlying deque state is not corrupted, and subsequent calls read fresh values, but the bogus value is returned directly to the caller without masking.
2. **Impossible completion/submission snapshots (`ThreadPool::GetStats()`):** Under concurrent task submission and execution across all three scheduling modes (`kGlobalQueue`, `kMutexWorkStealing`, `kLockFreeChaseLev`), `GetStats()` returns snapshots where `total_tasks_completed > total_tasks_submitted` (observed excess up to `+1,601`). Callers deriving in-flight task counts via unsigned `size_t` subtraction `st.total_tasks_submitted - st.total_tasks_completed` suffer integer underflow (wrapping to `18446744073709550015`).
3. **Permanent `steal_attempts` undercounting (`WorkerLoopChaseLev`):** When `lf_deques_[victim]->StealTop()` misses and execution falls back to `deques_[victim]->StealTop()`, `steal_attempts` is incremented only once for two `StealTop()` operations. This undercount is permanently retained in `worker_stats_[i].steal_attempts` even after `pool.Stop()`. The in-repo consumer `bench/pool_cli_bench.cpp:142-148` computes `row.steal_success_pct = 100.0 * row.successful_steals / row.steal_attempts` and compares `chase_lev_lf` against `mutex_ws`, reporting `97.66%–99.90%` steal success when 100% of lock-free `StealTop()` calls failed (actual `StealTop()` success rate `<= 50.00%`).

### Trigger scenario

1. **Phantom `Size()` / `QueueSize()`:**
   - **Configuration:** Either a `wstp::LockFreeWSDeque(4)` directly or `wstp::ThreadPool(2, ScheduleMode::kLockFreeChaseLev)`.
   - **Sequence:**
     1. A worker repeatedly performs single-element `PushBottom` + `PopBottom` cycles (or push + steal cycles), keeping true occupancy in `{0, 1}` while monotonically advancing both `top_` and `bottom_`.
     2. A concurrent reader calls `deque.Size()` or `pool.QueueSize()`, loads `t = top_.load(acquire)`, is preempted while `K` cycles advance `top_` and `bottom_` by `K`, then resumes and loads `b = bottom_.load(acquire)`.
     3. `Size()` returns `b - t = K + current_occupancy`, arbitrarily exceeding capacity.
2. **Inverted `GetStats()` snapshot:**
   - **Configuration:** `wstp::ThreadPool(8, mode)` in any `ScheduleMode`.
   - **Sequence:**
     1. External producers continuously call `pool.Post([]() {})` while workers complete tasks.
     2. An observer calls `pool.GetStats()`. It loads `submitted_count_` first, then loops over `worker_stats_[0..7].completed`.
     3. Tasks submitted and completed during that loop are reflected in `total_tasks_completed` but not `total_tasks_submitted`, returning `total_tasks_completed > total_tasks_submitted`.
3. **Undercounted `steal_attempts` in `WorkerLoopChaseLev`:**
   - **Configuration:** `wstp::ThreadPool(2, ScheduleMode::kLockFreeChaseLev)`.
   - **Sequence:**
     1. Worker 0 is busy executing a task while external `pool.Post(...)` calls enqueue `2,000` tasks (which land exclusively in `deques_[*]`; `lf_deques_[*]` remains empty).
     2. Worker 1 drains its own inbox and steals `1,000` tasks from Worker 0: each steal fails `lf_deques_[0]->StealTop()` (`kEmpty`) and then succeeds on `deques_[0]->StealTop()`, executing `>= 2,000` `StealTop()` calls while incrementing `steal_attempts` only once per victim probe.
     3. Both active-window and post-`Stop()` calls to `pool.GetStats()` report `successful_steals / steal_attempts` near `98%–99.9%`.

### Root cause

1. **`LockFreeWSDeque::Size()`** (`include/wstp/lockfree_ws_deque.h:356-360`; HEAD lines `120-124`) and **`ThreadPool::QueueSize()`** (`src/thread_pool.cc:1174-1180`; HEAD lines `392-398`):
   - `Size()` executes `int64_t t = top_.load(acquire); int64_t b = bottom_.load(acquire); return b > t ? static_cast<size_t>(b - t) : 0;`.
   - Because both `top_` and `bottom_` advance monotonically across steals and single-element owner pops (`PopBottom` increments `top_` via CAS when `t == b` and restores `bottom_ = b + 1`), loading `top_` first pairs an older `t` with a much newer `b`. There is no reverse-order load (`bottom_` before `top_`), no retry when `top_` changes, and no capacity bound.
2. **`ThreadPool::GetStats()`** (`src/thread_pool.cc:1190-1203`; HEAD lines `408-421`):
   - Every submission path increments `submitted_count_` before enqueuing the task, and workers increment `worker_stats_[i].completed` only after executing it.
   - `GetStats()` reads `submitted_count_` **before** summing `worker_stats_[0..num_threads_-1].completed` (all with `memory_order_relaxed`), inverting the causal order and permitting newer completions to outrun the earlier submission count.
3. **`ThreadPool::WorkerLoopChaseLev()`** (`src/thread_pool.cc:967-997`; HEAD lines `333-348`):
   - Inside the victim loop, `stats.steal_attempts.fetch_add(1, memory_order_relaxed)` is executed once before calling `lf_deques_[victim]->StealTop(...)`. When that steal returns `kEmpty` or `kAbort`, execution falls through to `deques_[victim]->StealTop()` without incrementing `stats.steal_attempts` for the second steal operation, yet increments `stats.successful_steals` if the inbox steal succeeds.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API (`LockFreeWSDeque::Size()` > capacity 4, true occupancy <= 1) | 5/5 |
| Public API (`ThreadPool::QueueSize()` > true max 1 / > deque capacity 1024) | 5/5 (2/5 > capacity 1024) |
| Public API (`ThreadPool::GetStats()` `completed > submitted`, 3 modes) | 15/15 |
| Public API (`WorkerLoopChaseLev` `steal_attempts` undercount, active + post-`Stop()`) | 5/5 |

- **Test path:** `repro/test_bugCR-D-13_snapshot_accounting.cpp`
- **Method:** Level 0 (`Public API`), zero source modifications, zero failpoints.
- **Exact command:**
```bash
SRC=confirmation/shared-worktree
OUT=confirmation/CR-D-13
REPRO=repro/test_bugCR-D-13_snapshot_accounting.cpp
LIBSTDCXX_DIR=$(dirname $(readlink -f $(g++ -print-file-name=libstdc++.so.6)))
timeout -k 10s 2m g++ -std=c++17 -O3 -Wall -Wextra -pthread \
  -I"$SRC/include" "$SRC/src/ws_deque.cc" "$SRC/src/thread_pool.cc" "$REPRO" \
  -Wl,-rpath,"$LIBSTDCXX_DIR" -o "$OUT/test_bugCR-D-13_snapshot_accounting" < /dev/null && \
timeout -k 10s 2m "$OUT/test_bugCR-D-13_snapshot_accounting" < /dev/null | tee "$OUT/repro_level0.log"
```
- **Decisive verbatim output lines** (full log at `confirmation/CR-D-13/repro_level0.log`):
```text
[A1 LockFreeWSDeque::Size() trial 4/5] triggered=YES max_observed=30309 (cap=4, max_true_occupancy=1) over_cap_hits=312/281477625
Summary A1: 5/5 trials observed Size() > capacity(4) with true occupancy <= 1

[A2 ThreadPool::QueueSize() trial 3/5] over_true=YES over_cap=YES max_observed=1834 (true_max=1, deque_cap=1024) over_true_hits=88 over_cap_hits=3 reads=510101 chain_steps=530066
[A2 ThreadPool::QueueSize() trial 5/5] over_true=YES over_cap=YES max_observed=1777 (true_max=1, deque_cap=1024) over_true_hits=70 over_cap_hits=3 reads=692731 chain_steps=579067
Summary A2: 5/5 over true_max(1), 2/5 over deque_cap(1024)

[B GetStats() kGlobalQueue       trial 3/5] triggered=YES inversions=5/1753746 worst=(submitted=7296, completed=7314, excess=+18, unsigned_diff=18446744073709551598)
[B GetStats() kMutexWorkStealing trial 2/5] triggered=YES inversions=33/447339 worst=(submitted=48409, completed=49874, excess=+1465, unsigned_diff=18446744073709550151)
[B GetStats() kLockFreeChaseLev  trial 2/5] triggered=YES inversions=18/444027 worst=(submitted=49807, completed=51408, excess=+1601, unsigned_diff=18446744073709550015)

[C WorkerLoopChaseLev steal_attempts trial 4/5] triggered=YES window=(1000/1001, 99.90%) post_Stop=(1000/1007, 99.30%, failed_cas=0) [true StealTop success <= 50.00%]
Summary C: 5/5 trials permanently reported steal_success_pct > 50% (both active window and post-Stop) despite 100% LF StealTop misses
```
- **Observed vs. expected:**
  - `LockFreeWSDeque::Size()` returned up to `30,309` (expected `<= 1`, and strictly `<= capacity` = `4`). `ThreadPool::QueueSize()` returned up to `1,834` (expected `<= 1`, never exceeding deque capacity `1024`).
  - `ThreadPool::GetStats()` returned `completed=51408 > submitted=49807` (expected `total_tasks_completed <= total_tasks_submitted`).
  - `WorkerLoopChaseLev` reported `1000/1007` (`99.30%`) post-`Stop()` steal success when all `lf_deques_` steals missed (expected `steal_attempts >= 2000` and `steal_success_pct <= 50.00%`).
- **Negative controls (reported separately):**
  - Synchronized `WSDeque::Size()` under the identical A1 workload: `max_observed=1 (true_max=1, over_true_hits=0/1430084)`.
  - `ThreadPool::QueueSize()` in `kMutexWorkStealing` under the identical A2 workload: `max_observed=2` (at most `num_threads * 1` due to cross-deque task migration during unlocked summation; never unbounded phantom inflation).

### Suggested fix

Not yet tested against the read-only checkout:

1. **`LockFreeWSDeque::Size()`:** Load `bottom_` **before** `top_` (with `std::atomic_thread_fence(std::memory_order_acquire)` or `std::memory_order_seq_cst` between loads):
   ```cpp
   size_t Size() const {
       int64_t b = bottom_.load(std::memory_order_acquire);
       std::atomic_thread_fence(std::memory_order_seq_cst);
       int64_t t = top_.load(std::memory_order_acquire);
       return b > t ? static_cast<size_t>(b - t) : 0;
   }
   ```
   Because `top_` only moves forward, reading `b` before `t` guarantees `b - t` can never experience unbounded phantom inflation across preemption windows (at worst it underestimates to `0` if items were consumed after reading `b`). Alternatively, retry if `top_` changed around loading `bottom_`.
2. **`ThreadPool::GetStats()`:** Sum all `worker_stats_[i]` fields **before** loading `submitted_count_` (and pair `submitted_count_` / `completed` with release-acquire ordering or an acquire fence between the worker loop and `submitted_count_.load(std::memory_order_acquire)`), so every task counted in `total_tasks_completed` is guaranteed to be reflected in `total_tasks_submitted` (`completed <= submitted`).
3. **`ThreadPool::WorkerLoopChaseLev()`:** Increment `stats.steal_attempts.fetch_add(1, std::memory_order_relaxed)` a second time right before calling `deques_[victim]->StealTop()` (or track inbox steals in a distinct counter if `steal_attempts` is intended only for Chase-Lev steals, and keep `successful_steals` matched to the same definition).

## Bug 11: Double std::thread::hardware_concurrency() Invocation in ThreadPool Constructor Risks worker_stats_ Size Mismatch

**Conditions** · Requires reported concurrency to drop mid-constructor; triggered by timing file-descriptor exhaustion at a one-second boundary

**Location**: `src/thread_pool.cc:45,50-51`

### Impact

Constructing a `wstp::ThreadPool` with default thread count (`num_threads == 0`, including default construction `ThreadPool()`) can allocate `worker_stats_` with fewer `WorkerCounters` elements than `num_threads_`. Every spawned worker with `worker_id >= allocated_length` immediately performs out-of-bounds 8-byte atomic `fetch_add` writes past the end of the `worker_stats_` heap allocation, and `GetStats()` performs out-of-bounds reads across `[0, num_threads_)`. All three scheduling modes (`kGlobalQueue`, `kMutexWorkStealing`, `kLockFreeChaseLev`) are affected. The mismatch is permanent for the lifetime of the `ThreadPool` instance: `num_threads_` is `const`, `worker_stats_` is never resized or bounds-checked, and the pool does not recover. Under AddressSanitizer the process aborts immediately with `heap-buffer-overflow`; in non-ASan builds the out-of-bounds atomic writes silently corrupt adjacent heap memory or crash the process.

### Trigger scenario

Required configuration: any `wstp::ThreadPool(0, mode)` or `wstp::ThreadPool(0, use_work_stealing)` call on a host with `hardware_concurrency() > 1` where the OS/C-library concurrency query returns a smaller value on the second call than on the first (for example, Linux/glibc `get_nprocs()` crossing its 1-second `time(NULL)` cache boundary during transient `EMFILE` file-descriptor exhaustion, CPU hotplug offlining a core, container LXCFS cgroup CPU-quota shrink, or musl `sched_setaffinity()` narrowing).

1. Thread T0 invokes `wstp::ThreadPool(0, mode)` shortly before a `time(NULL)` 1-second rollover while the process is near its `RLIMIT_NOFILE` open-file limit (1 free FD slot).
2. In the constructor initializer list, the first `std::thread::hardware_concurrency()` call enters glibc `get_nprocs()`, reads `time(NULL) == S`, opens `/sys/devices/system/cpu/online`, parses `88`, closes the FD, and initializes `num_threads_ = 88`.
3. While `global_queue_` (`std::make_unique<GlobalQueueImpl>()`) is allocated and constructed, `time(NULL)` advances to `S + 1` and concurrent I/O briefly occupies the remaining FD slot (`EMFILE`).
4. The second `std::thread::hardware_concurrency()` call enters `get_nprocs()`, sees `time(NULL) == S + 1` (cache miss), fails to open `/sys/devices/system/cpu/online`, `/proc/stat`, and `/proc/cpuinfo` with `EMFILE`, and falls back to returning `1`.
5. `worker_stats_` is allocated as `std::make_unique<WorkerCounters[]>(1)` (64 bytes), while `InitWorkers()` spawns `num_threads_` (88) workers.
6. Workers `1..87` immediately execute atomic `fetch_add` writes on `worker_stats_[worker_id]` (and `GetStats()` reads `worker_stats_[0..87]`), writing up to `87 * 64 = 5,568` bytes past the 64-byte allocation.

### Root cause

In `src/thread_pool.cc:56-68` (`HEAD` lines 44–56), `ThreadPool::ThreadPool(size_t num_threads, ScheduleMode mode)` evaluates `std::thread::hardware_concurrency()` twice in its member initializer list instead of reusing the already-initialized `num_threads_` member (which precedes `worker_stats_` in declaration order in `include/wstp/thread_pool.h:101-120`):

```cpp
ThreadPool::ThreadPool(size_t num_threads, ScheduleMode mode)
        : num_threads_(num_threads == 0 ? std::thread::hardware_concurrency() : num_threads),
          mode_(mode),
          use_work_stealing_(mode != ScheduleMode::kGlobalQueue),
          stopped_(false),
          global_queue_(std::make_unique<GlobalQueueImpl>()),
          worker_stats_(std::make_unique<WorkerCounters[]>(
                  num_threads == 0 ? std::thread::hardware_concurrency() : num_threads)) {
    if (num_threads_ == 0) {
        throw std::invalid_argument("num_threads must be > 0");
    }
    InitWorkers();
}
```

The constructor only validates `num_threads_ == 0` and never checks that `worker_stats_` has length `num_threads_`. `InitWorkers()` then launches `num_threads_` threads whose loops (`WorkerLoopGlobalQueue` at `HEAD` line 154 / worktree line 374, `WorkerLoopWorkStealing` at `HEAD` line 196 / worktree line 541, `WorkerLoopChaseLev` at `HEAD` line 289 / worktree line 881) bind `WorkerCounters& stats = worker_stats_[worker_id]` and perform unchecked atomic writes; `GetStats()` (`HEAD` lines 408–421 / worktree lines 1190–1203) likewise iterates `0..num_threads_-1` without bounds checking.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/11624 |
| Controlled timing | 5/5 |

Additional single-run checks with the same Controlled timing harness also triggered immediately on `kMutexWorkStealing` (1/1) and `kLockFreeChaseLev` (1/1).

- **Test file**: `repro/test_bugCR-D-14_double_hw_concurrency.cpp`
- **Method**: Level 1 (`Controlled timing`) — zero modifications to `src/thread_pool.cc` or `include/wstp/thread_pool.h`; calls unmodified public constructor `wstp::ThreadPool(0, mode)` aligned to the Linux `CLOCK_REALTIME_COARSE` jiffy where `time(NULL)` rolls over while a concurrent thread briefly opens `/dev/null` up to `RLIMIT_NOFILE`.
- **Exact build and run commands**:

```bash
SRC_ROOT=confirmation/shared-worktree
WORK_DIR=confirmation/CR-D-14
REPRO=repro/test_bugCR-D-14_double_hw_concurrency.cpp
LIBSTDCXX_DIR=$(dirname $(readlink -f $(g++ -print-file-name=libstdc++.so.6)))

timeout -k 10s 60s g++ -std=c++17 -O2 -g -fsanitize=address -fno-omit-frame-pointer -pthread \
  -I"$SRC_ROOT/include" \
  "$SRC_ROOT/src/ws_deque.cc" "$SRC_ROOT/src/thread_pool.cc" "$REPRO" \
  -Wl,-rpath,"$LIBSTDCXX_DIR" -o "$WORK_DIR/test_bugCR-D-14" < /dev/null

# Measured Level 1 batch (kGlobalQueue)
ASAN_OPTIONS=detect_leaks=0:symbolize=1 timeout -k 10s 40s "$WORK_DIR/test_bugCR-D-14" --level1 8 global < /dev/null

# Additional modes (kMutexWorkStealing and kLockFreeChaseLev)
ASAN_OPTIONS=detect_leaks=0:symbolize=1 timeout -k 10s 40s "$WORK_DIR/test_bugCR-D-14" --level1 8 ws < /dev/null
ASAN_OPTIONS=detect_leaks=0:symbolize=1 timeout -k 10s 40s "$WORK_DIR/test_bugCR-D-14" --level1 8 chaselev < /dev/null

# Negative control (explicit num_threads = 88)
ASAN_OPTIONS=detect_leaks=0:symbolize=1 timeout -k 10s 40s "$WORK_DIR/test_bugCR-D-14" --control 5 global < /dev/null
```

- **Decisive verbatim output (`kMutexWorkStealing`, showing both the 64-byte `WorkerCounters[1]` allocation site and the out-of-bounds atomic write)**:

```text
[level1] baseline std::thread::hardware_concurrency() = 88, mode=kMutexWorkStealing
[level1] trial 1 (lead=45us): constructing ThreadPool(0, kMutexWorkStealing)...
=================================================================
==72099==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x60a000000090 at pc 0x0000004134f3 bp 0x7f6b16d28eb0 sp 0x7f6b16d28ea8
WRITE of size 8 at 0x60a000000090 thread T3
    #0 0x4134f2 in std::__atomic_base<unsigned long>::fetch_add(unsigned long, std::memory_order) <toolchain-lib>
    #1 0x4134f2 in wstp::ThreadPool::WorkerLoopWorkStealing(unsigned long) confirmation/shared-worktree/src/thread_pool.cc:596
...
0x60a000000090 is located 16 bytes to the right of 64-byte region [0x60a000000040,0x60a000000080)
allocated by thread T0 here:
    #0 0x7f6b1bc74815 in operator new[](unsigned long, std::align_val_t) (<toolchain-lib>)
    #1 0x417d4b in std::_MakeUniq<wstp::ThreadPool::WorkerCounters []>::__array std::make_unique<wstp::ThreadPool::WorkerCounters []>(unsigned long) <toolchain-lib>
    #2 0x417d4b in wstp::ThreadPool::ThreadPool(unsigned long, wstp::ScheduleMode) confirmation/shared-worktree/src/thread_pool.cc:63
```

- **Decisive verbatim output (`kGlobalQueue`, batch run 1 of 5/5)**:

```text
[level1] baseline std::thread::hardware_concurrency() = 88, mode=kGlobalQueue
[level1] trial 1 (lead=45us): constructing ThreadPool(0, kGlobalQueue)...
=================================================================
==71970==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x60a0000000b0 at pc 0x00000040b664 bp 0x7f1b77609c60 sp 0x7f1b77609c58
WRITE of size 8 at 0x60a0000000b0 thread T3
    #0 0x40b663 in std::__atomic_base<unsigned long>::fetch_add(unsigned long, std::memory_order) <toolchain-lib>
    #1 0x40b663 in wstp::ThreadPool::WorkerLoopGlobalQueue(unsigned long) confirmation/shared-worktree/src/thread_pool.cc:414
```

- **Decisive verbatim output (`kLockFreeChaseLev`)**:

```text
==72203==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x60a000000110 at pc 0x000000410b37 bp 0x7f7033c34c20 sp 0x7f7033c34c18
WRITE of size 8 at 0x60a000000110 thread T5
    #0 0x410b36 in std::__atomic_base<unsigned long>::fetch_add(unsigned long, std::memory_order) <toolchain-lib>
    #1 0x410b36 in wstp::ThreadPool::WorkerLoopChaseLev(unsigned long) confirmation/shared-worktree/src/thread_pool.cc:967
...
0x60a000000110 is located 16 bytes to the right of 64-byte region [0x60a0000000c0,0x60a000000100)
allocated by thread T0 here:
    #2 0x417d4b in wstp::ThreadPool::ThreadPool(unsigned long, wstp::ScheduleMode) confirmation/shared-worktree/src/thread_pool.cc:63
```

- **Observed vs. expected behavior**: Observed immediate `heap-buffer-overflow` (64-byte allocation for 1 `WorkerCounters` element while 88 workers write `worker_stats_[worker_id]`). Expected `worker_stats_` to always have `num_threads_` elements so all `num_threads_` workers and `GetStats()` access in-bounds memory cleanly.
- **Negative control**: Running `--control 5 global` with explicit `ThreadPool(88, kGlobalQueue)` under identical `RLIMIT_NOFILE` and jiffy-boundary conditions completed `5/5` trials cleanly with exit code `0` (`[control] completed 5 trials without crash`), confirming the overflow is caused solely by the double `std::thread::hardware_concurrency()` invocation when `num_threads == 0`.

### Suggested fix

Reuse the already-initialized `num_threads_` member when allocating `worker_stats_` in `ThreadPool::ThreadPool(size_t num_threads, ScheduleMode mode)` (`src/thread_pool.cc:50-51` in `HEAD`, lines 62–63 in `shared-worktree`), or defer allocating `worker_stats_` until after the `if (num_threads_ == 0)` check:

```cpp
ThreadPool::ThreadPool(size_t num_threads, ScheduleMode mode)
        : num_threads_(num_threads == 0 ? std::thread::hardware_concurrency() : num_threads),
          mode_(mode),
          use_work_stealing_(mode != ScheduleMode::kGlobalQueue),
          stopped_(false),
          global_queue_(std::make_unique<GlobalQueueImpl>()),
          worker_stats_(std::make_unique<WorkerCounters[]>(num_threads_)) {
    if (num_threads_ == 0) {
        throw std::invalid_argument("num_threads must be > 0");
    }
    InitWorkers();
}
```

Because `num_threads_` is declared before `worker_stats_` in `include/wstp/thread_pool.h:101-120`, `num_threads_` is guaranteed to be initialized first and `std::thread::hardware_concurrency()` is queried at most once. Fix was not applied or tested in the read-only shared worktree.

## Bug 12: WSTP_CACHELINE_PADDING and WSTP_CACHELINE_ALIGN Macro Name Collisions, Unqualified Symbols, and Padding Bugs

**Conditions** · Existing internal thread-pool and deque code is unaffected because it aligns single fields inside the library namespace

**Location**: `include/wstp/cache_padding.h:12-32` (`include/wstp/cache_padding.h:12`, `include/wstp/cache_padding.h:18-22`, `include/wstp/cache_padding.h:31-32`)

### Impact

External callers that include the public header `include/wstp/cache_padding.h` (directly or transitively via `include/wstp/thread_pool.h` / `include/wstp/lockfree_ws_deque.h`) outside `namespace wstp` cannot compile any declaration using `WSTP_CACHELINE_ALIGN` or `WSTP_CACHELINE_PADDING`. Even inside `namespace wstp`, any struct invoking `WSTP_CACHELINE_PADDING` more than once fails to compile due to duplicate member redeclaration (`padding_after_`). When `WSTP_CACHELINE_PADDING` does compile for a single use inside `namespace wstp`, passing an exact multiple of 64 bytes wastes an extra 64-byte cache line (shifting the following field from offset 64 to 128), and following the header's own documented usage example (`WSTP_CACHELINE_PADDING(1)` after `int a`) permanently misaligns field `b` to offset 68 (`68 % 64 == 4`) rather than the next 64-byte cache-line boundary. None of these failures recover at compile time or runtime. Existing in-repo uses (`include/wstp/thread_pool.h:74,106-109` and `include/wstp/lockfree_ws_deque.h:423-425`) only avoid compilation failure because they expand `WSTP_CACHELINE_ALIGN` exclusively inside `namespace wstp` and never invoke `WSTP_CACHELINE_PADDING`.

### Trigger scenario

Compile any standard C++17 translation unit against `-Iinclude` that includes `"wstp/cache_padding.h"` (or `"wstp/thread_pool.h"`) and exercises the exported macros:

1. **Unqualified `WSTP_CACHELINE_ALIGN` outside `namespace wstp`**: Declare `struct ExternalAligned { WSTP_CACHELINE_ALIGN int counter; };` at global or user namespace scope → compilation fails because `kCacheLineSize` is unqualified.
2. **Unqualified `WSTP_CACHELINE_PADDING` outside `namespace wstp`**: Declare `struct ExternalPadded { int a; WSTP_CACHELINE_PADDING(sizeof(int)); int b; };` at global or user namespace scope → compilation fails because `CachePadding` and `kCacheLineSize` are unqualified.
3. **Repeated `WSTP_CACHELINE_PADDING` in one struct**: Inside `namespace wstp`, declare a struct separating three fields `a`, `b`, `c` with two `WSTP_CACHELINE_PADDING(sizeof(int))` invocations → compilation fails with `redeclaration of '...::padding_after_'`.
4. **Preceding member size is a multiple of 64 bytes (`count % 64 == 0`)**: Inside `namespace wstp`, declare `struct ExactMultiple64 { char a[64]; WSTP_CACHELINE_PADDING(sizeof(a)); int b; };` → `padding_after_` adds 64 extra bytes, placing `b` at offset `128` (`sizeof == 132`) instead of offset `64` (`sizeof == 68`).
5. **Documented usage comment (`include/wstp/cache_padding.h:18-22`)**: Inside `namespace wstp`, copy `struct Foo { int a; WSTP_CACHELINE_PADDING(1); int b; };` → `padding_after_` is 63 bytes after a 4-byte `int`, so `b` is placed at offset `68` (`68 % 64 == 4`, not cache-line aligned) with `sizeof == 72`.

### Root cause

In `include/wstp/cache_padding.h:6-34`:

- **Lines 12 & 31–32 (unqualified macro symbols)**: Preprocessor `#define` directives ignore C++ namespaces even when textually nested inside `namespace wstp { ... }`:
  ```cpp
  #define WSTP_CACHELINE_ALIGN alignas(kCacheLineSize)
  ...
  #define WSTP_CACHELINE_PADDING(count) \
      CachePadding<kCacheLineSize - ((count) % kCacheLineSize)> padding_after_
  ```
  Expanding either macro outside `namespace wstp` performs unqualified lookup on `kCacheLineSize` and `CachePadding`, failing compilation.
- **Line 32 (hardcoded member identifier)**: The macro always names the member `padding_after_` instead of generating a unique identifier (e.g., via token concatenation with `__LINE__` or `__COUNTER__`), causing an immediate duplicate-member compile error on a second invocation in the same struct.
- **Line 32 (modulo boundary bug)**: For any `count` with `count % 64 == 0`, `kCacheLineSize - ((count) % kCacheLineSize)` evaluates to `64 - 0 == 64`, inserting a full redundant 64-byte `CachePadding<64>` member after an already cache-line-aligned boundary.
- **Lines 18–22 (misaligned usage comment)**: The doc comment passes `1` (member count) instead of `sizeof(int)` (`4` bytes) to `WSTP_CACHELINE_PADDING(1)`, which adds 63 bytes after 4-byte `int a` (offsets `0..3` + `4..66`), forcing 1 byte of struct alignment padding at offset `67` and placing `int b` at offset `68` instead of `64`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |

- **Test file**: `repro/test_bugCR-D-15_cache_padding_macros.sh`
- **Source modification**: None (Level 0 pure public API test compiled against unmodified `shared-worktree/include`).
- **Exact command**:
  ```bash
  timeout -k 10s 1m bash repro/test_bugCR-D-15_cache_padding_macros.sh confirmation/shared-worktree < /dev/null 2>&1 | tee confirmation/CR-D-15/repro.log
  ```
- **Decisive verbatim output** (from `confirmation/CR-D-15/repro.log`):
  ```text
  === Case 1: WSTP_CACHELINE_ALIGN outside namespace wstp ===
  confirmation/shared-worktree/include/wstp/cache_padding.h:12:38: error: ‘kCacheLineSize’ was not declared in this scope; did you mean ‘wstp::kCacheLineSize’?
     12 | #define WSTP_CACHELINE_ALIGN alignas(kCacheLineSize)
        |                                      ^~~~~~~~~~~~~~
  RESULT[Case 1]: COMPILE_FAILED (exit=1) -> REPRODUCED

  === Case 2: WSTP_CACHELINE_PADDING outside namespace wstp ===
  confirmation/shared-worktree/include/wstp/cache_padding.h:32:5: error: ‘CachePadding’ does not name a type
     32 |     CachePadding<kCacheLineSize - ((count) % kCacheLineSize)> padding_after_
        |     ^~~~~~~~~~~~
  RESULT[Case 2]: COMPILE_FAILED (exit=1) -> REPRODUCED

  === Case 3: Multiple WSTP_CACHELINE_PADDING in same struct (inside namespace wstp) ===
  confirmation/shared-worktree/include/wstp/cache_padding.h:32:63: error: redeclaration of ‘wstp::CachePadding<60> wstp::MultiPadded::padding_after_’
     32 |     CachePadding<kCacheLineSize - ((count) % kCacheLineSize)> padding_after_
        |                                                               ^~~~~~~~~~~~~~
  RESULT[Case 3]: COMPILE_FAILED (exit=1) -> REPRODUCED

  === Case 4 (count % 64 == 0 waste), Case 5 (doc comment misalignment), and Control ===
  Case 4 (count=64): sizeof(a)=64, sizeof(padding_after_)=64, offsetof(b)=128 (expected 64), sizeof(ExactMultiple64)=132 (expected 68)
  Case 5 (doc comment Foo): offsetof(a)=0, sizeof(a)=4, sizeof(padding_after_)=63, offsetof(b)=68 (mod 64 = 4, expected 64 / mod 64 = 0), sizeof(DocCommentFoo)=72
  RESULT[Case 4]: WASTED_64B_PADDING -> REPRODUCED
  RESULT[Case 5]: MISALIGNED_OFFSET_68 -> REPRODUCED
  ```
- **Observed vs. expected**:
  - Cases 1–2: Hard compile errors outside `namespace wstp` (expected: public macros compile in any namespace).
  - Case 3: Hard compile error on second `WSTP_CACHELINE_PADDING` in a struct (expected: multiple fields can be padded in one struct).
  - Case 4: `sizeof(padding_after_)=64`, `offsetof(b)=128`, `sizeof=132` (expected: 0 extra padding bytes, `offsetof(b)=64`, `sizeof=68`).
  - Case 5: `offsetof(b)=68` (`68 % 64 == 4`), `sizeof=72` (expected: `offsetof(b)=64`, `64 % 64 == 0`, `sizeof=68`).
- **Control** (single `WSTP_CACHELINE_PADDING(sizeof(int))` and `WSTP_CACHELINE_ALIGN` inside `namespace wstp`):
  ```text
  Control (inside namespace wstp, single sizeof(int)): sizeof(padding_after_)=60, offsetof(b)=64 (mod 64 = 0), alignof(ControlAligned)=64
  RESULT[Control]: PASSED (offsetof(b)=64, alignof=64 inside namespace wstp)
  ```

### Suggested fix

Not yet tested in-tree (read-only shared worktree). In `include/wstp/cache_padding.h`:

1. Qualify symbols with `::wstp::` in both macros:
   ```cpp
   #define WSTP_CACHELINE_ALIGN alignas(::wstp::kCacheLineSize)
   ```
2. Generate unique member names via two-level token concatenation (`WSTP_DETAIL_CONCAT_IMPL(a, b)` / `WSTP_DETAIL_CONCAT(a, b)`) with `__LINE__` (or `__COUNTER__` when available).
3. Avoid wasting 64 bytes when `bytes % kCacheLineSize == 0` without relying on non-standard zero-length arrays (`char padding[0]` fails under `-Wpedantic`):
   - Specialize `template <> struct CachePadding<0> {};` and use `(::wstp::kCacheLineSize - ((bytes) % ::wstp::kCacheLineSize)) % ::wstp::kCacheLineSize` with `[[no_unique_address]]` under C++20; or better for both C++17 and C++20, recommend `WSTP_CACHELINE_ALIGN` on the subsequent member (`alignas(::wstp::kCacheLineSize)`) so zero bytes are added when already aligned and no manual byte-size calculation is needed.
4. Update the usage comment at lines 18–22 from `WSTP_CACHELINE_PADDING(1)` to `WSTP_CACHELINE_PADDING(sizeof(int))` (adding 60 bytes to place `b` at offset `64`), or show `WSTP_CACHELINE_ALIGN` on both `a` and `b`.

## Bug 13: 200us park_cv_.wait_for Timeout Causes Continuous Idle Wakeup Storm and Victim-Mutex Scan Churn

**Location**: `src/thread_pool.cc:248-267`, `src/thread_pool.cc:370-389`

### Impact

Any caller holding an alive, idle `wstp::ThreadPool` in `ScheduleMode::kMutexWorkStealing` or `ScheduleMode::kLockFreeChaseLev` experiences two permanent, unmasked harms for as long as the pool remains idle (`pending_tasks_ == 0` and `stopped_ == false`):

1. **Continuous CPU, context-switch, and victim-mutex churn on idle pools**: In an 8-thread idle pool with zero tasks submitted, workers wake ~3,550–3,650 times/sec/worker, execute ~30,000 voluntary context switches/sec, perform ~3.45M empty victim-mutex lock/unlocks/sec, and burn **84.9%–91.6%** (`kMutexWorkStealing`) to **94.6%–99.1%** (`kLockFreeChaseLev`) of a full CPU core doing no work. By contrast, `ScheduleMode::kGlobalQueue` uses **0.0%** CPU and **1** voluntary context switch over the same 500 ms window.
2. **Telemetry corruption for `ThreadPool::GetStats()` consumers**: Monotonic counters `park_count`, `idle_spins`, and `steal_attempts` (consumed by `bench/pool_cli_bench.cpp:123,130,141-148` and documented in `README.md:509-511`) inflate continuously while zero tasks are submitted. After a 64-task burst followed by 500 ms of idle time, `steal_attempts` inflates by >500× (~3,000 → ~1.7M) and reported `steal_success_pct` collapses from `1.688%` / `1.833%` to `0.003%`. The inflated counters never recover.

### Trigger scenario

1. Construct a `wstp::ThreadPool` with `num_threads >= 2` (e.g., `8`) in `ScheduleMode::kMutexWorkStealing` (`ThreadPool(8, true)`) or `ScheduleMode::kLockFreeChaseLev`.
2. Leave the pool idle with `pending_tasks_ == 0` and `stopped_ == false` (either immediately after construction or between task bursts).
3. Wait 500 ms with zero task submissions while sampling `pool.GetStats()` and process CPU / context switches (`getrusage`).

### Root cause

In both `ThreadPool::WorkerLoopWorkStealing` (`src/thread_pool.cc:248-267` in clean snapshot `f2d2f59`; `#else` branch at `src/thread_pool.cc:769-787` in the shared worktree) and `ThreadPool::WorkerLoopChaseLev` (`src/thread_pool.cc:370-389` in `f2d2f59`; `#else` branch at `src/thread_pool.cc:1151-1169` in the shared worktree), workers park with a fixed 200 µs timeout, discard the `bool` return value of `park_cv_.wait_for`, and unconditionally reset `empty_rounds = 0`:

```cpp
if (++empty_rounds <= 16) {
    stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
    std::this_thread::yield();
    continue;
}

std::unique_lock lock(park_mutex_);
if (pending_tasks_.load(std::memory_order_acquire) > 0 ||
    stopped_.load(std::memory_order_acquire)) {
    continue;
}
waiting_workers_.fetch_add(1, std::memory_order_acq_rel);
stats.park_count.fetch_add(1, std::memory_order_relaxed);
park_cv_.wait_for(lock, std::chrono::microseconds(200), [this]() {
    return pending_tasks_.load(std::memory_order_acquire) > 0 ||
           stopped_.load(std::memory_order_acquire);
});
waiting_workers_.fetch_sub(1, std::memory_order_acq_rel);
empty_rounds = 0;
```

When the 200 µs timeout expires with no work (`pending_tasks_ == 0 && !stopped_`), the worker does not re-check whether work arrived or re-park; it exits the `park_mutex_` scope with `empty_rounds = 0` and loops to the top of `while (true)`. Before parking again, it executes **17 full scan rounds** (16 rounds with `++empty_rounds <= 16` that increment `idle_spins` and call `std::this_thread::yield()`, plus the 17th round that falls through to `park_mutex_`). Each round acquires the local `WSDeque::mutex_` (`PopBottom`, `src/ws_deque.cc:52`) and all `N - 1` victim `WSDeque::mutex_` locks (`StealTop`, `src/ws_deque.cc:77`)—and in `kLockFreeChaseLev`, additionally executes `N` `std::atomic_thread_fence(std::memory_order_seq_cst)` barriers in `LockFreeWSDeque::PopBottom`/`StealTop` (`include/wstp/lockfree_ws_deque.h:223,332`). Every 200 µs wakeup therefore generates exactly `16` `idle_spins` and `17 * (N - 1)` `steal_attempts` (`119` for `N = 8`) per idle worker, while all `N` workers also contend on the shared `park_mutex_` on each wakeup and re-park.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test file**: `repro/test_bugCR-D-16_idle_wakeup_storm.cpp`
- **Method**: Level 0 (`Public API`) — no source modifications, no internal hooks, 5 trials of `kMutexWorkStealing` + 5 trials of `kLockFreeChaseLev` (`10/10` reproduced), plus 5 negative-control trials of `kGlobalQueue` (`0/5`) and a `GetStats()` burst+idle consumer check.
- **Exact command**:
```bash
SRC=confirmation/shared-worktree
REPRO=repro/test_bugCR-D-16_idle_wakeup_storm.cpp
WORK=confirmation/CR-D-16
LIBSTDCXX_DIR=$(dirname $(readlink -f $(g++ -print-file-name=libstdc++.so.6)))
timeout -k 10s 60s g++ -std=c++17 -O3 -Wall -Wextra -pthread -I"$SRC/include" "$SRC/src/ws_deque.cc" "$SRC/src/thread_pool.cc" "$REPRO" -Wl,-rpath,"$LIBSTDCXX_DIR" -o "$WORK/test_bugCR-D-16_idle_wakeup_storm" < /dev/null && \
timeout -k 10s 60s "$WORK/test_bugCR-D-16_idle_wakeup_storm" < /dev/null | tee "$WORK/repro.log"
```
- **Decisive verbatim output** (full log in `confirmation/CR-D-16/repro.log`):
```text
--- Control: kGlobalQueue ---
trial=1 mode=kGlobalQueue wall=500.0ms cpu=0.05ms (user=0.01 sys=0.04, 0.0% core) nvcsw=1 nivcsw=0 delta_parks=0 (0.0/s/worker) delta_idle_spins=0 delta_steal_attempts=0
trial=5 mode=kGlobalQueue wall=500.1ms cpu=0.02ms (user=0.00 sys=0.02, 0.0% core) nvcsw=1 nivcsw=0 delta_parks=0 (0.0/s/worker) delta_idle_spins=0 delta_steal_attempts=0

--- Affected: kMutexWorkStealing ---
trial=1 mode=kMutexWorkStealing wall=500.1ms cpu=457.95ms (user=313.86 sys=144.09, 91.6% core) nvcsw=15244 nivcsw=678 delta_parks=14394 (3598.1/s/worker) delta_idle_spins=230301 (16.00/park) delta_steal_attempts=1712865 (119.00/park)
trial=3 mode=kMutexWorkStealing wall=500.1ms cpu=424.52ms (user=258.82 sys=165.70, 84.9% core) nvcsw=15136 nivcsw=576 delta_parks=14615 (3653.3/s/worker) delta_idle_spins=233840 (16.00/park) delta_steal_attempts=1739185 (119.00/park)

--- Affected: kLockFreeChaseLev ---
trial=1 mode=kLockFreeChaseLev wall=500.1ms cpu=475.50ms (user=331.71 sys=143.78, 95.1% core) nvcsw=14793 nivcsw=653 delta_parks=14337 (3583.8/s/worker) delta_idle_spins=229403 (16.00/park) delta_steal_attempts=1706188 (119.01/park)
trial=4 mode=kLockFreeChaseLev wall=500.1ms cpu=495.69ms (user=333.67 sys=162.01, 99.1% core) nvcsw=14610 nivcsw=1224 delta_parks=14185 (3545.8/s/worker) delta_idle_spins=226977 (16.00/park) delta_steal_attempts=1688141 (119.01/park)

--- GetStats() Consumer Impact (64-task burst + 500ms idle) ---
[Consumer GetStats() kGlobalQueue N=8] after_burst: submitted=64 completed=64 parks=49 idle_spins=0 steals=0/0 (0.000%)
[Consumer GetStats() kGlobalQueue N=8] +500ms_idle: submitted=64 completed=64 parks=49 idle_spins=0 steals=0/0 (0.000%)
[Consumer GetStats() kMutexWorkStealing N=8] after_burst: submitted=64 completed=64 parks=11 idle_spins=421 steals=55/3258 (1.688%)
[Consumer GetStats() kMutexWorkStealing N=8] +500ms_idle: submitted=64 completed=64 parks=14556 idle_spins=233124 steals=55/1733975 (0.003%)
[Consumer GetStats() kLockFreeChaseLev N=8] after_burst: submitted=64 completed=64 parks=9 idle_spins=367 steals=54/2946 (1.833%)
[Consumer GetStats() kLockFreeChaseLev N=8] +500ms_idle: submitted=64 completed=64 parks=14206 idle_spins=227507 steals=54/1692283 (0.003%)

=== Summary ===
Control (kGlobalQueue) storm triggered: 0/5
kMutexWorkStealing storm triggered: 5/5
kLockFreeChaseLev storm triggered: 5/5
RESULT: REPRODUCED (Level 0 Public API: 10/10 total affected trials)
```
- **Observed vs Expected**: Expected idle behavior (as demonstrated by `kGlobalQueue` and stated by `include/wstp/thread_pool.h:125`, "avoids 100us fixed busy-sleep") is near-0% CPU, 0 additional `park_count`/`idle_spins`/`steal_attempts`, and unchanged `GetStats()` while idle. Observed behavior is ~85%–99% core burn, exact `16.00` `idle_spins/park` and `119.00` (`17 × 7`) `steal_attempts/park`, and >500× inflation of `GetStats()` counters in 500 ms.

### Suggested fix

1. **Wait until work or shutdown actually arrives instead of returning to the spin-scan loop on timeout**:
   - Pair `pending_tasks_.fetch_add(1, std::memory_order_seq_cst)` (or a `std::atomic_thread_fence(std::memory_order_seq_cst)` before `waiting_workers_.load(std::memory_order_seq_cst)` in `WakeOneWaiter()` and `waiting_workers_.fetch_add(1, std::memory_order_seq_cst)` before checking `pending_tasks_` in the parking path) so no wakeup can be lost across store-load reordering, and replace `park_cv_.wait_for(lock, 200us, pred)` with indefinite `park_cv_.wait(lock, pred)`.
   - Alternatively, if a defensive timeout is kept, loop inside `park_mutex_` (`while (!park_cv_.wait_for(lock, ..., pred))`) or avoid resetting `empty_rounds = 0` when `wait_for` returns `false`, so a timeout with `pending_tasks_ == 0 && !stopped_` does not re-enter the 16-round spin-yield and victim-mutex scan loop or re-increment `park_count`.
2. **Fix status**: Not tested in-tree (the shared worktree is read-only).

