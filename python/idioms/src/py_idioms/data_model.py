"""Data model idioms: descriptors (`__set_name__`), `__slots__`, and frozen dataclasses."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


class BoundedInt:
    """Data descriptor enforcing inclusive integer bounds on attribute assignment."""

    def __init__(self, *, minimum: int, maximum: int) -> None:
        if minimum > maximum:
            raise ValueError(f"minimum ({minimum}) must be <= maximum ({maximum})")
        self.minimum = minimum
        self.maximum = maximum
        self.storage_name = ""

    def __set_name__(self, owner: type, name: str) -> None:
        self.storage_name = f"_{name}"

    def __get__(self, instance: object | None, owner: type) -> int | BoundedInt:
        if instance is None:
            return self
        return int(getattr(instance, self.storage_name))

    def __set__(self, instance: object, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{self.storage_name.lstrip('_')} must be int, got {type(value)}")
        if not (self.minimum <= value <= self.maximum):
            raise ValueError(
                f"{self.storage_name.lstrip('_')} must be in [{self.minimum}, {self.maximum}], "
                f"got {value}"
            )
        setattr(instance, self.storage_name, value)


class WorkerProfile:
    """Demonstrates descriptor validation combined with `__slots__`."""

    __slots__ = ("_concurrency", "_retries", "name")

    concurrency = BoundedInt(minimum=1, maximum=64)
    retries = BoundedInt(minimum=0, maximum=10)

    def __init__(self, name: str, *, concurrency: int = 4, retries: int = 2) -> None:
        self.name = name
        self.concurrency = concurrency
        self.retries = retries


@dataclass(frozen=True, slots=True)
class MetricSample:
    """Immutable, memory-compact value object using frozen + slots."""

    name: str
    value: float
    unit: str = "ms"


class RingBuffer(Generic[T]):
    """Fixed-capacity ring buffer implementing Python container dunder methods."""

    __slots__ = ("_capacity", "_data", "_head", "_size")

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError(f"capacity must be > 0, got {capacity}")
        self._capacity = capacity
        self._data: list[T | None] = [None] * capacity
        self._head = 0
        self._size = 0

    def push(self, item: T) -> None:
        tail = (self._head + self._size) % self._capacity
        self._data[tail] = item
        if self._size == self._capacity:
            self._head = (self._head + 1) % self._capacity
        else:
            self._size += 1

    def __len__(self) -> int:
        return self._size

    def __iter__(self) -> Iterator[T]:
        for offset in range(self._size):
            item = self._data[(self._head + offset) % self._capacity]
            assert item is not None
            yield item
