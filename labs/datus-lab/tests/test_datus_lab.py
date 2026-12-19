"""Offline unit tests for labs/datus-lab (Python stdlib only)."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from datus_lab import cli
from datus_lab.config_render import default_render_options, render_agent_config
from datus_lab.cygnus_export import GOVERNANCE_ALLOWLIST, export_governance_csv, sanitize_item
from datus_lab.e2e import parse_print_mode_jsonl, render_e2e_markdown
from datus_lab.env_loader import inspect_llm_env, load_llm_env
from datus_lab.mechanisms import render_markdown_report, run_mechanism_verification
from datus_lab.otlp_sink import OtlpLoopbackSink


class EnvLoaderTests(unittest.TestCase):
    def test_allowlist_drops_unrelated_secrets_and_prefers_process_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "# sample dotenv",
                        "export LLM_BASE_URL='https://api.example.invalid/v1'",
                        'LLM_API_KEY="synthetic-secret-key"',
                        "LLM_MODEL=demo-model",
                        "LLM_TIMEOUT=120",
                        "AWS_SECRET_ACCESS_KEY=must-never-leak",
                        "DB_PASSWORD=must-never-leak",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            loaded = load_llm_env(env_file, base_environ={"LLM_MODEL": "override-model"})
            self.assertEqual(loaded["LLM_BASE_URL"], "https://api.example.invalid/v1")
            self.assertEqual(loaded["LLM_API_KEY"], "synthetic-secret-key")
            self.assertEqual(loaded["LLM_MODEL"], "override-model")
            self.assertEqual(loaded["LLM_TIMEOUT"], "120")
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", loaded)
            self.assertNotIn("DB_PASSWORD", loaded)

            diag = inspect_llm_env(env_file, base_environ={})
            self.assertTrue(diag["env_file_exists"])
            self.assertTrue(diag["env_llm_ready"])
            self.assertEqual(diag["env_llm_endpoint_scope"], "remote")
            serialized = json.dumps(diag)
            self.assertNotIn("synthetic-secret-key", serialized)
            self.assertNotIn("api.example.invalid", serialized)
            self.assertNotIn("demo-model", serialized)

    def test_loopback_endpoint_classification_and_child_env_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "LLM_BASE_URL=http://127.0.0.1:8000/v1\n"
                "LLM_API_KEY=local-token\n"
                "LLM_MODEL=local-qwen\n"
                "LLM_TIMEOUT=90\n"
                "UNRELATED_TOKEN=drop-me\n",
                encoding="utf-8",
            )
            diag = inspect_llm_env(env_file, base_environ={})
            self.assertEqual(diag["env_llm_endpoint_scope"], "loopback")

            child_env, injected = cli.build_datus_child_env(
                env_file=env_file, base_environ={"PATH": "/usr/bin"}
            )
            self.assertEqual(injected, ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_TIMEOUT"])
            self.assertEqual(child_env["OPENAI_TIMEOUT"], "90")
            self.assertNotIn("UNRELATED_TOKEN", child_env)


class ConfigRenderTests(unittest.TestCase):
    def test_render_default_env_llm_uses_env_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            opts = default_render_options(datus_repo=root / "Datus-agent", local_dir=root / "local")
            self.assertEqual(opts.target_model, "env_llm")
            out_path = render_agent_config(opts)
            text = out_path.read_text(encoding="utf-8")
            self.assertIn("target: env_llm", text)
            self.assertIn("base_url: ${LLM_BASE_URL}", text)
            self.assertIn("api_key: ${LLM_API_KEY}", text)
            self.assertIn("model: ${LLM_MODEL}", text)
            self.assertIn("capture_content: false", text)

    def test_render_fts_and_local_model_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_repo = root / "Datus-agent"
            local_dir = root / "local"
            opts = default_render_options(
                kb_mode="fts",
                sandbox_mode="strict",
                otlp_enabled=True,
                otlp_endpoint="http://127.0.0.1:5318/v1/traces",
                local_model_url="http://127.0.0.1:8100/v1",
                local_model_name="qwen-local",
                datus_repo=fake_repo,
                local_dir=local_dir,
            )
            self.assertEqual(opts.target_model, "local_openai")

            out_path = render_agent_config(opts)
            text = out_path.read_text(encoding="utf-8")
            self.assertEqual(out_path, (local_dir / "conf" / "agent.yml").resolve())
            self.assertIn("target: local_openai", text)
            self.assertIn("mode: fts", text)
            self.assertIn("mode: strict", text)
            self.assertIn("endpoint: http://127.0.0.1:5318/v1/traces", text)
            self.assertIn("base_url: http://127.0.0.1:8100/v1", text)
            self.assertIn("model: qwen-local", text)
            self.assertIn("api_key: ${LOCAL_LLM_API_KEY}", text)
            self.assertTrue((local_dir / "datus_home").is_dir())
            self.assertTrue((local_dir / "workspace").is_dir())

    def test_rejects_invalid_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            opts = default_render_options(kb_mode="bm25", datus_repo=root, local_dir=root / "local")
            with self.assertRaises(ValueError):
                render_agent_config(opts)


class CygnusExportTests(unittest.TestCase):
    def test_sanitize_item_drops_private_prose_and_paths(self):
        raw = {
            "id": "book-alpha",
            "kind": "book",
            "topic": "db-kernel",
            "status": "needs-review",
            "source_review": "recorded",
            "technical_verification": "not-performed",
            "rights_review": "needs-review",
            "as_of": "2026-12-01",
            "last_source_check": None,
            "title": "PRIVATE TITLE SHOULD NOT EXPORT",
            "entry": "books/private/README.md",
            "tracking_note": "PRIVATE INTERNAL NOTE",
            "next_step": "PRIVATE NEXT STEP",
            "coverage": "300 private notes",
        }
        cleaned = sanitize_item(raw)
        self.assertEqual(tuple(cleaned.keys()), GOVERNANCE_ALLOWLIST)
        self.assertEqual(cleaned["last_source_check"], "")
        serialized = json.dumps(cleaned)
        self.assertNotIn("PRIVATE", serialized)
        self.assertNotIn("books/private", serialized)

    def test_export_from_catalog_enforces_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cygnus_repo = root / "cygnus"
            (cygnus_repo / "catalog").mkdir(parents=True)
            catalog = {
                "schema_version": 1,
                "items": [
                    {
                        "id": "item-1",
                        "kind": "research",
                        "topic": "agent-runtime",
                        "status": "in-progress",
                        "source_review": "recorded",
                        "technical_verification": "not-performed",
                        "rights_review": "recorded",
                        "as_of": "2026-12-12",
                        "last_source_check": "2026-12-12",
                        "tracking_note": "TOP_SECRET_PROSE",
                    },
                    {
                        "id": "item-2",
                        "kind": "notes",
                        "topic": "db-kernel",
                        "status": "finished",
                        "source_review": "recorded",
                        "technical_verification": "verified",
                        "rights_review": "recorded",
                        "as_of": "2026-12-10",
                        "last_source_check": "2026-12-10",
                        "next_step": "ANOTHER_PRIVATE_FIELD",
                    },
                ],
            }
            (cygnus_repo / "catalog" / "collections.json").write_text(
                json.dumps(catalog), encoding="utf-8"
            )

            res = export_governance_csv(
                local_dir=root / "local", cygnus_repo=cygnus_repo, synthetic=False
            )
            self.assertEqual(res.source_mode, "cygnus_catalog")
            self.assertEqual(res.row_count, 2)
            self.assertEqual(res.unverified_count, 1)
            self.assertTrue(res.csv_path.is_file())
            self.assertTrue(res.workspace_csv_path.is_file())

            csv_text = res.csv_path.read_text(encoding="utf-8")
            self.assertNotIn("TOP_SECRET_PROSE", csv_text)
            self.assertNotIn("ANOTHER_PRIVATE_FIELD", csv_text)
            with res.csv_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames or ()), GOVERNANCE_ALLOWLIST)
                rows = list(reader)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["id"], "item-1")

    def test_export_synthetic_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = export_governance_csv(local_dir=Path(tmp) / "local", synthetic=True)
            self.assertEqual(res.source_mode, "synthetic")
            self.assertGreaterEqual(res.row_count, 5)
            self.assertTrue(res.summary_path.is_file())


class MechanismAndCliTests(unittest.TestCase):
    def test_missing_datus_venv_fails_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                run_mechanism_verification(datus_repo=root / "missing", local_dir=root / "local")

    def test_markdown_report_contains_all_four_checks(self):
        payload = {
            "generated_at_utc": "2026-12-13T00:00:00Z",
            "datus_commit": "b3cfce5df",
            "all_passed": True,
            "checks": {
                "sql_guard": {
                    "passed": True,
                    "ceiling_rows": 50_000_000,
                    "safe_join_estimated_rows": 10_000,
                    "cartesian_join_estimated_rows": 100_000_000,
                },
                "data_compressor": {
                    "passed": True,
                    "large_result": {
                        "compression_type": "rows_and_columns",
                        "original_column_count": 22,
                        "removed_column_count": 14,
                        "compressed_chars": 900,
                    },
                },
                "bash_sandbox": {
                    "passed": True,
                    "mechanism": "seatbelt",
                    "outside_read_blocked": True,
                    "outside_write_blocked": True,
                    "secret_stripped": True,
                },
                "scoped_context": {
                    "passed": True,
                    "narrowed_tables": "orders,customers",
                    "escalation_blocked": True,
                },
            },
        }
        md = render_markdown_report(payload)
        self.assertIn("`PASS`", md)
        self.assertIn("sql_guard", md)
        self.assertIn("DataCompressor", md)
        self.assertIn("bash_sandbox", md)
        self.assertIn("ConfigurableScope", md)

    def test_cli_doctor_prompts_run_dry_run_and_synthetic_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_env = root / "test.env"
            fake_env.write_text(
                "LLM_BASE_URL=https://api.example.invalid/v1\n"
                "LLM_API_KEY=synthetic-token\n"
                "LLM_MODEL=demo-model\n",
                encoding="utf-8",
            )
            fake_datus_bin = root / "datus_repo" / ".venv" / "bin" / "datus"
            fake_datus_bin.parent.mkdir(parents=True)
            fake_datus_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_datus_bin.chmod(0o755)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(
                    [
                        "doctor",
                        "--datus-repo",
                        str(root / "no-datus"),
                        "--cygnus-repo",
                        str(root / "no-cygnus"),
                        "--local-dir",
                        str(root / "local"),
                        "--env-file",
                        str(fake_env),
                        "--otlp-endpoint",
                        "http://127.0.0.1:1/v1/traces",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            doctor = json.loads(buf.getvalue())
            self.assertFalse(doctor["datus_repo_exists"])
            self.assertTrue(doctor["env_llm_ready"])
            self.assertNotIn("synthetic-token", buf.getvalue())

            buf_run = io.StringIO()
            with redirect_stdout(buf_run):
                rc_run = cli.main(
                    [
                        "run-datus",
                        "--datus-repo",
                        str(root / "datus_repo"),
                        "--local-dir",
                        str(root / "local"),
                        "--env-file",
                        str(fake_env),
                        "--dry-run",
                        "--",
                        "--datasource",
                        "california_schools",
                    ]
                )
            self.assertEqual(rc_run, 0)
            dry = json.loads(buf_run.getvalue())
            self.assertEqual(dry["injected_llm_keys"], ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"])
            self.assertIn("--datasource", dry["argv"])
            self.assertNotIn("synthetic-token", buf_run.getvalue())

            buf_prompts = io.StringIO()
            with redirect_stdout(buf_prompts):
                rc_prompts = cli.main(["prompts", "--stage", "stage3_cygnus_governance"])
            self.assertEqual(rc_prompts, 0)
            self.assertIn("cygnus_catalog.csv", buf_prompts.getvalue())

            buf_export = io.StringIO()
            with redirect_stdout(buf_export):
                rc_export = cli.main(
                    ["prepare-cygnus", "--synthetic", "--local-dir", str(root / "local")]
                )
            self.assertEqual(rc_export, 0)
            self.assertTrue((root / "local" / "workspace" / "cygnus_catalog.csv").is_file())


class OtlpAndE2eHelpersTests(unittest.TestCase):
    def test_otlp_loopback_sink_captures_gzip_and_plain_batches(self):
        import gzip
        import urllib.request

        with OtlpLoopbackSink(expected_service="datus-agent-lab") as sink:
            plain_body = b'{"resource":"datus-agent-lab"}'
            req1 = urllib.request.Request(
                sink.endpoint,
                data=plain_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req1, timeout=5) as resp1:
                self.assertEqual(resp1.status, 200)

            uncompressed = b"proto-span-payload-" * 20
            gz_body = gzip.compress(uncompressed)
            req2 = urllib.request.Request(
                sink.endpoint,
                data=gz_body,
                headers={"Content-Type": "application/x-protobuf", "Content-Encoding": "gzip"},
                method="POST",
            )
            with urllib.request.urlopen(req2, timeout=5) as resp2:
                self.assertEqual(resp2.status, 200)

            summary = sink.summary()
        self.assertEqual(summary["requests"], 2)
        self.assertTrue(summary["service_marker_seen"])
        self.assertEqual(summary["total_decoded_bytes"], len(plain_body) + len(uncompressed))
        self.assertGreater(summary["total_decoded_bytes"], summary["total_raw_bytes"])

    def test_parse_print_mode_jsonl_and_e2e_markdown(self):
        sample = "\n".join(
            [
                "non-json warning line",
                json.dumps(
                    {
                        "content": [
                            {"type": "call-tool", "payload": {"toolName": "load_file_as_table"}}
                        ]
                    }
                ),
                json.dumps(
                    {
                        "content": [
                            {
                                "type": "usage",
                                "payload": {
                                    "requests": 2,
                                    "input_tokens": 1200,
                                    "output_tokens": 300,
                                    "total_tokens": 1500,
                                    "cached_tokens": 400,
                                },
                            }
                        ]
                    }
                ),
                json.dumps(
                    {
                        "content": [
                            {
                                "type": "text",
                                "payload": {"content": "Total rows: 37, unverified: 35"},
                            }
                        ]
                    }
                ),
            ]
        )
        parsed = parse_print_mode_jsonl(sample)
        self.assertEqual(parsed["payload_count"], 3)
        self.assertEqual(parsed["unique_tools"], ["load_file_as_table"])
        self.assertEqual(parsed["usage"]["total_tokens"], 1500)
        self.assertIn("37", parsed["final_text"])

        md = render_e2e_markdown(
            {
                "generated_at_utc": "2026-12-13T00:00:00Z",
                "datus_commit": "b3cfce5df",
                "all_passed": True,
                "cases": {
                    "mcp_stdio_handshake": {
                        "passed": True,
                        "elapsed_s": 1.2,
                        "server_name": "datus",
                        "tool_count": 12,
                    }
                },
            }
        )
        self.assertIn("datus-mcp", md)
        self.assertIn("`PASS`", md)

    def test_run_datus_places_config_after_datus_agent_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "datus_repo" / ".venv" / "bin" / "datus-agent"
            fake_bin.parent.mkdir(parents=True)
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            fake_env = root / "empty.env"
            fake_env.write_text("", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(
                    [
                        "run-datus",
                        "--datus-repo",
                        str(root / "datus_repo"),
                        "--local-dir",
                        str(root / "local"),
                        "--env-file",
                        str(fake_env),
                        "--binary",
                        "datus-agent",
                        "--dry-run",
                        "--",
                        "bootstrap-kb",
                        "--datasource",
                        "california_schools",
                    ]
                )
            self.assertEqual(rc, 0)
            dry = json.loads(buf.getvalue())
            self.assertEqual(dry["argv"][1], "bootstrap-kb")
            self.assertEqual(dry["argv"][2], "--config")

    def test_otlp_protobuf_wire_decoder_and_loopback_summary(self):
        import gzip
        import struct
        import urllib.request

        def _varint(v: int) -> bytes:
            out = bytearray()
            while True:
                b = v & 0x7F
                v >>= 7
                if v:
                    out.append(b | 0x80)
                else:
                    out.append(b)
                    return bytes(out)

        def _ld(field_num: int, payload: bytes) -> bytes:
            return _varint((field_num << 3) | 2) + _varint(len(payload)) + payload

        def _f64(field_num: int, val: int) -> bytes:
            return _varint((field_num << 3) | 1) + struct.pack("<Q", val)

        # Build a genuine OTLP ExportTraceServiceRequest protobuf payload.
        any_val = _ld(1, b"datus-agent-lab")
        kv = _ld(1, b"service.name") + _ld(2, any_val)
        resource = _ld(1, kv)
        span1 = (
            _ld(1, bytes.fromhex("00112233445566778899aabbccddeeff"))
            + _ld(2, bytes.fromhex("0102030405060708"))
            + _ld(5, b"sql.execute")
            + _f64(7, 1_000_000_000)
            + _f64(8, 1_012_500_000)  # 12.5 ms
        )
        span2 = (
            _ld(1, bytes.fromhex("00112233445566778899aabbccddeeff"))
            + _ld(2, bytes.fromhex("1112131415161718"))
            + _ld(5, b"llm.generate")
            + _f64(7, 1_000_000_000)
            + _f64(8, 1_050_000_000)  # 50.0 ms
        )
        scope_spans = _ld(2, span1) + _ld(2, span2)
        req_pb = _ld(1, _ld(1, resource) + _ld(2, scope_spans))

        with OtlpLoopbackSink(expected_service="datus-agent-lab") as sink:
            req = urllib.request.Request(
                sink.endpoint,
                data=gzip.compress(req_pb),
                headers={
                    "Content-Type": "application/x-protobuf",
                    "Content-Encoding": "gzip",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            summary = sink.summary()
            self.assertTrue(summary["service_marker_seen"])
            self.assertEqual(summary["decoded_span_count"], 2)
            self.assertEqual(summary["unique_traces"], 1)
            self.assertEqual(summary["service_names"], ["datus-agent-lab"])
            self.assertEqual(summary["span_names"], ["llm.generate", "sql.execute"])
            self.assertAlmostEqual(summary["span_duration_p50_ms"], 12.5)
            self.assertAlmostEqual(summary["span_duration_max_ms"], 50.0)

    def test_cli_diff_reports_regressions_and_deltas(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "base.json"
            cand = root / "cand.json"
            base.write_text(
                json.dumps(
                    {
                        "cases": {
                            "mcp_stdio": {"passed": True, "duration_ms": 100.0},
                            "otlp_trace": {"passed": True, "duration_ms": 50.0},
                        }
                    }
                ),
                encoding="utf-8",
            )
            cand.write_text(
                json.dumps(
                    {
                        "cases": {
                            "mcp_stdio": {"passed": True, "duration_ms": 80.0},
                            "otlp_trace": {"passed": False, "duration_ms": 60.0},
                        }
                    }
                ),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["diff", str(base), str(cand), "--json", "--fail-on-regression"])
            self.assertEqual(rc, 2)
            diff_doc = json.loads(buf.getvalue())
            self.assertEqual(diff_doc["status"], "REGRESS")
            self.assertEqual(diff_doc["regressions"], 1)


if __name__ == "__main__":
    unittest.main()
