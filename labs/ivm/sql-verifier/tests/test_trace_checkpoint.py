"""Persistent operator trace checkpoint codec, resume, fault, and rejection tests."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from vela_dbsp.cli import verify
from vela_dbsp.verify.checkpoint import (
    HEADER_FIELDS,
    TRACE_FORMAT,
    decode_bag,
    decode_scalar,
    encode_bag,
    encode_scalar,
)
from vela_dbsp.verify.commit import read_commit, result_bag
from vela_dbsp.verify.iceberg_source import IcebergSource


class TraceCodecTests(unittest.TestCase):
    def test_scalar_and_bag_round_trip_preserves_types_weights_and_order(self):
        scalars = [
            None,
            True,
            False,
            0,
            1,
            -42,
            2**120,
            1.25,
            -0.0,
            "plain",
            "2024-05-01",
            "10.50",
            Decimal("99999999999999999999999999999999999.99"),
            Decimal("-0.00"),
            date(2024, 5, 1),
            datetime(2024, 5, 1, 12, 34, 56),
        ]
        for value in scalars:
            with self.subTest(value=value):
                encoded = json.loads(json.dumps(encode_scalar(value), allow_nan=False))
                decoded = decode_scalar(encoded)
                self.assertIs(type(decoded), type(value))
                self.assertEqual(decoded, value)
                if isinstance(value, Decimal):
                    self.assertEqual(decoded.as_tuple(), value.as_tuple())

        ordered_bag = {
            (Decimal("10.50"), date(2024, 5, 1), "z", True): 3,
            (None, None, "2024-05-01", 1): -2,
            (Decimal("0.00"), date(2023, 1, 1), "a", False): 1,
        }
        raw = json.loads(json.dumps(encode_bag(ordered_bag), allow_nan=False))
        restored = decode_bag(raw, allow_negative=True)
        self.assertEqual(restored, ordered_bag)
        self.assertEqual(list(restored.keys()), list(ordered_bag.keys()))
        with self.assertRaisesRegex(ValueError, "negative weight"):
            decode_bag(raw, allow_negative=False)

    def test_codec_rejects_nonfinite_and_malformed_tags(self):
        for bad in (float("nan"), float("inf"), Decimal("NaN"), Decimal("Infinity")):
            with self.assertRaises(ValueError):
                encode_scalar(bad)
        for bad_raw in (
            {"$unknown": "1"},
            {"$decimal": "NaN"},
            {"$decimal": "not-a-number"},
            {"$decimal": "1" * 101},
            {"$date": "bad-date"},
            {"$decimal": 123},
            {"a": "1", "b": "2"},
        ):
            with self.assertRaises(ValueError):
                decode_scalar(bad_raw)


class TraceCheckpointResumeTests(unittest.TestCase):
    def _write_case(self, root: Path, sql: str, data: dict, mode: str = "files") -> Path:
        payload = {**data, "sql": "query.sql", "read_mode": mode}
        (root / "query.sql").write_text(sql)
        case = root / "case.json"
        case.write_text(json.dumps(payload))
        return case

    def _rich_data(self) -> dict:
        return {
            "catalog": {
                "orders": ["id", "cust_id", "amount", "order_date"],
                "customers": ["id", "tier", "active"],
            },
            "types": {
                "orders": ["BIGINT", "BIGINT", "DECIMAL(38,2)", "DATE"],
                "customers": ["BIGINT", "VARCHAR", "BOOLEAN"],
            },
            "initial": {
                "orders": [
                    [1, 1, "10.50", "2024-01-01"],
                    [1, 1, "10.50", "2024-01-01"],
                    [2, 1, "25.00", "2024-02-01"],
                    [3, 2, None, "2024-03-01"],
                    [4, None, "5.00", None],
                ],
                "customers": [
                    [1, "gold", True],
                    [2, "silver", False],
                    [3, None, True],
                ],
            },
            "epochs": [
                {
                    "orders": [
                        {"row": [1, 1, "10.50", "2024-01-01"], "weight": -1},
                        {"row": [5, 2, "99.99", "2024-04-01"], "weight": 1},
                    ],
                    "customers": [
                        {"row": [2, "silver", False], "weight": -1},
                        {"row": [2, "silver", True], "weight": 1},
                    ],
                },
                {
                    "orders": [
                        {"row": [2, 1, "25.00", "2024-02-01"], "weight": -1},
                        {"row": [6, 3, "0.00", "2024-05-01"], "weight": 1},
                    ]
                },
                # Drain orders completely to test empty-input transition after resume.
                {
                    "orders": [
                        {"row": [1, 1, "10.50", "2024-01-01"], "weight": -1},
                        {"row": [3, 2, None, "2024-03-01"], "weight": -1},
                        {"row": [4, None, "5.00", None], "weight": -1},
                        {"row": [5, 2, "99.99", "2024-04-01"], "weight": -1},
                        {"row": [6, 3, "0.00", "2024-05-01"], "weight": -1},
                    ]
                },
                # Restore rows after empty epoch.
                {
                    "orders": [
                        {
                            "row": [7, 1, "99999999999999999999999999999999.99", "2024-06-01"],
                            "weight": 1,
                        },
                        {"row": [8, 2, "1.25", "2024-06-02"], "weight": 1},
                    ]
                },
            ],
        }

    def test_checkpoint_resume_matches_replay_and_skips_source_replay(self):
        queries = (
            # Indexed join + retractable_extrema (SUM/MIN/MAX/COUNT DISTINCT) + ORDER BY
            "SELECT c.tier, SUM(o.amount) AS total, MIN(o.amount) AS lo, MAX(o.order_date) AS dt, "
            "COUNT(DISTINCT o.id) AS n FROM orders o JOIN customers c ON o.cust_id = c.id "
            "WHERE c.active = TRUE GROUP BY c.tier ORDER BY total DESC NULLS LAST, c.tier ASC",
            # Outer join + Window + TopK tie ordering
            "SELECT o.id, c.tier, ROW_NUMBER() OVER (PARTITION BY c.tier ORDER BY o.id) AS rn "
            "FROM orders o LEFT JOIN customers c ON o.cust_id = c.id "
            "ORDER BY rn ASC, o.id ASC LIMIT 4",
        )
        for sql in queries:
            with self.subTest(sql=sql), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                case = self._write_case(root, sql, self._rich_data())
                clean_out = root / "clean"
                ckpt_out = root / "checkpoint"

                clean = verify(case, clean_out)

                # Stop ckpt_out after epoch 1 (committed epoch == 1), snapshot committed.json
                # so both checkpoint and replay resume modes run on the exact same warehouse.
                seen = 0

                def stop_after_two(phase):
                    nonlocal seen
                    if phase == "after_manifest":
                        seen += 1
                        if seen == 2:
                            raise RuntimeError("planned pause")

                with self.assertRaisesRegex(RuntimeError, "planned pause"):
                    verify(case, ckpt_out, fault=stop_after_two)
                self.assertEqual(read_commit(ckpt_out)["epoch"], 1)
                epoch1_manifest = (ckpt_out / "committed.json").read_bytes()

                # Prove checkpoint resume does not call IcebergSource.read for the committed vector.
                original_read = IcebergSource.read
                read_vectors = []

                def tracked_read(self_source, vector):
                    read_vectors.append(dict(vector))
                    return original_read(self_source, vector)

                committed_before = read_commit(ckpt_out)
                with patch.object(IcebergSource, "read", tracked_read):
                    resumed_ckpt = verify(case, ckpt_out, resume_mode="checkpoint")
                (ckpt_out / "committed.json").write_bytes(epoch1_manifest)
                resumed_replay = verify(case, ckpt_out, resume_mode="replay")

                self.assertTrue(resumed_ckpt["resumed_from_checkpoint"])
                self.assertEqual(resumed_ckpt["replayed_source_rows"], 0)
                self.assertGreater(resumed_ckpt["checkpoint_load_ms"], 0)
                self.assertGreater(resumed_ckpt["checkpoint_bytes"], 0)
                self.assertEqual(resumed_ckpt["executed_epochs"], 3)
                self.assertEqual(resumed_ckpt["commit_id"], resumed_replay["commit_id"])
                self.assertFalse(resumed_replay["resumed_from_checkpoint"])
                self.assertGreater(resumed_replay["replayed_source_rows"], 0)

                # Compare every resumed epoch's rows, signed deltas, and final committed bag.
                for idx in range(3):
                    e_ckpt = resumed_ckpt["epochs"][idx]
                    e_replay = resumed_replay["epochs"][idx]
                    e_clean = clean["epochs"][idx + 2]
                    for side in ("original", "optimized"):
                        self.assertEqual(e_ckpt[side]["rows"], e_replay[side]["rows"])
                        self.assertEqual(e_ckpt[side]["delta"], e_replay[side]["delta"])
                        self.assertEqual(e_ckpt[side]["rows"], e_clean[side]["rows"])
                        self.assertEqual(e_ckpt[side]["delta"], e_clean[side]["delta"])
                self.assertEqual(
                    result_bag(ckpt_out, read_commit(ckpt_out)),
                    result_bag(clean_out, read_commit(clean_out)),
                )

                # Zero-epoch idempotent resume must perform ZERO IcebergSource.read calls.
                read_vectors.clear()
                with patch.object(IcebergSource, "read", tracked_read):
                    idle = verify(case, ckpt_out, resume_mode="checkpoint")
                self.assertEqual(read_vectors, [])
                self.assertEqual(idle["executed_epochs"], 0)
                self.assertTrue(idle["resumed_from_checkpoint"])
                self.assertEqual(idle["replayed_source_rows"], 0)
                self.assertEqual(idle["commit_id"], resumed_ckpt["commit_id"])
                self.assertNotEqual(idle["checkpoint_sha256"], committed_before["trace_sha256"])

    def test_subprocess_exit_at_all_five_publication_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sql = (
                "SELECT c.tier, SUM(o.amount) AS total, MIN(o.amount) AS lo "
                "FROM orders o JOIN customers c ON o.cust_id = c.id GROUP BY c.tier"
            )
            case = self._write_case(root, sql, self._rich_data())
            for phase in (
                "after_compute",
                "after_result",
                "after_trace",
                "before_manifest",
                "after_manifest",
            ):
                with self.subTest(phase=phase):
                    output = root / phase
                    script = (
                        "import os; from vela_dbsp.cli import verify; "
                        f"verify({str(case)!r},{str(output)!r},"
                        f"fault=lambda p: os._exit(71) if p=={phase!r} else None)"
                    )
                    proc = subprocess.run(
                        [sys.executable, "-c", script], timeout=60, capture_output=True
                    )
                    self.assertEqual(proc.returncode, 71, proc.stderr.decode())
                    committed = read_commit(output)
                    self.assertEqual(committed is not None, phase == "after_manifest")
                    resumed = verify(case, output)
                    self.assertEqual(resumed["completed_epochs"], 5)
                    self.assertEqual(resumed["resumed_from_checkpoint"], phase == "after_manifest")
                    self.assertEqual(verify(case, output)["executed_epochs"], 0)

    def test_header_mismatch_tampering_and_missing_trace_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sql = "SELECT id, amount FROM orders WHERE amount IS NOT NULL"
            case = self._write_case(root, sql, self._rich_data())
            out = root / "out"
            verify(case, out)
            committed = read_commit(out)
            trace_path = out / committed["trace"]
            original_bytes = trace_path.read_bytes()
            original_payload = json.loads(original_bytes.decode("utf-8"))

            def rewrite_trace_and_manifest(payload):
                raw = json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n"
                trace_path.write_bytes(raw)
                manifest = dict(committed)
                manifest["trace_sha256"] = hashlib.sha256(raw).hexdigest()
                manifest["trace_bytes"] = len(raw)
                (out / "committed.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")

            # 1. Tampered trace without manifest update fails checksum validation.
            trace_path.write_bytes(b'{"corrupt": true}\n')
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify(case, out)
            trace_path.write_bytes(original_bytes)

            # 2. Every header field mismatch must fail and name the exact field.
            mutations = {
                "format": "vela-dbsp-trace-v999",
                "identity": "wrong-identity",
                "commit_id": "wrong-commit",
                "epoch": 999,
                "vector": {"orders": 0, "customers": 0},
                "sql_sha256": "wrong-sql",
                "plan": "wrong-plan",
                "versions": {"duckdb": "0.0.0"},
                "implementation": {"vela_dbsp.cli": "0" * 64},
            }
            self.assertEqual(set(mutations), set(HEADER_FIELDS))
            for field, bad_value in mutations.items():
                with self.subTest(field=field):
                    mutated = dict(original_payload)
                    mutated[field] = bad_value
                    rewrite_trace_and_manifest(mutated)
                    with self.assertRaisesRegex(ValueError, f"field: {field}"):
                        verify(case, out)

            # 3. Corrupted sink state vs committed Arrow result must fail explicitly.
            bad_state = json.loads(original_bytes.decode("utf-8"))
            bad_state["circuits"]["optimized"]["nodes"][-1]["state"] = []
            rewrite_trace_and_manifest(bad_state)
            with self.assertRaisesRegex(AssertionError, "differs from committed Arrow result"):
                verify(case, out)

            # 4. Topology mismatch (truncated node list) must fail explicitly.
            bad_topo = json.loads(original_bytes.decode("utf-8"))
            bad_topo["circuits"]["original"]["nodes"].pop()
            rewrite_trace_and_manifest(bad_topo)
            with self.assertRaisesRegex(ValueError, "topology"):
                verify(case, out)

            # 5. Missing trace entry in committed.json must reject (no silent replay fallback).
            manifest_no_trace = {
                k: v
                for k, v in committed.items()
                if k not in {"trace", "trace_sha256", "trace_bytes", "trace_format"}
            }
            (out / "committed.json").write_text(
                json.dumps(manifest_no_trace, sort_keys=True) + "\n"
            )
            with self.assertRaisesRegex(ValueError, "no operator trace checkpoint"):
                verify(case, out, resume_mode="checkpoint")
            self.assertEqual(TRACE_FORMAT, "vela-dbsp-trace-v1")
