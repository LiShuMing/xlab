// Package lru implements the second xlab cross-language Rosetta exercise:
// an O(1) TTL-aware LRU cache with an injectable clock (matching `typescript/`,
// `python/idioms/`, and `rust/rlab/lib/idioms/`).
package lru

import (
	"container/list"
	"errors"
	"time"
)

// Stats records deterministic cache behavior counters.
type Stats struct {
	Hits        uint64
	Misses      uint64
	Evictions   uint64
	Expirations uint64
}

type entry[K comparable, V any] struct {
	key       K
	value     V
	expiresAt time.Time
	hasTTL    bool
}

// Cache is a bounded LRU cache supporting optional per-entry TTLs.
// It is not safe for concurrent use without external synchronization.
type Cache[K comparable, V any] struct {
	cap   int
	now   func() time.Time
	order *list.List
	index map[K]*list.Element
	stats Stats
}

// New constructs a Cache with positive capacity and an optional clock (defaults to time.Now).
func New[K comparable, V any](capacity int, clock func() time.Time) (*Cache[K, V], error) {
	if capacity <= 0 {
		return nil, errors.New("capacity must be > 0")
	}
	if clock == nil {
		clock = time.Now
	}
	return &Cache[K, V]{
		cap:   capacity,
		now:   clock,
		order: list.New(),
		index: make(map[K]*list.Element, capacity),
	}, nil
}

// Put inserts or updates key with an optional positive TTL (0 means no expiration).
func (c *Cache[K, V]) Put(key K, value V, ttl time.Duration) error {
	if ttl < 0 {
		return errors.New("ttl must be >= 0")
	}
	now := c.now()
	hasTTL := ttl > 0
	var expiresAt time.Time
	if hasTTL {
		expiresAt = now.Add(ttl)
	}

	if elem, ok := c.index[key]; ok {
		e := elem.Value.(*entry[K, V])
		e.value = value
		e.hasTTL = hasTTL
		e.expiresAt = expiresAt
		c.order.MoveToFront(elem)
		return nil
	}

	if len(c.index) >= c.cap {
		c.PurgeExpired()
	}
	if len(c.index) >= c.cap {
		oldest := c.order.Back()
		if oldest != nil {
			e := oldest.Value.(*entry[K, V])
			c.order.Remove(oldest)
			delete(c.index, e.key)
			c.stats.Evictions++
		}
	}

	e := &entry[K, V]{key: key, value: value, expiresAt: expiresAt, hasTTL: hasTTL}
	c.index[key] = c.order.PushFront(e)
	return nil
}

// Get retrieves key if present and unexpired, promoting it to most-recently-used.
func (c *Cache[K, V]) Get(key K) (V, bool) {
	var zero V
	elem, ok := c.index[key]
	if !ok {
		c.stats.Misses++
		return zero, false
	}
	e := elem.Value.(*entry[K, V])
	if e.hasTTL && !c.now().Before(e.expiresAt) {
		c.order.Remove(elem)
		delete(c.index, key)
		c.stats.Expirations++
		c.stats.Misses++
		return zero, false
	}
	c.order.MoveToFront(elem)
	c.stats.Hits++
	return e.value, true
}

// PurgeExpired proactively removes all expired entries and returns how many were removed.
func (c *Cache[K, V]) PurgeExpired() int {
	now := c.now()
	removed := 0
	for elem := c.order.Back(); elem != nil; {
		prev := elem.Prev()
		e := elem.Value.(*entry[K, V])
		if e.hasTTL && !now.Before(e.expiresAt) {
			c.order.Remove(elem)
			delete(c.index, e.key)
			c.stats.Expirations++
			removed++
		}
		elem = prev
	}
	return removed
}

// Len returns the number of entries currently stored (including lazily expired entries).
func (c *Cache[K, V]) Len() int {
	return len(c.index)
}

// Stats returns a snapshot of cache counters.
func (c *Cache[K, V]) Stats() Stats {
	return c.stats
}
