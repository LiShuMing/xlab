"""Fixed and variable-length window maximum sum with optional type constraints.

Variants:
1. Fixed-length window of size ``k`` (handles negative numbers).
2. Fixed-length window of size ``k`` with at most ``m`` distinct types.
3. Variable-length window with at most ``m`` distinct types:
   - Non-negative array fast path: two pointers, O(n) time, O(1) extra space
     beyond the type-count map.
   - General array (with negative numbers): two pointers for the leftmost valid
     bound + prefix sums + monotonic increasing deque, O(n) time, O(n) space.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Sequence
from typing import TypeVar

TypeTag = TypeVar("TypeTag")


def _validate_inputs(nums: Sequence[int], types: Sequence[TypeTag]) -> None:
    if len(nums) != len(types):
        raise ValueError("nums and types must have the same length")


def max_sum_fixed_window(nums: Sequence[int], k: int) -> int | None:
    """Return max sum of any contiguous subarray of length ``k``, or None."""
    n = len(nums)
    if k <= 0 or k > n:
        return None

    window_sum = sum(nums[:k])
    best = window_sum
    for i in range(k, n):
        window_sum += nums[i] - nums[i - k]
        if window_sum > best:
            best = window_sum
    return best


def max_sum_fixed_window_at_most_m_types(
    nums: Sequence[int],
    types: Sequence[TypeTag],
    k: int,
    m: int,
) -> int | None:
    """Return max sum of a length-``k`` subarray with <= ``m`` distinct types."""
    _validate_inputs(nums, types)
    n = len(nums)
    if k <= 0 or k > n or m <= 0:
        return None

    counts: dict[TypeTag, int] = defaultdict(int)
    distinct = 0
    window_sum = 0
    best: int | None = None

    for i, (val, tag) in enumerate(zip(nums, types)):
        window_sum += val
        if counts[tag] == 0:
            distinct += 1
        counts[tag] += 1

        if i >= k:
            old_val = nums[i - k]
            old_tag = types[i - k]
            window_sum -= old_val
            counts[old_tag] -= 1
            if counts[old_tag] == 0:
                del counts[old_tag]
                distinct -= 1

        if i >= k - 1 and distinct <= m:
            if best is None or window_sum > best:
                best = window_sum

    return best


def max_sum_var_window_non_negative(
    nums: Sequence[int],
    types: Sequence[TypeTag],
    m: int,
    *,
    allow_empty: bool = False,
) -> int | None:
    """Return max sum of a subarray with <= ``m`` distinct types (nums >= 0).

    Requires all elements in ``nums`` to be non-negative; raises ValueError
    otherwise. Runs in O(n) time and O(min(n, distinct_types)) space.
    """
    _validate_inputs(nums, types)
    if m <= 0:
        return 0 if allow_empty else None
    if not nums:
        return 0 if allow_empty else None

    counts: dict[TypeTag, int] = defaultdict(int)
    distinct = 0
    left = 0
    window_sum = 0
    best: int | None = 0 if allow_empty else None

    for right, (val, tag) in enumerate(zip(nums, types)):
        if val < 0:
            raise ValueError(
                "max_sum_var_window_non_negative requires non-negative elements"
            )
        window_sum += val
        if counts[tag] == 0:
            distinct += 1
        counts[tag] += 1

        while distinct > m:
            old_tag = types[left]
            window_sum -= nums[left]
            counts[old_tag] -= 1
            if counts[old_tag] == 0:
                del counts[old_tag]
                distinct -= 1
            left += 1

        if left <= right and (best is None or window_sum > best):
            best = window_sum

    return best


def max_sum_var_window_at_most_m_types(
    nums: Sequence[int],
    types: Sequence[TypeTag],
    m: int,
    *,
    allow_empty: bool = False,
) -> int | None:
    """Return max sum of a subarray with <= ``m`` distinct types (general nums).

    Supports negative numbers via two pointers (leftmost valid boundary)
    combined with prefix sums and a monotonic increasing deque in O(n) time.
    """
    _validate_inputs(nums, types)
    if m <= 0 or not nums:
        return 0 if allow_empty else None

    counts: dict[TypeTag, int] = defaultdict(int)
    distinct = 0
    left = 0

    # prefix[i] is sum(nums[:i]); valid non-empty subarrays ending at r
    # correspond to start indices j in [left, r], maximizing prefix[r+1] - prefix[j].
    prefix = [0] * (len(nums) + 1)
    dq: deque[int] = deque()
    best: int | None = 0 if allow_empty else None

    for right, (val, tag) in enumerate(zip(nums, types)):
        prefix[right + 1] = prefix[right] + val

        if counts[tag] == 0:
            distinct += 1
        counts[tag] += 1
        while distinct > m:
            old_tag = types[left]
            counts[old_tag] -= 1
            if counts[old_tag] == 0:
                del counts[old_tag]
                distinct -= 1
            left += 1

        while dq and prefix[dq[-1]] >= prefix[right]:
            dq.pop()
        dq.append(right)

        while dq and dq[0] < left:
            dq.popleft()

        if dq:
            cand = prefix[right + 1] - prefix[dq[0]]
            if best is None or cand > best:
                best = cand

    return best
