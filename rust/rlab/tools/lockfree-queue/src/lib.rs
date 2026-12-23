//! Lock-free queue implementations for learning concurrency
//!
//! This crate provides lock-free queue implementations to understand:
//! - Atomic operations (Relaxed, Acquire, Release, AcqRel, SeqCst)
//! - Memory ordering semantics
//! - ABA problem and solutions
//! - Cache coherence and false sharing
//!
//! # Queue Types
//!
//! - [`MpmcQueue`]: Multi-Producer Multi-Consumer queue
//! - [`MpscQueue`]: Multi-Producer Single-Consumer queue (optimized)

use std::sync::atomic::{AtomicUsize, Ordering};

pub mod mpmc;
pub mod mpsc;

pub use mpmc::MpmcQueue;
pub use mpsc::{BoundedMpscQueue, MpscQueue};

/// Error returned when pushing a value into a bounded queue fails.
///
/// Preserves ownership of the rejected value so callers can inspect, retry, or
/// recover it without losing non-`Copy` resources.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PushError<T> {
    /// The queue is full; carries the rejected value back to the caller.
    Full(T),
}

impl<T> PushError<T> {
    /// Consume the error and return the rejected value.
    pub fn into_inner(self) -> T {
        match self {
            PushError::Full(item) => item,
        }
    }
}

impl<T> std::fmt::Display for PushError<T> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            PushError::Full(_) => write!(f, "Queue is full"),
        }
    }
}

impl<T: std::fmt::Debug> std::error::Error for PushError<T> {}

impl<T> From<PushError<T>> for QueueError {
    fn from(err: PushError<T>) -> Self {
        match err {
            PushError::Full(_) => QueueError::Full,
        }
    }
}

/// Error types for queue operations
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QueueError {
    /// The queue is full
    Full,
    /// The queue is empty
    Empty,
    /// The queue has been closed
    Closed,
}

impl std::fmt::Display for QueueError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            QueueError::Full => write!(f, "Queue is full"),
            QueueError::Empty => write!(f, "Queue is empty"),
            QueueError::Closed => write!(f, "Queue is closed"),
        }
    }
}

impl std::error::Error for QueueError {}

/// Memory ordering helpers
pub mod ordering {
    use std::sync::atomic::Ordering;

    /// For load operations that need to see all previous stores
    pub const LOAD: Ordering = Ordering::Acquire;
    /// For store operations that need to be seen by subsequent loads
    pub const STORE: Ordering = Ordering::Release;
    /// For read-modify-write operations
    pub const RMW: Ordering = Ordering::AcqRel;
    /// For operations that need total ordering
    pub const SEQ_CST: Ordering = Ordering::SeqCst;
    /// For operations that don't need synchronization
    pub const RELAXED: Ordering = Ordering::Relaxed;
}

/// Statistics for queue operations (for debugging/learning)
#[derive(Debug, Default)]
pub struct QueueStats {
    /// Number of successful pushes
    pub push_count: AtomicUsize,
    /// Number of successful pops
    pub pop_count: AtomicUsize,
    /// Number of failed pushes (full)
    pub push_fail_count: AtomicUsize,
    /// Number of failed pops (empty)
    pub pop_fail_count: AtomicUsize,
}

impl QueueStats {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn record_push(&self) {
        self.push_count.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_push_fail(&self) {
        self.push_fail_count.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_pop(&self) {
        self.pop_count.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_pop_fail(&self) {
        self.pop_fail_count.fetch_add(1, Ordering::Relaxed);
    }
}

/// Check if the compilation target supports double-word CAS at compile time.
///
/// On `x86_64`, this requires `target_feature = "cmpxchg16b"` (or a target with
/// `target_has_atomic = "128"`). On 32-bit and 16-bit targets, it checks
/// `target_has_atomic = "64"` and `target_has_atomic = "32"` respectively.
/// For runtime detection on baseline `x86_64` binaries, use
/// `std::arch::is_x86_feature_detected!("cmpxchg16b")`.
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use std::thread;

    #[test]
    fn test_mpmc_basic() {
        let queue = Arc::new(MpmcQueue::<i32>::new());

        // Single thread operations
        queue.push(1).unwrap();
        queue.push(2).unwrap();
        queue.push(3).unwrap();

        assert_eq!(queue.pop().unwrap(), 1);
        assert_eq!(queue.pop().unwrap(), 2);
        assert_eq!(queue.pop().unwrap(), 3);
        assert!(matches!(queue.pop(), Err(QueueError::Empty)));
    }

    #[test]
    fn test_mpmc_multi_threaded() {
        let queue = Arc::new(MpmcQueue::<i32>::new());
        let mut handles = vec![];

        // Multiple producers
        for i in 0..4 {
            let q = Arc::clone(&queue);
            handles.push(thread::spawn(move || {
                for j in 0..100 {
                    q.push(i * 100 + j).unwrap();
                }
            }));
        }

        // Wait for producers
        for h in handles {
            h.join().unwrap();
        }

        // Verify all items were pushed
        let mut count = 0;
        while queue.pop().is_ok() {
            count += 1;
        }
        assert_eq!(count, 400);
    }

    #[test]
    fn test_mpsc_basic() {
        let queue = Arc::new(MpscQueue::<i32>::new());

        queue.push(1).unwrap();
        queue.push(2).unwrap();
        queue.push(3).unwrap();

        assert_eq!(queue.pop().unwrap(), 1);
        assert_eq!(queue.pop().unwrap(), 2);
        assert_eq!(queue.pop().unwrap(), 3);
    }

    #[test]
    fn test_mpsc_multi_producer() {
        let queue = Arc::new(MpscQueue::<i32>::new());
        let mut handles = vec![];

        // Multiple producers
        for i in 0..4 {
            let q = Arc::clone(&queue);
            handles.push(thread::spawn(move || {
                for j in 0..100 {
                    q.push(i * 100 + j).unwrap();
                }
            }));
        }

        // Wait for producers
        for h in handles {
            h.join().unwrap();
        }

        // Single consumer
        let mut count = 0;
        while queue.pop().is_ok() {
            count += 1;
        }
        assert_eq!(count, 400);
    }

    #[test]
    fn test_push_error_preserves_value_and_converts_to_queue_error() {
        let err = PushError::Full(String::from("payload"));
        assert_eq!(err.to_string(), "Queue is full");
        assert_eq!(err.into_inner(), "payload");

        let converted: QueueError = PushError::Full(42_usize).into();
        assert_eq!(converted, QueueError::Full);
    }

    #[test]
    fn test_has_dw_cas_matches_target_capabilities() {
        let expected = cfg!(any(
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
        assert_eq!(std::hint::black_box(HAS_DW_CAS), expected);

        #[cfg(all(
            target_arch = "x86_64",
            not(target_feature = "cmpxchg16b"),
            not(target_has_atomic = "128")
        ))]
        assert!(!std::hint::black_box(HAS_DW_CAS));

        #[cfg(all(target_arch = "x86_64", target_feature = "cmpxchg16b"))]
        assert!(std::hint::black_box(HAS_DW_CAS));
    }
}
