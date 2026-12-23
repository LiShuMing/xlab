#!/usr/bin/env python3
"""Offline auditor for Rattle `.verdict.axioms` files and `.rt` contract pitfalls."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

TAUTOLOGY_RE = re.compile(r"\b(requires|ensures)\s*\{\s*(true|True)\s*\}")
EXTERN_BLOCK_RE = re.compile(r'unsafe\s+extern\s+"C"\s*\{', re.MULTILINE)
NO_MANGLE_EXPORT_RE = re.compile(
    r'#\[unsafe\(no_mangle\)\]\s*pub\s+extern\s+"C"\s+fn\s+([A-Za-z_][A-Za-z0-9_]*)'
)


@dataclass(frozen=True)
class AxiomEntry:
    line_no: int
    category: str
    symbol: str
    raw: str


@dataclass(frozen=True)
class ContractFinding:
    line_no: int
    severity: str
    kind: str
    detail: str


@dataclass(frozen=True)
class AuditSummary:
    axioms: list[AxiomEntry]
    findings: list[ContractFinding]
    counts: dict[str, int]
    trust_boundary_clean: bool


def classify_axiom_line(line: str) -> tuple[str, str]:
    lowered = line.lower()
    if any(tok in lowered for tok in ('extern "c"', "ffi", "foreign", "libc", "puts", "malloc")):
        category = "foreign_ffi"
    elif any(tok in lowered for tok in ("x86", "linux", "syscall", "std.", "runtime", "alloc")):
        category = "runtime_tcb"
    else:
        category = "custom_axiom"

    ident_match = re.search(r"(?:fn|axiom|symbol)\s+([A-Za-z0-9_.:-]+)", line)
    symbol = ident_match.group(1) if ident_match else line.split()[0]
    return category, symbol


def parse_axioms_text(text: str) -> list[AxiomEntry]:
    entries: list[AxiomEntry] = []
    for idx, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        category, symbol = classify_axiom_line(stripped)
        entries.append(AxiomEntry(line_no=idx, category=category, symbol=symbol, raw=stripped))
    return entries


def scan_rattle_contracts(source: str) -> list[ContractFinding]:
    findings: list[ContractFinding] = []
    lines = source.splitlines()

    for idx, line in enumerate(lines, start=1):
        match = TAUTOLOGY_RE.search(line)
        if match:
            clause = match.group(1)
            findings.append(
                ContractFinding(
                    line_no=idx,
                    severity="warning",
                    kind="tautological_contract",
                    detail=(
                        f"`{clause} {{ true }}` imposes no behavioral constraint "
                        "(classic Spec Loophole)."
                    ),
                )
            )

    for match in EXTERN_BLOCK_RE.finditer(source):
        line_no = source.count("\n", 0, match.start()) + 1
        findings.append(
            ContractFinding(
                line_no=line_no,
                severity="info",
                kind="ffi_import_boundary",
                detail='`unsafe extern "C"` introduces unverified foreign axioms into the TCB.',
            )
        )

    for match in NO_MANGLE_EXPORT_RE.finditer(source):
        line_no = source.count("\n", 0, match.start()) + 1
        fn_name = match.group(1)
        findings.append(
            ContractFinding(
                line_no=line_no,
                severity="info",
                kind="ffi_export_boundary",
                detail=f"Exported C ABI symbol `{fn_name}`; callers outside Rattle are unchecked.",
            )
        )

    return findings


def audit_inputs(
    axioms_text: str | None = None,
    contract_source: str | None = None,
) -> AuditSummary:
    axioms = parse_axioms_text(axioms_text) if axioms_text is not None else []
    findings = scan_rattle_contracts(contract_source) if contract_source is not None else []

    counts: dict[str, int] = {
        "axioms_total": len(axioms),
        "foreign_ffi": sum(1 for a in axioms if a.category == "foreign_ffi"),
        "runtime_tcb": sum(1 for a in axioms if a.category == "runtime_tcb"),
        "custom_axiom": sum(1 for a in axioms if a.category == "custom_axiom"),
        "contract_warnings": sum(1 for f in findings if f.severity == "warning"),
        "contract_infos": sum(1 for f in findings if f.severity == "info"),
    }
    trust_boundary_clean = counts["foreign_ffi"] == 0 and counts["contract_warnings"] == 0
    return AuditSummary(
        axioms=axioms,
        findings=findings,
        counts=counts,
        trust_boundary_clean=trust_boundary_clean,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Rattle axioms and contract pitfalls.")
    parser.add_argument("--axioms", type=Path, help="Path to a `.verdict.axioms` file.")
    parser.add_argument("--source", type=Path, help="Path to a `.rt` Rattle source file.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Return exit code 1 when foreign FFI axioms or contract warnings are found.",
    )
    args = parser.parse_args(argv)

    if args.axioms is None and args.source is None:
        parser.error("Provide at least one of --axioms or --source.")

    axioms_text = args.axioms.read_text(encoding="utf-8") if args.axioms else None
    source_text = args.source.read_text(encoding="utf-8") if args.source else None
    summary = audit_inputs(axioms_text=axioms_text, contract_source=source_text)

    if args.json:
        print(json.dumps(asdict(summary), indent=2))
    else:
        print(
            f"axioms={summary.counts['axioms_total']} "
            f"(foreign_ffi={summary.counts['foreign_ffi']}, "
            f"runtime_tcb={summary.counts['runtime_tcb']}, "
            f"custom={summary.counts['custom_axiom']}), "
            f"warnings={summary.counts['contract_warnings']}, "
            f"clean={summary.trust_boundary_clean}"
        )
        for finding in summary.findings:
            print(f"  L{finding.line_no} [{finding.severity}] {finding.kind}: {finding.detail}")

    if args.fail_on_warning and not summary.trust_boundary_clean:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
