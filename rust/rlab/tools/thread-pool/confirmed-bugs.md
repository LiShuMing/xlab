# Confirmed bugs — rust/rlab/tools/thread-pool

Specular (`--agent=agy`) confirmed 7 bugs (3 Critical, 2 High, 1 Medium, 1 Low) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-worker-initiated-threadpooldrop-triggers-self-join-panic-edeadlk-double-panic-sigabrt-partial-worker-leak-and-non-termination) | Dropping the last shared thread-pool handle from a worker can panic, deadlock, or abort | Reproduced (`repro/test_bugMC-1_worker_self_join.sh`) | Critical | Dropping the final `Arc&lt;ThreadPool>` from a task submitted via `ThreadPool::execute` causes unrecoverable `SIGABRT` during task unwinding, permanent peer deadlock, or self-join `EDEADLK` panics that detach unjoined workers. Process-wide termination and unrecoverable deadlock warrant Critical. |
| [Bug 2](#bug-2-unprotected-eprintln-and-panic-payload-drop-outside-catch_unwind-in-workerrun-silently-kill-workers-discard-queued-tasks-and-cause-spurious-poolerrorshutdown) | Task panics with broken standard error or panicking payloads kill workers and discard queued tasks | Public API (`repro/test_bugMC-2_worker_attrition.sh`) | Critical | Via `ThreadPool::execute`, an ordinary task panic with broken or closed `stderr`, or a panicking panic-payload destructor, permanently kills workers, silently discards already-accepted queued tasks, and bricks the live pool with spurious `PoolError::Shutdown`. Unrecoverable pool outage and silent work loss warrant Critical. |
| [Bug 3](#bug-3-unprotected-eprintln-and-panic-payload-drop-in-threadpoolshutdown_internal-abort-join-loop-mid-way-leaking-remaining-workers-and-causing-double-panic-sigabrt) | Pool shutdown or drop after a task panic with broken standard error or panicking payloads detaches workers or aborts | Public API (`repro/test_bugMC-3_shutdown_unwind.sh`) | Critical | After a worker panics under broken `stderr` or a panicking payload destructor, `ThreadPool::shutdown` and `Drop` unwind mid-join, permanently detaching running workers, and abort the entire process with `SIGABRT` if dropped during caller unwinding. Process-wide termination and broken shutdown warrant Critical. |
| [Bug 4](#bug-4-permanent-arcthreadpool-reference-cycle-through-buffered-channel-tasks-when-workers-die-or-block) | Queued tasks holding a shared thread-pool handle leak the pool and workers when all workers block | Public API (`repro/test_bugCR-D-4_arc_cycle_leak.sh`) | High | Submitting tasks capturing `Arc&lt;ThreadPool>` via `ThreadPool::execute` forms a permanent reference cycle if all workers block before dequeuing them, so `drop` leaks the pool, queued task captures, and worker OS threads with no shutdown path. Permanent resource leakage is substantial but bounded to blocked pools. |
| [Bug 5](#bug-5-threadpoolnew0-returns-errpoolerrorspawnerrorinvalidinput-instead-of-panicking-as-documented) | Creating a zero-thread pool returns a misleading spawn error instead of panicking as documented | Public API (`repro/test_bugCR-D-5_zero_threads_contract.sh`) | Low | Calling `ThreadPool::new(0)` without `.unwrap()` returns `Err(PoolError::SpawnError(InvalidInput))` with a misleading spawn-failure message instead of panicking as documented. Invalid pools are still rejected safely with no leaks or crashes, leaving negligible practical impact on normal use. |
| [Bug 6](#bug-6-threadpoolbuildername_prefix-with-interior-nul-byte-panics-in-build-instead-of-returning-errpoolerrorspawnerror) | A null byte in the thread-pool name prefix panics during build instead of returning an error | Public API (`repro/test_bugCR-D-6_nul_name_prefix.sh`) | Medium | Passing a NUL-containing string to `ThreadPoolBuilder::name_prefix` causes fallible `ThreadPoolBuilder::build()` to panic unconditionally instead of returning `Err(PoolError::SpawnError)`. Because failure occurs before spawning any worker with no resource leak and requires malformed NUL input, impact is bounded to caller unwinding. |
| [Bug 7](#bug-7-unvalidated-vecwith_capacityconfignum_threads-panics-on-oversized-num_threads-before-spawning) | Creating a thread pool with an oversized thread count panics or aborts instead of returning an error | Public API (`repro/test_bugCR-D-7_oversized_num_threads.sh`) | High | Passing an oversized `num_threads` to fallible `ThreadPool::new` or `ThreadPoolBuilder::build` bypasses `Result` error handling, causing an undocumented capacity-overflow panic or an uncatchable `SIGABRT` allocation abort before spawning workers. Immediate uncatchable process termination from a fallible constructor is substantial but bounded to oversized counts. |

## Bug 1: Worker-Initiated `ThreadPool::drop` Triggers Self-Join Panic (`EDEADLK`), Double-Panic `SIGABRT`, Partial Worker Leak, and Non-Termination

**Location**: `src/lib.rs:143-165`

### Impact
Any caller that wraps `ThreadPool` in `Arc<ThreadPool>` and moves a clone into a task submitted via `ThreadPool::execute` suffers severe runtime failures whenever external `Arc` handles drop before a worker drops its clone:

- **Immediate process abort (`SIGABRT`, exit code 134)**: If a task holding the final `Arc<ThreadPool>` panics, Rust drops the captured `Arc<ThreadPool>` while already unwinding (`std::thread::panicking() == true`). `ThreadPool::drop` panics on self-join inside the destructor, causing an unrecoverable double-panic abort that bypasses `Worker::run`'s `panic::catch_unwind`.
- **Self-join panic (`EDEADLK`) and partial worker leak**: If a non-panicking task drops the final `Arc<ThreadPool>`, `ThreadPool::drop` panics with `failed to join thread: Resource deadlock avoided (os error 35)` upon reaching the current worker's `JoinHandle`. Unwinding aborts the join loop prematurely: `self.sender` has already been taken (`None`), so `Drop::drop` cannot retry, all remaining workers with higher indices are detached without being joined (violating the graceful-shutdown contract while they are still running tasks), and `Worker::run` logs a spurious task panic even though the task did not panic.
- **Permanent deadlock / non-termination**: If a higher-indexed worker drops the final `Arc<ThreadPool>` before signaling a lower-indexed worker, `shutdown_internal()` blocks forever joining the lower-indexed worker while that worker waits for the dropping worker.

None of these outcomes recover automatically.

### Trigger scenario
Configuration: `thread-pool` crate (snapshot `5aedb70`), Linux, any `ThreadPool` with `num_threads >= 1` (`num_threads = 2` demonstrates all three failure modes).

1. Main thread creates `let pool = Arc::new(ThreadPool::new(2).unwrap());`.
2. Main thread clones `Arc::clone(&pool)` into a closure and submits it via `pool.execute(move || { ... })` (optionally also submitting a second task to worker 1).
3. Main thread drops its external `Arc<ThreadPool>` while the task is queued or running; strong count falls to 1, so `ThreadPool::drop` does not run on the main thread.
4. Worker 0 runs the task and drops the final `Arc<ThreadPool>`:
   - **Normal completion**: `Arc::drop` invokes `ThreadPool::drop` -> `shutdown_internal()` on worker 0's thread -> closes `sender` -> calls `workers[0].thread.join()` on itself -> panics with `EDEADLK` (`os error 35`), unwinding past `workers[1]` without joining it.
   - **Panicking task**: the task panics while `Arc<ThreadPool>` is live in its stack frame -> unwinding drops `Arc<ThreadPool>` -> `ThreadPool::drop` panics on self-join while already unwinding -> immediate `SIGABRT`.
   - **Peer dependency (worker 1 drops last)**: worker 1 enters `ThreadPool::drop` before signaling worker 0 -> `shutdown_internal()` calls `workers[0].thread.join()` first -> permanent AB-BA deadlock.

### Root cause
Line numbers refer to the uninstrumented repository snapshot (`HEAD` = `5aedb70`; in the read-only instrumented checkout, `tla_trace::is_active()` defaults to `false` and executes the same uninstrumented paths).

1. **`ThreadPool` auto-derives `Send + Sync` and accepts `&self` on `execute()`** (`src/lib.rs:68-75`, `HEAD` lines 68–75 and 118–129): `sender: Option<Sender<Message>>`, `workers: Vec<Worker>` (wrapping `Option<JoinHandle<()>>`), and `config: PoolConfig` are all `Send + Sync`, and `execute<F>(&self, f: F)` requires only `F: FnOnce() + Send + 'static`. Thus moving `Arc<ThreadPool>` into submitted tasks is directly permitted by the public API.
2. **Unconditional join of all workers without a current-thread guard** (`HEAD` `tools/thread-pool/src/lib.rs:143-165`; instrumented checkout `src/lib.rs:174-331`):
   - `ThreadPool::drop` calls `self.shutdown_internal()` whenever `self.sender.is_some()`.
   - `shutdown_internal()` drops `self.sender.take()` (setting `self.sender = None`), then loops over `0..self.workers.len()` calling `thread.join()` unconditionally without checking `thread.thread().id() == std::thread::current().id()`.
   - On Linux, `pthread_join` on the calling thread returns `EDEADLK` (`os error 35`), which causes `std::thread::JoinHandle::join()` to panic (rather than return `Err`).
   - Because `shutdown_internal()` unwinds at the current worker's index, every subsequent worker in `self.workers` is dropped detached without joining.
3. **Unwinding interaction with `Worker::run`** (`HEAD` `tools/thread-pool/src/worker.rs:46-56`; instrumented checkout `src/worker.rs:46-59`):
   - `Worker::run` executes `panic::catch_unwind(AssertUnwindSafe(task))`. When `task` finishes normally and drops the last `Arc<ThreadPool>`, `catch_unwind` catches the `EDEADLK` panic only *after* `shutdown_internal()` has aborted the join loop and leaked higher-indexed workers, logging a spurious `Worker 0: task panicked` message.
   - When `task` itself panics, dropping the captured `Arc<ThreadPool>` happens during stack unwinding inside `catch_unwind`, turning the self-join panic into a fatal double-panic `SIGABRT`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 (self-join panic + worker leak) |
| Public API | 5/5 (double-panic `SIGABRT`) |
| Public API | 5/5 (peer-wait deadlock) |

- **Test path**: `repro/test_bugMC-1_worker_self_join.sh`
- **Method**: Level 0 (`Public API` only; standalone offline Rust harness built outside the read-only checkout, zero source modifications, deterministic `Barrier`/`mpsc` synchronization with no sleep delays).
- **Exact command**:
```bash
timeout -k 10s 3m bash repro/test_bugMC-1_worker_self_join.sh < /dev/null 2>&1 | tee confirmation/MC-1/repro.log
```
- **Decisive verbatim output** (from `confirmation/MC-1/repro.log`):

  1. **Self-join `EDEADLK` panic + partial worker leak (5/5)**:
  ```text
  thread 'mc1-worker-0' (66988) panicked at <rustc>/library/std/src/sys/thread/unix.rs:136:9:
  failed to join thread: Resource deadlock avoided (os error 35)
  note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace
  Worker 0: task panicked (Any { .. }); continuing
  CASE=self_join_and_leak
    panicking_on_unwind=true
    post_drop_reached=false
    pool_strong_count_after_drop=0
    worker1_completed_before_pool_drop_returned=false
    captured_panic=[thread=mc1-worker-0] panicked at <rustc>/library/std/src/sys/thread/unix.rs:136:9:
  failed to join thread: Resource deadlock avoided (os error 35)
  RESULT=BUG_REPRODUCED (self-join panic + worker-1 leaked/unjoined)
  SUMMARY_A: 5/5 reproduced
  ```
  2. **Double-panic `SIGABRT` on panicking task holding final `Arc<ThreadPool>` (5/5)**:
  ```text
  thread 'pool-worker-0' (67011) panicked at src/main.rs:179:9:
  intentional user task panic while holding final Arc<ThreadPool>
  note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace

  thread 'pool-worker-0' (67011) panicked at <rustc>/library/std/src/sys/thread/unix.rs:136:9:
  failed to join thread: Resource deadlock avoided (os error 35)
  stack backtrace:
  ...
    18: <std::thread::join_handle::JoinHandle<()>>::join
    19: <thread_pool::ThreadPool>::shutdown_internal
          at .../tools/thread-pool/src/lib.rs:300:49
    20: <thread_pool::ThreadPool as core::ops::drop::Drop>::drop
          at .../tools/thread-pool/src/lib.rs:328:18
  ...
    34: <thread_pool::worker::Worker>::run
          at .../tools/thread-pool/src/worker.rs:52:43
  ...
  thread 'pool-worker-0' (67035) panicked at <rustc>/library/core/src/panicking.rs:233:5:
  panic in a destructor during cleanup
  thread caused non-unwinding panic. aborting.
    exit_code=134
    RESULT=BUG_REPRODUCED (process aborted by SIGABRT, exit_code=134)
  SUMMARY_B: 5/5 reproduced
  ```
  3. **Permanent AB-BA deadlock when worker 1 drops final `Arc<ThreadPool>` while worker 0 waits on worker 1 (5/5)**:
  ```text
  CASE=deadlock_peer_wait
    worker0_waiting_for_worker1=true
    worker1_entered_pool_drop=true
    worker1_exited_pool_drop=false
  RESULT=BUG_REPRODUCED (permanent deadlock: worker-1 joining worker-0 while worker-0 waits on worker-1)
  SUMMARY_C: 5/5 reproduced
  ```

- **Observed vs expected**:
  - **Expected**: Dropping a `ThreadPool` (or panicking inside a task caught by `Worker::run`'s `catch_unwind`) must never self-join with `EDEADLK`, must never trigger a double-panic `SIGABRT`, and must shut down workers without silently abandoning peer workers or deadlocking on self-reentrant drops.
  - **Observed**: Self-join panics with `os error 35` (`EDEADLK`), aborts the join loop before joining worker 1 (`worker1_completed_before_pool_drop_returned=false`), aborts the entire process (`SIGABRT`, exit 134) if the task was panicking, and deadlocks permanently when worker 1 drops the pool while worker 0 waits on worker 1.
- **Negative controls** (executed in the same run):
  - `control_external_drop`: Dropping the final `Arc<ThreadPool>` from the main thread waited for the worker to finish (`worker_completed_before_drop_returned=true`, `RESULT=CONTROL_PASS`).
  - `control_external_drop_task_panic`: A panicking task when the main thread retains `Arc<ThreadPool>` was caught by `Worker::run`, the worker survived, and a follow-up task returned `42` cleanly (`RESULT=CONTROL_PASS`, exit 0).

### Suggested fix
In `ThreadPool::shutdown_internal` (`tools/thread-pool/src/lib.rs:143-156`), detect whether `std::thread::current().id()` belongs to any worker in `self.workers` before joining:
1. Always drop `self.sender.take()` first so the channel closes and idle/finishing workers exit on `Disconnected`.
2. If the current thread is one of the pool's workers:
   - Never call `thread.join()` on the current worker's `JoinHandle` (skip/detach self so `EDEADLK` and double-panic `SIGABRT` cannot occur).
   - Either detach all remaining worker handles when invoked from a worker thread (since `Drop` from a worker cannot synchronously wait for peer workers without risking AB-BA deadlock, and the closed channel guarantees peer workers exit once their current tasks finish), or offload joining the remaining handles to a short-lived helper thread if synchronous join of peer workers is required.
   - Additionally, if callers should be able to submit work without extending pool lifetime, expose a lightweight cloneable `TaskSender` / weak handle (or document that `ThreadPool::drop` from inside a worker detaches rather than blocking on worker join).

*(Not tested: the target checkout is read-only and was not modified.)*

## Bug 2: Unprotected `eprintln!` and Panic Payload `Drop` Outside `catch_unwind` in `Worker::run` Silently Kill Workers, Discard Queued Tasks, and Cause Spurious `PoolError::Shutdown`

**Location**: `src/worker.rs:46-56`, `src/lib.rs:118-134`

### Impact

A single panicking task can permanently kill worker threads in a live `ThreadPool`, silently lose already-accepted work, and brick the pool without `shutdown()` ever being called:

- **Permanent capacity loss & stale reporting (observed)**: Each worker that hits a post-catch panic exits permanently with no respawn, reducing actual concurrency (e.g., 2 → 1 → 0) while `ThreadPool::num_threads()` continues to return the initial configured count.
- **Silent loss of already-accepted tasks (observed)**: Once the last surviving worker dies, its `crossbeam::channel::Receiver<Message>` drops, causing `crossbeam-channel 0.5.15` to eagerly discard every task already accepted by `ThreadPool::execute(...)` (`Ok(())`) and buffered in the queue without executing any of them.
- **Spurious `PoolError::Shutdown` on a live pool (observed)**: Every subsequent `ThreadPool::execute(...)` call fails with `Err(PoolError::Shutdown)` even though `ThreadPool::shutdown()` was never invoked and `self.sender` is still `Some(_)`.
- **Secondary panic during shutdown/drop on broken `stderr` (observed)**: Under a broken `stderr` pipe (`EPIPE`), calling `ThreadPool::shutdown()` (or dropping the pool) panics inside `shutdown_internal()` on its own unprotected `eprintln!` (`tools/thread-pool/src/lib.rs:152`), which would abort the process if triggered while already unwinding.

None of these states recover automatically.

### Trigger scenario

Requires only the default `thread-pool` crate (uninstrumented `HEAD` `5aedb705ce11f9af7c8ed2f779507dd770a73698`, `crossbeam-channel 0.5.15`) and normal public API calls. Two independent triggers reach the same worker-death mechanism:

#### Trigger A — Panicking task with a payload whose `Drop` panics (`std::panic::panic_any`)
1. Create a pool via `ThreadPool::new(2)` (`pool.num_threads() == 2`, 2 live workers verified via a 2-party `Barrier`).
2. Submit a task via `pool.execute(...)` that calls `std::panic::panic_any(PanicOnDrop)` where `PanicOnDrop::drop` panics.
3. Worker 0 catches the initial unwind in `panic::catch_unwind`, logs `Worker 0: task panicked (Any { .. }); continuing`, and then implicitly drops `err: Box<dyn Any + Send>` at the end of the `if let Err(err)` block outside `catch_unwind`. `PanicOnDrop::drop` panics and unwinds out of `Worker::run`, permanently killing Worker 0 while `pool.num_threads()` still returns `2` and live concurrency is reduced to `1`.
4. Submit a gate-holding task on the remaining worker (Worker 1), queue 3 normal tasks via `pool.execute(...)` (all return `Ok(())`), then release the gate so Worker 1 also executes `std::panic::panic_any(PanicOnDrop)`.
5. Worker 1 unwinds out of `Worker::run` and drops the last `Receiver<Message>`. `crossbeam-channel` disconnects receivers and discards all 3 queued tasks unexecuted; subsequent `pool.execute(...)` calls return `Err(PoolError::Shutdown)`.

#### Trigger B — Ordinary `panic!` when `stderr` is a broken pipe (`EPIPE`) or closed fd (`EBADF`)
1. Run a process whose `stderr` pipe reader has closed (e.g., `cmd 2>&1 | head -n 1`, or a detached/daemonized process; Rust's runtime sets `SIGPIPE` to `SIG_IGN`, so `io::stderr` writes return `Err(BrokenPipe)`).
2. Create `ThreadPool::new(1)`, occupy the worker with a gate-holding task, queue 3 normal tasks (`execute` returns `Ok(())`), and release the gate so the worker executes an ordinary `panic!("ordinary task panic")`.
3. `panic::catch_unwind` catches the task panic, then `eprintln!` at `tools/thread-pool/src/worker.rs:51` panics with `BrokenPipe` outside `catch_unwind`.
4. The worker unwinds out of `Worker::run` and drops the last `Receiver<Message>`, silently discarding all 3 accepted queued tasks, leaving `pool.num_threads() == 1`, making subsequent `pool.execute(...)` return `Err(PoolError::Shutdown)`, and causing `pool.shutdown()` to panic at `tools/thread-pool/src/lib.rs:152`.

### Root cause

In uninstrumented `HEAD` (`5aedb70`), `Worker::run` (`tools/thread-pool/src/worker.rs:46-56`) only wraps the task invocation inside `std::panic::catch_unwind`:

```rust
fn run(id: usize, receiver: Receiver<Message>) {
    while let Ok(message) = receiver.recv() {
        match message {
            Message::Work(task) => {
                if let Err(err) = panic::catch_unwind(AssertUnwindSafe(task)) {
                    eprintln!("Worker {id}: task panicked ({err:?}); continuing");
                }
            }
        }
    }
}
```

1. **Unprotected post-catch `eprintln!` (`worker.rs:51`)**: `eprintln!` panics on any `io::stderr()` write error (`EPIPE`, `EBADF`, `ENOSPC`), unwinding straight out of `Worker::run`.
2. **Unprotected implicit `drop(err)` (`worker.rs:52`)**: `err` has type `Box<dyn Any + Send + 'static>` and is dropped outside `catch_unwind`. Any payload passed via `std::panic::panic_any` whose `Drop` panics unwinds straight out of `Worker::run`.
3. **No worker respawn & static `num_threads()` (`worker.rs:33-37`, `lib.rs:132-134`)**: `Worker::spawn` spawns `Self::run` directly with no sentinel/respawn wrapper, and `ThreadPool::num_threads()` returns static `self.config.num_threads`.
4. **Channel disconnect discards queued work and masquerades as shutdown (`lib.rs:123-128`, `crossbeam-channel 0.5.15`)**: When the last worker unwinds and drops its `Receiver<Message>`, `Receiver::drop` (`crossbeam-channel-0.5.15/src/channel.rs:1150-1163`) calls `List::disconnect_receivers()` → `discard_all_messages()` (`flavors/list.rs:568-579`), eagerly dropping all buffered `Message::Work(task)` values unexecuted. `ThreadPool::execute` (`lib.rs:124-126`) maps any `sender.send(...)` `Err` unconditionally to `PoolError::Shutdown`.
5. **Unprotected `eprintln!` during shutdown (`lib.rs:151-153`)**: `shutdown_internal()` also calls `eprintln!` on `thread.join()` errors without handling stderr failures.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |
| Public API | 5/5 |

(Batch 1 = Trigger A: `panic_any(PanicOnDrop)` on a 2-worker pool, 5/5 trials; Batch 2 = Trigger B: ordinary `panic!` with broken-pipe `stderr` on a 1-worker pool, 5/5 trials.)

- **Test file**: `repro/test_bugMC-2_worker_attrition.sh`
- **Method**: Level 0 (`Public API`) — pure black-box binary calling only `ThreadPool::new`, `execute`, `num_threads`, and `shutdown`.
- **Source modification**: None (exports uninstrumented `HEAD` `5aedb70` via `git archive` into a temporary build workspace; zero writes to `shared-worktree`).
- **Exact command**:
  ```bash
  timeout -k 10s 2m repro/test_bugMC-2_worker_attrition.sh < /dev/null 2>&1 | tee confirmation/MC-2/repro.log
  ```
- **Decisive verbatim output** (full log in `confirmation/MC-2/repro.log`):
  ```text
  === Path A: panic_any(PanicOnDrop) outside catch_unwind (Level 0 Public API) ===

  thread 'pool-worker-0' (250378) panicked at repro-bin/src/main.rs:71:9:
  Box<dyn Any>
  note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace
  Worker 0: task panicked (Any { .. }); continuing

  thread 'pool-worker-0' (250378) panicked at repro-bin/src/main.rs:15:9:
  panic payload Drop panicked outside catch_unwind

  thread 'pool-worker-1' (250379) panicked at repro-bin/src/main.rs:120:9:
  Box<dyn Any>
  Worker 1: task panicked (Any { .. }); continuing

  thread 'pool-worker-1' (250379) panicked at repro-bin/src/main.rs:15:9:
  panic payload Drop panicked outside catch_unwind
  Worker 0 panicked during shutdown: Any { .. }
  Worker 1 panicked during shutdown: Any { .. }
  [PATH_A trial=1] triggered=true num_threads_after_1_death=2 concurrent_after_1_death=false queued_accepted=3 queued_dropped=3 queued_executed=0 num_threads_after_all_dead=2 post_execute=Err(Shutdown)
  ...
  === Path B: ordinary panic! with broken-pipe stderr (EPIPE) on eprintln! (Level 0 Public API) ===
  [PATH_B_BROKEN_STDERR trial=1] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=0 post_execute=Err(Shutdown) post_ran=None shutdown_panicked=true
  [PATH_B_BROKEN_STDERR trial=2] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=0 post_execute=Err(Shutdown) post_ran=None shutdown_panicked=true
  [PATH_B_BROKEN_STDERR trial=3] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=0 post_execute=Err(Shutdown) post_ran=None shutdown_panicked=true
  [PATH_B_BROKEN_STDERR trial=4] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=0 post_execute=Err(Shutdown) post_ran=None shutdown_panicked=true
  [PATH_B_BROKEN_STDERR trial=5] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=0 post_execute=Err(Shutdown) post_ran=None shutdown_panicked=true

  SUMMARY: PathA=5/5 PathB=5/5 ControlPass=true
  ```
- **Observed vs expected**:
  - *Observed*: After 1 `PanicOnDrop` task on a 2-worker pool, concurrency permanently drops to 1 (`concurrent_after_1_death=false`) while `num_threads()` still returns `2`. After all workers die (via `PanicOnDrop` or via an ordinary `panic!` under broken-pipe `stderr`), all 3 accepted queued tasks are discarded unexecuted (`queued_accepted=3 queued_dropped=3 queued_executed=0`), `post_execute` returns `Err(Shutdown)`, and under broken-pipe `stderr`, `pool.shutdown()` itself panics (`shutdown_panicked=true`).
  - *Expected* (per `test_worker_survives_task_panic` at `tools/thread-pool/src/lib.rs:227-243` and the log message `"Worker {id}: task panicked (...); continuing"`): Workers survive task panics, preserve pool capacity, execute all queued tasks (`queued_executed=3`), accept subsequent tasks (`post_execute=Ok(())`), and shut down cleanly (`shutdown_panicked=false`).
- **Negative control (same ordinary `panic!` binary with healthy `stderr`)**:
  ```text
  === Negative Control: ordinary panic! with healthy stderr ===
  [CONTROL_HEALTHY_STDERR trial=1] settled=true num_threads=1 queued_accepted=3 queued_dropped=3 queued_executed=3 post_execute=Ok(()) post_ran=Some(42) shutdown_panicked=false
  ```

### Suggested fix

Not tested (read-only shared worktree). In `tools/thread-pool/src/worker.rs:50-53`:

1. Replace panicking `eprintln!` with fallible `let _ = writeln!(std::io::stderr(), ...);` (and likewise in `tools/thread-pool/src/lib.rs:152` during `shutdown_internal`) so `stderr` I/O failures never panic a worker or `Drop`/`shutdown`.
2. Drop the caught panic payload inside a second `panic::catch_unwind(AssertUnwindSafe(move || drop(err)))` (or perform logging + payload drop inside an inner `catch_unwind`, noting that if the secondary payload's `Drop` also panics, `std::mem::forget` on the secondary `Err` avoids unbounded nested drop-panics).
3. As defense in depth, consider a worker-exit `Drop` sentinel that respawns a replacement worker (or tracks live worker count) if a worker unexpectedly unwinds while the channel is still open.

## Bug 3: Unprotected `eprintln!` and Panic Payload `Drop` in `ThreadPool::shutdown_internal` Abort Join Loop Mid-Way, Leaking Remaining Workers and Causing Double-Panic `SIGABRT`

**Location**: `src/lib.rs:174-331` (uninstrumented `HEAD` `5aedb70`: `tools/thread-pool/src/lib.rs:143-165`), `src/worker.rs:46-59` (`HEAD`: `tools/thread-pool/src/worker.rs:50-52`)

### Impact

When shutting down or dropping a `ThreadPool` after any worker thread has terminated with a panic, a secondary panic inside `ThreadPool::shutdown_internal` causes two concrete failures for callers:

1. **Permanent worker thread leak and broken shutdown contract**: During normal `ThreadPool::shutdown()` or non-unwinding `Drop::drop()`, `shutdown_internal()` unwinds immediately out of the worker join loop and never joins any subsequent workers. Because `self.sender.take()` already cleared `self.sender` to `None`, `Drop::drop()` does not retry joining the remaining workers. Their `JoinHandle`s are dropped and permanently detached while still running pending tasks, violating `shutdown()`'s documented contract to wait for all pending tasks to complete before returning.
2. **Immediate process termination (`SIGABRT`) during unwind**: If `ThreadPool::drop()` executes while the calling thread is already unwinding from an unrelated panic, the secondary panic inside `shutdown_internal()` triggers a Rust double-panic abort (`panic in a destructor during cleanup`), killing the entire process with `SIGABRT` even if the caller wrapped its code in `std::panic::catch_unwind`.

Both outcomes trigger through the public API under either (a) an ordinary `panic!()` task when `stderr` is a broken pipe (`EPIPE`) or closed file descriptor (`EBADF`), or (b) a task panicking with a payload whose `Drop` implementation panics even when `stderr` is healthy.

### Trigger scenario

#### Path A: Broken `stderr` (`EPIPE` / `EBADF`) with an ordinary `panic!()`
1. Run with `stderr` connected to a closed pipe (`EPIPE`, with `SIGPIPE` ignored as in Rust binaries) or closed fd 2 (`EBADF`).
2. Create a 2-worker pool via `ThreadPool::new(2)`.
3. Submit a task that executes an ordinary `panic!("ordinary task panic")` on worker 0 and a live task that remains running on worker 1.
4. Worker 0 catches the task panic in `panic::catch_unwind`, then calls `eprintln!` outside `catch_unwind`; `eprintln!` panics with `failed printing to stderr: Broken pipe (os error 32)` and terminates worker 0 as panicked.
5. Call `pool.shutdown()` or drop `pool`:
   - **Normal shutdown/drop**: `shutdown_internal()` clears `self.sender`, joins worker 0 (`Err`), and calls `eprintln!`, which panics again on `EPIPE`, unwinding out of the loop and leaving worker 1 unjoined and still running after `ThreadPool` is destroyed.
   - **Drop while caller is unwinding**: the caller panics while owning `pool`; `Drop::drop()` calls `shutdown_internal()`, and the `eprintln!` panic while `std::thread::panicking()` is `true` aborts the process with `SIGABRT`.

#### Path B: Healthy `stderr` with a panicking-`Drop` panic payload
1. Create a 2-worker pool via `ThreadPool::new(2)` with normal `stderr`.
2. Submit a task on worker 0 that calls `std::panic::panic_any(BadPayload { remaining_panics: 2 })` (whose `Drop` panics with `BadPayload { remaining_panics: n - 1 }`) and a live task on worker 1.
3. Worker 0 catches `BadPayload(2)` and exits the `if let Err(err)` block outside `catch_unwind`; dropping `err` panics with `BadPayload(1)`, terminating worker 0 with `Err(BadPayload(1))`.
4. Calling `pool.shutdown()` or dropping `pool` joins worker 0 (`Err(BadPayload(1))`) and implicitly drops `err` at the end of the `if let Err(err)` block, panicking with `BadPayload(0)`:
   - **Normal shutdown/drop**: unwinds out of the join loop, skips retry in `Drop::drop`, and detaches worker 1 while still running.
   - **Drop while caller is unwinding**: double-panic aborts the process with `SIGABRT`.

### Root cause

In `tools/thread-pool/src/worker.rs:50-52` (clean `HEAD` `5aedb70`; `worker.rs:52-54` in the working copy's non-tracing path):
- `panic::catch_unwind(AssertUnwindSafe(task))` only protects task execution. Both `eprintln!("Worker {id}: task panicked ({err:?}); continuing");` and the implicit `drop(err)` at the end of the `if let Err(err)` block execute outside `catch_unwind`, allowing either broken `stderr` or a panicking payload destructor to kill the worker thread with a panic payload stored in its `JoinHandle`.

In `tools/thread-pool/src/lib.rs:143-165` (`HEAD` `5aedb70`; `lib.rs:174-331` in the working copy's non-tracing path):
- `shutdown_internal()` drops `self.sender.take()` at line 146 before iterating `for worker in &mut self.workers`.
- When `thread.join()` returns `Err(err)` (line 151), both `eprintln!("Worker {} panicked during shutdown: {:?}", worker.id, err);` (line 152) and the implicit `drop(err)` at line 153 are unprotected against panics.
- If either panics, `shutdown_internal()` immediately unwinds out of the join loop while later workers still hold `Some(JoinHandle)`.
- When `shutdown(mut self)` unwinds, `Drop::drop` (line 161) gates cleanup on `if self.sender.is_some()`. Because `self.sender` was already taken at line 146, `Drop::drop` does nothing, and dropping `self.workers` detaches all remaining worker threads.
- When `Drop::drop` itself invokes `shutdown_internal()` during caller stack unwinding, the secondary panic in lines 152–153 occurs during a destructor while already unwinding, causing an immediate non-unwinding abort (`SIGABRT`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 30/30 |

- **Test file**: `repro/test_bugMC-3_shutdown_unwind.sh`
- **Method**: Level 0 (`Public API`) — builds an external Rust binary against `tools/thread-pool` (zero modifications to the repository) and runs 6 measured batches × 5 trials (30/30 total) plus 2 negative controls.
- **Exact command**:
```bash
timeout -k 10s 5m repro/test_bugMC-3_shutdown_unwind.sh < /dev/null 2>&1 | tee confirmation/MC-3/repro.log
```
- **Decisive verbatim output** (full log in `confirmation/MC-3/repro.log`):
```text
=== MC-3 Level 0 Public API Reproduction (trials=5) ===
[Batch 1] BadPayload + pool.shutdown() unjoined worker: 5/5
  sample stdout: RESULT unwound=true panic_msg="<non-string payload (BadPayload)>" worker1_finished_at_return=false worker1_finished_after_pool_destroyed=true | BUG_TRIGGERED: shutdown_internal unwound and left worker 1 unjoined/detached while still running
[Batch 2] BadPayload + drop(pool) unjoined worker: 5/5
  sample stdout: RESULT unwound=true panic_msg="<non-string payload (BadPayload)>" worker1_finished_at_return=false worker1_finished_after_pool_destroyed=true | BUG_TRIGGERED: shutdown_internal unwound and left worker 1 unjoined/detached while still running
[Batch 3] BadPayload + Drop during unwind -> SIGABRT: 5/5
  sample exit: status=ExitStatus(unix_wait_status(6)) signal=Some(6)
  sample stderr: ... | Worker 0 panicked during shutdown: Any { .. } | ... | panic in a destructor during cleanup | thread caused non-unwinding panic. aborting.
[Batch 4] Broken stderr (EPIPE) + ordinary panic! + pool.shutdown() unjoined worker: 5/5
  sample stdout: RESULT unwound=true panic_msg="failed printing to stderr: Broken pipe (os error 32)" worker1_finished_at_return=false worker1_finished_after_pool_destroyed=true | BUG_TRIGGERED: shutdown_internal unwound and left worker 1 unjoined/detached while still running
[Batch 5] Broken stderr (EPIPE) + ordinary panic! + drop(pool) unjoined worker: 5/5
  sample stdout: RESULT unwound=true panic_msg="failed printing to stderr: Broken pipe (os error 32)" worker1_finished_at_return=false worker1_finished_after_pool_destroyed=true | BUG_TRIGGERED: shutdown_internal unwound and left worker 1 unjoined/detached while still running
[Batch 6] Broken stderr (EPIPE) + ordinary panic! + Drop during unwind -> SIGABRT: 5/5
  sample exit: status=ExitStatus(unix_wait_status(6)) signal=Some(6)
```
- **Observed vs expected**: Expected `shutdown()` / `drop()` to wait until worker 1 finishes (`worker1_finished_at_return=true`, `unwound=false`) and `Drop` during unwind to complete without aborting the process. Observed `shutdown_internal()` unwinding on `failed printing to stderr: Broken pipe (os error 32)` or `BadPayload::drop`, returning while worker 1 was still alive (`worker1_finished_at_return=false`, `worker1_finished_after_pool_destroyed=true`), and aborting the process with `SIGABRT` (`signal=Some(6)`) when dropped during unwind.
- **Negative controls** (healthy `stderr` + ordinary `&'static str` panic):
  - `[Control 1] Healthy stderr + ordinary panic! + pool.shutdown(): status=ExitStatus(unix_wait_status(0)) stdout=CONTROL_SHUTDOWN unwound=false worker1_finished_at_return=true`
  - `[Control 2] Healthy stderr + ordinary panic! + Drop during unwind: status=ExitStatus(unix_wait_status(0)) stdout=RESULT survived_unwind=true caught_err=true`

### Suggested fix

Not tested (repository checkout is read-only).

1. **Make `shutdown_internal()` panic-safe** (`tools/thread-pool/src/lib.rs:143-156`):
   - Replace `eprintln!(...)` with fallible I/O (`let _ = writeln!(std::io::stderr(), "Worker {} panicked during shutdown: {:?}", worker.id, err);`) so broken `stderr` never panics.
   - Wrap dropping the panic payload in `let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(move || drop(err)));` (and if even the secondary payload panics on drop, `std::mem::forget` the secondary error inside a non-panicking guard or avoid letting a second drop escape) so a malicious/buggy panic payload cannot abort the join loop or trigger a double-panic `SIGABRT` in `Drop::drop`.
2. **Make `Drop::drop` resilient to partial shutdown** (`tools/thread-pool/src/lib.rs:159-165`):
   - Call `self.shutdown_internal()` unconditionally in `Drop::drop` (since `self.sender.take()` and `worker.thread.take()` are already idempotent) instead of gating on `if self.sender.is_some()`.
3. **Protect post-catch logging and payload drop in `Worker::run`** (`tools/thread-pool/src/worker.rs:50-52`):
   - Use `let _ = writeln!(std::io::stderr(), ...)` instead of `eprintln!` and drop `err` inside a `catch_unwind` guard so neither broken `stderr` nor a panicking payload destructor kills the worker thread.

## Bug 4: Permanent `Arc&lt;ThreadPool>` Reference Cycle Through Buffered Channel Tasks When Workers Die or Block

**Conditions** · Does not cycle-leak when all workers terminate; that path can instead abort if external handles dropped first

**Location**: `src/lib.rs:69-76`, `src/lib.rs:119-185`, `src/lib.rs:308-331`, `src/worker.rs:46-59`

### Impact

When a `ThreadPool` is shared via `Arc<ThreadPool>` and all worker threads block indefinitely before dequeuing a buffered task that captures an `Arc<ThreadPool>`:

- **Silent permanent leak of the pool, buffered tasks, and worker OS threads**: Calling `drop(pool)` on the last external `Arc<ThreadPool>` returns immediately (0 ms) without invoking `ThreadPool::drop`, leaving `Arc::strong_count == 1` permanently. The `ThreadPool`, its `Sender`, all buffered `Message::Work` closures and their captured resources, and all worker `JoinHandle`s / OS threads remain alive and unreachable for the remainder of the process lifetime.
- **Graceful shutdown becomes unreachable**: `ThreadPool::shutdown(mut self)` requires exclusive ownership, so `Arc::try_unwrap(pool)` fails while any buffered task holds a clone, and `ThreadPool` exposes no `&self` close/shutdown method to break the cycle.
- **Does not recover** unless at least one blocked worker unblocks (and even then, if that worker subsequently drops the final `Arc<ThreadPool>` inside the dequeued task, `ThreadPool::drop` runs on the worker thread itself and panics on self-`thread.join()` with `EDEADLK`).
- **Distinct behavior on the dead-worker path**: When all workers instead terminate (via a panic payload whose `Drop` panics outside `catch_unwind`), `crossbeam-channel 0.5.15`'s `Receiver::drop` eagerly calls `discard_all_messages()`, so **no** permanent reference cycle forms. However, if external callers dropped their `Arc<ThreadPool>` *before* the last worker died, `discard_all_messages()` drops the final `Arc<ThreadPool>` on the unwinding worker thread, causing `ThreadPool::drop` to attempt a self-join (`EDEADLK`) during unwind and immediately abort the process with `SIGABRT`.

### Trigger scenario

Prerequisites: default `ThreadPool` / `ThreadPoolBuilder` (`crossbeam-channel 0.5.15` unbounded channel), `num_threads >= 1`, pool wrapped in `Arc<ThreadPool>` (required to share a non-`Clone` `ThreadPool` across threads or closures).

**Path B2 (independent blocked workers, `num_threads = 2`, no task dependencies):**
1. Main thread creates `let pool = Arc::new(ThreadPoolBuilder::new().num_threads(2).build().unwrap())` and keeps a `Weak<ThreadPool>` observer.
2. Main thread submits two tasks (neither capturing `Arc<ThreadPool>`) that each block indefinitely on an unfulfilled synchronization primitive (e.g., `rx.recv()`). Both workers remain inside `Worker::run` (`worker.rs:52`) holding their `Receiver<Message>` handles.
3. Main thread submits Task 3 capturing `Arc::clone(&pool)` and a resource with a `Drop` guard. Task 3 is buffered in `ThreadPool.sender`'s unbounded channel.
4. Main thread attempts `Arc::try_unwrap(pool)` (fails because `strong_count == 2`) and drops its `Arc<ThreadPool>`.
5. `drop(pool)` returns immediately; `Weak::strong_count` remains `1` permanently, `ThreadPool::drop` never executes, Task 3's captures are never dropped, and both worker OS threads remain leaked.

**Path B1 (nested subtask starvation, `num_threads = 1`):**
1. Main thread creates `Arc::new(ThreadPool::new(1).unwrap())` and submits Task 1 with `Arc::clone(&pool)`.
2. Task 1 submits Task 2 (capturing `Arc::clone(&pool)`), explicitly drops its own `Arc<ThreadPool>`, and then blocks on `done_rx.recv()` waiting for Task 2.
3. Main thread drops its `Arc<ThreadPool>`. Only buffered Task 2 holds `Arc<ThreadPool>`, forming the permanent cycle.

### Root cause

1. **`ThreadPool` couples ownership/lifecycle with task submission** (`src/lib.rs:69-76`, `src/lib.rs:119-155`): `ThreadPool` is `Send + Sync` but not `Clone`, provides no separate non-owning submission handle, and directly owns `sender: Option<Sender<Message>>`. `execute(&self, f)` accepts any `FnOnce() + Send + 'static` closure and enqueues `Message::Work(Box::new(f), 0)` into that unbounded channel.
2. **Shutdown only triggers on exclusive ownership or `strong_count == 0`** (`src/lib.rs:165-185`, `src/lib.rs:308-331`): `shutdown(mut self)` takes `self` by value and `Drop::drop` runs `shutdown_internal()` only when the last strong `Arc` drops. There is no `&self` close/shutdown method.
3. **Blocked workers keep `Receiver<Message>` live** (`src/worker.rs:46-59`): While every worker is blocked inside `panic::catch_unwind(AssertUnwindSafe(task))`, its `receiver: Receiver<Message>` stays live on its stack frame, so `crossbeam-channel`'s `Receiver::drop -> ListChannel::disconnect_receivers() -> discard_all_messages()` never runs. Consequently, the cycle `Arc<ThreadPool> -> ThreadPool.sender -> channel buffer -> Message::Work(task) -> Arc<ThreadPool>` pins `strong_count >= 1` indefinitely.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

*(Two Level 0 `Public API` batches on blocked-worker paths: 5/5 on Path B1 nested starvation and 5/5 on Path B2 2-worker external blocking. Separately, the dead-worker paths A1 and A2 were verified 0/2 for cycle leak because `crossbeam-channel 0.5.15` eagerly discards buffered messages on last `Receiver::drop`, with Path A2 instead aborting with `SIGABRT`.)*

- **Test path**: `repro/test_bugCR-D-4_arc_cycle_leak.sh`
- **Method**: Level 0 (`Public API` only; no source edits to `shared-worktree`, no timing hooks, no state injection)
- **Exact command**:
```bash
timeout -k 10s 2m bash repro/test_bugCR-D-4_arc_cycle_leak.sh < /dev/null 2>&1 | tee confirmation/CR-D-4/repro.log
```
- **Decisive verbatim output** (full log at `confirmation/CR-D-4/repro.log`):
```text
=== CR-D-4 Level 0 (Public API) Verification ===
[Path A1: dead_worker_drop_after] ok=true code=Some(0) sig=None
  stdout: CASE dead_worker_drop_after: payload_dropped=true task2_dropped_before_ext_drop=true strong_before_ext_drop=1 strong_after_ext_drop=0
[Path A2: dead_worker_drop_before] ok=false code=None sig=Some(6)
  stderr: thread 'dead-a2-0' (28476) panicked at <rustc>/library/std/src/sys/thread/unix.rs:136:9:
  stderr: failed to join thread: Resource deadlock avoided (os error 35)
  stderr: panic in a destructor during cleanup
  stderr: thread caused non-unwinding panic. aborting.
[Path B1 trial 1/5] ok=true code=Some(0) sig=None
  stdout: CASE blocked_worker_nested_starvation: strong_before=2 drop_ms=0 strong_after=1 pool_still_alive=true task2_ran=false task2_dropped=false leaked_threads=["cycle-b1-0"]
[Path B1 summary: blocked_worker_nested_starvation] reproduced=5/5
[Path B2 trial 1/5] ok=true code=Some(0) sig=None
  stdout: CASE blocked_worker_multi_external: strong_before=2 drop_ms=0 strong_after=1 pool_still_alive=true task3_dropped=false leaked_threads=["cycle-b2-0", "cycle-b2-1"]
[Path B2 summary: blocked_worker_multi_external] reproduced=5/5
[Control: control_no_arc_capture] ok=true code=Some(0) sig=None
  stdout: CASE control_no_arc_capture: drop_returned=false strong_after=0 task2_dropped=false
SUMMARY: PathA1_no_leak=PASS PathA2_sigabrt_no_leak=PASS PathB1_cycle_leak=5/5 PathB2_cycle_leak=5/5 Control_no_arc=PASS
```
- **Observed vs. expected**:
  - *Observed (Path B1 & B2)*: `Arc::try_unwrap` fails; `drop(pool)` returns in `0ms`; after 300 ms `strong_after=1`, `pool_still_alive=true`, `task2_dropped=false` / `task3_dropped=false`, and OS worker threads (`["cycle-b1-0"]`, `["cycle-b2-0", "cycle-b2-1"]`) remain alive and leaked.
  - *Control (no `Arc<ThreadPool>` capture in buffered task)*: `strong_after=0` and `drop_returned=false` — `ThreadPool::drop` actually executes, closes `self.sender`, and blocks the caller in `worker.thread.join()` instead of silently returning with a permanently leaked `Arc<ThreadPool>` cycle.
  - *Expected*: Dropping the owning pool handle (or invoking a non-owning close API) should close the channel and release ownership without tasks submitted to the pool pinning the pool's lifecycle in a strong reference cycle.

### Suggested fix

Separate pool ownership from task submission and allow closing submission without exclusive ownership (not yet tested in-tree):

1. Provide a clonable non-owning submission handle (e.g., `PoolHandle` / `Spawner` holding `Weak<Sender<Message>>` or `Weak<Mutex<Option<Sender<Message>>>>`) returned by `ThreadPool::handle(&self)`, so tasks and shared callers submit work without holding a strong `Arc<ThreadPool>`.
2. Keep `sender` behind interior mutability (e.g., `Mutex<Option<Sender<Message>>>` or `RwLock<Option<Sender<Message>>>`) and add a `close(&self)` / `shutdown_now(&self)` method (and/or drop the `Arc<Sender>` in `ThreadPool::drop`) so closing the pool immediately drops the strong sender regardless of handles captured in queued tasks.
3. For the related dead-worker path (Path A2), guard `Worker::run` against panics when dropping `err` (e.g., `let _ = panic::catch_unwind(AssertUnwindSafe(move || drop(err)));`) and skip `thread.join()` when `thread.thread().id() == std::thread::current().id()` inside `shutdown_internal()`.

## Bug 5: `ThreadPool::new(0)` Returns `Err(PoolError::SpawnError(InvalidInput))` Instead of Panicking as Documented

**Conditions** · Callers that unwrap the result still panic, and no worker threads are spawned or leaked

**Location**: tools/thread-pool/src/lib.rs:99-107

### Impact

Callers of the public constructor `thread_pool::ThreadPool::new(0)` directly observe a violation of its documented `# Panics` API contract (`tools/thread-pool/src/lib.rs:102-104`). Instead of panicking when `num_threads == 0`, `ThreadPool::new(0)` returns `Err(PoolError::SpawnError(io::Error { kind: InvalidInput, message: "num_threads must be positive" }))`.

- **Observed harm**:
  1. Any caller or downstream test asserting the documented panic contract (e.g., `#[should_panic]` calling `let _ = ThreadPool::new(0);` or `std::panic::catch_unwind(|| ThreadPool::new(0))`) fails because no panic occurs.
  2. Callers inspecting `Err(PoolError::SpawnError(e))`—whose variant documentation states `/// Failed to spawn a worker thread` (`tools/thread-pool/src/lib.rs:23-24`)—receive an `InvalidInput` configuration error formatted by `Display` (`tools/thread-pool/src/lib.rs:31`) as `"Failed to spawn worker thread: num_threads must be positive"` even though no OS thread spawn was attempted.
- **Bounded scope / non-harm**: Returning `Err` does not spawn or leak any worker threads, and does not cause memory unsafety, crashes, or deadlocks. Callers that immediately `.unwrap()` or `.expect(...)` the returned `Result` still panic via `Result::unwrap`, which is why the discrepancy is not caught unless `ThreadPool::new(0)` is checked without unwrapping.

### Trigger scenario

1. Link against the `thread-pool` crate (snapshot commit `5aedb70`) with default configuration.
2. Call the public API `thread_pool::ThreadPool::new(0)` without `.unwrap()` (for example, inside `std::panic::catch_unwind` or matching on the returned `Result<ThreadPool, PoolError>`).
3. Observe that the call returns normally with `Err(PoolError::SpawnError(io_err))` where `io_err.kind() == std::io::ErrorKind::InvalidInput` and `Display` produces `"Failed to spawn worker thread: num_threads must be positive"`, rather than panicking.

### Root cause

At `tools/thread-pool/src/lib.rs:100-107` (lines 99–106 in uninstrumented `HEAD`), `ThreadPool::new` documents a `# Panics` contract and omits `# Errors`, yet delegates unconditionally to `ThreadPoolBuilder::build`:

```rust
/// Create a new thread pool with the specified number of threads
///
/// # Panics
///
/// Panics if `num_threads` is 0
pub fn new(num_threads: usize) -> Result<Self, PoolError> {
    ThreadPoolBuilder::new().num_threads(num_threads).build()
}
```

At `tools/thread-pool/src/builder.rs:58-69`, `ThreadPoolBuilder::build` documents and implements an `# Errors` contract for `num_threads == 0`:

```rust
/// # Errors
///
/// Returns an error if:
/// - `num_threads` is 0
/// - A worker thread fails to spawn
pub fn build(self) -> Result<ThreadPool, PoolError> {
    if self.config.num_threads == 0 {
        return Err(PoolError::SpawnError(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            "num_threads must be positive",
        )));
    }
```

Because `ThreadPool::new` neither panics on `num_threads == 0` nor documents the `Err` behavior, its doc contract contradicts its runtime behavior. In addition, the crate's only zero-thread test, `tests::test_zero_threads` (`tools/thread-pool/src/lib.rs:471-475`; lines 271–275 in uninstrumented `HEAD`), calls `ThreadPoolBuilder::new().num_threads(0).build().unwrap()` inside `#[should_panic(expected = "num_threads must be positive")]`, which never invokes `ThreadPool::new(0)` and panics only via `.unwrap()`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-5_zero_threads_contract.sh`
- **Method**: Level 0 (`Public API`) — builds `thread-pool` unmodified and executes an external Rust consumer calling `thread_pool::ThreadPool::new(0)` directly through its public API across 5 trials, plus positive and builder controls and the existing unit test `tests::test_zero_threads`.
- **Source modifications**: None.
- **Exact command**:
```bash
bash -c 'set -euo pipefail; timeout -k 10s 5m repro/test_bugCR-D-5_zero_threads_contract.sh < /dev/null 2>&1 | tee confirmation/CR-D-5/repro.log'
```
- **Decisive captured output**:
```text
CONTROL_1_OK: ThreadPool::new(1) succeeded with num_threads() == 1
CONTROL_2_BUILDER: did_not_panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive"))
TRIAL 1/5: CONTRACT_MISMATCH — ThreadPool::new(0) did NOT panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) | Display="Failed to spawn worker thread: num_threads must be positive"
TRIAL 2/5: CONTRACT_MISMATCH — ThreadPool::new(0) did NOT panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) | Display="Failed to spawn worker thread: num_threads must be positive"
TRIAL 3/5: CONTRACT_MISMATCH — ThreadPool::new(0) did NOT panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) | Display="Failed to spawn worker thread: num_threads must be positive"
TRIAL 4/5: CONTRACT_MISMATCH — ThreadPool::new(0) did NOT panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) | Display="Failed to spawn worker thread: num_threads must be positive"
TRIAL 5/5: CONTRACT_MISMATCH — ThreadPool::new(0) did NOT panic; returned Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) | Display="Failed to spawn worker thread: num_threads must be positive"
SUMMARY: mismatch_observed=5/5

=== Existing unit test tests::test_zero_threads ===
thread 'tests::test_zero_threads' (41176) panicked at tools/thread-pool/src/lib.rs:474:57:
called `Result::unwrap()` on an `Err` value: SpawnError(Custom { kind: InvalidInput, error: "num_threads must be positive" })
test tests::test_zero_threads - should panic ... ok
```
- **Observed vs expected**:
  - **Expected per `tools/thread-pool/src/lib.rs:102-104`**: `ThreadPool::new(0)` panics.
  - **Observed**: `ThreadPool::new(0)` returns `Err(PoolError::SpawnError(Custom { kind: InvalidInput, error: "num_threads must be positive" }))` in 5/5 trials without panicking, and formats via `Display` as `"Failed to spawn worker thread: num_threads must be positive"`.
- **Controls**:
  - `CONTROL_1_OK`: `ThreadPool::new(1)` succeeded (`num_threads() == 1`) and shut down cleanly.
  - `CONTROL_2_BUILDER`: `ThreadPoolBuilder::new().num_threads(0).build()` returned the identical `Err(PoolError::SpawnError(InvalidInput))`, matching its own `# Errors` documentation.

### Suggested fix

Because `ThreadPool::new` already returns `Result<Self, PoolError>` and `ThreadPoolBuilder::build` deliberately validates `num_threads == 0` by returning an error (consistent with idiomatic Rust fallible constructors), align the documentation, error type, and tests with the returning-`Err` design (not tested):

1. Replace the `# Panics` doc section on `ThreadPool::new` (`tools/thread-pool/src/lib.rs:102-104`) with an `# Errors` section matching `ThreadPoolBuilder::build` (`tools/thread-pool/src/builder.rs:58-62`), documenting that `Err` is returned when `num_threads == 0` or a worker thread fails to spawn. (Alternatively, if panicking on `0` is desired, add `assert!(num_threads > 0, "num_threads must be positive");` inside `ThreadPool::new`.)
2. Optionally add a dedicated `PoolError::InvalidConfig(String)` (or `InvalidNumThreads`) variant instead of overloading `PoolError::SpawnError(io::Error)` so `Display` does not report `"Failed to spawn worker thread"` for a validation failure.
3. Add a direct unit test asserting `matches!(ThreadPool::new(0), Err(PoolError::SpawnError(e)) if e.kind() == std::io::ErrorKind::InvalidInput)` (or the new error variant) without relying on `#[should_panic]` + `.unwrap()`.

## Bug 6: `ThreadPoolBuilder::name_prefix` With Interior NUL Byte Panics in `build()` Instead of Returning `Err(PoolError::SpawnError)`

**Conditions** · Fails before spawning the first worker, so no worker threads leak

**Location**: tools/thread-pool/src/builder.rs:51-71, tools/thread-pool/src/worker.rs:26-37

### Impact

Any caller that passes a `name_prefix` containing a NUL byte (`'\0'`) to `ThreadPoolBuilder::name_prefix` and then calls `ThreadPoolBuilder::build()` suffers an immediate, undocumented panic (`thread name may not contain interior null bytes: NulError(...)`) instead of receiving `Err(PoolError::SpawnError(_))`. Because `build()` exposes a fallible `Result<ThreadPool, PoolError>` API with no `# Panics` documentation, callers that populate `name_prefix` from configuration files, CLI flags, environment variables, or external/tenant metadata cannot rely on normal `Result` error handling—the calling thread unwinds and terminates (or aborts the entire process under `panic = "abort"` or an uncaught main-thread panic). No internal recovery mechanism catches or masks this panic. Because the formatted name `"{name_prefix}-{id}"` fails on the very first worker (`id == 0`) before any OS thread is created, no worker threads are leaked during the failure, but the caller itself is terminated unless wrapped in `std::panic::catch_unwind`.

### Trigger scenario

Requires no special topology, concurrency, or fault injection; any default `ThreadPoolBuilder` configuration with `num_threads >= 1` triggers it deterministically:

1. Construct a builder with `ThreadPoolBuilder::new().num_threads(2)` (or any `num_threads >= 1`, including the default).
2. Configure a thread name prefix containing a NUL byte anywhere in the string—for example, `.name_prefix("worker\0bad".to_string())`, `.name_prefix("worker\0".to_string())`, or `.name_prefix("\0".to_string())`.
3. Call `.build()`, expecting `Result<ThreadPool, PoolError>` (`Err(PoolError::SpawnError(_))`).
4. `build()` panics inside `std::thread::Builder::spawn` before returning.

### Root cause

- `ThreadPoolBuilder::name_prefix` (`tools/thread-pool/src/builder.rs:51-54`) accepts any Rust `String` (which is valid UTF-8 and may legally contain `'\0'`) and stores it directly in `self.config.name_prefix` without validation.
- `ThreadPoolBuilder::build` (`tools/thread-pool/src/builder.rs:63-83`) documents `# Errors` ("Returns an error if: `num_threads` is 0; A worker thread fails to spawn") with no `# Panics` section, and explicitly validates `self.config.num_threads == 0` into `Err(PoolError::SpawnError(std::io::Error::new(std::io::ErrorKind::InvalidInput, "num_threads must be positive")))` (`builder.rs:64-69`). However, it performs no validation on `self.config.name_prefix` before calling `create_workers(&self.config)?` (`builder.rs:71`).
- `create_workers` (`tools/thread-pool/src/lib.rs:337-394`) calls `Worker::spawn(id, receiver.clone(), &config.name_prefix, config.stack_size)` (`lib.rs:346`).
- `Worker::spawn` (`tools/thread-pool/src/worker.rs:20-43`) formats `let name = format!("{name_prefix}-{id}");` (`worker.rs:26`), attaches it to `thread::Builder::new().name(name)` (`worker.rs:28`), and invokes `builder.spawn(...).map_err(PoolError::SpawnError)?` (`worker.rs:33-37`).
- Because `-{id}` is always appended, any `'\0'` anywhere in `name_prefix` becomes an interior NUL byte in `name`. Rust's `std::thread::Builder::spawn` converts the configured name via `CString::new(name).expect("thread name may not contain interior null bytes")` prior to OS thread creation and panics unconditionally on `NulError`, bypassing `.map_err(PoolError::SpawnError)?` and unwinding out of `ThreadPoolBuilder::build()`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-6_nul_name_prefix.sh`
- **Method**: Level 0 (`Public API`) — pure black-box external Rust binary depending read-only on `tools/thread-pool`, invoking only `ThreadPoolBuilder::new().num_threads(...).name_prefix(...).build()`.
- **Source modification**: None (`shared-worktree` remained unmodified).
- **Exact command**:
```bash
timeout -k 10s 5m repro/test_bugCR-D-6_nul_name_prefix.sh < /dev/null 2>&1 | tee confirmation/CR-D-6/repro.log
```
- **Decisive verbatim output lines** (from `repro.log`):
```text
=== Level 0 (Public API) Reproduction: CR-D-6 ===

thread 'main' (47766) panicked at <rustc>/library/std/src/thread/thread.rs:25:40:
thread name may not contain interior null bytes: NulError(6, [119, 111, 114, 107, 101, 114, 0, 98, 97, 100, 45, 48])
stack backtrace:
   ...
  10: <std::thread::builder::Builder>::spawn::<<thread_pool::worker::Worker>::spawn::{closure#0}, ()>
             at <rustc>/library/std/src/thread/builder.rs:191:23
  11: <thread_pool::worker::Worker>::spawn
             at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/worker.rs:34:14
  12: thread_pool::create_workers
             at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/lib.rs:346:15
  13: <thread_pool::builder::ThreadPoolBuilder>::build
             at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/builder.rs:71:33
...
[TRIAL 1/5] case=interior_nul num_threads=2 prefix="worker\0bad" -> PANICKED: thread name may not contain interior null bytes: NulError(6, [119, 111, 114, 107, 101, 114, 0, 98, 97, 100, 45, 48])
[TRIAL 2/5] case=trailing_nul num_threads=2 prefix="worker\0" -> PANICKED: thread name may not contain interior null bytes: NulError(6, [119, 111, 114, 107, 101, 114, 0, 45, 48])
[TRIAL 3/5] case=leading_nul num_threads=1 prefix="\0worker" -> PANICKED: thread name may not contain interior null bytes: NulError(0, [0, 119, 111, 114, 107, 101, 114, 45, 48])
[TRIAL 4/5] case=only_nul num_threads=1 prefix="\0" -> PANICKED: thread name may not contain interior null bytes: NulError(0, [0, 45, 48])
[TRIAL 5/5] case=multi_worker_interior_nul num_threads=4 prefix="svc\0pool" -> PANICKED: thread name may not contain interior null bytes: NulError(3, [115, 118, 99, 0, 112, 111, 111, 108, 45, 48])
=== Summary (Bug Trials) ===
Public API reproduced: 5/5
BUG REPRODUCED (5/5 trials panicked instead of returning Err(PoolError::SpawnError))
```
- **Observed vs. expected**: Observed all 5/5 trials panicking with `thread name may not contain interior null bytes: NulError(...)` inside `Worker::spawn` (`worker.rs:34`) called from `ThreadPoolBuilder::build` (`builder.rs:71`). Expected `build()` to return `Err(PoolError::SpawnError(_))` without panicking.
- **Controls** (measured separately in the same run):
```text
[CONTROL 1] valid name_prefix="valid-worker" -> Ok(ThreadPool), executed 1 task and shut down cleanly
[CONTROL 2] empty name_prefix="" -> Ok(ThreadPool), shut down cleanly
[CONTROL 3] num_threads(0) -> Err(PoolError::SpawnError(kind=InvalidInput, msg="num_threads must be positive")) without panicking
```

### Suggested fix

Validate `name_prefix` for NUL bytes in `ThreadPoolBuilder::build` (and defensively in `Worker::spawn` before calling `thread::Builder::new().name(name)`), returning `Err(PoolError::SpawnError(std::io::Error::new(std::io::ErrorKind::InvalidInput, "name_prefix must not contain interior null bytes")))`:

```rust
if self.config.name_prefix.contains('\0') {
    return Err(PoolError::SpawnError(std::io::Error::new(
        std::io::ErrorKind::InvalidInput,
        "name_prefix must not contain interior null bytes",
    )));
}
```

Add a corresponding `Worker::spawn` guard (`if name_prefix.contains('\0')`) for defense-in-depth and document this error condition under `ThreadPoolBuilder::build`'s `# Errors` doc section. (Not tested in-tree because the source checkout is read-only.)

## Bug 7: Unvalidated `Vec::with_capacity(config.num_threads)` Panics on Oversized `num_threads` Before Spawning

**Conditions** · Exact overflow and allocation-abort thresholds depend on platform pointer width and operating-system memory overcommit

**Location**: `tools/thread-pool/src/lib.rs:175`

### Impact

Callers of the fallible constructors `ThreadPool::new(num_threads)` or `ThreadPoolBuilder::new().num_threads(num_threads).build()` expect an `Err(PoolError::SpawnError(_))` when a requested thread count cannot be satisfied. Instead, passing an oversized `num_threads` (for example, from runtime configuration, user input, or an unsigned wrap-around) fails inside `Vec::with_capacity` before a single worker thread is spawned:

- For `num_threads > (isize::MAX as usize) / size_of::<Worker>()` (on 64-bit Linux where `size_of::<Worker>() == 32`, any `num_threads >= 288_230_376_151_711_744`, including `usize::MAX`), the call unwinds with an undocumented `"capacity overflow"` panic.
- For large values below the overflow limit whose byte size exceeds allocatable virtual memory (for example, `1usize << 50`, requesting `36_028_797_018_963_968` bytes), Rust invokes `handle_alloc_error`, terminating the entire process with `SIGABRT` (`memory allocation of ... bytes failed`). This crash is uncatchable even by `std::panic::catch_unwind` and does not recover.

### Trigger scenario

1. Use the `thread-pool` crate (snapshot commit `5aedb705ce11f9af7c8ed2f779507dd770a73698`) on 64-bit Linux (`size_of::<Worker>() == 32` bytes).
2. Call either `ThreadPool::new(usize::MAX)`, `ThreadPoolBuilder::new().num_threads((isize::MAX as usize) / size_of::<Worker>() + 1).build()`, or `ThreadPoolBuilder::new().num_threads(1usize << 50).build()`.
3. `ThreadPoolBuilder::build` accepts any `num_threads != 0` and invokes `create_workers(&self.config)`.
4. `create_workers` immediately calls `Vec::with_capacity(config.num_threads)`, panicking with `"capacity overflow"` or aborting with `SIGABRT` before entering the worker spawn loop.

### Root cause

In `src/builder.rs:63-71`, `ThreadPoolBuilder::build` validates only the lower bound (`self.config.num_threads == 0`) and returns `Err(PoolError::SpawnError(InvalidInput))` for zero, then delegates directly to `create_workers(&self.config)?`. Its `# Errors` doc-comment (`builder.rs:58-62`) advertises a fallible `Result<ThreadPool, PoolError>` with no `# Panics` section; `ThreadPool::new` (`src/lib.rs:105-107` in `HEAD`, lines `105-107` in the working tree) delegates straight to `ThreadPoolBuilder::new().num_threads(num_threads).build()`.

In `create_workers` (`tools/thread-pool/src/lib.rs:171-176` in `HEAD`; `src/lib.rs:337-342` in the shared working tree), line `175` (working tree line `342`) unconditionally calls:

```rust
let mut workers = Vec::with_capacity(config.num_threads);
```

Because `Worker` (`src/worker.rs:9-14`) is non-zero-sized (32 bytes on 64-bit Linux), `Vec::with_capacity` performs an infallible allocation for `config.num_threads * size_of::<Worker>()` bytes before the spawn loop and its rollback logic (`lib.rs:177-191` in `HEAD`) ever execute. There is no upper-bound check and no fallible reservation (`Vec::try_reserve_exact`), so oversized counts either overflow `isize::MAX` (panicking in `alloc::raw_vec::capacity_overflow`) or fail in the global allocator (aborting the process via `handle_alloc_error`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 15/15 |

- **Test path**: `repro/test_bugCR-D-7_oversized_num_threads.sh`
- **Method**: Level 0 (`Public API`). No source modifications were made to the repository; the script builds an external Rust harness offline against `shared-worktree/tools/thread-pool` (with `tla_trace` inactive).
- **Exact command**:
```bash
bash -o pipefail -c 'timeout -k 10s 2m repro/test_bugCR-D-7_oversized_num_threads.sh < /dev/null 2>&1 | tee confirmation/CR-D-7/repro.log'
```
- **Decisive verbatim output**:
```text
=== Environment & Layout ===
size_of::<Worker>() = 32 bytes
isize::MAX / size_of::<Worker>() + 1 = 288230376151711744
oom_threads = 1125899906842624 (requested Vec bytes = 36028797018963968)

=== Backtrace capture: ThreadPool::new(usize::MAX) ===
BACKTRACE_CHILD_STATUS: ExitStatus(unix_wait_status(25856))
  
  thread 'main' (213110) panicked at <rustc>/library/alloc/src/raw_vec/mod.rs:29:5:
  capacity overflow
  stack backtrace:
...
     7: <alloc::vec::Vec<thread_pool::worker::Worker>>::with_capacity
               at <rustc>/library/alloc/src/vec/mod.rs:532:9
     8: thread_pool::create_workers
               at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/lib.rs:342:23
     9: <thread_pool::builder::ThreadPoolBuilder>::build
               at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/builder.rs:71:33
    10: <thread_pool::ThreadPool>::new
               at ./runs/p0-rust-concurrency/rust-concurrency/.specular-output/confirmation/shared-worktree/tools/thread-pool/src/lib.rs:106:59

=== Bug Path 1: ThreadPool::new(usize::MAX) (5 trials) ===
SUMMARY_NEW_USIZE_MAX: 5/5 panicked with capacity overflow

=== Bug Path 2: ThreadPoolBuilder::new().num_threads(threshold).build() (5 trials) ===
SUMMARY_BUILDER_THRESHOLD: 5/5 panicked with capacity overflow

=== Bug Path 3: Sub-overflow oversized num_threads = 1<<50 (OOM abort, 5 trials) ===
Trial 1/5: status=ExitStatus(unix_wait_status(6)), stdout="", stderr="memory allocation of 36028797018963968 bytes failed\nnote: run with `RUST_BACKTRACE=1` environment variable to display a backtrace"
...
SUMMARY_BUILDER_OOM_ABORT: 5/5 aborted process on allocation failure

RESULT: BUG REPRODUCED across all paths (capacity overflow panic + OOM abort)
```
- **Observed vs. expected**:
  - Observed: `ThreadPool::new(usize::MAX)` (5/5) and `ThreadPoolBuilder::new().num_threads(288230376151711744).build()` (5/5) panicked with `"capacity overflow"` inside `create_workers` at `Vec::with_capacity`; `ThreadPoolBuilder::new().num_threads(1usize << 50).build()` (5/5) aborted the child process with `SIGABRT` (`unix_wait_status(6)`) despite being wrapped in `std::panic::catch_unwind`.
  - Expected: A fallible `Err(PoolError::SpawnError(_))` without panicking or aborting the process.
- **Controls** (run in the same binary, excluded from the reproduction table):
  - `ThreadPool::new(2)` succeeded, executed a task, and shut down cleanly (`CONTROL_VALID: Ok`).
  - `ThreadPool::new(0)` and `ThreadPoolBuilder::new().num_threads(0).build()` both returned `Err(PoolError::SpawnError(InvalidInput: num_threads must be positive))` without panicking.

### Suggested fix

Replace the infallible `Vec::with_capacity(config.num_threads)` in `create_workers` with fallible reservation (and/or a bounded initial reservation) so oversized allocations return `Err(PoolError::SpawnError(_))` instead of panicking or aborting:

```rust
let mut workers = Vec::new();
workers.try_reserve_exact(config.num_threads).map_err(|_| {
    PoolError::SpawnError(std::io::Error::new(
        std::io::ErrorKind::OutOfMemory,
        "requested num_threads exceeds allocatable worker vector capacity",
    ))
})?;
```

If callers should also avoid pre-allocating huge virtual buffers under Linux overcommit (e.g., `1usize << 40` threads), additionally validate `num_threads` against an explicit upper bound or cap the preallocation size (e.g., `config.num_threads.min(MAX_INITIAL_WORKER_CAPACITY)`) while still returning `Err(PoolError::SpawnError(_))` for excessive counts.

This fix was **not tested** because the shared checkout is read-only.
