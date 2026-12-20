"""Check maintained navigation links and index consistency without network access."""

import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def tracked_top_level_dirs(prefix: str) -> list[str]:
    """Return sorted tracked non-hidden top-level directories under `prefix/`."""
    out = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", f"{prefix}/"],
    ).decode()
    dirs = {
        parts[1]
        for rel in out.split("\0")
        if rel and len(parts := Path(rel).parts) >= 3 and not parts[1].startswith(".")
    }
    return sorted(dirs)


GUIDES = [
    "README.md",
    "ROADMAP.md",
    "PROJECTS.md",
    "AGENTS.md",
    "labs/README.md",
    "cc/README.md",
    "cc/AGENTS.md",
    "cc/algo/README.md",
    "cc/ccbench/README.md",
    "cc/cclab/README.md",
    "cc/cclab/docs/api/README.md",
    "cc/cclab/docs/architecture/README.md",
    "go/golab/README.md",
    "typescript/README.md",
    "java/README.md",
    "java/idioms/README.md",
    "rust/README.md",
    "rust/rlab/README.md",
    "rust/rlab/lib/idioms/README.md",
    "python/README.md",
    "python/idioms/README.md",
    "python/pylab/README.md",
    "python/projects/py-toydb/README.md",
    "python/projects/strata-review/README.md",
    "shell/README.md",
    "docs/README.md",
    "ocaml/README.md",
    "ocaml/TUTORIAL.md",
    "lean4/README.md",
    "lean4/TUTORIAL.md",
    "labs/ivm/rust/README.md",
    "labs/ivm/rust/TUTORIAL.md",
    "labs/ivm/rust/AGENTS.md",
    # Every tracked top-level lab README is a maintained navigation entry.
    *[f"labs/{topic}/README.md" for topic in tracked_top_level_dirs("labs")],
    # Every tracked top-level docs directory is a maintained guide: adding one
    # without a README, or breaking a link inside one, fails here.
    *[f"docs/{section}/README.md" for section in tracked_top_level_dirs("docs")],
    *sorted(str(path.relative_to(ROOT)) for path in (ROOT / "docs/notes").glob("*.md")),
    *sorted(str(path.relative_to(ROOT)) for path in (ROOT / "docs/design").glob("*.md")),
]


class NavigationTests(unittest.TestCase):
    def test_guides_exist(self):
        for name in GUIDES:
            with self.subTest(document=name):
                self.assertTrue((ROOT / name).is_file(), f"listed guide is missing: {name}")

    def test_every_docs_section_has_readme_and_is_indexed(self):
        sections = tracked_top_level_dirs("docs")
        self.assertTrue(sections)
        docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
        for section in sections:
            with self.subTest(section=section):
                self.assertTrue(
                    (ROOT / "docs" / section / "README.md").is_file(),
                    f"docs/{section}/ is missing README.md",
                )
                self.assertIn(
                    f"({section}/)",
                    docs_index,
                    f"docs/{section}/ is not linked from docs/README.md",
                )

    def test_labs_readme_covers_tracked_labs_without_duplicates(self):
        tracked_labs = tracked_top_level_dirs("labs")
        self.assertTrue(tracked_labs)
        listed: list[str] = []
        for line in (ROOT / "labs/README.md").read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or line.startswith("| ---"):
                continue
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cols:
                continue
            match = re.match(r"^`([a-z0-9-]+)/`$", cols[0])
            if match:
                listed.append(match.group(1))

        duplicates = sorted({item for item in listed if listed.count(item) > 1})
        self.assertEqual(duplicates, [], f"duplicate rows in labs/README.md: {duplicates}")
        self.assertEqual(
            sorted(set(listed)),
            tracked_labs,
            f"labs/README.md mismatch: missing={sorted(set(tracked_labs) - set(listed))}, "
            f"extra={sorted(set(listed) - set(tracked_labs))}",
        )

    def test_projects_index_covers_tracked_labs_without_duplicates(self):
        tracked_labs = tracked_top_level_dirs("labs")
        section = ""
        rows_by_section: dict[str, list[str]] = defaultdict(list)
        directory_targets: list[str] = []
        listed_labs: list[str] = []

        for line in (ROOT / "PROJECTS.md").read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                section = line[3:].strip()
                continue
            if not line.startswith("|") or line.startswith("| ---"):
                continue
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cols or cols[0] in (
                "需求或关键词",
                "项目目录",
                "路径",
                "当前目录",
                "目录或文件",
            ):
                continue
            rows_by_section[section].append(cols[0])

            if section != "按任务路由":
                link_match = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", cols[0])
                if link_match:
                    directory_targets.append(link_match.group(2))

            if section == "主题实验室（labs/）":
                lab_match = re.match(r"^\[labs/([a-z0-9-]+)/\]\(labs/\1/\)$", cols[0])
                if lab_match:
                    listed_labs.append(lab_match.group(1))

        for sec, items in rows_by_section.items():
            dups = sorted({item for item in items if items.count(item) > 1})
            self.assertEqual(dups, [], f"duplicate rows in PROJECTS.md section '{sec}': {dups}")

        dup_targets = sorted({t for t in directory_targets if directory_targets.count(t) > 1})
        self.assertEqual(
            dup_targets,
            [],
            f"duplicate directory entries across PROJECTS.md tables: {dup_targets}",
        )
        self.assertEqual(
            sorted(set(listed_labs)),
            tracked_labs,
            f"PROJECTS.md labs table mismatch: missing={sorted(set(tracked_labs) - set(listed_labs))}, "
            f"extra={sorted(set(listed_labs) - set(tracked_labs))}",
        )

    def test_modules_manifest_covers_tracked_labs(self):
        tracked_labs = tracked_top_level_dirs("labs")
        manifest_path = ROOT / "tools/modules.toml"
        self.assertTrue(manifest_path.is_file(), "tools/modules.toml is missing")
        with manifest_path.open("rb") as fh:
            manifest = tomllib.load(fh)
        listed_labs = sorted(manifest.get("labs", {}).keys())
        self.assertEqual(
            listed_labs,
            tracked_labs,
            f"tools/modules.toml labs mismatch: missing={sorted(set(tracked_labs) - set(listed_labs))}, "
            f"extra={sorted(set(listed_labs) - set(tracked_labs))}",
        )
        for lab, entry in manifest.get("labs", {}).items():
            for dep in entry.get("allowed_deps", ()):
                with self.subTest(lab=lab, dep=dep):
                    self.assertIn(
                        dep, tracked_labs, f"unknown allowed_deps target {dep!r} for labs/{lab}"
                    )
                    self.assertNotEqual(
                        dep, lab, f"labs/{lab} must not list itself in allowed_deps"
                    )

    def test_populated_llm_lab_dirs_have_no_redundant_placeholder(self):
        for folder in ("configs", "src/llm_lab", "tests"):
            path = ROOT / "labs/llm/train" / folder
            self.assertFalse((path / ".gitkeep").exists())
            self.assertTrue(any(item.is_file() for item in path.iterdir()))

    def test_local_link_targets_exist(self):
        checked = 0
        for name in GUIDES:
            path = ROOT / name
            # Fenced templates and inline code spans are examples, not link assertions.
            source = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
            source = re.sub(r"`[^`\n]+`", "", source)
            for target in re.findall(r"\]\(([^)]+)\)", source):
                parsed = urlsplit(target.strip())
                if parsed.scheme or not parsed.path:
                    continue
                checked += 1
                with self.subTest(document=name, target=target):
                    self.assertTrue((path.parent / unquote(parsed.path)).exists())
        self.assertGreater(checked, 100)

    def test_published_lab_html_docs_match_markdown_sources(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        ver = subprocess.run([node, "-v"], capture_output=True, text=True, check=False, timeout=5)
        match = re.match(r"v(\d+)\.", ver.stdout.strip())
        if not match or int(match.group(1)) < 22:
            self.skipTest(f"node >= 22 required, found {ver.stdout.strip()}")

        cli_ts = ROOT / "labs/lab-viewer/src/cli.ts"
        docs = (
            (
                "labs/ROADMAP.md",
                "labs/ROADMAP.html",
                "xlab 实验室迭代路线图",
                "roadmap",
                "30 Labs · Handoff A–D",
            ),
            (
                "labs/CHANGELOG.md",
                "labs/CHANGELOG.html",
                "xlab 实验迭代变更记录",
                "changelog",
                "Wave 0–2",
            ),
        )
        with tempfile.TemporaryDirectory(prefix="xlab-doc-freshness-") as tmp:
            for src_rel, html_rel, title, tab, chip in docs:
                out_path = Path(tmp) / Path(html_rel).name
                subprocess.run(
                    [
                        node,
                        str(cli_ts),
                        "--doc",
                        str(ROOT / src_rel),
                        "--title",
                        title,
                        "--tab",
                        tab,
                        "--chip",
                        chip,
                        "--out",
                        str(out_path),
                    ],
                    cwd=ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                with self.subTest(doc=html_rel):
                    self.assertEqual(
                        (ROOT / html_rel).read_text(encoding="utf-8"),
                        out_path.read_text(encoding="utf-8"),
                        f"{html_rel} is stale; regenerate with `python3 tools/lab.py dashboard`",
                    )


if __name__ == "__main__":
    unittest.main()
