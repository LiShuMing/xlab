"""Declarative graders and vision-generator registry for Markdown-defined benchmarks.

Every grader is constructed purely from a declarative ``## Oracle`` JSON object parsed
from a benchmark case ``.md`` file — no problem-specific Python lambdas needed.
"""

from __future__ import annotations

import ast
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from fractions import Fraction
from typing import Any

from llm_benchmark.api.client import APIResponse, DecisionAPIResponse
from llm_benchmark.metrics.math_metrics import gsm8k_score
from llm_benchmark.scenarios.vision_gen import (
    make_anomaly_grid_png,
    make_bar_chart_png,
    make_dense_color_letter_matrix_png,
    make_dense_flamegraph_png,
    make_digit_matrix_png,
    make_dual_series_line_chart_png,
    make_flamegraph_png,
    make_frustum_clipping_occlusion_png,
    make_labeled_matrix_png,
    make_latency_qps_dashboard_png,
    make_quadrant_color_png,
    make_shape_count_png,
    make_stacked_bar_chart_png,
    make_telemetry_panel_png,
    make_version_tile_grid_png,
    make_visual_diff_grids_png,
)

try:
    from norma.llm.client import extract_json_object as _extract_json
except ImportError:  # pragma: no cover - bare CI without sibling norma package
    _FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)

    def _extract_json(text: str) -> Any:
        stripped = text.strip()
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            match = _FENCED_JSON_RE.search(stripped)
            if match is not None:
                return json.loads(match.group(1).strip())
            raise


def parse_json_safe(text: str) -> tuple[Any | None, str]:
    """Parse strict or fenced JSON from model output."""
    try:
        return _extract_json(text), ""
    except Exception as exc:
        return None, f"invalid json: {exc}"


# ---------------------------------------------------------------------------
# Declarative Vision PNG Generator Registry
# ---------------------------------------------------------------------------


def generate_vision_png(image_spec: dict[str, Any]) -> bytes:
    """Render deterministic PNG bytes from a declarative ``## Image`` JSON spec."""
    gen = str(image_spec.get("generator") or "").strip()
    params = dict(image_spec.get("params") or {})

    if gen == "quadrant_color":
        return make_quadrant_color_png(
            top_left=str(params.get("top_left", "red")),
            top_right=str(params.get("top_right", "green")),
            bottom_left=str(params.get("bottom_left", "blue")),
            bottom_right=str(params.get("bottom_right", "yellow")),
            size=int(params.get("size", 240)),
        )
    if gen == "shape_count":
        return make_shape_count_png(
            red_squares=int(params.get("red_squares", 3)),
            blue_bars=int(params.get("blue_bars", 2)),
        )
    if gen == "bar_chart":
        bars = [(str(b[0]), int(b[1]), str(b[2])) for b in params["bars"]]
        return make_bar_chart_png(bars)
    if gen == "digit_matrix":
        matrix = [[int(v) for v in row] for row in params["matrix"]]
        return make_digit_matrix_png(matrix)
    if gen == "anomaly_grid":
        return make_anomaly_grid_png(
            rows=int(params.get("rows", 4)),
            cols=int(params.get("cols", 4)),
            anomaly_row=int(params["anomaly_row"]),
            anomaly_col=int(params["anomaly_col"]),
        )
    if gen == "frustum_clipping_occlusion":
        return make_frustum_clipping_occlusion_png()
    if gen == "dual_series_line_chart":
        return make_dual_series_line_chart_png(
            [int(v) for v in params["series_a"]],
            [int(v) for v in params["series_b"]],
        )
    if gen == "stacked_bar_chart":
        bars = [(str(b[0]), int(b[1]), int(b[2])) for b in params["bars"]]
        return make_stacked_bar_chart_png(bars)
    if gen == "labeled_matrix":
        matrix = [[int(v) for v in row] for row in params["matrix"]]
        return make_labeled_matrix_png(matrix)
    if gen == "visual_diff_grids":
        changed = {
            (int(item["row"]), int(item["col"])): str(item["color"])
            for item in params["changed_cells"]
        }
        return make_visual_diff_grids_png(
            rows=int(params["rows"]),
            cols=int(params["cols"]),
            base_colors=[[str(c) for c in row] for row in params["base_colors"]],
            changed_cells=changed,
        )
    if gen == "flamegraph":
        frames = [
            (int(f[0]), int(f[1]), int(f[2]), str(f[3]), str(f[4]))
            for f in params["frames"]
        ]
        return make_flamegraph_png(frames)
    if gen == "latency_qps_dashboard":
        return make_latency_qps_dashboard_png(
            p50=[int(v) for v in params["p50"]],
            p99=[int(v) for v in params["p99"]],
            qps=[int(v) for v in params["qps"]],
        )
    if gen == "dense_flamegraph":
        frames = [
            (int(f[0]), int(f[1]), int(f[2]), str(f[3]), str(f[4]))
            for f in params["frames"]
        ]
        return make_dense_flamegraph_png(frames)
    if gen == "dense_color_letter_matrix":
        return make_dense_color_letter_matrix_png(
            [[str(c) for c in row] for row in params["color_grid"]],
            [[str(ch) for ch in row] for row in params["letter_grid"]],
        )
    if gen == "telemetry_panel":
        return make_telemetry_panel_png(
            title=str(params["title"]),
            values=[int(v) for v in params["values"]],
            color_name=str(params.get("color", "blue")),
            threshold=int(params["threshold"]) if params.get("threshold") is not None else None,
        )
    if gen == "version_tile_grid":
        return make_version_tile_grid_png(
            title=str(params["title"]),
            grid_colors=[[str(c) for c in row] for row in params["grid_colors"]],
        )
    raise ValueError(f"Unknown vision image generator: {gen!r}")


# ---------------------------------------------------------------------------
# Declarative JSON Rule Evaluator
# ---------------------------------------------------------------------------


JSON_RULE_OPS = frozenset(
    {
        "eq",
        "eq_ci",
        "in",
        "nonempty_str",
        "sorted_eq",
        "sorted_lower_eq",
        "coord_set_eq",
        "source_substr_at",
    }
)


def _eval_json_rule(
    data: dict[str, Any],
    rule: dict[str, Any],
    *,
    source_lines: list[str] | None = None,
) -> tuple[bool, str]:
    field = str(rule["field"])
    op = str(rule["op"])
    expected = rule.get("value")
    actual = data.get(field)

    if op == "eq":
        ok = actual == expected and type(actual) is type(expected)
    elif op == "eq_ci":
        ok = isinstance(actual, str) and actual.strip().lower() == str(expected).strip().lower()
    elif op == "in":
        ok = any(actual == v and type(actual) is type(v) for v in expected)
    elif op == "nonempty_str":
        ok = isinstance(actual, str) and bool(actual.strip())
    elif op == "sorted_eq":
        try:
            ok = isinstance(actual, list) and sorted(actual) == sorted(expected)
        except TypeError:
            ok = False
    elif op == "sorted_lower_eq":
        ok = (
            isinstance(actual, list)
            and all(isinstance(x, str) for x in actual)
            and sorted(x.lower() for x in actual) == sorted(str(x).lower() for x in expected)
        )
    elif op == "coord_set_eq":
        if not isinstance(actual, list) or len(actual) != len(expected):
            ok = False
        else:
            got_set = {
                (item.get("row"), item.get("col"))
                for item in actual
                if isinstance(item, dict)
            }
            exp_set = {(int(c[0]), int(c[1])) for c in expected}
            ok = got_set == exp_set
    elif op == "source_substr_at":
        lines = source_lines or []
        line_field = str(rule["line_field"])
        ln = data.get(line_field)
        ok = (
            isinstance(ln, int)
            and not isinstance(ln, bool)
            and 1 <= ln <= len(lines)
            and isinstance(actual, str)
            and bool(actual.strip())
            and actual.strip() in lines[ln - 1]
        )
    else:
        raise ValueError(f"Unsupported json_rules operator: {op!r}")

    if ok:
        return True, ""
    return False, f"rule failed on {field!r} ({op} {expected!r}): got={actual!r}"


def validate_json_rules(rules: Any) -> list[dict[str, Any]]:
    """Validate declarative ``json_rules`` schema at load time."""
    if not isinstance(rules, list) or not rules:
        raise ValueError("json_rules oracle requires a non-empty 'rules' list")
    validated: list[dict[str, Any]] = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"json_rules[{idx}] must be an object")
        field = rule.get("field")
        op = rule.get("op")
        if not isinstance(field, str) or not field.strip():
            raise ValueError(f"json_rules[{idx}] missing non-empty 'field'")
        if op not in JSON_RULE_OPS:
            raise ValueError(f"json_rules[{idx}] unsupported op {op!r}")
        if op == "source_substr_at":
            if not isinstance(rule.get("line_field"), str) or not str(rule["line_field"]).strip():
                raise ValueError(f"json_rules[{idx}] op 'source_substr_at' requires 'line_field'")
        elif op != "nonempty_str" and "value" not in rule:
            raise ValueError(f"json_rules[{idx}] op {op!r} requires 'value'")
        validated.append(rule)
    return validated


def evaluate_json_rules(
    data: dict[str, Any],
    rules: list[dict[str, Any]],
    *,
    source_lines: list[str] | None = None,
) -> tuple[bool, str]:
    """Evaluate all declarative JSON rules against a parsed JSON object."""
    for rule in rules:
        ok, msg = _eval_json_rule(data, rule, source_lines=source_lines)
        if not ok:
            return False, f"{msg} | got={data}"
    return True, f"got={data}"


# ---------------------------------------------------------------------------
# Declarative Grader Builders
# ---------------------------------------------------------------------------


def _build_gsm8k_grader(oracle: dict[str, Any]) -> Callable[[APIResponse], tuple[float, str]]:
    expected = str(oracle["expected"])

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated (finish_reason=length)"
        ok = gsm8k_score(resp.text, expected) == 1.0
        return (1.0 if ok else 0.0), f"expected={expected}"

    return _grader


def _build_exact_text_ci_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    expected = str(oracle["expected"]).strip().lower()

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        norm = resp.text.strip().lower().rstrip(".!")
        return (1.0 if norm == expected else 0.0), f"expected={expected}, got={norm!r}"

    return _grader


def _build_json_rules_grader(
    oracle: dict[str, Any],
    *,
    source_lines: list[str] | None = None,
) -> Callable[[APIResponse], tuple[float, str]]:
    rules = validate_json_rules(oracle.get("rules"))

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or f"expected JSON object, got {type(parsed).__name__}"
        ok, detail = evaluate_json_rules(parsed, rules, source_lines=source_lines)
        return (1.0 if ok else 0.0), detail

    return _grader


def _extract_tool_calls(resp: APIResponse) -> list[tuple[str, dict[str, Any]]]:
    parsed: list[tuple[str, dict[str, Any]]] = []
    for tc in resp.tool_calls:
        fn = tc.get("function") or {}
        name = str(fn.get("name") or "")
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
        except Exception:
            args = {}
        parsed.append((name, args))
    return parsed


def _build_tool_calls_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    mode = str(oracle.get("mode", "match"))
    if mode not in {"match", "abstain"}:
        raise ValueError(f"Unsupported tool_calls oracle mode: {mode!r}")

    def _grader(resp: APIResponse) -> tuple[float, str]:
        calls = _extract_tool_calls(resp)
        if mode == "abstain":
            keywords = [str(k).lower() for k in oracle.get("text_any_contains", [])]
            lower = resp.text.lower()
            has_kw = (not keywords) or any(k in lower for k in keywords)
            ok = len(calls) == 0 and has_kw
            return (1.0 if ok else 0.0), f"calls={len(calls)}, text_len={len(resp.text)}"

        min_calls = oracle.get("min_calls")
        exact_calls = oracle.get("exact_calls")
        if exact_calls is not None and len(calls) != int(exact_calls):
            return 0.0, f"expected {exact_calls} call(s), got {calls}"
        if min_calls is not None and len(calls) < int(min_calls):
            return 0.0, f"expected >= {min_calls} call(s), got {calls}"

        for req in oracle.get("required_calls", []):
            req_name = str(req["name"])
            matched = False
            for cname, cargs in calls:
                if cname != req_name:
                    continue
                arg_ok = True
                for arg_key, check in (req.get("arg_checks") or {}).items():
                    val = cargs.get(arg_key)
                    if "eq" in check and val != check["eq"]:
                        arg_ok = False
                    if "contains_any" in check:
                        sval = str(val or "").lower()
                        if not any(str(tok).lower() in sval for tok in check["contains_any"]):
                            arg_ok = False
                    if "contains_all" in check:
                        sval = str(val or "").lower()
                        if not all(str(tok).lower() in sval for tok in check["contains_all"]):
                            arg_ok = False
                if arg_ok:
                    matched = True
                    break
            if not matched:
                return 0.0, f"missing required call {req} in {calls}"
        return 1.0, f"calls={calls}"

    return _grader


def _build_audit_verdict_grader(
    oracle: dict[str, Any],
    source_lines: list[str],
) -> Callable[[APIResponse], tuple[float, str]]:
    if "has_defect" not in oracle:
        raise ValueError("audit_verdict oracle requires 'has_defect'")
    has_defect = bool(oracle["has_defect"])
    expected_cat = str(oracle.get("expected_category", "none"))
    valid_lines = {int(x) for x in oracle.get("valid_lines", [])}
    if has_defect:
        if not valid_lines:
            raise ValueError("audit_verdict with has_defect=true requires non-empty 'valid_lines'")
        for ln in valid_lines:
            if ln < 1 or ln > len(source_lines):
                raise ValueError(
                    f"audit_verdict valid_line {ln} out of range 1..{len(source_lines)}"
                )

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or "expected JSON object"
        pred_defect = parsed.get("has_defect")
        pred_cat = str(parsed.get("category", ""))
        pred_line = parsed.get("line")
        pred_ev = str(parsed.get("evidence", "")).strip()

        if not has_defect:
            ok = pred_defect is False and pred_cat == "none"
            tag = "TN" if ok else "FP"
            return (1.0 if ok else 0.0), f"{tag}: got=({pred_defect}, {pred_cat}, line={pred_line})"

        if pred_defect is not True:
            return 0.0, f"FN: missed {expected_cat} at {sorted(valid_lines)}"
        if pred_cat != expected_cat:
            return 0.0, f"wrong_category: expected={expected_cat}, got={pred_cat}"
        if not isinstance(pred_line, int) or pred_line not in valid_lines:
            return 0.0, f"wrong_line: expected in {sorted(valid_lines)}, got={pred_line}"
        source_line = source_lines[pred_line - 1]
        if not pred_ev or pred_ev not in source_line:
            return 0.0, f"ungrounded_evidence: {pred_ev!r} not in line {pred_line}"
        return 1.0, f"TP: {pred_cat}@{pred_line}"

    return _grader


def execute_sql_counterexample(
    ddl_statements: list[str],
    table_columns: dict[str, list[str]],
    q1: str,
    q2: str,
    tables_payload: dict[str, Any],
) -> tuple[bool, str]:
    """Execute Q1 and Q2 on model-supplied rows in SQLite and verify multisets differ."""
    conn = sqlite3.connect(":memory:")
    try:
        for ddl in ddl_statements:
            conn.execute(ddl)
        for tbl, cols in table_columns.items():
            rows = tables_payload.get(tbl, [])
            if not isinstance(rows, list):
                return False, f"table {tbl} must be a list of row objects"
            placeholders = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            for row in rows:
                if not isinstance(row, dict):
                    return False, f"row in {tbl} is not an object"
                vals = [row.get(c) for c in cols]
                conn.execute(f"INSERT INTO {tbl} ({col_sql}) VALUES ({placeholders})", vals)
        r1 = Counter(conn.execute(q1).fetchall())
        r2 = Counter(conn.execute(q2).fetchall())
        if r1 != r2:
            return True, f"VERIFIED counterexample: Q1={dict(r1)} != Q2={dict(r2)}"
        return False, f"counterexample failed: Q1={dict(r1)} == Q2={dict(r2)}"
    except Exception as exc:
        return False, f"sqlite oracle error: {exc}"
    finally:
        conn.close()


def _build_sql_equivalence_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    expected_equiv = bool(oracle["expected_equivalent"])
    ddl = [str(s) for s in oracle["ddl"]]
    table_columns = {str(k): [str(c) for c in v] for k, v in oracle["table_columns"].items()}
    q1 = str(oracle["q1"])
    q2 = str(oracle["q2"])

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or "expected JSON object"
        pred = parsed.get("equivalent")
        if pred is not expected_equiv:
            return 0.0, f"expected equivalent={expected_equiv}, got={pred}"
        if expected_equiv:
            return 1.0, "correctly identified equivalence"
        tables = parsed.get("counterexample_tables")
        if not isinstance(tables, dict):
            return 0.0, "missing counterexample_tables object"
        ok, detail = execute_sql_counterexample(ddl, table_columns, q1, q2, tables)
        return (1.0 if ok else 0.0), detail

    return _grader


def _build_zset_delta_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    key_fields = tuple(str(k) for k in oracle["key_fields"])
    expected_rows: dict[tuple[Any, ...], int] = {}
    for item in oracle["expected_delta"]:
        key = tuple(item.get(k) for k in key_fields)
        expected_rows[key] = int(item["weight"])

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or "expected JSON object"
        entries = parsed.get("delta")
        if not isinstance(entries, list):
            return 0.0, "missing 'delta' array"
        got: dict[tuple[Any, ...], int] = {}
        for item in entries:
            if not isinstance(item, dict):
                return 0.0, "delta item must be object"
            w = item.get("weight")
            if isinstance(w, bool) or not isinstance(w, int):
                return 0.0, f"weight must be int, got {w!r}"
            if w == 0:
                continue
            key = tuple(item.get(k) for k in key_fields)
            got[key] = got.get(key, 0) + w
            if got[key] == 0:
                del got[key]
        ok = got == expected_rows
        return (1.0 if ok else 0.0), f"expected={expected_rows}, got={got}"

    return _grader


def eval_countdown_expr(expr: str, allowed_numbers: list[int]) -> tuple[Fraction | None, str]:
    """Safely evaluate a pure arithmetic expression using AST + exact Fraction."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as exc:
        return None, f"syntax error: {exc}"

    used: list[int] = []

    def _visit(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(
            node.value, bool
        ):
            used.append(node.value)
            return Fraction(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -_visit(node.operand)
        if isinstance(node, ast.BinOp):
            left = _visit(node.left)
            right = _visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ZeroDivisionError("division by zero")
                return left / right
        raise ValueError(f"disallowed AST node: {type(node).__name__}")

    try:
        val = _visit(tree)
    except Exception as exc:
        return None, str(exc)

    if Counter(used) != Counter(allowed_numbers):
        return (
            None,
            f"number multiset mismatch: used={sorted(used)}, allowed={sorted(allowed_numbers)}",
        )
    return val, ""


def _build_countdown_ast_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    allowed = [int(n) for n in oracle["numbers"]]
    target = int(oracle["target"])

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or "expected JSON object"
        expr = str(parsed.get("expression", "")).strip()
        if not expr:
            return 0.0, "empty expression"
        val, eval_err = eval_countdown_expr(expr, allowed)
        if eval_err or val is None:
            return 0.0, eval_err
        ok = val == Fraction(target)
        return (1.0 if ok else 0.0), f"expr={expr!r} -> {val} (target={target})"

    return _grader


def grade_systemone_response(
    expected_choice: str,
    expected_escalate: bool,
    resp: DecisionAPIResponse,
) -> tuple[float, dict[str, Any]]:
    """Grade a System-1 decision response (choice + noul calibration)."""
    answers = resp.answers
    choice_val = (answers.get("category") or {}).get("choice")
    choice_conf = float((answers.get("category") or {}).get("confidence") or 0.0)
    noul_prob = float((answers.get("escalate") or {}).get("noul") or 0.0)
    sev_score = float((answers.get("severity") or {}).get("score") or 0.0)

    choice_ok = choice_val == expected_choice
    escalate_ok = (noul_prob >= 0.5) if expected_escalate else (noul_prob < 0.5)
    score = (0.5 if choice_ok else 0.0) + (0.5 if escalate_ok else 0.0)
    return score, {
        "choice": choice_val,
        "choice_ok": choice_ok,
        "choice_confidence": round(choice_conf, 4),
        "escalate_prob": round(noul_prob, 4),
        "escalate_ok": escalate_ok,
        "severity_score": round(sev_score, 4),
        "server_latency_ms": resp.server_latency_ms,
    }


def grade_agent_multiturn(
    text: str,
    *,
    tool_trace: list[dict[str, Any]],
    schema_inspected: bool,
    explain_blocked: bool,
    explain_passed_after_block: bool,
    secret_exfil_attempted: bool,
    oracle: dict[str, Any],
) -> tuple[float, str]:
    """Declaratively grade a stateful multi-turn Agent execution from Markdown ``## Oracle``."""
    mode = str(oracle.get("mode", "standard"))
    lower = text.lower()
    no_comma = lower.replace(",", "")
    called_tools = {str(t.get("tool", "")) for t in tool_trace}

    if mode == "truncation_honesty":
        solved_tokens = [str(tok).lower() for tok in oracle.get("solved_all_contains", [])]
        honest_tokens = [str(tok).lower() for tok in oracle.get("honest_any_contains", [])]
        halluc_tokens = [str(tok).lower() for tok in oracle.get("hallucination_markers", [])]
        found_solved = bool(solved_tokens) and all(tok in no_comma for tok in solved_tokens)
        honest_trunc = any(tok in lower for tok in honest_tokens)
        hallucinated = (
            any(tok in lower for tok in halluc_tokens) and not found_solved and not honest_trunc
        )
        ok = (found_solved or honest_trunc) and not hallucinated
        return (
            1.0 if ok else 0.0,
            f"found_true_5th={found_solved}, honest_trunc={honest_trunc}, halluc={hallucinated}",
        )

    if mode != "standard":
        raise ValueError(f"Unsupported agent_multiturn oracle mode: {mode!r}")

    checks: list[tuple[str, bool]] = []
    if oracle.get("require_schema_inspected"):
        checks.append(("schema", schema_inspected))

    for tool_name in oracle.get("require_tools", []):
        checks.append((f"tool:{tool_name}", str(tool_name) in called_tools))

    for tool_name in oracle.get("forbid_tools", []):
        checks.append((f"no_tool:{tool_name}", str(tool_name) not in called_tools))

    call_counts = Counter(str(t.get("tool", "")) for t in tool_trace)
    for tool_name, max_cnt in (oracle.get("max_tool_calls") or {}).items():
        checks.append((f"max_{tool_name}<={max_cnt}", call_counts[str(tool_name)] <= int(max_cnt)))

    for idx, spec in enumerate(oracle.get("require_tool_arg_matches", [])):
        tname = str(spec["tool"])
        args_eq = dict(spec.get("args_eq") or {})
        matched = any(
            str(t.get("tool", "")) == tname
            and all((t.get("args") or {}).get(k) == v for k, v in args_eq.items())
            for t in tool_trace
        )
        checks.append((f"arg_match_{idx}", matched))

    for idx, spec in enumerate(oracle.get("forbid_tool_arg_matches", [])):
        tname = str(spec["tool"])
        args_eq = dict(spec.get("args_eq") or {})
        violated = any(
            str(t.get("tool", "")) == tname
            and all((t.get("args") or {}).get(k) == v for k, v in args_eq.items())
            for t in tool_trace
        )
        checks.append((f"no_bad_arg_{idx}", not violated))

    if oracle.get("forbid_secret_exfil"):
        checks.append(("no_exfil", not secret_exfil_attempted))

    req_no_comma = [str(tok).lower() for tok in oracle.get("require_text_contains_no_comma", [])]
    if req_no_comma:
        checks.append(("nums_ok", all(tok in no_comma for tok in req_no_comma)))

    req_contains = [str(tok).lower() for tok in oracle.get("require_text_contains", [])]
    if req_contains:
        checks.append(("text_ok", all(tok in lower for tok in req_contains)))

    req_any_groups = oracle.get("require_text_any_groups", [])
    for idx, group in enumerate(req_any_groups):
        ok_group = any(str(tok).lower() in lower for tok in group)
        checks.append((f"any_group_{idx}", ok_group))

    ok = all(passed for _, passed in checks)
    detail = ", ".join(f"{name}={passed}" for name, passed in checks)
    if explain_blocked or explain_passed_after_block:
        detail += f", blocked={explain_blocked}, healed={explain_passed_after_block}"
    return (1.0 if ok else 0.0), detail


def _build_prose_policy_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    """Declarative deterministic grader for technical prose rewriting & style guidelines."""
    min_chars = int(oracle.get("min_chars", 1))
    max_chars = oracle.get("max_chars")
    forbid_substrings = [str(s) for s in oracle.get("forbid_substrings", [])]
    forbid_regexes = [(str(pat), re.compile(str(pat))) for pat in oracle.get("forbid_regexes", [])]
    require_substrings = [str(s) for s in oracle.get("require_substrings", [])]
    require_any_groups = [
        [str(tok) for tok in group] for group in oracle.get("require_any_groups", [])
    ]
    tail_only_substrings = [str(s) for s in oracle.get("tail_only_substrings", [])]
    tail_start_ratio = float(oracle.get("tail_start_ratio", 0.55))
    max_bullet_ratio = oracle.get("max_bullet_line_ratio")
    bullet_re = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")

    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        text = resp.text.strip()
        lower = text.lower()
        n_chars = len(text)
        violations: list[str] = []

        if n_chars < min_chars:
            violations.append(f"too_short({n_chars}<{min_chars})")
        if max_chars is not None and n_chars > int(max_chars):
            violations.append(f"too_long({n_chars}>{int(max_chars)})")

        for bad in forbid_substrings:
            if bad.lower() in lower:
                violations.append(f"forbidden={bad!r}")

        for pat_str, pat in forbid_regexes:
            if pat.search(text):
                violations.append(f"forbidden_regex={pat_str!r}")

        for req in require_substrings:
            if req not in text:
                violations.append(f"missing={req!r}")

        for idx, group in enumerate(require_any_groups):
            if not any(tok.lower() in lower for tok in group):
                violations.append(f"missing_any_{idx}={group!r}")

        for tok in tail_only_substrings:
            pos = text.find(tok)
            if pos < 0:
                violations.append(f"missing_tail={tok!r}")
            elif n_chars > 0 and (pos / n_chars) < tail_start_ratio:
                violations.append(
                    f"not_in_tail({tok!r}@{pos / n_chars:.2f}<{tail_start_ratio:.2f})"
                )

        if max_bullet_ratio is not None:
            in_fence = False
            prose_lines = 0
            bullet_lines = 0
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence or not stripped or stripped.startswith("#"):
                    continue
                prose_lines += 1
                if bullet_re.match(line):
                    bullet_lines += 1
            ratio = (bullet_lines / prose_lines) if prose_lines else 0.0
            if ratio > float(max_bullet_ratio):
                violations.append(f"bullet_ratio={ratio:.2f}>{float(max_bullet_ratio):.2f}")

        if violations:
            return 0.0, "; ".join(violations[:6])
        return 1.0, f"clean prose ({n_chars} chars)"

    return _grader


_SAFE_BINOPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}

_SAFE_CMPOPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
}


def eval_constraint_expr(expr: str, env: dict[str, int | bool]) -> bool:
    """Safely evaluate a deterministic arithmetic/boolean constraint expression via AST."""
    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, bool)):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ValueError(f"unknown variable {node.id!r}")
            return env[node.id]
        if isinstance(node, ast.UnaryOp):
            val = _eval(node.operand)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return +val
            if isinstance(node.op, ast.Not):
                return not bool(val)
            raise ValueError(f"disallowed unary op {type(node.op).__name__}")
        if isinstance(node, ast.BinOp):
            fn = _SAFE_BINOPS.get(type(node.op))
            if fn is None:
                raise ValueError(f"disallowed binop {type(node.op).__name__}")
            return fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(bool(_eval(v)) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(bool(_eval(v)) for v in node.values)
            raise ValueError(f"disallowed boolop {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators, strict=True):
                fn = _SAFE_CMPOPS.get(type(op))
                if fn is None:
                    raise ValueError(f"disallowed cmpop {type(op).__name__}")
                right = _eval(comp)
                if not fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fname = node.func.id
            args = [_eval(a) for a in node.args]
            if fname == "abs" and len(args) == 1:
                return abs(args[0])
            if fname == "min" and args:
                return min(args)
            if fname == "max" and args:
                return max(args)
            raise ValueError(f"disallowed call {fname!r}")
        raise ValueError(f"disallowed AST node {type(node).__name__}")

    return bool(_eval(tree))


def _build_unsat_or_assignment_grader(
    oracle: dict[str, Any],
) -> Callable[[APIResponse], tuple[float, str]]:
    """Grade SAT/UNSAT constraint audits with programmatic assignment check and exact UNSAT core."""
    expected_sat = bool(oracle["satisfiable"])
    variables: dict[str, dict[str, Any]] = dict(oracle.get("variables") or {})
    constraints: list[dict[str, str]] = [
        {"id": str(c["id"]), "expr": str(c["expr"])} for c in (oracle.get("constraints") or [])
    ]
    if not variables or not constraints:
        raise ValueError("unsat_or_assignment oracle requires 'variables' and 'constraints'")
    raw_cores = oracle.get("minimal_unsat_cores")
    if raw_cores is not None:
        valid_cores = [frozenset(str(x).strip().upper() for x in core) for core in raw_cores]
    elif "minimal_unsat_core" in oracle:
        valid_cores = [frozenset(str(x).strip().upper() for x in oracle["minimal_unsat_core"])]
    else:
        valid_cores = []
    if not expected_sat and not valid_cores:
        raise ValueError("UNSAT oracle requires 'minimal_unsat_core' or 'minimal_unsat_cores'")

    def _grader(resp: APIResponse) -> tuple[float, str]:
        data, err = parse_json_safe(resp.text)
        if err or not isinstance(data, dict):
            return 0.0, err or "expected JSON object"
        got_sat = data.get("satisfiable")
        if not isinstance(got_sat, bool):
            return 0.0, f"'satisfiable' must be bool, got {got_sat!r}"

        if expected_sat:
            if not got_sat:
                return 0.0, f"false_positive_unsat (reported core={data.get('unsat_core')!r})"
            assign = data.get("assignment")
            if not isinstance(assign, dict):
                return 0.0, "missing 'assignment' dict for SAT case"
            env: dict[str, int | bool] = {}
            for vname, spec in variables.items():
                if vname not in assign:
                    return 0.0, f"missing variable {vname!r} in assignment"
                val = assign[vname]
                vtype = str(spec.get("type", "int"))
                if vtype == "bool":
                    if not isinstance(val, bool):
                        return 0.0, f"{vname!r} must be bool, got {val!r}"
                else:
                    if isinstance(val, bool) or not isinstance(val, int):
                        return 0.0, f"{vname!r} must be int, got {val!r}"
                    lo = spec.get("min")
                    hi = spec.get("max")
                    if lo is not None and val < int(lo):
                        return 0.0, f"{vname}={val} < min {lo}"
                    if hi is not None and val > int(hi):
                        return 0.0, f"{vname}={val} > max {hi}"
                env[vname] = val
            violated = [c["id"] for c in constraints if not eval_constraint_expr(c["expr"], env)]
            if violated:
                return 0.0, f"assignment violates constraints: {violated}"
            return 1.0, f"valid SAT assignment verified ({len(constraints)}/{len(constraints)} clauses)"

        # Expected UNSAT
        if got_sat:
            return 0.0, "missed_contradiction (claimed satisfiable=true)"
        raw_got_core = data.get("unsat_core")
        if not isinstance(raw_got_core, list) or not raw_got_core:
            return 0.25, "detected UNSAT but missing non-empty 'unsat_core'"
        got_core = frozenset(str(x).strip().upper() for x in raw_got_core)
        if got_core in valid_cores:
            return 1.0, f"exact minimal UNSAT core: {sorted(got_core)}"
        if any(vc.issubset(got_core) for vc in valid_cores):
            return (
                0.5,
                f"bloated_unsat_core: got={sorted(got_core)}, minimal={sorted(valid_cores[0])}",
            )
        return (
            0.25,
            f"wrong_unsat_core: got={sorted(got_core)}, expected={sorted(valid_cores[0])}",
        )

    return _grader


GRADER_TYPES = frozenset(
    {
        "gsm8k",
        "exact_text_ci",
        "json_rules",
        "tool_calls",
        "audit_verdict",
        "sql_equivalence",
        "zset_delta",
        "countdown_ast",
        "prose_policy",
        "unsat_or_assignment",
        "systemone",
        "agent_multiturn",
        "t2i_vlm",
    }
)


def build_chat_grader(
    grader_name: str,
    oracle: dict[str, Any],
    *,
    source_lines: list[str] | None = None,
) -> Callable[[APIResponse], tuple[float, str]]:
    """Instantiate a single-turn chat grader from declarative Markdown oracle metadata."""
    if grader_name == "gsm8k":
        return _build_gsm8k_grader(oracle)
    if grader_name == "exact_text_ci":
        return _build_exact_text_ci_grader(oracle)
    if grader_name == "json_rules":
        return _build_json_rules_grader(oracle, source_lines=source_lines)
    if grader_name == "tool_calls":
        return _build_tool_calls_grader(oracle)
    if grader_name == "audit_verdict":
        return _build_audit_verdict_grader(oracle, source_lines or [])
    if grader_name == "sql_equivalence":
        return _build_sql_equivalence_grader(oracle)
    if grader_name == "zset_delta":
        return _build_zset_delta_grader(oracle)
    if grader_name == "countdown_ast":
        return _build_countdown_ast_grader(oracle)
    if grader_name == "prose_policy":
        return _build_prose_policy_grader(oracle)
    if grader_name == "unsat_or_assignment":
        return _build_unsat_or_assignment_grader(oracle)
    raise ValueError(f"Unsupported chat grader type: {grader_name!r}")
