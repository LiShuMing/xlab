"""Bounded SQL grouping expansion without query-binding state."""

from sqlglot import exp

_MAX_GROUPING_SETS = 64


def _grouping_sets(group: exp.Group) -> list[list[exp.Expression]]:
    if any(
        v
        for k, v in group.args.items()
        if k not in {"expressions", "rollup", "cube", "grouping_sets"}
    ):
        raise ValueError("unsupported GROUP BY modifier")
    base = list(group.expressions)
    sets = [base]

    def unit(node):
        return list(node.expressions) if isinstance(node, exp.Tuple) else [node]

    for modifier in ("rollup", "cube", "grouping_sets"):
        for entry in group.args.get(modifier, []):
            units = [unit(n) for n in entry.expressions]
            if len(units) > 6:
                raise ValueError("grouping expansion exceeds 64 sets")
            if modifier == "rollup":
                options = [sum(units[:n], []) for n in range(len(units), -1, -1)]
            elif modifier == "cube":
                options = [
                    sum((u for i, u in enumerate(units) if mask & (1 << i)), [])
                    for mask in range(2 ** len(units))
                ]
            else:
                options = units
            sets = [a + b for a in sets for b in options]
            if len(sets) > _MAX_GROUPING_SETS:
                raise ValueError("grouping expansion exceeds 64 sets")
    return sets


def _rewrite_grouping(
    node: exp.Expression, all_groups: set[str], present: set[str]
) -> exp.Expression:
    """Null absent grouping keys while preserving aggregate arguments."""
    if isinstance(node, exp.Anonymous) and node.name.lower() in {
        "grouping",
        "grouping_id",
    }:
        value = 0
        for arg in node.expressions:
            text = arg.sql(dialect="duckdb")
            if text not in all_groups:
                raise ValueError("GROUPING argument must be a grouping expression")
            value = (value << 1) | int(text not in present)
        return exp.Cast(this=exp.Literal.number(value), to=exp.DataType.build("BIGINT"))
    if isinstance(node, exp.AggFunc):
        return node.copy()
    if node.sql(dialect="duckdb") in all_groups - present:
        return exp.Null()
    copy = node.copy()
    for k, v in node.args.items():
        if isinstance(v, exp.Expression):
            copy.set(k, _rewrite_grouping(v, all_groups, present))
        elif isinstance(v, list):
            copy.set(
                k,
                [
                    _rewrite_grouping(x, all_groups, present)
                    if isinstance(x, exp.Expression)
                    else x
                    for x in v
                ],
            )
    return copy


def _grouping_branch(
    statement: exp.Select, nodes: list[exp.Expression], names: list[str], all_groups: set[str]
) -> exp.Select:
    present = {n.sql(dialect="duckdb") for n in nodes}
    branch = statement.copy()
    branch.set("with", None)
    branch.set("group", exp.Group(expressions=[n.copy() for n in nodes]))
    branch.set(
        "expressions",
        [
            exp.alias_(
                _rewrite_grouping(
                    item.this if isinstance(item, exp.Alias) else item, all_groups, present
                ),
                name,
                quoted=True,
            )
            for item, name in zip(statement.expressions, names)
        ],
    )
    if statement.args.get("having"):
        branch.set("having", _rewrite_grouping(statement.args["having"], all_groups, present))
    for k in ("order", "limit", "offset", "distinct"):
        branch.set(k, None)
    return branch


def expand_grouping(statement: exp.Select) -> exp.Select:
    """Expand grouping variants to UNION ALL without mutating the input AST.

    Args:
        statement: SELECT with ROLLUP, CUBE or GROUPING SETS.

    Returns:
        A SELECT over ordinary aggregate branches with outer clauses preserved.

    Raises:
        ValueError: Modifiers/arguments are unsupported or expansion exceeds 64 sets.
    """
    sets = _grouping_sets(statement.args["group"])
    all_groups = {n.sql(dialect="duckdb") for nodes in sets for n in nodes}
    names = []
    for i, item in enumerate(statement.expressions):
        value = item.this if isinstance(item, exp.Alias) else item
        names.append(
            (
                item.alias or (value.name if isinstance(value, exp.Column) else f"expr_{i + 1}")
            ).lower()
        )
    branches = [_grouping_branch(statement, nodes, names, all_groups) for nodes in sets]
    union = branches[0]
    for branch in branches[1:]:
        union = exp.Union(this=union, expression=branch, distinct=False)
    outer = exp.select(*(exp.column(n) for n in names)).from_(
        exp.Subquery(this=union, alias=exp.TableAlias(this=exp.to_identifier("__grouped")))
    )
    mapping = {
        (item.this if isinstance(item, exp.Alias) else item).sql(dialect="duckdb"): name
        for item, name in zip(statement.expressions, names)
    }
    for k in ("order", "limit", "offset", "distinct"):
        value = statement.args.get(k)
        if value:
            outer.set(
                k,
                value.transform(
                    lambda n: (
                        exp.column(mapping[n.sql(dialect="duckdb")])
                        if n.sql(dialect="duckdb") in mapping
                        else n
                    )
                ),
            )
    return outer
