"""Render recorded observations only; no engine narratives or invented algebra."""

from __future__ import annotations

import argparse
from pathlib import Path

from .cli import AnalysisBundle


def render_report(bundle: AnalysisBundle) -> str:
    """A digest records supplied run data; it does not independently validate it."""
    lines = [
        "# Optimizer source observations",
        "",
        f"User-supplied engine label: {bundle.engine_label}",
        f"Recorded source root: {bundle.source_root}",
        f"Mode: {bundle.mode}",
        "Semantic verification: not performed",
        "This renderer reproduces supplied observations; it does not authenticate the run or source.",
        "",
        "## Limitations",
        *[f"- {limitation}" for limitation in bundle.limitations],
        "",
        "## Files recorded by the scanner",
    ]
    for observation in bundle.files:
        lines.extend(
            [
                f"- {observation.relative_path}",
                f"  - SHA-256 of scanned content: {observation.sha256}",
                f"  - Lexical class-name matches: {', '.join(observation.classes) or '(none)'}",
                f"  - Lexical method-name matches: {', '.join(observation.methods) or '(none)'}",
            ]
        )
    if bundle.scan_errors:
        lines.extend(["", "## Scan errors", *[f"- {error}" for error in bundle.scan_errors]])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", required=True, help="Versioned analysis.json from vela-optimizer-evidence"
    )
    parser.add_argument(
        "--output", required=True, help="New report file; existing files are not overwritten"
    )
    args = parser.parse_args(argv)
    try:
        bundle = AnalysisBundle.model_validate_json(Path(args.input).read_text(encoding="utf-8"))
        report = render_report(bundle)
        with Path(args.output).open("x", encoding="utf-8") as target:
            target.write(report)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Observation report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
