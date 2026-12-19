package xlab.idioms;

import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.SequencedMap;
import java.util.function.LongSupplier;

/**
 * Cross-language Rosetta #2: O(1) TTL-aware LRU cache using Java 21 {@link SequencedMap}
 * ({@link LinkedHashMap}) and an injectable monotonic millisecond clock
 * (matching {@code go/golab/}, {@code typescript/}, {@code python/idioms/}, and {@code rust/rlab/}).
 *
 * <p>Not thread-safe; synchronize externally when shared across threads.
 *
 * @param <K> cache key type
 * @param <V> cache value type
 */
public final class LruCache<K, V> {

    /** Immutable snapshot of cache operational counters. */
    public record CacheStats(long hits, long misses, long evictions, long expirations) {
    }

    private record Entry<V>(V value, long expiresAtMs, boolean hasTtl) {
    }

    private final int capacity;
    private final LongSupplier clockMs;
    private final SequencedMap<K, Entry<V>> entries;
    private long hits;
    private long misses;
    private long evictions;
    private long expirations;

    /**
     * Creates a bounded LRU cache.
     *
     * @param capacity maximum number of entries; must be positive
     * @param clockMs monotonic millisecond clock supplier (defaults to {@code System::currentTimeMillis})
     */
    public LruCache(int capacity, LongSupplier clockMs) {
        if (capacity <= 0) {
            throw new IllegalArgumentException("capacity must be > 0, got " + capacity);
        }
        this.capacity = capacity;
        this.clockMs = clockMs == null ? System::currentTimeMillis : clockMs;
        this.entries = new LinkedHashMap<>(capacity, 0.75f, false);
    }

    /** Returns the number of entries currently stored (including lazily expired entries). */
    public int size() {
        return entries.size();
    }

    /** Returns a snapshot of operational counters. */
    public CacheStats stats() {
        return new CacheStats(hits, misses, evictions, expirations);
    }

    /**
     * Inserts or updates {@code key} with an optional positive TTL in milliseconds
     * ({@code 0L} means no expiration).
     */
    public void put(K key, V value, long ttlMs) {
        Objects.requireNonNull(key, "key must not be null");
        Objects.requireNonNull(value, "value must not be null");
        if (ttlMs < 0L) {
            throw new IllegalArgumentException("ttlMs must be >= 0, got " + ttlMs);
        }
        boolean hasTtl = ttlMs > 0L;
        long expiresAt = hasTtl ? clockMs.getAsLong() + ttlMs : 0L;
        Entry<V> updated = new Entry<>(value, expiresAt, hasTtl);

        if (entries.containsKey(key)) {
            entries.putLast(key, updated);
            return;
        }
        if (entries.size() >= capacity) {
            purgeExpired();
        }
        if (entries.size() >= capacity) {
            entries.pollFirstEntry();
            evictions++;
        }
        entries.putLast(key, updated);
    }

    /**
     * Retrieves {@code key} if present and unexpired, promoting it to most-recently-used.
     */
    public Optional<V> get(K key) {
        Objects.requireNonNull(key, "key must not be null");
        Entry<V> entry = entries.get(key);
        if (entry == null) {
            misses++;
            return Optional.empty();
        }
        if (entry.hasTtl() && clockMs.getAsLong() >= entry.expiresAtMs()) {
            entries.remove(key);
            expirations++;
            misses++;
            return Optional.empty();
        }
        // Java 21 SequencedMap.putLast promotes key to MRU tail in O(1).
        entries.putLast(key, entry);
        hits++;
        return Optional.of(entry.value());
    }

    /** Proactively removes all expired entries and returns how many were removed. */
    public int purgeExpired() {
        long now = clockMs.getAsLong();
        int removed = 0;
        Iterator<Map.Entry<K, Entry<V>>> it = entries.entrySet().iterator();
        while (it.hasNext()) {
            Entry<V> e = it.next().getValue();
            if (e.hasTtl() && now >= e.expiresAtMs()) {
                it.remove();
                expirations++;
                removed++;
            }
        }
        return removed;
    }
}
