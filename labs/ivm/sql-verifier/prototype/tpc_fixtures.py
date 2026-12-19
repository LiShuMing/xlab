"""Deterministic, small adversarial inputs; these are not TPC-generated data.

``scale`` controls fixture rows, not the official TPC scale factor. Updates
are signed bags: changing a row retracts its old value and inserts its new
value in the same transaction. No primary-key assumption removes duplicates.
"""

from __future__ import annotations

import random
from collections import Counter

from tpc_queries import SCHEMAS

EPOCH_LABELS = (
    "empty_tick",
    "multi_input_insert",
    "insert_duplicate",
    "delete_one_duplicate",
    "update_rows_and_move_groups",
    "null_keys_and_values",
    "delete_last_matches",
    "same_tick_cancellation",
    "delete_all",
    "empty_after_delete",
    "restore_base",
    "seeded_duplicates",
    "retract_seeded_duplicates",
)


def _clean(rows):
    return Counter({row: weight for row, weight in rows.items() if weight})


def fixture(seed=7, scale=1):
    """Return ``(base_table_bags, transaction_bags)`` for all eight queries.

    Every query has a nonempty bootstrap result and meaningful changes. The
    all-table deletion checks empty global aggregates and output retractions;
    restoration exercises state reuse after every input becomes empty.
    """
    if not isinstance(scale, int) or scale < 1:
        raise ValueError("fixture scale must be a positive integer")
    rng = random.Random(seed)
    rows = {table: [] for table in SCHEMAS}
    rows["customer"] = [
        (1, "BUILDING", "13-000-0001", 128.0),
        (2, "BUILDING", "31-000-0002", 256.0),
        (3, "AUTOMOBILE", "23-000-0003", 1024.0),
        (4, "BUILDING", "29-000-0004", 2048.0),
        (5, "HOUSEHOLD", "99-000-0005", 8192.0),
        (6, "BUILDING", "30-000-0006", 0.0),
        (7, None, "18-000-0007", None),
        (8, "BUILDING", None, 64.0),
        (9, "BUILDING", "17-000-0009", -64.0),
    ]
    for number in range(1, 24 * scale + 1):
        order_date = (
            f"1993-08-{1 + number % 27:02d}" if number % 2 else f"1995-02-{1 + number % 27:02d}"
        )
        rows["orders"].append(
            (
                number,
                1 if number % 3 else 2,
                order_date,
                number % 4,
                ("1-URGENT", "2-HIGH", "3-MEDIUM")[number % 3],
                "ordinary order" if number % 5 else "special pending requests",
            )
        )
        # Distinct binary-exact prices avoid ambiguous LIMIT boundary ties.
        rows["lineitem"].append(
            (
                number,
                "R" if number % 2 else "N",
                "O",
                float(1 + number % 7),
                float(number * number + 32),
                0.25 if number % 2 else 0.0,
                0.125,
                "1995-03-16",
                "1995-03-20",
                "1995-03-21",
            )
        )
        rows["lineitem"].append(
            (
                number,
                "R" if number % 2 else "N",
                "O",
                2.0,
                float(number * 2),
                0.0,
                0.0,
                "1995-03-17",
                "1995-03-21",
                "1995-03-21",
            )
        )
    rows["orders"] += [
        (None, 1, "1993-08-01", None, None, "ordinary null order key"),
        (700, None, "1995-02-01", 0, "3-MEDIUM", None),
        # SQLite LIKE folds ASCII only: this dotted capital I must not match
        # the ASCII pattern '%special%requests%'. This catches Python re.I's
        # otherwise broader Unicode case folding in the incremental filter.
        (701, 4, "1995-02-01", 0, "3-MEDIUM", "spec\u0130al requests"),
    ]
    rows["lineitem"] += [
        (None, None, "O", None, None, None, None, "1995-03-16", None, "1995-03-21"),
        (9999, "N", "F", None, 16.0, None, 0.0, "1999-01-01", None, None),
        (9998, "Z", None, None, None, None, None, "1995-03-16", None, None),
    ]
    rows["date_dim"] = [
        (10, 2000, 11, 1194, "2000-11-15"),
        (11, 2000, 12, 1195, "2000-12-15"),
        (12, 2002, 5, 1212, "2002-05-05"),
        (13, 2002, 6, 1213, "2002-06-04"),
        (14, 2002, 6, 1213, "2002-06-05"),
        (15, 2001, 11, 1206, None),
        (None, 2000, 11, 1194, "2000-11-15"),
    ]
    rows["item"] = [
        (1, 10, "Brand A", 989, "I001", "Alpha", "Women", "Class A", 16.0),
        (2, 20, "Brand B", 989, "I002", "Beta", "Children", "Class A", 32.0),
        (3, 30, None, 989, "I003", None, "Men", None, None),
        (4, 40, "Brand D", 7, "I004", "Delta", "Home", "Class B", 8.0),
        (5, 50, "Brand E", 989, "I005", "Zero", "Women", "Zero class", 0.0),
        (None, 60, "Null item", 989, "INULL", "Null key", "Men", "Class A", 1.0),
    ]
    # More than 100 output groups are essential: retaining LIMIT syntax is
    # insufficient if the fixture never truncates a result. These independent
    # item groups force both TPCDS Q3 and Q12 across their LIMIT 100 boundary.
    for number in range(110):
        item_key = 1000 + number
        rows["item"].append(
            (
                item_key,
                item_key,
                f"Bulk brand {number:03d}",
                989,
                f"Z{number:03d}",
                f"Limit witness {number:03d}",
                "Women",
                "Z volume",
                8.0,
            )
        )
        rows["store_sales"].append((10, item_key, 2000 + number, float(100 + number)))
        rows["web_sales"].append((13, item_key, float(4 + number)))
    for number in range(24 * scale):
        rows["store_sales"].append(
            (10 if number % 3 else 15, 1 + number % 3, 101 + number % 4, float(number + 1))
        )
        rows["web_sales"].append(
            (12 if number % 2 else 13, 1 + number % 3, float((number + 1) * 4))
        )
        rows["catalog_sales"].append((10 if number % 2 else 11, 1 + number % 3, 101 + number % 3))
    rows["store_sales"] += [(10, 1, None, 8.0), (None, 1, 101, 8.0), (10, None, 105, None)]
    rows["catalog_sales"] += [(10, 1, None), (None, 1, 101), (10, None, 105)]
    rows["web_sales"] += [
        (12, 5, 0.0),
        (13, 5, None),
        (12, 1, None),
        (None, 1, 64.0),
        (14, 1, 128.0),
    ]
    base = {table: Counter(values) for table, values in rows.items()}
    state = {table: values.copy() for table, values in base.items()}
    epochs = []

    def append(changes):
        changes = {table: _clean(Counter(delta)) for table, delta in changes.items()}
        epochs.append(changes)
        for table, delta in changes.items():
            state[table].update(delta)
            state[table] = _clean(state[table])
            if any(weight < 0 for weight in state[table].values()):
                raise AssertionError("fixture retracted absent input in " + table)

    def replacement(table, old, new):
        delta = Counter({old: -1})
        delta[new] += 1
        return delta

    append({})
    append(
        {
            "customer": {(900, "BUILDING", "13-900-0900", 4096.0): 1},
            "orders": {(900, 900, "1993-08-20", 1, "1-URGENT", "ordinary new order"): 1},
            "lineitem": {
                (
                    900,
                    "R",
                    "O",
                    8.0,
                    32768.0,
                    0.25,
                    0.125,
                    "1995-03-16",
                    "1995-03-20",
                    "1995-03-21",
                ): 1
            },
            "date_dim": {
                (990, 2000, 11, 1194, "2000-11-16"): 1,
                (991, 2002, 5, 1212, "2002-05-10"): 1,
            },
            "item": {(990, 990, "New brand", 989, "I990", "New item", "Women", "Class A", 64.0): 1},
            "store_sales": {(990, 990, 990, 4096.0): 1},
            "web_sales": {(991, 990, 256.0): 1},
            "catalog_sales": {(990, 990, 990): 1},
        }
    )
    duplicate = {table: {rows[table][0]: 1} for table in ("lineitem", "store_sales", "web_sales")}
    append(duplicate)
    append(
        {
            table: {row: -weight for row, weight in delta.items()}
            for table, delta in duplicate.items()
        }
    )
    old_customer = rows["customer"][0]
    old_item = rows["item"][0]
    old_order = rows["orders"][0]
    old_date = rows["date_dim"][2]
    append(
        {
            "customer": replacement(
                "customer", old_customer, (1, "AUTOMOBILE", old_customer[2], 8192.0)
            ),
            "item": replacement(
                "item",
                old_item,
                old_item[:2] + ("Renamed brand",) + old_item[3:7] + ("Moved class", old_item[8]),
            ),
            "orders": replacement("orders", old_order, old_order[:5] + ("special new requests",)),
            "date_dim": replacement("date_dim", old_date, old_date[:4] + ("2002-05-04",)),
        }
    )
    append(
        {
            "customer": {(None, "BUILDING", "13-null-key", 16384.0): 1},
            "orders": {(None, 4, "1993-08-15", None, "1-URGENT", "ordinary nullable key"): 1},
            "lineitem": {
                (
                    None,
                    "R",
                    "O",
                    None,
                    None,
                    None,
                    None,
                    "1995-03-16",
                    "1995-03-20",
                    "1995-03-21",
                ): 1
            },
            "store_sales": {(10, None, 1099, 16.0): 1},
            "catalog_sales": {(10, None, 1099): 1},
            "web_sales": {(13, 2, None): 1},
        }
    )
    # Remove every match for one order; removing just one matching row would
    # not test the semi join's transition back to absence.
    append(
        {
            "lineitem": {row: -weight for row, weight in state["lineitem"].items() if row[0] == 3},
            "catalog_sales": {
                row: -weight
                for row, weight in state["catalog_sales"].items()
                if row[1:] == (990, 990)
            },
            # The first item is visible in Q12's ascending list, the last in
            # Q3's descending revenue list. Both deletions must reveal a row
            # previously hidden beyond LIMIT 100.
            "item": {
                row: -weight for row, weight in state["item"].items() if row[0] in (1000, 1109)
            },
        }
    )
    cancelled = Counter({rows["lineitem"][0]: 1})
    cancelled[rows["lineitem"][0]] -= 1
    append({"lineitem": cancelled})
    append(
        {table: {row: -weight for row, weight in values.items()} for table, values in state.items()}
    )
    append({})
    append(base)
    random_duplicates = {}
    for table, values in base.items():
        choices = list(values)
        random_duplicates[table] = Counter(
            rng.choice(choices) for _ in range(min(5 * scale, len(choices)))
        )
    append(random_duplicates)
    append(
        {
            table: {row: -weight for row, weight in delta.items()}
            for table, delta in random_duplicates.items()
        }
    )
    assert len(epochs) == len(EPOCH_LABELS)
    return base, epochs
