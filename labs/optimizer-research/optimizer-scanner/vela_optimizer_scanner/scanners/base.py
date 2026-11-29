"""Base class for file scanners."""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ScanResult:
    """Result of scanning a rule."""

    rule_name: str
    category: str
    source_file: Path
    source_snippet: str
    dsl_file: Path | None = None
    dsl_snippet: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseScanner(ABC):
    """Base class for language-specific file scanners."""

    def __init__(self, config: dict[str, Any], source_root: Path):
        """Initialize scanner with engine config and source root."""
        self.config = config
        self.source_root = source_root
        self.patterns = config.get("patterns", {})
        self.scanner_hints = config.get("scanner_hints", {})

    @abstractmethod
    def scan(self) -> list[ScanResult]:
        """Scan source files and return rule definitions."""
        pass

    def optimizer_root(self) -> Path:
        root = self.source_root.resolve()
        configured = Path(self.config.get("optimizer_root", "."))
        if configured.is_absolute() or ".." in configured.parts:
            raise ValueError("optimizer_root must be relative to explicit source_root")
        target = (root / configured).resolve()
        if not target.is_relative_to(root):
            raise ValueError("optimizer_root escapes source_root")
        if not target.is_dir():
            raise ValueError(f"Optimizer source directory does not exist: {target}")
        return target

    @staticmethod
    def _expand_braces(pattern: str) -> list[str]:
        match = re.search(r"\{([^{}]+)\}", pattern)
        if not match:
            return [pattern]
        return [
            expanded
            for alternative in match.group(1).split(",")
            for expanded in BaseScanner._expand_braces(
                pattern[: match.start()] + alternative + pattern[match.end() :]
            )
        ]

    def _find_files(self, glob_pattern: str) -> list[Path]:
        """Resolve relative glob without changing ** or literal directory semantics."""
        pattern = Path(glob_pattern)
        if not glob_pattern or pattern.is_absolute() or ".." in pattern.parts:
            raise ValueError("Source globs must be nonempty and relative without '..'")
        root = self.optimizer_root()
        files = set()
        for expanded in self._expand_braces(glob_pattern):
            for path in root.glob(expanded):
                if path.is_file():
                    if not path.resolve().is_relative_to(root):
                        raise ValueError(f"Source symlink escapes optimizer_root: {path}")
                    files.add(path)
        return sorted(files)

    def _iter_patterns(self, kind: str):
        """Visit every configured category, reporting explicitly disabled extractors."""
        for category, config in self.patterns.items():
            if config.get("disabled_reason"):
                import warnings

                warnings.warn(f"{category} skipped: {config['disabled_reason']}", stacklevel=2)
                continue
            if not config.get(kind):
                raise ValueError(f"{category} requires {kind}, or disabled_reason")
            yield category, config

    def _extract_with_brace_matching(
        self, content: str, start_pos: int, open_brace: str = "{", close_brace: str = "}"
    ) -> tuple[str, int]:
        """Extract content between matching braces."""
        depth = 0
        in_string = False
        string_char = None
        result = []
        i = start_pos

        while i < len(content):
            char = content[i]

            # Handle string literals
            if char in ('"', "'") and not in_string:
                in_string = True
                string_char = char
                result.append(char)
            elif char == string_char and in_string:
                # Check for escaped quotes
                if i > 0 and content[i - 1] != "\\":
                    in_string = False
                    string_char = None
                result.append(char)
            elif in_string:
                result.append(char)
            elif char == open_brace:
                depth += 1
                result.append(char)
            elif char == close_brace:
                depth -= 1
                result.append(char)
                if depth == 0:
                    return "".join(result), i + 1
            elif depth > 0:
                result.append(char)
            elif char == open_brace and depth == 0:
                # Start of block
                depth = 1
                result.append(char)

            i += 1

        return "".join(result), i

    def _extract_doxygen_comment(self, content: str, pos: int) -> str:
        """Extract Doxygen/Javadoc style comment before position."""
        # Look backwards for comment
        lines = content[:pos].split("\n")
        comment_lines = []

        for line in reversed(lines):
            stripped = line.strip()
            if stripped.startswith("/**") or stripped.startswith("/*"):
                comment_lines.insert(0, stripped)
                break
            elif stripped.startswith("*") or stripped.startswith("//"):
                comment_lines.insert(0, stripped)
            elif stripped == "" or stripped.startswith("#"):
                continue
            else:
                break

        return "\n".join(comment_lines)

    def _clean_snippet(self, snippet: str, max_tokens: int = 2000) -> str:
        """Clean and truncate snippet to fit token budget."""
        # Remove excessive whitespace
        lines = snippet.split("\n")
        cleaned = []
        for line in lines:
            stripped = line.rstrip()
            if stripped or cleaned:  # Keep empty lines only if we have content
                cleaned.append(stripped)

        # Remove leading/trailing blank lines
        while cleaned and not cleaned[0]:
            cleaned.pop(0)
        while cleaned and not cleaned[-1]:
            cleaned.pop()

        result = "\n".join(cleaned)

        # Rough token estimate: ~4 chars per token
        max_chars = max_tokens * 4
        if len(result) > max_chars:
            result = result[:max_chars] + "\n// ... truncated"

        return result
