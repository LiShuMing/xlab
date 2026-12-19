"""Second cross-language Rosetta exercise: O(1) TTL-aware LRU cache with injectable clock.

Matches `go/golab/idioms/lru/`, `typescript/idioms/04_rosetta_lru.ts`, and
`rust/rlab/lib/idioms/src/lru.rs`.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


@dataclass(frozen=True, slots=True)
class CacheStats:
    """Immutable snapshot of cache operational counters."""

    hits: int
    misses: int
    evictions: int
    expirations: int


@dataclass(slots=True)
class _Entry(Generic[V]):
    value: V
    expires_at: float | None


class LruCache(Generic[K, V]):
    """Bounded O(1) LRU cache with optional per-entry TTL and deterministic clock."""

    __slots__ = (
        "_capacity",
        "_entries",
        "_evictions",
        "_expirations",
        "_hits",
        "_misses",
        "_now",
    )

    def __init__(
        self,
        capacity: int,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise ValueError(f"capacity must be a positive int, got {capacity!r}")
        self._capacity = capacity
        self._now = clock
        self._entries: OrderedDict[K, _Entry[V]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0

    def __len__(self) -> int:
        return len(self._entries)

    def stats(self) -> CacheStats:
        return CacheStats(
            hits=self._hits,
            misses=self._misses,
            evictions=self._evictions,
            expirations=self._expirations,
        )

    def put(self, key: K, value: V, *, ttl: float | None = None) -> None:
        if ttl is not None and ttl < 0:
            raise ValueError(f"ttl must be >= 0, got {ttl}")
        expires_at = self._now() + ttl if ttl is not None and ttl > 0 else None

        if key in self._entries:
            self._entries[key] = _Entry(value=value, expires_at=expires_at)
            self._entries.move_to_end(key)
            return

        if len(self._entries) >= self._capacity:
            self.purge_expired()
        if len(self._entries) >= self._capacity:
            self._entries.popitem(last=False)
            self._evictions += 1

        self._entries[key] = _Entry(value=value, expires_at=expires_at)

    def get(self, key: K) -> V | None:
        entry = self._entries.get(key)
        if entry is None:
            self._misses += 1
            return None
        if entry.expires_at is not None and self._now() >= entry.expires_at:
            del self._entries[key]
            self._expirations += 1
            self._misses += 1
            return None
        self._entries.move_to_end(key)
        self._hits += 1
        return entry.value

    def purge_expired(self) -> int:
        now = self._now()
        expired_keys = [
            k
            for k, entry in self._entries.items()
            if entry.expires_at is not None and now >= entry.expires_at
        ]
        for key in expired_keys:
            del self._entries[key]
        self._expirations += len(expired_keys)
        return len(expired_keys)
