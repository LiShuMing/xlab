// Package expr implements the xlab cross-language Rosetta exercise:
// an expression AST with lexical `let` bindings, explicit unbound-variable
// errors, and semantics-preserving constant folding (matching `ocaml/` and `lean4/`).
package expr

import (
	"fmt"
	"maps"
)

// Expr is a sealed expression AST node.
type Expr interface {
	isExpr()
}

// Lit represents an integer literal.
type Lit struct{ Value int }

// Var references a lexically bound variable.
type Var struct{ Name string }

// Add represents `Left + Right`.
type Add struct{ Left, Right Expr }

// Mul represents `Left * Right`.
type Mul struct{ Left, Right Expr }

// Let represents `let Name = Value in Body`.
type Let struct {
	Name  string
	Value Expr
	Body  Expr
}

func (Lit) isExpr() {}
func (Var) isExpr() {}
func (Add) isExpr() {}
func (Mul) isExpr() {}
func (Let) isExpr() {}

// UnboundVarError is returned when Eval encounters an undefined variable.
type UnboundVarError struct {
	Name string
}

// Error implements the error interface.
func (e *UnboundVarError) Error() string {
	return fmt.Sprintf("unbound variable: %s", e.Name)
}

// Eval evaluates e under env without mutating the caller's environment map.
func Eval(e Expr, env map[string]int) (int, error) {
	switch node := e.(type) {
	case Lit:
		return node.Value, nil
	case Var:
		v, ok := env[node.Name]
		if !ok {
			return 0, &UnboundVarError{Name: node.Name}
		}
		return v, nil
	case Add:
		l, err := Eval(node.Left, env)
		if err != nil {
			return 0, err
		}
		r, err := Eval(node.Right, env)
		if err != nil {
			return 0, err
		}
		return l + r, nil
	case Mul:
		l, err := Eval(node.Left, env)
		if err != nil {
			return 0, err
		}
		r, err := Eval(node.Right, env)
		if err != nil {
			return 0, err
		}
		return l * r, nil
	case Let:
		bound, err := Eval(node.Value, env)
		if err != nil {
			return 0, err
		}
		childEnv := maps.Clone(env)
		if childEnv == nil {
			childEnv = make(map[string]int, 1)
		}
		childEnv[node.Name] = bound
		return Eval(node.Body, childEnv)
	default:
		return 0, fmt.Errorf("unsupported expr node: %T", e)
	}
}

// Fold simplifies pure constant sub-expressions while strictly preserving
// lookup errors (e.g. `0 * missing` is NOT rewritten to `0`).
func Fold(e Expr) Expr {
	switch node := e.(type) {
	case Lit, Var:
		return node
	case Add:
		l := Fold(node.Left)
		r := Fold(node.Right)
		if lv, ok := l.(Lit); ok {
			if rv, ok := r.(Lit); ok {
				return Lit{Value: lv.Value + rv.Value}
			}
		}
		return Add{Left: l, Right: r}
	case Mul:
		l := Fold(node.Left)
		r := Fold(node.Right)
		if lv, ok := l.(Lit); ok {
			if rv, ok := r.(Lit); ok {
				return Lit{Value: lv.Value * rv.Value}
			}
		}
		return Mul{Left: l, Right: r}
	case Let:
		return Let{
			Name:  node.Name,
			Value: Fold(node.Value),
			Body:  Fold(node.Body),
		}
	default:
		return e
	}
}

// Format returns a human-readable representation of e.
func Format(e Expr) string {
	switch node := e.(type) {
	case Lit:
		return fmt.Sprintf("%d", node.Value)
	case Var:
		return node.Name
	case Add:
		return fmt.Sprintf("(%s + %s)", Format(node.Left), Format(node.Right))
	case Mul:
		return fmt.Sprintf("(%s * %s)", Format(node.Left), Format(node.Right))
	case Let:
		return fmt.Sprintf("let %s = %s in %s", node.Name, Format(node.Value), Format(node.Body))
	default:
		return "<unknown>"
	}
}
