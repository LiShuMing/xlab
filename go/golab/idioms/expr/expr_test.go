package expr

import (
	"errors"
	"testing"
)

func TestFoldAndEvalRosettaExample(t *testing.T) {
	// Matches ocaml/README.md: `let x = 2 + 3 in x * (4 + 5)` -> `let x = 5 in x * 9` => 45.
	program := Let{
		Name:  "x",
		Value: Add{Left: Lit{2}, Right: Lit{3}},
		Body:  Mul{Left: Var{"x"}, Right: Add{Left: Lit{4}, Right: Lit{5}}},
	}

	folded := Fold(program)
	wantText := "let x = 5 in (x * 9)"
	if got := Format(folded); got != wantText {
		t.Fatalf("Format(Fold(program)) = %q, want %q", got, wantText)
	}

	origVal, err := Eval(program, nil)
	if err != nil {
		t.Fatalf("Eval(program) failed: %v", err)
	}
	foldVal, err := Eval(folded, nil)
	if err != nil {
		t.Fatalf("Eval(folded) failed: %v", err)
	}
	if origVal != 45 || foldVal != 45 {
		t.Fatalf("orig=%d folded=%d, want both 45", origVal, foldVal)
	}
}

func TestFoldPreservesUnboundVariableError(t *testing.T) {
	// 0 * missing MUST still raise UnboundVarError after constant folding.
	program := Mul{Left: Lit{0}, Right: Var{"missing"}}
	folded := Fold(program)

	for name, e := range map[string]Expr{"orig": program, "folded": folded} {
		_, err := Eval(e, map[string]int{"other": 1})
		var unbound *UnboundVarError
		if !errors.As(err, &unbound) || unbound.Name != "missing" {
			t.Fatalf("%s: got err=%v, want UnboundVarError(missing)", name, err)
		}
	}
}

func TestLexicalShadowingDoesNotMutateCallerEnv(t *testing.T) {
	env := map[string]int{"x": 10}
	program := Add{
		Left: Let{
			Name:  "x",
			Value: Lit{2},
			Body:  Mul{Left: Var{"x"}, Right: Lit{3}},
		},
		Right: Var{"x"},
	}

	got, err := Eval(Fold(program), env)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got != 16 {
		t.Fatalf("got %d, want 16 (2*3 + 10)", got)
	}
	if env["x"] != 10 {
		t.Fatalf("caller env mutated: %v", env)
	}
}
