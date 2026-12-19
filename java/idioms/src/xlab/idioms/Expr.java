package xlab.idioms;

import java.util.HashMap;
import java.util.Map;
import java.util.Objects;

/**
 * Cross-language Rosetta #1: expression AST with lexical {@code let} bindings,
 * explicit unbound-variable errors, and semantics-preserving constant folding
 * (matching {@code ocaml/}, {@code lean4/}, {@code go/golab/}, {@code typescript/},
 * {@code python/idioms/}, and {@code rust/rlab/lib/idioms/}).
 */
public sealed interface Expr permits Expr.Lit, Expr.Var, Expr.Add, Expr.Mul, Expr.Let {

    /** Integer literal node. */
    record Lit(long value) implements Expr {
    }

    /** Lexically bound variable reference. */
    record Var(String name) implements Expr {
        public Var {
            Objects.requireNonNull(name, "name must not be null");
        }
    }

    /** Sum expression {@code left + right}. */
    record Add(Expr left, Expr right) implements Expr {
        public Add {
            Objects.requireNonNull(left, "left must not be null");
            Objects.requireNonNull(right, "right must not be null");
        }
    }

    /** Product expression {@code left * right}. */
    record Mul(Expr left, Expr right) implements Expr {
        public Mul {
            Objects.requireNonNull(left, "left must not be null");
            Objects.requireNonNull(right, "right must not be null");
        }
    }

    /** Lexical binding {@code let name = value in body}. */
    record Let(String name, Expr value, Expr body) implements Expr {
        public Let {
            Objects.requireNonNull(name, "name must not be null");
            Objects.requireNonNull(value, "value must not be null");
            Objects.requireNonNull(body, "body must not be null");
        }
    }

    /** Exception thrown when {@link #eval(Expr, Map)} references an unbound variable. */
    final class UnboundVarException extends RuntimeException {
        private static final long serialVersionUID = 1L;
        private final String varName;

        public UnboundVarException(String varName) {
            super("unbound variable: " + varName);
            this.varName = varName;
        }

        public String varName() {
            return varName;
        }
    }

    /**
     * Evaluates {@code expr} under {@code env} without mutating the caller's map.
     *
     * @throws UnboundVarException if a referenced variable is missing from lexical scope
     */
    static long eval(Expr expr, Map<String, Long> env) {
        Objects.requireNonNull(expr, "expr must not be null");
        Map<String, Long> scope = env == null ? Map.of() : env;
        return switch (expr) {
            case Lit(long v) -> v;
            case Var(String name) -> {
                Long bound = scope.get(name);
                if (bound == null) {
                    throw new UnboundVarException(name);
                }
                yield bound;
            }
            case Add(Expr l, Expr r) -> eval(l, scope) + eval(r, scope);
            case Mul(Expr l, Expr r) -> eval(l, scope) * eval(r, scope);
            case Let(String name, Expr value, Expr body) -> {
                long bound = eval(value, scope);
                Map<String, Long> child = new HashMap<>(scope);
                child.put(name, bound);
                yield eval(body, child);
            }
        };
    }

    /**
     * Folds pure constant sub-expressions while strictly preserving lookup errors
     * ({@code 0 * missing} is NOT rewritten to {@code 0}).
     */
    static Expr fold(Expr expr) {
        return switch (expr) {
            case Lit lit -> lit;
            case Var var -> var;
            case Add(Expr l, Expr r) -> switch (new Pair(fold(l), fold(r))) {
                case Pair(Lit(long a), Lit(long b)) -> new Lit(a + b);
                case Pair(Expr fl, Expr fr) -> new Add(fl, fr);
            };
            case Mul(Expr l, Expr r) -> switch (new Pair(fold(l), fold(r))) {
                case Pair(Lit(long a), Lit(long b)) -> new Lit(a * b);
                case Pair(Expr fl, Expr fr) -> new Mul(fl, fr);
            };
            case Let(String name, Expr value, Expr body) ->
                new Let(name, fold(value), fold(body));
        };
    }

    /** Formats an expression canonically. */
    static String format(Expr expr) {
        return switch (expr) {
            case Lit(long v) -> Long.toString(v);
            case Var(String name) -> name;
            case Add(Expr l, Expr r) -> "(" + format(l) + " + " + format(r) + ")";
            case Mul(Expr l, Expr r) -> "(" + format(l) + " * " + format(r) + ")";
            case Let(String name, Expr value, Expr body) ->
                "let " + name + " = " + format(value) + " in " + format(body);
        };
    }

    /** Internal tuple helper for two-child record pattern matching in {@link #fold(Expr)}. */
    record Pair(Expr left, Expr right) {
    }
}
