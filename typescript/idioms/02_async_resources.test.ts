import assert from "node:assert/strict";
import test from "node:test";
import {
  AbortedError,
  collectAsync,
  fromArrayAsync,
  mapAsync,
  takeAsync,
  withScope,
} from "./02_async_resources.ts";

test("AsyncIterable pipeline respects take limit and avoids over-pulling", async () => {
  let produced = 0;
  async function* counter(): AsyncIterable<number> {
    for (let i = 1; i <= 100; i += 1) {
      produced += 1;
      yield i;
    }
  }

  const pipeline = takeAsync(
    mapAsync(counter(), (n) => n * 10),
    3,
  );
  const out = await collectAsync(pipeline);
  assert.deepEqual(out, [10, 20, 30]);
  assert.equal(produced, 3);
});

test("AsyncIterable propagates AbortSignal deterministically", async () => {
  const controller = new AbortController();
  const seen: number[] = [];

  await assert.rejects(
    async () => {
      for await (const val of mapAsync(
        fromArrayAsync([1, 2, 3, 4]),
        (n) => {
          if (n === 2) controller.abort("stop-at-two");
          return n;
        },
        controller.signal,
      )) {
        seen.push(val);
      }
    },
    (err: unknown) => err instanceof AbortedError && err.reason === "stop-at-two",
  );
  assert.deepEqual(seen, [1, 2]);
});

test("withScope closes resources in LIFO order even when body throws", async () => {
  const events: string[] = [];

  await assert.rejects(
    withScope(async (scope) => {
      scope.use({
        close() {
          events.push("close:db");
        },
      });
      scope.use({
        close() {
          events.push("close:tx");
        },
      });
      events.push("body:fail");
      throw new Error("query failed");
    }),
    /query failed/,
  );

  assert.deepEqual(events, ["body:fail", "close:tx", "close:db"]);
});
