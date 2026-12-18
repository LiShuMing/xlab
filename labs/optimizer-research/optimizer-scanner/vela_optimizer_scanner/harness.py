"""Analysis harness for running LLM analysis on rules."""

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from vela_optimizer_scanner.models import (
    RuleAnalysis,
    RuleCategory,
    Task,
    TaskStatus,
    task_from_dict,
    task_to_dict,
)


class AnalysisHarness:
    """Harness for running LLM analysis on optimizer rules."""

    def __init__(
        self,
        task_queue_path: Path,
        output_dir: Path,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        env_file: Path | None = None,
        provider: str | None = None,
        mock: bool = False,
        client=None,
    ):
        """Initialize the analysis harness."""
        self.task_queue_path = task_queue_path
        self.output_dir = output_dir
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.tasks: list[Task] = []
        self.prompts_dir = Path(__file__).parent / "prompts"

        # Load prompts
        self.prompts = self._load_prompts()

        self.client = None
        self.openai_client = None
        self._norma_client = None
        self._norma_provider = None
        self.mock = mock
        self.provenance_mode = "mock" if mock else "llm_unverified"
        self._original_tasks = []
        if mock:
            self.model = "mock-offline"
            return
        from vela_optimizer_scanner.config import get_settings

        settings = get_settings(env_file)
        api_key = api_key or settings.llm_api_key
        base_url = base_url or settings.llm_base_url
        self.model = model or settings.llm_model
        provider = provider or settings.llm.provider
        if provider not in {"openai", "anthropic"}:
            raise ValueError("LLM provider must be 'openai' or 'anthropic'")
        if not self.model:
            raise ValueError("Analysis requires --model or LLM_MODEL (or explicit --mock)")
        if client is not None:
            self.provenance_mode = "injected_test_client"
            if provider == "openai":
                self.openai_client = client
            else:
                self.client = client
            return
        if not api_key:
            raise ValueError("Analysis requires LLM_API_KEY (or explicit --mock)")
        try:
            from norma.llm.client import (
                AnthropicProvider as NormaAnthropicProvider,
            )
            from norma.llm.client import (
                ChatClient as NormaChatClient,
            )
            from norma.llm.client import (
                OpenAICompatibleProvider as NormaOpenAIProvider,
            )
            from norma.llm.client import (
                RetryPolicy as NormaRetryPolicy,
            )

            if provider == "openai":
                self._norma_provider = NormaOpenAIProvider(
                    base_url=base_url,
                    api_key=api_key,
                    timeout_s=float(settings.llm_timeout),
                )
            else:
                anth_url = (
                    "https://api.anthropic.com"
                    if base_url == "https://api.openai.com/v1"
                    else base_url
                )
                self._norma_provider = NormaAnthropicProvider(
                    api_key=api_key,
                    base_url=anth_url,
                    timeout_s=float(settings.llm_timeout),
                )
            self._norma_client = NormaChatClient(
                self._norma_provider,
                retry=NormaRetryPolicy(max_attempts=3, base_delay_s=1.0),
            )
            return
        except ImportError:
            pass
        try:
            if provider == "openai":
                from openai import OpenAI

                self.openai_client = OpenAI(
                    api_key=api_key, base_url=base_url, timeout=settings.llm_timeout
                )
            else:
                from anthropic import Anthropic

                kwargs = {"api_key": api_key, "timeout": settings.llm_timeout}
                if base_url != "https://api.openai.com/v1":
                    kwargs["base_url"] = base_url
                self.client = Anthropic(**kwargs)
        except ImportError as exc:
            raise ValueError(
                "Install norma or vela-optimizer-scanner[llm] for live analysis"
            ) from exc

    def _load_prompts(self) -> dict[str, str]:
        """Load prompt templates."""
        prompts = {}
        for prompt_file in self.prompts_dir.glob("*.txt"):
            category = prompt_file.stem.replace("_prompt", "")
            with open(prompt_file) as f:
                prompts[category] = f.read()
        return prompts

    def load_tasks(self, engine_id: str | None = None) -> list[Task]:
        """Load tasks from task queue."""
        with open(self.task_queue_path) as f:
            tasks_data = json.load(f)

        if not isinstance(tasks_data, list):
            raise ValueError("Task queue must be a JSON array")
        self._original_tasks = tasks_data
        self.tasks = [
            task_from_dict(item)
            for item in tasks_data
            if engine_id is None or item["engine_id"] == engine_id
        ]

        return self.tasks

    def run_analysis(
        self,
        engine_id: str | None = None,
        max_tasks: int | None = None,
        resume: bool = True,
    ) -> dict[str, int]:
        """Run analysis on pending tasks."""
        self.load_tasks(engine_id)
        if max_tasks is not None and max_tasks < 0:
            raise ValueError("max_tasks must be nonnegative")

        # Filter to pending tasks
        pending_tasks = [t for t in self.tasks if t.status == TaskStatus.PENDING]
        if resume:
            # Also include failed tasks up to retry limit
            pending_tasks += [
                t for t in self.tasks if t.status == TaskStatus.FAILED and t.retries < 2
            ]

        if max_tasks is not None:
            pending_tasks = pending_tasks[:max_tasks]

        print(f"Found {len(pending_tasks)} tasks to analyze")

        stats = {"completed": 0, "failed": 0, "needs_review": 0}

        for i, task in enumerate(pending_tasks):
            print(f"[{i + 1}/{len(pending_tasks)}] Analyzing {task.task_id}...")

            try:
                result = self._analyze_task(task)

                if result is not None:
                    task.error_message = None
                    task.result = result
                    task.status = TaskStatus.DONE
                    task.analyzed_at = datetime.now().isoformat()
                    task.confidence = result.get("confidence", 0.5)

                    if (
                        self.provenance_mode in {"mock", "injected_test_client"}
                        or result.get("needs_review", False)
                        or result.get("confidence", 0.0) < 0.7
                    ):
                        task.status = TaskStatus.NEEDS_REVIEW
                    # Save before recording success; failed writes remain failed tasks.
                    self._save_result(task, result)
                    if task.status == TaskStatus.NEEDS_REVIEW:
                        stats["needs_review"] += 1
                    else:
                        stats["completed"] += 1
                else:
                    task.status = TaskStatus.FAILED
                    task.error_message = "Model returned no valid analysis object"
                    task.retries += 1
                    stats["failed"] += 1

            except Exception as e:
                print(f"Error analyzing {task.task_id}: {e}")
                task.status = TaskStatus.FAILED
                task.error_message = str(e)
                task.retries += 1
                stats["failed"] += 1

            # Update task queue periodically
            if (i + 1) % 20 == 0:
                self._update_task_queue()

        # Final save
        self._update_task_queue()

        return stats

    def _analyze_task(self, task: Task) -> dict[str, Any] | None:
        """Analyze a single task using LLM."""
        if self.mock:
            return self._mock_result(task)
        if not self._norma_client and not self.client and not self.openai_client:
            raise RuntimeError("No configured analysis client")

        # Build prompt
        prompt = self._build_prompt(task)

        if self._norma_client is not None:
            return self._analyze_with_norma(prompt)

        # Use OpenAI-compatible client (qwen, glm, etc.)
        if self.openai_client:
            return self._analyze_with_openai(prompt)

        # Use Anthropic client (Claude)
        return self._analyze_with_anthropic(prompt)

    def _analyze_with_norma(self, prompt: str) -> dict[str, Any] | None:
        """Analyze using Norma's unified OpenAI/Anthropic ChatClient."""
        from norma.core.types import ChatMessage as NormaChatMessage

        eff_temp = None if (self.model or "").strip().lower() == "auto" else 0.0
        for attempt in range(3):
            try:
                resp = self._norma_client.complete(
                    [NormaChatMessage(role="user", content=prompt)],
                    model=self.model,
                    max_tokens=2000,
                    temperature=eff_temp,
                    use_cache=False,
                )
                result = self._parse_json_response(resp.content)
                if result:
                    return result
                print("  Failed to parse JSON, retrying...")
            except Exception as e:
                print(f"API error (attempt {attempt + 1}): {e}")
                time.sleep(2**attempt)
        return None

    def _analyze_with_openai(self, prompt: str) -> dict[str, Any] | None:
        """Analyze using OpenAI-compatible API."""
        for attempt in range(3):
            try:
                response = self.openai_client.chat.completions.create(
                    model=self.model,
                    max_tokens=2000,
                    temperature=0,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt,
                        }
                    ],
                )

                content = response.choices[0].message.content if response.choices else ""

                # Parse JSON response
                result = self._parse_json_response(content)
                if result:
                    return result
                else:
                    print("  Failed to parse JSON, retrying...")

            except Exception as e:
                print(f"API error (attempt {attempt + 1}): {e}")
                time.sleep(2**attempt)

        return None

    def _analyze_with_anthropic(self, prompt: str) -> dict[str, Any] | None:
        """Analyze using Anthropic API."""
        for attempt in range(3):
            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=2000,
                    temperature=0,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt,
                        }
                    ],
                )

                content = response.content[0].text if response.content else ""

                # Parse JSON response
                result = self._parse_json_response(content)
                if result:
                    return result

            except Exception as e:
                print(f"API error (attempt {attempt + 1}): {e}")
                time.sleep(2**attempt)

        return None

    def _build_prompt(self, task: Task) -> str:
        """Build analysis prompt for a task."""
        # Select prompt template based on category
        category_map = {
            RuleCategory.RBO: "rbo",
            RuleCategory.CBO: "cbo",
            RuleCategory.SCALAR: "scalar",
            RuleCategory.PROPERTY: "property",
            RuleCategory.POST_OPT: "rbo",  # Use RBO template as base
            RuleCategory.STATISTICS: "cbo",  # Use CBO template as base
        }

        template_key = category_map.get(task.category, "rbo")
        template = self.prompts.get(template_key, self.prompts["rbo"])

        # Build framework-specific questions
        framework_questions = self._get_framework_questions(task)

        # Build DSL section if applicable
        dsl_section = ""
        if task.dsl_snippet:
            dsl_section = f"DSL Snippet ({task.dsl_file}):\n```\n{task.dsl_snippet}\n```\n\n"

        # Fill template
        prompt = template.format(
            engine=task.engine_id,
            optimizer_framework=task.optimizer_framework.value,
            rule_name=task.rule_name,
            language=task.language.value,
            source_snippet=task.source_snippet[:8000],  # Limit snippet size
            dsl_section=dsl_section,
            framework_specific_questions=framework_questions,
        )

        return prompt

    def _get_framework_questions(self, task: Task) -> str:
        """Get framework-specific questions."""
        framework = task.optimizer_framework.value

        questions_by_framework = {
            "cascades": """Cascades-specific questions:
- Does this rule trigger Enforcer insertion?
- How does it control Memo explore depth?
- Which group expressions does it match?""",
            "optgen": """Optgen DSL-specific questions:
- What is the algebraic semantics of the match pattern?
- What is the algebraic semantics of the replace pattern?
- What Memo expression does this transform?""",
            "custom": """Custom optimizer questions:
- In which Pass does this optimization execute?
- Is this transformation idempotent?
- What are the dependencies between Passes?""",
            "path_based": """Path-based questions:
- What type of Path does this function generate?
- Which cost functions does it interact with?
- How does it compare path costs?""",
            "volcano": """Volcano-specific questions:
- Does this rule belong to HepPlanner or VolcanoPlanner?
- What is the rule's place in the optimization phase?
- How does it interact with the trait system?""",
        }
        return questions_by_framework.get(framework, "")

    def _parse_json_response(self, content: str) -> dict[str, Any] | None:
        """Parse JSON from LLM response."""
        # Try to find JSON block
        json_match = None

        # Look for ```json blocks
        if "```json" in content:
            start = content.find("```json") + 7
            end = content.find("```", start)
            if end > start:
                json_match = content[start:end].strip()
        elif "```" in content:
            start = content.find("```") + 3
            end = content.find("```", start)
            if end > start:
                json_match = content[start:end].strip()

        if json_match:
            try:
                return self._validate_response(json.loads(json_match))
            except json.JSONDecodeError:
                pass

        # Try parsing entire content
        try:
            return self._validate_response(json.loads(content.strip()))
        except json.JSONDecodeError:
            pass

        return None

    @staticmethod
    def _validate_response(result):
        if not isinstance(result, dict):
            return None
        confidence = result.get("confidence")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
        ):
            return None
        if not isinstance(result.get("summary"), str) or not result["summary"].strip():
            return None
        if "needs_review" in result and not isinstance(result["needs_review"], bool):
            return None
        for key in (
            "canonical_name",
            "logical_category",
            "ra_input_pattern",
            "ra_output_pattern",
            "ra_condition",
        ):
            if key in result and not isinstance(result[key], str):
                return None
        return result

    def _mock_result(self, task: Task) -> dict[str, Any]:
        """Generate mock result for testing without API."""
        return {
            "summary": f"Mock analysis for {task.rule_name}",
            "ra_input_pattern": "Mock input pattern",
            "ra_output_pattern": "Mock output pattern",
            "ra_condition": "Mock condition",
            "correctness_conditions": ["Mock condition 1"],
            "performance_impact": "Mock performance impact",
            "edge_cases": ["Mock edge case"],
            "canonical_name": f"mock.category.{task.rule_name.lower()}",
            "logical_category": "other",
            "framework_notes": "Mock framework notes",
            "confidence": 0.5,
        }

    def _save_result(self, task: Task, result: dict[str, Any]):
        """Save analysis result to JSONL file."""
        # Build RuleAnalysis object
        analysis = RuleAnalysis(
            task_id=task.task_id,
            engine_id=task.engine_id,
            category=task.category.value,
            rule_name=task.rule_name,
            source_file=task.source_file,
            dsl_snippet=task.dsl_snippet,
            optimizer_framework=task.optimizer_framework.value,
            summary=result.get("summary", ""),
            ra_input_pattern=result.get("ra_input_pattern", ""),
            ra_output_pattern=result.get("ra_output_pattern", ""),
            ra_condition=result.get("ra_condition", ""),
            correctness_conditions=result.get("correctness_conditions", []),
            performance_impact=result.get("performance_impact", ""),
            edge_cases=result.get("edge_cases", []),
            framework_notes=result.get("framework_notes"),
            enforcer_triggered=result.get("enforcer_triggered"),
            stats_dependencies=result.get("stats_dependencies", []),
            logical_category=result.get("logical_category", "other"),
            canonical_name=result.get("canonical_name", ""),
            related_rules=result.get("related_rules", []),
            confidence=result.get("confidence", 0.0),
            needs_review=task.status == TaskStatus.NEEDS_REVIEW,
            model_version=self.model,
            provenance={
                "mode": self.provenance_mode,
                "source_sha256": task.metadata.get("source_sha256"),
                "analysis_input_sha256": task.metadata.get("analysis_input_sha256"),
                "semantic_verification": "not_performed",
                "performance_measurement": "not_performed",
            },
        )

        # Create engine output directory
        engine_dir = self.output_dir / task.engine_id
        engine_dir.mkdir(parents=True, exist_ok=True)

        # Append to category-specific JSONL file
        output_file = engine_dir / f"{task.category.value}_rules.jsonl"
        with open(output_file, "a") as f:
            f.write(json.dumps(analysis.to_dict(), ensure_ascii=False) + "\n")

    def _update_task_queue(self):
        """Update selected records while preserving untouched engines and unknown fields."""
        updates = {task.task_id: task_to_dict(task) for task in self.tasks}
        with self.task_queue_path.open(encoding="utf-8") as handle:
            current = json.load(handle)
        tasks_data = [{**item, **updates.get(item["task_id"], {})} for item in current]
        temporary = self.task_queue_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(tasks_data, indent=2), encoding="utf-8")
        temporary.replace(self.task_queue_path)
