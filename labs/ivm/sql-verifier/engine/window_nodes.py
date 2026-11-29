"""Partition-retaining window evaluation for ranking and aggregate SQL windows."""

from ..core import ivm


def window_node(parent, key, order_key, function, argument, aggregate, frame):
    def transform(partition, members):
        rows = [
            row
            for row in (sorted(members, key=order_key) if order_key else members)
            for _ in range(members[row])
        ]
        result, rank, dense, previous = {}, 0, 0, None
        for i, row in enumerate(rows):
            current = order_key(row) if order_key else None
            if i == 0 or current != previous:
                rank, dense = i + 1, dense + 1
            previous = current
            if function == "row_number":
                value = i + 1
            elif function == "rank":
                value = rank
            elif function == "dense_rank":
                value = dense
            else:
                end = len(rows)
                if frame == "rows":
                    end = i + 1
                elif frame == "range":
                    end = i + 1
                    while end < len(rows) and order_key(rows[end]) == current:
                        end += 1
                selected = ivm.bag(rows[:end])
                value = aggregate(selected, argument)
            ivm._put(result, row + (value,), 1)
        return result

    return ivm.Group(parent, key, transform)
