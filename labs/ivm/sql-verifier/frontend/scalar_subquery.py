"""Lower equality-correlated scalar aggregates to ordinary incremental relations."""

from dataclasses import dataclass

from sqlglot import exp

from ..core import relational as r


@dataclass(frozen=True)
class ScalarAttachment:
    """A single-valued grouped lookup, including its missing-group expression."""

    grouped: r.Rel
    empty: r.Rel
    condition: r.Expr
    marker: str
    value: str
    default: str
    output: str

    def attach(self, outer: r.Rel) -> r.Rel:
        relation = r.Join(outer, self.empty, r.lit(True))
        relation = r.Join(relation, self.grouped, self.condition, kind="left")
        value = r.call(
            "case", r.call("is_null", r.col(self.marker)), r.col(self.default), r.col(self.value)
        )
        return r.Project(
            relation, tuple((c, r.col(c)) for c in outer.schema) + ((self.output, value),)
        )


def correlated_aggregate(binder, statement, outer_scope, ctes, alias):
    """Return an attachment, or None for an uncorrelated subquery.

    Only global aggregates with top-level equality correlation are lowered. Inner
    keys can be deterministic expressions; outer references must not occur in
    aggregate arguments or other clauses. Missing groups use the same expression
    evaluated over an independently empty aggregate, preserving COUNT and CASE.
    """
    if not isinstance(statement, exp.Select):
        return None
    local = _local_scope(binder, statement, ctes)

    def is_outer(column):
        name, table = column.name.lower(), column.table.lower()
        if table:
            return table not in local and table in outer_scope
        return not any(name in cols for cols in local.values()) and any(
            name in cols for cols in outer_scope.values()
        )

    if not any(
        is_outer(c)
        for c in statement.find_all(exp.Column)
        if c.find_ancestor(exp.Select) is statement
    ):
        return None
    if any(isinstance(n, (exp.Subquery, exp.Select)) for n in list(statement.walk())[1:]):
        raise ValueError("nested correlated scalar queries require further decorrelation")
    if len(statement.expressions) != 1 or any(
        statement.args.get(k)
        for k in ("group", "having", "limit", "offset", "order", "distinct", "with")
    ):
        raise ValueError("correlated scalar subquery requires one global aggregate expression")
    expression = statement.expressions[0]
    expression = expression.this if isinstance(expression, exp.Alias) else expression
    if not any(isinstance(n, exp.AggFunc) for n in expression.walk()) or any(
        isinstance(n, exp.Window) for n in expression.walk()
    ):
        raise ValueError("correlated scalar subquery requires a global aggregate")
    where = statement.args.get("where")
    predicates = _conjuncts(where.this) if where else []
    independent, keys, conditions = [], [], []
    removed = set()
    for predicate in predicates:
        if not any(is_outer(c) for c in predicate.find_all(exp.Column)):
            independent.append(predicate)
            continue
        if not isinstance(predicate, exp.EQ):
            raise ValueError("correlated scalar predicates require top-level equality keys")
        left, right = predicate.this, predicate.expression
        if _outer_only(right, is_outer):
            left, right = right, left
        if (
            not _outer_only(left, is_outer)
            or not list(right.find_all(exp.Column))
            or any(is_outer(c) for c in right.find_all(exp.Column))
        ):
            raise ValueError("correlated scalar equality must separate inner and outer expressions")
        key_name = f"{alias}.key{len(keys)}"
        conditions.append(r.call("eq", binder.scalar(left, outer_scope), r.col(key_name)))
        keys.append(right.copy())
        removed.update(id(c) for c in predicate.find_all(exp.Column) if is_outer(c))
    if any(is_outer(c) and id(c) not in removed for c in statement.find_all(exp.Column)):
        raise ValueError("outer references outside scalar WHERE equality keys are unsupported")
    grouped_sql = statement.copy()
    grouped_sql.set("where", exp.Where(this=exp.and_(*independent)) if independent else None)
    grouped_sql.set(
        "expressions",
        [exp.alias_(expression.copy(), "__value"), exp.alias_(exp.Literal.number(1), "__present")]
        + [exp.alias_(key.copy(), f"__key{i}") for i, key in enumerate(keys)],
    )
    grouped_sql.set("group", exp.Group(expressions=keys))
    grouped = binder.query(grouped_sql, ctes)
    names = [alias + ".group_value", alias + ".present"] + [
        f"{alias}.key{i}" for i in range(len(keys))
    ]
    grouped = r.Project(grouped, tuple((n, r.col(c)) for n, c in zip(names, grouped.schema)))
    empty_sql = statement.copy()
    empty_sql.set("expressions", [expression.copy()])
    empty_sql.set("where", exp.Where(this=exp.false()))
    empty = binder.query(empty_sql, ctes)
    default = alias + ".empty_value"
    empty = r.Project(empty, ((default, r.col(empty.schema[0])),))
    return ScalarAttachment(
        grouped, empty, r.conjunction(conditions), names[1], names[0], default, alias + ".value"
    )


def _outer_only(expression, is_outer):
    columns = list(expression.find_all(exp.Column))
    return bool(columns) and all(is_outer(c) for c in columns)


def _conjuncts(expression):
    if isinstance(expression, exp.Paren):
        return _conjuncts(expression.this)
    if isinstance(expression, exp.And):
        return _conjuncts(expression.this) + _conjuncts(expression.expression)
    return [expression]


def _local_scope(binder, statement, ctes):
    # The parent Binder owns WITH ordering and column aliases. Resolve those
    # before classifying unqualified references; nested blocks are classified
    # by their own SelectBinder rather than leaking into this scope.
    ctes = binder._bind_ctes(statement, ctes)
    from_clause = statement.args.get("from")
    sources = [from_clause.this] if from_clause else []
    sources += [j.this for j in statement.args.get("joins", [])]
    result = {}
    for source in sources:
        if isinstance(source, exp.Table):
            name = source.name.lower()
            columns = ctes[name].schema if name in ctes else binder.catalog.get(name, ())
        elif isinstance(source, exp.Subquery):
            columns = binder.query(source.this, ctes).schema
        else:
            columns = ()
        names = source.args.get("alias")
        names = names.args.get("columns") if names else None
        result[source.alias_or_name.lower()] = (
            tuple(n.name.lower() for n in names) if names else tuple(columns)
        )
    return result
