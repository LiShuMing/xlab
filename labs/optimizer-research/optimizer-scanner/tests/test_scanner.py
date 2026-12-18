"""Synthetic offline regressions; no third-party source tree or API credentials needed."""

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from vela_optimizer_scanner.cli import ENGINE_DIR, main
from vela_optimizer_scanner.comparison import DiffMatrixGenerator, ScoringEngine
from vela_optimizer_scanner.config import get_settings
from vela_optimizer_scanner.enumerator import RuleEnumerator
from vela_optimizer_scanner.harness import AnalysisHarness
from vela_optimizer_scanner.models import (
    Language,
    OptimizerFramework,
    RuleCategory,
    Task,
    task_from_dict,
    task_to_dict,
)
from vela_optimizer_scanner.scanners import (
    CppClassScanner,
    CppFunctionScanner,
    CScanner,
    JavaScanner,
    OptgenScanner,
)


@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    import os

    for key in list(os.environ):
        if key.startswith(("LLM_", "ANTHROPIC_", "OPENAI_")) or key in {"ENV_PATH", "LOG_LEVEL"}:
            monkeypatch.delenv(key)

    def forbidden(*args, **kwargs):
        raise AssertionError("Network is forbidden in synthetic tests")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def configuration(
    tmp_path, engine="synthetic", language="java", framework="cascades", patterns=None, hints=None
):
    config_dir = tmp_path / "configs"
    config_dir.mkdir(exist_ok=True)
    path = config_dir / f"{engine}.yaml"
    data = {
        "engine_id": engine,
        "display_name": engine,
        "version": "synthetic-1",
        "language": language,
        "optimizer_framework": framework,
        "optimizer_root": ".",
        "scanner_hints": hints or {},
        "patterns": patterns
        or {
            "rbo_rules": {
                "glob": "rules/*.java",
                "class_pattern": r"class \w+Rule\s+extends\s+BaseRule",
            }
        },
    }
    path.write_text(yaml.safe_dump(data))
    return path


def basic_task(engine="one", **kwargs):
    return Task(
        task_id=f"{engine}::rbo_rules::PushRule",
        engine_id=engine,
        category=RuleCategory.RBO,
        rule_name="PushRule",
        source_file="rules/PushRule.java",
        source_snippet="class PushRule {}",
        optimizer_framework=OptimizerFramework.CASCADES,
        language=Language.JAVA,
        metadata={"source_sha256": "synthetic-sha", "analysis_input_sha256": "synthetic-inputs"},
        **kwargs,
    )


def queue(tmp_path, tasks):
    path = tmp_path / "task_queue.json"
    path.write_text(json.dumps([task_to_dict(task) for task in tasks]))
    return path


def enumerate_args(tmp_path, config_path, source):
    return [
        "--engines",
        config_path.stem,
        "--engines-dir",
        str(config_path.parent),
        "--source-root",
        str(source),
        "--output-dir",
        str(tmp_path / "runtime"),
    ]


def test_globs_preserve_directories_and_brace_alternatives(tmp_path):
    write(tmp_path, "rules/A.h", "")
    write(tmp_path, "rules/A.cpp", "")
    write(tmp_path, "rules/nested/B.h", "")
    write(tmp_path, "nested/rules/C.h", "")
    scanner = CppClassScanner({"optimizer_root": "."}, tmp_path)
    assert [p.name for p in scanner._find_files("rules/*.{cpp,h}")] == ["A.cpp", "A.h"]
    assert [p.name for p in scanner._find_files("**/rules/*.h")] == ["C.h", "A.h"]
    assert [p.name for p in scanner._find_files("rules/**/*.h")] == ["A.h", "B.h"]


@pytest.mark.parametrize("configured", ["../outside", "/tmp"])
def test_optimizer_root_must_be_relative(tmp_path, configured):
    with pytest.raises(ValueError, match="relative"):
        CScanner({"optimizer_root": configured}, tmp_path)._find_files("*.c")


def test_symlink_escape_rejected(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    outside = write(tmp_path, "outside.java", "secret synthetic")
    (root / "Escape.java").symlink_to(outside)
    with pytest.raises(ValueError, match="escapes"):
        JavaScanner({"optimizer_root": "."}, root)._find_files("*.java")


@pytest.mark.parametrize("ast", [False, True])
def test_java_filter_rejects_unrelated_classes(tmp_path, ast):
    write(
        tmp_path,
        "rules/Rules.java",
        "class PushRule extends BaseRule { void transform() {} }\nclass Irrelevant extends Other {}\n",
    )
    config = configuration(tmp_path, hints={"java_ast_parser": ast})
    tasks = RuleEnumerator(config, tmp_path).generate_tasks(
        RuleEnumerator(config, tmp_path).enumerate_rules()
    )
    assert [t.rule_name for t in tasks] == ["PushRule"]
    assert tasks[0].optimizer_framework is OptimizerFramework.CASCADES
    assert tasks[0].language is Language.JAVA
    assert tasks[0].source_file == "rules/Rules.java"


def test_java_statistics_category_is_scanned(tmp_path):
    write(tmp_path, "Stats.java", "class Stats { int estimate() { return 1; } }")
    conf = {
        "optimizer_root": ".",
        "patterns": {"statistics": {"glob": "*.java", "class_pattern": "class Stats"}},
    }
    result = JavaScanner(conf, tmp_path).scan()
    assert len(result) == 1 and result[0].category == "statistics"


@pytest.mark.parametrize(
    "scanner,filename,pattern,source,expected",
    [
        (
            CppClassScanner,
            "Rule.h",
            {"class_pattern": r"class PushRule\s*:\s*public Rule"},
            "class PushRule : public Rule { void transform() { act(); } };",
            "PushRule",
        ),
        (
            CppFunctionScanner,
            "Rule.cpp",
            {"func_pattern": r"bool\s+tryPush\([^)]*\)"},
            "bool tryPush(Node n) { return true; }",
            "tryPush",
        ),
        (
            CScanner,
            "rule.c",
            {"func_pattern": r"int\s+estimate\([^)]*\)"},
            "int estimate(void) { return 1; }",
            "estimate",
        ),
    ],
)
def test_cpp_and_c_extractors(tmp_path, scanner, filename, pattern, source, expected):
    write(tmp_path, filename, source)
    conf = {"optimizer_root": ".", "patterns": {"statistics": {"glob": filename, **pattern}}}
    result = scanner(conf, tmp_path).scan()
    assert [r.rule_name for r in result] == [expected]
    assert result[0].source_snippet.count("{") == result[0].source_snippet.count("}")


def test_optgen_filter_and_generated_source(tmp_path):
    write(
        tmp_path,
        "norm/rules.opt",
        "[Push, Normalize]\n(A $x) => (B $x)\n[Explore, Explore]\n(B $x) => (C $x)\n",
    )
    write(tmp_path, "norm/rules_gen.go", "func (f *Factory) Push(x Expr) Expr { return x }")
    conf = {
        "optimizer_root": ".",
        "patterns": {
            "rbo_rules": {"glob": "norm/*.opt", "dsl_rule_pattern": r"^\[\w+,\s*Normalize\]"}
        },
    }
    result = OptgenScanner(conf, tmp_path).scan()
    assert [r.rule_name for r in result] == ["Push"]
    assert "func" in result[0].source_snippet
    assert "Explore" not in result[0].dsl_snippet
    assert result[0].metadata["has_go_generated"]


@pytest.mark.parametrize(
    ("data", "pattern"),
    [
        ([], "YAML mapping"),
        ({}, "Missing engine configuration keys"),
        ({"engine_id": "missing"}, "Missing engine configuration keys"),
    ],
)
def test_bad_config_fails(tmp_path, data, pattern):
    path = write(tmp_path, "bad.yaml", yaml.safe_dump(data))
    with pytest.raises(ValueError, match=pattern):
        RuleEnumerator(path, tmp_path)


def test_invalid_regex_and_empty_extractor_fail(tmp_path):
    config = configuration(
        tmp_path, patterns={"rbo_rules": {"glob": "*.java", "class_pattern": ""}}
    )
    with pytest.raises(ValueError, match="nonempty"):
        RuleEnumerator(config, tmp_path)
    config = configuration(
        tmp_path, patterns={"rbo_rules": {"glob": "*.java", "class_pattern": "["}}
    )
    import re

    with pytest.raises(re.error):
        RuleEnumerator(config, tmp_path)


def test_cache_roundtrip_and_input_invalidation(tmp_path):
    source = tmp_path / "source"
    path = write(source, "rules/Push.java", "class PushRule extends BaseRule {}")
    config = configuration(tmp_path)
    argv = ["enumerate", *enumerate_args(tmp_path, config, source)]
    main(argv)
    queue_path = tmp_path / "runtime/data/task_queue.json"
    first = json.loads(queue_path.read_text())
    main(argv)
    second = json.loads(queue_path.read_text())
    assert first == second
    assert second[0]["category"] == "rbo"
    assert second[0]["optimizer_framework"] == "cascades"
    assert second[0]["metadata"]["source_sha256"]
    path.write_text("class NewRule extends BaseRule {}")
    main(argv)
    assert json.loads(queue_path.read_text())[0]["rule_name"] == "NewRule"


def test_explicit_env_only(tmp_path, monkeypatch):
    import os

    write(Path(os.environ["HOME"]), ".env", "LLM_MODEL=must-not-read\nLLM_API_KEY=synthetic-only")
    monkeypatch.chdir(tmp_path)
    write(tmp_path, ".env", "LLM_MODEL=also-must-not-read")
    assert get_settings().llm_model == ""
    selected = write(
        tmp_path, "selected.env", "LLM_MODEL=test-selected\nLLM_API_KEY=synthetic-only"
    )
    assert get_settings(selected).llm_model == "test-selected"
    with pytest.raises(ValueError, match="does not exist"):
        get_settings(tmp_path / "missing.env")


def test_missing_client_fails_closed_without_queue_change(tmp_path):
    path = queue(tmp_path, [basic_task()])
    before = path.read_bytes()
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        AnalysisHarness(path, tmp_path, model="synthetic-model")
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*/*.jsonl"))


def test_filtered_mock_analysis_preserves_other_engine_and_unknown_fields(tmp_path):
    path = queue(tmp_path, [basic_task("one"), basic_task("two")])
    data = json.loads(path.read_text())
    data[1]["future_metadata"] = {"keep": True}
    data[0]["future_metadata"] = {"selected_keep": True}
    path.write_text(json.dumps(data))
    harness = AnalysisHarness(path, tmp_path, mock=True)
    assert harness.run_analysis(engine_id="one") == {"completed": 0, "failed": 0, "needs_review": 1}
    after = json.loads(path.read_text())
    assert after[1] == data[1]
    assert after[0]["future_metadata"] == data[0]["future_metadata"]
    assert after[0]["status"] == "needs_review"
    record = json.loads((tmp_path / "one/rbo_rules.jsonl").read_text())
    assert record["provenance"]["mode"] == "mock"
    assert record["provenance"]["semantic_verification"] == "not_performed"
    assert record["model_version"] == "mock-offline"


def test_injected_client_prompt_and_response_without_network(tmp_path):
    path = queue(tmp_path, [basic_task()])
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        result = {"summary": "Synthetic hypothesis", "confidence": 0.95, "needs_review": True}
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))]
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    harness = AnalysisHarness(path, tmp_path, model="synthetic-model", client=client)
    result = harness.run_analysis()
    assert result["needs_review"] == 1
    assert "Cascades-specific" in calls[0]["messages"][0]["content"]
    assert "Language.JAVA" not in calls[0]["messages"][0]["content"]
    output = json.loads((tmp_path / "one/rbo_rules.jsonl").read_text())
    assert output["provenance"]["mode"] == "injected_test_client"


@pytest.mark.parametrize(
    "content", ["[]", "null", '{"summary":"x","confidence":2}', '{"summary":"x","confidence":true}']
)
def test_malformed_response_rejected(tmp_path, content):
    harness = AnalysisHarness(tmp_path / "unused.json", tmp_path, mock=True)
    assert harness._parse_json_response(content) is None


def test_task_roundtrip_preserves_status_result_error_metadata():
    task = basic_task(confidence=0.3, result={"summary": "x"}, error_message="test", retries=1)
    assert task_to_dict(task_from_dict(task_to_dict(task))) == task_to_dict(task)


def test_canonical_map_is_applied_and_no_semantic_score(tmp_path):
    for engine, name in [("one", "FilterA"), ("two", "FilterB")]:
        write(
            tmp_path,
            f"{engine}/rbo_rules.jsonl",
            json.dumps(
                {
                    "task_id": engine,
                    "engine_id": engine,
                    "rule_name": name,
                    "canonical_name": name,
                    "logical_category": "predicate_pushdown",
                    "confidence": 0.8,
                    "provenance": {"mode": "mock"},
                }
            )
            + "\n",
        )
    write(
        tmp_path,
        "canonical_name_map.json",
        json.dumps(
            {
                "predicate_pushdown": {
                    "one::FilterA": "shared.filter",
                    "two::FilterB": "shared.filter",
                }
            }
        ),
    )
    entries = DiffMatrixGenerator(tmp_path).generate()
    assert len(entries) == 1
    assert entries[0].canonical_name == "shared.filter"
    assert entries[0].all_present
    assert entries[0].semantic_equivalent is None
    scores = ScoringEngine(tmp_path).calculate_scores()
    assert set(scores) == {"one", "two"}
    assert "overall_score" not in scores["one"]


def test_runall_generates_truthful_report(tmp_path):
    source = tmp_path / "source"
    write(source, "rules/Push.java", "class PushRule extends BaseRule {}")
    config = configuration(tmp_path)
    assert main(["runall", *enumerate_args(tmp_path, config, source), "--mock"]) == 0
    report = (tmp_path / "runtime/report.md").read_text()
    assert "mock: 1" in report
    assert "not establish engine completeness" in report
    assert "Input fingerprint" in report
    assert "No analysis performed" not in report
    assert "measured performance" in report


def test_report_missing_queue_is_failure(tmp_path):
    with pytest.raises(SystemExit) as failure:
        main(["report", "--output-dir", str(tmp_path / "runtime")])
    assert failure.value.code == 2


def test_max_tasks_zero_does_no_analysis(tmp_path):
    path = queue(tmp_path, [basic_task()])
    assert AnalysisHarness(path, tmp_path, mock=True).run_analysis(max_tasks=0) == {
        "completed": 0,
        "failed": 0,
        "needs_review": 0,
    }
    assert json.loads(path.read_text())[0]["status"] == "pending"


def test_packaged_templates_validate_without_private_roots(tmp_path):
    assert len(list(ENGINE_DIR.glob("*.yaml"))) == 8
    for path in ENGINE_DIR.glob("*.yaml"):
        enumerator = RuleEnumerator(path, tmp_path)
        assert not Path(enumerator.config.optimizer_root).is_absolute()
        assert "/home/" not in path.read_text()
    clickhouse = RuleEnumerator(ENGINE_DIR / "clickhouse.yaml", tmp_path)
    assert clickhouse.config.optimizer_root == "src"


def test_disabled_template_category_is_explicit(tmp_path):
    conf = {"optimizer_root": ".", "patterns": {"statistics": {"disabled_reason": "No extractor"}}}
    with pytest.warns(UserWarning, match="statistics skipped"):
        assert CppClassScanner(conf, tmp_path).scan() == []


def test_stale_analysis_is_not_reused_after_source_changes(tmp_path):
    from vela_optimizer_scanner.comparison import load_analysis_records

    task = basic_task()
    queue(tmp_path, [task])
    record = {
        "task_id": task.task_id,
        "engine_id": "one",
        "rule_name": "PushRule",
        "provenance": {"analysis_input_sha256": "old-inputs"},
    }
    path = write(tmp_path, "one/rbo_rules.jsonl", json.dumps(record) + "\n")
    assert load_analysis_records(tmp_path) == []
    record["provenance"]["analysis_input_sha256"] = "synthetic-inputs"
    path.write_text(json.dumps(record) + "\n")
    assert len(load_analysis_records(tmp_path)) == 1


def test_cached_scan_discovers_added_matching_file(tmp_path):
    source = tmp_path / "source"
    write(source, "rules/Push.java", "class PushRule extends BaseRule {}")
    config = configuration(tmp_path)
    argv = ["enumerate", *enumerate_args(tmp_path, config, source)]
    main(argv)
    write(source, "rules/Pull.java", "class PullRule extends BaseRule {}")
    main(argv)
    data = json.loads((tmp_path / "runtime/data/task_queue.json").read_text())
    assert {task["rule_name"] for task in data} == {"PushRule", "PullRule"}


def test_cpp_partial_signature_and_prototype(tmp_path):
    write(
        tmp_path,
        "a.cpp",
        "void ActionsDAG::fold();\nvoid ActionsDAG::simplify(Node n) { apply(); }",
    )
    conf = {
        "optimizer_root": ".",
        "patterns": {"scalar_rules": {"glob": "*.cpp", "func_pattern": r"void\s+ActionsDAG::\w+"}},
    }
    results = CppFunctionScanner(conf, tmp_path).scan()
    assert [result.rule_name for result in results] == ["simplify"]
    assert "Node n" in results[0].source_snippet


def test_generated_go_symlink_escape_rejected(tmp_path):
    root = tmp_path / "source"
    write(root, "rules.opt", "[Push, Normalize]\n(A $x) => (B $x)\n")
    outside = write(tmp_path, "outside.go", "func (f *Factory) Push(x Expr) Expr { return x }")
    (root / "rules_gen.go").symlink_to(outside)
    conf = {
        "optimizer_root": ".",
        "patterns": {"rbo_rules": {"glob": "*.opt", "dsl_rule_pattern": r"^\[\w+,\s*Normalize\]"}},
    }
    with pytest.raises(ValueError, match="escapes"):
        OptgenScanner(conf, root).scan()


def test_framework_change_invalidates_resume_and_analysis(tmp_path):
    from vela_optimizer_scanner.comparison import load_analysis_records

    source = tmp_path / "source"
    write(source, "rules/Push.java", "class PushRule extends BaseRule {}")
    config = configuration(tmp_path)
    options = enumerate_args(tmp_path, config, source)
    main(["runall", *options, "--mock"])
    data_dir = tmp_path / "runtime/data"
    before = json.loads((data_dir / "task_queue.json").read_text())[0]
    configuration(tmp_path, framework="volcano")
    main(["enumerate", *options])
    after = json.loads((data_dir / "task_queue.json").read_text())[0]
    assert before["source_snippet"] == after["source_snippet"]
    assert before["metadata"]["analysis_input_sha256"] != after["metadata"]["analysis_input_sha256"]
    assert after["optimizer_framework"] == "volcano"
    assert after["status"] == "pending"
    assert after["result"] is None
    assert load_analysis_records(data_dir) == []


def test_dsl_only_change_invalidates_resume_with_identical_generated_go(tmp_path):
    from vela_optimizer_scanner.comparison import load_analysis_records

    source = tmp_path / "source"
    dsl = write(source, "norm/rules.opt", "[Push, Normalize]\n(A $x) => (B $x)\n")
    write(source, "norm/rules_gen.go", "func (f *Factory) Push(x Expr) Expr { return x }")
    config = configuration(
        tmp_path,
        language="go",
        framework="optgen",
        patterns={
            "rbo_rules": {"glob": "norm/*.opt", "dsl_rule_pattern": r"^\[\w+,\s*Normalize\]"}
        },
    )
    options = enumerate_args(tmp_path, config, source)
    main(["runall", *options, "--mock"])
    data_dir = tmp_path / "runtime/data"
    before = json.loads((data_dir / "task_queue.json").read_text())[0]
    dsl.write_text("[Push, Normalize]\n(A $x) => (C $x)\n")
    main(["enumerate", *options])
    after = json.loads((data_dir / "task_queue.json").read_text())[0]
    assert before["source_snippet"] == after["source_snippet"]
    assert before["dsl_snippet"] != after["dsl_snippet"]
    assert after["status"] == "pending"
    assert after["result"] is None
    assert load_analysis_records(data_dir) == []
