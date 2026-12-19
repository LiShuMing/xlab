import assert from "node:assert/strict";
import test from "node:test";
import { resolveRunSpec } from "./03_boundary_validation.ts";

test("resolveRunSpec applies explicit defaults at boundary", () => {
  const res = resolveRunSpec({ name: "  cache-sweep  " });
  assert.deepEqual(res, {
    ok: true,
    value: {
      name: "cache-sweep",
      mode: "offline",
      workers: 4,
      seed: 42,
      tags: [],
    },
  });
});

test("resolveRunSpec normalizes valid custom fields and deduplicates tags", () => {
  const res = resolveRunSpec({
    name: "hash-bench",
    mode: "live",
    workers: 8,
    seed: 0,
    tags: ["cpu", "l1", "cpu"],
  });
  assert.deepEqual(res, {
    ok: true,
    value: {
      name: "hash-bench",
      mode: "live",
      workers: 8,
      seed: 0,
      tags: ["cpu", "l1"],
    },
  });
});

test("resolveRunSpec collects all structured errors instead of falling back silently", () => {
  const res = resolveRunSpec({
    name: "",
    mode: "turbo",
    workers: 0,
    seed: -5,
    tags: ["ok", ""],
  });
  assert.equal(res.ok, false);
  if (!res.ok) {
    assert.deepEqual(
      res.issues.map((i) => i.field),
      ["name", "mode", "workers", "seed", "tags"],
    );
  }
});

test("resolveRunSpec rejects non-object inputs", () => {
  const res = resolveRunSpec(["not", "an", "object"]);
  assert.equal(res.ok, false);
  if (!res.ok) {
    assert.equal(res.issues[0]?.field, "$");
  }
});
