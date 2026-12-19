//! Zero-dependency Rust idioms crate for `xlab`.
//!
//! Each module focuses on one language pillar with deterministic offline tests
//! and runnable doctests.
//!
//! # Examples
//! ```
//! use idioms::expr::{eval, fold, Expr};
//!
//! let program = Expr::let_in(
//!     "x",
//!     Expr::sum(Expr::Lit(2), Expr::Lit(3)),
//!     Expr::prod(Expr::var("x"), Expr::sum(Expr::Lit(4), Expr::Lit(5))),
//! );
//! assert_eq!(eval(&fold(&program), &Default::default()), Ok(45));
//! ```

pub mod atomics;
pub mod expr;
pub mod futures;
pub mod iterators;
pub mod lru;
pub mod ownership;
pub mod traits;
pub mod wal_kv;
