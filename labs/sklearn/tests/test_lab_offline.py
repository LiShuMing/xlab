"""Offline stdlib unit tests for labs/sklearn runner & bench-report-v1.1 export."""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
LIBS_DIR = LAB_ROOT.parent / "libs"
for path in (LAB_ROOT, LIBS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from bench_report import diff_reports, validate_report  # noqa: E402

import lab as sklearn_lab  # noqa: E402


class SklearnLabOfflineTests(unittest.TestCase):
    def test_all_eight_experiments_exist_and_parse(self) -> None:
        self.assertEqual(len(sklearn_lab.EXPERIMENTS), 8)
        for spec in sklearn_lab.EXPERIMENTS:
            rel_path = Path(*spec.module.split(".")).with_suffix(".py")
            script = LAB_ROOT / rel_path
            self.assertTrue(script.is_file(), f"missing experiment script: {script}")
            ast.parse(script.read_text(encoding="utf-8"), filename=str(script))

    def test_multi_seed_aggregation_computes_mean_and_std(self) -> None:
        agg = sklearn_lab.aggregate_seed_metrics(
            [
                {"pr_auc": 0.80, "elapsed_ms": 100.0, "mode": "calibrated"},
                {"pr_auc": 0.84, "elapsed_ms": 120.0, "mode": "calibrated"},
                {"pr_auc": 0.82, "elapsed_ms": 110.0, "mode": "calibrated"},
            ]
        )
        self.assertAlmostEqual(agg["pr_auc"], 0.82, places=6)
        self.assertGreater(agg["pr_auc_std"], 0.0)
        self.assertAlmostEqual(agg["elapsed_ms"], 110.0, places=6)
        self.assertEqual(agg["mode"], "calibrated")

    def test_export_summary_to_bench_report_and_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "bench-report.json"
            records = [
                {
                    "exp_id": "04",
                    "slug": "trees_and_hgb",
                    "passed": True,
                    "elapsed_ms": 150.0,
                    "metrics": {"hgb_auc": 0.91, "hgb_auc_std": 0.01},
                }
            ]
            written = sklearn_lab.export_summary_to_bench_report(
                records, seeds=[42, 100], run_id="20261219T000001Z", out_path=out_path
            )
            rep = json.loads(written.read_text(encoding="utf-8"))
            validate_report(rep)
            self.assertEqual(rep["schema_version"], "1.1")
            self.assertEqual(rep["lab"], "sklearn")
            self.assertEqual(rep["summary"]["seed_count"], 2)

            cand = json.loads(written.read_text(encoding="utf-8"))
            cand["sections"][0]["rows"][0]["metrics"]["elapsed_ms"] = 350.0
            diff_res = diff_reports(rep, cand)
            self.assertEqual(diff_res.status, "REGRESS")


if __name__ == "__main__":
    unittest.main()
