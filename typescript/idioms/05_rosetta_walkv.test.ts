import assert from "node:assert/strict";
import test from "node:test";
import { WalKvStore } from "./05_rosetta_walkv.ts";

test("Rosetta WAL-KV: golden wire format and MVCC replay", () => {
  const store = new WalKvStore();
  assert.deepEqual(store.put("user:1", "alice"), { ok: true, value: 1 });
  assert.deepEqual(store.put("user:2", "bob"), { ok: true, value: 2 });
  assert.deepEqual(store.put("user:1", "alice-v2"), { ok: true, value: 3 });
  assert.deepEqual(store.delete("user:2"), { ok: true, value: 4 });

  const expected = [
    "PUT 1 user:1 alice #73e7c4c1",
    "PUT 2 user:2 bob #768d7ee8",
    "PUT 3 user:1 alice-v2 #1bf9e24e",
    "DEL 4 user:2 #c38a8355",
  ].join("\n") + "\n";
  assert.equal(store.encodeWal(), expected);

  const replayed = WalKvStore.replay(expected);
  assert.equal(replayed.ok, true);
  if (replayed.ok) {
    assert.equal(replayed.value.getAt("user:1", 1), "alice");
    assert.equal(replayed.value.getAt("user:2", 2), "bob");
    assert.equal(replayed.value.get("user:2"), undefined);
    assert.equal(replayed.value.get("user:1"), "alice-v2");
  }
});

test("Rosetta WAL-KV: prefix scan and compaction preserve live state", () => {
  const store = new WalKvStore();
  store.put("cfg:timeout", "30s");
  store.put("user:2", "bob");
  store.put("user:1", "alice");
  store.put("user:1", "alice-v2");
  store.delete("user:2");
  store.put("user:3", "carol");

  assert.deepEqual(store.scanPrefix("user:"), [
    ["user:1", "alice-v2"],
    ["user:3", "carol"],
  ]);
  assert.deepEqual(store.compact(), { beforeRecords: 6, afterRecords: 3 });

  const replayed = WalKvStore.replay(store.encodeWal());
  assert.equal(replayed.ok, true);
  if (replayed.ok) {
    assert.equal(replayed.value.get("user:1"), "alice-v2");
    assert.equal(replayed.value.get("user:2"), undefined);
    assert.equal(replayed.value.get("cfg:timeout"), "30s");
  }
});

test("Rosetta WAL-KV: replay rejects tampered checksum and bad sequence", () => {
  const tampered = WalKvStore.replay("PUT 1 user:1 mallory #73e7c4c1\n");
  assert.equal(tampered.ok, false);
  if (!tampered.ok) {
    assert.equal(tampered.error.line, 1);
    assert.equal(tampered.error.kind, "checksum_mismatch");
  }

  const reordered = WalKvStore.replay(
    "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n",
  );
  assert.equal(reordered.ok, false);
  if (!reordered.ok) {
    assert.equal(reordered.error.line, 2);
    assert.equal(reordered.error.kind, "non_monotonic_seq");
  }
});
