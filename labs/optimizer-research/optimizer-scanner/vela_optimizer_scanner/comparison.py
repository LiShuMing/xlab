"""Comparison engine for multi-engine analysis."""

import json
from pathlib import Path
from typing import Any

from vela_optimizer_scanner.models import LOGICAL_CATEGORIES, DiffMatrixEntry


def load_analysis_records(data_dir: Path) -> list[dict[str, Any]]:
    """Load latest records, excluding stale analyses after source re-enumeration."""
    queue_path = data_dir / "task_queue.json"
    queued = None
    if queue_path.exists():
        queued = {task["task_id"]: task for task in json.loads(queue_path.read_text())}
    latest = {}
    for path in sorted(data_dir.glob("*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            task_id = record["task_id"]
            if queued is not None:
                task = queued.get(task_id)
                if task is None:
                    continue
                current_sha = task.get("metadata", {}).get("analysis_input_sha256")
                if (
                    current_sha
                    and record.get("provenance", {}).get("analysis_input_sha256") != current_sha
                ):
                    continue
            prior = latest.get(task_id)
            if prior is None or record.get("analyzed_at", "") >= prior.get("analyzed_at", ""):
                latest[task_id] = record
    return list(latest.values())


class CanonicalNormalizer:
    """Normalizes rule names across engines."""

    def __init__(self, data_dir: Path, api_key: str | None = None):
        self.data_dir = data_dir
        self.api_key = api_key
        self.canonical_map: dict[str, dict[str, str]] = {}

    def normalize(self) -> dict[str, dict[str, str]]:
        """Normalize canonical names across all engines."""
        # Load all rules
        all_rules = self._load_all_rules()

        # Group by logical category
        by_category: dict[str, list[dict]] = {cat: [] for cat in LOGICAL_CATEGORIES}
        for rule in all_rules:
            cat = rule.get("logical_category", "other")
            if cat in by_category:
                by_category[cat].append(rule)

        # For each category, build mapping
        for category, rules in by_category.items():
            if not rules:
                continue

            # Group by engine
            by_engine: dict[str, list[str]] = {}
            for rule in rules:
                engine = rule["engine_id"]
                name = rule.get("canonical_name") or rule["rule_name"]
                if engine not in by_engine:
                    by_engine[engine] = []
                by_engine[engine].append(name)

            # Build mapping (simplified version without LLM for now)
            self._build_mapping_for_category(category, by_engine)

        # Save mapping
        self._save_mapping()

        return self.canonical_map

    def _load_all_rules(self) -> list[dict[str, Any]]:
        return load_analysis_records(self.data_dir)

    def _build_mapping_for_category(self, category: str, by_engine: dict[str, list[str]]):
        """Build canonical name mapping for a category."""
        self.canonical_map[category] = {}

        # Simple heuristic: group by common keywords
        for engine, names in by_engine.items():
            for name in names:
                # Use name as canonical if it looks standardized
                if "." in name:
                    canonical = name
                else:
                    canonical = f"{category}.{name.lower().replace(' ', '_')}"

                key = f"{engine}::{name}"
                self.canonical_map[category][key] = canonical

    def _save_mapping(self):
        """Save canonical name mapping."""
        output_file = self.data_dir / "canonical_name_map.json"
        with open(output_file, "w") as f:
            json.dump(self.canonical_map, f, indent=2)


class DiffMatrixGenerator:
    """Generates diff matrix across engines."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.engines = [
            "starrocks",
            "doris",
            "clickhouse",
            "gpdb_orca",
            "calcite",
            "cockroachdb",
            "postgres",
            "columbia",
        ]

    def generate(self) -> list[DiffMatrixEntry]:
        """Generate diff matrix for all canonical rules."""
        # Load canonical mapping
        canonical_map = self._load_canonical_map()

        # Load all rules
        all_rules = self._load_all_rules()

        self.engines = sorted({rule["engine_id"] for rule in all_rules})
        # Group by canonical name, applying the normalization artifact.
        by_canonical: dict[str, list[dict]] = {}
        for rule in all_rules:
            original = rule.get("canonical_name") or rule["rule_name"]
            category = rule.get("logical_category", "other")
            canonical = canonical_map.get(category, {}).get(
                f"{rule['engine_id']}::{original}", original
            )
            if canonical not in by_canonical:
                by_canonical[canonical] = []
            by_canonical[canonical].append(rule)

        # Generate diff entries
        entries = []
        for canonical_name, rules in by_canonical.items():
            entry = self._create_diff_entry(canonical_name, rules)
            entries.append(entry)

        # Save matrix
        self._save_matrix(entries)

        return entries

    def _load_canonical_map(self) -> dict:
        """Load canonical name mapping."""
        map_file = self.data_dir / "canonical_name_map.json"
        if map_file.exists():
            with open(map_file) as f:
                return json.load(f)
        return {}

    def _load_all_rules(self) -> list[dict[str, Any]]:
        return load_analysis_records(self.data_dir)

    def _create_diff_entry(self, canonical_name: str, rules: list[dict]) -> DiffMatrixEntry:
        """Create diff entry for a canonical rule."""
        # Build engine presence map
        engines_data = {}
        for engine in self.engines:
            engine_rules = [r for r in rules if r["engine_id"] == engine]
            if engine_rules:
                rule = engine_rules[0]
                engines_data[engine] = {
                    "present": True,
                    "rule_name": rule["rule_name"],
                    "confidence": rule.get("confidence", 0.5),
                    "ra_input": rule.get("ra_input_pattern", ""),
                    "ra_output": rule.get("ra_output_pattern", ""),
                    "provenance_modes": sorted(
                        {r.get("provenance", {}).get("mode", "unknown") for r in engine_rules}
                    ),
                    "rule_names": sorted({r["rule_name"] for r in engine_rules}),
                }
            else:
                engines_data[engine] = {"present": False}

        # Check if all present
        all_present = all(e.get("present", False) for e in engines_data.values())

        # Calculate alignment score
        present_count = sum(1 for e in engines_data.values() if e.get("present", False))
        alignment_score = present_count / len(self.engines)

        return DiffMatrixEntry(
            canonical_name=canonical_name,
            logical_category=rules[0].get("logical_category", "other"),
            engines=engines_data,
            all_present=all_present,
            semantic_equivalent=None,  # Not evaluated; name similarity is not semantic evidence.
            diff_summary="Name-based grouping only; semantic equivalence has not been evaluated.",
            alignment_score=alignment_score,
        )

    def _save_matrix(self, entries: list[DiffMatrixEntry]):
        """Save diff matrix to JSON."""
        matrix_data = []
        for entry in entries:
            matrix_data.append(
                {
                    "canonical_name": entry.canonical_name,
                    "logical_category": entry.logical_category,
                    "engines": entry.engines,
                    "all_present": entry.all_present,
                    "semantic_equivalent": entry.semantic_equivalent,
                    "diff_summary": entry.diff_summary,
                    "alignment_score": entry.alignment_score,
                }
            )

        output_file = self.data_dir / "diff_matrix.json"
        with open(output_file, "w") as f:
            json.dump(matrix_data, f, indent=2)


class ScoringEngine:
    """Scores engines on various dimensions."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.engines = [
            "starrocks",
            "doris",
            "clickhouse",
            "gpdb_orca",
            "calcite",
            "cockroachdb",
            "postgres",
            "columbia",
        ]

    def calculate_scores(self) -> dict[str, dict[str, float]]:
        """Calculate scores for all engines."""
        # Load diff matrix
        matrix_file = self.data_dir / "diff_matrix.json"
        if not matrix_file.exists():
            return {}

        with open(matrix_file) as f:
            matrix = json.load(f)

        scores = {}
        self.engines = sorted({engine for entry in matrix for engine in entry["engines"]})

        for engine in self.engines:
            # Calculate coverage
            present_count = sum(
                1 for entry in matrix if entry["engines"].get(engine, {}).get("present", False)
            )
            coverage = present_count / len(matrix) if matrix else 0

            # Calculate average confidence
            confidences = [
                entry["engines"][engine]["confidence"]
                for entry in matrix
                if entry["engines"].get(engine, {}).get("present", False)
                and "confidence" in entry["engines"][engine]
            ]
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0

            scores[engine] = {
                "observed_name_coverage_percent": coverage * 100,
                "mean_model_confidence_percent": avg_confidence * 100,
            }

        # Save scores
        scores_file = self.data_dir / "scoring.json"
        with open(scores_file, "w") as f:
            json.dump(scores, f, indent=2)

        return scores
