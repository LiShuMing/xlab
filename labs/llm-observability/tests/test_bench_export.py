"""Stdlib-only offline tests for llm_observe.bench_export (P99, goodput, bench-report-v1.1)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = LAB_ROOT / "src"
LIBS_DIR = LAB_ROOT.parent / "libs"
for path in (SRC_DIR, LIBS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from bench_report import diff_reports, validate_report  # noqa: E402

from llm_observe.bench_export import (  # noqa: E402
    evaluate_goodput,
    export_conditions_to_bench_report,
    extended_distribution,
)


class BenchExportTests(unittest.TestCase):
    def test_extended_distribution_and_goodput(self) -> None:
        dist = extended_distribution([10.0, 20.0, 30.0, 40.0, 100.0])
        self.assertEqual(dist["n"], 5)
        self.assertEqual(dist["p50"], 30.0)
        self.assertEqual(dist["p95"], 100.0)
        self.assertEqual(dist["p99"], 100.0)
        self.assertEqual(dist["max"], 100.0)

        rows = [
            {"ttft_ms": 120.0, "tpot_ms": 20.0, "e2e_ms": 500.0},
            {"ttft_ms": 250.0, "tpot_ms": 22.0, "e2e_ms": 650.0},
            {"ttft_ms": 150.0, "tpot_ms": 45.0, "e2e_ms": 900.0},
        ]
        slo = evaluate_goodput(rows, ttft_slo_ms=200.0, tpot_slo_ms=30.0)
        self.assertEqual(slo["total_requests"], 3)
        self.assertEqual(slo["slo_met"], 1)
        self.assertAlmostEqual(slo["goodput_ratio"], 0.3333, places=4)

    def test_export_conditions_to_bench_report_and_regression_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "bench-report.json"
            conditions = {
                "bare": [
                    {"e2e_ms": 200.0, "ttft_ms": 40.0, "tpot_ms": 15.0, "e2e_tokens_s": 60.0},
                    {"e2e_ms": 220.0, "ttft_ms": 45.0, "tpot_ms": 16.0, "e2e_tokens_s": 58.0},
                ],
                "full_trace": [
                    {"e2e_ms": 240.0, "ttft_ms": 50.0, "tpot_ms": 18.0, "e2e_tokens_s": 52.0},
                    {"e2e_ms": 260.0, "ttft_ms": 55.0, "tpot_ms": 19.0, "e2e_tokens_s": 50.0},
                ],
            }
            written = export_conditions_to_bench_report(
                conditions,
                run_id="20261219-000001-deadbeef",
                ttft_slo_ms=100.0,
                tpot_slo_ms=25.0,
                out_path=out_path,
            )
            rep = json.loads(written.read_text(encoding="utf-8"))
            validate_report(rep)
            self.assertEqual(rep["schema_version"], "1.1")
            self.assertEqual(rep["lab"], "llm-observability")
            self.assertEqual(len(rep["sections"][0]["rows"]), 2)
            self.assertEqual(rep["sections"][0]["rows"][0]["metrics"]["e2e_p99_ms"], 220.0)

            cand = json.loads(written.read_text(encoding="utf-8"))
            cand["sections"][0]["rows"][0]["metrics"]["e2e_p99_ms"] = 450.0
            diff_res = diff_reports(rep, cand)
            self.assertEqual(diff_res.status, "REGRESS")


if __name__ == "__main__":
    unittest.main()
