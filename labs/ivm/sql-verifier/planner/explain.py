"""Human-readable text EXPLAIN and observability for DBSP incremental plans."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal

from ..core import relational as r
from ..engine.backend import equality_keys
from .cost_model import DBSPCostEstimator
from .optimizer import TableStats

_BINARY_SYMBOLS = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "div": "/",
    "eq": "=",
    "ne": "<>",
    "lt": "<",
    "le": "<=",
    "gt": ">",
    "ge": ">=",
    "and": "AND",
    "or": "OR",
    "like": "LIKE",
    "concat": "||",
    "null_eq": "IS NOT DISTINCT FROM",
}

PRESET_SCHEMAS: dict[str, tuple[dict[str, dict[str, str]], dict[str, TableStats]]] = {
    "tpch": (
        {
            "lineitem": {
                "l_orderkey": "BIGINT",
                "l_partkey": "BIGINT",
                "l_suppkey": "BIGINT",
                "l_linenumber": "BIGINT",
                "l_quantity": "DECIMAL(15,2)",
                "l_extendedprice": "DECIMAL(15,2)",
                "l_discount": "DECIMAL(15,2)",
                "l_tax": "DECIMAL(15,2)",
                "l_returnflag": "VARCHAR",
                "l_linestatus": "VARCHAR",
                "l_shipdate": "DATE",
                "l_commitdate": "DATE",
                "l_receiptdate": "DATE",
                "l_shipinstruct": "VARCHAR",
                "l_shipmode": "VARCHAR",
                "l_comment": "VARCHAR",
            },
            "orders": {
                "o_orderkey": "BIGINT",
                "o_custkey": "BIGINT",
                "o_orderstatus": "VARCHAR",
                "o_totalprice": "DECIMAL(15,2)",
                "o_orderdate": "DATE",
                "o_orderpriority": "VARCHAR",
                "o_clerk": "VARCHAR",
                "o_shippriority": "BIGINT",
                "o_comment": "VARCHAR",
            },
            "customer": {
                "c_custkey": "BIGINT",
                "c_name": "VARCHAR",
                "c_address": "VARCHAR",
                "c_nationkey": "BIGINT",
                "c_phone": "VARCHAR",
                "c_acctbal": "DECIMAL(15,2)",
                "c_mktsegment": "VARCHAR",
                "c_comment": "VARCHAR",
            },
            "part": {
                "p_partkey": "BIGINT",
                "p_name": "VARCHAR",
                "p_mfgr": "VARCHAR",
                "p_brand": "VARCHAR",
                "p_type": "VARCHAR",
                "p_size": "BIGINT",
                "p_container": "VARCHAR",
                "p_retailprice": "DECIMAL(15,2)",
                "p_comment": "VARCHAR",
            },
            "partsupp": {
                "ps_partkey": "BIGINT",
                "ps_suppkey": "BIGINT",
                "ps_availqty": "BIGINT",
                "ps_supplycost": "DECIMAL(15,2)",
                "ps_comment": "VARCHAR",
            },
            "supplier": {
                "s_suppkey": "BIGINT",
                "s_name": "VARCHAR",
                "s_address": "VARCHAR",
                "s_nationkey": "BIGINT",
                "s_phone": "VARCHAR",
                "s_acctbal": "DECIMAL(15,2)",
                "s_comment": "VARCHAR",
            },
            "nation": {
                "n_nationkey": "BIGINT",
                "n_name": "VARCHAR",
                "n_regionkey": "BIGINT",
                "n_comment": "VARCHAR",
            },
            "region": {
                "r_regionkey": "BIGINT",
                "r_name": "VARCHAR",
                "r_comment": "VARCHAR",
            },
        },
        {
            "lineitem": TableStats(
                6_001_215,
                {
                    "l_orderkey": 1_500_000,
                    "l_partkey": 200_000,
                    "l_suppkey": 10_000,
                    "l_returnflag": 3,
                    "l_linestatus": 2,
                    "l_shipdate": 2_526,
                },
                change_rate=0.001,
            ),
            "orders": TableStats(
                1_500_000,
                {
                    "o_orderkey": 1_500_000,
                    "o_custkey": 100_000,
                    "o_orderdate": 2_406,
                    "o_orderpriority": 5,
                },
                change_rate=0.001,
            ),
            "partsupp": TableStats(
                800_000,
                {"ps_partkey": 200_000, "ps_suppkey": 10_000},
                change_rate=0.001,
            ),
            "part": TableStats(
                200_000,
                {"p_partkey": 200_000, "p_size": 50, "p_brand": 25, "p_type": 150},
                change_rate=0.0005,
            ),
            "customer": TableStats(
                150_000,
                {"c_custkey": 150_000, "c_nationkey": 25, "c_mktsegment": 5},
                change_rate=0.0005,
            ),
            "supplier": TableStats(
                10_000,
                {"s_suppkey": 10_000, "s_nationkey": 25},
                change_rate=0.0005,
            ),
            "nation": TableStats(25, {"n_nationkey": 25, "n_regionkey": 5, "n_name": 25}, 0.0001),
            "region": TableStats(5, {"r_regionkey": 5, "r_name": 5}, 0.0001),
        },
    ),
    "tpcds": (
        {
            "store_sales": {
                "ss_sold_date_sk": "BIGINT",
                "ss_sold_time_sk": "BIGINT",
                "ss_item_sk": "BIGINT",
                "ss_customer_sk": "BIGINT",
                "ss_cdemo_sk": "BIGINT",
                "ss_hdemo_sk": "BIGINT",
                "ss_addr_sk": "BIGINT",
                "ss_store_sk": "BIGINT",
                "ss_promo_sk": "BIGINT",
                "ss_ticket_number": "BIGINT",
                "ss_quantity": "BIGINT",
                "ss_list_price": "DECIMAL(7,2)",
                "ss_sales_price": "DECIMAL(7,2)",
                "ss_ext_sales_price": "DECIMAL(7,2)",
                "ss_coupon_amt": "DECIMAL(7,2)",
                "ss_net_profit": "DECIMAL(7,2)",
            },
            "web_sales": {
                "ws_sold_date_sk": "BIGINT",
                "ws_item_sk": "BIGINT",
                "ws_bill_customer_sk": "BIGINT",
                "ws_ext_sales_price": "DECIMAL(7,2)",
                "ws_net_profit": "DECIMAL(7,2)",
            },
            "catalog_sales": {
                "cs_sold_date_sk": "BIGINT",
                "cs_item_sk": "BIGINT",
                "cs_bill_customer_sk": "BIGINT",
                "cs_ext_sales_price": "DECIMAL(7,2)",
                "cs_net_profit": "DECIMAL(7,2)",
            },
            "date_dim": {
                "d_date_sk": "BIGINT",
                "d_date": "DATE",
                "d_month_seq": "BIGINT",
                "d_year": "BIGINT",
                "d_moy": "BIGINT",
                "d_qoy": "BIGINT",
            },
            "item": {
                "i_item_sk": "BIGINT",
                "i_item_id": "VARCHAR",
                "i_item_desc": "VARCHAR",
                "i_current_price": "DECIMAL(7,2)",
                "i_brand_id": "BIGINT",
                "i_brand": "VARCHAR",
                "i_class_id": "BIGINT",
                "i_class": "VARCHAR",
                "i_category_id": "BIGINT",
                "i_category": "VARCHAR",
                "i_manufact_id": "BIGINT",
                "i_manager_id": "BIGINT",
            },
            "store": {
                "s_store_sk": "BIGINT",
                "s_store_id": "VARCHAR",
                "s_store_name": "VARCHAR",
                "s_state": "VARCHAR",
            },
            "customer": {
                "c_customer_sk": "BIGINT",
                "c_customer_id": "VARCHAR",
                "c_current_addr_sk": "BIGINT",
                "c_current_cdemo_sk": "BIGINT",
            },
            "customer_demographics": {
                "cd_demo_sk": "BIGINT",
                "cd_gender": "VARCHAR",
                "cd_marital_status": "VARCHAR",
                "cd_education_status": "VARCHAR",
            },
            "household_demographics": {
                "hd_demo_sk": "BIGINT",
                "hd_dep_count": "BIGINT",
                "hd_vehicle_count": "BIGINT",
            },
            "time_dim": {
                "t_time_sk": "BIGINT",
                "t_hour": "BIGINT",
                "t_minute": "BIGINT",
            },
            "promotion": {
                "p_promo_sk": "BIGINT",
                "p_channel_email": "VARCHAR",
                "p_channel_event": "VARCHAR",
            },
        },
        {
            "store_sales": TableStats(
                2_880_404,
                {
                    "ss_sold_date_sk": 1_823,
                    "ss_item_sk": 18_000,
                    "ss_customer_sk": 100_000,
                    "ss_store_sk": 12,
                    "ss_hdemo_sk": 7_200,
                    "ss_sold_time_sk": 86_400,
                },
                change_rate=0.001,
            ),
            "web_sales": TableStats(
                719_384,
                {"ws_sold_date_sk": 1_823, "ws_item_sk": 18_000, "ws_bill_customer_sk": 100_000},
                change_rate=0.001,
            ),
            "catalog_sales": TableStats(
                1_441_548,
                {"cs_sold_date_sk": 1_823, "cs_item_sk": 18_000, "cs_bill_customer_sk": 100_000},
                change_rate=0.001,
            ),
            "date_dim": TableStats(
                73_049,
                {"d_date_sk": 73_049, "d_year": 200, "d_moy": 12, "d_month_seq": 2_400},
                change_rate=0.0001,
            ),
            "item": TableStats(
                18_000,
                {
                    "i_item_sk": 18_000,
                    "i_brand_id": 1_000,
                    "i_manufact_id": 1_000,
                    "i_manager_id": 100,
                    "i_category": 10,
                    "i_class": 100,
                },
                change_rate=0.0005,
            ),
            "customer": TableStats(100_000, {"c_customer_sk": 100_000}, 0.0005),
            "customer_demographics": TableStats(1_920_800, {"cd_demo_sk": 1_920_800}, 0.0001),
            "household_demographics": TableStats(
                7_200, {"hd_demo_sk": 7_200, "hd_dep_count": 10}, 0.0001
            ),
            "time_dim": TableStats(
                86_400, {"t_time_sk": 86_400, "t_hour": 24, "t_minute": 60}, 0.0001
            ),
            "store": TableStats(12, {"s_store_sk": 12, "s_store_name": 12}, 0.0001),
            "promotion": TableStats(300, {"p_promo_sk": 300}, 0.0005),
        },
    ),
}


def _truncate(text: str, limit: int = 96) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _fmt_num(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1_000:.1f}K"
    if abs(value - round(value)) < 1e-6 and abs(value) < 10_000:
        return str(int(round(value)))
    return f"{value:.2f}"


def format_expr(expr: r.Expr) -> str:
    """Render a bound relational expression as compact SQL-like text."""
    op = expr.op
    if op == "col":
        return str(expr.value)
    if op == "lit":
        value = expr.value
        if value is None:
            return "NULL"
        if type(value) is bool:
            return "TRUE" if value else "FALSE"
        if type(value) is datetime:
            return f"TIMESTAMP '{value.isoformat()}'"
        if type(value) is date:
            return f"DATE '{value.isoformat()}'"
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, str):
            return repr(value)
        return str(value)
    if op in _BINARY_SYMBOLS:
        left, right = format_expr(expr.args[0]), format_expr(expr.args[1])
        return f"({left} {_BINARY_SYMBOLS[op]} {right})"
    if op == "not":
        return f"NOT {format_expr(expr.args[0])}"
    if op == "neg":
        return f"-{format_expr(expr.args[0])}"
    if op == "is_null":
        return f"{format_expr(expr.args[0])} IS NULL"
    if op == "is_not_null":
        return f"{format_expr(expr.args[0])} IS NOT NULL"
    if op == "case":
        return (
            f"CASE WHEN {format_expr(expr.args[0])} "
            f"THEN {format_expr(expr.args[1])} ELSE {format_expr(expr.args[2])} END"
        )
    if op == "coalesce":
        return f"COALESCE({format_expr(expr.args[0])}, {format_expr(expr.args[1])})"
    if op == "cast":
        return f"CAST({format_expr(expr.args[0])} AS {expr.args[1].value})"
    if op == "extract":
        return f"EXTRACT({str(expr.args[0].value).upper()} FROM {format_expr(expr.args[1])})"
    args = ", ".join(format_expr(arg) for arg in expr.args)
    return f"{op.upper()}({args})"


def _format_agg(agg: r.Agg) -> str:
    distinct = "DISTINCT " if agg.distinct else ""
    arg = "*" if agg.argument is None else format_expr(agg.argument)
    return f"{agg.function.upper()}({distinct}{arg}) AS {agg.alias}"


def _format_order(order: r.Order) -> str:
    direction = "DESC" if order.descending else "ASC"
    nulls = (
        ""
        if order.nulls_first is None
        else (" NULLS FIRST" if order.nulls_first else " NULLS LAST")
    )
    return f"{format_expr(order.expression)} {direction}{nulls}"


def _node_label(
    node: r.Rel,
    aggregate_algorithms: Mapping[r.Aggregate, str],
) -> tuple[str, str]:
    """Return (operator_summary, incremental_state_tag) for one relational node."""
    if isinstance(node, r.Scan):
        alias = f" AS {node.alias}" if node.alias and node.alias != node.table else ""
        return f"SourceScan({node.table}{alias}, cols={len(node.columns)})", "state:source_bag O(Δ)"
    if isinstance(node, r.Filter):
        pred = _truncate(format_expr(node.predicate), 84)
        return f"IncrementalFilter(pred={pred})", "stateless O(Δ)"
    if isinstance(node, r.Project):
        names = ", ".join(name for name, _ in node.items[:4])
        if len(node.items) > 4:
            names += f", ...+{len(node.items) - 4}"
        return f"IncrementalProject(cols={len(node.items)}: [{names}])", "stateless O(Δ)"
    if isinstance(node, r.Join):
        keys, residual = equality_keys(node)
        algorithm = node.algorithm
        if algorithm == "logical":
            algorithm = "indexed" if keys else "nested_loop"
        parts = []
        if keys:
            key_text = ", ".join(f"{format_expr(a)}={format_expr(b)}" for a, b in keys)
            parts.append(f"keys=[{_truncate(key_text, 64)}]")
        non_trivial = [expr for expr in residual if expr != r.lit(True)]
        if non_trivial:
            res_text = ", ".join(format_expr(expr) for expr in non_trivial)
            parts.append(f"residual=[{_truncate(res_text, 64)}]")
        detail = ", ".join(parts) if parts else "cross"
        if algorithm == "indexed" and node.kind == "inner":
            tag = "state:keyed_indexes O(Δ)"
        elif algorithm == "indexed":
            tag = "state:keyed_partition_rescan"
        else:
            tag = "state:full_trace_scan O(Δ·N)"
        return f"IncrementalJoin[{node.kind}, {algorithm}]({detail})", tag
    if isinstance(node, r.Aggregate):
        algo = aggregate_algorithms.get(node, "group_rescan")
        groups = ", ".join(name for name, _ in node.groups[:4])
        if len(node.groups) > 4:
            groups += f", ...+{len(node.groups) - 4}"
        aggs = ", ".join(_format_agg(agg) for agg in node.aggregates[:4])
        if len(node.aggregates) > 4:
            aggs += f", ...+{len(node.aggregates) - 4}"
        group_part = f"group=[{groups}], " if node.groups else "global, "
        if algo == "retractable_exact":
            name, tag = "RetractableAggregate[retractable_exact]", "state:group_accumulators O(Δ)"
        elif algo == "retractable_extrema":
            name = "RetractableAggregate[retractable_extrema]"
            tag = "state:group_extrema_heap O(Δ log D)"
        else:
            name, tag = "GroupRescanAggregate[group_rescan]", "state:group_trace_rescan O(Δ·G)"
        return f"{name}({group_part}aggs=[{_truncate(aggs, 72)}])", tag
    if isinstance(node, r.Distinct):
        return "IncrementalDistinct()", "state:multiplicity_bag O(Δ)"
    if isinstance(node, r.Union):
        if node.operation == "union" and node.all:
            return "IncrementalUnionAll()", "stateless O(Δ)"
        suffix = "_all" if node.all else ""
        return f"IncrementalSetOp[{node.operation}{suffix}]()", "state:input_bags O(Δ)"
    if isinstance(node, r.Window):
        specs = ", ".join(f"{w.function.upper()}({w.frame}) AS {w.alias}" for w in node.windows[:3])
        if len(node.windows) > 3:
            specs += f", ...+{len(node.windows) - 3}"
        return f"WindowPartitionRescan([{specs}])", "state:partition_trace"
    if isinstance(node, r.Sort):
        orders = ", ".join(_format_order(order) for order in node.orders[:3])
        if len(node.orders) > 3:
            orders += f", ...+{len(node.orders) - 3}"
        if node.limit is not None or node.offset:
            return (
                f"TopKPartitionRescan(limit={node.limit}, offset={node.offset}, order=[{orders}])",
                "state:partition_trace",
            )
        return f"RootOrderRender(order=[{orders}])", "order_only"
    return f"Unknown({type(node).__name__})", "unknown"


def format_plan(
    plan: r.Rel,
    aggregate_algorithms: Mapping[r.Aggregate, str] | None = None,
    estimator: DBSPCostEstimator | None = None,
) -> str:
    """Render a relational plan as an indented text tree with incremental annotations."""
    algorithms = aggregate_algorithms or {}
    lines: list[str] = []

    def visit(node: r.Rel, prefix: str, connector: str) -> None:
        label, state_tag = _node_label(node, algorithms)
        est_suffix = ""
        if estimator is not None:
            est = estimator.estimate_plan(node, algorithms)
            est_suffix = (
                f"  est(rows={_fmt_num(est.rows)}, maint={_fmt_num(est.cost.maintenance)}, "
                f"state={_fmt_num(est.cost.state)})"
            )
        lines.append(f"{prefix}{connector}{label}  [{state_tag}]{est_suffix}")
        kids = r.children(node)
        child_prefix = prefix + ("   " if connector == "└─ " else "│  " if connector else "")
        for idx, child in enumerate(kids):
            is_last = idx == len(kids) - 1
            visit(child, child_prefix, "└─ " if is_last else "├─ ")

    visit(plan, "", "")
    return "\n".join(lines)


def format_explain(
    plan: r.Rel,
    aggregate_algorithms: Mapping[r.Aggregate, str],
    explain_meta: Mapping[str, object],
    estimator: DBSPCostEstimator | None = None,
    original_plan: r.Rel | None = None,
    verbose: bool = False,
) -> str:
    """Format a complete text EXPLAIN report with Cascades observability metadata."""
    agg_counts: dict[str, int] = {}
    for algo in aggregate_algorithms.values():
        agg_counts[algo] = agg_counts.get(algo, 0) + 1
    agg_summary = (
        ", ".join(f"{algo}={count}" for algo, count in sorted(agg_counts.items()))
        if agg_counts
        else "none"
    )
    orig = explain_meta["original_cost"]
    sel = explain_meta["cost"]
    lines = [
        f"DBSP Incremental Plan ({explain_meta['planner']} / Convention.{explain_meta['convention']})",
        f"Memo: {explain_meta['memo_groups']} groups | "
        f"Rewrites: {explain_meta.get('normalized_candidates', 0)} | "
        f"Join reorders: {explain_meta.get('join_reorder_candidates', 0)} | "
        f"Aggregates: {agg_summary}",
        "Estimated work (not ms): "
        f"original(boot={_fmt_num(orig['bootstrap'])}, maint={_fmt_num(orig['maintenance'])}, "
        f"state={_fmt_num(orig['state'])}, score={_fmt_num(orig['score'])}) -> "
        f"selected(boot={_fmt_num(sel['bootstrap'])}, maint={_fmt_num(sel['maintenance'])}, "
        f"state={_fmt_num(sel['state'])}, score={_fmt_num(sel['score'])})",
        "",
        "Selected Incremental Plan:",
        format_plan(plan, aggregate_algorithms=aggregate_algorithms, estimator=estimator),
    ]
    if verbose:
        if original_plan is not None:
            lines.extend(
                [
                    "",
                    "Original Logical Plan:",
                    format_plan(original_plan, aggregate_algorithms={}, estimator=estimator),
                ]
            )
        rules = explain_meta.get("rules", [])
        lines.extend(["", f"Cascades Rule Firings ({len(rules)}):"])
        for idx, (rule_name, rel_name) in enumerate(rules[:40], 1):
            lines.append(f"  {idx:02d}. {rule_name} -> {rel_name}")
        if len(rules) > 40:
            lines.append(f"  ... ({len(rules) - 40} more)")
    return "\n".join(lines)


def explain_sql(
    sql: str,
    catalog: Mapping[str, list[str] | tuple[str, ...]],
    types: Mapping[str, Mapping[str, str]],
    stats: Mapping[str, TableStats] | None = None,
    budget: int = 2000,
    verbose: bool = False,
):
    """Parse, plan via Cascades, and render a text EXPLAIN for one SQL statement."""
    from ..duckdb_frontend import parse
    from .cascades_backend import plan_circuit

    logical, _ = parse(sql, catalog, types)
    effective_stats = (
        dict(stats) if stats is not None else {table: TableStats(1000) for table in catalog}
    )
    planned = plan_circuit(
        logical,
        effective_stats,
        budget=budget,
        source_types=types,
        incremental_aggregates=True,
    )
    estimator = DBSPCostEstimator(effective_stats)
    text = format_explain(
        planned.plan,
        planned.aggregate_algorithms,
        planned.explain,
        estimator=estimator,
        original_plan=logical,
        verbose=verbose,
    )
    return text, planned
