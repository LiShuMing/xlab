"""Rule enumerator for extracting rules from engine source code."""

import hashlib
import json
import re
from pathlib import Path

import yaml

from vela_optimizer_scanner.models import (
    CATEGORY_ALIASES,
    EngineConfig,
    Language,
    OptimizerFramework,
    RuleCategory,
    Task,
    TaskStatus,
    task_to_dict,
)
from vela_optimizer_scanner.scanners import (
    CppClassScanner,
    CppFunctionScanner,
    CScanner,
    JavaScanner,
    OptgenScanner,
    ScanResult,
)


class RuleEnumerator:
    """Enumerates rules from engine source code."""

    def __init__(self, engine_config_path: Path, source_root: Path):
        """Initialize with engine configuration."""
        self.config_path = engine_config_path
        self.source_root = Path(source_root).resolve()
        self.config = self._load_config()

    def _load_config(self) -> EngineConfig:
        """Load engine configuration from YAML."""
        with open(self.config_path) as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            raise ValueError("Engine configuration must be a YAML mapping")
        required = {
            "engine_id",
            "display_name",
            "version",
            "language",
            "optimizer_framework",
            "optimizer_root",
            "patterns",
        }
        missing = required - data.keys()
        if missing:
            raise ValueError(f"Missing engine configuration keys: {sorted(missing)}")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", data["engine_id"]):
            raise ValueError("engine_id must contain only letters, digits, '_' and '-'")
        if not isinstance(data["patterns"], dict) or not data["patterns"]:
            raise ValueError("patterns must be a nonempty mapping")
        for category, config in data["patterns"].items():
            if category not in CATEGORY_ALIASES:
                raise ValueError(f"Unknown rule category: {category}")
            if not isinstance(config, dict):
                raise ValueError(f"{category} must be a mapping")
            if config.get("disabled_reason"):
                continue
            if not isinstance(config.get("glob"), str) or not config["glob"]:
                raise ValueError(f"{category} requires a nonempty glob")
            for key in ("class_pattern", "func_pattern", "dsl_rule_pattern"):
                if key in config:
                    if not isinstance(config[key], str) or not config[key]:
                        raise ValueError(f"{category}.{key} must be nonempty")
                    re.compile(config[key])
        return EngineConfig(
            engine_id=data["engine_id"],
            display_name=data["display_name"],
            version=data["version"],
            language=Language(data["language"]),
            optimizer_framework=OptimizerFramework(data["optimizer_framework"]),
            optimizer_root=data["optimizer_root"],
            patterns=data.get("patterns", {}),
            lifecycle_entry=data.get("lifecycle_entry", {}),
            rule_registry=data.get("rule_registry", {}),
            scanner_hints=data.get("scanner_hints", {}),
        )

    def enumerate_rules(self) -> list[ScanResult]:
        """Enumerate all rules from the engine source."""
        scanner = self._create_scanner()
        scanner.optimizer_root()
        results = scanner.scan()
        for result in results:
            result.source_file = result.source_file.relative_to(self.source_root)
            if result.dsl_file:
                result.dsl_file = result.dsl_file.relative_to(self.source_root)
        return results

    def input_fingerprint(self) -> str:
        """Cache key covers configuration, root, matching files and generated Go siblings."""
        scanner = self._create_scanner()
        scanner.optimizer_root()
        files = set()
        for config in self.config.patterns.values():
            if config.get("disabled_reason"):
                continue
            for pattern in config.get("key_files") or [config["glob"]]:
                files.update(scanner._find_files(pattern))
        for path in list(files):
            if path.suffix == ".opt":
                for suffix in ("_gen.go", ".og.go"):
                    generated = path.with_name(path.stem + suffix)
                    if generated.is_file():
                        if not generated.resolve().is_relative_to(self.source_root):
                            raise ValueError("Generated Go source escapes source_root")
                        files.add(generated)
        digest = hashlib.sha256(self.config_path.read_bytes())
        digest.update(str(self.source_root).encode())
        for path in sorted(files):
            digest.update(str(path.relative_to(self.source_root)).encode())
            digest.update(path.read_bytes())
        return digest.hexdigest()

    def _create_scanner(self):
        """Create appropriate scanner for the engine language."""
        lang = self.config.language
        framework = self.config.optimizer_framework
        config_dict = {
            "engine_id": self.config.engine_id,
            "optimizer_root": self.config.optimizer_root,
            "patterns": self.config.patterns,
            "scanner_hints": self.config.scanner_hints,
        }

        if lang == Language.CPP:
            if framework == OptimizerFramework.CUSTOM:
                # ClickHouse uses function-based approach
                return CppFunctionScanner(config_dict, self.source_root)
            else:
                # StarRocks, GPDB, Columbia use class-based approach
                return CppClassScanner(config_dict, self.source_root)
        elif lang == Language.JAVA:
            return JavaScanner(config_dict, self.source_root)
        elif lang == Language.GO:
            return OptgenScanner(config_dict, self.source_root)
        elif lang == Language.C:
            return CScanner(config_dict, self.source_root)
        else:
            raise ValueError(f"Unsupported language: {lang}")

    def generate_tasks(self, scan_results: list[ScanResult]) -> list[Task]:
        """Generate analysis tasks from scan results."""
        tasks = []

        for i, result in enumerate(scan_results):
            category = CATEGORY_ALIASES[result.category]

            # Priority: RBO/CBO (P1), Properties/Statistics (P2), Scalar/Post-Opt (P3)
            priority_map = {
                RuleCategory.RBO: 1,
                RuleCategory.CBO: 1,
                RuleCategory.PROPERTY: 2,
                RuleCategory.STATISTICS: 2,
                RuleCategory.SCALAR: 3,
                RuleCategory.POST_OPT: 3,
            }
            priority = priority_map.get(category, 3)

            # Estimate tokens
            estimated_tokens = len(result.source_snippet) // 4

            task = Task(
                task_id=f"{self.config.engine_id}::{result.category}::{result.rule_name}",
                engine_id=self.config.engine_id,
                category=category,
                rule_name=result.rule_name,
                source_file=str(result.source_file),
                source_snippet=result.source_snippet,
                optimizer_framework=self.config.optimizer_framework,
                language=self.config.language,
                status=TaskStatus.PENDING,
                priority=priority,
                estimated_tokens=estimated_tokens,
                dsl_file=str(result.dsl_file) if result.dsl_file else None,
                dsl_snippet=result.dsl_snippet,
                metadata={
                    **result.metadata,
                    "source_sha256": hashlib.sha256(result.source_snippet.encode()).hexdigest(),
                },
            )
            serialized = task_to_dict(task)
            inputs = {
                "config_sha256": hashlib.sha256(self.config_path.read_bytes()).hexdigest(),
                "source_root": str(self.source_root),
                "task": {
                    key: serialized[key]
                    for key in (
                        "engine_id",
                        "category",
                        "rule_name",
                        "source_file",
                        "source_snippet",
                        "dsl_file",
                        "dsl_snippet",
                        "optimizer_framework",
                        "language",
                        "metadata",
                    )
                },
            }
            task.metadata["analysis_input_sha256"] = hashlib.sha256(
                json.dumps(inputs, sort_keys=True).encode()
            ).hexdigest()
            tasks.append(task)

        if len({task.task_id for task in tasks}) != len(tasks):
            raise ValueError(
                "Duplicate rule task IDs; narrow configuration or rename duplicate rules"
            )
        return tasks

    def save_tasks(self, tasks: list[Task], output_path: Path):
        """Save tasks to task queue JSON."""
        tasks_data = [task_to_dict(task) for task in tasks]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(tasks_data, handle, indent=2)
        return len(tasks_data)
