"""In-process request coalescing (singleflight) implementations.

Provides both ``AsyncSingleFlight`` (for ``asyncio``) and ``SyncSingleFlight``
(for multi-threaded code):
- Concurrent requests for the same key share a single execution and its result/exception.
- No cache is retained after completion.
- Individual waiter cancellation or timeout does not cancel the shared work.
- Reentrant / cyclic requests for an active key on the same call chain fail fast
  instead of deadlocking.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
import threading
from typing import Any, TypeVar

T = TypeVar("T")

_ACTIVE_ASYNC_KEYS: ContextVar[frozenset[Any]] = ContextVar(
    "singleflight_active_keys",
    default=frozenset(),
)


class ReentrantKeyError(RuntimeError):
    """Raised when a task or thread recursively requests an already-active key."""


class AsyncSingleFlight:
    """Asyncio in-process request coalescer."""

    def __init__(self) -> None:
        self._inflight: dict[Any, asyncio.Future[Any]] = {}
        self._lock = asyncio.Lock()

    async def do(
        self,
        key: Any,
        fn: Callable[[], Awaitable[T]],
        timeout: float | None = None,
    ) -> T:
        """Execute ``fn`` once for concurrent callers sharing ``key``."""
        active = _ACTIVE_ASYNC_KEYS.get()
        if key in active:
            raise ReentrantKeyError(
                f"Recursive or cyclic request detected for key: {key!r}"
            )

        async with self._lock:
            fut = self._inflight.get(key)
            is_leader = fut is None
            if is_leader:
                fut = asyncio.get_running_loop().create_future()
                self._inflight[key] = fut

        if not is_leader:
            # shield isolates waiter cancellation/timeout from the shared future.
            wait_coro = asyncio.shield(fut)
            if timeout is not None:
                return await asyncio.wait_for(wait_coro, timeout=timeout)
            return await wait_coro

        token = _ACTIVE_ASYNC_KEYS.set(active | {key})
        try:
            result = await fn()
            if not fut.done():
                fut.set_result(result)
            return result
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            _ACTIVE_ASYNC_KEYS.reset(token)
            async with self._lock:
                # Delete only if this future is still the registered entry.
                if self._inflight.get(key) is fut:
                    del self._inflight[key]


@dataclass
class _SyncCall:
    cond: threading.Condition = field(default_factory=threading.Condition)
    done: bool = False
    value: Any = None
    exc: BaseException | None = None


class SyncSingleFlight:
    """Thread-safe synchronous in-process request coalescer."""

    def __init__(self) -> None:
        self._inflight: dict[Any, _SyncCall] = {}
        self._lock = threading.Lock()
        self._local = threading.local()

    def _active_keys(self) -> set[Any]:
        active = getattr(self._local, "active_keys", None)
        if active is None:
            active = set()
            self._local.active_keys = active
        return active

    def do(
        self,
        key: Any,
        fn: Callable[[], T],
        timeout: float | None = None,
    ) -> T:
        """Execute ``fn`` once for concurrent threads sharing ``key``."""
        active = self._active_keys()
        if key in active:
            raise ReentrantKeyError(
                f"Recursive request detected for key: {key!r}"
            )

        with self._lock:
            call = self._inflight.get(key)
            is_leader = call is None
            if is_leader:
                call = _SyncCall()
                self._inflight[key] = call

        if not is_leader:
            with call.cond:
                if not call.done:
                    finished = call.cond.wait_for(
                        lambda: call.done,
                        timeout=timeout,
                    )
                    if not finished:
                        raise TimeoutError(
                            f"Timed out waiting for singleflight key: {key!r}"
                        )
                if call.exc is not None:
                    raise call.exc
                return call.value

        active.add(key)
        try:
            result = fn()
            with call.cond:
                call.value = result
                call.done = True
                call.cond.notify_all()
            return result
        except BaseException as exc:
            with call.cond:
                call.exc = exc
                call.done = True
                call.cond.notify_all()
            raise
        finally:
            active.discard(key)
            with self._lock:
                if self._inflight.get(key) is call:
                    del self._inflight[key]
