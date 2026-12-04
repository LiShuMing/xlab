"""Task DAG scheduling: topological sort, cycle extraction, parallel layers, and impact analysis.

Models ETL / materialized-view refresh / workflow DAGs where an edge ``(u, v)``
means ``u`` must complete before ``v`` starts.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
import heapq
from typing import TypeVar

TaskId = TypeVar("TaskId")


class CycleDetectedError(ValueError):
    """Raised when a task dependency graph contains a directed cycle."""

    def __init__(self, cycle: list[object]) -> None:
        self.cycle = cycle
        path = " -> ".join(repr(node) for node in cycle)
        super().__init__(f"Dependency cycle detected: {path}")


def _build_graph(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
) -> tuple[list[TaskId], dict[TaskId, list[TaskId]], dict[TaskId, int]]:
    nodes = list(dict.fromkeys(tasks))
    node_set = set(nodes)
    adj: dict[TaskId, list[TaskId]] = {u: [] for u in nodes}
    indegree: dict[TaskId, int] = {u: 0 for u in nodes}

    for u, v in edges:
        if u not in node_set:
            node_set.add(u)
            nodes.append(u)
            adj[u] = []
            indegree[u] = 0
        if v not in node_set:
            node_set.add(v)
            nodes.append(v)
            adj[v] = []
            indegree[v] = 0
        adj[u].append(v)
        indegree[v] += 1

    return nodes, adj, indegree


def find_cycle(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
) -> list[TaskId] | None:
    """Return one directed cycle ``[v0, v1, ..., v0]`` using 3-color DFS, or None."""
    nodes, adj, _ = _build_graph(tasks, edges)
    # 0 = unvisited, 1 = visiting (on recursion stack), 2 = done
    state: dict[TaskId, int] = {u: 0 for u in nodes}
    parent: dict[TaskId, TaskId] = {}

    for start in nodes:
        if state[start] != 0:
            continue

        # Iterative DFS avoids Python recursion limit on deep DAGs.
        stack: list[tuple[TaskId, int]] = [(start, 0)]
        state[start] = 1

        while stack:
            u, idx = stack[-1]
            neighbors = adj[u]
            if idx < len(neighbors):
                stack[-1] = (u, idx + 1)
                v = neighbors[idx]
                if state[v] == 1:
                    cycle = [v]
                    cur = u
                    while cur != v:
                        cycle.append(cur)
                        cur = parent[cur]
                    cycle.append(v)
                    cycle.reverse()
                    return cycle
                if state[v] == 0:
                    parent[v] = u
                    state[v] = 1
                    stack.append((v, 0))
            else:
                state[u] = 2
                stack.pop()

    return None


def topo_sort(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
    *,
    deterministic: bool = False,
) -> list[TaskId]:
    """Return a valid topological order via Kahn's algorithm.

    If ``deterministic`` is True, breaks ties using a min-heap (requires
    comparable task IDs). Raises ``CycleDetectedError`` with an exact cycle
    path if the graph is not a DAG.
    """
    nodes, adj, indegree = _build_graph(tasks, edges)
    ready = [u for u in nodes if indegree[u] == 0]
    order: list[TaskId] = []

    if deterministic:
        heapq.heapify(ready)
        while ready:
            u = heapq.heappop(ready)
            order.append(u)
            for v in adj[u]:
                indegree[v] -= 1
                if indegree[v] == 0:
                    heapq.heappush(ready, v)
    else:
        q = deque(ready)
        while q:
            u = q.popleft()
            order.append(u)
            for v in adj[u]:
                indegree[v] -= 1
                if indegree[v] == 0:
                    q.append(v)

    if len(order) != len(nodes):
        cycle = find_cycle(nodes, edges)
        assert cycle is not None
        raise CycleDetectedError(cycle)

    return order


def schedule_layers(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
) -> list[list[TaskId]]:
    """Group tasks into parallelizable topological layers (Kahn level-order BFS).

    Tasks in the same layer have no dependencies on each other and can run in
    parallel. The number of layers is the minimum number of rounds assuming
    unit task duration and unbounded concurrency.
    """
    nodes, adj, indegree = _build_graph(tasks, edges)
    q = deque(u for u in nodes if indegree[u] == 0)
    layers: list[list[TaskId]] = []
    visited = 0

    while q:
        layer_size = len(q)
        layer: list[TaskId] = []
        for _ in range(layer_size):
            u = q.popleft()
            layer.append(u)
            visited += 1
            for v in adj[u]:
                indegree[v] -= 1
                if indegree[v] == 0:
                    q.append(v)
        layers.append(layer)

    if visited != len(nodes):
        cycle = find_cycle(nodes, edges)
        assert cycle is not None
        raise CycleDetectedError(cycle)

    return layers


def critical_path_duration(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
    durations: Mapping[TaskId, int | float],
) -> float:
    """Return minimum total completion time for weighted tasks in a DAG."""
    order = topo_sort(tasks, edges)
    if not order:
        return 0.0

    _, adj, _ = _build_graph(order, edges)
    earliest_start: dict[TaskId, float] = defaultdict(float)
    best = 0.0

    for u in order:
        dur = float(durations.get(u, 0.0))
        if dur < 0:
            raise ValueError(f"Task duration must be non-negative: {u!r}={dur}")
        finish = earliest_start[u] + dur
        if finish > best:
            best = finish
        for v in adj[u]:
            if finish > earliest_start[v]:
                earliest_start[v] = finish

    return best


def downstream_impact(
    tasks: Iterable[TaskId],
    edges: Iterable[tuple[TaskId, TaskId]],
    failed_tasks: Iterable[TaskId],
) -> set[TaskId]:
    """Return all downstream tasks reachable from ``failed_tasks`` (excluding sources)."""
    _, adj, _ = _build_graph(tasks, edges)
    failed_set = set(failed_tasks)
    q = deque(u for u in failed_set if u in adj)
    impacted: set[TaskId] = set()

    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in failed_set and v not in impacted:
                impacted.add(v)
                q.append(v)

    return impacted
