import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from window_sum import (
    max_sum_fixed_window,
    max_sum_fixed_window_at_most_m_types,
    max_sum_var_window_at_most_m_types,
    max_sum_var_window_non_negative,
)


def _brute_fixed(nums: list[int], types: list[int], k: int, m: int) -> int | None:
    n = len(nums)
    if k <= 0 or k > n or m <= 0:
        return None
    best: int | None = None
    for i in range(n - k + 1):
        if len(set(types[i : i + k])) <= m:
            s = sum(nums[i : i + k])
            if best is None or s > best:
                best = s
    return best


def _brute_var(
    nums: list[int],
    types: list[int],
    m: int,
    *,
    allow_empty: bool = False,
) -> int | None:
    n = len(nums)
    best: int | None = 0 if allow_empty else None
    if m <= 0:
        return best
    for i in range(n):
        seen: set[int] = set()
        s = 0
        for j in range(i, n):
            seen.add(types[j])
            if len(seen) > m:
                break
            s += nums[j]
            if best is None or s > best:
                best = s
    return best


def test_fixed_window_edge_cases():
    assert max_sum_fixed_window([], 3) is None
    assert max_sum_fixed_window([1, 2], 3) is None
    assert max_sum_fixed_window([1, 2], 0) is None
    assert max_sum_fixed_window([-5, -2, -8, -1], 2) == -7
    assert max_sum_fixed_window([2, 1, 5, 1, 3, 2], 3) == 9


def test_fixed_window_at_most_m_types_edge_cases():
    assert max_sum_fixed_window_at_most_m_types([1, 2, 3], [1, 2, 3], 2, 1) is None
    assert max_sum_fixed_window_at_most_m_types([1, 2, 3], [1, 2, 3], 2, 0) is None
    assert (
        max_sum_fixed_window_at_most_m_types([-3, -1, -2, -4], [1, 1, 2, 2], 2, 1)
        == -4
    )
    with pytest.raises(ValueError, match="same length"):
        max_sum_fixed_window_at_most_m_types([1, 2], [1], 1, 1)


def test_var_window_with_negatives_and_all_negatives():
    # Dropping negative prefix [-5] within same type yields 4.
    assert max_sum_var_window_at_most_m_types([-5, 4], [1, 1], 1) == 4
    # All-negative array with allow_empty=False picks least negative element.
    assert max_sum_var_window_at_most_m_types([-5, -2, -8], [1, 2, 1], 1) == -2
    assert (
        max_sum_var_window_at_most_m_types(
            [-5, -2, -8], [1, 2, 1], 1, allow_empty=True
        )
        == 0
    )
    assert max_sum_var_window_at_most_m_types([1, 2], [1, 1], 0) is None

    with pytest.raises(ValueError, match="non-negative elements"):
        max_sum_var_window_non_negative([-5, 4], [1, 1], 1)


def test_randomized_cross_check_against_brute_force():
    rng = random.Random(2026)
    for _ in range(200):
        n = rng.randint(0, 25)
        nums = [rng.randint(-10, 10) for _ in range(n)]
        non_neg = [abs(x) for x in nums]
        types = [rng.randint(1, 5) for _ in range(n)]
        k = rng.randint(0, n + 2)
        m = rng.randint(0, 6)

        assert max_sum_fixed_window_at_most_m_types(nums, types, k, m) == _brute_fixed(
            nums, types, k, m
        )
        assert max_sum_var_window_at_most_m_types(nums, types, m) == _brute_var(
            nums, types, m
        )
        assert max_sum_var_window_at_most_m_types(
            nums, types, m, allow_empty=True
        ) == _brute_var(nums, types, m, allow_empty=True)
        assert max_sum_var_window_non_negative(non_neg, types, m) == _brute_var(
            non_neg, types, m
        )
