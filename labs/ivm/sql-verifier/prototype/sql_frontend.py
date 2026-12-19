"""A bounded, query-independent SELECT frontend for the Python relational IR.

Supported: named scans/aliases, comma and INNER joins, scalar arithmetic and
comparisons, SQL Boolean/NULL predicates, five aggregates (including DISTINCT),
GROUP BY, SELECT DISTINCT, output ORDER BY and LIMIT/OFFSET. Date literals and
constant day/month/year intervals are folded before planning. Subqueries,
windows, CTEs, outer joins, HAVING and scalar SQL functions are rejected.

Identifiers are case-insensitive. Output aliases default to a bare column name
or ``expr_N``; duplicate output names require explicit unique aliases. ORDER BY
may reference an output alias, ordinal, selected expression, or an expression
built from selected outputs. It cannot access an unselected source column.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

if __package__:
    from .relational import (
        Agg,
        Aggregate,
        Distinct,
        Filter,
        Join,
        Order,
        Project,
        Scan,
        Sort,
        call,
        col,
        lit,
    )
else:
    from relational import (
        Agg,
        Aggregate,
        Distinct,
        Filter,
        Join,
        Order,
        Project,
        Scan,
        Sort,
        call,
        col,
        lit,
    )


class SQLParseError(ValueError):
    """Invalid or unsupported SQL, rejected before an execution circuit exists."""


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    position: int


@dataclass(frozen=True)
class _Expression:
    op: str
    args: tuple = ()
    value: object = None


_LEX = re.compile(
    r"(?P<space>\s+)|(?P<comment>--[^\n]*|/\*.*?\*/)|(?P<string>'(?:''|[^'])*')|(?P<number>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)|(?P<quoted>\"(?:\"\"|[^\"])*\")|(?P<word>[A-Za-z_][A-Za-z_0-9$]*)|(?P<symbol><=|>=|<>|!=|[-+*/=<>.,();])",
    re.S | re.ASCII,
)
_RESERVED = set(
    [
        "SELECT",
        "FROM",
        "WHERE",
        "GROUP",
        "BY",
        "ORDER",
        "LIMIT",
        "OFFSET",
        "ASC",
        "DESC",
        "NULLS",
        "FIRST",
        "LAST",
        "INNER",
        "JOIN",
        "ON",
        "AS",
        "DISTINCT",
        "HAVING",
        "UNION",
        "ALL",
        "LEFT",
        "RIGHT",
        "FULL",
        "OUTER",
        "CROSS",
        "NATURAL",
        "USING",
        "WITH",
        "OVER",
        "PARTITION",
        "WINDOW",
        "EXISTS",
        "CASE",
        "WHEN",
        "THEN",
        "ELSE",
        "END",
        "AND",
        "OR",
        "NOT",
        "IS",
        "ISNULL",
        "NOTNULL",
        "NULL",
        "TRUE",
        "FALSE",
        "DATE",
        "INTERVAL",
        "DAY",
        "DAYS",
        "MONTH",
        "MONTHS",
        "YEAR",
        "YEARS",
        "IN",
        "LIKE",
        "BETWEEN",
        "FETCH",
        "FOR",
    ]
)
_BINARY = {
    "OR": (10, "or"),
    "AND": (20, "and"),
    "=": (30, "eq"),
    "!=": (30, "ne"),
    "<>": (30, "ne"),
    "<": (30, "lt"),
    "<=": (30, "le"),
    ">": (30, "gt"),
    ">=": (30, "ge"),
    "+": (40, "add"),
    "-": (40, "sub"),
    "*": (50, "mul"),
    "/": (50, "div"),
}


def _tokens(sql):
    result = []
    position = 0
    while position < len(sql):
        match = _LEX.match(sql, position)
        if match is None:
            raise SQLParseError(
                f"unsupported token at offset {position:d}: {sql[position : position + 16]!r}"
            )
        kind, value = match.lastgroup, match.group()
        if kind not in ("space", "comment"):
            if kind == "quoted":
                value = value[1:-1].replace('""', '"')
                if "." in value or not value:
                    raise SQLParseError("empty or dotted quoted identifiers are unsupported")
            result.append(_Token(kind, value, position))
        position = match.end()
    return result + [_Token("eof", "", len(sql))]


def _contains_aggregate(expression):
    return expression.op == "aggregate" or any(_contains_aggregate(arg) for arg in expression.args)


class _Parser:
    def __init__(self, sql, catalog):
        self.tokens = _tokens(sql)
        self.index = 0
        self.catalog = {}
        for table, columns in catalog.items():
            key = table.lower()
            if key in self.catalog:
                raise SQLParseError("ambiguous catalog table: " + table)
            if len({column.lower() for column in columns}) != len(columns):
                raise SQLParseError("ambiguous catalog columns: " + table)
            self.catalog[key] = (table, tuple(columns))
        self.scope = ()
        self.aggregates = {}

    @property
    def current(self):
        return self.tokens[self.index]

    def accept(self, value):
        if self.current.kind != "quoted" and self.current.value.upper() == value:
            self.index += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            self.fail("expected " + value)

    def fail(self, message):
        raise SQLParseError(
            f"{message} at offset {self.current.position:d} near {self.current.value!r}"
        )

    def identifier(self):
        if self.current.kind not in ("word", "quoted") or (
            self.current.kind == "word" and self.current.value.upper() in _RESERVED
        ):
            self.fail("expected identifier")
        value = self.current.value.lower()
        self.index += 1
        return value

    def table(self):
        if self.current.value == "(":
            self.fail("derived tables and subqueries are unsupported")
        name = self.identifier()
        if name not in self.catalog:
            self.fail("unknown table " + name)
        actual, columns = self.catalog[name]
        alias = name
        if (
            self.accept("AS")
            or self.current.kind == "quoted"
            or (self.current.kind == "word" and self.current.value.upper() not in _RESERVED)
        ):
            alias = self.identifier()
        return Scan(actual, columns, alias)

    def expression(self, minimum=0):
        token = self.current
        if self.accept("NOT"):
            result = _Expression("not", (self.expression(25),))
        elif self.accept("-"):
            result = _Expression("neg", (self.expression(60),))
        elif self.accept("+"):
            result = self.expression(60)
        elif self.accept("("):
            if self.current.kind == "word" and self.current.value.upper() == "SELECT":
                self.fail("subqueries are unsupported")
            result = self.expression()
            self.expect(")")
        elif self.accept("NULL"):
            result = _Expression("lit", value=None)
        elif self.accept("TRUE"):
            result = _Expression("lit", value=True)
        elif self.accept("FALSE"):
            result = _Expression("lit", value=False)
        elif self.accept("DATE"):
            if self.current.kind != "string":
                self.fail("DATE requires a constant ISO date literal")
            value = self.current.value[1:-1].replace("''", "'")
            self.index += 1
            try:
                date.fromisoformat(value)
            except ValueError as error:
                raise SQLParseError("invalid DATE literal: " + value) from error
            result = _Expression("lit", value=value)
        elif self.accept("INTERVAL"):
            if self.current.kind != "string":
                self.fail("INTERVAL requires a constant integer string")
            try:
                amount = int(self.current.value[1:-1])
            except ValueError as error:
                raise SQLParseError("INTERVAL amount must be an integer") from error
            self.index += 1
            unit = self.current.value.upper().rstrip("S")
            if unit not in ("DAY", "MONTH", "YEAR"):
                self.fail("unsupported INTERVAL unit")
            self.index += 1
            result = _Expression("interval", value=(amount, unit))
        elif token.kind in ("number", "string"):
            self.index += 1
            value = (
                token.value[1:-1].replace("''", "'")
                if token.kind == "string"
                else float(token.value)
                if any(c in token.value.lower() for c in ".e")
                else int(token.value)
            )
            result = _Expression("lit", value=value)
        elif token.kind == "quoted" or (
            token.kind == "word" and token.value.upper() not in _RESERVED
        ):
            name = self.identifier()
            if self.accept("("):
                if name not in {"sum", "count", "avg", "min", "max"}:
                    self.fail("unsupported function " + name)
                distinct = self.accept("DISTINCT")
                if self.accept("*"):
                    if name != "count" or distinct:
                        self.fail("only COUNT(*) accepts star")
                    arguments = ()
                else:
                    arguments = (self.expression(),)
                self.expect(")")
                if any(_contains_aggregate(arg) for arg in arguments):
                    self.fail("nested aggregates are unsupported")
                result = _Expression("aggregate", arguments, (name, distinct))
            else:
                if self.accept("."):
                    if self.accept("*"):
                        result = _Expression("star", value=name)
                    else:
                        result = _Expression("col", value=name + "." + self.identifier())
                else:
                    result = _Expression("col", value=name)
        elif self.accept("*"):
            result = _Expression("star")
        else:
            self.fail("unsupported expression")
        while True:
            if self.current.kind == "word" and self.current.value.upper() == "IS" and minimum <= 30:
                self.index += 1
                negated = self.accept("NOT")
                self.expect("NULL")
                result = _Expression("is_not_null" if negated else "is_null", (result,))
                continue
            binary = (
                None if self.current.kind == "quoted" else _BINARY.get(self.current.value.upper())
            )
            if binary is None or binary[0] < minimum:
                break
            self.index += 1
            right = self.expression(binary[0] + 1)
            result = self.fold_interval(binary[1], result, right)
        return result

    def fold_interval(self, operation, left, right):
        if right.op != "interval":
            return _Expression(operation, (left, right))
        if operation not in ("add", "sub") or left.op != "lit" or not isinstance(left.value, str):
            self.fail("date arithmetic requires constant DATE +/- INTERVAL")
        try:
            original = date.fromisoformat(left.value)
            amount, unit = right.value
            amount *= 1 if operation == "add" else -1
            if unit == "DAY":
                value = original + timedelta(days=amount)
            else:
                month = (
                    original.year * 12 + original.month - 1 + amount * (12 if unit == "YEAR" else 1)
                )
                year, month = divmod(month, 12)
                value = date(
                    year, month + 1, min(original.day, calendar.monthrange(year, month + 1)[1])
                )
        except (ValueError, OverflowError) as error:
            raise SQLParseError("invalid constant date arithmetic") from error
        return _Expression("lit", value=value.isoformat())

    def comma_list(self, function):
        values = [function()]
        while self.accept(","):
            values.append(function())
        return values

    def bind(self, expression):
        if expression.op == "col":
            name = expression.value.lower()
            matches = [
                column
                for column in self.scope
                if column.lower() == name
                or ("." not in name and column.rsplit(".", 1)[-1].lower() == name)
            ]
            if not matches:
                self.fail("unknown column " + name)
            if len(matches) != 1:
                self.fail("ambiguous column " + name)
            return col(matches[0])
        if expression.op == "lit":
            return lit(expression.value)
        if expression.op in ("aggregate", "star", "interval"):
            self.fail("unsupported " + expression.op + " in scalar expression")
        return call(expression.op, *(self.bind(arg) for arg in expression.args))

    def grouped(self, expression, groups):
        if expression.op == "aggregate":
            function, distinct = expression.value
            argument = self.bind(expression.args[0]) if expression.args else None
            key = (function, argument, distinct)
            if key not in self.aggregates:
                self.aggregates[key] = Agg(
                    function, argument, f"__aggregate_{len(self.aggregates):d}", distinct
                )
            return col(self.aggregates[key].alias)
        if not _contains_aggregate(expression):
            bound = self.bind(expression)
            for alias, grouped in groups:
                if bound == grouped:
                    return col(alias)
            if expression.op == "col":
                self.fail("selected column is not in GROUP BY: " + expression.value)
        if expression.op == "lit":
            return lit(expression.value)
        return call(expression.op, *(self.grouped(arg, groups) for arg in expression.args))

    def parse(self):
        self.expect("SELECT")
        distinct = self.accept("DISTINCT")

        def select_item():
            expression = self.expression()
            alias = None
            if (
                self.accept("AS")
                or self.current.kind == "quoted"
                or (self.current.kind == "word" and self.current.value.upper() not in _RESERVED)
            ):
                alias = self.identifier()
            return expression, alias

        selected = self.comma_list(select_item)
        self.expect("FROM")
        relation = self.table()
        while self.current.value == "," or (
            self.current.kind == "word" and self.current.value.upper() in ("INNER", "JOIN")
        ):
            comma = self.accept(",")
            if not comma:
                self.accept("INNER")
                self.expect("JOIN")
            right = self.table()
            # Validate ON against only the tables introduced so far.
            self.scope = relation.schema + right.schema
            self.expect("ON") if not comma else None
            predicate = lit(True) if comma else self.bind(self.expression())
            relation = Join(relation, right, predicate)
        self.scope = relation.schema
        if self.accept("WHERE"):
            relation = Filter(relation, self.bind(self.expression()))
        groups = []
        if self.accept("GROUP"):
            self.expect("BY")
            groups = [
                (f"__group_{index:d}", self.bind(expression))
                for index, expression in enumerate(self.comma_list(self.expression))
            ]
        expanded = []
        for expression, alias in selected:
            if expression.op != "star":
                expanded.append((expression, alias))
                continue
            if alias:
                self.fail("star projection cannot have an alias")
            matches = [
                column
                for column in self.scope
                if expression.value is None or column.split(".", 1)[0].lower() == expression.value
            ]
            if not matches:
                self.fail("unknown star qualifier")
            expanded.extend((_Expression("col", value=column), None) for column in matches)
        selected = expanded
        has_aggregates = any(_contains_aggregate(expression) for expression, _ in selected)
        projected = []
        for index, (expression, alias) in enumerate(selected):
            bound = (
                self.grouped(expression, groups)
                if has_aggregates or groups
                else self.bind(expression)
            )
            name = alias or (
                expression.value.rsplit(".", 1)[-1]
                if expression.op == "col"
                else f"expr_{index + 1:d}"
            )
            projected.append((name, bound))
        if len({name.lower() for name, _ in projected}) != len(projected):
            self.fail("duplicate output names require explicit unique aliases")
        if has_aggregates or groups:
            relation = Aggregate(relation, tuple(groups), tuple(self.aggregates.values()))
        relation = Project(relation, tuple(projected))
        if distinct:
            relation = Distinct(relation)

        def output_expression(expression, top_level=True):
            if top_level and expression.op == "col" and "." not in expression.value:
                matches = [
                    name for name, _ in projected if name.lower() == expression.value.lower()
                ]
                if matches:
                    return col(matches[0])
            if (
                top_level
                and expression.op == "lit"
                and isinstance(expression.value, int)
                and not isinstance(expression.value, bool)
            ):
                if not 1 <= expression.value <= len(projected):
                    self.fail("ORDER BY ordinal is out of range")
                return col(projected[expression.value - 1][0])
            if (
                top_level
                and expression.op == "neg"
                and expression.args[0].op == "lit"
                and isinstance(expression.args[0].value, int)
            ):
                self.fail("ORDER BY ordinal is out of range")
            try:
                bound = (
                    self.grouped(expression, groups)
                    if has_aggregates or groups
                    else self.bind(expression)
                )
            except SQLParseError:
                # A compound output expression may contain aliases that do
                # not exist in the input scope; resolve its operands below.
                if expression.op == "col" and not top_level and "." not in expression.value:
                    matches = [
                        name for name, _ in projected if name.lower() == expression.value.lower()
                    ]
                    input_exists = any(
                        column.rsplit(".", 1)[-1].lower() == expression.value.lower()
                        for column in self.scope
                    )
                    if matches and not input_exists:
                        return col(matches[0])
                if expression.op in ("col", "aggregate"):
                    raise
            else:
                for name, selected_expression in projected:
                    if bound == selected_expression:
                        return col(name)
            if expression.op in ("lit",):
                return lit(expression.value)
            if expression.op in ("col", "aggregate"):
                self.fail("ORDER BY expression is not available in the output")
            return call(expression.op, *(output_expression(arg, False) for arg in expression.args))

        orders = []
        if self.accept("ORDER"):
            self.expect("BY")

            def order_item():
                expression = self.expression()
                descending = self.accept("DESC")
                if not descending:
                    self.accept("ASC")
                nulls_first = None
                if self.accept("NULLS"):
                    if self.accept("FIRST"):
                        nulls_first = True
                    elif self.accept("LAST"):
                        nulls_first = False
                    else:
                        self.fail("expected FIRST or LAST")
                return Order(output_expression(expression), descending, nulls_first)

            orders = self.comma_list(order_item)
        limit, offset = None, 0
        if self.accept("LIMIT"):
            limit = self.nonnegative_integer()
            if self.accept("OFFSET"):
                offset = self.nonnegative_integer()
        if orders or limit is not None:
            relation = Sort(relation, tuple(orders), limit, offset)
        self.accept(";")
        if self.current.kind != "eof":
            self.fail("unsupported trailing SQL clause")
        return relation

    def nonnegative_integer(self):
        token = self.current
        if token.kind != "number" or not token.value.isdigit():
            self.fail("expected nonnegative integer")
        self.index += 1
        return int(token.value)


def parse_sql(sql, catalog):
    """Parse this module's documented SELECT subset into immutable generic IR."""
    try:
        return _Parser(sql, catalog).parse()
    except SQLParseError:
        raise
    except (ValueError, TypeError) as error:
        raise SQLParseError(str(error)) from error
