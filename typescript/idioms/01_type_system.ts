// Idiom 01: Strict type-system patterns + cross-language Rosetta `Expr` AST.
// Uses only erasable TypeScript syntax so Node 22.18+ executes it natively.

export type Brand<T, Name extends string> = T & { readonly __brand: Name };
export type UserId = Brand<string, "UserId">;
export type Milliseconds = Brand<number, "Milliseconds">;

export function parseUserId(raw: string): UserId {
  const trimmed = raw.trim();
  if (trimmed.length === 0 || !/^[a-z0-9_-]+$/i.test(trimmed)) {
    throw new RangeError(`invalid UserId: ${JSON.stringify(raw)}`);
  }
  return trimmed as UserId;
}

export function ms(value: number): Milliseconds {
  if (!Number.isFinite(value) || value < 0) {
    throw new RangeError(`milliseconds must be finite and >= 0, got ${value}`);
  }
  return value as Milliseconds;
}

// `satisfies` validates shape against Record<string, RouteConfig> while
// keeping exact literal keys ("health" | "metrics") for autocomplete & indexing.
export interface RouteConfig {
  readonly method: "GET" | "POST";
  readonly timeoutMs: Milliseconds;
}

export const ROUTES = {
  health: { method: "GET", timeoutMs: ms(500) },
  metrics: { method: "GET", timeoutMs: ms(2_000) },
} as const satisfies Record<string, RouteConfig>;

export type RouteName = keyof typeof ROUTES;
export type EventTopic<Name extends string> = `xlab.${Name}.completed`;
export type UnwrapResult<T> = T extends { readonly ok: true; readonly value: infer V } ? V : never;

// Exhaustiveness guard: fails to typecheck if a union branch is missed.
export function assertNever(value: never): never {
  throw new Error(`Unhandled discriminated union member: ${JSON.stringify(value)}`);
}

// --- Rosetta Expression AST & Constant Folding (matches ocaml/, lean4/, go/golab/) ---

export type Expr =
  | { readonly kind: "lit"; readonly value: number }
  | { readonly kind: "var"; readonly name: string }
  | { readonly kind: "add"; readonly left: Expr; readonly right: Expr }
  | { readonly kind: "mul"; readonly left: Expr; readonly right: Expr }
  | { readonly kind: "let"; readonly name: string; readonly value: Expr; readonly body: Expr };

export const lit = (value: number): Expr => ({ kind: "lit", value });
export const variable = (name: string): Expr => ({ kind: "var", name });
export const add = (left: Expr, right: Expr): Expr => ({ kind: "add", left, right });
export const mul = (left: Expr, right: Expr): Expr => ({ kind: "mul", left, right });
export const letIn = (name: string, value: Expr, body: Expr): Expr => ({
  kind: "let",
  name,
  value,
  body,
});

export type EvalResult =
  | { readonly ok: true; readonly value: number }
  | { readonly ok: false; readonly error: "unbound_var"; readonly name: string };

export function evalExpr(expr: Expr, env: ReadonlyMap<string, number> = new Map()): EvalResult {
  switch (expr.kind) {
    case "lit":
      return { ok: true, value: expr.value };
    case "var": {
      const bound = env.get(expr.name);
      if (bound === undefined) {
        return { ok: false, error: "unbound_var", name: expr.name };
      }
      return { ok: true, value: bound };
    }
    case "add": {
      const l = evalExpr(expr.left, env);
      if (!l.ok) return l;
      const r = evalExpr(expr.right, env);
      if (!r.ok) return r;
      return { ok: true, value: l.value + r.value };
    }
    case "mul": {
      const l = evalExpr(expr.left, env);
      if (!l.ok) return l;
      const r = evalExpr(expr.right, env);
      if (!r.ok) return r;
      return { ok: true, value: l.value * r.value };
    }
    case "let": {
      const bound = evalExpr(expr.value, env);
      if (!bound.ok) return bound;
      const nextEnv = new Map(env);
      nextEnv.set(expr.name, bound.value);
      return evalExpr(expr.body, nextEnv);
    }
    default:
      return assertNever(expr);
  }
}

// Constant folding strictly preserves lookup errors: `0 * missing` is NOT folded to `0`.
export function foldExpr(expr: Expr): Expr {
  switch (expr.kind) {
    case "lit":
    case "var":
      return expr;
    case "add": {
      const left = foldExpr(expr.left);
      const right = foldExpr(expr.right);
      if (left.kind === "lit" && right.kind === "lit") {
        return lit(left.value + right.value);
      }
      return add(left, right);
    }
    case "mul": {
      const left = foldExpr(expr.left);
      const right = foldExpr(expr.right);
      if (left.kind === "lit" && right.kind === "lit") {
        return lit(left.value * right.value);
      }
      return mul(left, right);
    }
    case "let":
      return letIn(expr.name, foldExpr(expr.value), foldExpr(expr.body));
    default:
      return assertNever(expr);
  }
}

export function formatExpr(expr: Expr): string {
  switch (expr.kind) {
    case "lit":
      return String(expr.value);
    case "var":
      return expr.name;
    case "add":
      return `(${formatExpr(expr.left)} + ${formatExpr(expr.right)})`;
    case "mul":
      return `(${formatExpr(expr.left)} * ${formatExpr(expr.right)})`;
    case "let":
      return `let ${expr.name} = ${formatExpr(expr.value)} in ${formatExpr(expr.body)}`;
    default:
      return assertNever(expr);
  }
}
