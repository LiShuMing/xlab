import assert from "node:assert/strict";
import test from "node:test";
import { LruCache } from "./04_rosetta_lru.ts";

test("Rosetta LRU: promotes on get and evicts least-recently-used key", () => {
  let now = 1_000;
  const cache = new LruCache<string, number>(2, () => now);
  cache.put("a", 1);
  cache.put("b", 2);
  assert.equal(cache.get("a"), 1);

  cache.put("c", 3);
  assert.equal(cache.get("b"), undefined);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.get("c"), 3);
  assert.deepEqual(cache.stats(), { hits: 3, misses: 1, evictions: 1, expirations: 0 });
});

test("Rosetta LRU: purges expired entries before evicting live entries", () => {
  let now = 5_000;
  const cache = new LruCache<string, string>(2, () => now);
  cache.put("short", "v1", 500);
  cache.put("long", "v2", 10_000);

  now += 500;
  cache.put("fresh", "v3");
  assert.equal(cache.get("short"), undefined);
  assert.equal(cache.get("long"), "v2");
  assert.equal(cache.get("fresh"), "v3");
  assert.deepEqual(cache.stats(), { hits: 2, misses: 1, evictions: 0, expirations: 1 });
});

test("Rosetta LRU: rejects invalid capacity and negative TTL", () => {
  assert.throws(() => new LruCache(0), RangeError);
  const cache = new LruCache<string, number>(1, () => 0);
  assert.throws(() => cache.put("k", 1, -10), RangeError);
});
