"""Bridge parity & integration tests: infer-engine driving real reasoning-lab Qwen3 + LoRA."""

from __future__ import annotations

import os
import unittest

import torch
from infer_engine.device import resolve_device
from llm_system_bridge.grpo_rollout import PagedRolloutEngine
from reasoning_lab.generation import generate, generate_batch, response_log_probs
from reasoning_lab.model import ModelConfig, Qwen3


def _tiny_qwen3(device: torch.device, *, nonzero_lora: bool = True, seed: int = 123) -> Qwen3:
    torch.manual_seed(seed)
    cfg = ModelConfig(
        vocab_size=256,
        hidden_size=64,
        intermediate_size=192,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        head_dim=32,  # Intentionally num_heads * head_dim = 128 != hidden_size = 64 (real Qwen3!)
        tie_word_embeddings=True,
    )
    model = Qwen3(cfg, rank=4, alpha=8.0).to(device=device, dtype=torch.float32)
    with torch.no_grad():
        for name, p in model.named_parameters():
            if name.endswith(".B") and nonzero_lora:
                p.normal_(0.0, 0.05)
    return model.eval()


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.device = resolve_device(os.environ.get("LLM_SYSTEM_TEST_DEVICE", "auto"))

    def test_qwen3_paged_adapter_greedy_sampling_eos_and_grpo_logprob_parity(self) -> None:
        """Verify bit-level token + logprob parity with reasoning-lab Qwen3 (including non-zero LoRA)."""
        model = _tiny_qwen3(self.device, nonzero_lora=True, seed=7)
        prompt = [
            3,
            17,
            42,
            99,
            5,
            11,
            23,
            31,
            7,
            13,
            19,
            29,
            37,
            41,
            43,
            47,
            53,
        ]  # 17 tokens (non-aligned!)

        # 1. Greedy parity + EOS stop
        ref_greedy = generate(model, prompt, max_new_tokens=12, temperature=0.0, eos_id=None)
        eos_target = ref_greedy.token_ids[5]
        ref_eos = generate(model, prompt, max_new_tokens=12, temperature=0.0, eos_id=eos_target)

        rollout = PagedRolloutEngine(
            model,
            num_kv_blocks=64,
            block_size=8,
            max_seq_len=128,
            enable_prefix_cache=True,
        )
        got_list, _ = rollout.rollout_group(
            prompt, group_size=1, max_new_tokens=12, temperature=0.0, eos_id=eos_target
        )
        got = got_list[0]
        self.assertEqual(got.token_ids, ref_eos.token_ids)
        self.assertEqual(got.finish_reason, "eos")
        self.assertEqual(len(got.token_ids), len(ref_eos.token_ids))
        self.assertLess(
            (got.log_probs.cpu() - ref_eos.log_probs.cpu()).abs().max().item(),
            1e-4,
        )

        # 2. Sampling + GRPO importance-ratio == 1.0 check (rollout old_logprob == policy_logprob)
        seeds = [101, 202, 303, 404]
        ref_batch = generate_batch(
            model, prompt, count=4, max_new_tokens=10, temperature=0.8, eos_id=None, seeds=seeds
        )
        got_batch, metrics = rollout.rollout_group(
            prompt, group_size=4, max_new_tokens=10, temperature=0.8, eos_id=None, seeds=seeds
        )
        self.assertEqual(len(got_batch), 4)
        self.assertGreater(
            metrics.cow_copies, 0
        )  # Prompt len 17 leaves shared partial tail block -> true COW!
        for ref_s, got_s in zip(ref_batch, got_batch, strict=True):
            self.assertEqual(got_s.token_ids, ref_s.token_ids)
            self.assertLess(
                (got_s.log_probs.cpu() - ref_s.log_probs.cpu()).abs().max().item(),
                1e-4,
            )
            # Verify exact GRPO importance ratio exp(new - old) == 1.0 against training policy scoring.
            scored = response_log_probs(model, prompt, got_s.token_ids, temperature=0.8)
            ratio = (scored.detach().cpu() - got_s.log_probs.cpu()).exp()
            self.assertLess((ratio - 1.0).abs().max().item(), 1e-4)

    def test_live_lora_update_reflected_immediately_without_weight_copy(self) -> None:
        """Simulates GRPO optimizer.step(): mutating LoRA B in-place updates rollout logits."""
        model = _tiny_qwen3(self.device, nonzero_lora=False, seed=19)
        prompt = [1, 2, 3, 4, 5, 6, 7, 8, 9]
        rollout = PagedRolloutEngine(model, num_kv_blocks=32, block_size=8, max_seq_len=64)

        before, _ = rollout.rollout_group(prompt, group_size=1, max_new_tokens=6, temperature=0.0)
        ref_before = generate(model, prompt, max_new_tokens=6, temperature=0.0, eos_id=None)
        self.assertEqual(before[0].token_ids, ref_before.token_ids)

        # Mutate LoRA B in-place and invalidate stale prefix KV cache (exact GRPO step contract).
        with torch.no_grad():
            for name, p in model.named_parameters():
                if name.endswith(".B"):
                    p.fill_(0.5)
        rollout.invalidate_prefix_cache()

        after, _ = rollout.rollout_group(prompt, group_size=1, max_new_tokens=6, temperature=0.0)
        ref_after = generate(model, prompt, max_new_tokens=6, temperature=0.0, eos_id=None)
        self.assertEqual(after[0].token_ids, ref_after.token_ids)
        self.assertNotEqual(before[0].token_ids, after[0].token_ids)

    def test_multi_prompt_grpo_batch_prefix_cache_cow_and_early_abort(self) -> None:
        """Cross-prompt shared system prefix hits RadixCache + group COW Fork + early-abort KV release."""
        model = _tiny_qwen3(self.device, nonzero_lora=True, seed=31)
        shared_prefix = [10 + (i % 20) for i in range(24)]  # 3 full blocks of size 8
        prompts = [shared_prefix + [100 + p, 110 + p, 120 + p] for p in range(4)]

        rollout = PagedRolloutEngine(
            model,
            num_kv_blocks=128,
            block_size=8,
            max_seq_len=128,
            max_num_batched_tokens=256,
            enable_prefix_cache=True,
            eviction_policy="lfu",
        )
        batches, m = rollout.rollout_batch(
            prompts,
            group_size=4,
            max_new_tokens=8,
            temperature=0.7,
            seeds_per_prompt=[[p * 10 + g for g in range(4)] for p in range(4)],
        )
        self.assertEqual(len(batches), 4)
        self.assertTrue(all(len(g) == 4 for g in batches))
        # Prompt 0 prefills 27 tokens; prompts 1..3 hit 24 cached prefix tokens and only prefill 3 tokens each!
        self.assertGreater(m.prefix_cache_hit_tokens, 0)
        self.assertLess(m.total_prefill_tokens, 4 * 27)
        self.assertEqual(m.aborted_low_conf, 0)

        # Low-confidence early abort prunes trajectories at window=4 and frees KV cleanly.
        rollout.invalidate_prefix_cache()
        pruned_batches, m_pruned = rollout.rollout_batch(
            prompts[:2],
            group_size=4,
            max_new_tokens=16,
            temperature=0.7,
            min_step_conf_threshold=0.0,  # Strict impossible threshold -> abort at step 4
            conf_window_size=4,
        )
        self.assertEqual(m_pruned.aborted_low_conf, 8)
        self.assertTrue(
            all(
                s.finish_reason == "low_confidence" and len(s.token_ids) == 4
                for g in pruned_batches
                for s in g
            )
        )
        rollout.paged_kv.manager.check_invariants()

    def test_grpo_train_loop_with_paged_rollout_backend(self) -> None:
        """End-to-end 2-step GRPO training via `rollout_backend='paged'` + mismatch telemetry."""
        import json
        import tempfile
        import time
        from pathlib import Path

        from reasoning_lab.config import Config
        from reasoning_lab.experiments import ByteTokenizer, tiny_model
        from reasoning_lab.runs import Run
        from reasoning_lab.runtime import Monitor
        from reasoning_lab.training import train

        task = {
            "task_id": "a" * 64,
            "task": "countdown",
            "difficulty": "L1",
            "payload": {"numbers": [2, 3], "target": 5, "ops": "+-"},
            "prompt": "Use 2, 3 to make 5.",
            "answer": "2+3",
        }
        model = tiny_model(str(self.device))
        tok = ByteTokenizer()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "grpo_paged"
            cfg = Config(
                stage="grpo",
                task="countdown",
                device=str(self.device),
                dtype="float32",
                max_length=128,
                max_new_tokens=6,
                steps=2,
                accumulation=2,
                group_size=3,
                temperature=0.8,
                kl_beta=0.02,
                eval_every=10,
                save_every=10,
                rollout_backend="paged",
                rollout_prompt_batch_size=2,
                rollout_kv_blocks=64,
                output=str(out_dir),
            ).validate()
            run = Run(cfg, str(self.device), {"hash": "tiny"}, {"fixed": True})
            with Monitor(run.path / "system.jsonl", str(self.device)) as mon:
                result = train(
                    model, tok, [task, task, task, task], [task], cfg, run, mon, time.monotonic()
                )
            self.assertEqual(result["updates"], 2)
            rows = [
                json.loads(line)
                for line in (run.path / "metrics.jsonl").read_text().splitlines()
                if line.strip()
            ]
            step_rows = [r for r in rows if "rollout_backend" in r]
            self.assertEqual(len(step_rows), 2)
            for row in step_rows:
                self.assertEqual(row["rollout_backend"], "paged")
                self.assertLess(row["cached_full_logprob_gap_max"], 1e-3)
                self.assertLess(row["rollout_train_ratio_drift_max"], 1e-3)
                self.assertGreater(row["rollout_peak_kv_blocks"], 0)

    def test_cuda_graph_paged_rollout_parity_padding_and_live_lora(self) -> None:
        """Verify bucketed CUDA Graph decode matches eager bit-for-bit across padding & LoRA updates."""
        if self.device.type != "cuda":
            self.skipTest("CUDA Graph paged rollout test requires CUDA")

        model = _tiny_qwen3(self.device, nonzero_lora=True, seed=77)
        prompt = [4, 9, 15, 21, 33, 45, 51, 63, 71, 82, 93]  # 11 tokens (tail block COW)
        seeds = [11, 22, 33]  # group_size=3 exercises padding into bucket B_cap=4!

        eager = PagedRolloutEngine(
            model,
            num_kv_blocks=64,
            block_size=8,
            max_seq_len=128,
            use_cuda_graph=False,
        )
        graphed = PagedRolloutEngine(
            model,
            num_kv_blocks=64,
            block_size=8,
            max_seq_len=128,
            use_cuda_graph=True,
        )

        eager_out, _ = eager.rollout_group(
            prompt, group_size=3, max_new_tokens=10, temperature=0.8, seeds=seeds
        )
        graph_out, m1 = graphed.rollout_group(
            prompt, group_size=3, max_new_tokens=10, temperature=0.8, seeds=seeds
        )
        self.assertGreater(m1.cuda_graph_captures, 0)
        self.assertGreater(m1.cuda_graph_replays, 0)
        for e_s, g_s in zip(eager_out, graph_out, strict=True):
            self.assertEqual(g_s.token_ids, e_s.token_ids)
            self.assertLess((g_s.log_probs.cpu() - e_s.log_probs.cpu()).abs().max().item(), 1e-4)

        # In-place LoRA mutation must take effect on replayed CUDA Graph with zero extra captures.
        with torch.no_grad():
            for name, p in model.named_parameters():
                if name.endswith(".B"):
                    p.fill_(0.4)
        graphed.invalidate_prefix_cache()

        ref_after = generate(model, prompt, max_new_tokens=8, temperature=0.0, eos_id=None)
        graph_after, m2 = graphed.rollout_group(
            prompt, group_size=3, max_new_tokens=8, temperature=0.0, seeds=seeds
        )
        self.assertEqual(m2.cuda_graph_captures, 0)
        self.assertGreater(m2.cuda_graph_replays, 0)
        for g_s in graph_after:
            self.assertEqual(g_s.token_ids, ref_after.token_ids)
            self.assertLess(
                (g_s.log_probs.cpu() - ref_after.log_probs.cpu()).abs().max().item(), 1e-4
            )
        graphed.invalidate_prefix_cache()
        graphed.paged_kv.manager.check_invariants()
        self.assertEqual(
            graphed.paged_kv.manager.num_free_blocks,
            graphed.paged_kv.manager.num_blocks,
        )


if __name__ == "__main__":
    unittest.main()
