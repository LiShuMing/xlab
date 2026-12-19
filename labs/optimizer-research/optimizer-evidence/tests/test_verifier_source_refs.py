"""Offline tests for VerifierAgent source-file, line-range, and SHA-256 verification."""

from __future__ import annotations

import hashlib
from pathlib import Path

from vela_optimizer_evidence.agents.verifier_agent import VerifierAgent
from vela_optimizer_evidence.schemas.base import Evidence
from vela_optimizer_evidence.schemas.rule import Rule, RuleCategory


def _make_rule(evidence: list[Evidence], source_files: list[str] | None = None) -> Rule:
    return Rule(
        rule_id="r1",
        rule_name="PushDownFilter",
        engine="synthetic",
        rule_category=RuleCategory.RBO,
        source_files=source_files if source_files is not None else [e.file_path for e in evidence],
        evidence=evidence,
    )


def test_verifier_validates_real_source_ref_lines_and_sha256(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    src_file = repo / "src" / "filter_rule.py"
    src_file.parent.mkdir(parents=True)
    content = b"line1\nline2\nline3\nline4\n"
    src_file.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()

    rule = _make_rule(
        [
            Evidence(
                file_path="src/filter_rule.py",
                description="Filter pushdown implementation",
                line_start=2,
                line_end=4,
                source_sha256=digest,
            )
        ]
    )
    agent = VerifierAgent(
        engine="synthetic",
        work_dir=str(tmp_path / "work"),
        analysis_result={"rules": [rule]},
        source_root=str(repo),
    )
    result = agent.execute()
    assert result.status == "success"
    assert result.metadata["passed"] is True
    assert result.metadata["verification_scope"] == "structural_and_source_refs"
    assert result.metadata["errors"] == 0


def test_verifier_flags_missing_file_escape_oob_line_and_bad_sha(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    src_file = repo / "src" / "small.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text("a\nb\n", encoding="utf-8")

    rule = _make_rule(
        [
            Evidence(file_path="src/missing.py", description="Missing file"),
            Evidence(file_path="../outside.py", description="Traversal attempt"),
            Evidence(
                file_path="src/small.py",
                description="Line out of range and stale hash",
                line_start=1,
                line_end=99,
                source_sha256="0" * 64,
            ),
        ]
    )
    agent = VerifierAgent(
        engine="synthetic",
        work_dir=str(tmp_path / "work"),
        analysis_result={"rules": [rule]},
        source_root=str(repo),
    )
    issues = agent.verify_evidence(rule)
    messages = [i.message for i in issues if i.severity == "error"]
    assert any("does not exist" in m for m in messages)
    assert any("escapes source_root" in m for m in messages)
    assert any("source_sha256 mismatch" in m for m in messages)
    assert any("line_end=99" in m for m in messages)


def test_verifier_preserves_structural_only_scope_without_source_root(tmp_path: Path) -> None:
    rule = _make_rule([Evidence(file_path="nonexistent.py", description="Metadata only")])
    agent = VerifierAgent(
        engine="synthetic",
        work_dir=str(tmp_path / "work"),
        analysis_result={"rules": [rule]},
    )
    res = agent.execute()
    assert res.metadata["verification_scope"] == "structural_completeness_only"
    assert res.metadata["passed"] is True
