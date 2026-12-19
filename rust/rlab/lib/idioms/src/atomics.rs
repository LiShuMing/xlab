//! Atomic memory-ordering (`Acquire`/`Release`) publish-subscribe primitives.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::OnceLock;

/// Safe publish-once slot pairing `OnceLock<T>` with an `Acquire`/`Release` readiness flag
/// and monotonic publication sequence counter.
pub struct PublishedValue<T> {
    ready: AtomicBool,
    seq: AtomicU64,
    value: OnceLock<T>,
}

impl<T> PublishedValue<T> {
    /// Creates an empty unpublished slot.
    pub const fn new() -> Self {
        Self {
            ready: AtomicBool::new(false),
            seq: AtomicU64::new(0),
            value: OnceLock::new(),
        }
    }

    /// Publishes `val` once using `Ordering::Release` so any reader observing `ready == true`
    /// with `Ordering::Acquire` sees the initialized payload.
    ///
    /// Returns `Err(val)` if a value was already published.
    pub fn publish(&self, val: T) -> Result<u64, T> {
        self.value.set(val)?;
        let next_seq = self.seq.fetch_add(1, Ordering::AcqRel) + 1;
        self.ready.store(true, Ordering::Release);
        Ok(next_seq)
    }

    /// Attempts a lock-free `Acquire` read of the published value.
    pub fn try_get(&self) -> Option<&T> {
        if self.ready.load(Ordering::Acquire) {
            self.value.get()
        } else {
            None
        }
    }

    /// Returns the number of successful publications observed (`0` or `1`).
    pub fn sequence(&self) -> u64 {
        self.seq.load(Ordering::Acquire)
    }
}

impl<T> Default for PublishedValue<T> {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use std::thread;

    #[test]
    fn acquire_release_handoff_across_threads() {
        let slot = Arc::new(PublishedValue::<String>::new());
        assert_eq!(slot.try_get(), None);

        let writer_slot = Arc::clone(&slot);
        let handle = thread::spawn(move || writer_slot.publish("snapshot-v1".to_string()));

        let publish_res = handle.join().expect("writer thread panicked");
        assert_eq!(publish_res, Ok(1));
        assert_eq!(slot.try_get().map(String::as_str), Some("snapshot-v1"));
        assert_eq!(slot.sequence(), 1);
        assert_eq!(
            slot.publish("duplicate".to_string()),
            Err("duplicate".to_string())
        );
    }
}
