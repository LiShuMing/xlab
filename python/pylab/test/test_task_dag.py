import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from task_dag import (
    CycleDetectedError,
    critical_path_duration,
    downstream_impact,
    find_cycle,
    schedule_layers,
    topo_sort,
)


def test_topo_sort_and_deterministic_order():
    tasks = ["extract_b", "extract_a", "join", "mv_refresh"]
    edges = [
        ("extract_b", "join"),
        ("extract_a", "join"),
        ("join", "mv_refresh"),
    ]

    order = topo_sort(tasks, edges)
    pos = {t: i for i, t in enumerate(order)}
    for u, v in edges:
        assert pos[u] < pos[v]

    det_order = topo_sort(tasks, edges, deterministic=True)
    assert det_order == ["extract_a", "extract_b", "join", "mv_refresh"]


def test_cycle_detection_excludes_downstream_blocked_nodes():
    # Cycle is b -> c -> b; d is downstream of the cycle, not part of it.
    tasks = ["a", "b", "c", "d"]
    edges = [("a", "b"), ("b", "c"), ("c", "b"), ("c", "d")]

    cycle = find_cycle(tasks, edges)
    assert cycle is not None
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {"b", "c"}
    assert "d" not in cycle

    with pytest.raises(CycleDetectedError) as exc_info:
        topo_sort(tasks, edges)
    assert set(exc_info.value.cycle) == {"b", "c"}


def test_self_loop_detected():
    with pytest.raises(CycleDetectedError) as exc_info:
        topo_sort(["retry_task"], [("retry_task", "retry_task")])
    assert exc_info.value.cycle == ["retry_task", "retry_task"]


def test_schedule_layers_and_critical_path():
    tasks = ["a", "b", "c", "d", "e"]
    edges = [("a", "c"), ("b", "c"), ("c", "d"), ("c", "e")]

    layers = schedule_layers(tasks, edges)
    assert layers == [["a", "b"], ["c"], ["d", "e"]]

    durations = {"a": 2, "b": 5, "c": 3, "d": 4, "e": 1}
    # Critical path: b(5) -> c(3) -> d(4) = 12
    assert critical_path_duration(tasks, edges, durations) == 12.0


def test_downstream_impact_for_failure_cancellation():
    tasks = ["src1", "src2", "stg1", "stg2", "mart", "unrelated"]
    edges = [
        ("src1", "stg1"),
        ("stg1", "mart"),
        ("src2", "stg2"),
        ("stg2", "mart"),
    ]

    assert downstream_impact(tasks, edges, ["src1"]) == {"stg1", "mart"}
    assert downstream_impact(tasks, edges, ["unrelated"]) == set()
