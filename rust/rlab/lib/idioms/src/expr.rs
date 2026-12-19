//! Cross-language Rosetta exercise: expression AST, lexical `let` bindings,
//! explicit unbound-variable errors, and semantics-preserving constant folding
//! (matching `ocaml/`, `lean4/`, `go/golab/`, `typescript/`, and `python/idioms/`).

use std::collections::BTreeMap;
use std::fmt;

/// Expression AST node.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Expr {
    /// Integer literal.
    Lit(i64),
    /// Lexically bound variable reference.
    Var(String),
    /// Sum `left + right`.
    Add(Box<Expr>, Box<Expr>),
    /// Product `left * right`.
    Mul(Box<Expr>, Box<Expr>),
    /// Lexical binding `let name = value in body`.
    Let {
        /// Variable name bound in `body`.
        name: String,
        /// Initializer expression evaluated in the outer environment.
        value: Box<Expr>,
        /// Body expression evaluated with `name` bound.
        body: Box<Expr>,
    },
}

impl Expr {
    /// Constructs a [`Expr::Var`].
    pub fn var(name: impl Into<String>) -> Self {
        Self::Var(name.into())
    }

    /// Constructs an [`Expr::Add`].
    pub fn sum(left: Self, right: Self) -> Self {
        Self::Add(Box::new(left), Box::new(right))
    }

    /// Constructs an [`Expr::Mul`].
    pub fn prod(left: Self, right: Self) -> Self {
        Self::Mul(Box::new(left), Box::new(right))
    }

    /// Constructs an [`Expr::Let`].
    pub fn let_in(name: impl Into<String>, value: Self, body: Self) -> Self {
        Self::Let {
            name: name.into(),
            value: Box::new(value),
            body: Box::new(body),
        }
    }
}

/// Error returned when [`eval`] encounters an undefined variable.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnboundVarError(pub String);

impl fmt::Display for UnboundVarError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "unbound variable: {}", self.0)
    }
}

impl std::error::Error for UnboundVarError {}

/// Evaluates `expr` under `env` without mutating the caller's environment map.
///
/// # Errors
/// Returns [`UnboundVarError`] if a referenced variable is missing from the lexical scope.
pub fn eval(expr: &Expr, env: &BTreeMap<String, i64>) -> Result<i64, UnboundVarError> {
    match expr {
        Expr::Lit(v) => Ok(*v),
        Expr::Var(name) => env
            .get(name)
            .copied()
            .ok_or_else(|| UnboundVarError(name.clone())),
        Expr::Add(l, r) => Ok(eval(l, env)?.wrapping_add(eval(r, env)?)),
        Expr::Mul(l, r) => Ok(eval(l, env)?.wrapping_mul(eval(r, env)?)),
        Expr::Let { name, value, body } => {
            let bound = eval(value, env)?;
            let mut child = env.clone();
            child.insert(name.clone(), bound);
            eval(body, &child)
        }
    }
}

/// Folds pure constant sub-expressions while strictly preserving lookup errors
/// (`0 * missing` is NOT rewritten to `0`).
pub fn fold(expr: &Expr) -> Expr {
    match expr {
        Expr::Lit(_) | Expr::Var(_) => expr.clone(),
        Expr::Add(l, r) => match (fold(l), fold(r)) {
            (Expr::Lit(a), Expr::Lit(b)) => Expr::Lit(a.wrapping_add(b)),
            (fl, fr) => Expr::sum(fl, fr),
        },
        Expr::Mul(l, r) => match (fold(l), fold(r)) {
            (Expr::Lit(a), Expr::Lit(b)) => Expr::Lit(a.wrapping_mul(b)),
            (fl, fr) => Expr::prod(fl, fr),
        },
        Expr::Let { name, value, body } => Expr::let_in(name.clone(), fold(value), fold(body)),
    }
}

impl fmt::Display for Expr {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Lit(v) => write!(f, "{v}"),
            Self::Var(name) => write!(f, "{name}"),
            Self::Add(l, r) => write!(f, "({l} + {r})"),
            Self::Mul(l, r) => write!(f, "({l} * {r})"),
            Self::Let { name, value, body } => write!(f, "let {name} = {value} in {body}"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn folds_rosetta_example_and_preserves_value() {
        let program = Expr::let_in(
            "x",
            Expr::sum(Expr::Lit(2), Expr::Lit(3)),
            Expr::prod(Expr::var("x"), Expr::sum(Expr::Lit(4), Expr::Lit(5))),
        );
        let folded = fold(&program);
        assert_eq!(folded.to_string(), "let x = 5 in (x * 9)");

        let env = BTreeMap::new();
        assert_eq!(eval(&program, &env), Ok(45));
        assert_eq!(eval(&folded, &env), Ok(45));
    }

    #[test]
    fn fold_preserves_unbound_variable_error() {
        let program = Expr::prod(Expr::Lit(0), Expr::var("missing"));
        let folded = fold(&program);
        let env = BTreeMap::from([("other".to_string(), 1)]);
        assert_eq!(
            eval(&program, &env),
            Err(UnboundVarError("missing".to_string()))
        );
        assert_eq!(
            eval(&folded, &env),
            Err(UnboundVarError("missing".to_string()))
        );
    }

    #[test]
    fn lexical_shadowing_does_not_mutate_outer_env() {
        let env = BTreeMap::from([("x".to_string(), 10)]);
        let program = Expr::sum(
            Expr::let_in("x", Expr::Lit(2), Expr::prod(Expr::var("x"), Expr::Lit(3))),
            Expr::var("x"),
        );
        assert_eq!(eval(&fold(&program), &env), Ok(16));
        assert_eq!(env.get("x"), Some(&10));
    }
}
