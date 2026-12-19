"""Iterator/generator pipelines and dynamic resource management (`ExitStack`)."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from typing import TypeVar

T = TypeVar("T")


def chunked(iterable: Iterable[T], size: int) -> Iterator[tuple[T, ...]]:
    """Lazily group `iterable` into tuples of at most `size` elements."""
    if size <= 0:
        raise ValueError(f"size must be > 0, got {size}")
    it = iter(iterable)
    while True:
        batch: list[T] = []
        for _ in range(size):
            try:
                batch.append(next(it))
            except StopIteration:
                break
        if not batch:
            return
        yield tuple(batch)


def sliding_window(iterable: Iterable[T], width: int) -> Iterator[tuple[T, ...]]:
    """Lazily yield consecutive sliding windows of length `width`."""
    if width <= 0:
        raise ValueError(f"width must be > 0, got {width}")
    window: deque[T] = deque(maxlen=width)
    for item in iterable:
        window.append(item)
        if len(window) == width:
            yield tuple(window)


@contextmanager
def managed_step(label: str, log: list[str]) -> Iterator[str]:
    """Deterministic context manager recording acquire/release order."""
    log.append(f"enter:{label}")
    try:
        yield label
    finally:
        log.append(f"exit:{label}")


def run_with_dynamic_resources(
    labels: Iterable[str],
    log: list[str],
    action: Callable[[list[str]], T],
) -> T:
    """Acquire an arbitrary number of context managers via `ExitStack` (LIFO cleanup)."""
    with ExitStack() as stack:
        acquired = [stack.enter_context(managed_step(label, log)) for label in labels]
        return action(acquired)
