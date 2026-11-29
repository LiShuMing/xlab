"""Bind one SELECT in explicit source, predicate, projection and order phases.

WHERE predicates stay outside outer-join boundaries. Scalar subqueries are
hoisted to cardinality-checked aggregates before the grouping/projection phases.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlglot import exp

from ..core import relational as r
from .scalar_subquery import correlated_aggregate

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .query_binder import Binder


def _split_conjunction(node: exp.Expression) -> list[exp.Expression]:
    return (
        _split_conjunction(node.this) + _split_conjunction(node.expression)
        if isinstance(node, exp.And)
        else [node]
    )


class SelectBinder:
    """Own mutable binding state for exactly one SELECT block.

    The parent Binder owns CTE recursion and the shared fresh-name sequence.
    Sources must all register before scalar subqueries and predicates are bound.
    """

    def __init__(self, binder: Binder, statement: exp.Select, ctes: Mapping[str, r.Rel]):
        self._binder = binder
        self._statement = statement
        self._ctes = ctes
        self._prefix = binder.fresh()
        self._scope: dict[str, dict[str, str]] = {}
        self._scalar_relations: list[r.Rel] = []
        self._correlated_scalars = []
        self._windows: dict[str, r.WindowSpec] = {}

    def bind(self) -> r.Rel:
        """Bind sources before lowering subqueries, predicates and projection."""
        from_clause = self._statement.args.get("from")
        if not from_clause or from_clause.expressions:
            raise ValueError("one FROM relation is required")
        relation = self._bind_source(from_clause.this)
        rights = [self._bind_source(j.this) for j in self._statement.args.get("joins", [])]
        self._hoist_scalar_subqueries()
        for inner in self._scalar_relations:
            relation = r.Join(relation, inner, r.lit(True))
        relation = self._bind_where(relation, rights)
        selected = self._expand_stars(relation)
        relation, items = self._bind_projection(relation, selected)
        distinct = self._statement.args.get("distinct")
        if distinct:
            if distinct.args.get("on"):
                raise ValueError("DISTINCT ON is unsupported")
            relation = r.Distinct(relation)
        return self._bind_order(relation, selected, items)

    def _scalar(self, node, refs=None, aggs=None):
        return self._binder.scalar(node, self._scope, refs, aggs, self._windows)

    def _bind_source(self, table: exp.Expression) -> r.Rel:
        alias = (table.alias_or_name or "").lower()
        if not alias or alias in self._scope:
            raise ValueError("source requires a distinct alias")
        unique = self._binder.fresh()
        if isinstance(table, exp.Table):
            if (
                table.db
                or table.catalog
                or any(v for k, v in table.args.items() if k not in {"this", "alias"})
            ):
                raise ValueError("qualified tables and table modifiers are unsupported")
            name = table.name.lower()
            if name in self._ctes:
                plan = self._ctes[name]
                columns = plan.schema
                plan = r.Project(plan, tuple((unique + "." + c, r.col(c)) for c in columns))
            elif name in self._binder.catalog:
                columns = tuple(self._binder.catalog[name])
                plan = r.Scan(name, columns, unique)
            else:
                raise ValueError("unknown base table or CTE: " + name)
        elif isinstance(table, exp.Subquery):
            plan = self._binder.query(table.this, self._ctes)
            columns = plan.schema
            plan = r.Project(plan, tuple((unique + "." + c, r.col(c)) for c in columns))
        else:
            raise ValueError("unsupported FROM relation: " + type(table).__name__)
        aliases = table.args.get("alias")
        names = aliases.args.get("columns") if aliases else None
        if names:
            if len(names) != len(columns):
                raise ValueError("source column alias count differs")
            logical = [n.name.lower() for n in names]
        else:
            logical = columns
        if len(set(logical)) != len(logical):
            raise ValueError("duplicate source column aliases")
        self._scope[alias] = dict(zip(logical, plan.schema))
        return plan

    def _hoist_scalar_subqueries(self):
        # Even an empty subquery contributes one NULL; single_value also enforces
        # the scalar cardinality contract without delegating execution to DuckDB.
        self._statement = self._statement.copy()
        for key in ("expressions", "where", "having", "group", "order"):
            value = self._statement.args.get(key)
            if isinstance(value, list):
                self._statement.set(key, [self._rewrite_scalar(v) for v in value])
            elif value is not None:
                self._statement.set(key, self._rewrite_scalar(value))

    def _rewrite_scalar(self, node):
        if isinstance(node, exp.Subquery):
            alias = "__scalar" + self._binder.fresh()
            attachment = correlated_aggregate(
                self._binder, node.this, self._scope, self._ctes, alias
            )
            if attachment is not None:
                self._scope[alias] = {"value": attachment.output}
                self._correlated_scalars.append(attachment)
                return exp.column("value", alias)
            inner = self._binder.query(node.this, self._ctes)
            if len(inner.schema) != 1:
                raise ValueError("scalar subquery must return one column")
            inner = r.Aggregate(
                inner, (), (r.Agg("single_value", r.col(inner.schema[0]), alias + ".value"),)
            )
            self._scope[alias] = {"value": alias + ".value"}
            self._scalar_relations.append(inner)
            return exp.column("value", alias)
        if isinstance(node, (exp.Exists, exp.Select)):
            return node.copy()
        copy = node.copy()
        for key, value in node.args.items():
            if isinstance(node, exp.In) and key == "query":
                continue
            if isinstance(value, exp.Expression):
                copy.set(key, self._rewrite_scalar(value))
            elif isinstance(value, list):
                copy.set(
                    key,
                    [
                        self._rewrite_scalar(v) if isinstance(v, exp.Expression) else v
                        for v in value
                    ],
                )
        return copy

    def _bind_where(self, relation, rights):
        joins = self._statement.args.get("joins", [])
        where_nodes = (
            _split_conjunction(self._statement.args["where"].this)
            if self._statement.args.get("where")
            else []
        )
        subqueries, ordinary = [], []
        for node in where_nodes:
            target = node.this if isinstance(node, exp.Not) else node
            if (
                isinstance(target, exp.Exists)
                or isinstance(target, exp.In)
                and target.args.get("query")
            ):
                subqueries.append((target, isinstance(node, exp.Not)))
            else:
                ordinary.append(node)
        pending = [self._scalar(node) for node in ordinary]
        outer = any(j.side or j.kind in {"SEMI", "ANTI"} for j in joins)
        for join, right in zip(joins, rights):
            relation, pending = self._bind_join(relation, join, right, pending, outer)
        for attachment in self._correlated_scalars:
            relation = attachment.attach(relation)
        for target, negative in subqueries:
            if isinstance(target, exp.In):
                relation = self._bind_in_subquery(relation, target, negative)
            else:
                relation = self._binder.exists_join(
                    relation, target.this, negative, self._scope, self._ctes
                )
        if pending:
            relation = r.Filter(relation, r.conjunction(pending))
        return relation

    def _bind_join(self, relation, join, right, pending, outer):
        if join.args.get("using") or join.args.get("method"):
            raise ValueError("JOIN USING/NATURAL/ASOF is unsupported")
        kind = join.side.lower() or join.kind.lower() or "inner"
        if kind == "outer":
            kind = "inner"
        if kind not in {"inner", "cross", "left", "right", "full", "semi", "anti"}:
            raise ValueError("unsupported join kind")
        on = self._scalar(join.args["on"]) if join.args.get("on") else r.lit(True)
        # Moving a WHERE equality across an outer join would change NULL rows.
        if kind in {"inner", "cross"} and not outer:
            crossing = [
                p
                for p in pending
                if p.op == "eq"
                and p.args[0].refs
                and p.args[1].refs
                and (
                    (p.args[0].refs <= set(relation.schema) and p.args[1].refs <= set(right.schema))
                    or (
                        p.args[1].refs <= set(relation.schema)
                        and p.args[0].refs <= set(right.schema)
                    )
                )
            ]
            on = r.conjunction((on, *crossing))
            pending = [p for p in pending if p not in crossing]
        if kind == "right":
            relation = r.Join(right, relation, on, kind="left")
        else:
            relation = r.Join(relation, right, on, kind="inner" if kind == "cross" else kind)
        return relation, pending

    def _bind_in_subquery(self, relation, target, negative):
        inner = self._binder.query(target.args["query"], self._ctes)
        if len(inner.schema) != 1:
            raise ValueError("IN subquery must return one column")
        alias = self._binder.fresh()
        inner = r.Project(inner, ((alias, r.col(inner.schema[0])),))
        value, key = self._scalar(target.this), r.col(alias)
        condition = r.call("eq", value, key)
        if negative:
            condition = r.call(
                "or",
                condition,
                r.call("or", r.call("is_null", value), r.call("is_null", key)),
            )
        relation = r.Join(relation, inner, condition, kind="anti" if negative else "semi")
        return relation

    def _expand_stars(self, relation: r.Rel) -> list[exp.Expression]:
        selected = []
        for item in self._statement.expressions:
            if (
                isinstance(item, exp.Star)
                or isinstance(item, exp.Column)
                and isinstance(item.this, exp.Star)
            ):
                if (
                    any(item.this.args.values())
                    if isinstance(item, exp.Column)
                    else any(item.args.values())
                ):
                    raise ValueError("star modifiers are unsupported")
                aliases = (
                    [item.table.lower()]
                    if isinstance(item, exp.Column)
                    else [a for a in self._scope if not a.startswith("__scalar")]
                )
                for alias in aliases:
                    if alias not in self._scope:
                        raise ValueError("unknown star qualifier")
                    selected.extend(
                        exp.column(c, alias)
                        for c in self._scope[alias]
                        if self._scope[alias][c] in relation.schema
                    )
            else:
                selected.append(item)
        return selected

    def _bind_groups(self, selected, resolve_alias):
        group = self._statement.args.get("group")
        if group and any(v for k, v in group.args.items() if k != "expressions"):
            raise ValueError("unsupported GROUP BY modifier")
        group_nodes = []
        for node in group.expressions if group else []:
            if isinstance(node, exp.Literal) and node.is_int:
                i = int(node.this)
                if not 1 <= i <= len(selected):
                    raise ValueError("GROUP BY position outside SELECT")
                node = selected[i - 1]
                node = node.this if isinstance(node, exp.Alias) else node
            group_nodes.append(resolve_alias(node))
        groups = tuple(
            (f"{self._prefix}_group_{i}", self._scalar(node)) for i, node in enumerate(group_nodes)
        )
        having = self._statement.args.get("having")
        has_agg = any(
            isinstance(n, exp.AggFunc) and not isinstance(n.parent, exp.Window)
            for item in [*selected, *([having] if having else [])]
            for n in item.walk()
        )
        global_group = group is not None and not group_nodes
        refs = (
            {node.sql(dialect="duckdb"): name for node, (name, _) in zip(group_nodes, groups)}
            if groups or has_agg or global_group
            else None
        )
        return groups, has_agg, global_group, refs

    def _bind_projection(self, relation, selected):
        having = self._statement.args.get("having")
        aliases = {
            item.alias.lower(): item.this for item in selected if isinstance(item, exp.Alias)
        }

        def resolve_alias(node):
            return (
                aliases.get(node.name.lower(), node)
                if isinstance(node, exp.Column) and not node.table
                else node
            )

        groups, has_agg, global_group, refs = self._bind_groups(selected, resolve_alias)
        aggregates, items = {}, []
        for i, item in enumerate(selected):
            expression = item.this if isinstance(item, exp.Alias) else item
            name = item.alias or (
                expression.name if isinstance(expression, exp.Column) else f"expr_{i + 1}"
            )
            items.append(
                (name.lower(), self._scalar(expression, refs, aggregates if has_agg else None))
            )
        predicate = None
        if having:
            node = having.this.transform(
                lambda n: resolve_alias(n).copy() if resolve_alias(n) is not n else n
            )
            predicate = self._scalar(node, refs, aggregates)
        if groups or has_agg or global_group:
            relation = r.Aggregate(relation, groups, tuple(aggregates.values()))
            required = set().union(
                *(e.refs for _, e in items), predicate.refs if predicate else set()
            )
            for inner in self._scalar_relations:
                if required & set(inner.schema):
                    relation = r.Join(relation, inner, r.lit(True))
        if self._windows:
            relation = r.Window(relation, tuple(self._windows.values()))
        if predicate:
            relation = r.Filter(relation, predicate)
        if len({name for name, _ in items}) != len(items):
            raise ValueError("duplicate output names; use distinct aliases")
        relation = r.Project(relation, tuple(items))
        return relation, items

    def _bind_order(self, relation, selected, items):
        orders = []
        expressions = {
            (item.this if isinstance(item, exp.Alias) else item).sql(dialect="duckdb"): name
            for item, (name, _) in zip(selected, items)
        }
        if self._statement.args.get("order"):
            for order in self._statement.args["order"].expressions:
                target = order.this
                if isinstance(target, exp.Literal) and target.is_int:
                    i = int(target.this)
                    if not 1 <= i <= len(items):
                        raise ValueError("ORDER BY position outside SELECT")
                    name = items[i - 1][0]
                elif (
                    isinstance(target, exp.Column)
                    and not target.table
                    and target.name.lower() in relation.schema
                ):
                    name = target.name.lower()
                else:
                    name = expressions.get(target.sql(dialect="duckdb"))
                    if name is None:
                        raise ValueError("ORDER BY must reference a selected expression")
                orders.append(
                    r.Order(
                        r.col(name),
                        bool(order.args.get("desc")),
                        bool(order.args.get("nulls_first")),
                    )
                )

        limit = self._boundary("limit")
        offset = self._boundary("offset") or 0
        if limit is not None or offset or orders:
            if (limit is not None or offset) and not orders:
                raise ValueError("LIMIT/OFFSET requires ORDER BY")
            relation = r.Sort(relation, tuple(orders), limit, offset)
        return relation

    def _boundary(self, key: str) -> int | None:
        clause = self._statement.args.get(key)
        if clause is None:
            return None
        value = clause.expression
        if (
            not isinstance(value, exp.Literal)
            or not value.is_int
            or int(value.this) < 0
            or any(v for k, v in clause.args.items() if k != "expression")
        ):
            raise ValueError("LIMIT/OFFSET requires a nonnegative literal without modifiers")
        return int(value.this)
