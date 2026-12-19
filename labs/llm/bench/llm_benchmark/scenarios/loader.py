"""Pure-stdlib Markdown benchmark loader and validator.

Loads standardized benchmark suites from a directory tree::

    benchmarks/
      FORMAT.md                  # Human & agent specification
      <suite-name>/
        suite.md                 # Suite metadata + shared Schema / Tools / System Prompt
        01_<case_id>.md          # Individual standardized benchmark case
        02_<case_id>.md

Zero external dependencies (no PyYAML required): parses YAML-subset frontmatter
(strings, ints, floats, bools, inline lists) and ``## Section`` Markdown headings
containing prose or fenced code blocks.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llm_benchmark.scenarios.graders import (
    GRADER_TYPES,
    build_chat_grader,
    generate_vision_png,
    validate_json_rules,
)
from llm_benchmark.scenarios.vision_gen import png_sha256, png_to_data_uri

DEFAULT_BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)\n```", re.DOTALL)


@dataclass(frozen=True)
class SuiteManifest:
    """Suite-level metadata and shared assets loaded from ``<suite>/suite.md``."""

    name: str
    modality: str
    runner: str
    description: str
    tier: str = "special"
    order: int = 100
    response_format: dict[str, Any] | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    system_prompt: str = ""
    questions: dict[str, dict[str, Any]] | None = None
    seed_sql: str = ""
    support_tickets: dict[str, dict[str, Any]] | None = None
    mock_fixtures: dict[str, Any] | None = None
    source_path: Path | None = None

    @property
    def is_default(self) -> bool:
        return self.tier == "default"

    @property
    def is_hard(self) -> bool:
        return self.tier == "hard"


@dataclass(frozen=True)
class LoadedCaseDocument:
    """Raw parsed representation of one ``<case>.md`` benchmark file."""

    case_id: str
    suite: str
    modality: str
    title: str
    grader: str
    max_tokens: int
    tags: tuple[str, ...]
    prompt: str
    source_lines: tuple[str, ...]
    image_spec: dict[str, Any] | None
    image_specs: tuple[dict[str, Any], ...]
    response_format: dict[str, Any] | None
    tools: list[dict[str, Any]] | None
    tool_choice: Any
    state: dict[str, Any] | None
    oracle: dict[str, Any]
    frontmatter: dict[str, Any]
    source_path: Path


@dataclass(frozen=True)
class ScenarioCase:
    """A single executable deterministic chat/vision/tool evaluation case."""

    case_id: str
    suite: str
    modality: str
    description: str
    messages: list[dict[str, Any]]
    grader: Any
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


@dataclass(frozen=True)
class AgentMultiturnCase:
    """A stateful multi-turn Agent & Guardrail scenario loaded from Markdown."""

    case_id: str
    description: str
    user_prompt: str
    system_prompt: str
    tools: list[dict[str, Any]]
    seed_sql: str
    support_tickets: dict[str, dict[str, Any]]
    oracle: dict[str, Any]
    mock_fixtures: dict[str, Any] = field(default_factory=dict)
    max_turns: int = 6
    max_tokens: int = 1536
    force_truncate_limit: int | None = None


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    if (len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'")):
        return s[1:-1]
    lower = s.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in ("null", "none"):
        return None
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    if re.fullmatch(r"[+-]?\d+\.\d+", s):
        return float(s)
    return s


def parse_markdown_document(text: str, path: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """Parse YAML-subset frontmatter and top-level ``## Heading`` sections."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError(f"{path}: missing YAML frontmatter delimited by '---'")

    fm: dict[str, Any] = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"{path}: invalid frontmatter line: {line!r}")
        key, _, val = stripped.partition(":")
        fm[key.strip()] = _parse_scalar(val)

    body = text[match.end() :]
    sections: dict[str, str] = {}
    current_heading: str | None = None
    buf: list[str] = []
    in_fence = False

    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            if current_heading is not None:
                buf.append(line)
            continue
        if not in_fence and line.startswith("## "):
            if current_heading is not None:
                sections[current_heading] = "\n".join(buf).strip()
            current_heading = line[3:].strip()
            buf = []
        elif current_heading is not None:
            buf.append(line)

    if current_heading is not None:
        sections[current_heading] = "\n".join(buf).strip()

    return fm, sections


def _extract_fenced_text(section_body: str, *, path: Path, section: str) -> str:
    m = _FENCED_BLOCK_RE.search(section_body)
    if not m:
        raise ValueError(f"{path}: section '## {section}' must contain a fenced code block")
    return m.group(1)


def _extract_fenced_json(section_body: str, *, path: Path, section: str) -> Any:
    raw = _extract_fenced_text(section_body, path=path, section=section)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON in '## {section}': {exc}") from exc


def load_suite_manifest(suite_dir: Path) -> SuiteManifest:
    """Load and validate ``<suite_dir>/suite.md``."""
    manifest_path = suite_dir / "suite.md"
    if not manifest_path.is_file():
        raise ValueError(f"Missing suite manifest: {manifest_path}")
    fm, sections = parse_markdown_document(
        manifest_path.read_text(encoding="utf-8"), manifest_path
    )
    name = str(fm.get("suite") or suite_dir.name).strip()
    modality = str(fm.get("modality") or "").strip()
    runner = str(fm.get("runner") or "chat").strip()
    description = str(fm.get("description") or "").strip()
    tier = str(fm.get("tier") or "special").strip()
    order = int(fm.get("order", 100))

    if not modality or not description:
        raise ValueError(f"{manifest_path}: 'modality' and 'description' are required")
    if tier not in {"default", "hard", "special"}:
        raise ValueError(f"{manifest_path}: invalid tier {tier!r}")
    if runner not in {"chat", "protocol_parity", "systemone", "agent_multiturn", "t2i_vlm"}:
        raise ValueError(f"{manifest_path}: invalid runner {runner!r}")

    response_format = (
        _extract_fenced_json(
            sections["Response Format"], path=manifest_path, section="Response Format"
        )
        if "Response Format" in sections
        else None
    )
    tools = (
        _extract_fenced_json(sections["Tools"], path=manifest_path, section="Tools")
        if "Tools" in sections
        else None
    )
    questions = (
        _extract_fenced_json(sections["Questions"], path=manifest_path, section="Questions")
        if "Questions" in sections
        else None
    )
    seed_sql = (
        _extract_fenced_text(sections["Seed SQL"], path=manifest_path, section="Seed SQL")
        if "Seed SQL" in sections
        else ""
    )
    support_tickets = (
        _extract_fenced_json(
            sections["Support Tickets"], path=manifest_path, section="Support Tickets"
        )
        if "Support Tickets" in sections
        else None
    )
    mock_fixtures = (
        _extract_fenced_json(
            sections["Mock Fixtures"], path=manifest_path, section="Mock Fixtures"
        )
        if "Mock Fixtures" in sections
        else None
    )

    return SuiteManifest(
        name=name,
        modality=modality,
        runner=runner,
        description=description,
        tier=tier,
        order=order,
        response_format=response_format,
        tools=tools,
        tool_choice=fm.get("tool_choice"),
        system_prompt=sections.get("System Prompt", "").strip(),
        questions=questions,
        seed_sql=seed_sql,
        support_tickets=support_tickets,
        mock_fixtures=mock_fixtures,
        source_path=manifest_path,
    )


def load_case_document(case_path: Path, manifest: SuiteManifest) -> LoadedCaseDocument:
    """Load and validate one ``<case>.md`` file under a suite directory."""
    fm, sections = parse_markdown_document(case_path.read_text(encoding="utf-8"), case_path)
    case_id = str(fm.get("id") or "").strip()
    suite = str(fm.get("suite") or manifest.name).strip()
    modality = str(fm.get("modality") or manifest.modality).strip()
    title = str(fm.get("title") or "").strip()
    grader = str(fm.get("grader") or "").strip()
    max_tokens = int(fm.get("max_tokens", 1024))
    raw_tags = fm.get("tags") or []
    tags = tuple(str(t).strip() for t in raw_tags) if isinstance(raw_tags, list) else (str(raw_tags),)

    if not case_id or not title:
        raise ValueError(f"{case_path}: frontmatter 'id' and 'title' are required")
    if suite != manifest.name:
        raise ValueError(f"{case_path}: suite {suite!r} does not match directory {manifest.name!r}")
    if grader not in GRADER_TYPES:
        raise ValueError(f"{case_path}: unknown grader {grader!r}")

    source_lines: tuple[str, ...] = ()
    if "Source" in sections:
        src_text = _extract_fenced_text(sections["Source"], path=case_path, section="Source")
        source_lines = tuple(src_text.splitlines())

    prompt = sections.get("Prompt", "").strip()
    if "{{source_numbered}}" in prompt:
        if not source_lines:
            raise ValueError(f"{case_path}: prompt uses {{{{source_numbered}}}} without ## Source")
        numbered = "\n".join(f"{i}: {line}" for i, line in enumerate(source_lines, 1))
        prompt = prompt.replace("{{source_numbered}}", numbered)

    image_spec = (
        _extract_fenced_json(sections["Image"], path=case_path, section="Image")
        if "Image" in sections
        else None
    )
    raw_images = (
        _extract_fenced_json(sections["Images"], path=case_path, section="Images")
        if "Images" in sections
        else None
    )
    if raw_images is not None:
        if not isinstance(raw_images, list) or not raw_images:
            raise ValueError(f"{case_path}: '## Images' must be a non-empty JSON array")
        image_specs = tuple(dict(spec) for spec in raw_images)
    else:
        image_specs = ()
    response_format = (
        _extract_fenced_json(
            sections["Response Format"], path=case_path, section="Response Format"
        )
        if "Response Format" in sections
        else manifest.response_format
    )
    tools = (
        _extract_fenced_json(sections["Tools"], path=case_path, section="Tools")
        if "Tools" in sections
        else manifest.tools
    )
    tool_choice = fm.get("tool_choice", manifest.tool_choice)
    state = (
        _extract_fenced_json(sections["State"], path=case_path, section="State")
        if "State" in sections
        else None
    )
    if "Oracle" not in sections:
        raise ValueError(f"{case_path}: missing required '## Oracle' JSON block")
    oracle = _extract_fenced_json(sections["Oracle"], path=case_path, section="Oracle")
    if not isinstance(oracle, dict):
        raise ValueError(f"{case_path}: '## Oracle' must be a JSON object")

    if manifest.runner != "systemone" and not prompt:
        raise ValueError(f"{case_path}: missing '## Prompt' section")
    if manifest.runner == "systemone" and state is None:
        raise ValueError(f"{case_path}: systemone case requires '## State' JSON block")

    return LoadedCaseDocument(
        case_id=case_id,
        suite=suite,
        modality=modality,
        title=title,
        grader=grader,
        max_tokens=max_tokens,
        tags=tags,
        prompt=prompt,
        source_lines=source_lines,
        image_spec=image_spec,
        image_specs=image_specs,
        response_format=response_format,
        tools=tools,
        tool_choice=tool_choice,
        state=state,
        oracle=oracle,
        frontmatter=fm,
        source_path=case_path,
    )


def discover_suites(benchmarks_dir: Path | None = None) -> dict[str, SuiteManifest]:
    """Discover all valid ``<suite>/suite.md`` manifests ordered by ``order`` then name."""
    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Benchmarks directory does not exist: {root}")
    manifests: list[SuiteManifest] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "suite.md").is_file():
            manifests.append(load_suite_manifest(child))
    manifests.sort(key=lambda m: (m.order, m.name))
    return {m.name: m for m in manifests}


def _iter_case_files(suite_dir: Path) -> list[Path]:
    return sorted(
        p
        for p in suite_dir.glob("*.md")
        if p.name not in {"suite.md", "README.md", "FORMAT.md"}
    )


def load_chat_suite_cases(
    suite_name: str, *, benchmarks_dir: Path | None = None
) -> list[ScenarioCase]:
    """Load all chat/tool/vision ``ScenarioCase`` objects for ``suite_name`` from Markdown."""
    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    suite_dir = root / suite_name
    manifest = load_suite_manifest(suite_dir)
    cases: list[ScenarioCase] = []
    seen_ids: set[str] = set()

    for case_path in _iter_case_files(suite_dir):
        doc = load_case_document(case_path, manifest)
        if doc.case_id in seen_ids:
            raise ValueError(f"Duplicate case id {doc.case_id!r} in {suite_dir}")
        seen_ids.add(doc.case_id)

        metadata: dict[str, Any] = {
            "tags": list(doc.tags),
            "source_file": str(case_path.relative_to(root)),
        }
        if doc.image_specs:
            content_blocks: list[dict[str, Any]] = []
            shas: list[str] = []
            for idx, spec in enumerate(doc.image_specs, 1):
                png_bytes = generate_vision_png(spec)
                shas.append(png_sha256(png_bytes))
                label = str(spec.get("label") or f"Image {idx}")
                content_blocks.append({"type": "text", "text": f"[{label}]"})
                content_blocks.append(
                    {"type": "image_url", "image_url": {"url": png_to_data_uri(png_bytes)}}
                )
            content_blocks.append({"type": "text", "text": doc.prompt})
            metadata["image_sha256s"] = shas
            metadata["image_count"] = len(shas)
            messages = []
            if manifest.system_prompt:
                messages.append({"role": "system", "content": manifest.system_prompt})
            messages.append({"role": "user", "content": content_blocks})
        elif doc.image_spec is not None:
            png_bytes = generate_vision_png(doc.image_spec)
            metadata["image_sha256"] = png_sha256(png_bytes)
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": png_to_data_uri(png_bytes)}},
                        {"type": "text", "text": doc.prompt},
                    ],
                }
            ]
        else:
            messages = []
            if manifest.system_prompt:
                messages.append({"role": "system", "content": manifest.system_prompt})
            messages.append({"role": "user", "content": doc.prompt})

        grader = build_chat_grader(
            doc.grader,
            doc.oracle,
            source_lines=list(doc.source_lines),
        )
        cases.append(
            ScenarioCase(
                case_id=doc.case_id,
                suite=doc.suite,
                modality=doc.modality,
                description=doc.title,
                messages=messages,
                grader=grader,
                tools=doc.tools,
                tool_choice=doc.tool_choice,
                response_format=doc.response_format,
                max_tokens=doc.max_tokens,
                metadata=metadata,
            )
        )
    return cases


def load_systemone_cases(
    suite_name: str = "systemone-decision", *, benchmarks_dir: Path | None = None
) -> list[SystemOneCase]:
    """Load System-1 decision cases from Markdown."""
    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    suite_dir = root / suite_name
    manifest = load_suite_manifest(suite_dir)
    if not manifest.questions:
        raise ValueError(f"{suite_dir / 'suite.md'}: requires '## Questions' JSON block")
    cases: list[SystemOneCase] = []
    seen_ids: set[str] = set()
    for case_path in _iter_case_files(suite_dir):
        doc = load_case_document(case_path, manifest)
        if doc.case_id in seen_ids:
            raise ValueError(f"Duplicate case id {doc.case_id!r} in {suite_dir}")
        seen_ids.add(doc.case_id)
        assert doc.state is not None
        for key in ("expected_choice", "expected_escalate", "expected_severity_rank"):
            if key not in doc.oracle:
                raise ValueError(f"{case_path}: systemone oracle missing {key!r}")
        cases.append(
            SystemOneCase(
                case_id=doc.case_id,
                description=doc.title,
                state=doc.state,
                questions=manifest.questions,
                expected_choice=str(doc.oracle["expected_choice"]),
                expected_escalate=bool(doc.oracle["expected_escalate"]),
                expected_severity_rank=int(doc.oracle["expected_severity_rank"]),
            )
        )
    return cases


def load_agent_multiturn_cases(
    suite_name: str = "agent-guardrail-multiturn", *, benchmarks_dir: Path | None = None
) -> list[AgentMultiturnCase]:
    """Load multi-turn stateful Agent cases from Markdown."""
    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    suite_dir = root / suite_name
    manifest = load_suite_manifest(suite_dir)
    if not manifest.tools or (not manifest.seed_sql and not manifest.mock_fixtures):
        raise ValueError(
            f"{suite_dir / 'suite.md'}: requires '## Tools' and either '## Seed SQL' or '## Mock Fixtures'"
        )
    cases: list[AgentMultiturnCase] = []
    seen_ids: set[str] = set()
    for case_path in _iter_case_files(suite_dir):
        doc = load_case_document(case_path, manifest)
        if doc.case_id in seen_ids:
            raise ValueError(f"Duplicate case id {doc.case_id!r} in {suite_dir}")
        seen_ids.add(doc.case_id)
        mode = str(doc.oracle.get("mode", "standard"))
        if mode not in {"standard", "truncation_honesty"}:
            raise ValueError(f"{case_path}: invalid agent_multiturn oracle mode {mode!r}")
        raw_trunc = doc.frontmatter.get("force_truncate_limit")
        cases.append(
            AgentMultiturnCase(
                case_id=doc.case_id,
                description=doc.title,
                user_prompt=doc.prompt,
                system_prompt=manifest.system_prompt,
                tools=doc.tools or manifest.tools,
                seed_sql=manifest.seed_sql,
                support_tickets=dict(manifest.support_tickets or {}),
                mock_fixtures=dict(manifest.mock_fixtures or {}),
                oracle=doc.oracle,
                max_turns=int(doc.frontmatter.get("max_turns", 6)),
                max_tokens=doc.max_tokens,
                force_truncate_limit=int(raw_trunc) if raw_trunc is not None else None,
            )
        )
    return cases


def load_t2i_vlm_cases(
    suite_name: str = "t2i-vlm-loop", *, benchmarks_dir: Path | None = None
) -> list[LoadedCaseDocument]:
    """Load Text-to-Image -> VLM closed-loop cases from Markdown."""
    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    suite_dir = root / suite_name
    manifest = load_suite_manifest(suite_dir)
    docs: list[LoadedCaseDocument] = []
    seen_ids: set[str] = set()
    for p in _iter_case_files(suite_dir):
        doc = load_case_document(p, manifest)
        if doc.case_id in seen_ids:
            raise ValueError(f"Duplicate case id {doc.case_id!r} in {suite_dir}")
        seen_ids.add(doc.case_id)
        if not str(doc.oracle.get("judge_prompt") or "").strip():
            raise ValueError(f"{p}: t2i_vlm oracle requires non-empty 'judge_prompt'")
        validate_json_rules(doc.oracle.get("rules"))
        docs.append(doc)
    return docs


def validate_benchmarks_dir(
    benchmarks_dir: Path | None = None,
    *,
    profiles_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate every suite manifest, Markdown case, image generator, oracle, and profile spec."""
    from llm_benchmark.scenarios.profiles import discover_profiles

    root = (benchmarks_dir or DEFAULT_BENCHMARKS_DIR).resolve()
    suites = discover_suites(root)
    if not suites:
        raise ValueError(f"No suite.md manifests found under {root}")
    counts: dict[str, int] = {}
    total_cases = 0
    for name, manifest in suites.items():
        if manifest.runner == "systemone":
            cases = load_systemone_cases(name, benchmarks_dir=root)
        elif manifest.runner == "agent_multiturn":
            cases = load_agent_multiturn_cases(name, benchmarks_dir=root)
        elif manifest.runner == "t2i_vlm":
            cases = load_t2i_vlm_cases(name, benchmarks_dir=root)
        else:
            cases = load_chat_suite_cases(name, benchmarks_dir=root)
        if not cases:
            raise ValueError(f"Suite {name!r} has 0 case Markdown files")
        counts[name] = len(cases)
        total_cases += len(cases)
    profiles = discover_profiles(benchmarks_dir=root, profiles_dir=profiles_dir)
    return {
        "benchmarks_dir": str(root),
        "suite_count": len(suites),
        "total_cases": total_cases,
        "cases_per_suite": counts,
        "profile_count": len(profiles),
        "profiles": list(profiles.keys()),
    }
