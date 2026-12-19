"""Stateful incremental view maintaining DISTINCT(R join S)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ivm_zset.operators import incremental_equijoin_delta
from ivm_zset.zset import ZSet


class JoinDistinctView:
    """Maintains ``join_state = R join S`` and ``distinct_state = DISTINCT(R join S)``."""

    def __init__(self, key_r: Callable[[Any], Any], key_s: Callable[[Any], Any]):
        self._key_r = key_r
        self._key_s = key_s
        self.r_state = ZSet()
        self.s_state = ZSet()
        self.join_state = ZSet()
        self.distinct_state = ZSet()

    def step(self, dr: ZSet, ds: ZSet) -> tuple[ZSet, ZSet]:
        """Advance one epoch with input deltas ``(dr, ds)``; return ``(join_delta, distinct_delta)``."""
        # BUG 1: mutates r_state and s_state BEFORE calling incremental_equijoin_delta!
        self.r_state = self.r_state.merge(dr)
        self.s_state = self.s_state.merge(ds)

        join_delta = incremental_equijoin_delta(
            self.r_state, self.s_state, dr, ds, self._key_r, self._key_s
        )
        self.join_state = self.join_state.merge(join_delta)

        # BUG 2: treats DISTINCT as linear (distinct(join_delta)) instead of
        # distinct(join_after) - distinct(join_before)!
        distinct_delta = join_delta.distinct()
        self.distinct_state = self.distinct_state.merge(distinct_delta)
        return join_delta, distinct_delta
