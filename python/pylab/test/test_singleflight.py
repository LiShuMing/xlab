import asyncio
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from singleflight import AsyncSingleFlight, ReentrantKeyError, SyncSingleFlight


def test_async_coalesces_concurrent_requests_and_clears_cache():
    async def scenario() -> None:
        sf = AsyncSingleFlight()
        calls = 0
        gate = asyncio.Event()

        async def compute() -> str:
            nonlocal calls
            calls += 1
            await gate.wait()
            return f"value-{calls}"

        tasks = [asyncio.create_task(sf.do("k1", compute)) for _ in range(8)]
        await asyncio.sleep(0.01)
        gate.set()
        results = await asyncio.gather(*tasks)

        assert calls == 1
        assert results == ["value-1"] * 8

        # No cache retained after completion.
        next_result = await sf.do("k1", compute)
        assert calls == 2
        assert next_result == "value-2"

    asyncio.run(scenario())


def test_async_propagates_exception_and_cleans_up():
    async def scenario() -> None:
        sf = AsyncSingleFlight()
        calls = 0
        gate = asyncio.Event()

        async def flaky() -> str:
            nonlocal calls
            calls += 1
            await gate.wait()
            if calls == 1:
                raise ValueError("boom")
            return "ok"

        tasks = [asyncio.create_task(sf.do("k1", flaky)) for _ in range(4)]
        await asyncio.sleep(0.01)
        gate.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)

        assert calls == 1
        assert all(isinstance(r, ValueError) and str(r) == "boom" for r in results)

        assert await sf.do("k1", flaky) == "ok"
        assert calls == 2

    asyncio.run(scenario())


def test_async_waiter_timeout_does_not_cancel_leader():
    async def scenario() -> None:
        sf = AsyncSingleFlight()
        gate = asyncio.Event()

        async def slow() -> str:
            await gate.wait()
            return "done"

        leader = asyncio.create_task(sf.do("k1", slow))
        await asyncio.sleep(0.01)

        with pytest.raises(asyncio.TimeoutError):
            await sf.do("k1", slow, timeout=0.01)

        gate.set()
        assert await leader == "done"

    asyncio.run(scenario())


def test_async_leader_cancellation_wakes_waiters_and_cleans_up():
    async def scenario() -> None:
        sf = AsyncSingleFlight()
        started = asyncio.Event()

        async def blocked() -> str:
            started.set()
            await asyncio.Future()
            return "unreachable"

        leader = asyncio.create_task(sf.do("k1", blocked))
        await started.wait()
        waiter = asyncio.create_task(sf.do("k1", blocked))
        await asyncio.sleep(0.01)

        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader
        with pytest.raises(asyncio.CancelledError):
            await waiter

        async def fast() -> str:
            return "recovered"

        assert await sf.do("k1", fast) == "recovered"

    asyncio.run(scenario())


def test_async_detects_direct_and_indirect_reentrancy():
    async def scenario() -> None:
        sf = AsyncSingleFlight()

        async def self_recursive() -> str:
            return await sf.do("self", self_recursive)

        with pytest.raises(ReentrantKeyError):
            await sf.do("self", self_recursive)

        async def key_b() -> str:
            return await sf.do("a", key_b)

        async def key_a() -> str:
            return await sf.do("b", key_b)

        with pytest.raises(ReentrantKeyError):
            await sf.do("a", key_a)

    asyncio.run(scenario())


def test_sync_coalesces_threads_and_detects_reentrancy():
    sf = SyncSingleFlight()
    calls = 0
    count_lock = threading.Lock()
    barrier = threading.Barrier(6)
    results: list[str] = []

    def compute() -> str:
        nonlocal calls
        with count_lock:
            calls += 1
            current = calls
        threading.Event().wait(0.03)
        return f"sync-{current}"

    def worker() -> None:
        barrier.wait()
        res = sf.do("k1", compute)
        with count_lock:
            results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls == 1
    assert results == ["sync-1"] * 6

    # Subsequent call executes again (no cache).
    assert sf.do("k1", compute) == "sync-2"
    assert calls == 2

    # Recursive call on the same thread fails fast.
    def recursive() -> str:
        return sf.do("rec", recursive)

    with pytest.raises(ReentrantKeyError):
        sf.do("rec", recursive)
