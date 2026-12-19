"""Unit tests for labs/libs/bench_report runtime and bench-report-v1 helpers."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LIBS_ROOT = Path(__file__).resolve().parents[2]
if str(LIBS_ROOT) not in sys.path:
    sys.path.insert(0, str(LIBS_ROOT))

from bench_report import (  # noqa: E402
    CST_TZ,
    REPORT_UI_JS_PATH,
    SCHEMA_VERSION,
    SCHEMA_VERSION_V1_1,
    append_ledger,
    build_report,
    collect_env_info,
    compute_host_fingerprint,
    diff_reports,
    discover_bench_reports,
    iso_now,
    load_ledger,
    load_report_ui_js,
    make_artifact,
    make_metric_spec,
    make_row,
    make_run_info,
    make_section,
    render_diff_markdown,
    run_checked_command,
    run_logged_command,
    run_text_command,
    seed_random,
    sha256_file,
    stamp_now,
    validate_report,
    write_json_atomic,
    write_report,
)


class RuntimeHelpersTests(unittest.TestCase):
    def test_sha256_file_matches_hashlib(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            sample = Path(tmpdir) / "payload.bin"
            data = b"xlab bench_report deterministic payload\n" * 100
            sample.write_bytes(data)
            self.assertEqual(sha256_file(sample), hashlib.sha256(data).hexdigest())

    def test_timestamps_and_timezone(self) -> None:
        ts = iso_now()
        self.assertTrue(ts.endswith("+08:00"))
        self.assertEqual(CST_TZ.utcoffset(None).total_seconds(), 8 * 3600)
        stamp = stamp_now()
        self.assertEqual(len(stamp), 22)

    def test_subprocess_wrappers_check_and_timeout(self) -> None:
        out = run_text_command([sys.executable, "-c", "print('hello-xlab')"], timeout=5.0)
        self.assertEqual(out, "hello-xlab")
        failed = run_text_command([sys.executable, "-c", "raise SystemExit(3)"], timeout=5.0)
        self.assertIsNone(failed)

        completed = run_checked_command([sys.executable, "-c", "print('ok')"], timeout=5.0)
        self.assertEqual(completed.stdout.strip(), "ok")
        with self.assertRaises(subprocess.CalledProcessError):
            run_checked_command([sys.executable, "-c", "raise SystemExit(2)"], timeout=5.0)
        with self.assertRaises(subprocess.TimeoutExpired):
            run_checked_command(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                timeout=0.1,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "run.log"
            run_logged_command(
                [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr)"],
                log_path,
                cwd=Path(tmpdir),
                timeout=5.0,
            )
            log_text = log_path.read_text(encoding="utf-8")
            self.assertIn("out", log_text)
            self.assertIn("err", log_text)

    def test_write_json_atomic_and_rejects_nan(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "state.json"
            write_json_atomic(target, {"ok": True, "count": 3})
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), {"ok": True, "count": 3}
            )
            self.assertTrue(target.read_text(encoding="utf-8").endswith("\n"))
            with self.assertRaises(ValueError):
                write_json_atomic(target, {"bad": float("nan")})
            # Original file remains intact after failed write.
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), {"ok": True, "count": 3}
            )

    def test_seed_random_is_deterministic_and_rejects_bool(self) -> None:
        seq_a = [seed_random(20261108).randrange(1000) for _ in range(5)]
        seq_b = [seed_random(20261108).randrange(1000) for _ in range(5)]
        self.assertEqual(seq_a, seq_b)
        with self.assertRaises(TypeError):
            seed_random(True)  # type: ignore[arg-type]

    def test_collect_env_info_and_report_ui_asset(self) -> None:
        env = collect_env_info(cwd=LIBS_ROOT)
        self.assertTrue(env["os"])
        self.assertTrue(env["cpu"])
        self.assertTrue(env["git_sha"])
        self.assertTrue(REPORT_UI_JS_PATH.is_file())
        js = load_report_ui_js()
        self.assertIn("data-report-explorer", js)


class EnvelopeTests(unittest.TestCase):
    def _sample_report(self) -> dict[str, object]:
        return build_report(
            lab="cache",
            title="Cache Policy Benchmark",
            seed=20261108,
            env={"os": "Linux 6.8 (x86_64)", "cpu": "Test CPU", "git_sha": "abc123def456"},
            summary={"suite": "quick", "groups": 2, "failed_jobs": 0, "optional_none": None},
            sections=[
                make_section(
                    "Hit Rate & Latency",
                    [
                        make_row(
                            "hot_shift/lru",
                            {"hit_rate_pct": 62.5, "ns_per_op": 18.4, "delta": None},
                        ),
                        make_row("hot_shift/wtinylfu", {"hit_rate_pct": 74.0, "ns_per_op": 21.1}),
                    ],
                )
            ],
            suite="quick",
            notes=["deterministic synthetic fixture"],
        )

    def test_build_and_write_valid_report(self) -> None:
        report = self._sample_report()
        self.assertEqual(report["schema_version"], SCHEMA_VERSION)
        self.assertNotIn("optional_none", report["summary"])
        self.assertNotIn("delta", report["sections"][0]["rows"][0]["metrics"])
        with tempfile.TemporaryDirectory() as tmpdir:
            out = write_report(Path(tmpdir) / "bench-report.json", report)
            loaded = json.loads(out.read_text(encoding="utf-8"))
            validate_report(loaded)
            self.assertEqual(loaded["lab"], "cache")
            self.assertEqual(loaded["seed"], 20261108)

    def test_validate_rejects_invalid_payloads(self) -> None:
        base = self._sample_report()

        bad_version = dict(base, schema_version="2.0")
        with self.assertRaisesRegex(ValueError, "schema_version"):
            validate_report(bad_version)

        bad_seed = dict(base, seed=True)
        with self.assertRaisesRegex(ValueError, "seed"):
            validate_report(bad_seed)

        missing_env = dict(base, env={"os": "Linux", "cpu": "x86"})
        with self.assertRaisesRegex(ValueError, r"env\.git_sha"):
            validate_report(missing_env)

        bad_metric = dict(
            base,
            sections=[
                {
                    "heading": "Bad",
                    "rows": [{"label": "x", "metrics": {"latency_ns": float("inf")}}],
                }
            ],
        )
        with self.assertRaisesRegex(ValueError, "finite"):
            validate_report(bad_metric)

        extra_key = dict(base, unexpected="boom")
        with self.assertRaisesRegex(ValueError, "unknown top-level keys"):
            validate_report(extra_key)

    def test_v1_1_provenance_metric_specs_artifacts_and_compare(self) -> None:
        env = collect_env_info(cwd=LIBS_ROOT)
        self.assertIn("host_fingerprint", env)
        self.assertEqual(env["host_fingerprint"], compute_host_fingerprint(env))

        baseline = build_report(
            schema_version=SCHEMA_VERSION_V1_1,
            lab="hashmap",
            title="Hashmap Bench",
            seed=42,
            env={**env, "git_sha": "aaa1111"},
            summary={"suite": "quick"},
            sections=[
                make_section(
                    "lookup / u64",
                    [
                        make_row("swiss", {"ns_per_op": 10.0, "mops_s": 100.0}),
                    ],
                )
            ],
            suite="quick",
            run=make_run_info(
                run_id="run-001",
                git_branch="main",
                git_dirty=False,
                command="make bench",
                tags=["baseline"],
                duration_s=1.25,
                status="ok",
            ),
            metric_specs={
                "ns_per_op": make_metric_spec(
                    direction="lower_is_better", unit="ns", warn_pct=5.0, fail_pct=15.0
                ),
                "mops_s": make_metric_spec(
                    direction="higher_is_better", unit="Mops/s", warn_pct=5.0, fail_pct=15.0
                ),
            },
            artifacts=[
                make_artifact(
                    kind="html",
                    path=".local/report.html",
                    sha256="0" * 64,
                    size_bytes=1024,
                )
            ],
        )
        validate_report(baseline)

        improved = dict(
            baseline,
            env={**env, "git_sha": "bbb2222"},
            sections=[
                make_section(
                    "lookup / u64",
                    [make_row("swiss", {"ns_per_op": 8.0, "mops_s": 125.0})],
                )
            ],
        )
        ok_diff = diff_reports(baseline, improved)
        self.assertEqual(ok_diff.status, "OK")
        self.assertFalse(ok_diff.host_mismatch)
        self.assertEqual(ok_diff.counts["improved"], 2)
        md = render_diff_markdown(ok_diff)
        self.assertIn("`OK`", md)

        regressed = dict(
            baseline,
            env={**env, "git_sha": "ccc3333"},
            sections=[
                make_section(
                    "lookup / u64",
                    [make_row("swiss", {"ns_per_op": 13.0, "mops_s": 75.0})],
                )
            ],
        )
        bad_diff = diff_reports(baseline, regressed)
        self.assertEqual(bad_diff.status, "REGRESS")
        self.assertEqual(bad_diff.counts["regressed"], 2)

        cross_host = dict(
            regressed,
            env={
                "os": "Darwin 24",
                "cpu": "Apple M4",
                "git_sha": "ddd4444",
                "host_fingerprint": "otherhost123",
            },
        )
        warn_diff = diff_reports(baseline, cross_host)
        self.assertTrue(warn_diff.host_mismatch)
        self.assertEqual(warn_diff.status, "WARN")

        with tempfile.TemporaryDirectory() as tmpdir:
            nested = Path(tmpdir) / "runs" / "r1" / "bench-report.json"
            write_report(nested, baseline)
            ledger = Path(tmpdir) / "ledger.jsonl"
            append_ledger(ledger, nested, baseline)
            entries = load_ledger(ledger)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["run_id"], "run-001")
            discovered = discover_bench_reports(Path(tmpdir))
            self.assertEqual(discovered, [nested])

    def test_sanitize_os_release_strips_vendor_suffix(self) -> None:
        from bench_report import sanitize_os_release

        self.assertEqual(sanitize_os_release("4.19.91-011.vendor.el7.x86_64"), "4.19.91")
        self.assertEqual(sanitize_os_release("6.8.0-45-generic"), "6.8.0")
        self.assertEqual(sanitize_os_release("24.3.0"), "24.3.0")
        env = collect_env_info(Path(__file__).resolve().parents[1])
        self.assertNotIn("ali", env["os"].lower())


if __name__ == "__main__":
    unittest.main()
