"""Tests for Rule Miner Agent and RuleMiningResult model."""

import json
from pathlib import Path

import pytest

from vela_optimizer_evidence.agents.base import AgentResult, BaseAgent
from vela_optimizer_evidence.agents.rule_miner import (
    CBOMinerAgent,
    PostOptimizerMinerAgent,
    RBOMinerAgent,
    RuleMinerAgent,
    RuleMiningResult,
    ScalarRuleMinerAgent,
)
from vela_optimizer_evidence.scanners.base import CodeFile
from vela_optimizer_evidence.schemas.base import EvidenceType
from vela_optimizer_evidence.schemas.rule import ImplementationType, Rule, RuleCategory


class TestRuleMiningResult:
    """Tests for RuleMiningResult model."""

    def test_rule_mining_result_creation(self):
        """RuleMiningResult basic creation with required fields."""
        result = RuleMiningResult(
            engine="clickhouse",
            category=RuleCategory.RBO,
            rules_found=2,
            rules=[
                Rule(
                    rule_id="R001",
                    rule_name="PushDownFilter",
                    engine="clickhouse",
                    rule_category=RuleCategory.RBO,
                ),
                Rule(
                    rule_id="R002",
                    rule_name="MergeProjection",
                    engine="clickhouse",
                    rule_category=RuleCategory.RBO,
                ),
            ],
            confidence="medium",
            notes=["Initial analysis", "Requires manual review"],
        )
        assert result.engine == "clickhouse"
        assert result.category == RuleCategory.RBO
        assert result.rules_found == 2
        assert len(result.rules) == 2
        assert result.confidence == "medium"
        assert len(result.notes) == 2
        assert "Initial analysis" in result.notes

    def test_rule_mining_result_with_empty_rules(self):
        """RuleMiningResult with no rules found."""
        result = RuleMiningResult(
            engine="starrocks",
            category=RuleCategory.CBO,
            rules_found=0,
            rules=[],
            confidence="low",
            notes=["No rules found in source"],
        )
        assert result.engine == "starrocks"
        assert result.category == RuleCategory.CBO
        assert result.rules_found == 0
        assert result.rules == []
        assert result.confidence == "low"

    def test_rule_mining_result_all_categories(self):
        """RuleMiningResult works with all RuleCategory values."""
        for category in [
            RuleCategory.RBO,
            RuleCategory.CBO,
            RuleCategory.SCALAR,
            RuleCategory.POST_OPT,
            RuleCategory.IMPLICIT,
        ]:
            result = RuleMiningResult(
                engine="test", category=category, rules_found=0, rules=[], confidence="unknown"
            )
            assert result.category == category

    def test_rule_mining_result_json_serialization(self):
        """RuleMiningResult can be serialized to JSON."""
        result = RuleMiningResult(
            engine="postgres",
            category=RuleCategory.SCALAR,
            rules_found=1,
            rules=[
                Rule(
                    rule_id="S001",
                    rule_name="ScalarSubqueryElimination",
                    engine="postgres",
                    rule_category=RuleCategory.SCALAR,
                )
            ],
            confidence="high",
            notes=["Verified rule"],
        )
        json_str = result.model_dump_json(indent=2)
        data = json.loads(json_str)
        assert data["engine"] == "postgres"
        assert data["category"] == "scalar"
        assert data["rules_found"] == 1
        assert data["confidence"] == "high"
        assert len(data["rules"]) == 1
        assert data["rules"][0]["rule_id"] == "S001"


class TestRuleMinerAgent:
    """Tests for RuleMinerAgent class."""

    def test_rule_miner_agent_creation(self, tmp_path: Path):
        """RuleMinerAgent can be instantiated correctly."""
        work_dir = str(tmp_path)
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=work_dir,
            category=RuleCategory.RBO,
            source_path="/path/to/rules",
        )
        assert agent.name == "RuleMiner"
        assert agent.engine == "clickhouse"
        assert agent.work_dir == work_dir
        assert agent.category == RuleCategory.RBO
        assert agent.source_path == "/path/to/rules"
        assert agent.llm_client is None

    def test_rule_miner_agent_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """RuleMinerAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = RuleMinerAgent(
            engine="starrocks",
            work_dir=str(tmp_path),
            category=RuleCategory.CBO,
            source_path="/path/to/cbo",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_rule_miner_agent_inherits_from_base_agent(self, tmp_path: Path):
        """RuleMinerAgent inherits from BaseAgent."""
        agent = RuleMinerAgent(
            engine="test", work_dir=str(tmp_path), category=RuleCategory.RBO, source_path="/test"
        )
        assert isinstance(agent, BaseAgent)

    def test_rule_miner_agent_execute_returns_partial_status(self, tmp_path: Path):
        """RuleMinerAgent execute returns AgentResult with needs_manual_review."""
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path / "work"),
            category=RuleCategory.RBO,
            source_path="/path/to/rules",
        )
        result = agent.execute()

        assert isinstance(result, AgentResult)
        assert result.agent_name == "RuleMiner"
        assert result.status == "partial"
        assert result.metadata["needs_manual_review"] is True
        assert "confidence" in result.metadata

    def test_rule_miner_agent_execute_creates_artifact(self, tmp_path: Path):
        """RuleMinerAgent creates rules artifact file."""
        work_dir = tmp_path / "work"
        agent = RuleMinerAgent(
            engine="starrocks",
            work_dir=str(work_dir),
            category=RuleCategory.CBO,
            source_path="/path/to/cbo_rules",
        )
        result = agent.execute()

        assert len(result.artifacts) == 1
        artifact_path = Path(result.artifacts[0])
        assert artifact_path.exists()
        assert artifact_path.name.endswith("rules.json")

        data = json.loads(artifact_path.read_text(encoding="utf-8"))
        assert data["engine"] == "starrocks"
        assert data["category"] == "cbo"
        assert data["rules_found"] == 0
        assert data["confidence"] == "low"

    def test_rule_miner_agent_execute_different_categories(self, tmp_path: Path):
        """RuleMinerAgent works with different rule categories."""
        categories = [
            RuleCategory.RBO,
            RuleCategory.CBO,
            RuleCategory.SCALAR,
            RuleCategory.POST_OPT,
            RuleCategory.IMPLICIT,
        ]

        for category in categories:
            work_dir = tmp_path / category.value
            work_dir.mkdir()
            agent = RuleMinerAgent(
                engine="test", work_dir=str(work_dir), category=category, source_path="/test"
            )
            result = agent.execute()

            assert result.status == "partial"
            assert result.metadata["category"] == category.value

    def test_rule_miner_agent_creates_rules_directory(self, tmp_path: Path):
        """RuleMinerAgent creates rules subdirectory for artifacts."""
        work_dir = tmp_path / "work"
        agent = RuleMinerAgent(
            engine="postgres",
            work_dir=str(work_dir),
            category=RuleCategory.POST_OPT,
            source_path="/path/to/post_opt",
        )
        agent.execute()

        assert (work_dir / "rules").exists()

    def test_rule_miner_agent_includes_source_path_in_notes(self, tmp_path: Path):
        """RuleMinerAgent includes source_path in analysis notes."""
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path / "work"),
            category=RuleCategory.RBO,
            source_path="/clickhouse/src/optimizer/rules",
        )
        result = agent.execute()

        data = json.loads(Path(result.artifacts[0]).read_text(encoding="utf-8"))
        assert any("/clickhouse/src/optimizer/rules" in note for note in data["notes"])

    def test_rule_miner_agent_artifact_path(self, tmp_path: Path):
        """RuleMinerAgent _artifact_path generates correct paths."""
        agent = RuleMinerAgent(
            engine="test", work_dir=str(tmp_path), category=RuleCategory.RBO, source_path="/test"
        )
        path = agent._artifact_path("rules.json")
        assert path == str(tmp_path / "rules.json")


class TestRuleMinerExtractRuleFromCode:
    """Tests for RuleMinerAgent extract_rule_from_code method."""

    def test_extract_rule_from_code_requires_llm_client(self, tmp_path: Path):
        """extract_rule_from_code raises error without LLM client."""
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path),
            category=RuleCategory.RBO,
            source_path="/test",
        )
        code_file = CodeFile(
            path="/test/Rule.java", content="public class Rule {}", language="java"
        )

        with pytest.raises(ValueError, match="LLM client"):
            agent.extract_rule_from_code(code_file)

    def test_extract_rule_from_code_with_mocked_llm(self, tmp_path: Path, make_llm_stub):
        """extract_rule_from_code works with stub LLM client."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "rule_id": "R001",
                    "rule_name": "PushDownFilter",
                    "rule_category": "rbo",
                    "implementation_type": "explicitly_implemented",
                    "lifecycle_stage": "logical_optimization",
                    "source_files": ["FilterPushdownRule.java"],
                    "transformation_logic": "Pushes filter predicates down to scan",
                    "input_operators": ["Filter", "Scan"],
                    "output_operators": ["Scan"],
                    "depends_on_stats": False,
                    "depends_on_cost": False,
                    "depends_on_property": False,
                    "confidence": "high",
                    "evidence": [
                        {
                            "file_path": "/test/FilterPushdownRule.java",
                            "description": "Rule implementation",
                            "line_start": 10,
                            "line_end": 50,
                            "evidence_type": "source_code",
                        }
                    ],
                }
            )
        )
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path),
            category=RuleCategory.RBO,
            source_path="/test",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/FilterPushdownRule.java",
            content="public class FilterPushdownRule implements Rule { }",
            language="java",
        )

        rule = agent.extract_rule_from_code(code_file)

        assert rule is not None
        assert rule.rule_id == "R001"
        assert rule.rule_name == "PushDownFilter"
        assert rule.engine == "clickhouse"
        assert rule.rule_category == RuleCategory.RBO
        assert rule.implementation_type == ImplementationType.EXPLICIT
        assert len(rule.evidence) == 1

    def test_extract_rule_from_code_returns_none_on_error_response(
        self, tmp_path: Path, make_llm_stub
    ):
        """extract_rule_from_code returns None when LLM returns error."""
        stub_llm = make_llm_stub(
            json.dumps(
                {"error": "No rule found", "reason": "Code does not contain optimization rule"}
            )
        )
        agent = RuleMinerAgent(
            engine="test",
            work_dir=str(tmp_path),
            category=RuleCategory.RBO,
            source_path="/test",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/Utility.java", content="public class Utility {}", language="java"
        )

        rule = agent.extract_rule_from_code(code_file)
        assert rule is None

    def test_extract_rule_from_code_handles_cbo_category(self, tmp_path: Path, make_llm_stub):
        """extract_rule_from_code works with CBO category."""
        stub_llm = make_llm_stub(
            json.dumps(
                {
                    "rule_id": "C001",
                    "rule_name": "JoinOrderOptimization",
                    "rule_category": "cbo",
                    "implementation_type": "explicitly_implemented",
                    "depends_on_stats": True,
                    "depends_on_cost": True,
                    "confidence": "medium",
                    "evidence": [],
                }
            )
        )
        agent = RuleMinerAgent(
            engine="starrocks",
            work_dir=str(tmp_path),
            category=RuleCategory.CBO,
            source_path="/test",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/JoinOrderRule.java",
            content="public class JoinOrderRule {}",
            language="java",
        )

        rule = agent.extract_rule_from_code(code_file)

        assert rule is not None
        assert rule.rule_category == RuleCategory.CBO
        assert rule.depends_on_stats is True
        assert rule.depends_on_cost is True

    def test_parse_llm_response_extracts_json(self, tmp_path: Path):
        """_parse_llm_response extracts JSON from response."""
        agent = RuleMinerAgent(
            engine="test", work_dir=str(tmp_path), category=RuleCategory.RBO, source_path="/test"
        )

        response = 'Here is the result:\n{"rule_id": "R001"}\nThat\'s it.'
        assert agent._parse_llm_response(response) == {"rule_id": "R001"}

        response = '{"rule_id": "R002"}'
        assert agent._parse_llm_response(response) == {"rule_id": "R002"}

        response = "No JSON here"
        assert agent._parse_llm_response(response) is None

    def test_create_rule_from_data_with_minimal_fields(self, tmp_path: Path):
        """_create_rule_from_data handles minimal data."""
        agent = RuleMinerAgent(
            engine="test", work_dir=str(tmp_path), category=RuleCategory.RBO, source_path="/test"
        )
        code_file = CodeFile(
            path="/test/Rule.java", content="public class Rule {}", language="java"
        )
        rule_data = {"rule_id": "R003", "rule_name": "TestRule"}

        rule = agent._create_rule_from_data(rule_data, code_file)

        assert rule.rule_id == "R003"
        assert rule.rule_name == "TestRule"
        assert rule.engine == "test"
        assert rule.rule_category == RuleCategory.RBO
        assert len(rule.evidence) == 1
        assert rule.evidence[0].file_path == "/test/Rule.java"

    def test_create_rule_from_data_with_full_fields(self, tmp_path: Path):
        """_create_rule_from_data handles full data."""
        agent = RuleMinerAgent(
            engine="postgres",
            work_dir=str(tmp_path),
            category=RuleCategory.SCALAR,
            source_path="/test",
        )
        code_file = CodeFile(
            path="/test/ScalarRule.java", content="public class ScalarRule {}", language="java"
        )
        rule_data = {
            "rule_id": "S001",
            "rule_name": "ScalarSubquery",
            "rule_category": "scalar",
            "implementation_type": "explicitly_implemented",
            "lifecycle_stage": "optimization",
            "source_files": ["ScalarRule.java", "Helper.java"],
            "registration_points": ["RuleSet.java"],
            "trigger_pattern": "ScalarSubquery",
            "preconditions": ["isScalar"],
            "transformation_logic": "Rewrite scalar subquery",
            "input_operators": ["Subquery"],
            "output_operators": ["Join"],
            "depends_on_stats": True,
            "depends_on_cost": False,
            "confidence": "high",
            "uncertain_points": ["Line 50 might need review"],
            "evidence": [
                {
                    "file_path": "/test/ScalarRule.java",
                    "description": "Main rule implementation",
                    "line_start": 10,
                    "line_end": 100,
                    "evidence_type": "source_code",
                },
                {
                    "file_path": "/test/RuleTest.java",
                    "description": "Test for this rule",
                    "evidence_type": "test",
                },
            ],
        }

        rule = agent._create_rule_from_data(rule_data, code_file)

        assert rule.rule_id == "S001"
        assert rule.source_files == ["ScalarRule.java", "Helper.java"]
        assert rule.registration_points == ["RuleSet.java"]
        assert rule.trigger_pattern == "ScalarSubquery"
        assert len(rule.preconditions) == 1
        assert len(rule.evidence) == 2
        assert rule.evidence[1].evidence_type == EvidenceType.TEST

    def test_extract_rule_from_code_llm_called_with_correct_prompts(
        self, tmp_path: Path, make_llm_stub
    ):
        """LLM client is called with appropriate prompts."""
        stub_llm = make_llm_stub('{"rule_id": "R001"}')
        agent = RuleMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path),
            category=RuleCategory.RBO,
            source_path="/test",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/Rule.java", content="public class Rule {}", language="java"
        )

        agent.extract_rule_from_code(code_file)

        assert stub_llm.called
        messages = stub_llm.last_messages
        assert len(messages) == 2
        assert messages[0].role == "system"
        assert messages[1].role == "user"
        assert "RBO" in messages[1].content

    def test_extract_rule_from_code_other_categories_use_default_prompt(
        self, tmp_path: Path, make_llm_stub
    ):
        """Non-RBO/CBO categories use default user prompt."""
        stub_llm = make_llm_stub('{"rule_id": "P001"}')
        agent = RuleMinerAgent(
            engine="test",
            work_dir=str(tmp_path),
            category=RuleCategory.POST_OPT,
            source_path="/test",
            llm_client=stub_llm,
        )
        code_file = CodeFile(
            path="/test/Rule.java", content="public class Rule {}", language="java"
        )

        agent.extract_rule_from_code(code_file)

        messages = stub_llm.last_messages
        assert "post_opt" in messages[1].content


class TestRBOMinerAgent:
    """Tests for RBOMinerAgent specialized miner."""

    def test_rbo_miner_creation(self, tmp_path: Path):
        """RBOMinerAgent can be instantiated correctly."""
        work_dir = str(tmp_path)
        agent = RBOMinerAgent(engine="clickhouse", work_dir=work_dir, source_path="/path/to/rules")
        assert agent.name == "RBOMiner"
        assert agent.engine == "clickhouse"
        assert agent.work_dir == work_dir
        assert agent.category == RuleCategory.RBO
        assert agent.source_path == "/path/to/rules"
        assert agent.llm_client is None

    def test_rbo_miner_inherits_from_rule_miner(self, tmp_path: Path):
        """RBOMinerAgent inherits from RuleMinerAgent."""
        agent = RBOMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")
        assert isinstance(agent, RuleMinerAgent)
        assert isinstance(agent, BaseAgent)

    def test_rbo_miner_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """RBOMinerAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = RBOMinerAgent(
            engine="starrocks",
            work_dir=str(tmp_path),
            source_path="/path/to/rbo",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_rbo_miner_is_rbo_rule_method(self, tmp_path: Path):
        """RBOMinerAgent _is_rbo_rule correctly identifies RBO patterns."""
        agent = RBOMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")

        rbo_content = """
        public class FilterPushdownRule implements Rule {
            // Pattern matching for filter pushdown
            public boolean matches(Operator op) {
                return op instanceof FilterOperator;
            }
            public Operator transform(Operator input) {
                // Transform without cost consideration
                return pushDownFilter(input);
            }
        }
        """
        assert (
            agent._is_rbo_rule({"content": rbo_content, "path": "/rules/FilterPushdownRule.java"})
            is True
        )

        cbo_content = """
        public class CostBasedJoinRule {
            private CostModel costModel;
            public double computeCost(Plan plan) {
                return costModel.estimateCost(plan);
            }
        }
        """
        assert (
            agent._is_rbo_rule({"content": cbo_content, "path": "/rules/CostBasedJoinRule.java"})
            is False
        )
        assert (
            agent._is_rbo_rule({"content": "class Rule {}", "path": "/rbo/SomeRule.java"}) is True
        )

    def test_rbo_miner_execute(self, tmp_path: Path):
        """RBOMinerAgent execute method scans and creates artifacts."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "FilterRule.java").write_text(
            """
            public class FilterRule implements Rule {
                public boolean matches(Operator op) { return true; }
                public Operator transform(Operator input) { return input; }
            }
            """,
            encoding="utf-8",
        )

        agent = RBOMinerAgent(
            engine="clickhouse", work_dir=str(tmp_path / "work"), source_path=str(source_dir)
        )
        result = agent.execute()

        assert isinstance(result, AgentResult)
        assert result.agent_name == "RBOMiner"
        assert result.status in ["partial", "success"]
        assert "category" in result.metadata
        assert result.metadata["category"] == "rbo"
        assert len(result.artifacts) == 1
        artifact = Path(result.artifacts[0])
        assert artifact.exists()
        assert artifact.name.endswith("rbo_rules.json")

        data = json.loads(artifact.read_text(encoding="utf-8"))
        assert data["engine"] == "clickhouse"
        assert data["category"] == "rbo"


class TestCBOMinerAgent:
    """Tests for CBOMinerAgent specialized miner."""

    def test_cbo_miner_creation(self, tmp_path: Path):
        """CBOMinerAgent can be instantiated correctly."""
        agent = CBOMinerAgent(
            engine="starrocks", work_dir=str(tmp_path), source_path="/path/to/cbo"
        )
        assert agent.name == "CBOMiner"
        assert agent.engine == "starrocks"
        assert agent.category == RuleCategory.CBO
        assert agent.source_path == "/path/to/cbo"
        assert agent.llm_client is None

    def test_cbo_miner_inherits_from_rule_miner(self, tmp_path: Path):
        """CBOMinerAgent inherits from RuleMinerAgent."""
        agent = CBOMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")
        assert isinstance(agent, RuleMinerAgent)

    def test_cbo_miner_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """CBOMinerAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = CBOMinerAgent(
            engine="postgres",
            work_dir=str(tmp_path),
            source_path="/path/to/cbo",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_cbo_miner_is_cbo_rule_method(self, tmp_path: Path):
        """CBOMinerAgent _is_cbo_rule correctly identifies CBO patterns."""
        agent = CBOMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")

        cbo_content = """
        public class JoinOrderRule {
            private CostModel costModel;
            private Statistics stats;
            public Plan chooseBestPlan(List<Plan> plans) {
                double minCost = Double.MAX_VALUE;
                for (Plan plan : plans) {
                    double cost = costModel.computeCost(plan, stats);
                    if (cost < minCost) { minCost = cost; }
                }
                return bestPlan;
            }
        }
        """
        assert (
            agent._is_cbo_rule({"content": cbo_content, "path": "/rules/JoinOrderRule.java"})
            is True
        )

        rbo_content = """
        public class SimpleTransformRule {
            public Operator transform(Operator op) {
                return rewritePattern(op);
            }
        }
        """
        assert (
            agent._is_cbo_rule({"content": rbo_content, "path": "/rules/SimpleTransformRule.java"})
            is False
        )
        assert (
            agent._is_cbo_rule({"content": "class Rule {}", "path": "/cbo/CostRule.java"}) is True
        )

    def test_cbo_miner_execute(self, tmp_path: Path):
        """CBOMinerAgent execute method scans and creates artifacts."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "CostRule.java").write_text(
            """
            public class CostRule {
                private CostModel costModel;
                private Statistics statistics;
                public double estimatedCost(Plan plan) {
                    return costModel.computeCost(plan);
                }
            }
            """,
            encoding="utf-8",
        )

        agent = CBOMinerAgent(
            engine="starrocks", work_dir=str(tmp_path / "work"), source_path=str(source_dir)
        )
        result = agent.execute()

        assert isinstance(result, AgentResult)
        assert result.agent_name == "CBOMiner"
        assert result.status in ["partial", "success"]
        assert result.metadata["category"] == "cbo"
        assert len(result.artifacts) == 1
        artifact = Path(result.artifacts[0])
        assert artifact.exists()
        assert artifact.name.endswith("cbo_rules.json")

        data = json.loads(artifact.read_text(encoding="utf-8"))
        assert data["engine"] == "starrocks"
        assert data["category"] == "cbo"


class TestScalarRuleMinerAgent:
    """Tests for ScalarRuleMinerAgent specialized miner."""

    def test_scalar_miner_creation(self, tmp_path: Path):
        """ScalarRuleMinerAgent can be instantiated correctly."""
        agent = ScalarRuleMinerAgent(
            engine="clickhouse", work_dir=str(tmp_path), source_path="/path/to/scalar"
        )
        assert agent.name == "ScalarRuleMiner"
        assert agent.engine == "clickhouse"
        assert agent.category == RuleCategory.SCALAR
        assert agent.source_path == "/path/to/scalar"
        assert agent.llm_client is None

    def test_scalar_miner_inherits_from_rule_miner(self, tmp_path: Path):
        """ScalarRuleMinerAgent inherits from RuleMinerAgent."""
        agent = ScalarRuleMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")
        assert isinstance(agent, RuleMinerAgent)

    def test_scalar_miner_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """ScalarRuleMinerAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = ScalarRuleMinerAgent(
            engine="postgres",
            work_dir=str(tmp_path),
            source_path="/path/to/scalar",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_scalar_miner_is_scalar_rule_method(self, tmp_path: Path):
        """ScalarRuleMinerAgent _is_scalar_rule correctly identifies scalar patterns."""
        agent = ScalarRuleMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")

        scalar_content = """
        public class ConstantFoldingRule {
            public Expression foldConstants(Expression expr) {
                if (expr.isConstant()) {
                    return evaluateLiteral(expr);
                }
                return expr;
            }
        }
        """
        assert (
            agent._is_scalar_rule(
                {"content": scalar_content, "path": "/rules/ConstantFoldingRule.java"}
            )
            is True
        )
        assert (
            agent._is_scalar_rule({"content": "class Rule {}", "path": "/scalar/SubqueryRule.java"})
            is True
        )

        nonscalar_content = """
        public class JoinRule {
            public Plan optimizeJoin(Plan plan) { return plan; }
        }
        """
        assert (
            agent._is_scalar_rule({"content": nonscalar_content, "path": "/rules/JoinRule.java"})
            is False
        )

    def test_scalar_miner_execute(self, tmp_path: Path):
        """ScalarRuleMinerAgent execute method scans and creates artifacts."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "ScalarRule.java").write_text(
            """
            public class ScalarRule {
                public Expression simplifyScalar(Expression expr) {
                    if (expr.isScalarSubquery()) {
                        return evaluateSubquery(expr);
                    }
                    return foldConstants(expr);
                }
            }
            """,
            encoding="utf-8",
        )

        agent = ScalarRuleMinerAgent(
            engine="clickhouse", work_dir=str(tmp_path / "work"), source_path=str(source_dir)
        )
        result = agent.execute()

        assert isinstance(result, AgentResult)
        assert result.agent_name == "ScalarRuleMiner"
        assert result.status in ["partial", "success"]
        assert result.metadata["category"] == "scalar"
        assert len(result.artifacts) == 1
        artifact = Path(result.artifacts[0])
        assert artifact.exists()
        assert artifact.name.endswith("scalar_rules.json")

        data = json.loads(artifact.read_text(encoding="utf-8"))
        assert data["engine"] == "clickhouse"
        assert data["category"] == "scalar"


class TestPostOptimizerMinerAgent:
    """Tests for PostOptimizerMinerAgent specialized miner."""

    def test_post_optimizer_miner_creation(self, tmp_path: Path):
        """PostOptimizerMinerAgent can be instantiated correctly."""
        agent = PostOptimizerMinerAgent(
            engine="starrocks", work_dir=str(tmp_path), source_path="/path/to/post_opt"
        )
        assert agent.name == "PostOptimizerMiner"
        assert agent.engine == "starrocks"
        assert agent.category == RuleCategory.POST_OPT
        assert agent.source_path == "/path/to/post_opt"
        assert agent.llm_client is None

    def test_post_optimizer_miner_inherits_from_rule_miner(self, tmp_path: Path):
        """PostOptimizerMinerAgent inherits from RuleMinerAgent."""
        agent = PostOptimizerMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")
        assert isinstance(agent, RuleMinerAgent)

    def test_post_optimizer_miner_with_llm_client(self, tmp_path: Path, make_llm_stub):
        """PostOptimizerMinerAgent can be instantiated with LLM client."""
        stub_llm = make_llm_stub()
        agent = PostOptimizerMinerAgent(
            engine="clickhouse",
            work_dir=str(tmp_path),
            source_path="/path/to/post_opt",
            llm_client=stub_llm,
        )
        assert agent.llm_client is stub_llm

    def test_post_optimizer_miner_is_post_opt_rule_method(self, tmp_path: Path):
        """PostOptimizerMinerAgent _is_post_opt_rule correctly identifies post-opt patterns."""
        agent = PostOptimizerMinerAgent(engine="test", work_dir=str(tmp_path), source_path="/test")

        post_opt_content = """
        public class PlanRefinementRule {
            public void postOptimize(Plan plan) {
                refinePlan(plan);
                finalizePlanProperties(plan);
            }
        }
        """
        assert (
            agent._is_post_opt_rule(
                {"content": post_opt_content, "path": "/rules/PlanRefinementRule.java"}
            )
            is True
        )
        assert (
            agent._is_post_opt_rule({"content": "class Rule {}", "path": "/postopt/FinalRule.java"})
            is True
        )

        normal_content = """
        public class NormalRule {
            public Plan optimize(Plan plan) { return plan; }
        }
        """
        assert (
            agent._is_post_opt_rule({"content": normal_content, "path": "/rules/NormalRule.java"})
            is False
        )

    def test_post_optimizer_miner_execute(self, tmp_path: Path):
        """PostOptimizerMinerAgent execute method scans and creates artifacts."""
        source_dir = tmp_path / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "PostOptRule.java").write_text(
            """
            public class PostOptRule {
                public void post_optimize(Plan plan) {
                    refinePlan(plan);
                }
            }
            """,
            encoding="utf-8",
        )

        agent = PostOptimizerMinerAgent(
            engine="starrocks", work_dir=str(tmp_path / "work"), source_path=str(source_dir)
        )
        result = agent.execute()

        assert isinstance(result, AgentResult)
        assert result.agent_name == "PostOptimizerMiner"
        assert result.status in ["partial", "success"]
        assert result.metadata["category"] == "post_opt"
        assert len(result.artifacts) == 1
        artifact = Path(result.artifacts[0])
        assert artifact.exists()
        assert artifact.name.endswith("post_opt_rules.json")

        data = json.loads(artifact.read_text(encoding="utf-8"))
        assert data["engine"] == "starrocks"
        assert data["category"] == "post_opt"


class TestSpecializedMinersExports:
    """Tests for specialized miner exports from agents module."""

    def test_specialized_miners_exported_from_agents_module(self):
        """All specialized miners are exported from agents.__init__."""
        from vela_optimizer_evidence.agents import (
            CBOMinerAgent,
            PostOptimizerMinerAgent,
            RBOMinerAgent,
            ScalarRuleMinerAgent,
        )

        assert CBOMinerAgent.name == "CBOMiner"
        assert RBOMinerAgent.name == "RBOMiner"
        assert ScalarRuleMinerAgent.name == "ScalarRuleMiner"
        assert PostOptimizerMinerAgent.name == "PostOptimizerMiner"

    def test_specialized_miners_in_all_list(self):
        """Specialized miners are in __all__ list."""
        import vela_optimizer_evidence.agents as agents_module

        assert "RBOMinerAgent" in agents_module.__all__
        assert "CBOMinerAgent" in agents_module.__all__
        assert "ScalarRuleMinerAgent" in agents_module.__all__
        assert "PostOptimizerMinerAgent" in agents_module.__all__
