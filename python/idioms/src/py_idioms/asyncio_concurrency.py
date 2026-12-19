"""Structured concurrency with Python 3.11 `asyncio.TaskGroup` and `SingleFlight`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Generic, TypeVar

T = TypeVar("T")
U = TypeVar("U")


async def gather_structured(
    items: list[T],
    worker: Callable[[T], Awaitable[U]],
) -> list[U]:
    """Run `worker` over `items` inside an `asyncio.TaskGroup`, preserving order.

    If any task fails, `TaskGroup` cancels sibling tasks and raises an `ExceptionGroup`.
    """
    tasks: list[asyncio.Task[U]] = []
    async with asyncio.TaskGroup() as group:
        for item in items:
            tasks.append(group.create_task(worker(item)))
    return [task.result() for task in tasks]


class SingleFlight(Generic[T]):
    """Deduplicates concurrent async work for the same key without timers."""

    def __init__(self) -> None:
        self._inflight: dict[str, asyncio.Future[T]] = {}

    async def do(self, key: str, fn: Callable[[], Awaitable[T]]) -> T:
        existing = self._inflight.get(key)
        if existing is not None:
            return await asyncio.shield(existing)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[T] = loop.create_future()
        self._inflight[key] = future
        try:
            result = await fn()
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        else:
            if not future.done():
                future.set_result(result)
            return result
        finally:
            self._inflight.pop(key, None)
