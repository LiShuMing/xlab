import Xlab

set_option autoImplicit false

#guard Xlab.sum [] == 0
#guard Xlab.sum [1, 2, 3] == 6
#guard Xlab.safeHead ([] : List Nat) == none
#guard Xlab.safeHead [7, 8] == some 7
#guard Xlab.Expr.exampleExpr.eval Xlab.Expr.exampleEnv == 45
#guard Xlab.Expr.exampleExpr.foldConstants ==
  Xlab.Expr.mul (.lit 5) (.var "x")

-- This is a universal proof application, in addition to the finite #guard checks.
example (environment : String → Nat) :
    Xlab.Expr.eval environment Xlab.Expr.exampleExpr.foldConstants =
      Xlab.Expr.eval environment Xlab.Expr.exampleExpr :=
  Xlab.Expr.foldConstants_correct _ _

-- Unified Rosetta WAL-KV compile-time checks & universal compaction proof.
#guard Xlab.WalKv.lookupAt Xlab.WalKv.goldenLog 1 "user:1" == some "alice"
#guard Xlab.WalKv.lookupAt Xlab.WalKv.goldenLog 2 "user:2" == some "bob"
#guard Xlab.WalKv.lookup Xlab.WalKv.goldenLog "user:2" == none
#guard Xlab.WalKv.lookup Xlab.WalKv.goldenLog "user:1" == some "alice-v2"
#guard (Xlab.WalKv.compact Xlab.WalKv.goldenLog).length == 1

example (log : List Xlab.WalKv.WalOp) (k : String) :
    Xlab.WalKv.lookup (Xlab.WalKv.compact log) k = Xlab.WalKv.lookup log k :=
  Xlab.WalKv.compact_preserves_lookup log k

def main : IO Unit := do
  let samples := [Xlab.Expr.lit 0, .var "x", .var "missing", Xlab.Expr.exampleExpr]
  let environments : List (String → Nat) := [fun _ => 0, Xlab.Expr.exampleEnv]
  let mut checks := 0
  for environment in environments do
    for left in samples do
      for right in samples do
        for expression in [Xlab.Expr.add left right, Xlab.Expr.mul left right] do
          if expression.foldConstants.eval environment != expression.eval environment then
            throw (IO.userError "constant folding changed the result")
          checks := checks + 1
  IO.println s!"Lean: {checks} runtime checks, 6 compile-time checks and proofs passed"
