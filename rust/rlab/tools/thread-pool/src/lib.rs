//! A simple thread pool implementation for learning purposes
//!
//! This thread pool is inspired by Rayon and demonstrates:
//! - Task distribution using channels
//! - Worker thread management
//! - Graceful shutdown
//! - Basic error handling

use crossbeam::channel::{self, Receiver, Sender};
use std::any::Any;
use std::io::Write;
use std::panic::{self, AssertUnwindSafe};
use std::sync::{Arc, Mutex, RwLock, Weak};

pub mod builder;
pub mod worker;

pub use builder::ThreadPoolBuilder;
use worker::Worker;

/// Maximum number of worker threads allowed in a single [`ThreadPool`].
///
/// Bounding the thread count prevents oversized requests from overflowing
/// allocation capacities or triggering out-of-memory aborts before spawning.
pub const MAX_THREADS: usize = 65_536;

/// Error type for thread pool operations
#[derive(Debug)]
pub enum PoolError {
    /// The thread pool has been shut down
    Shutdown,
    /// Invalid thread pool configuration (for example, `num_threads == 0`)
    InvalidConfig(String),
    /// Failed to spawn a worker thread (including invalid thread name or allocation failure)
    SpawnError(std::io::Error),
}

impl std::fmt::Display for PoolError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            PoolError::Shutdown => write!(f, "Thread pool has been shut down"),
            PoolError::InvalidConfig(msg) => {
                write!(f, "Invalid thread pool configuration: {msg}")
            }
            PoolError::SpawnError(e) => write!(f, "Failed to spawn worker thread: {e}"),
        }
    }
}

impl std::error::Error for PoolError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            PoolError::SpawnError(e) => Some(e),
            PoolError::Shutdown | PoolError::InvalidConfig(_) => None,
        }
    }
}

/// Type alias for task closure
type Task = Box<dyn FnOnce() + Send + 'static>;

/// Internal message types sent to workers
enum Message {
    /// Execute this task
    Work(Task),
}

/// Drops a panic payload without ever allowing a panicking `Drop` implementation
/// to unwind past this function or abort during cleanup.
pub(crate) fn drop_panic_payload(mut payload: Box<dyn Any + Send + 'static>) {
    const MAX_NESTED_DROPS: usize = 4;
    for _ in 0..MAX_NESTED_DROPS {
        match panic::catch_unwind(AssertUnwindSafe(move || {
            drop(payload);
        })) {
            Ok(()) => return,
            Err(nested) => payload = nested,
        }
    }
    // The payload's destructor keeps panicking; forget it to bound unwind depth
    // and guarantee this helper never unwinds or triggers a double-panic abort.
    std::mem::forget(payload);
}

/// Logs a caught task panic without panicking on `stderr` I/O errors, then
/// drops the payload safely.
pub(crate) fn report_worker_task_panic(id: usize, payload: Box<dyn Any + Send + 'static>) {
    let _ = writeln!(
        std::io::stderr(),
        "Worker {id}: task panicked ({payload:?}); continuing"
    );
    drop_panic_payload(payload);
}

/// Logs a worker join panic during shutdown without panicking on `stderr` I/O
/// errors, then drops the payload safely.
pub(crate) fn report_worker_shutdown_panic(id: usize, payload: Box<dyn Any + Send + 'static>) {
    let _ = writeln!(
        std::io::stderr(),
        "Worker {id} panicked during shutdown: {payload:?}"
    );
    drop_panic_payload(payload);
}

/// A cloneable, non-owning handle for submitting tasks to a [`ThreadPool`].
///
/// Unlike wrapping [`ThreadPool`] in an [`Arc`], capturing a `PoolHandle` inside
/// submitted tasks does not extend the pool's lifetime or create a reference
/// cycle through queued tasks. Once the owning [`ThreadPool`] is closed or
/// dropped, [`PoolHandle::execute`] returns [`Err(PoolError::Shutdown)`](PoolError::Shutdown).
///
/// # Examples
///
/// ```
/// use std::sync::mpsc;
/// use thread_pool::ThreadPool;
///
/// let pool = ThreadPool::new(2).unwrap();
/// let handle = pool.handle();
/// let (tx, rx) = mpsc::channel();
///
/// pool.execute(move || {
///     handle.execute(move || {
///         tx.send(42).unwrap();
///     }).unwrap();
/// }).unwrap();
///
/// assert_eq!(rx.recv().unwrap(), 42);
/// pool.shutdown();
/// ```
#[derive(Clone, Debug)]
pub struct PoolHandle {
    sender: Weak<RwLock<Option<Sender<Message>>>>,
}

impl PoolHandle {
    /// Submit a task to the associated [`ThreadPool`].
    ///
    /// # Errors
    ///
    /// Returns [`PoolError::Shutdown`] if the pool has been closed or dropped.
    pub fn execute<F>(&self, f: F) -> Result<(), PoolError>
    where
        F: FnOnce() + Send + 'static,
    {
        let sender_lock = self.sender.upgrade().ok_or(PoolError::Shutdown)?;
        let guard = sender_lock.read().unwrap_or_else(|e| e.into_inner());
        match guard.as_ref() {
            Some(sender) => sender
                .send(Message::Work(Box::new(f)))
                .map_err(|_| PoolError::Shutdown),
            None => Err(PoolError::Shutdown),
        }
    }

    /// Returns `true` if the associated pool has been closed or dropped.
    pub fn is_closed(&self) -> bool {
        match self.sender.upgrade() {
            Some(sender_lock) => sender_lock
                .read()
                .unwrap_or_else(|e| e.into_inner())
                .is_none(),
            None => true,
        }
    }
}

/// A simple thread pool for executing tasks concurrently
///
/// # Examples
///
/// ```
/// use thread_pool::ThreadPool;
///
/// let pool = ThreadPool::new(4).unwrap();
///
/// pool.execute(|| {
///     println!("Task running in thread pool");
/// }).unwrap();
///
/// // Thread pool will shut down when dropped
/// ```
pub struct ThreadPool {
    /// Shared sender slot for dispatching tasks to workers (also weakly
    /// referenced by [`PoolHandle`]s).
    sender: Arc<RwLock<Option<Sender<Message>>>>,
    /// Internal receiver handle used only by [`ThreadPool::shutdown_now`] to
    /// drain queued unstarted tasks and release their captures.
    receiver: Mutex<Option<Receiver<Message>>>,
    /// Worker threads
    workers: Vec<Worker>,
    /// Thread pool configuration
    config: PoolConfig,
}

impl std::fmt::Debug for ThreadPool {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let is_closed = self
            .sender
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .is_none();
        f.debug_struct("ThreadPool")
            .field("num_threads", &self.config.num_threads)
            .field("name_prefix", &self.config.name_prefix)
            .field("closed", &is_closed)
            .finish()
    }
}

/// Configuration for the thread pool
#[derive(Clone, Debug)]
pub struct PoolConfig {
    /// Number of worker threads
    pub num_threads: usize,
    /// Thread stack size in bytes (0 for default)
    pub stack_size: usize,
    /// Thread name prefix
    pub name_prefix: String,
}

impl Default for PoolConfig {
    fn default() -> Self {
        Self {
            num_threads: num_cpus::get(),
            stack_size: 0,
            name_prefix: "pool-worker".to_string(),
        }
    }
}

impl ThreadPool {
    /// Create a new thread pool with the specified number of threads.
    ///
    /// # Errors
    ///
    /// Returns an error if:
    /// - `num_threads` is 0 ([`PoolError::InvalidConfig`])
    /// - `num_threads` exceeds [`MAX_THREADS`] or worker storage cannot be
    ///   allocated ([`PoolError::SpawnError`])
    /// - A worker thread fails to spawn ([`PoolError::SpawnError`])
    pub fn new(num_threads: usize) -> Result<Self, PoolError> {
        ThreadPoolBuilder::new().num_threads(num_threads).build()
    }

    /// Create a thread pool with default configuration.
    ///
    /// Uses `num_cpus::get()` as the number of worker threads.
    ///
    /// # Errors
    ///
    /// Returns an error if the default configuration is invalid or a worker
    /// thread fails to spawn.
    pub fn with_defaults() -> Result<Self, PoolError> {
        ThreadPoolBuilder::new().build()
    }

    /// Create a cloneable, non-owning [`PoolHandle`] for submitting tasks
    /// without extending the pool's lifetime.
    pub fn handle(&self) -> PoolHandle {
        PoolHandle {
            sender: Arc::downgrade(&self.sender),
        }
    }

    /// Execute a task in the thread pool.
    ///
    /// # Errors
    ///
    /// Returns [`PoolError::Shutdown`] if the pool has been closed or shut down.
    pub fn execute<F>(&self, f: F) -> Result<(), PoolError>
    where
        F: FnOnce() + Send + 'static,
    {
        let guard = self.sender.read().unwrap_or_else(|e| e.into_inner());
        match guard.as_ref() {
            Some(sender) => sender
                .send(Message::Work(Box::new(f)))
                .map_err(|_| PoolError::Shutdown),
            None => Err(PoolError::Shutdown),
        }
    }

    /// Get the number of worker threads
    pub fn num_threads(&self) -> usize {
        self.config.num_threads
    }

    /// Close the submission channel without requiring exclusive ownership.
    ///
    /// Subsequent [`ThreadPool::execute`] and [`PoolHandle::execute`] calls
    /// return [`Err(PoolError::Shutdown)`](PoolError::Shutdown). Already-queued
    /// tasks continue to be drained by workers, and workers exit once the queue
    /// is empty. This method does not block waiting for workers to join.
    pub fn close(&self) {
        let sender = {
            let mut guard = self.sender.write().unwrap_or_else(|e| e.into_inner());
            guard.take()
        };
        drop(sender);
    }

    /// Close the submission channel and immediately cancel and drop all queued,
    /// not-yet-started tasks, returning the number of cancelled tasks.
    ///
    /// Because this method takes `&self` and drops queued task closures outside
    /// internal locks, it breaks reference cycles caused by buffered tasks
    /// capturing an `Arc<ThreadPool>` even when all workers are blocked.
    pub fn shutdown_now(&self) -> usize {
        self.close();

        let mut drained = Vec::new();
        {
            let guard = self.receiver.lock().unwrap_or_else(|e| e.into_inner());
            if let Some(receiver) = guard.as_ref() {
                while let Ok(msg) = receiver.try_recv() {
                    drained.push(msg);
                }
            }
        }

        let cancelled = drained.len();
        // Drop each cancelled task individually outside locks so a panicking
        // task destructor cannot abort cleanup or leave later captures live.
        for msg in drained {
            if let Err(err) = panic::catch_unwind(AssertUnwindSafe(move || {
                drop(msg);
            })) {
                drop_panic_payload(err);
            }
        }
        cancelled
    }

    /// Shut down the thread pool gracefully.
    ///
    /// When called from outside the pool, this closes the task channel and
    /// waits for all pending tasks and worker threads to finish before
    /// returning. If called (or dropped) from inside one of the pool's own
    /// worker threads, the channel is closed and worker handles are detached so
    /// workers exit cleanly once their work finishes without self-joining
    /// (`EDEADLK`) or risking peer deadlock.
    pub fn shutdown(mut self) {
        self.shutdown_internal();
    }

    fn shutdown_internal(&mut self) {
        // Drop the sender to close the channel so workers exit once queued
        // tasks drain.
        self.close();

        // Release the pool's internal receiver clone so only workers hold
        // active receivers during drain.
        let receiver = {
            let mut guard = self.receiver.lock().unwrap_or_else(|e| e.into_inner());
            guard.take()
        };
        drop(receiver);

        let current_id = std::thread::current().id();
        let called_from_worker = self.workers.iter().any(|worker| {
            worker
                .thread
                .as_ref()
                .is_some_and(|handle| handle.thread().id() == current_id)
        });

        if called_from_worker {
            // Detach all worker handles instead of joining: joining self panics
            // with EDEADLK (aborting if unwinding), and joining peer workers
            // from inside a worker can deadlock if a peer waits on this worker.
            for worker in &mut self.workers {
                let _ = worker.thread.take();
            }
            return;
        }

        // Wait for all workers to finish. Never unwind out of the join loop so
        // every remaining worker is always joined and Drop never double-panics.
        for worker in &mut self.workers {
            if let Some(thread) = worker.thread.take() {
                if let Err(err) = thread.join() {
                    report_worker_shutdown_panic(worker.id, err);
                }
            }
        }
    }
}

impl Drop for ThreadPool {
    fn drop(&mut self) {
        self.shutdown_internal();
    }
}

/// Channel endpoints and worker handles produced by [`create_workers`].
pub(crate) struct WorkerParts {
    pub(crate) sender: Sender<Message>,
    pub(crate) receiver: Receiver<Message>,
    pub(crate) workers: Vec<Worker>,
}

/// Creates workers and returns them along with the channel endpoints.
///
/// If validation, allocation, or spawning any worker fails, closes the channel
/// and joins all workers spawned so far before returning the error.
pub(crate) fn create_workers(config: &PoolConfig) -> Result<WorkerParts, PoolError> {
    if config.num_threads == 0 {
        return Err(PoolError::InvalidConfig(
            "num_threads must be positive".to_string(),
        ));
    }
    if config.num_threads > MAX_THREADS {
        return Err(PoolError::SpawnError(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            format!(
                "num_threads ({}) exceeds maximum supported limit ({MAX_THREADS})",
                config.num_threads
            ),
        )));
    }

    let mut workers = Vec::new();
    workers.try_reserve_exact(config.num_threads).map_err(|_| {
        PoolError::SpawnError(std::io::Error::new(
            std::io::ErrorKind::OutOfMemory,
            "requested num_threads exceeds allocatable worker vector capacity",
        ))
    })?;

    let (sender, receiver) = channel::unbounded();

    for id in 0..config.num_threads {
        match Worker::spawn(id, receiver.clone(), &config.name_prefix, config.stack_size) {
            Ok(worker) => workers.push(worker),
            Err(err) => {
                drop(sender);
                drop(receiver);
                for mut worker in workers {
                    if let Some(thread) = worker.thread.take() {
                        if let Err(join_err) = thread.join() {
                            drop_panic_payload(join_err);
                        }
                    }
                }
                return Err(err);
            }
        }
    }

    Ok(WorkerParts {
        sender,
        receiver,
        workers,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::time::Duration;

    #[test]
    fn test_basic_execution() {
        let pool = ThreadPool::new(2).unwrap();
        let counter = Arc::new(AtomicUsize::new(0));
        let (done_tx, done_rx) = channel::bounded(10);

        for _ in 0..10 {
            let counter = Arc::clone(&counter);
            let done_tx = done_tx.clone();
            pool.execute(move || {
                counter.fetch_add(1, Ordering::SeqCst);
                let _ = done_tx.send(());
            })
            .unwrap();
        }

        for _ in 0..10 {
            done_rx.recv_timeout(Duration::from_secs(2)).unwrap();
        }

        assert_eq!(counter.load(Ordering::SeqCst), 10);
    }

    #[test]
    fn test_worker_survives_task_panic() {
        let pool = ThreadPool::new(1).unwrap();
        let (done_tx, done_rx) = channel::bounded(1);

        pool.execute(|| {
            panic!("intentional task panic");
        })
        .unwrap();

        pool.execute(move || {
            done_tx.send(42_usize).unwrap();
        })
        .unwrap();

        assert_eq!(done_rx.recv_timeout(Duration::from_secs(2)).unwrap(), 42);
        pool.shutdown();
    }

    #[test]
    fn test_shutdown() {
        let pool = ThreadPool::new(2).unwrap();
        let counter = Arc::new(AtomicUsize::new(0));

        for _ in 0..5 {
            let counter = Arc::clone(&counter);
            pool.execute(move || {
                std::thread::sleep(Duration::from_millis(10));
                counter.fetch_add(1, Ordering::SeqCst);
            })
            .unwrap();
        }

        pool.shutdown();
        assert_eq!(counter.load(Ordering::SeqCst), 5);
    }

    #[test]
    fn test_execute_after_shutdown() {
        let pool = ThreadPool::new(1).unwrap();
        pool.shutdown();
        // After shutdown, pool is consumed, so we can't test this directly
        // But we can test that the shutdown happened correctly
    }

    #[test]
    #[should_panic(expected = "num_threads must be positive")]
    fn test_zero_threads() {
        ThreadPoolBuilder::new().num_threads(0).build().unwrap();
    }

    #[test]
    fn test_zero_threads_returns_invalid_config_without_panic() {
        let new_res = panic::catch_unwind(|| ThreadPool::new(0));
        match new_res {
            Ok(Err(err @ PoolError::InvalidConfig(_))) => {
                assert!(err
                    .to_string()
                    .contains("Invalid thread pool configuration"));
                assert!(err.to_string().contains("num_threads must be positive"));
            }
            Ok(Err(other)) => panic!("expected InvalidConfig, got {other:?}"),
            Ok(Ok(_)) => panic!("expected error for num_threads == 0"),
            Err(_) => panic!("ThreadPool::new(0) should return Err, not panic"),
        }

        let builder_res = ThreadPoolBuilder::new().num_threads(0).build();
        assert!(matches!(builder_res, Err(PoolError::InvalidConfig(_))));
    }

    #[test]
    fn test_nul_name_prefix_rejected_in_builder_and_worker() {
        for bad_prefix in ["worker\0bad", "worker\0", "\0worker", "\0"] {
            let res = ThreadPoolBuilder::new()
                .num_threads(2)
                .name_prefix(bad_prefix.to_string())
                .build();
            match res {
                Err(PoolError::SpawnError(err)) => {
                    assert_eq!(err.kind(), std::io::ErrorKind::InvalidInput);
                }
                Err(other) => panic!("expected SpawnError for {bad_prefix:?}, got {other:?}"),
                Ok(_) => panic!("expected error for NUL prefix {bad_prefix:?}"),
            }

            let (_tx, rx) = channel::unbounded();
            let spawn_res = Worker::spawn(0, rx, bad_prefix, 0);
            assert!(matches!(
                spawn_res,
                Err(PoolError::SpawnError(e)) if e.kind() == std::io::ErrorKind::InvalidInput
            ));
        }

        // Empty prefix has no interior NUL and should build cleanly.
        let pool = ThreadPoolBuilder::new()
            .num_threads(1)
            .name_prefix(String::new())
            .build()
            .unwrap();
        pool.shutdown();
    }

    #[test]
    fn test_oversized_num_threads_returns_spawn_error() {
        let worker_size = std::mem::size_of::<Worker>();
        let overflow_threshold = (isize::MAX as usize) / worker_size + 1;
        for &count in &[
            MAX_THREADS + 1,
            1usize << 50,
            overflow_threshold,
            usize::MAX,
        ] {
            let res_new = ThreadPool::new(count);
            assert!(
                matches!(res_new, Err(PoolError::SpawnError(_))),
                "ThreadPool::new({count}) should return SpawnError"
            );
            let res_builder = ThreadPoolBuilder::new().num_threads(count).build();
            assert!(
                matches!(res_builder, Err(PoolError::SpawnError(_))),
                "ThreadPoolBuilder({count}) should return SpawnError"
            );
        }
    }

    struct NestedPanicPayload {
        remaining: usize,
        drops: Arc<AtomicUsize>,
    }

    impl Drop for NestedPanicPayload {
        fn drop(&mut self) {
            self.drops.fetch_add(1, Ordering::SeqCst);
            if self.remaining > 0 {
                panic::panic_any(NestedPanicPayload {
                    remaining: self.remaining - 1,
                    drops: Arc::clone(&self.drops),
                });
            }
        }
    }

    struct InfinitePanicPayload;

    impl Drop for InfinitePanicPayload {
        fn drop(&mut self) {
            panic::panic_any(InfinitePanicPayload);
        }
    }

    #[test]
    fn test_drop_panic_payload_is_panic_safe() {
        let drops = Arc::new(AtomicUsize::new(0));
        let payload: Box<dyn Any + Send> = Box::new(NestedPanicPayload {
            remaining: 2,
            drops: Arc::clone(&drops),
        });
        drop_panic_payload(payload);
        assert_eq!(drops.load(Ordering::SeqCst), 3);

        // Self-reproducing panicking payload must terminate cleanly without aborting.
        let infinite: Box<dyn Any + Send> = Box::new(InfinitePanicPayload);
        drop_panic_payload(infinite);
    }

    /// Directly exercises `ThreadPool::shutdown_internal` when a worker thread
    /// actually exited with a panicking-Drop payload (defense-in-depth for Bug 3).
    fn build_pool_with_panicking_worker0(
        infinite_payload: bool,
        worker1_finished: Arc<std::sync::atomic::AtomicBool>,
        worker1_gate_rx: Receiver<()>,
    ) -> ThreadPool {
        let (sender, receiver) = channel::unbounded();
        let w0 = std::thread::spawn(move || {
            if infinite_payload {
                panic::panic_any(InfinitePanicPayload);
            } else {
                panic::panic_any(NestedPanicPayload {
                    remaining: 2,
                    drops: Arc::new(AtomicUsize::new(0)),
                });
            }
        });
        let w1_done = Arc::clone(&worker1_finished);
        let w1 = std::thread::spawn(move || {
            let _ = worker1_gate_rx.recv_timeout(Duration::from_secs(2));
            w1_done.store(true, Ordering::SeqCst);
        });
        ThreadPool {
            sender: Arc::new(RwLock::new(Some(sender))),
            receiver: Mutex::new(Some(receiver)),
            workers: vec![
                Worker {
                    id: 0,
                    thread: Some(w0),
                },
                Worker {
                    id: 1,
                    thread: Some(w1),
                },
            ],
            config: PoolConfig {
                num_threads: 2,
                stack_size: 0,
                name_prefix: "test-bug3".to_string(),
            },
        }
    }

    #[test]
    fn test_shutdown_internal_survives_panicking_worker_payload_and_joins_peers() {
        for infinite in [false, true] {
            let worker1_finished = Arc::new(std::sync::atomic::AtomicBool::new(false));
            let (gate_tx, gate_rx) = channel::bounded::<()>(1);
            let pool =
                build_pool_with_panicking_worker0(infinite, Arc::clone(&worker1_finished), gate_rx);

            // Release worker 1 asynchronously; shutdown must wait for it.
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(30));
                let _ = gate_tx.send(());
            });

            pool.shutdown();
            assert!(
                worker1_finished.load(Ordering::SeqCst),
                "shutdown must finish joining worker 1 even when worker 0 panicked with bad payload"
            );
        }
    }

    #[test]
    fn test_drop_during_unwind_survives_panicking_worker_payload() {
        let worker1_finished = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let (gate_tx, gate_rx) = channel::bounded::<()>(1);
        let pool = build_pool_with_panicking_worker0(true, Arc::clone(&worker1_finished), gate_rx);
        let _ = gate_tx.send(());

        // Dropping the pool while already unwinding must NOT trigger a double-panic SIGABRT.
        let res = panic::catch_unwind(AssertUnwindSafe(move || {
            let _owned = pool;
            panic!("caller unwind triggers ThreadPool::drop");
        }));
        assert!(res.is_err());
        assert!(worker1_finished.load(Ordering::SeqCst));
    }

    #[test]
    fn test_shutdown_internal_survives_broken_stderr_with_panicked_worker() {
        const ENV_KEY: &str = "TP_UNIT_BROKEN_STDERR_SHUTDOWN";
        if std::env::var_os(ENV_KEY).is_some() {
            // 1) Normal shutdown() with a panicked worker 0 under broken stderr must still join worker 1.
            let w1_done = Arc::new(std::sync::atomic::AtomicBool::new(false));
            let (gate_tx, gate_rx) = channel::bounded::<()>(1);
            let pool = build_pool_with_panicking_worker0(false, Arc::clone(&w1_done), gate_rx);
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(20));
                let _ = gate_tx.send(());
            });
            pool.shutdown();
            assert!(w1_done.load(Ordering::SeqCst));

            // 2) Drop during unwind with a panicked worker 0 under broken stderr must not SIGABRT.
            let w1_done2 = Arc::new(std::sync::atomic::AtomicBool::new(false));
            let (gate_tx2, gate_rx2) = channel::bounded::<()>(1);
            let pool2 = build_pool_with_panicking_worker0(false, Arc::clone(&w1_done2), gate_rx2);
            let _ = gate_tx2.send(());
            let res = panic::catch_unwind(AssertUnwindSafe(move || {
                let _owned = pool2;
                panic!("caller unwind with broken stderr");
            }));
            assert!(res.is_err());
            assert!(w1_done2.load(Ordering::SeqCst));
            return;
        }

        let exe = std::env::current_exe().expect("locate test binary");
        let mut child = std::process::Command::new(exe)
            .args([
                "--exact",
                "tests::test_shutdown_internal_survives_broken_stderr_with_panicked_worker",
                "--nocapture",
            ])
            .env(ENV_KEY, "1")
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .spawn()
            .expect("spawn child test");
        // Break child's stderr pipe immediately (EPIPE).
        drop(child.stderr.take());
        let output = child.wait_with_output().expect("wait for child");
        assert!(
            output.status.success(),
            "shutdown_internal must survive broken stderr without unwinding or SIGABRT: status={:?}, stdout={}",
            output.status,
            String::from_utf8_lossy(&output.stdout)
        );
    }
}
