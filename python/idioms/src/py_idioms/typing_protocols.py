"""Structural typing (`Protocol`, `ParamSpec`) and Rosetta `Expr` AST with `match`/`case`."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import wraps
from typing import ParamSpec, Protocol, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


class KeyValueStore(Protocol):
    """Structural interface satisfied by any object with `get` and `put`."""

    def get(self, key: str) -> str | None: ...

    def put(self, key: str, value: str) -> None: ...


class MemoryStore:
    """Concrete store satisfying `KeyValueStore` without explicit inheritance."""

    def __init__(self) -> None:
        self._entries: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._entries.get(key)

    def put(self, key: str, value: str) -> None:
        self._entries[key] = value


def get_or_compute(store: KeyValueStore, key: str, compute: Callable[[], str]) -> str:
    """Read-through helper typed against the structural `KeyValueStore` protocol."""
    existing = store.get(key)
    if existing is not None:
        return existing
    created = compute()
    store.put(key, created)
    return created


def counted(fn: Callable[P, R]) -> Callable[P, R]:
    """Decorator preserving exact call signatures via `ParamSpec`."""
    calls = 0

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        nonlocal calls
        calls += 1
        return fn(*args, **kwargs)

    wrapper.call_count = lambda: calls  # type: ignore[attr-defined]
    return wrapper


# --- Rosetta Expression AST & Constant Folding (matches ocaml/, lean4/, go/, ts/, rust/) ---


@dataclass(frozen=True, slots=True)
class Lit:
    value: int


@dataclass(frozen=True, slots=True)
class Var:
    name: str


@dataclass(frozen=True, slots=True)
class Add:
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Mul:
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Let:
    name: str
    value: Expr
    body: Expr


Expr = Lit | Var | Add | Mul | Let


class UnboundVarError(KeyError):
    """Raised when evaluating an expression that references an unbound variable."""

    def __init__(self, name: str) -> None:
        super().__init__(f"unbound variable: {name}")
        self.var_name = name


def eval_expr(expr: Expr, env: Mapping[str, int] | None = None) -> int:
    """Evaluate `expr` under lexical environment `env` without mutating `env`."""
    scope = {} if env is None else env
    match expr:
        case Lit(value):
            return value
        case Var(name):
            if name not in scope:
                raise UnboundVarError(name)
            return scope[name]
        case Add(left, right):
            return eval_expr(left, scope) + eval_expr(right, scope)
        case Mul(left, right):
            return eval_expr(left, scope) * eval_expr(right, scope)
        case Let(name, value, body):
            bound = eval_expr(value, scope)
            next_scope = {**scope, name: bound}
            return eval_expr(body, next_scope)


def fold_expr(expr: Expr) -> Expr:
    """Fold pure constant sub-expressions while preserving unbound-variable errors."""
    match expr:
        case Lit() | Var():
            return expr
        case Add(left, right):
            match (fold_expr(left), fold_expr(right)):
                case (Lit(a), Lit(b)):
                    return Lit(a + b)
                case (fl, fr):
                    return Add(fl, fr)
        case Mul(left, right):
            match (fold_expr(left), fold_expr(right)):
                case (Lit(a), Lit(b)):
                    return Lit(a * b)
                case (fl, fr):
                    return Mul(fl, fr)
        case Let(name, value, body):
            return Let(name, fold_expr(value), fold_expr(body))


def format_expr(expr: Expr) -> str:
    """Format an expression tree canonically."""
    match expr:
        case Lit(value):
            return str(value)
        case Var(name):
            return name
        case Add(left, right):
            return f"({format_expr(left)} + {format_expr(right)})"
        case Mul(left, right):
            return f"({format_expr(left)} * {format_expr(right)})"
        case Let(name, value, body):
            return f"let {name} = {format_expr(value)} in {format_expr(body)}"
