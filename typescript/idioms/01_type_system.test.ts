import assert from "node:assert/strict";
import test from "node:test";
import {
  ROUTES,
  add,
  evalExpr,
  foldExpr,
  formatExpr,
  letIn,
  lit,
  mul,
  parseUserId,
  variable,
  type EventTopic,
  type EvalResult,
  type RouteName,
  type UnwrapResult,
} from "./01_type_system.ts";

test("branded types and satisfies preserve literal inference", () => {
  const uid = parseUserId("alice_01");
  assert.equal(uid, "alice_01");
  assert.throws(() => parseUserId("bad id!"), RangeError);

  const route: RouteName = "health";
  assert.equal(ROUTES[route].method, "GET");

  const topic: EventTopic<"fold"> = "xlab.fold.completed";
  assert.equal(topic, "xlab.fold.completed");

  const unwrappedCheck: UnwrapResult<EvalResult> = 45;
  assert.equal(unwrappedCheck, 45);
});

test("Rosetta expr: folds let x = 2 + 3 in x * (4 + 5) to 45", () => {
  const program = letIn("x", add(lit(2), lit(3)), mul(variable("x"), add(lit(4), lit(5))));
  const folded = foldExpr(program);

  assert.equal(formatExpr(folded), "let x = 5 in (x * 9)");
  assert.deepEqual(evalExpr(program), { ok: true, value: 45 });
  assert.deepEqual(evalExpr(folded), { ok: true, value: 45 });
});

test("Rosetta expr: folding preserves unbound variable error on 0 * missing", () => {
  const program = mul(lit(0), variable("missing"));
  const folded = foldExpr(program);

  const expected: EvalResult = { ok: false, error: "unbound_var", name: "missing" };
  assert.deepEqual(evalExpr(program), expected);
  assert.deepEqual(evalExpr(folded), expected);
});

test("Rosetta expr: lexical let shadowing does not mutate outer env", () => {
  const env = new Map<string, number>([["x", 10]]);
  const program = add(letIn("x", lit(2), mul(variable("x"), lit(3))), variable("x"));

  assert.deepEqual(evalExpr(foldExpr(program), env), { ok: true, value: 16 });
  assert.equal(env.get("x"), 10);
});
