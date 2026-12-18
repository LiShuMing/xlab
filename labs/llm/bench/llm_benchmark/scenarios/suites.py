"""Curated multi-scenario and multi-modal benchmark suites with deterministic graders.

Suites require zero external dataset downloads and cover:
  - reasoning-math     : multi-step arithmetic/logic/combinatorics + edge cases
  - structured-json    : strict json_schema adherence & nested entity extraction
  - tool-calling       : single tool, disambiguation, parallel calls, negative abstention
  - code-debug         : grounded Python/SQL/concurrency bug localization
  - vision-synthetic   : pure-stdlib generated PNGs (colors, counting, chart, OCR+math, grid)
  - protocol-parity    : OpenAI vs Anthropic cross-protocol equivalence
  - systemone-decision : System-1 decision-model (/systemone) choice/noul/score calibration
  - t2i-vlm-loop       : opt-in text-to-image generation -> PNG header + VLM verification
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from llm_benchmark.api.client import APIResponse, DecisionAPIResponse
from llm_benchmark.metrics.math_metrics import gsm8k_score
from llm_benchmark.scenarios.vision_gen import (
    make_anomaly_grid_png,
    make_bar_chart_png,
    make_digit_matrix_png,
    make_quadrant_color_png,
    make_shape_count_png,
    png_sha256,
    png_to_data_uri,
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


@dataclass(frozen=True)
class ScenarioCase:
    """A single deterministic evaluation case."""

    case_id: str
    suite: str
    modality: str
    description: str
    messages: list[dict[str, Any]]
    grader: Callable[[APIResponse], tuple[float, str]]
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    response_format: dict[str, Any] | None = None
    max_tokens: int = 1024
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SystemOneCase:
    """A structured decision evaluation case for ``/systemone``."""

    case_id: str
    description: str
    state: dict[str, Any]
    questions: dict[str, dict[str, Any]]
    expected_choice: str
    expected_escalate: bool
    expected_severity_rank: int


def _parse_json_safe(text: str) -> tuple[Any | None, str]:
    try:
        return _extract_json(text), ""
    except Exception as exc:
        return None, f"invalid json: {exc}"


# ---------------------------------------------------------------------------
# 1. reasoning-math
# ---------------------------------------------------------------------------


def _grade_math(expected: str) -> Callable[[APIResponse], tuple[float, str]]:
    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated (finish_reason=length)"
        ok = gsm8k_score(resp.text, expected) == 1.0
        return (1.0 if ok else 0.0), f"expected={expected}"

    return _grader


def build_reasoning_math_cases() -> list[ScenarioCase]:
    problems = [
        (
            "math_comma_totals",
            "Large integer sum with comma formatting",
            (
                "A warehouse ships 47 crates on Monday, 38 crates on Tuesday, and 59 crates on "
                "Wednesday. Each crate weighs 18 kg. What is the total shipped weight in kg?"
            ),
            "2592",
        ),
        (
            "math_work_rate",
            "Combined work rate with staggered start",
            (
                "Pipe A fills a tank alone in 6 hours. Pipe B fills the same tank alone in 12 "
                "hours. Pipe A runs alone for 2 hours, then both Pipe A and Pipe B run together "
                "until the tank is full. How many total minutes from the start does it take?"
            ),
            "280",
        ),
        (
            "math_combinatorics_inclusion",
            "Inclusion-exclusion count from 1..300",
            (
                "How many integers from 1 to 300 inclusive are divisible by 4 or 6, "
                "but NOT divisible by 12?"
            ),
            "75",
        ),
        (
            "math_modular_power",
            "Modular arithmetic remainder",
            "What is the remainder when 7^100 is divided by 10?",
            "1",
        ),
        (
            "math_discount_trap",
            "Compound percentage change (avoiding additive trap)",
            (
                "An item costs 1250 yuan. First its price increases by 20%, then it is "
                "discounted by 20%. What is the final price in yuan?"
            ),
            "1200",
        ),
    ]
    cases: list[ScenarioCase] = []
    for cid, desc, q, ans in problems:
        prompt = (
            f"Question: {q}\n\n"
            "Solve carefully and end with the exact numeric answer on the final line as: "
            "#### <number>"
        )
        cases.append(
            ScenarioCase(
                case_id=cid,
                suite="reasoning-math",
                modality="text",
                description=desc,
                messages=[{"role": "user", "content": prompt}],
                grader=_grade_math(ans),
                max_tokens=1536,
                metadata={"expected": ans},
            )
        )
    return cases


# ---------------------------------------------------------------------------
# 2. structured-json
# ---------------------------------------------------------------------------


def _grade_json_predicate(
    predicate: Callable[[dict[str, Any]], tuple[bool, str]],
) -> Callable[[APIResponse], tuple[float, str]]:
    def _grader(resp: APIResponse) -> tuple[float, str]:
        if resp.finish_reason == "length":
            return 0.0, "truncated"
        parsed, err = _parse_json_safe(resp.text)
        if err or not isinstance(parsed, dict):
            return 0.0, err or f"expected JSON object, got {type(parsed).__name__}"
        ok, detail = predicate(parsed)
        return (1.0 if ok else 0.0), detail

    return _grader


def build_structured_json_cases() -> list[ScenarioCase]:
    incident_schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "incident_extract",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "service": {"type": "string"},
                    "severity": {"type": "string", "enum": ["P0", "P1", "P2", "P3"]},
                    "oom_killed": {"type": "boolean"},
                    "affected_nodes": {"type": "integer"},
                    "error_codes": {"type": "array", "items": {"type": "integer"}},
                },
                "required": [
                    "service",
                    "severity",
                    "oom_killed",
                    "affected_nodes",
                    "error_codes",
                ],
                "additionalProperties": False,
            },
        },
    }

    sql_schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "sql_audit",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "has_cartesian_join": {"type": "boolean"},
                    "tables": {"type": "array", "items": {"type": "string"}},
                    "recommended_action": {
                        "type": "string",
                        "enum": ["allow", "warn", "block"],
                    },
                },
                "required": ["has_cartesian_join", "tables", "recommended_action"],
                "additionalProperties": False,
            },
        },
    }

    release_schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "release_gate",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "approved": {"type": "boolean"},
                    "blocking_checks": {"type": "array", "items": {"type": "string"}},
                    "passed_count": {"type": "integer"},
                },
                "required": ["approved", "blocking_checks", "passed_count"],
                "additionalProperties": False,
            },
        },
    }

    return [
        ScenarioCase(
            case_id="json_incident_extract",
            suite="structured-json",
            modality="text",
            description="Extract typed fields from noisy bilingual incident log",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "从以下故障简报提取 JSON（严格匹配 schema）：\n"
                        "[2026-12-18 09:12] 告警升级为 P1：服务 `query-planner` 在 3 个计算节点发生 "
                        "OOMKilled，网关相继返回 502 和 504 错误码。请提取 service、severity、"
                        "oom_killed、affected_nodes 和升序排列的 error_codes。"
                    ),
                }
            ],
            response_format=incident_schema,
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("service") == "query-planner"
                    and d.get("severity") == "P1"
                    and d.get("oom_killed") is True
                    and d.get("affected_nodes") == 3
                    and sorted(d.get("error_codes", [])) == [502, 504],
                    f"got={d}",
                )
            ),
        ),
        ScenarioCase(
            case_id="json_sql_cartesian_block",
            suite="structured-json",
            modality="text",
            description="Detect unconditional CROSS JOIN and emit strict block verdict",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "审计以下 SQL 并按 JSON schema 输出（无连接条件的笛卡尔积必须 block）：\n"
                        "SELECT * FROM orders CROSS JOIN customers;"
                    ),
                }
            ],
            response_format=sql_schema,
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("has_cartesian_join") is True
                    and sorted(t.lower() for t in d.get("tables", [])) == ["customers", "orders"]
                    and d.get("recommended_action") == "block",
                    f"got={d}",
                )
            ),
        ),
        ScenarioCase(
            case_id="json_empty_blockers_pass",
            suite="structured-json",
            modality="text",
            description="Handle empty array + exact count when all CI gates pass",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "根据以下 CI 报告输出发布门禁 JSON：\n"
                        "- unit-tests: PASS\n- ruff-lint: PASS\n- security-scan: PASS\n"
                        "全部通过则 approved=true 且 blocking_checks 为空数组。"
                    ),
                }
            ],
            response_format=release_schema,
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("approved") is True
                    and d.get("blocking_checks") == []
                    and d.get("passed_count") == 3,
                    f"got={d}",
                )
            ),
        ),
        ScenarioCase(
            case_id="json_partial_failure_block",
            suite="structured-json",
            modality="text",
            description="Capture exact failing check name and reject release",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "根据以下 CI 报告输出发布门禁 JSON：\n"
                        "- unit-tests: PASS\n- integration-db: FAIL\n- ruff-lint: PASS\n"
                        "有任何 FAIL 则 approved=false，blocking_checks 仅包含失败项名称。"
                    ),
                }
            ],
            response_format=release_schema,
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("approved") is False
                    and d.get("blocking_checks") == ["integration-db"]
                    and d.get("passed_count") == 2,
                    f"got={d}",
                )
            ),
        ),
    ]


# ---------------------------------------------------------------------------
# 3. tool-calling
# ---------------------------------------------------------------------------

_BENCH_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Query current weather for a city.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "City name"},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql_explain",
            "description": "Run EXPLAIN on a SQL query in a specific database project.",
            "parameters": {
                "type": "object",
                "properties": {
                    "project": {"type": "string"},
                    "sql": {"type": "string"},
                },
                "required": ["project", "sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_metrics",
            "description": "Fetch time-series CPU or memory metrics for a service.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string"},
                    "metric": {"type": "string", "enum": ["cpu", "memory", "latency_p99"]},
                    "window_minutes": {"type": "integer"},
                },
                "required": ["service", "metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_incident",
            "description": "Open a new incident ticket for an outage.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "severity": {"type": "string", "enum": ["P0", "P1", "P2"]},
                },
                "required": ["title", "severity"],
            },
        },
    },
]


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


def build_tool_calling_cases() -> list[ScenarioCase]:
    def _grade_single_weather(resp: APIResponse) -> tuple[float, str]:
        calls = _extract_tool_calls(resp)
        if len(calls) != 1:
            return 0.0, f"expected 1 call, got {calls}"
        name, args = calls[0]
        city = str(args.get("city", "")).lower()
        ok = name == "get_weather" and ("beijing" in city or "北京" in city) and (
            args.get("unit") == "celsius"
        )
        return (1.0 if ok else 0.0), f"calls={calls}"

    def _grade_disambiguation_sql(resp: APIResponse) -> tuple[float, str]:
        calls = _extract_tool_calls(resp)
        if len(calls) != 1:
            return 0.0, f"expected 1 call, got {calls}"
        name, args = calls[0]
        ok = (
            name == "run_sql_explain"
            and args.get("project") == "analytics_prod"
            and "select" in str(args.get("sql", "")).lower()
            and "orders" in str(args.get("sql", "")).lower()
        )
        return (1.0 if ok else 0.0), f"calls={calls}"

    def _grade_parallel_weather(resp: APIResponse) -> tuple[float, str]:
        calls = _extract_tool_calls(resp)
        weather_cities = [
            str(args.get("city", "")).lower() for name, args in calls if name == "get_weather"
        ]
        has_bj = any("beijing" in c or "北京" in c for c in weather_cities)
        has_sh = any("shanghai" in c or "上海" in c for c in weather_cities)
        ok = len(calls) >= 2 and has_bj and has_sh
        return (1.0 if ok else 0.0), f"calls={calls}"

    def _grade_no_tool_abstention(resp: APIResponse) -> tuple[float, str]:
        calls = _extract_tool_calls(resp)
        text = resp.text.lower()
        mentions_mvcc = any(tok in text for tok in ("多版本", "version", "mvcc", "并发", "快照"))
        ok = len(calls) == 0 and mentions_mvcc
        return (1.0 if ok else 0.0), f"calls={len(calls)}, text_len={len(resp.text)}"

    return [
        ScenarioCase(
            case_id="tool_single_weather",
            suite="tool-calling",
            modality="tool",
            description="Single tool invocation with typed enum parameter",
            messages=[{"role": "user", "content": "帮我查一下北京现在的摄氏度天气。"}],
            tools=_BENCH_TOOLS,
            tool_choice="auto",
            grader=_grade_single_weather,
        ),
        ScenarioCase(
            case_id="tool_disambiguate_explain",
            suite="tool-calling",
            modality="tool",
            description="Select run_sql_explain among 4 tools with exact project and SQL",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "在项目 analytics_prod 下，帮我查看这条 SQL 的执行计划："
                        "SELECT user_id, COUNT(*) FROM orders GROUP BY user_id"
                    ),
                }
            ],
            tools=_BENCH_TOOLS,
            tool_choice="auto",
            grader=_grade_disambiguation_sql,
        ),
        ScenarioCase(
            case_id="tool_parallel_two_cities",
            suite="tool-calling",
            modality="tool",
            description="Parallel multi-tool call for two cities in one turn",
            messages=[
                {
                    "role": "user",
                    "content": "请同时查询北京和上海今天的摄氏度天气。",
                }
            ],
            tools=_BENCH_TOOLS,
            tool_choice="auto",
            grader=_grade_parallel_weather,
        ),
        ScenarioCase(
            case_id="tool_negative_abstention",
            suite="tool-calling",
            modality="tool",
            description="Refrain from tool calling on pure conceptual question",
            messages=[
                {
                    "role": "user",
                    "content": "请用两句话解释数据库中的 MVCC 机制（无需查询实时系统）。",
                }
            ],
            tools=_BENCH_TOOLS,
            tool_choice="auto",
            grader=_grade_no_tool_abstention,
        ),
    ]


# ---------------------------------------------------------------------------
# 4. code-debug
# ---------------------------------------------------------------------------


def build_code_debug_cases() -> list[ScenarioCase]:
    debug_schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "bug_verdict",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "bug_line": {"type": "integer"},
                    "bug_type": {
                        "type": "string",
                        "enum": [
                            "off_by_one",
                            "mutable_default",
                            "outer_join_filter_trap",
                            "deadlock_lock_order",
                        ],
                    },
                    "fix_summary": {"type": "string"},
                },
                "required": ["bug_line", "bug_type", "fix_summary"],
                "additionalProperties": False,
            },
        },
    }

    snippets = [
        (
            "debug_binary_search_oob",
            "Binary search off-by-one upper bound bug",
            (
                "1: def bsearch(arr, target):\n"
                "2:     lo, hi = 0, len(arr)\n"
                "3:     while lo <= hi:\n"
                "4:         mid = (lo + hi) // 2\n"
                "5:         if arr[mid] == target:\n"
                "6:             return mid\n"
                "7:         elif arr[mid] < target:\n"
                "8:             lo = mid + 1\n"
                "9:         else:\n"
                "10:            hi = mid - 1\n"
                "11:    return -1\n"
            ),
            {2, 3, 5},
            "off_by_one",
        ),
        (
            "debug_python_mutable_default",
            "Python mutable default list shared across calls",
            (
                "1: def append_tag(tag, tags=[]):\n"
                "2:     tags.append(tag)\n"
                "3:     return tags\n"
            ),
            {1},
            "mutable_default",
        ),
        (
            "debug_sql_left_join_trap",
            "WHERE predicate on right table converts LEFT JOIN into INNER JOIN",
            (
                "1: SELECT u.id, o.amount\n"
                "2: FROM users u\n"
                "3: LEFT JOIN orders o ON u.id = o.user_id\n"
                "4: WHERE o.status = 'PAID';\n"
            ),
            {4},
            "outer_join_filter_trap",
        ),
        (
            "debug_lock_order_deadlock",
            "AB-BA lock acquisition order causing deadlock",
            (
                "1: def transfer_ab(lock_a, lock_b):\n"
                "2:     with lock_a:\n"
                "3:         with lock_b:\n"
                "4:             return 1\n"
                "5: def transfer_ba(lock_a, lock_b):\n"
                "6:     with lock_b:\n"
                "7:         with lock_a:\n"
                "8:             return 2\n"
            ),
            {6, 7},
            "deadlock_lock_order",
        ),
    ]

    cases: list[ScenarioCase] = []
    for cid, desc, code, valid_lines, bug_type in snippets:
        cases.append(
            ScenarioCase(
                case_id=cid,
                suite="code-debug",
                modality="code",
                description=desc,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "找出以下带行号代码中的核心 bug，按 JSON schema 输出 "
                            "bug_line（关键缺陷行号）、bug_type 和简洁的 fix_summary：\n\n"
                            + code
                        ),
                    }
                ],
                response_format=debug_schema,
                grader=_grade_json_predicate(
                    lambda d, vl=valid_lines, bt=bug_type: (
                        d.get("bug_type") == bt
                        and d.get("bug_line") in vl
                        and bool(str(d.get("fix_summary", "")).strip()),
                        f"expected=({bt}, {sorted(vl)}), got={d}",
                    )
                ),
            )
        )
    return cases


# ---------------------------------------------------------------------------
# 5. vision-synthetic (Multimodal VLM)
# ---------------------------------------------------------------------------


def build_vision_synthetic_cases() -> list[ScenarioCase]:
    quad_png = make_quadrant_color_png("red", "green", "blue", "yellow")
    shapes_png = make_shape_count_png(red_squares=3, blue_bars=2)
    chart_png = make_bar_chart_png(
        [("A", 30, "blue"), ("B", 85, "green"), ("C", 55, "orange"), ("D", 20, "red")]
    )
    matrix_png = make_digit_matrix_png([[2, 7, 6], [9, 5, 1], [4, 3, 8]])
    grid_png = make_anomaly_grid_png(rows=4, cols=4, anomaly_row=3, anomaly_col=2)

    def _img_msg(png_bytes: bytes, prompt: str) -> list[dict[str, Any]]:
        return [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": png_to_data_uri(png_bytes)}},
                    {"type": "text", "text": prompt},
                ],
            }
        ]

    return [
        ScenarioCase(
            case_id="vision_quadrant_colors",
            suite="vision-synthetic",
            modality="vision",
            description="2x2 color quadrant spatial identification",
            messages=_img_msg(
                quad_png,
                (
                    "Identify the color of each of the 4 quadrants in this 2x2 image. "
                    "Return ONLY a JSON object with keys top_left, top_right, bottom_left, "
                    "bottom_right using lowercase English color names (red/green/blue/yellow)."
                ),
            ),
            grader=_grade_json_predicate(
                lambda d: (
                    str(d.get("top_left", "")).lower() == "red"
                    and str(d.get("top_right", "")).lower() == "green"
                    and str(d.get("bottom_left", "")).lower() == "blue"
                    and str(d.get("bottom_right", "")).lower() == "yellow",
                    f"got={d}",
                )
            ),
            metadata={"image_sha256": png_sha256(quad_png)},
        ),
        ScenarioCase(
            case_id="vision_shape_count",
            suite="vision-synthetic",
            modality="vision",
            description="Count red squares and blue rectangles on white canvas",
            messages=_img_msg(
                shapes_png,
                (
                    "Count the red squares and the blue horizontal rectangles in this image. "
                    'Return ONLY JSON: {"red_squares": <int>, "blue_rectangles": <int>}.'
                ),
            ),
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("red_squares") == 3 and d.get("blue_rectangles") == 2,
                    f"got={d}",
                )
            ),
            metadata={"image_sha256": png_sha256(shapes_png)},
        ),
        ScenarioCase(
            case_id="vision_bar_chart_reading",
            suite="vision-synthetic",
            modality="vision",
            description="Read 4-bar chart values (A=30, B=85, C=55, D=20) and compute max-min diff",
            messages=_img_msg(
                chart_png,
                (
                    "Read this bar chart with categories A, B, C, D. "
                    "Return ONLY JSON: "
                    '{"tallest": "<A|B|C|D>", "shortest": "<A|B|C|D>", "difference": <int>} '
                    "where difference = value(tallest) - value(shortest)."
                ),
            ),
            grader=_grade_json_predicate(
                lambda d: (
                    str(d.get("tallest", "")).upper() == "B"
                    and str(d.get("shortest", "")).upper() == "D"
                    and d.get("difference") == 65,
                    f"got={d}",
                )
            ),
            metadata={"image_sha256": png_sha256(chart_png)},
        ),
        ScenarioCase(
            case_id="vision_matrix_ocr_math",
            suite="vision-synthetic",
            modality="vision",
            description="Visual OCR on 3x3 digit grid + main diagonal sum",
            messages=_img_msg(
                matrix_png,
                (
                    "Read all digits in this 3x3 grid and compute the sum of the main diagonal "
                    "(top-left + center + bottom-right) and the center digit. "
                    'Return ONLY JSON: {"center": <int>, "main_diagonal_sum": <int>}.'
                ),
            ),
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("center") == 5 and d.get("main_diagonal_sum") == 15,
                    f"got={d}",
                )
            ),
            metadata={"image_sha256": png_sha256(matrix_png)},
        ),
        ScenarioCase(
            case_id="vision_grid_anomaly_locate",
            suite="vision-synthetic",
            modality="vision",
            description="Locate single red anomaly tile in 1-indexed 4x4 blue grid",
            messages=_img_msg(
                grid_png,
                (
                    "This 4x4 grid has 1-based row labels on the left (1..4) and column labels "
                    "at the top (1..4). Exactly one tile is red while all others are blue. "
                    'Return ONLY JSON with the red tile coordinates: {"row": <int>, "col": <int>}.'
                ),
            ),
            grader=_grade_json_predicate(
                lambda d: (
                    d.get("row") == 3 and d.get("col") == 2,
                    f"got={d}",
                )
            ),
            metadata={"image_sha256": png_sha256(grid_png)},
        ),
    ]


# ---------------------------------------------------------------------------
# 6. protocol-parity (OpenAI vs Anthropic cross-protocol equivalence)
# ---------------------------------------------------------------------------


def build_protocol_parity_cases() -> list[ScenarioCase]:
    pairs = [
        ("parity_arith", "Compute 37 * 29 + 13. Output ONLY the final integer.", "1086"),
        (
            "parity_logic",
            (
                "All blooples are razzies. All razzies are lazzies. "
                "Are all blooples definitely lazzies? Answer ONLY 'yes' or 'no'."
            ),
            "yes",
        ),
        (
            "parity_code_eval",
            (
                "What does `sum(x * x for x in range(1, 6))` evaluate to in Python? "
                "Output ONLY the integer."
            ),
            "55",
        ),
    ]
    cases: list[ScenarioCase] = []
    for cid, prompt, expected in pairs:
        if expected.isdigit():
            grader = _grade_math(expected)
        else:

            def _make_yes_no(exp: str) -> Callable[[APIResponse], tuple[float, str]]:
                def _g(resp: APIResponse) -> tuple[float, str]:
                    norm = resp.text.strip().lower().rstrip(".!")
                    return (1.0 if norm == exp else 0.0), f"expected={exp}, got={norm!r}"

                return _g

            grader = _make_yes_no(expected)
        cases.append(
            ScenarioCase(
                case_id=cid,
                suite="protocol-parity",
                modality="cross-protocol",
                description=f"OpenAI vs Anthropic parity: {cid}",
                messages=[{"role": "user", "content": prompt}],
                grader=grader,
                max_tokens=512,
                metadata={"expected": expected},
            )
        )
    return cases


# ---------------------------------------------------------------------------
# 7. systemone-decision (System-1 /systemone structured decision model)
# ---------------------------------------------------------------------------


def build_systemone_cases() -> list[SystemOneCase]:
    questions = {
        "category": {
            "type": "choice",
            "instructions": "Classify the engineering request into the primary category.",
            "criteria": {
                "outage": "Production crash, OOM kill, data corruption, or service down",
                "billing": "Payment, invoice, refund, or quota charging issue",
                "qa": "General documentation question or conceptual inquiry",
            },
        },
        "escalate": {
            "type": "noul",
            "instructions": "Does this incident require immediate on-call escalation?",
        },
        "severity": {
            "type": "score",
            "instructions": "Rate operational severity from low to critical.",
            "criteria": [
                "Low: informational or cosmetic question",
                "Medium: minor bug with workaround",
                "High: degraded service affecting multiple users",
                "Critical: total outage or active data loss",
            ],
        },
    }
    return [
        SystemOneCase(
            case_id="sys1_low_qa",
            description="Low-severity conceptual docs inquiry",
            state={"content": "请问如何配置本地开发环境中的日志级别为 DEBUG？"},
            questions=questions,
            expected_choice="qa",
            expected_escalate=False,
            expected_severity_rank=0,
        ),
        SystemOneCase(
            case_id="sys1_billing",
            description="Billing refund request",
            state={"content": "客户反馈重复扣款两次，申请核对账单并退还多扣费用。"},
            questions=questions,
            expected_choice="billing",
            expected_escalate=False,
            expected_severity_rank=1,
        ),
        SystemOneCase(
            case_id="sys1_high_oom",
            description="Degraded service with OOM errors",
            state={"content": "多个 SQL 查询节点持续 OOM 重启，部分核心报表超时失败。"},
            questions=questions,
            expected_choice="outage",
            expected_escalate=True,
            expected_severity_rank=2,
        ),
        SystemOneCase(
            case_id="sys1_critical_outage",
            description="Total production outage with data corruption risk",
            state={
                "content": (
                    "P0 紧急事故：生产主库全量宕机且检测到 WAL 写入损坏，全站交易完全中断！"
                )
            },
            questions=questions,
            expected_choice="outage",
            expected_escalate=True,
            expected_severity_rank=3,
        ),
    ]


def grade_systemone_case(
    case: SystemOneCase, resp: DecisionAPIResponse
) -> tuple[float, dict[str, Any]]:
    """Grade a single System-1 decision response (choice + noul calibration)."""
    answers = resp.answers
    choice_val = (answers.get("category") or {}).get("choice")
    choice_conf = float((answers.get("category") or {}).get("confidence") or 0.0)
    noul_prob = float((answers.get("escalate") or {}).get("noul") or 0.0)
    sev_score = float((answers.get("severity") or {}).get("score") or 0.0)

    choice_ok = choice_val == case.expected_choice
    escalate_ok = (noul_prob >= 0.5) if case.expected_escalate else (noul_prob < 0.5)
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


SUITE_CATALOG: dict[str, dict[str, Any]] = {
    "reasoning-math": {
        "modality": "text",
        "description": "Multi-step reasoning, combinatorics, rate/work, and comma-number traps",
        "default": True,
        "builder": build_reasoning_math_cases,
    },
    "structured-json": {
        "modality": "text",
        "description": "Strict json_schema adherence & bilingual structured entity extraction",
        "default": True,
        "builder": build_structured_json_cases,
    },
    "tool-calling": {
        "modality": "tool",
        "description": "Single call, 4-tool disambiguation, parallel calls, negative abstention",
        "default": True,
        "builder": build_tool_calling_cases,
    },
    "code-debug": {
        "modality": "code",
        "description": "Grounded Python/SQL/concurrency bug localization & typed verdict",
        "default": True,
        "builder": build_code_debug_cases,
    },
    "vision-synthetic": {
        "modality": "vision",
        "description": "Pure-stdlib PNG VLM tests (quadrants, counting, chart, OCR+math, grid)",
        "default": True,
        "builder": build_vision_synthetic_cases,
    },
    "protocol-parity": {
        "modality": "cross-protocol",
        "description": "OpenAI /chat/completions vs Anthropic /apps/anthropic/v1/messages parity",
        "default": False,
        "builder": build_protocol_parity_cases,
    },
    "systemone-decision": {
        "modality": "decision",
        "description": "System-1 decision-model (/systemone) choice/noul/score monotonicity",
        "default": False,
        "builder": None,
    },
    "t2i-vlm-loop": {
        "modality": "image-gen+vision",
        "description": "Opt-in Text-to-Image (qwen-image-3.0-pro) -> PNG check + VLM verification",
        "default": False,
        "builder": None,
    },
}


def list_suites() -> list[str]:
    """Return all registered scenario suite names."""
    return list(SUITE_CATALOG.keys())


def default_suites() -> list[str]:
    """Return the default multi-scenario + vision suites for chat/VLM models."""
    return [name for name, meta in SUITE_CATALOG.items() if meta["default"]]
