"""Tests for Property Agent and PropertyAnalysisResult model."""

import json
from pathlib import Path

import pytest

from vela_optimizer_evidence.agents.base import BaseAgent
from vela_optimizer_evidence.agents.property_agent import (
    PropertyAgent,
    PropertyAnalysisResult,
)
from vela_optimizer_evidence.scanners.base import CodeFile
from vela_optimizer_evidence.schemas.trait import PropertyType, TraitProperty


class TestPropertyAnalysisResult:
    """Tests for PropertyAnalysisResult model."""

    def test_property_analysis_result_creation(self):
        """PropertyAnalysisResult basic creation with required fields."""
        result = PropertyAnalysisResult(
            engine="clickhouse",
            properties_found=2,
            properties=[
                TraitProperty(
                    property_name="ordering", property_type=PropertyType.PHYSICAL, enforcer="Sort"
                ),
                TraitProperty(
                    property_name="distribution",
                    property_type=PropertyType.PHYSICAL,
                    enforcer="Exchange",
                ),
            ],
            confidence="medium",
            notes=["Initial analysis", "Requires manual review"],
        )
        assert result.engine == "clickhouse"
        assert result.properties_found == 2
        assert len(result.properties) == 2
        assert result.confidence == "medium"
        assert len(result.notes) == 2
        assert "Initial analysis" in result.notes

    def test_property_analysis_result_with_empty_properties(self):
        """PropertyAnalysisResult with no properties found."""
        result = PropertyAnalysisResult(
            engine="starrocks",
            properties_found=0,
            properties=[],
            confidence="low",
            notes=["No properties found in source"],
        )
        assert result.engine == "starrocks"
        assert result.properties_found == 0
        assert result.properties == []
        assert result.confidence == "low"

    def test_property_analysis_result_json_serialization(self):
        """PropertyAnalysisResult can be serialized to JSON."""
        result = PropertyAnalysisResult(
            engine="postgres",
            properties_found=1,
            properties=[
                TraitProperty(
                    property_name="ordering",
                    property_type=PropertyType.PHYSICAL,
                    representation="OrderingProperty class",
                    enforcer="Sort",
                )
            ],
            confidence="high",
            notes=["Verified property"],
        )
        json_str = result.model_dump_json(indent=2)
        data = json.loads(json_str)
        assert data["engine"] == "postgres"
        assert data["properties_found"] == 1
        assert data["confidence"] == "high"
        assert len(data["properties"]) == 1
        assert data["properties"][0]["property_name"] == "ordering"


class TestPropertyAgent:
    """Tests for PropertyAgent class."""

    def test_property_agent_creation(self, tmp_path: Path):
        """PropertyAgent can be instantiated correctly."""
        work_dir = str(tmp_path)
        agent = PropertyAgent(
            engine="clickhouse", work_dir=work_dir, source_path="/path/to/properties"
        )
        assert agent.name == "PropertyAgent"
        assert agent.engine == "clickhouse"
        assert agent.work_dir == work_dir
        assert agent.source_path == "/path/to/properties"
        assert agent.llm_client is None

    def test_property_agent_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """PropertyAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = PropertyAgent(
            engine="starrocks",
            work_dir=str(tmp_path),
            source_path="/path/to/properties",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_property_agent_inherits_from_base_agent(self, tmp_path: Path):
        """PropertyAgent inherits from BaseAgent."""
        agent = PropertyAgent(
            engine="test", work_dir=str(tmp_path), source_path="/path/to/properties"
        )
        assert isinstance(agent, BaseAgent)

    def test_property_agent_execute_without_source(self, tmp_path: Path):
        """PropertyAgent execute handles missing source directory."""
        agent = PropertyAgent(
            engine="test", work_dir=str(tmp_path), source_path="/nonexistent/path"
        )
        result = agent.execute()
        assert result.agent_name == "PropertyAgent"
        assert result.status in ["partial", "failed"]
        assert len(result.errors) > 0 or result.metadata.get("files_scanned", 0) == 0

    def test_property_agent_execute_creates_traits_directory(self, tmp_path: Path):
        """PropertyAgent execute creates traits directory if it doesn't exist."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "OrderingProperty.java").write_text(
            """
package com.example.optimizer.property;

public class OrderingProperty {
    private List<String> orderingColumns;

    public OrderingProperty(List<String> columns) {
        this.orderingColumns = columns;
    }

    public boolean isSatisfiedBy(PhysicalPlan plan) {
        return plan.getOrdering().equals(this);
    }

    public Sort enforce(PhysicalPlan plan) {
        return new Sort(plan, orderingColumns);
    }
}
""",
            encoding="utf-8",
        )

        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path=str(source_dir))
        result = agent.execute()

        traits_dir = tmp_path / "traits"
        assert traits_dir.exists()

        index_path = traits_dir / "index.json"
        assert index_path.exists()
        assert str(index_path) in result.artifacts


class TestAnalyzePropertyFromCode:
    """Tests for analyze_property_from_code method."""

    def test_analyze_property_from_code_requires_llm_client(self, tmp_path: Path):
        """analyze_property_from_code raises ValueError without LLM client."""
        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path="/path")
        code_file = CodeFile(
            path="/test/OrderingProperty.java",
            content="public class OrderingProperty {}",
            language="java",
        )
        with pytest.raises(ValueError, match="LLM client is required"):
            agent.analyze_property_from_code(code_file)

    def test_analyze_property_from_code_with_mock_llm(self, tmp_path: Path, make_llm_stub):
        """analyze_property_from_code works with stub LLM client."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "property_name": "ordering",
                    "property_type": "physical",
                    "representation": "OrderingProperty class",
                    "propagation_logic": "Preserved by Sort, destroyed by Exchange",
                    "enforcer": "Sort operator",
                    "where_used": ["JoinRule", "AggregateRule"],
                    "confidence": "high",
                    "uncertain_points": [],
                    "evidence": [],
                }
            )
        )
        agent = PropertyAgent(
            engine="test", work_dir=str(tmp_path), source_path="/path", llm_client=stub_llm
        )
        code_file = CodeFile(
            path="/test/OrderingProperty.java",
            content="public class OrderingProperty { private List<String> columns; }",
            language="java",
        )

        prop = agent.analyze_property_from_code(code_file)

        assert prop is not None
        assert prop.property_name == "ordering"
        assert prop.property_type == PropertyType.PHYSICAL
        assert prop.representation == "OrderingProperty class"
        assert prop.enforcer == "Sort operator"
        assert "JoinRule" in prop.where_used

    def test_analyze_property_from_code_handles_error_response(self, tmp_path: Path, make_llm_stub):
        """analyze_property_from_code handles LLM error responses."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "error": "No property found",
                    "reason": "Code does not contain property definition",
                }
            )
        )
        agent = PropertyAgent(
            engine="test", work_dir=str(tmp_path), source_path="/path", llm_client=stub_llm
        )
        code_file = CodeFile(
            path="/test/SomeOther.java", content="public class SomeOther {}", language="java"
        )

        prop = agent.analyze_property_from_code(code_file)
        assert prop is None


class TestScanProperties:
    """Tests for scan_properties method."""

    def test_scan_properties_returns_list(self, tmp_path: Path):
        """scan_properties returns list of TraitProperty."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "Property.java").write_text("public class Property {}", encoding="utf-8")

        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path=str(source_dir))
        properties = agent.scan_properties()
        assert isinstance(properties, list)


class TestIsPropertyFile:
    """Tests for _is_property_file method."""

    def test_is_property_file_detects_property_class(self, tmp_path: Path):
        """_is_property_file detects property class definitions."""
        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path="/path")
        file_dict = {
            "content": "public class OrderingProperty { }",
            "path": "/src/Property.java",
        }
        assert agent._is_property_file(file_dict) is True

    def test_is_property_file_detects_trait_class(self, tmp_path: Path):
        """_is_property_file detects trait class definitions."""
        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path="/path")
        file_dict = {"content": "public class DistributionTrait { }", "path": "/src/Trait.java"}
        assert agent._is_property_file(file_dict) is True

    def test_is_property_file_detects_property_directory(self, tmp_path: Path):
        """_is_property_file detects files in property directories."""
        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path="/path")
        file_dict = {
            "content": "public class SomeClass { }",
            "path": "/src/property/SomeClass.java",
        }
        assert agent._is_property_file(file_dict) is True

    def test_is_property_file_rejects_non_property_files(self, tmp_path: Path):
        """_is_property_file rejects non-property files."""
        agent = PropertyAgent(engine="test", work_dir=str(tmp_path), source_path="/path")
        file_dict = {
            "content": "public class RegularRule { public void transform() {} }",
            "path": "/src/rules/RegularRule.java",
        }
        assert agent._is_property_file(file_dict) is False


class TestPropertyPromptsIntegration:
    """Integration tests for property prompts with agent."""

    def test_property_agent_uses_prompts(self):
        """PropertyAgent uses property prompts from prompts module."""
        from vela_optimizer_evidence.prompts.property_prompts import (
            PROPERTY_EXTRACTION_PROMPT,
            PROPERTY_SYSTEM_PROMPT,
        )

        assert "{code}" in PROPERTY_EXTRACTION_PROMPT
        assert "{engine}" in PROPERTY_EXTRACTION_PROMPT
        assert "{context}" in PROPERTY_EXTRACTION_PROMPT

        assert isinstance(PROPERTY_SYSTEM_PROMPT, str)
        assert len(PROPERTY_SYSTEM_PROMPT) > 0


class TestTraitPropertyWithConfidence:
    """Tests for TraitProperty with confidence field."""

    def test_trait_property_with_confidence(self):
        """TraitProperty can have confidence field."""
        prop = TraitProperty(
            property_name="ordering", property_type=PropertyType.PHYSICAL, confidence="high"
        )
        assert prop.confidence == "high"

    def test_trait_property_with_uncertain_points(self):
        """TraitProperty can have uncertain_points field."""
        prop = TraitProperty(
            property_name="distribution",
            property_type=PropertyType.PHYSICAL,
            confidence="low",
            uncertain_points=["Propagation logic unclear", "Enforcer unknown"],
        )
        assert len(prop.uncertain_points) == 2
        assert "Propagation logic unclear" in prop.uncertain_points

    def test_trait_property_default_confidence(self):
        """TraitProperty defaults to medium confidence."""
        prop = TraitProperty(property_name="unique", property_type=PropertyType.LOGICAL)
        assert prop.confidence == "medium"
