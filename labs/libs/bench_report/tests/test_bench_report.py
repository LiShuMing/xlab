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
    build_report,
    collect_env_info,
    iso_now,
    load_report_ui_js,
    make_row,
    make_section,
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


if __name__ == "__main__":
    unittest.main()
