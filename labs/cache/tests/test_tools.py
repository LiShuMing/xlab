"""Matrix, grouping, escaping, offline resources and report anchors."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
if str(LAB.parent / "libs") not in sys.path:
    sys.path.insert(0, str(LAB.parent / "libs"))
from bench_report import validate_report


def _load_tool_module(module_name: str, file_path: Path, aliases: dict | None = None):
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    saved = {k: sys.modules.get(k) for k in (aliases or {})}
    try:
        for k, v in (aliases or {}).items():
            sys.modules[k] = v
        spec.loader.exec_module(module)
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev
    return module


_cache_report = _load_tool_module("_cache_tools_report", LAB / "tools" / "report.py")
_cache_run = _load_tool_module(
    "_cache_tools_run", LAB / "tools" / "run.py", aliases={"report": _cache_report}
)
generate, render, summarize = _cache_report.generate, _cache_report.render, _cache_report.summarize
matrix = _cache_run.matrix


def _lab_viewer_command() -> list[str] | None:
    viewer_dir = LAB.parent / "lab-viewer"
    cli_ts = viewer_dir / "src" / "cli.ts"
    if not cli_ts.is_file():
        return None
    tsx = shutil.which("tsx")
    if tsx:
        return [tsx, str(cli_ts)]
    local_tsx = viewer_dir / "node_modules" / ".bin" / "tsx"
    if local_tsx.is_file():
        return [str(local_tsx), str(cli_ts)]
    node = shutil.which("node")
    if node:
        ver = subprocess.run([node, "-v"], capture_output=True, text=True, check=False, timeout=5)
        match = re.match(r"v(\d+)\.", ver.stdout.strip())
        if match and int(match.group(1)) >= 24:
            return [node, str(cli_ts)]
    return None


class Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.targets, self.assets = [], [], []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.targets.append(attrs["href"][1:])
        if tag in ("script", "link") and (attrs.get("src") or attrs.get("href")):
            self.assets.append(attrs)


def job(algorithm: str = "lru", hits: int = 50, ns: float = 20, capacity: int = 512) -> dict:
    latency = {"count": 100, "p50": 30, "p95": 60, "p99": 90, "maximum": 100, "histogram": [100]}
    events = {
        "admissions": 50,
        "evictions": 0,
        "rejections": 0,
        "promotions": 1,
        "demotions": 0,
        "sketch_resets": 0,
        "ghost_hits": 0,
    }
    return dict(
        algorithm=algorithm,
        workload="hot_shift",
        capacity=capacity,
        count=100,
        seed=42,
        window_percent=1,
        protected_percent=80,
        aging_factor=10,
        trace_hash="123",
        hit_digest="456",
        hits=hits,
        latency={"all": latency, "point": latency, "scan": latency},
        clock_floor=latency,
        phase_latency=[latency] * 4,
        windows=[
            dict(
                begin=0,
                end=100,
                points=100,
                point_hits=hits,
                scans=0,
                scan_hits=0,
                hits=hits,
                events=events,
                layout={"sketch_bytes": 0, "history": 0},
            )
        ],
        samples=[dict(ns_per_op=ns, cpu_ns_per_op=ns, operations=100, elapsed_ns=ns * 100)],
    )


class ToolTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node unavailable; DOM logic test skipped")
    def test_offline_controls(self):
        subprocess.run(["node", str(LAB / "tests/report_ui_test.cjs")], check=True, timeout=10)

    def test_matrix_and_controls(self):
        config = json.loads((LAB / "cases.json").read_text())["standard"]
        self.assertEqual(len(matrix(config)), 684)
        jobs = matrix(config)
        self.assertEqual(jobs, matrix(config))
        self.assertEqual(len(jobs), len({tuple(sorted(j.items())) for j in jobs}))
        for entry in jobs:
            baseline = dict(
                entry, algorithm="lru", window_percent=1, protected_percent=80, aging_factor=10
            )
            self.assertIn(baseline, jobs)

    def test_baseline_and_parameter_identity(self):
        baseline = job()
        candidate = job("wtinylfu", hits=75, ns=10)
        rows = summarize([baseline, candidate])
        row = next(r for r in rows if r["algorithm"] == "wtinylfu")
        self.assertEqual(row["hit_delta_pp"], 25)
        self.assertEqual(row["delta_pct"], -50)
        other = dict(candidate, window_percent=20)
        self.assertEqual(len(summarize([baseline, candidate, other])), 3)
        self.assertIsNone(summarize([job(capacity=128), candidate])[1]["baseline_ns"])

    def test_offline_report_and_escaping(self):
        hostile = job()
        hostile["workload"] = '<img src=x onerror="bad">'
        document, _ = render(
            {"status": "completed", "started_at": "<script>bad</script>"}, [hostile]
        )
        self.assertNotIn(hostile["workload"], document)
        self.assertNotIn("<script>bad</script>", document)
        self.assertIn("&lt;img", document)
        self.assertIn("不能解释为数据库查询", document)
        self.assertIn("不描述具体产品的策略变更", document)
        parser = Structure()
        parser.feed(document)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue(set(parser.targets) <= set(parser.ids))
        self.assertFalse(parser.assets)

    def test_bench_report_v1_end_to_end_with_lab_viewer(self):
        manifest = {
            "status": "completed",
            "suite": "quick",
            "matrix_seed": 20261108,
            "started_at": "2026-12-18T10:30:00+08:00",
            "git_head": "abc123def456",
            "host": {"system": "Linux", "release": "6.8.0", "machine": "x86_64"},
            "cpu": {"selected": 0, "model": "Test CPU"},
            "failed_jobs": 0,
            "limitations": ["synthetic unit-test fixture"],
        }
        jobs = [
            job("lru", hits=50, ns=20),
            job("wtinylfu", hits=75, ns=14),
            job("s3fifo", hits=78, ns=12),
            job("sieve", hits=74, ns=11),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            generate(out_dir, manifest, jobs)
            bench_json = out_dir / "bench-report.json"
            self.assertTrue(bench_json.is_file())
            payload = json.loads(bench_json.read_text(encoding="utf-8"))
            validate_report(payload)
            self.assertEqual(payload["schema_version"], "1.0")
            self.assertEqual(payload["lab"], "cache")
            self.assertEqual(payload["seed"], 20261108)
            self.assertEqual(len(payload["sections"]), 1)

            cmd = _lab_viewer_command()
            if cmd is not None:
                md_proc = subprocess.run(
                    [*cmd, "--input", str(bench_json), "--format", "markdown"],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=15,
                )
                self.assertIn("Cache Policy Benchmark (quick)", md_proc.stdout)
                self.assertIn("schema_version=1.0", md_proc.stdout)
                self.assertIn("wtinylfu w1% p80% a10C", md_proc.stdout)

                html_out = out_dir / "viewer.html"
                subprocess.run(
                    [*cmd, "--input", str(bench_json), "--format", "html", "--out", str(html_out)],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=15,
                )
                rendered = html_out.read_text(encoding="utf-8")
                self.assertIn("<svg ", rendered)
                self.assertIn("Cache Policy Benchmark (quick)", rendered)


if __name__ == "__main__":
    unittest.main()
