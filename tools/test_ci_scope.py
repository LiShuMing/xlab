"""Offline regression tests for tools/modules.toml, tools/ci_scope.py, and CI path triggers."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import ci_scope  # noqa: E402


def _extract_workflow_paths(workflow_file: Path, event: str) -> list[str]:
    """Parse `on.<event>.paths` entries from a GitHub Actions YAML using stdlib only."""
    lines = workflow_file.read_text(encoding="utf-8").splitlines()
    in_event = False
    in_paths = False
    paths: list[str] = []

    for line in lines:
        if re.match(rf"^  {re.escape(event)}:\s*$", line):
            in_event = True
            in_paths = False
            continue
        if in_event and re.match(r"^  [a-zA-Z0-9_-]+:", line):
            break
        if not in_event:
            continue

        inline = re.match(r"^    paths:\s*\[(.*)\]\s*$", line)
        if inline:
            for item in inline.group(1).split(","):
                cleaned = item.strip().strip("'\"")
                if cleaned:
                    paths.append(cleaned)
            break

        if re.match(r"^    paths:\s*$", line):
            in_paths = True
            continue
        if in_paths:
            match = re.match(r"^      -\s+['\"]?([^'\"]+)['\"]?\s*$", line)
            if match:
                paths.append(match.group(1).strip())
            elif line.strip() and not line.startswith("      "):
                break
    return paths


def _glob_matches(pattern: str, rel_path: str) -> bool:
    """Match a GitHub Actions path filter glob against a POSIX relative path."""
    escaped = re.escape(pattern)
    escaped = escaped.replace(r"\*\*/", "(?:.+/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
    return re.fullmatch(escaped, rel_path) is not None


class CiScopeTests(unittest.TestCase):
    def setUp(self):
        self.manifest = ci_scope.load_manifest()

    def test_manifest_tiers_and_ruff_targets_exist(self):
        for section in ("trees", "labs"):
            for name, entry in self.manifest[section].items():
                with self.subTest(section=section, module=name):
                    self.assertIn(entry["tier"], (1, 2, 3, 4))
                    for rel in entry.get("ruff_paths", ()):
                        self.assertTrue((ROOT / rel).exists(), f"missing ruff_path: {rel}")

        targets = ci_scope.ruff_targets(self.manifest)
        self.assertIn("tools", targets)
        self.assertIn("labs/libs", targets)
        self.assertIn("python/projects/strata-review", targets)

        fmt_targets = ci_scope.ruff_format_targets(self.manifest)
        self.assertTrue(set(fmt_targets).issubset(set(targets)))
        for core_dir in ("tools", "labs/libs", "labs/counting"):
            self.assertIn(core_dir, fmt_targets)

    def test_libs_and_contracts_trigger_tests_ruff_and_lab_viewer(self):
        for path in (
            "labs/libs/bench_report/envelope.py",
            "docs/contracts/bench-report-v1.schema.json",
        ):
            with self.subTest(path=path):
                out = ci_scope.compute_core_quality([path], False, self.manifest)
                py_matrix = json.loads(out["python_matrix"])
                self.assertEqual(out["python_any"], "true")
                self.assertIn("libs-contracts", py_matrix)
                self.assertEqual(out["lab_viewer_ts"], "true")
                if path.startswith("labs/libs/"):
                    self.assertIn("ruff-tools", py_matrix)

        cnt = ci_scope.compute_core_quality(["labs/counting/tools/report.py"], False, self.manifest)
        cnt_matrix = json.loads(cnt["python_matrix"])
        self.assertIn("libs-contracts", cnt_matrix)
        self.assertIn("ruff-tools", cnt_matrix)

    def test_query_optimizer_and_strata_review_trigger_python_jobs(self):
        qo = ci_scope.compute_core_quality(
            ["labs/query-optimizer/optimizer/expr.py"], False, self.manifest
        )
        self.assertIn("query-optimizer", json.loads(qo["python_matrix"]))
        self.assertIn("ruff-tools", json.loads(qo["python_matrix"]))

        sr = ci_scope.compute_core_quality(
            ["python/projects/strata-review/strata_review.py"], False, self.manifest
        )
        self.assertIn("strata-review", json.loads(sr["python_matrix"]))
        self.assertIn("ruff-tools", json.loads(sr["python_matrix"]))

        pi = ci_scope.compute_core_quality(["python/idioms/src/wal_kv.py"], False, self.manifest)
        self.assertIn("python-idioms", json.loads(pi["python_matrix"]))
        self.assertIn("ruff-tools", json.loads(pi["python_matrix"]))

    def test_language_trees_and_html_docs_trigger_core_quality_scopes(self):
        self.assertEqual(
            ci_scope.compute_core_quality(
                ["typescript/idioms/05_rosetta_walkv.ts"], False, self.manifest
            )["typescript_idioms"],
            "true",
        )
        self.assertEqual(
            ci_scope.compute_core_quality(
                ["java/idioms/src/idioms/WalKv.java"], False, self.manifest
            )["java_idioms"],
            "true",
        )
        self.assertEqual(
            ci_scope.compute_core_quality(["cc/algo/src/algo/algo_dsu.cc"], False, self.manifest)[
                "cc_algo"
            ],
            "true",
        )
        self.assertEqual(
            ci_scope.compute_core_quality(
                ["cc/ccbench/bench/bench_string.cpp"], False, self.manifest
            )["cc_ccbench"],
            "true",
        )
        self.assertEqual(
            ci_scope.compute_core_quality(["labs/ROADMAP.md"], False, self.manifest)[
                "lab_viewer_ts"
            ],
            "true",
        )
        vla = ci_scope.compute_core_quality(
            ["labs/vla-lab/tests/test_vla_offline.py"], False, self.manifest
        )
        self.assertIn("stdlib-labs", json.loads(vla["python_matrix"]))

    def test_manifest_or_script_change_forces_full_scope(self):
        out = ci_scope.compute_core_quality(["tools/modules.toml"], False, self.manifest)
        self.assertEqual(out["go"], "true")
        self.assertEqual(out["lab_viewer_ts"], "true")
        self.assertEqual(out["cpp_sanitizers"], "true")
        self.assertEqual(out["typescript_idioms"], "true")
        self.assertEqual(out["java_idioms"], "true")
        self.assertEqual(out["cc_algo"], "true")
        self.assertEqual(out["cc_ccbench"], "true")

        sys_out = ci_scope.compute_systems_quality(["tools/ci_scope.py"], False, self.manifest)
        for key in (
            "k8s_lab",
            "kernel_lens",
            "mac_lens",
            "runtime_pool_tsan",
            "cache_lab",
            "counting_lab",
            "tinykv_lab",
        ):
            self.assertEqual(sys_out[key], "true", f"expected {key}=true on ci_scope change")

    def test_systems_quality_path_scoping(self):
        out = ci_scope.compute_systems_quality(["labs/mac-lens/src/main.rs"], False, self.manifest)
        self.assertEqual(out["mac_lens"], "true")
        for key in (
            "kernel_lens",
            "k8s_lab",
            "runtime_pool_tsan",
            "cache_lab",
            "counting_lab",
            "tinykv_lab",
        ):
            self.assertEqual(out[key], "false")

        cache_out = ci_scope.compute_systems_quality(["labs/cache/bench.cc"], False, self.manifest)
        self.assertEqual(cache_out["cache_lab"], "true")
        self.assertEqual(cache_out["counting_lab"], "false")
        self.assertEqual(cache_out["tinykv_lab"], "false")

        counting_out = ci_scope.compute_systems_quality(
            ["labs/counting/impl/01_atomic.c"], False, self.manifest
        )
        self.assertEqual(counting_out["counting_lab"], "true")
        self.assertEqual(counting_out["cache_lab"], "false")
        self.assertEqual(counting_out["tinykv_lab"], "false")

        tinykv_out = ci_scope.compute_systems_quality(
            ["labs/tinykv/src/memtable/arena.cpp"], False, self.manifest
        )
        self.assertEqual(tinykv_out["tinykv_lab"], "true")
        self.assertEqual(tinykv_out["cache_lab"], "false")

    def test_workflow_push_and_pr_paths_stay_symmetric_and_cover_scopes(self):
        core_wf = ROOT / ".github/workflows/core-quality.yml"
        sys_wf = ROOT / ".github/workflows/systems-quality.yml"

        for wf in (core_wf, sys_wf):
            with self.subTest(workflow=wf.name):
                push_paths = _extract_workflow_paths(wf, "push")
                pr_paths = _extract_workflow_paths(wf, "pull_request")
                self.assertTrue(push_paths, f"no push.paths parsed from {wf.name}")
                self.assertEqual(
                    push_paths, pr_paths, f"push/pull_request paths diverged in {wf.name}"
                )

        core_paths = _extract_workflow_paths(core_wf, "push")
        for target in ci_scope.ruff_targets(self.manifest):
            sample = f"{target.rstrip('/')}/sample.py"
            with self.subTest(ruff_target=target):
                self.assertTrue(
                    any(_glob_matches(pat, sample) for pat in core_paths),
                    f"core-quality.yml paths do not trigger for Ruff target {sample!r}",
                )
                scoped = ci_scope.compute_core_quality([sample], False, self.manifest)
                self.assertIn("ruff-tools", json.loads(scoped["python_matrix"]))

        core_extra_samples = {
            "typescript_idioms": "typescript/idioms/05_rosetta_walkv.ts",
            "java_idioms": "java/idioms/src/idioms/WalKv.java",
            "cc_algo": "cc/algo/src/algo/algo_dsu.cc",
            "cc_ccbench": "cc/ccbench/bench/bench_string.cpp",
            "lab_viewer_ts": "labs/ROADMAP.md",
        }
        for output_key, sample in core_extra_samples.items():
            with self.subTest(core_job=output_key):
                self.assertTrue(
                    any(_glob_matches(pat, sample) for pat in core_paths),
                    f"core-quality.yml paths do not trigger for {sample!r}",
                )
                scoped = ci_scope.compute_core_quality([sample], False, self.manifest)
                self.assertEqual(scoped[output_key], "true")

        sys_paths = _extract_workflow_paths(sys_wf, "push")
        sys_samples = {
            "k8s_lab": "labs/k8s-lab/pkg/store/store.go",
            "kernel_lens": "labs/linux/kernel-lens/src/main.rs",
            "mac_lens": "labs/mac-lens/src/main.rs",
            "runtime_pool_tsan": "labs/runtime/pool/src/pool.cc",
            "cache_lab": "labs/cache/bench.cc",
            "counting_lab": "labs/counting/impl/01_atomic.c",
            "tinykv_lab": "labs/tinykv/src/memtable/arena.cpp",
        }
        for output_key, sample in sys_samples.items():
            with self.subTest(systems_job=output_key):
                self.assertTrue(
                    any(_glob_matches(pat, sample) for pat in sys_paths),
                    f"systems-quality.yml paths do not trigger for {sample!r}",
                )
                scoped = ci_scope.compute_systems_quality([sample], False, self.manifest)
                self.assertEqual(scoped[output_key], "true")


if __name__ == "__main__":
    unittest.main()
