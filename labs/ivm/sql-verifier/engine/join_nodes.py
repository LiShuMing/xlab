"""Predicate-aware incremental joins, retaining and revisiting affected keys."""

from ..core import ivm


class PredicateJoin(ivm.Join):
    """Preserve ON residuals for inner/outer/semi/anti joins.

    Indexed execution revisits changed-key partitions; a constant key implements
    the reference nested-loop path, including non-equi/cross joins. Outer and
    existence joins compare pre/post partitions, including last-match deletion.
    """

    def __init__(self, left, right, left_key, right_key, predicate, kind, project):
        super().__init__(left, right, left_key, right_key, kind=kind, project=project)
        self.predicate = predicate

    def _matches(self, a, b):
        self.metrics["join_pair_visits"] += 1
        return self.predicate(a + b) is True

    def _pairs(self, left, right, result):
        for a, aw in left.items():
            for b, bw in right.items():
                if self._matches(a, b):
                    ivm._put(result, self.project(a, b), aw * bw)

    def _partition(self, key, left, right):
        self.metrics["trace_rows_visited"] += len(left) + len(right)
        result, matched_right = {}, set()
        for a, aw in left.items():
            matches = []
            for b, bw in right.items():
                if self._matches(a, b):
                    matches.append((b, bw))
                    matched_right.add(b)
            if self.kind in {"semi", "anti"}:
                if bool(matches) == (self.kind == "semi"):
                    ivm._put(result, self.project(a, None), aw)
            elif matches:
                for b, bw in matches:
                    ivm._put(result, self.project(a, b), aw * bw)
            elif self.kind in {"left", "full"}:
                ivm._put(result, self.project(a, None), aw)
        if self.kind == "full":
            for b, bw in right.items():
                if b not in matched_right:
                    ivm._put(result, self.project(None, b), bw)
        return result
