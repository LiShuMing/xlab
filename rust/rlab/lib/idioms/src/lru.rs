//! Second cross-language Rosetta exercise: O(1) TTL-aware LRU cache implemented
//! with a 100%-safe index-based intrusive doubly-linked list arena (zero `unsafe`,
//! zero `Rc<RefCell<_>>`) and an injectable monotonic clock.
//!
//! Matches `go/golab/idioms/lru/`, `typescript/idioms/04_rosetta_lru.ts`, and
//! `python/idioms/src/py_idioms/lru_cache.py`.

use std::collections::HashMap;
use std::hash::Hash;

/// Deterministic snapshot of cache counters.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct CacheStats {
    /// Successful non-expired reads.
    pub hits: u64,
    /// Lookups that missed or hit an expired entry.
    pub misses: u64,
    /// Live entries evicted due to capacity pressure.
    pub evictions: u64,
    /// Entries removed because their TTL elapsed.
    pub expirations: u64,
}

struct Node<K, V> {
    key: K,
    value: V,
    expires_at_ms: Option<u64>,
    prev: Option<usize>,
    next: Option<usize>,
}

/// Bounded O(1) LRU cache with optional per-entry TTL (in milliseconds) and injectable clock.
pub struct LruCache<K, V, C = fn() -> u64> {
    capacity: usize,
    now_ms: C,
    index: HashMap<K, usize>,
    slots: Vec<Option<Node<K, V>>>,
    free: Vec<usize>,
    head: Option<usize>, // MRU
    tail: Option<usize>, // LRU
    stats: CacheStats,
}

impl<K, V, C> LruCache<K, V, C>
where
    K: Eq + Hash + Clone,
    C: FnMut() -> u64,
{
    /// Constructs a new cache with positive `capacity` and monotonic clock `now_ms`.
    ///
    /// # Errors
    /// Returns an error message if `capacity == 0`.
    pub fn new(capacity: usize, now_ms: C) -> Result<Self, &'static str> {
        if capacity == 0 {
            return Err("capacity must be > 0");
        }
        Ok(Self {
            capacity,
            now_ms,
            index: HashMap::with_capacity(capacity),
            slots: Vec::with_capacity(capacity),
            free: Vec::new(),
            head: None,
            tail: None,
            stats: CacheStats::default(),
        })
    }

    /// Returns the number of entries currently stored.
    pub fn len(&self) -> usize {
        self.index.len()
    }

    /// Returns `true` when no entries are stored.
    pub fn is_empty(&self) -> bool {
        self.index.is_empty()
    }

    /// Returns a snapshot of operational counters.
    pub fn stats(&self) -> CacheStats {
        self.stats
    }

    /// Inserts or updates `key` with an optional positive TTL in milliseconds (`None` or `Some(0)`
    /// means no expiration).
    pub fn put(&mut self, key: K, value: V, ttl_ms: Option<u64>) {
        let now = (self.now_ms)();
        let expires_at_ms = ttl_ms.filter(|&d| d > 0).map(|d| now.saturating_add(d));

        if let Some(&idx) = self.index.get(&key) {
            if let Some(node) = self.slots[idx].as_mut() {
                node.value = value;
                node.expires_at_ms = expires_at_ms;
            }
            self.move_to_front(idx);
            return;
        }

        if self.index.len() >= self.capacity {
            self.purge_expired();
        }
        if self.index.len() >= self.capacity {
            if let Some(lru_idx) = self.tail {
                self.remove_slot(lru_idx);
                self.stats.evictions += 1;
            }
        }

        let idx = self.alloc_slot(Node {
            key: key.clone(),
            value,
            expires_at_ms,
            prev: None,
            next: None,
        });
        self.attach_front(idx);
        self.index.insert(key, idx);
    }

    /// Retrieves a reference to the value for `key` if present and unexpired, promoting it to MRU.
    pub fn get(&mut self, key: &K) -> Option<&V> {
        let idx = match self.index.get(key) {
            Some(&i) => i,
            None => {
                self.stats.misses += 1;
                return None;
            }
        };

        let now = (self.now_ms)();
        let expired = self.slots[idx]
            .as_ref()
            .and_then(|n| n.expires_at_ms)
            .is_some_and(|exp| now >= exp);
        if expired {
            self.remove_slot(idx);
            self.stats.expirations += 1;
            self.stats.misses += 1;
            return None;
        }

        self.move_to_front(idx);
        self.stats.hits += 1;
        self.slots[idx].as_ref().map(|n| &n.value)
    }

    /// Proactively removes all expired entries and returns the count removed.
    pub fn purge_expired(&mut self) -> usize {
        let now = (self.now_ms)();
        let mut cursor = self.tail;
        let mut removed = 0usize;
        while let Some(idx) = cursor {
            let (prev, expired) = match self.slots[idx].as_ref() {
                Some(n) => (n.prev, n.expires_at_ms.is_some_and(|exp| now >= exp)),
                None => (None, false),
            };
            if expired {
                self.remove_slot(idx);
                self.stats.expirations += 1;
                removed += 1;
            }
            cursor = prev;
        }
        removed
    }

    fn alloc_slot(&mut self, node: Node<K, V>) -> usize {
        if let Some(idx) = self.free.pop() {
            self.slots[idx] = Some(node);
            idx
        } else {
            let idx = self.slots.len();
            self.slots.push(Some(node));
            idx
        }
    }

    fn detach(&mut self, idx: usize) {
        let (prev, next) = match self.slots[idx].as_mut() {
            Some(node) => (node.prev.take(), node.next.take()),
            None => return,
        };
        if let Some(p) = prev {
            if let Some(p_node) = self.slots[p].as_mut() {
                p_node.next = next;
            }
        } else {
            self.head = next;
        }
        if let Some(n) = next {
            if let Some(n_node) = self.slots[n].as_mut() {
                n_node.prev = prev;
            }
        } else {
            self.tail = prev;
        }
    }

    fn attach_front(&mut self, idx: usize) {
        let old_head = self.head;
        if let Some(node) = self.slots[idx].as_mut() {
            node.prev = None;
            node.next = old_head;
        }
        if let Some(h) = old_head {
            if let Some(h_node) = self.slots[h].as_mut() {
                h_node.prev = Some(idx);
            }
        } else {
            self.tail = Some(idx);
        }
        self.head = Some(idx);
    }

    fn move_to_front(&mut self, idx: usize) {
        if self.head == Some(idx) {
            return;
        }
        self.detach(idx);
        self.attach_front(idx);
    }

    fn remove_slot(&mut self, idx: usize) {
        self.detach(idx);
        if let Some(node) = self.slots[idx].take() {
            self.index.remove(&node.key);
            self.free.push(idx);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;
    use std::rc::Rc;

    #[test]
    fn promotes_on_get_and_evicts_lru() {
        let clock = Rc::new(Cell::new(1_000u64));
        let c = Rc::clone(&clock);
        let mut cache = LruCache::new(2, move || c.get()).expect("valid capacity");

        cache.put("a", 1, None);
        cache.put("b", 2, None);
        assert_eq!(cache.get(&"a"), Some(&1));

        cache.put("c", 3, None);
        assert_eq!(cache.get(&"b"), None);
        assert_eq!(cache.get(&"a"), Some(&1));
        assert_eq!(cache.get(&"c"), Some(&3));
        assert_eq!(
            cache.stats(),
            CacheStats {
                hits: 3,
                misses: 1,
                evictions: 1,
                expirations: 0,
            }
        );
    }

    #[test]
    fn purges_expired_entries_before_evicting_live_entries() {
        let clock = Rc::new(Cell::new(5_000u64));
        let c = Rc::clone(&clock);
        let mut cache = LruCache::new(2, move || c.get()).expect("valid capacity");

        cache.put("short", "v1", Some(500));
        cache.put("long", "v2", Some(10_000));

        clock.set(5_500);
        cache.put("fresh", "v3", None);
        assert_eq!(cache.get(&"short"), None);
        assert_eq!(cache.get(&"long"), Some(&"v2"));
        assert_eq!(cache.get(&"fresh"), Some(&"v3"));
        assert_eq!(
            cache.stats(),
            CacheStats {
                hits: 2,
                misses: 1,
                evictions: 0,
                expirations: 1,
            }
        );
    }

    #[test]
    fn rejects_zero_capacity() {
        assert!(LruCache::<&str, i32, _>::new(0, || 0).is_err());
    }
}
