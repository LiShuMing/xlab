"""Deterministic offline unit tests for `python/idioms`."""

from __future__ import annotations

import asyncio
import unittest

from py_idioms.asyncio_concurrency import SingleFlight, gather_structured
from py_idioms.data_model import MetricSample, RingBuffer, WorkerProfile
from py_idioms.iterators_context import chunked, run_with_dynamic_resources, sliding_window
from py_idioms.lru_cache import CacheStats, LruCache
from py_idioms.runtime_perf import (
    DictPoint,
    SlotsPoint,
    instance_footprint_bytes,
    pack_record,
    parse_record_zero_copy,
)
from py_idioms.typing_protocols import (
    Add,
    Let,
    Lit,
    MemoryStore,
    Mul,
    UnboundVarError,
    Var,
    counted,
    eval_expr,
    fold_expr,
    format_expr,
    get_or_compute,
)
from py_idioms.wal_kv import CompactReport, WalError, WalKvStore


class DataModelTests(unittest.TestCase):
    def test_descriptor_bounds_and_slots(self) -> None:
        profile = WorkerProfile("bench", concurrency=8, retries=3)
        self.assertEqual((profile.concurrency, profile.retries), (8, 3))
        self.assertFalse(hasattr(profile, "__dict__"))

        with self.assertRaises(ValueError):
            profile.concurrency = 0
        with self.assertRaises(TypeError):
            profile.retries = True  # type: ignore[assignment]

    def test_frozen_slots_and_ring_buffer(self) -> None:
        sample = MetricSample("p99", 1.25)
        self.assertEqual(sample.unit, "ms")
        with self.assertRaises(AttributeError):
            sample.value = 2.0  # type: ignore[misc]

        ring: RingBuffer[int] = RingBuffer(3)
        for v in (10, 20, 30, 40):
            ring.push(v)
        self.assertEqual(len(ring), 3)
        self.assertEqual(list(ring), [20, 30, 40])


class TypingAndRosettaExprTests(unittest.TestCase):
    def test_protocol_and_paramspec_decorator(self) -> None:
        store = MemoryStore()

        @counted
        def build() -> str:
            return "computed"

        self.assertEqual(get_or_compute(store, "k1", build), "computed")
        self.assertEqual(get_or_compute(store, "k1", build), "computed")
        self.assertEqual(build.call_count(), 1)  # type: ignore[attr-defined]

    def test_rosetta_expr_fold_and_eval(self) -> None:
        program = Let("x", Add(Lit(2), Lit(3)), Mul(Var("x"), Add(Lit(4), Lit(5))))
        folded = fold_expr(program)

        self.assertEqual(format_expr(folded), "let x = 5 in (x * 9)")
        self.assertEqual(eval_expr(program), 45)
        self.assertEqual(eval_expr(folded), 45)

    def test_rosetta_expr_preserves_unbound_error(self) -> None:
        program = Mul(Lit(0), Var("missing"))
        folded = fold_expr(program)
        for node in (program, folded):
            with self.assertRaises(UnboundVarError) as ctx:
                eval_expr(node, {"other": 1})
            self.assertEqual(ctx.exception.var_name, "missing")

    def test_rosetta_expr_shadowing_does_not_mutate_env(self) -> None:
        env = {"x": 10}
        program = Add(Let("x", Lit(2), Mul(Var("x"), Lit(3))), Var("x"))
        self.assertEqual(eval_expr(fold_expr(program), env), 16)
        self.assertEqual(env["x"], 10)


class IteratorsAndContextTests(unittest.TestCase):
    def test_chunked_and_sliding_window(self) -> None:
        self.assertEqual(list(chunked(range(5), 2)), [(0, 1), (2, 3), (4,)])
        self.assertEqual(list(sliding_window([1, 2, 3, 4], 3)), [(1, 2, 3), (2, 3, 4)])

    def test_exit_stack_lifo_cleanup_on_error(self) -> None:
        log: list[str] = []

        def failing(_: list[str]) -> None:
            log.append("body")
            raise RuntimeError("boom")

        with self.assertRaisesRegex(RuntimeError, "boom"):
            run_with_dynamic_resources(["db", "tx", "lock"], log, failing)

        self.assertEqual(
            log,
            ["enter:db", "enter:tx", "enter:lock", "body", "exit:lock", "exit:tx", "exit:db"],
        )


class AsyncConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_task_group_preserves_order_and_cancels_siblings(self) -> None:
        async def double(x: int) -> int:
            return x * 2

        self.assertEqual(await gather_structured([1, 2, 3], double), [2, 4, 6])

        started = asyncio.Event()
        sibling_canceled = False

        async def flaky(x: int) -> int:
            nonlocal sibling_canceled
            if x == 1:
                started.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    sibling_canceled = True
                    raise
            await started.wait()
            raise ValueError("bad item")

        with self.assertRaises(ExceptionGroup):
            await gather_structured([1, 2], flaky)
        self.assertTrue(sibling_canceled)

    async def test_single_flight_deduplicates_concurrent_callers(self) -> None:
        sf: SingleFlight[str] = SingleFlight()
        gate = asyncio.Event()
        calls = 0

        async def loader() -> str:
            nonlocal calls
            calls += 1
            await gate.wait()
            return "shared-value"

        t1 = asyncio.create_task(sf.do("k", loader))
        t2 = asyncio.create_task(sf.do("k", loader))
        await asyncio.sleep(0)  # yield one event-loop tick so both callers register
        gate.set()
        self.assertEqual(await asyncio.gather(t1, t2), ["shared-value", "shared-value"])
        self.assertEqual(calls, 1)


class RuntimePerfTests(unittest.TestCase):
    def test_zero_copy_memoryview_reflects_underlying_mutation(self) -> None:
        buf = pack_record(1, b"hello", 0xCAFE)
        version, checksum, payload = parse_record_zero_copy(buf)
        self.assertEqual((version, checksum, payload.tobytes()), (1, 0xCAFE, b"hello"))

        # Mutating payload through memoryview updates the backing bytearray in-place.
        payload[0] = ord("H")
        self.assertEqual(bytes(buf[16:]), b"Hello")

    def test_slots_reduces_instance_footprint(self) -> None:
        dict_size = instance_footprint_bytes(DictPoint(1.0, 2.0, 3.0))
        slots_size = instance_footprint_bytes(SlotsPoint(1.0, 2.0, 3.0))
        self.assertLess(slots_size, dict_size)


class RosettaLruCacheTests(unittest.TestCase):
    def test_promotes_on_get_and_evicts_lru(self) -> None:
        now = 1000.0
        cache: LruCache[str, int] = LruCache(2, clock=lambda: now)
        cache.put("a", 1)
        cache.put("b", 2)
        self.assertEqual(cache.get("a"), 1)

        cache.put("c", 3)
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.get("a"), 1)
        self.assertEqual(cache.get("c"), 3)
        self.assertEqual(cache.stats(), CacheStats(hits=3, misses=1, evictions=1, expirations=0))

    def test_purges_expired_entries_before_evicting_live_entries(self) -> None:
        now = 5000.0
        cache: LruCache[str, str] = LruCache(2, clock=lambda: now)
        cache.put("short", "v1", ttl=5.0)
        cache.put("long", "v2", ttl=60.0)

        now += 5.0
        cache.put("fresh", "v3")
        self.assertIsNone(cache.get("short"))
        self.assertEqual(cache.get("long"), "v2")
        self.assertEqual(cache.get("fresh"), "v3")
        self.assertEqual(cache.stats(), CacheStats(hits=2, misses=1, evictions=0, expirations=1))

    def test_rejects_invalid_capacity_and_negative_ttl(self) -> None:
        with self.assertRaises(ValueError):
            LruCache(0)
        cache: LruCache[str, int] = LruCache(1, clock=lambda: 0.0)
        with self.assertRaises(ValueError):
            cache.put("k", 1, ttl=-1.0)


class RosettaWalKvTests(unittest.TestCase):
    def test_golden_wire_format_and_mvcc_replay(self) -> None:
        store = WalKvStore()
        self.assertEqual(store.put("user:1", "alice"), 1)
        self.assertEqual(store.put("user:2", "bob"), 2)
        self.assertEqual(store.put("user:1", "alice-v2"), 3)
        self.assertEqual(store.delete("user:2"), 4)

        expected = (
            "PUT 1 user:1 alice #73e7c4c1\n"
            "PUT 2 user:2 bob #768d7ee8\n"
            "PUT 3 user:1 alice-v2 #1bf9e24e\n"
            "DEL 4 user:2 #c38a8355\n"
        )
        self.assertEqual(store.encode_wal(), expected)

        replayed = WalKvStore.replay(expected)
        self.assertEqual(replayed.get_at("user:1", 1), "alice")
        self.assertEqual(replayed.get_at("user:2", 2), "bob")
        self.assertIsNone(replayed.get("user:2"))
        self.assertEqual(replayed.get("user:1"), "alice-v2")

    def test_prefix_scan_and_compaction_preserve_live_state(self) -> None:
        store = WalKvStore()
        store.put("cfg:timeout", "30s")
        store.put("user:2", "bob")
        store.put("user:1", "alice")
        store.put("user:1", "alice-v2")
        store.delete("user:2")
        store.put("user:3", "carol")

        self.assertEqual(store.scan_prefix("user:"), [("user:1", "alice-v2"), ("user:3", "carol")])
        self.assertEqual(store.compact(), CompactReport(before_records=6, after_records=3))

        replayed = WalKvStore.replay(store.encode_wal())
        self.assertEqual(replayed.get("user:1"), "alice-v2")
        self.assertIsNone(replayed.get("user:2"))
        self.assertEqual(replayed.get("cfg:timeout"), "30s")

    def test_replay_rejects_corrupted_checksum_and_bad_seq(self) -> None:
        with self.assertRaises(WalError) as ctx:
            WalKvStore.replay("PUT 1 user:1 mallory #73e7c4c1\n")
        self.assertEqual((ctx.exception.line, ctx.exception.kind), (1, "checksum_mismatch"))

        reordered = "PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n"
        with self.assertRaises(WalError) as ctx2:
            WalKvStore.replay(reordered)
        self.assertEqual((ctx2.exception.line, ctx2.exception.kind), (2, "non_monotonic_seq"))


if __name__ == "__main__":
    unittest.main()
