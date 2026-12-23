use std::ffi::OsStr;
use std::io::ErrorKind;
use std::panic::{self, AssertUnwindSafe};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{mpsc, Arc, Barrier, Mutex};
use std::thread;
use std::time::Duration;
use thread_pool::{PoolError, ThreadPool, ThreadPoolBuilder, MAX_THREADS};

const CHILD_ENV: &str = "THREAD_POOL_REGRESSION_CHILD";

struct PanicOnDrop {
    dropped_tx: mpsc::Sender<()>,
}

impl Drop for PanicOnDrop {
    fn drop(&mut self) {
        let _ = self.dropped_tx.send(());
        panic!("panic payload Drop panicked");
    }
}

struct InfinitePanicOnDrop;

impl Drop for InfinitePanicOnDrop {
    fn drop(&mut self) {
        panic::panic_any(InfinitePanicOnDrop);
    }
}

struct DropCounter {
    count: Arc<AtomicUsize>,
}

impl Drop for DropCounter {
    fn drop(&mut self) {
        self.count.fetch_add(1, Ordering::SeqCst);
    }
}

struct DropFlag(Arc<AtomicBool>);

impl Drop for DropFlag {
    fn drop(&mut self) {
        self.0.store(true, Ordering::SeqCst);
    }
}

fn run_self_child(test_name: &str, mode: &str, break_stderr: bool) -> std::process::Output {
    let exe = std::env::current_exe().expect("locate current test executable");
    let mut cmd = Command::new(exe);
    cmd.args(["--exact", test_name, "--nocapture"])
        .env(CHILD_ENV, mode)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = cmd.spawn().expect("spawn child test process");
    if break_stderr {
        // Close the read end of child's stderr pipe immediately -> EPIPE on writes.
        drop(child.stderr.take());
    }
    child.wait_with_output().expect("wait for child process")
}

// ============================================================================
// Bug 1: Worker-initiated ThreadPool::drop (EDEADLK / SIGABRT / AB-BA deadlock)
// ============================================================================

#[test]
fn bug1_worker_drop_avoids_self_join_panic() {
    let pool = Arc::new(
        ThreadPoolBuilder::new()
            .num_threads(2)
            .name_prefix("b1-self".to_string())
            .build()
            .unwrap(),
    );
    let weak_pool = Arc::downgrade(&pool);

    let both_entered = Arc::new(Barrier::new(3));
    let (ext_tx0, ext_rx0) = mpsc::channel::<()>();
    let (ext_tx1, ext_rx1) = mpsc::channel::<()>();
    let (w1_dropped_tx, w1_dropped_rx) = mpsc::channel::<()>();
    let (peer_release_tx, peer_release_rx) = mpsc::channel::<()>();
    let (w0_done_tx, w0_done_rx) = mpsc::channel::<(bool, bool)>();
    let (w1_done_tx, w1_done_rx) = mpsc::channel::<()>();

    let w1_dropped_tx = Arc::new(Mutex::new(Some(w1_dropped_tx)));
    let w1_dropped_rx = Arc::new(Mutex::new(Some(w1_dropped_rx)));
    let peer_release_rx = Arc::new(Mutex::new(Some(peer_release_rx)));
    let w0_done_tx = Arc::new(Mutex::new(Some(w0_done_tx)));
    let w1_done_tx = Arc::new(Mutex::new(Some(w1_done_tx)));

    for ext_rx in [ext_rx0, ext_rx1] {
        let pool_clone = Arc::clone(&pool);
        let entered = Arc::clone(&both_entered);
        let w1_tx_slot = Arc::clone(&w1_dropped_tx);
        let w1_rx_slot = Arc::clone(&w1_dropped_rx);
        let peer_rx_slot = Arc::clone(&peer_release_rx);
        let w0_done_slot = Arc::clone(&w0_done_tx);
        let w1_done_slot = Arc::clone(&w1_done_tx);

        pool.execute(move || {
            let name = thread::current().name().unwrap_or("").to_string();
            entered.wait();
            ext_rx.recv().unwrap();

            if name.ends_with("-0") {
                w1_rx_slot.lock().unwrap().take().unwrap().recv().unwrap();
                assert_eq!(Arc::strong_count(&pool_clone), 1);

                struct Observer {
                    post_drop_reached: Arc<AtomicBool>,
                    tx: mpsc::Sender<(bool, bool)>,
                }
                impl Drop for Observer {
                    fn drop(&mut self) {
                        let _ = self.tx.send((
                            thread::panicking(),
                            self.post_drop_reached.load(Ordering::SeqCst),
                        ));
                    }
                }

                let post_drop = Arc::new(AtomicBool::new(false));
                let _obs = Observer {
                    post_drop_reached: Arc::clone(&post_drop),
                    tx: w0_done_slot.lock().unwrap().take().unwrap(),
                };

                // Dropping final Arc<ThreadPool> on worker-0 must not panic.
                drop(pool_clone);
                post_drop.store(true, Ordering::SeqCst);
            } else {
                drop(pool_clone);
                w1_tx_slot.lock().unwrap().take().unwrap().send(()).unwrap();
                let rx = peer_rx_slot.lock().unwrap().take().unwrap();
                let _ = rx.recv_timeout(Duration::from_secs(3));
                let _ = w1_done_slot.lock().unwrap().take().unwrap().send(());
            }
        })
        .unwrap();
    }

    both_entered.wait();
    drop(pool);
    ext_tx0.send(()).unwrap();
    ext_tx1.send(()).unwrap();

    let (panicking, post_drop_reached) = w0_done_rx
        .recv_timeout(Duration::from_secs(5))
        .expect("worker-0 should complete without self-join panic");
    assert!(!panicking, "worker-initiated drop must not panic");
    assert!(
        post_drop_reached,
        "execution must continue past drop(pool_clone)"
    );
    assert_eq!(weak_pool.strong_count(), 0);

    let _ = peer_release_tx.send(());
    w1_done_rx
        .recv_timeout(Duration::from_secs(3))
        .expect("worker-1 should finish cleanly after channel close");
}

#[test]
fn bug1_panicking_task_holding_final_arc_does_not_abort() {
    if std::env::var_os(CHILD_ENV).as_deref() == Some(OsStr::new("bug1_sigabrt")) {
        let pool = Arc::new(ThreadPool::new(2).unwrap());
        let weak = Arc::downgrade(&pool);
        let (started_tx, started_rx) = mpsc::channel::<()>();
        let (ext_dropped_tx, ext_dropped_rx) = mpsc::channel::<()>();
        let (unwound_tx, unwound_rx) = mpsc::channel::<()>();

        let pool_clone = Arc::clone(&pool);
        pool.execute(move || {
            started_tx.send(()).unwrap();
            ext_dropped_rx.recv().unwrap();
            assert_eq!(Arc::strong_count(&pool_clone), 1);

            struct SignalOnDrop(mpsc::Sender<()>);
            impl Drop for SignalOnDrop {
                fn drop(&mut self) {
                    let _ = self.0.send(());
                }
            }

            // Declared before pool_clone so pool_clone drops first during unwind,
            // and _after_pool confirms worker survived ThreadPool::drop during unwind.
            let _after_pool = SignalOnDrop(unwound_tx);
            let _keep_alive_until_unwind = pool_clone;
            panic!("intentional task panic while holding final Arc<ThreadPool>");
        })
        .unwrap();

        started_rx.recv_timeout(Duration::from_secs(5)).unwrap();
        drop(pool);
        ext_dropped_tx.send(()).unwrap();

        unwound_rx
            .recv_timeout(Duration::from_secs(5))
            .expect("worker should finish unwinding without SIGABRT");
        assert_eq!(weak.strong_count(), 0);
        return;
    }

    let output = run_self_child(
        "bug1_panicking_task_holding_final_arc_does_not_abort",
        "bug1_sigabrt",
        false,
    );
    assert!(
        output.status.success(),
        "child should exit cleanly without SIGABRT: status={:?}, stderr={}",
        output.status,
        String::from_utf8_lossy(&output.stderr)
    );
}

#[test]
fn bug1_worker_drop_avoids_peer_deadlock() {
    let pool = Arc::new(
        ThreadPoolBuilder::new()
            .num_threads(2)
            .name_prefix("b1-dl".to_string())
            .build()
            .unwrap(),
    );

    let both_entered = Arc::new(Barrier::new(3));
    let (ext_tx0, ext_rx0) = mpsc::channel::<()>();
    let (ext_tx1, ext_rx1) = mpsc::channel::<()>();
    let (w0_dropped_tx, w0_dropped_rx) = mpsc::channel::<()>();
    let (w1_after_drop_tx, w1_after_drop_rx) = mpsc::channel::<()>();
    let (done_tx, done_rx) = mpsc::channel::<()>();

    let w0_dropped_tx = Arc::new(Mutex::new(Some(w0_dropped_tx)));
    let w0_dropped_rx = Arc::new(Mutex::new(Some(w0_dropped_rx)));
    let w1_after_drop_tx = Arc::new(Mutex::new(Some(w1_after_drop_tx)));
    let w1_after_drop_rx = Arc::new(Mutex::new(Some(w1_after_drop_rx)));

    for ext_rx in [ext_rx0, ext_rx1] {
        let pool_clone = Arc::clone(&pool);
        let entered = Arc::clone(&both_entered);
        let w0_tx = Arc::clone(&w0_dropped_tx);
        let w0_rx = Arc::clone(&w0_dropped_rx);
        let w1_tx = Arc::clone(&w1_after_drop_tx);
        let w1_rx = Arc::clone(&w1_after_drop_rx);
        let done = done_tx.clone();

        pool.execute(move || {
            let name = thread::current().name().unwrap_or("").to_string();
            entered.wait();
            ext_rx.recv().unwrap();

            if name.ends_with("-0") {
                drop(pool_clone);
                w0_tx.lock().unwrap().take().unwrap().send(()).unwrap();
                w1_rx.lock().unwrap().take().unwrap().recv().unwrap();
                done.send(()).unwrap();
            } else {
                w0_rx.lock().unwrap().take().unwrap().recv().unwrap();
                assert_eq!(Arc::strong_count(&pool_clone), 1);
                drop(pool_clone);
                w1_tx.lock().unwrap().take().unwrap().send(()).unwrap();
                done.send(()).unwrap();
            }
        })
        .unwrap();
    }

    both_entered.wait();
    drop(pool);
    ext_tx0.send(()).unwrap();
    ext_tx1.send(()).unwrap();

    for _ in 0..2 {
        done_rx
            .recv_timeout(Duration::from_secs(5))
            .expect("peer workers must not deadlock when worker-1 drops pool");
    }
}

#[test]
fn bug1_external_drop_still_joins_workers() {
    let pool = ThreadPool::new(2).unwrap();
    let completed = Arc::new(AtomicBool::new(false));
    let (started_tx, started_rx) = mpsc::channel::<()>();
    let (release_tx, release_rx) = mpsc::channel::<()>();

    let completed_clone = Arc::clone(&completed);
    pool.execute(move || {
        started_tx.send(()).unwrap();
        release_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        completed_clone.store(true, Ordering::SeqCst);
    })
    .unwrap();

    started_rx.recv_timeout(Duration::from_secs(2)).unwrap();
    thread::spawn(move || {
        thread::sleep(Duration::from_millis(30));
        let _ = release_tx.send(());
    });

    drop(pool);
    assert!(
        completed.load(Ordering::SeqCst),
        "external drop must wait for workers to finish"
    );
}

// ============================================================================
// Bug 2 & Bug 3: Worker survival & shutdown safety under bad payloads & EPIPE
// ============================================================================

#[test]
fn bug2_workers_survive_panicking_payload_drop_and_execute_queued_tasks() {
    let pool = ThreadPool::new(2).unwrap();
    assert_eq!(pool.num_threads(), 2);

    // Trigger PanicOnDrop on one worker, then confirm 2-way concurrency remains intact.
    let (drop_tx, drop_rx) = mpsc::channel();
    pool.execute(move || {
        panic::panic_any(PanicOnDrop {
            dropped_tx: drop_tx,
        });
    })
    .unwrap();
    drop_rx.recv_timeout(Duration::from_secs(3)).unwrap();

    // Also test an infinitely-panicking payload destructor.
    let (inf_started_tx, inf_started_rx) = mpsc::channel();
    pool.execute(move || {
        let _ = inf_started_tx.send(());
        panic::panic_any(InfinitePanicOnDrop);
    })
    .unwrap();
    inf_started_rx.recv_timeout(Duration::from_secs(3)).unwrap();

    // Prove both workers are still alive via a 2-party Barrier.
    let barrier = Arc::new(Barrier::new(2));
    let (tid_tx, tid_rx) = mpsc::channel();
    for _ in 0..2 {
        let b = Arc::clone(&barrier);
        let tx = tid_tx.clone();
        pool.execute(move || {
            b.wait();
            let _ = tx.send(thread::current().id());
        })
        .unwrap();
    }
    let tid0 = tid_rx.recv_timeout(Duration::from_secs(3)).unwrap();
    let tid1 = tid_rx.recv_timeout(Duration::from_secs(3)).unwrap();
    assert_ne!(tid0, tid1, "both workers must still be alive");

    // Single-worker pool: occupy worker with gate, queue 3 tasks, panic with PanicOnDrop,
    // and assert all 3 queued tasks execute and subsequent execute() succeeds.
    pool.shutdown();

    let single = ThreadPool::new(1).unwrap();
    let (gate_started_tx, gate_started_rx) = mpsc::channel();
    let (gate_release_tx, gate_release_rx) = mpsc::channel();
    let (drop2_tx, drop2_rx) = mpsc::channel();

    single
        .execute(move || {
            let _ = gate_started_tx.send(());
            let _ = gate_release_rx.recv_timeout(Duration::from_secs(3));
            panic::panic_any(PanicOnDrop {
                dropped_tx: drop2_tx,
            });
        })
        .unwrap();
    gate_started_rx
        .recv_timeout(Duration::from_secs(3))
        .unwrap();

    let executed = Arc::new(AtomicUsize::new(0));
    let dropped = Arc::new(AtomicUsize::new(0));
    let (done_tx, done_rx) = mpsc::channel();
    for _ in 0..3 {
        let exec = Arc::clone(&executed);
        let guard = DropCounter {
            count: Arc::clone(&dropped),
        };
        let tx = done_tx.clone();
        single
            .execute(move || {
                let _keep = guard;
                exec.fetch_add(1, Ordering::SeqCst);
                let _ = tx.send(());
            })
            .unwrap();
    }

    gate_release_tx.send(()).unwrap();
    drop2_rx.recv_timeout(Duration::from_secs(3)).unwrap();

    for _ in 0..3 {
        done_rx
            .recv_timeout(Duration::from_secs(3))
            .expect("queued task must execute after PanicOnDrop");
    }
    assert_eq!(executed.load(Ordering::SeqCst), 3);
    assert_eq!(dropped.load(Ordering::SeqCst), 3);

    let (post_tx, post_rx) = mpsc::channel();
    single
        .execute(move || {
            post_tx.send(42_usize).unwrap();
        })
        .expect("pool must remain usable after PanicOnDrop");
    assert_eq!(post_rx.recv_timeout(Duration::from_secs(3)).unwrap(), 42);
    single.shutdown();
}

#[test]
fn bug2_and_bug3_broken_stderr_worker_survives_and_shutdown_during_unwind_succeeds() {
    if std::env::var_os(CHILD_ENV).as_deref() == Some(OsStr::new("bug2_bug3_epipe")) {
        // Part 1: Bug 2 — ordinary task panic under broken stderr (EPIPE) must not kill
        // the worker, discard queued tasks, or panic on shutdown().
        let pool = ThreadPool::new(1).unwrap();
        let (gate_started_tx, gate_started_rx) = mpsc::channel();
        let (gate_release_tx, gate_release_rx) = mpsc::channel();

        pool.execute(move || {
            let _ = gate_started_tx.send(());
            let _ = gate_release_rx.recv_timeout(Duration::from_secs(3));
            panic!("ordinary task panic with broken stderr");
        })
        .unwrap();
        gate_started_rx
            .recv_timeout(Duration::from_secs(3))
            .unwrap();

        let executed = Arc::new(AtomicUsize::new(0));
        let (done_tx, done_rx) = mpsc::channel();
        for _ in 0..3 {
            let exec = Arc::clone(&executed);
            let tx = done_tx.clone();
            pool.execute(move || {
                exec.fetch_add(1, Ordering::SeqCst);
                let _ = tx.send(());
            })
            .unwrap();
        }

        gate_release_tx.send(()).unwrap();
        for _ in 0..3 {
            done_rx
                .recv_timeout(Duration::from_secs(3))
                .expect("all queued tasks must run under broken stderr");
        }
        assert_eq!(executed.load(Ordering::SeqCst), 3);

        let (post_tx, post_rx) = mpsc::channel();
        pool.execute(move || {
            post_tx.send(99_usize).unwrap();
        })
        .expect("pool must still accept tasks under broken stderr");
        assert_eq!(post_rx.recv_timeout(Duration::from_secs(3)).unwrap(), 99);
        pool.shutdown();

        // Part 2: Bug 3 — Drop during caller unwind under broken stderr must not abort.
        let pool2 = ThreadPool::new(2).unwrap();
        let (p_tx, p_rx) = mpsc::channel();
        pool2
            .execute(move || {
                let _ = p_tx.send(());
                panic!("task panic before unwind drop");
            })
            .unwrap();
        p_rx.recv_timeout(Duration::from_secs(3)).unwrap();

        let res = panic::catch_unwind(AssertUnwindSafe(move || {
            let _owned = pool2;
            panic!("caller unwind under broken stderr");
        }));
        assert!(res.is_err());
        return;
    }

    let output = run_self_child(
        "bug2_and_bug3_broken_stderr_worker_survives_and_shutdown_during_unwind_succeeds",
        "bug2_bug3_epipe",
        true,
    );
    assert!(
        output.status.success(),
        "child must survive broken stderr without worker death or SIGABRT: status={:?}, stdout={}",
        output.status,
        String::from_utf8_lossy(&output.stdout)
    );
}

// ============================================================================
// Bug 4: Breaking/preventing Arc<ThreadPool> reference cycles
// ============================================================================

#[test]
fn bug4_pool_handle_prevents_arc_reference_cycle() {
    let pool = Arc::new(ThreadPool::new(2).unwrap());
    let weak = Arc::downgrade(&pool);
    let handle = pool.handle();
    assert!(!handle.is_closed());

    let (tx, rx) = mpsc::channel();
    let nested_handle = handle.clone();
    handle
        .execute(move || {
            nested_handle
                .execute(move || {
                    tx.send(123_usize).unwrap();
                })
                .unwrap();
        })
        .unwrap();

    assert_eq!(rx.recv_timeout(Duration::from_secs(3)).unwrap(), 123);
    assert_eq!(weak.strong_count(), 1);

    // Dropping the owning pool closes all handles cleanly with no reference cycle.
    drop(pool);
    assert_eq!(weak.strong_count(), 0);
    assert!(handle.is_closed());
    assert!(matches!(handle.execute(|| {}), Err(PoolError::Shutdown)));
}

#[test]
fn bug4_shutdown_now_breaks_nested_starvation_arc_cycle() {
    let pool = Arc::new(
        ThreadPoolBuilder::new()
            .num_threads(1)
            .name_prefix("b4-nest".to_string())
            .build()
            .unwrap(),
    );
    let weak = Arc::downgrade(&pool);
    let (queued_tx, queued_rx) = mpsc::channel();
    let task2_dropped = Arc::new(AtomicBool::new(false));
    let task1_exited = Arc::new(AtomicBool::new(false));

    {
        let p1 = Arc::clone(&pool);
        let t2_drop = Arc::clone(&task2_dropped);
        let t1_exit = Arc::clone(&task1_exited);
        pool.execute(move || {
            let (done_tx, done_rx) = mpsc::channel::<()>();
            let p2 = Arc::clone(&p1);
            let flag = DropFlag(t2_drop);
            p1.execute(move || {
                let _keep = (p2, flag, done_tx);
            })
            .unwrap();
            drop(p1);
            queued_tx.send(()).unwrap();
            // Starvation wait: unblocked as soon as shutdown_now drops buffered Task 2.
            let _ = done_rx.recv();
            t1_exit.store(true, Ordering::SeqCst);
        })
        .unwrap();
    }

    queued_rx.recv_timeout(Duration::from_secs(3)).unwrap();
    assert_eq!(weak.strong_count(), 2);

    // Break the cycle via &self shutdown_now().
    let cancelled = pool.shutdown_now();
    assert_eq!(cancelled, 1);
    assert!(task2_dropped.load(Ordering::SeqCst));
    assert_eq!(weak.strong_count(), 1);
    assert!(matches!(pool.execute(|| {}), Err(PoolError::Shutdown)));

    // Owner now has exclusive ownership and can shut down and join cleanly.
    let owned = Arc::try_unwrap(pool).expect("Arc cycle must be broken by shutdown_now");
    owned.shutdown();
    assert!(task1_exited.load(Ordering::SeqCst));
    assert_eq!(weak.strong_count(), 0);
}

#[test]
fn bug4_shutdown_now_breaks_blocked_multi_worker_arc_cycle() {
    let pool = Arc::new(
        ThreadPoolBuilder::new()
            .num_threads(2)
            .name_prefix("b4-multi".to_string())
            .build()
            .unwrap(),
    );
    let weak = Arc::downgrade(&pool);
    let both_entered = Arc::new(Barrier::new(3));
    let (unblock_tx0, unblock_rx0) = mpsc::channel::<()>();
    let (unblock_tx1, unblock_rx1) = mpsc::channel::<()>();
    let task3_dropped = Arc::new(AtomicBool::new(false));

    for rx in [unblock_rx0, unblock_rx1] {
        let b = Arc::clone(&both_entered);
        pool.execute(move || {
            b.wait();
            let _ = rx.recv();
        })
        .unwrap();
    }
    both_entered.wait();

    // Queue Task 3 capturing Arc<ThreadPool> + DropFlag while both workers are blocked.
    {
        let p = Arc::clone(&pool);
        let flag = DropFlag(Arc::clone(&task3_dropped));
        pool.execute(move || {
            let _keep = (p, flag);
        })
        .unwrap();
    }
    assert_eq!(weak.strong_count(), 2);

    // Breaking the cycle does not require workers to unblock first.
    let cancelled = pool.shutdown_now();
    assert_eq!(cancelled, 1);
    assert!(task3_dropped.load(Ordering::SeqCst));
    assert_eq!(weak.strong_count(), 1);

    // Now unblock workers and cleanly join them.
    drop(unblock_tx0);
    drop(unblock_tx1);
    let owned = Arc::try_unwrap(pool).expect("Arc cycle must be broken");
    owned.shutdown();
    assert_eq!(weak.strong_count(), 0);
}

#[test]
fn bug4_close_drains_queued_tasks_and_rejects_new_submissions() {
    let pool = ThreadPool::new(1).unwrap();
    let handle = pool.handle();
    let (gate_started_tx, gate_started_rx) = mpsc::channel();
    let (gate_release_tx, gate_release_rx) = mpsc::channel();
    let executed = Arc::new(AtomicUsize::new(0));

    pool.execute(move || {
        gate_started_tx.send(()).unwrap();
        gate_release_rx
            .recv_timeout(Duration::from_secs(3))
            .unwrap();
    })
    .unwrap();
    gate_started_rx
        .recv_timeout(Duration::from_secs(3))
        .unwrap();

    for _ in 0..3 {
        let exec = Arc::clone(&executed);
        pool.execute(move || {
            exec.fetch_add(1, Ordering::SeqCst);
        })
        .unwrap();
    }

    // Close submission without discarding already-queued work.
    pool.close();
    assert!(handle.is_closed());
    assert!(matches!(pool.execute(|| {}), Err(PoolError::Shutdown)));
    assert!(matches!(handle.execute(|| {}), Err(PoolError::Shutdown)));

    gate_release_tx.send(()).unwrap();
    // Drop must still join workers even though close() was already called.
    drop(pool);
    assert_eq!(executed.load(Ordering::SeqCst), 3);
}

// ============================================================================
// Bugs 5, 6, 7: Validation & oversized num_threads public API contracts
// ============================================================================

#[test]
fn bug5_bug6_bug7_constructor_validation_contracts() {
    if std::env::var_os(CHILD_ENV).as_deref() == Some(OsStr::new("bug7_oom")) {
        // Subprocess ensures 1<<50 never triggers handle_alloc_error / SIGABRT.
        let res = ThreadPoolBuilder::new().num_threads(1usize << 50).build();
        assert!(matches!(res, Err(PoolError::SpawnError(_))));
        let res2 = ThreadPool::new(usize::MAX);
        assert!(matches!(res2, Err(PoolError::SpawnError(_))));
        return;
    }

    // Bug 5: zero threads returns InvalidConfig without panicking.
    let zero_err = ThreadPool::new(0).expect_err("ThreadPool::new(0) must return Err");
    assert!(matches!(zero_err, PoolError::InvalidConfig(_)));
    assert!(!zero_err.to_string().contains("Failed to spawn"));

    // Bug 6: NUL byte in name_prefix returns SpawnError(InvalidInput) without panicking.
    let nul_err = ThreadPoolBuilder::new()
        .num_threads(2)
        .name_prefix("svc\0pool".to_string())
        .build()
        .expect_err("NUL name_prefix must return Err");
    assert!(matches!(
        nul_err,
        PoolError::SpawnError(ref e) if e.kind() == ErrorKind::InvalidInput
    ));

    // Bug 7: MAX_THREADS + 1 returns SpawnError without panicking or aborting.
    let max_err = ThreadPool::new(MAX_THREADS + 1).expect_err("MAX_THREADS + 1 must return Err");
    assert!(matches!(max_err, PoolError::SpawnError(_)));

    let output = run_self_child(
        "bug5_bug6_bug7_constructor_validation_contracts",
        "bug7_oom",
        false,
    );
    assert!(
        output.status.success(),
        "oversized num_threads child must exit cleanly without SIGABRT: status={:?}",
        output.status
    );
}
