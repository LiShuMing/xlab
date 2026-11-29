"""Small invented rows for original equality-correlated benchmark query shapes.

Only data preparation knows query IDs. SQL binding and incremental execution
remain generic. These are correctness witnesses, not standard refresh data.
"""

CORRELATED = {
    "tpch_q2": "benchmark_case/tpch/query/q02_minimum_supplier.sql",
    "tpch_q17": "benchmark_case/tpch/query/q17_small_quantity_order_revenue.sql",
    "tpch_q20": "benchmark_case/tpch/query/q20_potential_part_promotion.sql",
}


def correlated_rows(query, schema, seed):
    rows = {t: [] for t in schema}

    def add(table, **fields):
        if table in rows:
            rows[table].append([fields.get(c) for c in schema[table]])

    if query == "tpch_q17":
        add("part", p_partkey=1, p_brand="Brand#23", p_container="MED BOX")
        add("part", p_partkey=2, p_brand="other", p_container="MED BOX")
        for quantity, price in (("1.00", "7.00"), ("10.00", "70.00"), ("20.00", "140.00")):
            add("lineitem", l_partkey=1, l_quantity=quantity, l_extendedprice=price)
        add("lineitem", l_partkey=2, l_quantity="1.00", l_extendedprice="7.00")
        add("lineitem", l_partkey=None, l_quantity="1.00", l_extendedprice="7.00")
        return rows
    europe = query == "tpch_q2"
    add("region", r_regionkey=1, r_name="EUROPE")
    add("region", r_regionkey=2, r_name="ASIA")
    add("nation", n_nationkey=1, n_regionkey=1, n_name="EU" if europe else "CANADA")
    add("nation", n_nationkey=2, n_regionkey=2, n_name="other")
    for key in (1, 2, 3):
        add(
            "supplier",
            s_suppkey=key,
            s_nationkey=1 if key < 3 else 2,
            s_acctbal=f"{100 + seed + key}.00",
            s_name=f"Supplier {key}",
            s_address=f"Address {key}",
            s_phone="13-000-0000",
            s_comment="synthetic",
        )
    add(
        "part",
        p_partkey=1,
        p_size=15,
        p_type="POLISHED BRASS",
        p_mfgr="Maker",
        p_name="forest green",
    )
    add("part", p_partkey=2, p_size=14, p_type="other", p_mfgr="Maker", p_name="oak")
    for key, cost, available in ((1, "10.00", 15), (2, "20.00", 5), (3, "1.00", 100)):
        add(
            "partsupp",
            ps_partkey=1,
            ps_suppkey=key,
            ps_supplycost=cost,
            ps_availqty=available,
        )
    for supplier, quantity, shipdate in (
        (1, "20.00", "1994-02-01"),
        (1, "100.00", "1993-02-01"),
        (2, "4.00", "1994-02-01"),
        (3, None, "1994-02-01"),
    ):
        add("lineitem", l_partkey=1, l_suppkey=supplier, l_quantity=quantity, l_shipdate=shipdate)
    return rows


def correlated_change(query, state, schema):
    """Remove a minimum, cross AVG's threshold, or remove a last SUM match."""
    from decimal import Decimal

    table = "partsupp" if query == "tpch_q2" else "lineitem"
    columns = list(schema[table])

    def selected(row):
        values = dict(zip(columns, row))
        if query == "tpch_q2":
            return values["ps_suppkey"] == 1
        if query == "tpch_q17":
            return values["l_quantity"] is not None and Decimal(values["l_quantity"]) >= 10
        return values["l_suppkey"] == 1 and values["l_shipdate"] == "1994-02-01"

    return {table: [{"row": row, "weight": -1} for row in state[table] if selected(row)]}
