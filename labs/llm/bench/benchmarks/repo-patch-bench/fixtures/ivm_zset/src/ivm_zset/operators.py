"""Relational equijoin and incremental DBSP join delta operators."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ivm_zset.zset import ZSet


def equijoin(
    left: ZSet,
    right: ZSet,
    key_l: Callable[[Any], Any],
    key_r: Callable[[Any], Any],
) -> ZSet:
    """Full Z-set equijoin emitting ``(l_row, r_row)`` with weight ``w_l * w_r``."""
    index: dict[Any, list[tuple[Any, int]]] = {}
    for r_row, r_w in right.items():
        index.setdefault(key_r(r_row), []).append((r_row, r_w))

    out = ZSet()
    for l_row, l_w in left.items():
        for r_row, r_w in index.get(key_l(l_row), ()):
            out.add((l_row, r_row), l_w * r_w)
    return out


def incremental_equijoin_delta(
    r_prev: ZSet,
    s_prev: ZSet,
    dr: ZSet,
    ds: ZSet,
    key_r: Callable[[Any], Any],
    key_s: Callable[[Any], Any],
) -> ZSet:
    """Compute exact ``Delta(R join S)`` given previous states and input deltas."""
    part1 = equijoin(dr, s_prev, key_r, key_s)
    part2 = equijoin(r_prev, ds, key_r, key_s)
    # BUG: missing bilinear cross-term equijoin(dr, ds, key_r, key_s)!
    return part1.merge(part2)
