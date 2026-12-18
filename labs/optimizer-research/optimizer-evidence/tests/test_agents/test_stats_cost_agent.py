"""Tests for StatsCostAgent."""

import json
from pathlib import Path

import pytest

from vela_optimizer_evidence.agents.base import BaseAgent
from vela_optimizer_evidence.agents.stats_cost_agent import StatsCostAgent
from vela_optimizer_evidence.scanners.base import CodeFile
from vela_optimizer_evidence.schemas.stats_cost import CostModel, StatisticsInfo, StatsGranularity


class TestStatsCostAgentCreation:
    """Tests for StatsCostAgent instantiation."""

    def test_stats_cost_agent_creation(self, tmp_path: Path):
        """StatsCostAgent can be instantiated correctly."""
        work_dir = str(tmp_path)
        agent = StatsCostAgent(
            engine="clickhouse",
            work_dir=work_dir,
            stats_path="/path/to/stats",
            cost_path="/path/to/cost",
        )
        assert agent.name == "StatsCostAgent"
        assert agent.engine == "clickhouse"
        assert agent.work_dir == work_dir
        assert agent.stats_path == "/path/to/stats"
        assert agent.cost_path == "/path/to/cost"
        assert agent.llm_client is None

    def test_stats_cost_agent_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """StatsCostAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = StatsCostAgent(
            engine="starrocks",
            work_dir=str(tmp_path),
            stats_path="/path/to/stats",
            cost_path="/path/to/cost",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_stats_cost_agent_inherits_from_base_agent(self, tmp_path: Path):
        """StatsCostAgent inherits from BaseAgent."""
        agent = StatsCostAgent(
            engine="postgres", work_dir=str(tmp_path), stats_path="/stats", cost_path="/cost"
        )
        assert isinstance(agent, BaseAgent)


class TestStatsCostAgentExecute:
    """Tests for StatsCostAgent execute method."""

    def test_stats_cost_agent_execute_nonexistent_paths(self, tmp_path: Path):
        """Execute handles non-existent paths gracefully."""
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/nonexistent/stats",
            cost_path="/nonexistent/cost",
        )
        result = agent.execute()
        assert result.agent_name == "StatsCostAgent"
        assert result.status == "partial"
        assert len(result.artifacts) == 2
        assert result.metadata["stats_found"] == 0
        assert result.metadata["costs_found"] == 0

    def test_stats_cost_agent_execute_creates_artifacts(self, tmp_path: Path):
        """Execute creates stats/index.json and cost/index.json."""
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/nonexistent",
            cost_path="/nonexistent",
        )
        result = agent.execute()

        assert len(result.artifacts) == 2
        stats_index = tmp_path / "stats" / "index.json"
        cost_index = tmp_path / "cost" / "index.json"
        assert str(stats_index) in result.artifacts
        assert str(cost_index) in result.artifacts
        assert stats_index.exists()
        assert cost_index.exists()

        stats_data = json.loads(stats_index.read_text(encoding="utf-8"))
        assert stats_data["engine"] == "test"
        assert "stats_found" in stats_data
        assert "statistics" in stats_data

        cost_data = json.loads(cost_index.read_text(encoding="utf-8"))
        assert cost_data["engine"] == "test"
        assert "costs_found" in cost_data
        assert "cost_models" in cost_data


class TestAnalyzeStatistics:
    """Tests for analyze_statistics method."""

    def test_analyze_statistics_requires_llm_client(self, tmp_path: Path):
        """analyze_statistics raises ValueError without LLM client."""
        agent = StatsCostAgent(
            engine="test", work_dir=str(tmp_path), stats_path="/stats", cost_path="/cost"
        )
        code_file = CodeFile(
            path="/test/stats.java", content="public class Statistics {}", language="java"
        )
        with pytest.raises(ValueError, match="LLM client is required"):
            agent.analyze_statistics(code_file)

    def test_analyze_statistics_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """analyze_statistics returns StatisticsInfo with valid LLM response."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "stats_source": "AnalyzeCommand",
                    "stats_objects": ["ndv", "row_count", "histogram"],
                    "stats_granularity": "column",
                    "storage_location": "Memory cache",
                    "collection_trigger": "Manual ANALYZE",
                    "operator_estimation_logic": "row_count * selectivity",
                    "evidence": [],
                }
            )
        )
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/stats",
            cost_path="/cost",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/Statistics.java",
            content="public class StatisticsCollector {}",
            language="java",
        )

        result = agent.analyze_statistics(code_file)

        assert result is not None
        assert isinstance(result, StatisticsInfo)
        assert result.stats_source == "AnalyzeCommand"
        assert "ndv" in result.stats_objects
        assert result.stats_granularity == StatsGranularity.COLUMN

    def test_analyze_statistics_returns_none_on_error_response(self, tmp_path: Path, make_llm_stub):
        """analyze_statistics returns None if LLM returns error."""
        stub_llm = make_llm_stub(
            json.dumps({"error": "No statistics info found", "reason": "Not a statistics file"})
        )
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/stats",
            cost_path="/cost",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/random.java", content="public class RandomClass {}", language="java"
        )

        result = agent.analyze_statistics(code_file)
        assert result is None


class TestAnalyzeCostModel:
    """Tests for analyze_cost_model method."""

    def test_analyze_cost_model_requires_llm_client(self, tmp_path: Path):
        """analyze_cost_model raises ValueError without LLM client."""
        agent = StatsCostAgent(
            engine="test", work_dir=str(tmp_path), stats_path="/stats", cost_path="/cost"
        )
        code_file = CodeFile(
            path="/test/cost.java", content="public class CostModel {}", language="java"
        )
        with pytest.raises(ValueError, match="LLM client is required"):
            agent.analyze_cost_model(code_file)

    def test_analyze_cost_model_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """analyze_cost_model returns CostModel with valid LLM response."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "cost_formula_location": "src/optimizer/cost/",
                    "cost_dimensions": ["cpu", "io", "memory"],
                    "operator_costs": {"Scan": "io_cost", "Join": "left_cost + right_cost"},
                    "evidence": [],
                }
            )
        )
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/stats",
            cost_path="/cost",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/CostModel.java",
            content="public class CostCalculator {}",
            language="java",
        )

        result = agent.analyze_cost_model(code_file)

        assert result is not None
        assert isinstance(result, CostModel)
        assert result.cost_formula_location == "src/optimizer/cost/"
        assert "cpu" in result.cost_dimensions
        assert "Scan" in result.operator_costs

    def test_analyze_cost_model_returns_none_on_error_response(self, tmp_path: Path, make_llm_stub):
        """analyze_cost_model returns None if LLM returns error."""
        stub_llm = make_llm_stub(
            json.dumps({"error": "No cost info found", "reason": "Not a cost file"})
        )
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/stats",
            cost_path="/cost",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/random.java", content="public class RandomClass {}", language="java"
        )

        result = agent.analyze_cost_model(code_file)
        assert result is None


class TestScanStatistics:
    """Tests for scan_statistics method."""

    def test_scan_statistics_empty_path(self, tmp_path: Path):
        """scan_statistics returns empty list for non-existent path."""
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/nonexistent/stats",
            cost_path="/cost",
        )
        results = agent.scan_statistics()
        assert results == []

    def test_scan_statistics_with_java_files(self, tmp_path: Path):
        """scan_statistics processes Java files in stats directory."""
        stats_dir = tmp_path / "stats"
        stats_dir.mkdir(parents=True, exist_ok=True)
        (stats_dir / "StatisticsCollector.java").write_text(
            """
public class StatisticsCollector {
    public void collectStatistics() {
        // Collect NDV, row count, histogram
        long ndv = calculateNDV();
        long rowCount = getRowCount();
    }
}
""",
            encoding="utf-8",
        )

        agent = StatsCostAgent(
            engine="test", work_dir=str(tmp_path), stats_path=str(stats_dir), cost_path="/cost"
        )
        results = agent.scan_statistics()

        assert len(results) >= 1
        assert isinstance(results[0], StatisticsInfo)


class TestScanCostModels:
    """Tests for scan_cost_models method."""

    def test_scan_cost_models_empty_path(self, tmp_path: Path):
        """scan_cost_models returns empty list for non-existent path."""
        agent = StatsCostAgent(
            engine="test",
            work_dir=str(tmp_path),
            stats_path="/stats",
            cost_path="/nonexistent/cost",
        )
        results = agent.scan_cost_models()
        assert results == []

    def test_scan_cost_models_with_java_files(self, tmp_path: Path):
        """scan_cost_models processes Java files in cost directory."""
        cost_dir = tmp_path / "cost"
        cost_dir.mkdir(parents=True, exist_ok=True)
        (cost_dir / "CostCalculator.java").write_text(
            """
public class CostCalculator {
    public double computeCost() {
        // Calculate CPU cost and IO cost
        double cpuCost = estimateCpuCost();
        double ioCost = estimateIoCost();
        return cpuCost + ioCost;
    }
}
""",
            encoding="utf-8",
        )

        agent = StatsCostAgent(
            engine="test", work_dir=str(tmp_path), stats_path="/stats", cost_path=str(cost_dir)
        )
        results = agent.scan_cost_models()

        assert len(results) >= 1
        assert isinstance(results[0], CostModel)
