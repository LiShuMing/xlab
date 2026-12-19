"""Z-set (signed integer multiset) algebra primitives."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any


class ZSet:
    """Mapping from hashable tuple -> non-zero signed integer weight."""

    def __init__(self, items: Iterable[tuple[Any, int]] = ()):
        self._data: dict[Any, int] = {}
        for key, weight in items:
            self.add(key, weight)

    def add(self, key: Any, weight: int) -> None:
        if weight == 0:
            return
        new_w = self._data.get(key, 0) + weight
        # BUG 1: retains zero-weight entries in _data!
        self._data[key] = new_w

    def weight(self, key: Any) -> int:
        return self._data.get(key, 0)

    def items(self) -> list[tuple[Any, int]]:
        return list(self._data.items())

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[tuple[Any, int]]:
        return iter(self._data.items())

    __hash__ = None  # type: ignore[assignment]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ZSet):
            return NotImplemented
        return self._data == other._data

    def __repr__(self) -> str:
        return f"ZSet({sorted(self._data.items())!r})"

    def copy(self) -> ZSet:
        return ZSet(self._data.items())

    def merge(self, other: ZSet) -> ZSet:
        out = self.copy()
        for k, w in other.items():
            out.add(k, w)
        return out

    def sub(self, other: ZSet) -> ZSet:
        out = self.copy()
        for k, w in other.items():
            out.add(k, -w)
        return out

    def distinct(self) -> ZSet:
        """Project to set semantics: weight 1 iff w > 0, else absent."""
        # BUG 2: treats negative weights (w != 0) as present instead of w > 0!
        return ZSet((k, 1) for k, w in self._data.items() if w != 0)
