"""Bind query recursion and set operations with compilation-local identities."""

from collections.abc import Mapping, Sequence

from sqlglot import exp

from ..core import relational as r
from ..core.sql_values import bound_type
from .expression_types import SourceTypes, types_of
from .grouping import expand_grouping
from .scalar_binder import ColumnScope, ScalarBinder
from .select_binder import SelectBinder


class Binder:
    """Own query recursion and fresh column identities for one compilation."""

    def __init__(self, catalog: Mapping[str, Sequence[str]], source_types: SourceTypes):
        self.catalog, self.source_types = catalog, source_types
        self.sequence = 0
        self._expressions = ScalarBinder(self.fresh)

    def fresh(self) -> str:
        """Allocate an identity shared by every nested block in this compilation."""
        self.sequence += 1
        return f"__q{self.sequence}"

    def scalar(
        self,
        node: exp.Expression,
        scope: ColumnScope,
        group_refs: Mapping[str, str] | None = None,
        aggregates: dict[str, r.Agg] | None = None,
        windows: dict[str, r.WindowSpec] | None = None,
    ) -> r.Expr:
        """Retain the historical Binder expression-binding entry point."""
        return self._expressions.bind(node, scope, group_refs, aggregates, windows)

    def expand_grouping(self, statement: exp.Select) -> exp.Select:
        """Retain the instance-method calling convention for grouping expansion."""
        return expand_grouping(statement)

    def query(self, statement: exp.Expression, ctes: Mapping[str, r.Rel]) -> r.Rel:
        """Bind a query with a local copy of the visible CTE environment.

        Nested blocks share fresh identities while CTE definitions remain scoped.
        Neither the input SQL AST nor the caller's CTE mapping is rewritten.
        Unsupported clauses and unresolved names raise ValueError.
        """
        if isinstance(statement, exp.Subquery):
            statement = statement.this
        if not isinstance(statement, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
            raise ValueError("unsupported query relation: " + type(statement).__name__)
        ctes = self._bind_ctes(statement, ctes)
        if isinstance(statement, (exp.Union, exp.Intersect, exp.Except)):
            return self._bind_set_operation(statement, ctes)
        group_clause = statement.args.get("group")
        if group_clause and any(v for k, v in group_clause.args.items() if k != "expressions"):
            return self.query(self.expand_grouping(statement), ctes)
        allowed = {
            "expressions",
            "from",
            "joins",
            "where",
            "group",
            "having",
            "distinct",
            "order",
            "limit",
            "offset",
            "with",
        }
        if any(v for k, v in statement.args.items() if k not in allowed):
            raise ValueError("unsupported SELECT clause")
        return SelectBinder(self, statement, ctes).bind()

    def _bind_ctes(self, statement, ctes):
        ctes = dict(ctes)
        with_clause = statement.args.get("with")
        if with_clause:
            if with_clause.args.get("recursive"):
                raise ValueError("recursive CTE is unsupported")
            for entry in with_clause.expressions:
                name = entry.alias.lower()
                plan = self.query(entry.this, ctes)
                names = entry.args["alias"].args.get("columns")
                if names:
                    if len(names) != len(plan.schema):
                        raise ValueError("CTE column alias count differs")
                    plan = r.Project(
                        plan, tuple((n.name.lower(), r.col(c)) for n, c in zip(names, plan.schema))
                    )
                ctes[name] = plan
        return ctes

    def _bind_set_operation(self, statement, ctes):
        if any(
            v
            for k, v in statement.args.items()
            if k not in {"this", "expression", "distinct", "with"}
        ):
            raise ValueError("unsupported UNION modifier; wrap it in a derived table")
        left, right = self.query(statement.this, ctes), self.query(statement.expression, ctes)
        if len(left.schema) != len(right.schema):
            raise ValueError("set operation column count differs")
        left_types = types_of(left, self.source_types)
        right_types = types_of(right, self.source_types)
        common = [
            bound_type("coalesce(a0,a1)", (a, b)) if a != b else a
            for a, b in zip(left_types.values(), right_types.values())
        ]
        left = r.Project(
            left,
            tuple((c, r.call("cast", r.col(c), r.lit(k))) for c, k in zip(left.schema, common)),
        )
        right = r.Project(
            right,
            tuple((c, r.call("cast", r.col(c), r.lit(k))) for c, k in zip(right.schema, common)),
        )
        return r.Union(
            left,
            right,
            all=statement.args.get("distinct") is False,
            operation=type(statement).__name__.lower(),
        )

    def exists_join(self, outer, statement, negative, outer_scope, ctes):
        if isinstance(statement, exp.Subquery):
            statement = statement.this
        if not isinstance(statement, exp.Select):
            raise ValueError("EXISTS requires a SELECT")
        # Establish local source names before deciding whether a column is correlated.
        local = {}
        from_clause = statement.args.get("from")
        sources = [from_clause.this] if from_clause else []
        sources += [j.this for j in statement.args.get("joins", [])]
        for table in sources:
            if isinstance(table, exp.Table):
                name = table.name.lower()
                columns = ctes[name].schema if name in ctes else self.catalog.get(name)
            elif isinstance(table, exp.Subquery):
                columns = self.query(table.this, ctes).schema
            else:
                columns = None
            if columns is None:
                raise ValueError("unknown EXISTS source")
            local[table.alias_or_name.lower()] = tuple(columns)

        def correlated(column):
            if column.table:
                return column.table.lower() not in local and column.table.lower() in outer_scope
            return not any(column.name.lower() in cols for cols in local.values()) and any(
                column.name.lower() in cols for cols in outer_scope.values()
            )

        def split(node):
            return (
                split(node.this) + split(node.expression) if isinstance(node, exp.And) else [node]
            )

        predicates = split(statement.args["where"].this) if statement.args.get("where") else []
        correlated_nodes = [
            p for p in predicates if any(correlated(c) for c in p.find_all(exp.Column))
        ]
        if not correlated_nodes:
            inner = self.query(statement, ctes)
            unique = self.fresh()
            inner = r.Project(
                inner, tuple((f"{unique}.{i}", r.col(c)) for i, c in enumerate(inner.schema))
            )
            return r.Join(outer, inner, r.lit(True), kind="anti" if negative else "semi")
        if any(
            statement.args.get(k) for k in ("group", "having", "limit", "offset", "qualify")
        ) or any(isinstance(n, exp.AggFunc) for item in statement.expressions for n in item.walk()):
            raise ValueError("correlated EXISTS aggregation/limit requires further decorrelation")
        pairs = [(alias, c) for alias, columns in local.items() for c in columns]
        inner_sql = statement.copy()
        inner_sql.set(
            "expressions",
            [exp.alias_(exp.column(c, a), f"__inner_{i}") for i, (a, c) in enumerate(pairs)],
        )
        independent = [p for p in predicates if p not in correlated_nodes]
        inner_sql.set("where", exp.Where(this=exp.and_(*independent)) if independent else None)
        inner_sql.set("order", None)
        inner = self.query(inner_sql, ctes)
        unique = self.fresh()
        names = [f"{unique}.{i}" for i in range(len(pairs))]
        inner = r.Project(inner, tuple((name, r.col(c)) for name, c in zip(names, inner.schema)))
        combined = {a: dict(cols) for a, cols in outer_scope.items() if a not in local}
        combined.update({a: {} for a in local})
        for (a, c), name in zip(pairs, names):
            combined[a][c] = name
        condition = r.conjunction(self.scalar(node, combined) for node in correlated_nodes)
        return r.Join(outer, inner, condition, kind="anti" if negative else "semi")
