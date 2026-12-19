// Idiom 04: Second cross-language Rosetta exercise — O(1) TTL-aware LRU cache
// using JavaScript/TypeScript Map insertion-order semantics and an injectable clock
// (matching `go/golab/idioms/lru/`, `python/idioms/`, and `rust/rlab/lib/idioms/`).

export interface CacheStats {
  readonly hits: number;
  readonly misses: number;
  readonly evictions: number;
  readonly expirations: number;
}

interface CacheEntry<V> {
  readonly value: V;
  readonly expiresAtMs: number | null;
}

export class LruCache<K, V> {
  readonly #capacity: number;
  readonly #nowMs: () => number;
  readonly #entries = new Map<K, CacheEntry<V>>();
  #hits = 0;
  #misses = 0;
  #evictions = 0;
  #expirations = 0;

  constructor(capacity: number, nowMs: () => number = () => Date.now()) {
    if (!Number.isInteger(capacity) || capacity <= 0) {
      throw new RangeError(`capacity must be a positive integer, got ${capacity}`);
    }
    this.#capacity = capacity;
    this.#nowMs = nowMs;
  }

  get size(): number {
    return this.#entries.size;
  }

  stats(): CacheStats {
    return {
      hits: this.#hits,
      misses: this.#misses,
      evictions: this.#evictions,
      expirations: this.#expirations,
    };
  }

  put(key: K, value: V, ttlMs?: number): void {
    if (ttlMs !== undefined && (!Number.isFinite(ttlMs) || ttlMs < 0)) {
      throw new RangeError(`ttlMs must be a finite number >= 0, got ${ttlMs}`);
    }
    const expiresAtMs = ttlMs !== undefined && ttlMs > 0 ? this.#nowMs() + ttlMs : null;

    if (this.#entries.has(key)) {
      this.#entries.delete(key);
      this.#entries.set(key, { value, expiresAtMs });
      return;
    }

    if (this.#entries.size >= this.#capacity) {
      this.purgeExpired();
    }
    if (this.#entries.size >= this.#capacity) {
      const oldestKey = this.#entries.keys().next().value;
      if (oldestKey !== undefined) {
        this.#entries.delete(oldestKey);
        this.#evictions += 1;
      }
    }
    this.#entries.set(key, { value, expiresAtMs });
  }

  get(key: K): V | undefined {
    const entry = this.#entries.get(key);
    if (entry === undefined) {
      this.#misses += 1;
      return undefined;
    }
    if (entry.expiresAtMs !== null && this.#nowMs() >= entry.expiresAtMs) {
      this.#entries.delete(key);
      this.#expirations += 1;
      this.#misses += 1;
      return undefined;
    }
    // Delete + re-insert promotes the key to the MRU tail in O(1).
    this.#entries.delete(key);
    this.#entries.set(key, entry);
    this.#hits += 1;
    return entry.value;
  }

  purgeExpired(): number {
    const now = this.#nowMs();
    let removed = 0;
    for (const [key, entry] of this.#entries) {
      if (entry.expiresAtMs !== null && now >= entry.expiresAtMs) {
        this.#entries.delete(key);
        this.#expirations += 1;
        removed += 1;
      }
    }
    return removed;
  }
}
