"""Offline guard verifying per-language version pins, formatter, and lint configs."""

from __future__ import annotations

import json
import subprocess
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LanguageStandardsTests(unittest.TestCase):
    def test_modules_manifest_declares_all_language_versions(self):
        manifest = tomllib.loads((ROOT / "tools/modules.toml").read_text(encoding="utf-8"))
        versions = manifest.get("versions", {})
        required_keys = (
            "python",
            "python_min",
            "ruff",
            "rust_edition",
            "rust_msrv_modern",
            "go",
            "node",
            "typescript",
            "cpp",
            "c",
            "java",
            "ocaml",
            "lean4",
        )
        for key in required_keys:
            with self.subTest(version_key=key):
                self.assertIn(key, versions, f"tools/modules.toml [versions] missing {key!r}")
                self.assertTrue(str(versions[key]).strip())

    def test_python_root_ruff_defines_lint_and_format_baseline(self):
        data = tomllib.loads((ROOT / "ruff.toml").read_text(encoding="utf-8"))
        self.assertEqual(data.get("target-version"), "py311")
        self.assertEqual(data.get("line-length"), 100)
        self.assertIn("format", data)
        self.assertEqual(data["format"].get("quote-style"), "double")
        self.assertEqual(data["format"].get("line-ending"), "lf")
        self.assertIn("lint", data)
        self.assertTrue(data["lint"].get("select"))

    def test_rust_format_and_all_crates_define_clippy_lints(self):
        fmt_data = tomllib.loads((ROOT / "rustfmt.toml").read_text(encoding="utf-8"))
        self.assertEqual(fmt_data.get("edition"), "2021")
        self.assertEqual(fmt_data.get("max_width"), 100)

        crate_manifests = (
            "rust/rlab/Cargo.toml",
            "labs/ivm/rust/Cargo.toml",
            "labs/linux/kernel-lens/Cargo.toml",
            "labs/mac-lens/Cargo.toml",
            "labs/slatedb-oss/Cargo.toml",
        )
        for rel in crate_manifests:
            with self.subTest(manifest=rel):
                data = tomllib.loads((ROOT / rel).read_text(encoding="utf-8"))
                clippy = (
                    data.get("workspace", {}).get("lints", {}).get("clippy")
                    or data.get("lints", {}).get("clippy")
                    or {}
                )
                self.assertEqual(
                    clippy.get("undocumented_unsafe_blocks"),
                    "warn",
                    f"{rel} must warn on clippy::undocumented_unsafe_blocks",
                )
                self.assertEqual(
                    clippy.get("dbg_macro"),
                    "warn",
                    f"{rel} must warn on clippy::dbg_macro",
                )

    def test_cpp_uses_single_root_clang_format_and_valid_clang_tidy(self):
        tracked = subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.clang-format", "**/.clang-format"]
        ).decode()
        clang_formats = sorted(p for p in tracked.split("\0") if p)
        self.assertEqual(
            clang_formats,
            [".clang-format"],
            f"expected single root .clang-format, found duplicates: {clang_formats}",
        )
        tidy = (ROOT / ".clang-tidy").read_text(encoding="utf-8")
        self.assertIn("Checks:", tidy)
        self.assertIn("bugprone-use-after-move", tidy)

    def test_ts_go_java_ocaml_lean_shell_configs_exist_and_parse(self):
        pkg = json.loads((ROOT / "labs/lab-viewer/package.json").read_text(encoding="utf-8"))
        self.assertIn("node", pkg.get("engines", {}))

        tsconfig = json.loads((ROOT / "labs/lab-viewer/tsconfig.json").read_text(encoding="utf-8"))
        self.assertTrue(tsconfig.get("compilerOptions", {}).get("strict"))

        ts_pkg = json.loads((ROOT / "typescript/package.json").read_text(encoding="utf-8"))
        self.assertIn("node", ts_pkg.get("engines", {}))
        ts_cfg = json.loads((ROOT / "typescript/tsconfig.json").read_text(encoding="utf-8"))
        self.assertTrue(ts_cfg.get("compilerOptions", {}).get("strict"))

        golangci = (ROOT / "labs/k8s-lab/.golangci.yml").read_text(encoding="utf-8")
        self.assertIn('version: "2"', golangci)
        self.assertIn("govet", golangci)

        golab_lint = (ROOT / "go/golab/.golangci.yml").read_text(encoding="utf-8")
        self.assertIn('version: "2"', golab_lint)
        self.assertIn("govet", golab_lint)

        # Validate Java Checkstyle XML is well-formed.
        tree = ET.parse(ROOT / "java/checkstyle.xml")
        self.assertEqual(tree.getroot().tag, "module")
        self.assertTrue((ROOT / "java/README.md").is_file())

        # Validate OCaml and Lean 4 configs.
        ocamlfmt = (ROOT / "ocaml/.ocamlformat").read_text(encoding="utf-8")
        self.assertIn("margin = 100", ocamlfmt)
        self.assertTrue((ROOT / "ocaml/.ocaml-version").is_file())
        self.assertTrue((ROOT / "lean4/lean-toolchain").is_file())
        lakefile = (ROOT / "lean4/lakefile.lean").read_text(encoding="utf-8")
        self.assertIn("-DwarningAsError=true", lakefile)

        # Validate ShellCheck and EditorConfig baselines.
        shellcheckrc = (ROOT / ".shellcheckrc").read_text(encoding="utf-8")
        self.assertIn("shell=bash", shellcheckrc)
        editorconfig = (ROOT / ".editorconfig").read_text(encoding="utf-8")
        self.assertIn("root = true", editorconfig)


if __name__ == "__main__":
    unittest.main()
