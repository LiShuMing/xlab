"""Explicit incremental plans for eight complete TPC query semantics.

SQL is read from a caller-selected benchmark checkout and used only by the
independent SQLite oracle. These hand-built plans are not a SQL compiler.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from ivm import Circuit, Filter, Group, Join, Source, TopK

SCHEMAS = {
    "customer": ("c_custkey", "c_mktsegment", "c_phone", "c_acctbal"),
    "orders": (
        "o_orderkey",
        "o_custkey",
        "o_orderdate",
        "o_shippriority",
        "o_orderpriority",
        "o_comment",
    ),
    "lineitem": (
        "l_orderkey",
        "l_returnflag",
        "l_linestatus",
        "l_quantity",
        "l_extendedprice",
        "l_discount",
        "l_tax",
        "l_shipdate",
        "l_commitdate",
        "l_receiptdate",
    ),
    "date_dim": ("d_date_sk", "d_year", "d_moy", "d_month_seq", "d_date"),
    "item": (
        "i_item_sk",
        "i_brand_id",
        "i_brand",
        "i_manufact_id",
        "i_item_id",
        "i_item_desc",
        "i_category",
        "i_class",
        "i_current_price",
    ),
    "store_sales": ("ss_sold_date_sk", "ss_item_sk", "ss_customer_sk", "ss_ext_sales_price"),
    "web_sales": ("ws_sold_date_sk", "ws_item_sk", "ws_ext_sales_price"),
    "catalog_sales": ("cs_sold_date_sk", "cs_item_sk", "cs_bill_customer_sk"),
}

_REAL = {
    "c_acctbal",
    "l_quantity",
    "l_extendedprice",
    "l_discount",
    "l_tax",
    "i_current_price",
    "ss_ext_sales_price",
    "ws_ext_sales_price",
}
_TEXT = {
    "c_mktsegment",
    "c_phone",
    "o_orderdate",
    "o_orderpriority",
    "o_comment",
    "l_returnflag",
    "l_linestatus",
    "l_shipdate",
    "l_commitdate",
    "l_receiptdate",
    "d_date",
    "i_brand",
    "i_item_id",
    "i_item_desc",
    "i_category",
    "i_class",
}
TYPE_SQL = {
    column: "REAL" if column in _REAL else "TEXT" if column in _TEXT else "INTEGER"
    for columns in SCHEMAS.values()
    for column in columns
}


def sqlite_ddl():
    """Return SQLite DDL for the columns actually referenced by these queries."""
    return [
        f"CREATE TABLE {name} ({', '.join(f'{column} {TYPE_SQL[column]}' for column in columns)})"
        for name, columns in SCHEMAS.items()
    ]


_FILES = {
    "tpch_q1": "benchmark_case/tpch/query/q01_pricing_summary_report.sql",
    "tpch_q3": "benchmark_case/tpch/query/q03_shipping_priority.sql",
    "tpch_q4": "benchmark_case/tpch/query/q04_order_priority.sql",
    "tpch_q13": "benchmark_case/tpch/query/q13_customer_distribution.sql",
    "tpch_q22": "benchmark_case/tpch/query/q22_global_sales_opportunity.sql",
    "tpcds_q3": "benchmark_case/tpcds_1g/query/query3.sql",
    "tpcds_q12": "benchmark_case/tpcds_1g/query/query12.sql",
    "tpcds_q97": "benchmark_case/tpcds_1g/query/query97.sql",
}
QUERY_IDS = tuple(_FILES)


def load_sql(query_id, asset_root):
    """Read the complete source SQL; adapt only known SQLite dialect syntax.

    The oracle requires SQLite >= 3.39 for FULL OUTER JOIN and windows. This
    function never drops ORDER BY, LIMIT, subqueries, or selected expressions.
    """
    source = Path(asset_root).expanduser() / _FILES[query_id]
    original = source.read_text(encoding="utf-8")
    # Remove comments before matching syntax, so commented-out alternatives
    # cannot accidentally become executable expressions during adaptation.
    sql = re.sub(r"--[^\n]*", "", original)
    sql = re.sub(r"cast\(\s*'([^']+)'\s+as\s+date\s*\)", r"date('\1')", sql, flags=re.I)
    sql = re.sub(r"date\s+'([^']+)'", r"date('\1')", sql, flags=re.I)
    sql = re.sub(
        r"date\('([^']+)'\)\s*([+-])\s*interval\s+'([0-9]+)'\s+(day|month)s?",
        lambda m: f"date('{m[1]}', '{m[2]}{m[3]} {m[4].lower()}s')",
        sql,
        flags=re.I,
    )
    if query_id == "tpch_q13":
        sql = re.sub(r"count\(o_orderkey\)", "count(o_orderkey) AS c_count", sql, flags=re.I)
        sql = re.sub(r"as\s+c_orders\s*\(c_custkey,\s*c_count\)", "as c_orders", sql, flags=re.I)
    return original, sql, str(source)


def _asc(value):
    return (0, 0) if value is None else (1, value)


def _desc(value):
    return (1, 0) if value is None else (0, -value)


ORDER_KEYS = {
    "tpch_q1": lambda r: (_asc(r[0]), _asc(r[1])),
    "tpch_q3": lambda r: (_desc(r[1]), _asc(r[2])),
    "tpch_q4": lambda r: (_asc(r[0]),),
    "tpch_q13": lambda r: (_desc(r[1]), _desc(r[0])),
    "tpch_q22": lambda r: (_asc(r[0]),),
    "tpcds_q3": lambda r: (_asc(r[0]), _desc(r[3]), _asc(r[1])),
    "tpcds_q12": lambda r: tuple(_asc(r[i]) for i in (2, 3, 0, 1, 6)),
    "tpcds_q97": lambda r: (),
}


def _sum(group, value):
    values = [(value(row), weight) for row, weight in group.items()]
    present = [(number, weight) for number, weight in values if number is not None]
    return sum(number * weight for number, weight in present) if present else None


def _count(group, value=lambda row: 1):
    return sum(weight for row, weight in group.items() if value(row) is not None)


def _avg(group, value):
    count = _count(group, value)
    return _sum(group, value) / count if count else None


def _multiply(*values):
    if any(value is None for value in values):
        return None
    result = 1
    for value in values:
        result *= value
    return result


def _one_minus(value):
    return None if value is None else 1 - value


def _nonnull_compare(left, right, comparison):
    return left is not None and right is not None and comparison(left, right)


def _between(value, low, high):
    return value is not None and low <= value <= high


def _row(value):
    return Counter({value: 1})


def _ordered(parent, query_id, limit=None):
    # Unbounded ORDER BY is an arrangement of the result bag. TopK is needed
    # only where the source query actually has a LIMIT.
    return (
        TopK(parent, lambda row: (), ORDER_KEYS[query_id], limit) if limit is not None else parent
    )


def _tpch_q1(s):
    cutoff = str(date(1998, 12, 1) - timedelta(days=90))
    source = Filter(s["lineitem"], lambda r: r[7] is not None and r[7] <= cutoff)

    def aggregate(key, rows):
        return _row(
            key
            + (
                _sum(rows, lambda r: r[3]),
                _sum(rows, lambda r: r[4]),
                _sum(rows, lambda r: _multiply(r[4], _one_minus(r[5]))),
                _sum(
                    rows,
                    lambda r: _multiply(r[4], _one_minus(r[5]), None if r[6] is None else 1 + r[6]),
                ),
                _avg(rows, lambda r: r[3]),
                _avg(rows, lambda r: r[4]),
                _avg(rows, lambda r: r[5]),
                _count(rows),
            )
        )

    return Group(source, lambda r: (r[1], r[2]), aggregate)


def _tpch_q3(s):
    customer = Filter(s["customer"], lambda r: r[1] == "BUILDING")
    orders = Filter(s["orders"], lambda r: r[2] is not None and r[2] < "1995-03-15")
    lineitem = Filter(s["lineitem"], lambda r: r[7] is not None and r[7] > "1995-03-15")
    co = Join(customer, orders, lambda r: r[0], lambda r: r[1], project=lambda c, o: o)
    joined = Join(
        co,
        lineitem,
        lambda r: r[0],
        lambda r: r[0],
        project=lambda o, li: (li[0], o[2], o[3], _multiply(li[4], _one_minus(li[5]))),
    )
    grouped = Group(
        joined,
        lambda r: r[:3],
        lambda key, rows: _row((key[0], _sum(rows, lambda r: r[3]), key[1], key[2])),
    )
    return _ordered(grouped, "tpch_q3", 10)


def _tpch_q4(s):
    orders = Filter(s["orders"], lambda r: r[2] is not None and "1993-07-01" <= r[2] < "1993-10-01")
    lineitem = Filter(s["lineitem"], lambda r: _nonnull_compare(r[8], r[9], lambda a, b: a < b))
    joined = Join(orders, lineitem, lambda r: r[0], lambda r: r[0], kind="semi")
    return Group(joined, lambda r: (r[4],), lambda key, rows: _row(key + (_count(rows),)))


def _tpch_q13(s):
    # SQL LIKE is case-insensitive for ASCII in this oracle; use the same
    # ordered wildcard match while retaining UNKNOWN for NULL comments.
    orders = Filter(
        s["orders"],
        lambda r: (
            r[5] is not None
            and re.search("special.*requests", r[5], re.I | re.S | re.ASCII) is None
        ),
    )
    joined = Join(
        s["customer"],
        orders,
        lambda r: r[0],
        lambda r: r[1],
        kind="left",
        project=lambda c, o: (c[0], None if o is None else o[0]),
    )
    counts = Group(
        joined, lambda r: (r[0],), lambda key, rows: _row(key + (_count(rows, lambda r: r[1]),))
    )
    return Group(counts, lambda r: (r[1],), lambda key, rows: _row(key + (_count(rows),)))


def _tpch_q22(s):
    countries = {"13", "31", "23", "29", "30", "18", "17"}
    customer = Filter(s["customer"], lambda r: r[2] is not None and r[2][:2] in countries)
    positive = Filter(customer, lambda r: r[3] is not None and r[3] > 0)
    threshold = Group(
        positive, lambda r: (), lambda key, rows: _row((_avg(rows, lambda r: r[3]),)), empty_key=()
    )
    joined = Join(customer, threshold, lambda r: (), lambda r: (), project=lambda c, a: c + a)
    rich = Filter(joined, lambda r: _nonnull_compare(r[3], r[4], lambda a, b: a > b))
    no_orders = Join(rich, s["orders"], lambda r: r[0], lambda r: r[1], kind="anti")
    return Group(
        no_orders,
        lambda r: (r[2][:2],),
        lambda key, rows: _row(key + (_count(rows), _sum(rows, lambda r: r[3]))),
    )


def _tpcds_q3(s):
    dates = Filter(s["date_dim"], lambda r: r[2] == 11)
    items = Filter(s["item"], lambda r: r[3] == 989)
    sales_date = Join(
        s["store_sales"],
        dates,
        lambda r: r[0],
        lambda r: r[0],
        project=lambda a, d: (a[1], d[1], a[3]),
    )
    joined = Join(
        sales_date,
        items,
        lambda r: r[0],
        lambda r: r[0],
        project=lambda a, i: (a[1], i[1], i[2], a[2]),
    )
    grouped = Group(
        joined, lambda r: r[:3], lambda key, rows: _row(key + (_sum(rows, lambda r: r[3]),))
    )
    return _ordered(grouped, "tpcds_q3", 100)


def _tpcds_q12(s):
    dates = Filter(s["date_dim"], lambda r: _between(r[4], "2002-05-05", "2002-06-04"))
    items = Filter(s["item"], lambda r: r[6] in ("Women", "Children", "Men"))
    sales_date = Join(
        s["web_sales"], dates, lambda r: r[0], lambda r: r[0], project=lambda a, d: (a[1], a[2])
    )
    joined = Join(
        sales_date,
        items,
        lambda r: r[0],
        lambda r: r[0],
        project=lambda a, i: (i[4], i[5], i[6], i[7], i[8], a[1]),
    )
    items_total = Group(
        joined, lambda r: r[:5], lambda key, rows: _row(key + (_sum(rows, lambda r: r[5]),))
    )

    def partition(key, rows):
        total = _sum(rows, lambda r: r[5])
        result = Counter()
        for row, weight in rows.items():
            ratio = None if row[5] is None or total in (None, 0) else row[5] * 100 / total
            result[row + (ratio,)] += weight
        return result

    window = Group(items_total, lambda r: (r[3],), partition)
    return _ordered(window, "tpcds_q12", 100)


def _tpcds_q97(s):
    dates = Filter(s["date_dim"], lambda r: _between(r[3], 1194, 1205))
    store = Join(
        s["store_sales"], dates, lambda r: r[0], lambda r: r[0], project=lambda a, d: (a[2], a[1])
    )
    catalog = Join(
        s["catalog_sales"], dates, lambda r: r[0], lambda r: r[0], project=lambda a, d: (a[2], a[1])
    )
    store_set = Group(store, lambda r: r, lambda key, rows: _row(key))
    catalog_set = Group(catalog, lambda r: r, lambda key, rows: _row(key))
    joined = Join(
        store_set,
        catalog_set,
        lambda r: r,
        lambda r: r,
        kind="full",
        project=lambda a, b: (None if a is None else a[0], None if b is None else b[0]),
    )
    return Group(
        joined,
        lambda r: (),
        lambda key, rows: _row(
            tuple(
                _sum(
                    rows,
                    lambda r, column=column: int(
                        (r[0] is not None and r[1] is None)
                        if column == 0
                        else (r[0] is None and r[1] is not None)
                        if column == 1
                        else (r[0] is not None and r[1] is not None)
                    ),
                )
                for column in range(3)
            )
        ),
        empty_key=(),
    )


_BUILDERS = {name: globals()["_" + name] for name in QUERY_IDS}


def build_query(query_id):
    """Build a fresh circuit with table sources discovered by Circuit."""
    sources = {name: Source(name) for name in SCHEMAS}
    return Circuit({"result": _BUILDERS[query_id](sources)})
