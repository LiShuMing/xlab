"""Check experiment inputs and reporting contracts without external test packages."""

import csv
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


_hashmap_generate = _load_tool_module(
    "_hashmap_tools_generate_cases", LAB / "tools" / "generate_cases.py"
)
_hashmap_report = _load_tool_module("_hashmap_tools_report", LAB / "tools" / "report.py")
_hashmap_run = _load_tool_module(
    "_hashmap_tools_run", LAB / "tools" / "run.py", aliases={"report": _hashmap_report}
)
generate_cases = _hashmap_generate.generate
generate, render, summarize = (
    _hashmap_report.generate,
    _hashmap_report.render,
    _hashmap_report.summarize,
)
matrix = _hashmap_run.matrix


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
        if match and int(match.group(1)) >= 22:
            return [node, str(cli_ts)]
    return None


class Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.targets = []
        self.external_assets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.targets.append(attrs["href"][1:])
        if tag in ("script", "link") and (attrs.get("src") or attrs.get("href")):
            self.external_assets.append(attrs)


def sample(method="std", ns="10", seed="42"):
    return dict(
        mode="lookup",
        case_name="short64",
        key_type="string",
        n="64",
        method=method,
        hit="100",
        distribution="uniform",
        target_load="0.75",
        actual_load="0.5",
        seed=seed,
        sample="0",
        operations="1000",
        elapsed_ns=str(float(ns) * 1000),
        ns_per_op=ns,
        checksum="123",
        trace_hash="987",
        map_bytes="2048",
        key_payload_bytes="512",
        capacity="128",
        mean_probes="",
        mean_comparisons="",
        max_probes="",
        algorithm="test",
    )


class ToolTests(unittest.TestCase):
    def test_median_baseline_and_missing(self):
        rows = summarize([sample(ns="10"), sample(ns="20"), sample("linear", "5")])
        linear = next(row for row in rows if row["method"] == "linear")
        self.assertEqual(linear["baseline"], 15)
        self.assertEqual(linear["speedup"], 3)
        self.assertAlmostEqual(linear["delta_pct"], -200 / 3)
        self.assertIsNone(summarize([sample("perfect")])[0]["baseline"])

    def test_render_escapes_and_links(self):
        hostile = sample("perfect")
        hostile["algorithm"] = '<script>alert("bad")</script>'
        document, rows = render(
            {"started_at": "<script>bad</script>", "status": "completed"}, [hostile]
        )
        self.assertNotIn('<script>alert("bad")</script>', document)
        self.assertIn("&lt;script&gt;", document)
        self.assertIn("未测", document)
        parser = Structure()
        parser.feed(document)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue(set(parser.targets).issubset(parser.ids))
        self.assertEqual(parser.external_assets, [])
        self.assertEqual(len(rows), 1)

    def test_invalid_measurement(self):
        with self.assertRaises(ValueError):
            summarize([sample(ns="0")])
        for ns in ("nan", "inf", "-1"):
            with self.assertRaises(ValueError):
                summarize([sample(ns=ns)])

    def test_render_escapes_imported_key_count(self):
        hostile = sample()
        hostile["n"] = "<img src=x onerror=alert(1)>"
        document, _ = render({"status": "completed", "failed_jobs": hostile["n"]}, [hostile])
        self.assertNotIn(hostile["n"], document)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", document)

    def test_matrix_capabilities_and_baselines(self):
        config = json.loads((LAB / "cases/standard.json").read_text())
        jobs = matrix(config, True)
        self.assertEqual(jobs, matrix(config, True))
        identities = set()
        for job in jobs:
            identity = tuple(sorted(job.items()))
            self.assertNotIn(identity, identities)
            identities.add(identity)
            if job["method"] in ("perfect", "wide", "sorted"):
                self.assertEqual(job["mode"], "lookup")
            baseline = dict(job, method="std")
            self.assertIn(baseline, jobs)
        self.assertFalse(any(j["method"] in ("perfect", "wide") for j in matrix(config, False)))

    @unittest.skipUnless(
        shutil.which("node"), "Node unavailable; browser-independent UI test skipped"
    )
    def test_offline_ui(self):
        subprocess.run(["node", str(LAB / "tests/report_ui_test.cjs")], check=True, timeout=10)

    def test_deterministic_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            generate_cases(output)
            first = {p.name: p.read_bytes() for p in output.iterdir()}
            generate_cases(output)
            self.assertEqual(first, {p.name: p.read_bytes() for p in output.iterdir()})
            self.assertIn("short255_keys", first["cases.h"].decode())
            self.assertIn("short256_map", first["perfect_cases.cc"].decode())

    def test_bench_report_v1_end_to_end_with_lab_viewer(self):
        manifest = {
            "schema_version": 1,
            "suite": "quick",
            "family": "generic",
            "matrix_seed": 20261108,
            "status": "completed",
            "started_at": "2026-12-18T10:30:00+08:00",
            "git_head": "abc123def456",
            "host": {"system": "Linux", "release": "6.8.0", "machine": "x86_64"},
            "cpu": {"selected": 0, "model": "Test CPU"},
            "failed_jobs": 0,
            "jobs": [{"index": 0}, {"index": 1}],
            "limitations": ["synthetic unit-test fixture"],
        }
        rows = [sample("std", "15"), sample("linear", "5")]
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            (out_dir / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            with (out_dir / "samples.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            generate(out_dir)
            bench_json = out_dir / "bench-report.json"
            self.assertTrue(bench_json.is_file())
            payload = json.loads(bench_json.read_text(encoding="utf-8"))
            validate_report(payload)
            self.assertEqual(payload["schema_version"], "1.0")
            self.assertEqual(payload["lab"], "hashmap")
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
                self.assertIn("Hashmap Benchmark (quick)", md_proc.stdout)
                self.assertIn("schema_version=1.0", md_proc.stdout)
                self.assertIn("linear (n=64, hit=100%, uniform)", md_proc.stdout)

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
                self.assertIn("Hashmap Benchmark (quick)", rendered)


if __name__ == "__main__":
    unittest.main()
