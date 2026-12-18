"""Regression coverage for explicit inputs, provenance, and honest offline output."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from vela_optimizer_evidence.cli import AnalysisBundle, analyze_engine, main
from vela_optimizer_evidence.config import AppConfig, LLMConfig
from vela_optimizer_evidence.evidence_report import main as report_main
from vela_optimizer_evidence.evidence_report import render_report
from vela_optimizer_evidence.llm_client import create_llm_client
from vela_optimizer_evidence.scanners.java_scanner import JavaScanner
from vela_optimizer_evidence.schemas.base import Evidence


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "java"
    root.mkdir()
    (root / "Rule.java").write_bytes(
        b"package sample;\r\npublic class SampleRule { public void transform() {} }\r\n"
    )
    (root / "Statistics.java").write_text("public class Statistics { public void collect() {} }")
    (root / "Property.java").write_text(
        "public class PhysicalProperty { public void enforceProperty() {} }"
    )
    (root / "Explain.java").write_text("public class Explain { /* EXPLAIN ANALYZE memo dump */ }")
    return root


def test_default_run_is_offline_and_unknown(source, tmp_path, monkeypatch):
    def forbidden_client(*args, **kwargs):
        raise AssertionError("Offline mode must never create an LLM client")

    monkeypatch.setattr("vela_optimizer_evidence.cli.create_llm_client", forbidden_client)
    output = tmp_path / "out"
    result = analyze_engine("Synthetic, not a real engine", str(source), str(output))
    assert result["mode"] == "offline"
    assert result["semantic_verification"] == "not_performed"
    assert len(result["files"]) == 4
    for observation in result["files"]:
        assert (
            observation["sha256"]
            == hashlib.sha256((source / observation["relative_path"]).read_bytes()).hexdigest()
        )
    assert json.loads((output / "framework/lifecycle.json").read_text())["phases"] == []
    rules = json.loads((output / "rules/rbo_rules.json").read_text())["rules"]
    assert rules and rules[0]["implementation_type"] == "unknown"
    assert rules[0]["depends_on_cost"] is None
    assert rules[0]["depends_on_stats"] is None
    assert rules[0]["evidence"][0]["verification_status"] == "unverified"
    properties = json.loads((output / "traits/index.json").read_text())["properties"]
    assert properties and all(item["property_type"] == "unknown" for item in properties)
    stats = json.loads((output / "stats/index.json").read_text())["statistics"]
    assert stats and all(item["stats_granularity"] == "unknown" for item in stats)
    observability = json.loads((output / "observability/index.json").read_text())
    assert observability["memo_dump_support"] is None
    assert observability["rule_fire_visibility"] == "unknown"
    assert all(item["metadata"]["needs_manual_review"] for item in result["agent_results"].values())


def test_missing_empty_and_overlapping_roots_fail(tmp_path, source):
    for missing, pattern in (
        (tmp_path / "missing", "not a directory"),
        (tmp_path / "empty", "No readable Java source files"),
    ):
        if missing.name == "empty":
            missing.mkdir()
        with pytest.raises(ValueError, match=pattern):
            analyze_engine("Synthetic", str(missing), str(tmp_path / "out"))
    with pytest.raises(ValueError, match="non-overlapping"):
        analyze_engine("Synthetic", str(source), str(source / "out"))
    with pytest.raises(ValueError, match="non-overlapping"):
        analyze_engine("Synthetic", str(source), str(tmp_path))
    assert not (tmp_path / "out").exists()


def test_output_must_not_reuse_old_artifacts(source, tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "old.json").write_text("{}")
    with pytest.raises(ValueError, match="new or empty"):
        analyze_engine("Synthetic", str(source), str(output))
    assert (output / "old.json").read_text() == "{}"


def test_home_env_is_never_implicitly_loaded(tmp_path):
    (Path.home() / ".env").write_text("LLM_API_KEY=sentinel-do-not-read\nLLM_MODEL=from-home\n")
    assert LLMConfig.from_env().api_key == ""
    assert AppConfig.load(work_dir=str(tmp_path)).llm.api_key == ""
    with create_llm_client() as client:
        assert client.config.api_key == ""
        assert client.config.model != "from-home"
    with pytest.raises(TypeError):
        LLMConfig.from_env_file()


def test_explicit_env_file_does_not_mutate_process(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "process-model")
    env = tmp_path / "chosen.env"
    env.write_text('LLM_API_KEY="synthetic-key"\nLLM_MODEL=file-model\n')
    config = LLMConfig.from_env_file(str(env))
    assert config.model == "file-model"
    assert config.api_key == "synthetic-key"
    assert os.environ["LLM_MODEL"] == "process-model"
    assert "LLM_API_KEY" not in os.environ
    assert "synthetic-key" not in str(config)
    assert "api_key" not in config.model_dump()
    with pytest.raises(FileNotFoundError):
        LLMConfig.from_env_file(str(tmp_path / "missing.env"))


def test_env_file_requires_explicit_network_opt_in(source, tmp_path):
    with pytest.raises(ValueError, match="explicit --llm"):
        analyze_engine("Synthetic", str(source), str(tmp_path / "out"), env_file="never-read.env")
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        analyze_engine("Synthetic", str(source), str(tmp_path / "out"), use_llm=True)


def test_report_only_renders_recorded_observations(source, tmp_path):
    output = tmp_path / "out"
    result = analyze_engine("StarRocks", str(source), str(output))
    report = render_report(AnalysisBundle.model_validate(result))
    assert "Lexical class-name matches: SampleRule" in report
    assert "Semantic verification: not performed" in report
    assert "Cascades" not in report and "Volcano" not in report
    assert "σ" not in report
    report_file = tmp_path / "report.md"
    assert (
        report_main(["--input", str(output / "analysis.json"), "--output", str(report_file)]) == 0
    )
    with pytest.raises(SystemExit) as error:
        report_main(["--input", str(output / "analysis.json"), "--output", str(report_file)])
    assert error.value.code == 2


def test_report_rejects_unversioned_legacy_payload(tmp_path):
    old = tmp_path / "legacy.json"
    old.write_text('{"engine": "StarRocks", "invented": true}')
    with pytest.raises(SystemExit) as error:
        report_main(["--input", str(old), "--output", str(tmp_path / "report.md")])
    assert error.value.code == 2


def test_cli_requires_explicit_inputs(source, tmp_path):
    with pytest.raises(SystemExit) as error:
        main([])
    assert error.value.code == 2
    assert (
        main(
            [
                "--engine",
                "Synthetic",
                "--source-root",
                str(source),
                "--output",
                str(tmp_path / "out"),
            ]
        )
        == 0
    )


def test_scanner_does_not_follow_symlink_outside_source(source, tmp_path):
    secret = tmp_path / "outside.java"
    secret.write_text("class NeverRead {}")
    (source / "linked.java").symlink_to(secret)
    result = JavaScanner().scan_directory(str(source))
    assert len(result.code_files) == 4
    assert result.errors and "symlink" in result.errors[0]
    assert all("NeverRead" not in file.content for file in result.code_files)


def test_evidence_is_unverified_by_default():
    assert (
        Evidence(file_path="synthetic.java", description="A candidate").verification_status
        == "unverified"
    )
