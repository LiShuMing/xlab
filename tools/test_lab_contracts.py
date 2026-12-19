"""Mechanical governance guards for `tools/modules.toml`, lab contracts, and internal layers.

Enforces:
1. Tier-specific lab contracts (`langs`, `network_policy`, `offline_test`, `doctor`).
2. Every tracked lab has a concise top-level `AGENTS.md` (<= 150 lines; root <= 180 lines).
3. Internal architectural layering and `forbidden_imports` for Python (AST) and Go labs.
4. No bare `except:` handlers in `tools/` or Tier 1 Python code.
5. `tools/lab.py` CLI and repo-local `.ai/skills/*/SKILL.md` integrity.
"""

from __future__ import annotations

import ast
import io
import re
import subprocess
import sys
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools/modules.toml"
sys.path.insert(0, str(ROOT / "tools"))

import lab as lab_cli  # noqa: E402

VALID_LANGS = frozenset(
    {
        "python",
        "rust",
        "go",
        "typescript",
        "javascript",
        "cpp",
        "c",
        "cuda",
        "shell",
        "asm",
        "java",
        "ocaml",
        "lean4",
    }
)
VALID_NETWORK_POLICIES = frozenset({"forbidden", "opt-in"})
ROOT_AGENTS_MAX_LINES = 180
LAB_AGENTS_MAX_LINES = 150


def _load_manifest() -> dict:
    with MANIFEST_PATH.open("rb") as fh:
        return tomllib.load(fh)


def _tracked_files(prefix: str) -> list[Path]:
    out = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", prefix],
    ).decode()
    return [ROOT / rel for rel in out.split("\0") if rel and (ROOT / rel).is_file()]


def _go_imports(source: str) -> list[str]:
    """Extract string import paths from a Go source file."""
    imports: list[str] = []
    for block in re.finditer(r"import\s*\((.*?)\)", source, flags=re.DOTALL):
        imports.extend(re.findall(r'"([^"]+)"', block.group(1)))
    for single in re.finditer(r'^\s*import\s+(?:[A-Za-z0-9_.]+\s+)?"([^"]+)"', source, flags=re.M):
        imports.append(single.group(1))
    return imports


def _python_top_imports(source: str, filename: str) -> list[tuple[int, str]]:
    """Return `(lineno, top_level_pkg)` pairs for all Python imports (including local imports)."""
    tree = ast.parse(source, filename=filename)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module.split(".")[0]))
    return found


class LabContractTests(unittest.TestCase):
    def setUp(self):
        self.manifest = _load_manifest()

    def test_root_agents_doc_budget(self):
        lines = (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(
            len(lines),
            ROOT_AGENTS_MAX_LINES,
            f"Root AGENTS.md has {len(lines)} lines (budget <= {ROOT_AGENTS_MAX_LINES}); "
            "move detailed workflows into docs/ or .ai/skills/",
        )

    def test_manifest_lab_contracts_and_agents_md_presence(self):
        labs = self.manifest.get("labs", {})
        self.assertTrue(labs)
        for name, entry in sorted(labs.items()):
            with self.subTest(lab=name):
                tier = entry.get("tier")
                self.assertIn(tier, (1, 2, 3, 4))

                langs = entry.get("langs", ())
                self.assertTrue(langs, f"labs/{name} must declare non-empty `langs`")
                for lang in langs:
                    self.assertIn(lang, VALID_LANGS, f"labs/{name}: unknown lang {lang!r}")

                net_policy = entry.get("network_policy")
                self.assertIn(
                    net_policy,
                    VALID_NETWORK_POLICIES,
                    f"labs/{name} must declare network_policy in {sorted(VALID_NETWORK_POLICIES)}",
                )

                if tier in (1, 2):
                    self.assertTrue(
                        str(entry.get("offline_test", "")).strip(),
                        f"Tier {tier} lab labs/{name} must declare `offline_test`",
                    )
                if tier == 3:
                    self.assertTrue(
                        str(entry.get("doctor", "")).strip(),
                        f"Tier 3 lab labs/{name} must declare `doctor`",
                    )

                agents_md = ROOT / "labs" / name / "AGENTS.md"
                self.assertTrue(
                    agents_md.is_file(),
                    f"labs/{name} is missing top-level AGENTS.md",
                )
                line_count = len(agents_md.read_text(encoding="utf-8").splitlines())
                self.assertLessEqual(
                    line_count,
                    LAB_AGENTS_MAX_LINES,
                    f"labs/{name}/AGENTS.md has {line_count} lines (budget <= {LAB_AGENTS_MAX_LINES}); "
                    "keep durable invariants here and move roadmaps/backlogs to ROADMAP.md",
                )

    def test_declared_internal_layers_and_forbidden_imports(self):
        for name, entry in sorted(self.manifest.get("labs", {}).items()):
            layers = entry.get("layers")
            if not layers:
                continue
            rank_of: dict[str, int] = {}
            for rank, group in enumerate(layers):
                for pkg in group:
                    self.assertNotIn(pkg, rank_of, f"labs/{name}: duplicate layer pkg {pkg!r}")
                    rank_of[pkg] = rank

            forbidden = {
                pkg: set(banned) for pkg, banned in entry.get("forbidden_imports", {}).items()
            }
            lab_dir = ROOT / "labs" / name
            layer_root = lab_dir / entry["layer_root"] if entry.get("layer_root") else lab_dir
            langs = set(entry.get("langs", ()))

            if "python" in langs:
                for py_file in sorted(layer_root.rglob("*.py")):
                    rel = py_file.relative_to(layer_root)
                    if len(rel.parts) < 2 or "tests" in rel.parts or "__pycache__" in rel.parts:
                        continue
                    src_pkg = rel.parts[0]
                    if src_pkg not in rank_of:
                        continue
                    for lineno, imp_pkg in _python_top_imports(
                        py_file.read_text(encoding="utf-8"), str(py_file)
                    ):
                        if imp_pkg == src_pkg or imp_pkg not in rank_of:
                            continue
                        with self.subTest(lab=name, file=str(rel), lineno=lineno, imp=imp_pkg):
                            self.assertNotIn(
                                imp_pkg,
                                forbidden.get(src_pkg, set()),
                                f"labs/{name}/{rel}:{lineno}: forbidden import `{src_pkg}` -> `{imp_pkg}`",
                            )
                            self.assertLess(
                                rank_of[imp_pkg],
                                rank_of[src_pkg],
                                f"labs/{name}/{rel}:{lineno}: layer violation `{src_pkg}` (rank {rank_of[src_pkg]}) "
                                f"must not import `{imp_pkg}` (rank {rank_of[imp_pkg]})",
                            )

            if "go" in langs:
                prefix = f"/{entry['layer_root']}/" if entry.get("layer_root") else "/"
                for go_file in sorted(layer_root.rglob("*.go")):
                    if go_file.name.endswith("_test.go"):
                        continue
                    rel = go_file.relative_to(layer_root)
                    if len(rel.parts) < 2:
                        continue
                    src_pkg = rel.parts[0]
                    if src_pkg not in rank_of:
                        continue
                    for imp in _go_imports(go_file.read_text(encoding="utf-8")):
                        if prefix not in imp:
                            continue
                        imp_pkg = imp.split(prefix, 1)[1].split("/", 1)[0]
                        if imp_pkg == src_pkg or imp_pkg not in rank_of:
                            continue
                        with self.subTest(lab=name, file=str(rel), imp=imp_pkg):
                            self.assertNotIn(
                                imp_pkg,
                                forbidden.get(src_pkg, set()),
                                f"labs/{name}/{rel}: forbidden import `{src_pkg}` -> `{imp_pkg}`",
                            )
                            self.assertLess(
                                rank_of[imp_pkg],
                                rank_of[src_pkg],
                                f"labs/{name}/{rel}: layer violation `{src_pkg}` (rank {rank_of[src_pkg]}) "
                                f"must not import `{imp_pkg}` (rank {rank_of[imp_pkg]})",
                            )

    def test_no_bare_except_in_tools_and_tier1_python(self):
        prefixes = ["tools/"]
        for entry in self.manifest.get("labs", {}).values():
            if entry.get("tier") == 1:
                prefixes.extend(entry.get("ruff_paths", ()))
        for prefix in prefixes:
            for path in _tracked_files(prefix):
                if path.suffix != ".py" or path.name.startswith("test_") or "tests" in path.parts:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.ExceptHandler) and node.type is None:
                        self.fail(
                            f"{path.relative_to(ROOT)}:{node.lineno}: bare `except:` is forbidden; "
                            "catch a concrete exception type"
                        )

    def test_lab_cli_list_info_and_dry_run(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["list", "--tier", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("k8s-lab", buf.getvalue())
        self.assertIn("libs", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["test", "query-optimizer", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("unittest", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["doctor", "ebpf", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("make -C labs/ebpf doctor", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["list", "--trees"])
        self.assertEqual(rc, 0)
        self.assertIn("typescript", buf.getvalue())
        self.assertIn("python-idioms", buf.getvalue())
        self.assertIn("cc-algo", buf.getvalue())
        self.assertIn("cc-ccbench", buf.getvalue())

        for target, expected in (
            ("typescript", "make -C typescript check"),
            ("go-golab", "make -C go/golab test"),
            ("python-idioms", "make -C python test-idioms"),
            ("cc-algo", "make -C cc/algo smoke"),
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = lab_cli.main(["test", target, "--dry-run"])
            self.assertEqual(rc, 0, target)
            self.assertIn(expected, buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["bench", "cache", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("labs/cache/tools/run.py --suite quick", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(["dashboard", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("--catalog", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab_cli.main(
                ["diff", "cache", "--baseline", "a.json", "--candidate", "b.json", "--dry-run"]
            )
        self.assertEqual(rc, 0)
        self.assertIn("--baseline a.json --candidate b.json", buf.getvalue())

        rc = lab_cli.main(["env", "--group", "submodules", "--json"])
        self.assertEqual(rc, 0)

    def test_repo_skills_have_valid_frontmatter(self):
        skills_root = ROOT / ".ai/skills"
        self.assertTrue(skills_root.is_dir(), ".ai/skills directory is missing")
        skill_files = sorted(skills_root.glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skill_files), 3)
        for skill_md in skill_files:
            with self.subTest(skill=skill_md.parent.name):
                text = skill_md.read_text(encoding="utf-8")
                match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.DOTALL)
                self.assertIsNotNone(match, f"{skill_md} missing YAML frontmatter")
                fm = match.group(1)
                self.assertRegex(fm, rf"(?m)^name:\s*{re.escape(skill_md.parent.name)}\s*$")
                self.assertRegex(fm, r"(?m)^description:\s*\S+")


if __name__ == "__main__":
    unittest.main()
