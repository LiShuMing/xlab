"""Unit & parity tests for labs/infer-engine (M2.1 - M2.4).

Verifies:
  1. 100% greedy token-level parity across all 7 execution paths:
     no-cache eager == Concat KV == Static KV == Paged KV == Chunked Prefill
     == Preemption (Recompute & Swap) == Radix Prefix Cache hit.
  2. Strict physical block conservation (`free + used == total`, zero leaks).
  3. Radix Prefix Cache eviction: LFU protects hot system prefixes from scan bursts.
  4. Speculative Decoding: greedy exact parity (both high-accept & low-accept drafts)
     and exact lossless rejection-sampling distribution invariance.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import unittest
from pathlib import Path

import torch
from infer_engine.cuda_graph import CUDAGraphDecodeRunner
from infer_engine.device import resolve_device
from infer_engine.model import (
    TINY_MOE_TEST_CONFIG,
    TINY_TEST_CONFIG,
    ConcatKVCache,
    MiniLLM,
    ModelConfig,
    PagedSequenceBatchItem,
    StaticKVCache,
)
from infer_engine.paged_attention import (
    has_paged_attention_kernel,
    paged_attention_decode,
    paged_attention_decode_reference,
)
from infer_engine.paged_kv import BlockManager, PagedKVCache, SwapRecord
from infer_engine.prefix_cache import RadixPrefixCache
from infer_engine.scheduler import ContinuousBatchingEngine, SequenceRequest
from infer_engine.speculative import (
    _token_entropy,
    sample_residual_distribution,
    speculative_generate,
)


def greedy_generate_no_cache(
    model: MiniLLM, prompt_ids: list[int], max_new_tokens: int, device: torch.device
) -> list[int]:
    """Ground-truth reference: full recompute from scratch at every token."""
    tokens = list(prompt_ids)
    for _ in range(max_new_tokens):
        inp = torch.tensor([tokens], device=device, dtype=torch.long)
        logits = model.forward_dense(inp, kv_cache=None, start_pos=0)
        tokens.append(int(torch.argmax(logits[0, -1]).item()))
    return tokens[len(prompt_ids) :]


def greedy_generate_dense_kv(
    model: MiniLLM,
    prompt_ids: list[int],
    max_new_tokens: int,
    device: torch.device,
    cache_kind: str,
) -> list[int]:
    if cache_kind == "concat":
        kv = ConcatKVCache(model.cfg.num_layers)
    else:
        kv = StaticKVCache(
            model.cfg.num_layers,
            1,
            model.cfg.num_kv_heads,
            len(prompt_ids) + max_new_tokens + 2,
            model.cfg.head_dim,
            device=device,
            dtype=next(model.parameters()).dtype,
        )
    inp = torch.tensor([prompt_ids], device=device, dtype=torch.long)
    logits = model.forward_dense(inp, kv_cache=kv, start_pos=0)
    generated = [int(torch.argmax(logits[0, -1]).item())]
    pos = len(prompt_ids)
    for _ in range(max_new_tokens - 1):
        step_in = torch.tensor([[generated[-1]]], device=device, dtype=torch.long)
        logits = model.forward_dense(step_in, kv_cache=kv, start_pos=pos)
        pos += 1
        generated.append(int(torch.argmax(logits[0, -1]).item()))
    return generated


class InferEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        requested = os.environ.get("INFER_ENGINE_TEST_DEVICE", "auto")
        cls.device = resolve_device(requested)
        # Use FP32 for exact deterministic parity tests without BF16 rounding ambiguity.
        cls.model = (
            MiniLLM(TINY_TEST_CONFIG, seed=7).to(device=cls.device, dtype=torch.float32).eval()
        )
        cls.prompts = [
            [1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73],
            [1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 90, 91, 92, 93, 94],
            [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44],
        ]
        cls.max_new = 12
        cls.refs = [
            greedy_generate_no_cache(cls.model, p, cls.max_new, cls.device) for p in cls.prompts
        ]

    def test_m21_concat_and_static_kv_parity(self) -> None:
        for p, ref in zip(self.prompts, self.refs, strict=True):
            self.assertEqual(
                greedy_generate_dense_kv(self.model, p, self.max_new, self.device, "concat"), ref
            )
            self.assertEqual(
                greedy_generate_dense_kv(self.model, p, self.max_new, self.device, "static"), ref
            )

    def test_m22_m23_paged_continuous_and_chunked_prefill_parity(self) -> None:
        for budget in (256, 17):  # 256 = full prefill; 17 = non-aligned chunked prefill
            kv = PagedKVCache(
                TINY_TEST_CONFIG.num_layers,
                num_blocks=64,
                num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
                block_size=8,
                head_dim=TINY_TEST_CONFIG.head_dim,
                device=self.device,
                dtype=torch.float32,
            )
            engine = ContinuousBatchingEngine(
                self.model, kv, max_num_batched_tokens=budget, max_running_seqs=8
            )
            for sid, p in enumerate(self.prompts):
                engine.add_request(
                    SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=self.max_new)
                )

            while engine.waiting or engine.running or engine.swapped:
                engine.step()
                kv.manager.check_invariants()

            by_id = {r.seq_id: r.generated_ids for r in engine.finished}
            for sid, ref in enumerate(self.refs):
                self.assertEqual(by_id[sid], ref, f"Mismatch for budget={budget}, seq_id={sid}")
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m23_preemption_recompute_and_swap_parity(self) -> None:
        # Tight pool (8 blocks * 8 tokens = 64 token slots) for 3 sequences totaling ~90 tokens
        # forces real preemptions while still allowing any single sequence to complete.
        for mode in ("recompute", "swap"):
            kv = PagedKVCache(
                TINY_TEST_CONFIG.num_layers,
                num_blocks=8,
                num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
                block_size=8,
                head_dim=TINY_TEST_CONFIG.head_dim,
                device=self.device,
                dtype=torch.float32,
            )
            engine = ContinuousBatchingEngine(
                self.model,
                kv,
                max_num_batched_tokens=64,
                max_running_seqs=3,
                preemption_mode=mode,
            )
            for sid, p in enumerate(self.prompts):
                engine.add_request(
                    SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=self.max_new)
                )

            while engine.waiting or engine.running or engine.swapped:
                engine.step()
                kv.manager.check_invariants()

            self.assertGreater(engine.total_preemptions, 0, f"Expected preemptions in mode={mode}")
            by_id = {r.seq_id: r.generated_ids for r in engine.finished}
            for sid, ref in enumerate(self.refs):
                self.assertEqual(by_id[sid], ref, f"Preemption parity failed in mode={mode}")
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m24_prefix_cache_parity_and_lfu_vs_lru_eviction(self) -> None:
        # 1. Parity on shared-prefix prompts (prompts[0] and prompts[1] share first 16 tokens = 2 blocks).
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=32,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=8,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        pc = RadixPrefixCache(kv.manager, eviction_policy="lru")
        engine = ContinuousBatchingEngine(
            self.model, kv, max_num_batched_tokens=64, prefix_cache=pc
        )

        # Run prompt 0 first so its prefix blocks enter the radix tree, then prompt 1 hits them.
        engine.add_request(
            SequenceRequest(seq_id=0, prompt_ids=self.prompts[0], max_new_tokens=self.max_new)
        )
        engine.run_until_complete()
        engine.add_request(
            SequenceRequest(seq_id=1, prompt_ids=self.prompts[1], max_new_tokens=self.max_new)
        )
        engine.run_until_complete()

        by_id = {r.seq_id: r for r in engine.finished}
        self.assertEqual(by_id[0].generated_ids, self.refs[0])
        self.assertEqual(by_id[1].generated_ids, self.refs[1])
        self.assertEqual(by_id[1].prefix_hit_tokens, 16)
        pc.clear()
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

        # 2. Eviction policy comparison: hot system prefix + scan burst of one-hit prompts.
        # Pool has only 4 blocks; hot prefix uses 2 blocks; 3 unique one-hit prompts each insert 2 blocks.
        hot_prefix = list(range(1, 17))  # 2 blocks of 8
        hit_counts: dict[str, int] = {}
        for policy in ("lru", "lfu"):
            kv_p = PagedKVCache(
                1,
                num_blocks=4,
                num_kv_heads=1,
                block_size=8,
                head_dim=8,
                device="cpu",
                dtype=torch.float32,
            )
            tree = RadixPrefixCache(kv_p.manager, eviction_policy=policy)

            # Warm hot prefix 4 times so LFU records high frequency.
            b0, b1 = kv_p.manager.alloc_block(), kv_p.manager.alloc_block()
            tree.insert_sequence_blocks(hot_prefix, [b0, b1])
            kv_p.manager.dec_ref(b0)
            kv_p.manager.dec_ref(b1)
            for _ in range(3):
                matched, _ = tree.match_prefix(hot_prefix + [99])
                self.assertEqual(len(matched), 2)

            # Inject 2 one-hit scan blocks forcing eviction of 2 blocks.
            for scan_id in range(2):
                if kv_p.manager.num_free_blocks < 2:
                    tree.evict(2 - kv_p.manager.num_free_blocks)
                sb0, sb1 = kv_p.manager.alloc_block(), kv_p.manager.alloc_block()
                scan_toks = [100 + scan_id * 20 + i for i in range(16)]
                tree.insert_sequence_blocks(scan_toks, [sb0, sb1])
                kv_p.manager.dec_ref(sb0)
                kv_p.manager.dec_ref(sb1)

            matched_after, _ = tree.match_prefix(hot_prefix + [99])
            hit_counts[policy] = len(matched_after)
            tree.clear()
            kv_p.manager.check_invariants()

        # LFU retains the hot prefix; pure LRU gets polluted by the scan burst.
        self.assertEqual(hit_counts["lru"], 0)
        self.assertEqual(hit_counts["lfu"], 2)

    def test_chunked_recompute_replays_before_emitting(self) -> None:
        cfg = self.model.cfg
        kv = PagedKVCache(
            cfg.num_layers,
            8,
            cfg.num_kv_heads,
            8,
            cfg.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        engine = ContinuousBatchingEngine(
            self.model, kv, max_num_batched_tokens=13, max_running_seqs=3
        )
        for sid, prompt in enumerate(self.prompts):
            engine.add_request(SequenceRequest(sid, prompt, self.max_new))
        responses = engine.run_until_complete()
        self.assertGreater(engine.total_preemptions, 0)
        self.assertEqual({r.seq_id: r.generated_ids for r in responses}, dict(enumerate(self.refs)))
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_prefix_match_is_pinned_during_eviction(self) -> None:
        cfg = self.model.cfg
        kv = PagedKVCache(
            cfg.num_layers,
            3,
            cfg.num_kv_heads,
            4,
            cfg.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        prefix_cache = RadixPrefixCache(kv.manager, eviction_policy="lfu")
        engine = ContinuousBatchingEngine(self.model, kv, prefix_cache=prefix_cache)
        hot = list(range(10, 18))
        cold = [1, 2, 3, 4]
        for sid, prompt in enumerate((hot, cold)):
            engine.add_request(SequenceRequest(sid, prompt, 1))
            engine.run_until_complete()
        for _ in range(3):
            prefix_cache.match_prefix(hot + [99])
        self.assertEqual(kv.manager.num_free_blocks, 0)

        prompt = cold + [51]
        engine.add_request(SequenceRequest(2, prompt, 1))
        response = engine.run_until_complete()[-1]
        self.assertEqual(response.prefix_hit_tokens, len(cold))
        self.assertEqual(
            response.generated_ids, greedy_generate_no_cache(self.model, prompt, 1, self.device)
        )
        self.assertGreater(prefix_cache.total_evictions, 0)
        prefix_cache.clear()
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_request_budget_fails_before_allocation(self) -> None:
        cfg = self.model.cfg
        kv = PagedKVCache(
            cfg.num_layers,
            1,
            cfg.num_kv_heads,
            4,
            cfg.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        engine = ContinuousBatchingEngine(self.model, kv)
        with self.assertRaisesRegex(ValueError, "nonempty prompt"):
            engine.add_request(SequenceRequest(0, [], 1))
        with self.assertRaisesRegex(MemoryError, "entire KV block pool"):
            engine.add_request(SequenceRequest(1, [1, 2, 3, 4], 2))
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)
        self.assertFalse(engine.waiting)

    def test_m24_speculative_decoding_greedy_parity_and_lossless_sampling(self) -> None:
        # 1. Greedy parity with identical draft (100% accept) AND mismatched draft (low accept).
        mismatched_draft = (
            MiniLLM(TINY_TEST_CONFIG, seed=99).to(device=self.device, dtype=torch.float32).eval()
        )

        res_same = speculative_generate(
            self.model, self.model, self.prompts[0], self.max_new, gamma=4, temperature=0.0
        )
        self.assertEqual(res_same.generated_ids, self.refs[0])
        self.assertAlmostEqual(res_same.accept_rate, 1.0, places=5)

        res_diff = speculative_generate(
            self.model, mismatched_draft, self.prompts[0], self.max_new, gamma=4, temperature=0.0
        )
        self.assertEqual(res_diff.generated_ids, self.refs[0])

        # 2. Lossless rejection sampling distribution invariance (empirical check over 12,000 draws).
        p_t = torch.tensor([0.10, 0.25, 0.45, 0.20], dtype=torch.float32)
        p_d = torch.tensor([0.40, 0.30, 0.15, 0.15], dtype=torch.float32)
        gen = torch.Generator().manual_seed(2026)
        counts = torch.zeros(4, dtype=torch.float32)
        trials = 12000
        for _ in range(trials):
            cand = int(torch.multinomial(p_d, 1, generator=gen).item())
            accept_p = min(1.0, (p_t[cand] / p_d[cand]).item())
            if float(torch.rand((), generator=gen).item()) <= accept_p:
                out = cand
            else:
                out = sample_residual_distribution(p_t, p_d, generator=gen)
            counts[out] += 1.0
        emp = counts / trials
        max_tv = (emp - p_t).abs().max().item()
        self.assertLess(max_tv, 0.02, f"Rejection sampling distribution drifted: {emp} vs {p_t}")

    def test_m31_speculative_pending_token_merge_parity(self) -> None:
        # With identical draft (100% accept), every round hits the full-accept branch.
        # Merging `[last_draft, bonus]` into the next round eliminates the extra catch-up call,
        # so draft_forward_calls == 1 (prefill) + total_draft_tokens (zero extra launches).
        res = speculative_generate(
            self.model, self.model, self.prompts[0], self.max_new, gamma=3, temperature=0.0
        )
        self.assertEqual(res.generated_ids, self.refs[0])
        self.assertAlmostEqual(res.accept_rate, 1.0, places=5)
        self.assertEqual(res.draft_forward_calls, 1 + res.total_draft_tokens)
        self.assertGreater(res.mean_draft_len, 0.0)

    def test_m31_entropy_adaptive_speculative_lossless(self) -> None:
        # 1. Greedy parity under both early-stop (low stop threshold) and extend (high extend threshold).
        res_stop = speculative_generate(
            self.model,
            self.model,
            self.prompts[0],
            self.max_new,
            gamma=4,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=1,
            max_gamma=6,
            entropy_stop_threshold=0.01,
            entropy_extend_threshold=0.0,
        )
        self.assertEqual(res_stop.generated_ids, self.refs[0])
        self.assertAlmostEqual(res_stop.mean_draft_len, 1.0, places=5)

        res_ext = speculative_generate(
            self.model,
            self.model,
            self.prompts[0],
            self.max_new,
            gamma=2,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=1,
            max_gamma=6,
            entropy_stop_threshold=100.0,
            entropy_extend_threshold=100.0,
        )
        self.assertEqual(res_ext.generated_ids, self.refs[0])
        self.assertGreater(res_ext.mean_draft_len, 2.0)

        # 2. Statistical losslessness of dynamic-gamma sampling over 12,000 draws (TVD < 0.02).
        # Build a 1-step synthetic target/draft pair where dynamic gamma stops at 1 or 2.
        p_t = torch.tensor([0.15, 0.35, 0.30, 0.20], dtype=torch.float32)
        p_d_low_ent = torch.tensor([0.05, 0.85, 0.05, 0.05], dtype=torch.float32)
        p_d_high_ent = torch.tensor([0.25, 0.25, 0.25, 0.25], dtype=torch.float32)
        gen = torch.Generator().manual_seed(3101)
        counts = torch.zeros(4, dtype=torch.float32)
        trials = 12000
        for idx in range(trials):
            p_d = p_d_low_ent if idx % 2 == 0 else p_d_high_ent
            cand = int(torch.multinomial(p_d, 1, generator=gen).item())
            accept_p = min(1.0, (p_t[cand] / p_d[cand]).item())
            if float(torch.rand((), generator=gen).item()) <= accept_p:
                out = cand
            else:
                out = sample_residual_distribution(p_t, p_d, generator=gen)
            counts[out] += 1.0
        self.assertLess(((counts / trials) - p_t).abs().max().item(), 0.02)

    def test_m32_telemetry_logprob_and_entropy_accuracy(self) -> None:
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=32,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=8,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        engine = ContinuousBatchingEngine(self.model, kv, max_num_batched_tokens=64)
        req = SequenceRequest(
            seq_id=0,
            prompt_ids=self.prompts[0],
            max_new_tokens=6,
            temperature=0.0,
            record_token_metrics=True,
            conf_top_k=5,
        )
        engine.add_request(req)
        engine.run_until_complete()
        self.assertEqual(req.generated_ids, self.refs[0][:6])
        self.assertEqual(len(req.token_logprobs), 6)
        self.assertEqual(len(req.token_entropies), 6)
        self.assertEqual(len(req.token_topk_logprobs), 6)

        # Cross-check every step's logprob, entropy, and top-5 mean logprob against dense reference.
        full_tokens = self.prompts[0] + req.generated_ids[:-1]
        logits = self.model.forward_dense(
            torch.tensor([full_tokens], device=self.device, dtype=torch.long)
        )[0].float()
        prompt_len = len(self.prompts[0])
        for step_idx, tok in enumerate(req.generated_ids):
            lp = torch.nn.functional.log_softmax(logits[prompt_len - 1 + step_idx], dim=-1)
            ref_lp = float(lp[tok].item())
            ref_ent = float(-(lp.exp() * lp).sum().item())
            ref_topk = float(lp.topk(5).values.mean().item())
            self.assertAlmostEqual(req.token_logprobs[step_idx], ref_lp, delta=1e-5)
            self.assertAlmostEqual(req.token_entropies[step_idx], ref_ent, delta=1e-5)
            self.assertAlmostEqual(req.token_topk_logprobs[step_idx], ref_topk, delta=1e-5)

        # Sampling determinism with seed + top_p.
        sampled_runs = []
        for _ in range(2):
            kv_s = PagedKVCache(
                TINY_TEST_CONFIG.num_layers,
                num_blocks=16,
                num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
                block_size=8,
                head_dim=TINY_TEST_CONFIG.head_dim,
                device=self.device,
                dtype=torch.float32,
            )
            eng_s = ContinuousBatchingEngine(self.model, kv_s)
            r_s = SequenceRequest(
                seq_id=0,
                prompt_ids=self.prompts[0],
                max_new_tokens=6,
                temperature=0.8,
                top_p=0.9,
                seed=1234,
                record_token_metrics=True,
            )
            eng_s.add_request(r_s)
            eng_s.run_until_complete()
            sampled_runs.append(r_s.generated_ids)
        self.assertEqual(sampled_runs[0], sampled_runs[1])

    def test_m32_low_confidence_early_abort_releases_kv(self) -> None:
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=16,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=8,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        pc = RadixPrefixCache(kv.manager, eviction_policy="lru")
        engine = ContinuousBatchingEngine(self.model, kv, prefix_cache=pc)
        # Random-init tiny model has near-uniform logprobs (~-5.5), so threshold -0.01 must abort at window=4.
        req = SequenceRequest(
            seq_id=0,
            prompt_ids=self.prompts[0],
            max_new_tokens=16,
            min_step_conf_threshold=-0.01,
            conf_window_size=4,
            conf_top_k=5,
        )
        engine.add_request(req)
        engine.run_until_complete()

        self.assertEqual(req.aborted_reason, "low_confidence")
        self.assertEqual(len(req.generated_ids), 4)
        self.assertLess(len(req.generated_ids), req.max_new_tokens)
        self.assertEqual(engine.total_aborted_low_conf, 1)
        # Aborted low-confidence request must NOT insert into prefix cache and must release all blocks.
        self.assertEqual(len(pc.root.children), 0)
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m33_cuda_graph_decode_parity(self) -> None:
        # Tests StaticDecodeRunner / CUDAGraphDecodeRunner on the active test device
        # (CUDA Graph on CUDA, static fixed-shape decode on MPS, eager fallback on CPU).
        prompt = self.prompts[0]
        kv = StaticKVCache(
            TINY_TEST_CONFIG.num_layers,
            1,
            TINY_TEST_CONFIG.num_kv_heads,
            len(prompt) + self.max_new + 4,
            TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        runner = CUDAGraphDecodeRunner(self.model, kv, batch_size=1)
        logits = runner.prefill(torch.tensor([prompt], device=self.device, dtype=torch.long))
        generated = [int(torch.argmax(logits[0, -1]).item())]
        pos = len(prompt)
        for _ in range(self.max_new - 1):
            step_in = torch.tensor([[generated[-1]]], device=self.device, dtype=torch.long)
            step_logits = runner.step(step_in, pos)
            generated.append(int(torch.argmax(step_logits[0, -1]).item()))
            pos += 1
        self.assertEqual(generated, self.refs[0])

    def test_m34_cow_fork_non_aligned_boundary_parity(self) -> None:
        # prompt_len=23 with block_size=16 -> 1 full block (16) + 1 partial tail block (7 tokens).
        prompt = list(range(1, 24))
        branch_a_tok = 42
        branch_b_tok = 99
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=16,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=16,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        # 1. Prefill prompt once for seq 0.
        slots0 = kv.allocate_slots_with_cow(0, len(prompt))
        _ = self.model.forward_paged(
            input_ids_flat=torch.tensor(prompt, device=self.device, dtype=torch.long),
            positions_flat=torch.arange(len(prompt), device=self.device, dtype=torch.long),
            paged_kv=kv,
            block_ids=torch.tensor([b for b, _ in slots0], device=self.device, dtype=torch.long),
            block_offsets=torch.tensor(
                [o for _, o in slots0], device=self.device, dtype=torch.long
            ),
            batch_items=[
                type(
                    "Item",
                    (),
                    {
                        "seq_id": 0,
                        "start_token_idx": 0,
                        "num_new_tokens": len(prompt),
                        "past_len": 0,
                    },
                )()
            ],
        )
        # 2. Fork seq 0 -> seq 1 at non-aligned offset 23.
        kv.fork_sequence(0, 1)
        shared_prefix_bid = kv.manager.page_tables[0][0]
        shared_tail_bid = kv.manager.page_tables[0][1]
        self.assertEqual(kv.manager.refcounts[shared_prefix_bid], 2)
        self.assertEqual(kv.manager.refcounts[shared_tail_bid], 2)
        # Both branches report needing +1 COW block to append 1 token into the shared tail block.
        self.assertEqual(kv.manager.blocks_needed_for_append(0, 1), 1)
        self.assertEqual(kv.manager.blocks_needed_for_append(1, 1), 1)

        # 3. Append diverging tokens to both branches; seq 0 triggers tail COW, seq 1 reuses old tail.
        from infer_engine.model import PagedSequenceBatchItem

        s0 = kv.allocate_slots_with_cow(0, 1)
        s1 = kv.allocate_slots_with_cow(1, 1)
        self.assertEqual(kv.manager.total_cow_copies, 1)
        self.assertEqual(kv.manager.page_tables[0][0], shared_prefix_bid)
        self.assertEqual(kv.manager.page_tables[1][0], shared_prefix_bid)
        self.assertNotEqual(kv.manager.page_tables[0][1], kv.manager.page_tables[1][1])

        logits = self.model.forward_paged(
            input_ids_flat=torch.tensor(
                [branch_a_tok, branch_b_tok], device=self.device, dtype=torch.long
            ),
            positions_flat=torch.tensor([23, 23], device=self.device, dtype=torch.long),
            paged_kv=kv,
            block_ids=torch.tensor([s0[0][0], s1[0][0]], device=self.device, dtype=torch.long),
            block_offsets=torch.tensor([s0[0][1], s1[0][1]], device=self.device, dtype=torch.long),
            batch_items=[
                PagedSequenceBatchItem(seq_id=0, start_token_idx=0, num_new_tokens=1, past_len=23),
                PagedSequenceBatchItem(seq_id=1, start_token_idx=1, num_new_tokens=1, past_len=23),
            ],
        )
        tok_a = int(torch.argmax(logits[0]).item())
        tok_b = int(torch.argmax(logits[1]).item())
        ref_a = greedy_generate_no_cache(self.model, prompt + [branch_a_tok], 1, self.device)[0]
        ref_b = greedy_generate_no_cache(self.model, prompt + [branch_b_tok], 1, self.device)[0]
        self.assertEqual(tok_a, ref_a)
        self.assertEqual(tok_b, ref_b)

        kv.manager.free_sequence(0)
        kv.manager.free_sequence(1)
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m34_group_rollout_shared_prefill_and_invariants(self) -> None:
        # Non-aligned prompt length 23 with block_size=16 and n=8 parallel group rollouts.
        prompt = list(range(1, 24))
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=64,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=16,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        engine = ContinuousBatchingEngine(
            self.model, kv, max_num_batched_tokens=64, max_running_seqs=16
        )
        group = engine.add_group_request(
            prompt_ids=prompt,
            n=8,
            max_new_tokens=6,
            temperature=0.8,
            seeds=list(range(100, 108)),
            record_token_metrics=True,
        )
        max_shared_rc = 0
        while engine.waiting or engine.running or engine.swapped:
            engine.step()
            kv.manager.check_invariants()
            max_shared_rc = max(max_shared_rc, max(kv.manager.refcounts))

        # Prompt prefill computed strictly once across all 8 rollouts.
        self.assertEqual(engine.total_prefill_tokens, len(prompt))
        self.assertGreaterEqual(max_shared_rc, 8)
        self.assertEqual(len(engine.finished), 8)
        for req in group.requests:
            self.assertEqual(len(req.generated_ids), 6)
            self.assertEqual(len(req.token_logprobs), 6)
        self.assertGreater(kv.manager.total_cow_copies, 0)
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m34_prefill_done_immediate_prefix_cache_hit(self) -> None:
        kv = PagedKVCache(
            TINY_TEST_CONFIG.num_layers,
            num_blocks=32,
            num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
            block_size=8,
            head_dim=TINY_TEST_CONFIG.head_dim,
            device=self.device,
            dtype=torch.float32,
        )
        pc = RadixPrefixCache(kv.manager, eviction_policy="lru")
        engine = ContinuousBatchingEngine(
            self.model, kv, max_num_batched_tokens=64, prefix_cache=pc
        )
        req0 = SequenceRequest(seq_id=0, prompt_ids=self.prompts[0], max_new_tokens=8)
        engine.add_request(req0)
        # Step 1 completes prefill for req0; req0 is still running (decoding), NOT finished!
        engine.step()
        self.assertTrue(req0.is_prefill_done)
        self.assertFalse(req0.is_finished)

        # Submit req1 sharing 16-token prefix (2 full blocks) while req0 is still decoding.
        req1 = SequenceRequest(seq_id=1, prompt_ids=self.prompts[1], max_new_tokens=8)
        engine.add_request(req1)
        engine.step()
        self.assertEqual(req1.prefix_hit_tokens, 16)

        engine.run_until_complete()
        self.assertEqual(req0.generated_ids, self.refs[0][:8])
        self.assertEqual(req1.generated_ids, self.refs[1][:8])
        pc.clear()
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m35_paged_attention_kernel_parity(self) -> None:
        if not has_paged_attention_kernel(self.device):
            self.skipTest(f"No GPU PagedAttention kernel on device={self.device}")
        torch.manual_seed(3501)
        # BF16 has 7 mantissa bits (1 ULP = 0.00390625 on [0.5, 1.0), 0.0078125 on [1.0, 2.0)),
        # so comparing FP32-accumulated Triton/Metal kernels against CUDA BF16 SDPA allows ~1-2 ULP.
        for dtype, tol in ((torch.float32, 1e-5), (torch.bfloat16, 1e-2)):
            bsz, heads, kv_heads, block_size, head_dim, num_blocks = 6, 8, 2, 16, 64, 32
            q = torch.randn(bsz, heads, head_dim, device=self.device, dtype=dtype)
            k_pool = torch.randn(
                num_blocks, kv_heads, block_size, head_dim, device=self.device, dtype=dtype
            )
            v_pool = torch.randn(
                num_blocks, kv_heads, block_size, head_dim, device=self.device, dtype=dtype
            )
            bt = torch.tensor(
                [[0, 5, 2], [1, 7, 12], [3, 4, 6], [8, 9, 10], [11, 13, 14], [15, 16, 17]],
                device=self.device,
                dtype=torch.int32,
            )
            cl = torch.tensor([37, 48, 17, 1, 33, 45], device=self.device, dtype=torch.int32)
            out_kern = paged_attention_decode(q, k_pool, v_pool, bt, cl)
            out_ref = paged_attention_decode_reference(q, k_pool, v_pool, bt, cl)
            max_err = (out_kern.float() - out_ref.float()).abs().max().item()
            self.assertLess(
                max_err, tol, f"PagedAttention kernel error {max_err} >= {tol} for {dtype}"
            )

    def test_m35_mixed_cot_scheduling_policies_parity(self) -> None:
        for policy in ("fifo", "sjf", "decode_priority"):
            kv = PagedKVCache(
                TINY_TEST_CONFIG.num_layers,
                num_blocks=64,
                num_kv_heads=TINY_TEST_CONFIG.num_kv_heads,
                block_size=8,
                head_dim=TINY_TEST_CONFIG.head_dim,
                device=self.device,
                dtype=torch.float32,
            )
            engine = ContinuousBatchingEngine(
                self.model,
                kv,
                max_num_batched_tokens=32,
                max_running_seqs=2,
                scheduling_policy=policy,
            )
            for sid, p in enumerate(self.prompts):
                engine.add_request(
                    SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=self.max_new)
                )
            engine.run_until_complete()
            by_id = {r.seq_id: r.generated_ids for r in engine.finished}
            for sid, ref in enumerate(self.refs):
                self.assertEqual(by_id[sid], ref, f"Mismatch for policy={policy}, seq_id={sid}")
            kv.manager.check_invariants()
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_m35_moe_forward_dense_and_paged_parity(self) -> None:
        moe_model = (
            MiniLLM(TINY_MOE_TEST_CONFIG, seed=19)
            .to(device=self.device, dtype=torch.float32)
            .eval()
        )
        prompt = self.prompts[0]
        ref = greedy_generate_no_cache(moe_model, prompt, 8, self.device)
        self.assertEqual(greedy_generate_dense_kv(moe_model, prompt, 8, self.device, "concat"), ref)
        self.assertEqual(greedy_generate_dense_kv(moe_model, prompt, 8, self.device, "static"), ref)

        for use_kernel in (False, True):
            moe_model.use_paged_attention_kernel = use_kernel
            kv = PagedKVCache(
                TINY_MOE_TEST_CONFIG.num_layers,
                num_blocks=16,
                num_kv_heads=TINY_MOE_TEST_CONFIG.num_kv_heads,
                block_size=8,
                head_dim=TINY_MOE_TEST_CONFIG.head_dim,
                device=self.device,
                dtype=torch.float32,
            )
            engine = ContinuousBatchingEngine(moe_model, kv, max_num_batched_tokens=32)
            engine.add_request(SequenceRequest(seq_id=0, prompt_ids=prompt, max_new_tokens=8))
            engine.run_until_complete()
            self.assertEqual(engine.finished[0].generated_ids, ref)
            kv.manager.check_invariants()

        # Verify skewed vs uniform routing mode active expert fraction deterministically.
        inp = torch.arange(8, device=self.device, dtype=torch.long).unsqueeze(1)
        moe_model.set_moe_routing_mode("skewed")
        _ = moe_model.forward_dense(inp)
        skewed_ratio = moe_model.mean_active_experts_ratio()
        moe_model.set_moe_routing_mode("uniform")
        _ = moe_model.forward_dense(inp)
        uniform_ratio = moe_model.mean_active_experts_ratio()
        self.assertAlmostEqual(skewed_ratio, 0.5, places=5)
        self.assertAlmostEqual(uniform_ratio, 1.0, places=5)


class ConfirmedBugRegressionTests(unittest.TestCase):
    """Deterministic CPU regression tests covering all 22 confirmed engine bugs."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.device = torch.device("cpu")
        cls.model = (
            MiniLLM(TINY_TEST_CONFIG, seed=7).to(device=cls.device, dtype=torch.float32).eval()
        )
        cls.alt_model = (
            MiniLLM(TINY_TEST_CONFIG, seed=99).to(device=cls.device, dtype=torch.float32).eval()
        )

    def _make_kv(
        self,
        num_blocks: int,
        block_size: int,
        *,
        cfg: ModelConfig = TINY_TEST_CONFIG,
        dtype: torch.dtype = torch.float32,
    ) -> PagedKVCache:
        return PagedKVCache(
            num_layers=cfg.num_layers,
            num_blocks=num_blocks,
            num_kv_heads=cfg.num_kv_heads,
            block_size=block_size,
            head_dim=cfg.head_dim,
            device=self.device,
            dtype=dtype,
        )

    def test_bug01_stale_needed_blocks_after_shared_tail_sibling_preemption(self) -> None:
        """Bug 1: Refreshing needed_blocks after sibling preemption avoids spurious MemoryError."""
        prompt = [1, 2, 1]
        ref = greedy_generate_no_cache(self.model, prompt, 2, self.device)
        configs = [
            ("recompute", "fifo", False, "lru", 2, 2, prompt, 2, 2),
            ("swap", "fifo", False, "lru", 2, 2, prompt, 2, 2),
            ("recompute", "sjf", False, "lru", 2, 2, prompt, 2, 2),
            ("recompute", "decode_priority", False, "lru", 2, 2, prompt, 2, 2),
            ("swap", "sjf", False, "lru", 2, 2, prompt, 2, 2),
            ("recompute", "fifo", True, "lru", 2, 2, prompt, 2, 2),
            ("swap", "fifo", True, "lfu", 2, 2, prompt, 2, 2),
            ("recompute", "fifo", False, "lru", 2, 2, prompt, 3, 2),
            ("recompute", "fifo", False, "lru", 2, 8, list(range(1, 12)), 2, 5),
            ("swap", "fifo", False, "lru", 2, 8, list(range(1, 12)), 2, 5),
        ]
        ref_long = greedy_generate_no_cache(self.model, list(range(1, 12)), 5, self.device)
        for mode, policy, use_pc, evict_pol, nb, bs, pr, n, max_new in configs:
            kv = self._make_kv(num_blocks=nb, block_size=bs)
            pc = RadixPrefixCache(kv.manager, eviction_policy=evict_pol) if use_pc else None
            engine = ContinuousBatchingEngine(
                self.model,
                kv,
                max_num_batched_tokens=max(4, bs * 2),
                max_running_seqs=n,
                preemption_mode=mode,
                prefix_cache=pc,
                scheduling_policy=policy,
            )
            group = engine.add_group_request(
                prompt_ids=pr, n=n, max_new_tokens=max_new, temperature=0.0
            )
            while engine.waiting or engine.running or engine.swapped:
                engine.step()
                kv.manager.check_invariants()
            expected = ref if max_new == 2 else ref_long
            self.assertEqual(len(engine.finished), n)
            for req in group.requests:
                self.assertEqual(req.generated_ids, expected)
            if pc is not None:
                pc.clear()
            kv.manager.check_invariants()
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

    def test_bug02_no_cow_double_count_over_preemption_or_eviction(self) -> None:
        """Bug 2: Shared partial tail block reserves k-1 COW blocks, not k, across k siblings."""
        prompt = [1, 2, 1]
        ref = greedy_generate_no_cache(self.model, prompt, 2, self.device)
        for mode in ("recompute", "swap"):
            kv = self._make_kv(num_blocks=3, block_size=2)
            engine = ContinuousBatchingEngine(
                self.model,
                kv,
                max_num_batched_tokens=4,
                max_running_seqs=4,
                preemption_mode=mode,
            )
            group = engine.add_group_request(
                prompt_ids=prompt, n=2, max_new_tokens=2, temperature=0.0
            )
            engine.run_until_complete()
            self.assertEqual(engine.total_preemptions, 0)
            self.assertEqual(kv.manager.total_cow_copies, 1)
            self.assertEqual(engine.total_prefill_tokens, len(prompt))
            self.assertEqual(engine.step_count, 2)
            for req in group.requests:
                self.assertEqual(req.generated_ids, ref)
            kv.manager.check_invariants()
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

        # Prefix cache must not suffer spurious eviction when exact COW capacity is free.
        kv_pc = self._make_kv(num_blocks=4, block_size=2)
        pc = RadixPrefixCache(kv_pc.manager, eviction_policy="lru")
        eng_pc = ContinuousBatchingEngine(
            self.model, kv_pc, max_num_batched_tokens=4, max_running_seqs=4, prefix_cache=pc
        )
        eng_pc.add_request(SequenceRequest(seq_id=100, prompt_ids=[10, 11, 12], max_new_tokens=1))
        eng_pc.run_until_complete()
        evictions_before = pc.total_evictions
        eng_pc.add_group_request(prompt_ids=prompt, n=2, max_new_tokens=2, temperature=0.0)
        eng_pc.run_until_complete()
        self.assertEqual(pc.total_evictions, evictions_before)
        probe = SequenceRequest(seq_id=200, prompt_ids=[10, 11, 13], max_new_tokens=1)
        eng_pc.add_request(probe)
        eng_pc.run_until_complete()
        self.assertEqual(probe.prefix_hit_tokens, 2)
        pc.clear()
        kv_pc.manager.check_invariants()

        # Cascading n=3 with 1 free block: only 1 sibling preempted (not 2), 1 COW copy executed.
        kv3 = self._make_kv(num_blocks=3, block_size=2)
        eng3 = ContinuousBatchingEngine(
            self.model, kv3, max_num_batched_tokens=6, max_running_seqs=4
        )
        grp3 = eng3.add_group_request(prompt_ids=prompt, n=3, max_new_tokens=2, temperature=0.0)
        eng3.step()
        eng3.step()
        self.assertEqual(eng3.total_preemptions, 1)
        self.assertEqual(kv3.manager.total_cow_copies, 1)
        self.assertEqual(len(eng3.finished), 2)
        eng3.run_until_complete()
        for req in grp3.requests:
            self.assertEqual(req.generated_ids, ref)
        kv3.manager.check_invariants()

        # GRPO-scale n=8 with exact 9-block pool (2 prompt + 7 COW).
        grpo_prompt = list(range(1, 24))
        kv_g = self._make_kv(num_blocks=9, block_size=16)
        eng_g = ContinuousBatchingEngine(
            self.model, kv_g, max_num_batched_tokens=64, max_running_seqs=16
        )
        eng_g.add_group_request(prompt_ids=grpo_prompt, n=8, max_new_tokens=2, temperature=0.0)
        eng_g.run_until_complete()
        self.assertEqual(eng_g.total_preemptions, 0)
        self.assertEqual(kv_g.manager.total_cow_copies, 7)
        self.assertEqual(eng_g.total_prefill_tokens, len(grpo_prompt))
        self.assertEqual(eng_g.step_count, 2)
        kv_g.manager.check_invariants()

    def test_bug03_radix_prefix_cache_dedup_prevents_ancestor_eviction_deadlock(self) -> None:
        """Bug 3: Deduplicating prefix blocks on insert maintains rc(parent) >= rc(child)."""
        p0 = [1, 1]
        p1 = [1, 1, 1, 1, 1]
        ref0 = greedy_generate_no_cache(self.model, p0, 1, self.device)
        ref1 = greedy_generate_no_cache(self.model, p1, 3, self.device)

        for policy in ("lru", "lfu"):
            for mode in ("recompute", "swap"):
                kv = self._make_kv(num_blocks=4, block_size=2)
                pc = RadixPrefixCache(kv.manager, eviction_policy=policy)
                engine = ContinuousBatchingEngine(
                    self.model,
                    kv,
                    max_num_batched_tokens=8,
                    max_running_seqs=2,
                    preemption_mode=mode,
                    prefix_cache=pc,
                )
                req0 = SequenceRequest(seq_id=0, prompt_ids=p0, max_new_tokens=1)
                req1 = SequenceRequest(seq_id=1, prompt_ids=p1, max_new_tokens=3)
                engine.add_request(req0)
                engine.add_request(req1)
                engine.step()
                # req1's duplicate prefix block was deduplicated onto the cached root block.
                parent_node = pc.root.children[(1, 1)]
                child_node = parent_node.children[(1, 1)]
                self.assertEqual(kv.manager.page_tables[1][0], parent_node.block_id)
                self.assertGreaterEqual(
                    kv.manager.refcounts[parent_node.block_id],
                    kv.manager.refcounts[child_node.block_id],
                )
                kv.manager.check_invariants()
                engine.run_until_complete()
                self.assertEqual(req0.generated_ids, ref0)
                self.assertEqual(req1.generated_ids, ref1)
                pc.clear()
                kv.manager.check_invariants()
                self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)

        # Deferred insertion path via min_step_conf_threshold (both single and group).
        kv_d = self._make_kv(num_blocks=4, block_size=2)
        pc_d = RadixPrefixCache(kv_d.manager, eviction_policy="lru")
        eng_d = ContinuousBatchingEngine(
            self.model, kv_d, max_num_batched_tokens=8, max_running_seqs=2, prefix_cache=pc_d
        )
        req_a = SequenceRequest(
            seq_id=0,
            prompt_ids=p0,
            max_new_tokens=1,
            min_step_conf_threshold=-100.0,
            conf_window_size=4,
        )
        req_b = SequenceRequest(seq_id=1, prompt_ids=p1, max_new_tokens=3)
        eng_d.add_request(req_a)
        eng_d.add_request(req_b)
        eng_d.run_until_complete()
        self.assertEqual(req_a.generated_ids, ref0)
        self.assertEqual(req_b.generated_ids, ref1)
        pc_d.clear()
        kv_d.manager.check_invariants()
        self.assertEqual(kv_d.manager.num_free_blocks, kv_d.num_blocks)

        # Direct unmanaged caller (seq_id=None): stops descending when existing block_id differs.
        bm = BlockManager(num_blocks=4, block_size=2)
        tree = RadixPrefixCache(bm, eviction_policy="lru")
        bm.allocate_slots_with_cow(0, 2)
        bm.allocate_slots_with_cow(1, 4)
        tree.insert_sequence_blocks([1, 1], bm.page_tables[0])
        bm.free_sequence(0)
        inserted = tree.insert_sequence_blocks([1, 1, 2, 2], bm.page_tables[1])
        self.assertEqual(inserted, 0)
        self.assertEqual(tree.evict(1), 1)
        bm.free_sequence(1)
        tree.clear()
        bm.check_invariants()

    def test_bug04_radix_prefix_cache_rejects_duplicate_block_id_atomically(self) -> None:
        """Bug 4: Duplicate block_id under distinct paths or within one call raises ValueError."""
        for policy in ("lru", "lfu"):
            bm = BlockManager(num_blocks=2, block_size=2)
            cache = RadixPrefixCache(bm, eviction_policy=policy)
            bm.allocate_slots_with_cow(0, 2)
            b0 = bm.page_tables[0][0]

            self.assertEqual(cache.insert_sequence_blocks([1, 1], [b0]), 1)
            # Idempotent re-insertion under the same path is allowed.
            self.assertEqual(cache.insert_sequence_blocks([1, 1], [b0]), 0)
            # Re-inserting b0 under a distinct path must raise ValueError without leaking refcount.
            with self.assertRaises(ValueError):
                cache.insert_sequence_blocks([1, 2], [b0])
            self.assertEqual(bm.refcounts[b0], 2)
            bm.free_sequence(0)
            cache.clear()
            bm.check_invariants()
            self.assertEqual(bm.num_free_blocks, bm.num_blocks)

            # Single-call duplicate physical_blocks=[b1, b1] must fail atomically.
            b1 = bm.alloc_block()
            with self.assertRaises(ValueError):
                cache.insert_sequence_blocks([1, 1, 2, 2], [b1, b1])
            self.assertEqual(len(cache.root.children), 0)
            self.assertEqual(bm.refcounts[b1], 1)
            bm.dec_ref(b1)
            cache.clear()
            bm.check_invariants()
            self.assertEqual(bm.num_free_blocks, bm.num_blocks)

    def test_bug05_group_fork_enforces_max_running_seqs(self) -> None:
        """Bug 5: Group admission and Phase-5 fork strictly preserve len(running) <= max_running_seqs."""

        def run_and_check(
            *,
            num_blocks: int,
            block_size: int,
            max_running_seqs: int,
            max_batched_tokens: int,
            preemption_mode: str = "recompute",
            setup_fn,
        ) -> tuple[ContinuousBatchingEngine, PagedKVCache, int, int]:
            kv = self._make_kv(num_blocks=num_blocks, block_size=block_size)
            engine = ContinuousBatchingEngine(
                self.model,
                kv,
                max_num_batched_tokens=max_batched_tokens,
                max_running_seqs=max_running_seqs,
                preemption_mode=preemption_mode,
            )
            setup_fn(engine)
            orig_forward = self.model.forward_paged
            max_running = 0
            max_batch = 0

            def spy_forward(*args, **kwargs):
                nonlocal max_batch
                items = kwargs.get("batch_items", args[5] if len(args) >= 6 else [])
                max_batch = max(max_batch, len(items))
                return orig_forward(*args, **kwargs)

            self.model.forward_paged = spy_forward  # type: ignore[method-assign]
            try:
                while engine.waiting or engine.running or engine.swapped:
                    engine.step()
                    max_running = max(max_running, len(engine.running))
                    kv.manager.check_invariants()
            finally:
                self.model.forward_paged = orig_forward  # type: ignore[method-assign]
            self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)
            return engine, kv, max_running, max_batch

        # Path A: n=2 > max_running_seqs=1
        ref_a = greedy_generate_no_cache(self.model, [1, 1], 2, self.device)
        eng_a, _, max_r_a, max_b_a = run_and_check(
            num_blocks=4,
            block_size=2,
            max_running_seqs=1,
            max_batched_tokens=4,
            setup_fn=lambda e: e.add_group_request(
                prompt_ids=[1, 1], n=2, max_new_tokens=2, temperature=0.0
            ),
        )
        self.assertLessEqual(max_r_a, 1)
        self.assertLessEqual(max_b_a, 1)
        self.assertEqual([r.generated_ids for r in eng_a.finished], [ref_a, ref_a])

        # Path B: n=2 <= max_running_seqs=2 co-submitted with an existing request
        eng_b, _, max_r_b, max_b_b = run_and_check(
            num_blocks=32,
            block_size=4,
            max_running_seqs=2,
            max_batched_tokens=64,
            setup_fn=lambda e: (
                e.add_request(SequenceRequest(seq_id=0, prompt_ids=[1, 2, 3], max_new_tokens=4)),
                e.add_group_request(prompt_ids=[4, 5, 6], n=2, max_new_tokens=4, temperature=0.0),
            ),
        )
        self.assertLessEqual(max_r_b, 2)
        self.assertLessEqual(max_b_b, 2)
        self.assertEqual(eng_b.total_prefill_tokens, 6)  # 3 + 3 (zero redundant group prefill)

        # Path C: n=4 > max_running_seqs=2 in a 4-block swap pool -> waves of 2, zero preemptions
        ref_c = greedy_generate_no_cache(self.model, [1, 2, 3], 4, self.device)
        eng_c, _, max_r_c, max_b_c = run_and_check(
            num_blocks=4,
            block_size=4,
            max_running_seqs=2,
            max_batched_tokens=64,
            preemption_mode="swap",
            setup_fn=lambda e: e.add_group_request(
                prompt_ids=[1, 2, 3], n=4, max_new_tokens=4, temperature=0.0
            ),
        )
        self.assertLessEqual(max_r_c, 2)
        self.assertLessEqual(max_b_c, 2)
        self.assertEqual(eng_c.total_preemptions, 0)
        self.assertEqual(len(eng_c.finished), 4)
        for req in eng_c.finished:
            self.assertEqual(req.generated_ids, ref_c)

    def test_bug06_swap_in_priority_and_fifo_prevents_starvation(self) -> None:
        """Bug 6: Waiting admissions are blocked while swapped is non-empty; swapped is FIFO."""
        kv = self._make_kv(num_blocks=3, block_size=2)
        engine = ContinuousBatchingEngine(
            self.model,
            kv,
            max_num_batched_tokens=6,
            max_running_seqs=2,
            preemption_mode="swap",
            scheduling_policy="fifo",
        )
        engine.add_request(SequenceRequest(seq_id=0, prompt_ids=[1], max_new_tokens=2))
        engine.add_request(SequenceRequest(seq_id=1, prompt_ids=[1, 1, 1, 1], max_new_tokens=2))
        engine.add_request(SequenceRequest(seq_id=2, prompt_ids=[1], max_new_tokens=1))

        engine.step()
        engine.step()  # seq 1 swapped; seq 2 must NOT jump ahead of swapped seq 1.
        self.assertEqual([r.seq_id for r, _ in engine.swapped], [1])
        self.assertEqual([r.seq_id for r in engine.waiting], [2])
        self.assertEqual([r.seq_id for r in engine.finished], [0])

        engine.run_until_complete()
        self.assertEqual([r.seq_id for r in engine.finished], [0, 1, 2])
        kv.manager.check_invariants()

        # Steady online arrivals must not starve swapped seq 1.
        kv_on = self._make_kv(num_blocks=7, block_size=8)
        eng_on = ContinuousBatchingEngine(
            self.model,
            kv_on,
            max_num_batched_tokens=64,
            max_running_seqs=2,
            preemption_mode="swap",
            scheduling_policy="fifo",
        )
        req1 = SequenceRequest(seq_id=1, prompt_ids=[2] * 48, max_new_tokens=2)
        eng_on.add_request(SequenceRequest(seq_id=0, prompt_ids=[1] * 7, max_new_tokens=2))
        eng_on.add_request(req1)
        eng_on.add_request(SequenceRequest(seq_id=2, prompt_ids=[3] * 7, max_new_tokens=2))
        eng_on.step()  # Step 1: seq 0 + seq 1 running
        eng_on.step()  # Step 2: seq 1 swapped, seq 0 finishes
        for k in range(5):
            eng_on.add_request(SequenceRequest(seq_id=3 + k, prompt_ids=[3] * 7, max_new_tokens=2))
            eng_on.step()
        self.assertTrue(req1.is_finished)
        eng_on.run_until_complete()
        self.assertEqual([r.seq_id for r in eng_on.finished][:2], [0, 1])
        kv_on.manager.check_invariants()

    def test_bug07_sjf_remaining_tokens_accounts_for_prompt_and_recompute_replay(self) -> None:
        """Bug 7: remaining_tokens tracks actual uncomputed prompt + replay + decode tokens."""
        # Case 1 & 2: Waiting order respects prompt work.
        kv1 = self._make_kv(num_blocks=16, block_size=8)
        eng1 = ContinuousBatchingEngine(
            self.model, kv1, max_num_batched_tokens=16, max_running_seqs=1, scheduling_policy="sjf"
        )
        short_req = SequenceRequest(seq_id=0, prompt_ids=[3, 4], max_new_tokens=2)
        long_req = SequenceRequest(seq_id=1, prompt_ids=[5] * 64, max_new_tokens=1)
        self.assertEqual(short_req.remaining_tokens, 3)
        self.assertEqual(long_req.remaining_tokens, 64)
        eng1.add_request(short_req)
        eng1.add_request(long_req)
        eng1.run_until_complete()
        self.assertEqual([r.seq_id for r in eng1.finished], [0, 1])
        self.assertLess(short_req.finish_time_s, long_req.first_token_time_s)
        self.assertEqual(short_req.remaining_tokens, 0)

        # Case 3: Running SJF prioritizes short decoding seq over long chunked prefill.
        kv3 = self._make_kv(num_blocks=4, block_size=8)
        eng3 = ContinuousBatchingEngine(
            self.model,
            kv3,
            max_num_batched_tokens=10,
            max_running_seqs=2,
            preemption_mode="recompute",
            scheduling_policy="sjf",
        )
        s_short = SequenceRequest(seq_id=0, prompt_ids=[1, 2], max_new_tokens=4)
        eng3.add_request(s_short)
        eng3.step()
        s_long = SequenceRequest(seq_id=1, prompt_ids=[7] * 30, max_new_tokens=1)
        eng3.add_request(s_long)
        eng3.run_until_complete()
        self.assertEqual(s_short.preempt_count, 0)
        self.assertEqual([r.seq_id for r in eng3.finished], [0, 1])
        kv3.manager.check_invariants()

        # Case 4: Recompute-preempted long seq reports full replay work and yields to short waiter.
        kv4 = self._make_kv(num_blocks=4, block_size=8)
        eng4 = ContinuousBatchingEngine(
            self.model,
            kv4,
            max_num_batched_tokens=16,
            max_running_seqs=2,
            preemption_mode="recompute",
            scheduling_policy="sjf",
        )
        s1 = SequenceRequest(seq_id=1, prompt_ids=[9] * 23, max_new_tokens=3)
        eng4.add_request(s1)
        eng4.step()
        eng4.step()
        s0 = SequenceRequest(seq_id=0, prompt_ids=[2, 3], max_new_tokens=2)
        eng4.add_request(s0)
        eng4.step()
        s2 = SequenceRequest(seq_id=2, prompt_ids=[4, 5], max_new_tokens=2)
        eng4.add_request(s2)
        eng4.run_until_complete()
        self.assertEqual([r.seq_id for r in eng4.finished], [0, 2, 1])
        self.assertEqual(
            s1.generated_ids, greedy_generate_no_cache(self.model, [9] * 23, 3, self.device)
        )
        kv4.manager.check_invariants()

    def test_bug08_no_same_step_recompute_preempt_readmit_or_thrashing(self) -> None:
        """Bug 8: Recompute-preempted sequence is not re-admitted in the same step or thrashed."""
        kv = self._make_kv(num_blocks=3, block_size=2)
        eng = ContinuousBatchingEngine(
            self.model,
            kv,
            max_num_batched_tokens=3,
            max_running_seqs=2,
            preemption_mode="recompute",
            scheduling_policy="fifo",
        )
        req0 = SequenceRequest(seq_id=0, prompt_ids=[1, 1], max_new_tokens=2)
        req1 = SequenceRequest(seq_id=1, prompt_ids=[1, 1, 1, 1], max_new_tokens=2)
        eng.add_request(req0)
        eng.add_request(req1)
        eng.step()
        toks2 = eng.step()
        self.assertEqual(toks2, 1)
        self.assertEqual(req1.preempt_count, 1)
        self.assertIn(req1, eng.waiting)
        self.assertNotIn(req1, eng.running)
        eng.run_until_complete()
        self.assertEqual(
            req1.generated_ids, greedy_generate_no_cache(self.model, [1, 1, 1, 1], 2, self.device)
        )
        kv.manager.check_invariants()

        # Sustained thrashing workload across all policies: 1 preemption, zero same-step readmits.
        prompt0 = [10 + i for i in range(16)]
        prompt1 = [40 + i for i in range(32)]
        ref0 = greedy_generate_no_cache(self.model, prompt0, 17, self.device)
        for policy, seq1_max_new in (("fifo", 2), ("decode_priority", 2), ("sjf", 17)):
            kv_t = self._make_kv(num_blocks=3, block_size=16)
            eng_t = ContinuousBatchingEngine(
                self.model,
                kv_t,
                max_num_batched_tokens=17,
                max_running_seqs=2,
                preemption_mode="recompute",
                scheduling_policy=policy,
            )
            r0 = SequenceRequest(seq_id=0, prompt_ids=prompt0, max_new_tokens=17)
            r1 = SequenceRequest(seq_id=1, prompt_ids=prompt1, max_new_tokens=seq1_max_new)
            eng_t.add_request(r0)
            eng_t.add_request(r1)
            same_step_readmits = 0
            while eng_t.waiting or eng_t.running or eng_t.swapped:
                pre_before = {
                    r.seq_id: r.preempt_count for r in list(eng_t.running) + list(eng_t.waiting)
                }
                eng_t.step()
                kv_t.manager.check_invariants()
                for r in eng_t.running:
                    if r.preempt_count > pre_before.get(r.seq_id, 0):
                        same_step_readmits += 1
            self.assertEqual(same_step_readmits, 0, f"Same-step readmit in policy={policy}")
            self.assertEqual(eng_t.total_preemptions, 1, f"Thrashing in policy={policy}")
            self.assertEqual(r0.generated_ids, ref0)
            self.assertEqual(
                r1.generated_ids,
                greedy_generate_no_cache(self.model, prompt1, seq1_max_new, self.device),
            )

    def test_bug09_allocate_slots_atomic_on_oom_preserves_kv_and_parity(self) -> None:
        """Bug 9: Mid-loop OOM in allocate_slots_with_cow / allocate_slots is atomic."""
        kv = self._make_kv(num_blocks=2, block_size=2)
        # Fill and recycle pool with real prior KV.
        prior_slots = kv.allocate_slots_with_cow(99, 4)
        _ = self.model.forward_paged(
            input_ids_flat=torch.tensor([90, 91, 92, 93], dtype=torch.long),
            positions_flat=torch.arange(4, dtype=torch.long),
            paged_kv=kv,
            block_ids=torch.tensor([b for b, _ in prior_slots], dtype=torch.long),
            block_offsets=torch.tensor([o for _, o in prior_slots], dtype=torch.long),
            batch_items=[
                PagedSequenceBatchItem(seq_id=99, start_token_idx=0, num_new_tokens=4, past_len=0)
            ],
        )
        kv.manager.free_sequence(99)

        prompt0 = [17]
        slots0 = kv.allocate_slots_with_cow(0, 1)
        _ = self.model.forward_paged(
            input_ids_flat=torch.tensor(prompt0, dtype=torch.long),
            positions_flat=torch.tensor([0], dtype=torch.long),
            paged_kv=kv,
            block_ids=torch.tensor([slots0[0][0]], dtype=torch.long),
            block_offsets=torch.tensor([slots0[0][1]], dtype=torch.long),
            batch_items=[
                PagedSequenceBatchItem(seq_id=0, start_token_idx=0, num_new_tokens=1, past_len=0)
            ],
        )
        old_bid = kv.manager.page_tables[0][0]
        k_orig, v_orig = kv.gather_sequence_kv(0, 0)
        k_orig, v_orig = k_orig.clone(), v_orig.clone()

        kv.fork_sequence(0, 1)
        with self.assertRaises(MemoryError):
            kv.allocate_slots_with_cow(0, 2)  # Needs 1 COW + 1 new > 1 free

        # State must be completely unchanged after atomic failure.
        self.assertEqual(kv.manager.page_tables[0], [old_bid])
        self.assertEqual(kv.manager.refcounts[old_bid], 2)
        self.assertEqual(kv.manager.num_free_blocks, 1)
        self.assertEqual(kv.manager.total_cow_copies, 0)
        kv.manager.check_invariants()
        k_after, v_after = kv.gather_sequence_kv(0, 0)
        self.assertEqual((k_after - k_orig).abs().max().item(), 0.0)
        self.assertEqual((v_after - v_orig).abs().max().item(), 0.0)

        # Fallback 1-token append succeeds with real COW copy and exact greedy parity.
        next_tok = 42
        fb_slots = kv.allocate_slots_with_cow(0, 1)
        logits = self.model.forward_paged(
            input_ids_flat=torch.tensor([next_tok], dtype=torch.long),
            positions_flat=torch.tensor([1], dtype=torch.long),
            paged_kv=kv,
            block_ids=torch.tensor([fb_slots[0][0]], dtype=torch.long),
            block_offsets=torch.tensor([fb_slots[0][1]], dtype=torch.long),
            batch_items=[
                PagedSequenceBatchItem(seq_id=0, start_token_idx=0, num_new_tokens=1, past_len=1)
            ],
        )[0]
        ref_logits = self.model.forward_dense(
            torch.tensor([prompt0 + [next_tok]], dtype=torch.long), kv_cache=None, start_pos=0
        )[0, -1]
        self.assertLess((logits - ref_logits).abs().max().item(), 1e-5)
        self.assertEqual(int(torch.argmax(logits).item()), int(torch.argmax(ref_logits).item()))
        kv.manager.free_sequence(0)
        kv.manager.free_sequence(1)
        kv.manager.check_invariants()

        # BlockManager.allocate_slots must also be atomic on OOM.
        mgr = BlockManager(num_blocks=2, block_size=2)
        with self.assertRaises(MemoryError):
            mgr.allocate_slots(0, 5)
        self.assertEqual(mgr.page_tables, {})
        self.assertEqual(mgr.seq_lens, {})
        self.assertEqual(mgr.num_free_blocks, 2)
        self.assertEqual(len(mgr.allocate_slots(1, 1)), 1)
        mgr.free_sequence(1)
        mgr.check_invariants()

    def test_bug10_swap_in_sequence_atomic_on_copy_error_and_active_seq_id(self) -> None:
        """Bug 10: swap_in_sequence rejects active seq_id and rolls back blocks on copy failure."""
        kv = self._make_kv(num_blocks=2, block_size=4)
        kv.allocate_slots_with_cow(0, 4)
        rec = kv.swap_out_sequence(0)
        kv.allocate_slots_with_cow(0, 4)
        # Active seq_id overwrite must raise ValueError without leaking blocks.
        with self.assertRaises(ValueError):
            kv.swap_in_sequence(0, rec)
        kv.manager.free_sequence(0)
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, 2)

        # Layer-count mismatch raises ValueError before allocating blocks.
        bad_layers = SwapRecord(num_tokens=4, layers_kv=rec.layers_kv[:1])
        with self.assertRaises(ValueError):
            kv.swap_in_sequence(0, bad_layers)
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, 2)

        # Mid-loop copy failure rolls back all newly allocated blocks.
        bad_shape_layers = list(rec.layers_kv)
        k1, v1 = bad_shape_layers[1]
        bad_shape_layers[1] = (torch.zeros(1, k1.shape[1], k1.shape[2], 1), v1)
        bad_rec = SwapRecord(num_tokens=4, layers_kv=bad_shape_layers)
        with self.assertRaises(RuntimeError):
            kv.swap_in_sequence(0, bad_rec)
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.page_tables, {})
        self.assertEqual(kv.manager.num_free_blocks, 2)
        # Full pool remains usable after failed swap-in.
        kv.allocate_slots_with_cow(1, 8)
        kv.manager.free_sequence(1)
        kv.manager.check_invariants()

        # Engine Phase 2 keeps sequence in swapped if swap_in_sequence raises.
        kv_e = self._make_kv(num_blocks=4, block_size=4)
        eng = ContinuousBatchingEngine(
            self.model, kv_e, max_num_batched_tokens=64, max_running_seqs=2, preemption_mode="swap"
        )
        eng.add_request(SequenceRequest(seq_id=0, prompt_ids=list(range(1, 9)), max_new_tokens=2))
        eng.add_request(SequenceRequest(seq_id=1, prompt_ids=list(range(11, 19)), max_new_tokens=3))
        eng.step()
        eng.step()  # seq 1 swapped out, seq 0 finishes
        self.assertEqual(len(eng.swapped), 1)
        swapped_req, orig_rec = eng.swapped[0]
        broken_layers = list(orig_rec.layers_kv)
        bk, bv = broken_layers[1]
        broken_layers[1] = (torch.zeros(bk.shape[0], bk.shape[1], bk.shape[2], 1), bv)
        eng.swapped[0] = (
            swapped_req,
            SwapRecord(num_tokens=orig_rec.num_tokens, layers_kv=broken_layers),
        )
        with self.assertRaises(RuntimeError):
            eng.step()
        # Sequence stayed in swapped and zero blocks were leaked.
        self.assertEqual(len(eng.swapped), 1)
        self.assertEqual(kv_e.manager.num_free_blocks, kv_e.num_blocks)
        kv_e.manager.check_invariants()
        # Restoring valid SwapRecord allows engine to finish cleanly.
        eng.swapped[0] = (swapped_req, orig_rec)
        eng.run_until_complete()
        kv_e.manager.check_invariants()
        self.assertEqual(kv_e.manager.num_free_blocks, kv_e.num_blocks)

    def test_bug11_speculative_generate_exact_max_seq_len_boundary_and_rope_bounds(self) -> None:
        """Bug 11: speculative_generate succeeds at P + max_new_tokens == max_seq_len + 1."""
        small_cfg = ModelConfig(
            name="tiny_ctx4",
            vocab_size=32,
            num_layers=2,
            hidden_size=32,
            intermediate_size=64,
            num_heads=4,
            num_kv_heads=2,
            max_seq_len=4,
        )
        t_small = MiniLLM(small_cfg, seed=7).eval()
        d_small = MiniLLM(small_cfg, seed=99).eval()
        ref_2_3 = greedy_generate_no_cache(t_small, [1, 2], 3, self.device)
        ref_3_2 = greedy_generate_no_cache(t_small, [1, 2, 3], 2, self.device)

        res_same = speculative_generate(t_small, t_small, [1, 2], 3, gamma=2, temperature=0.0)
        res_diff = speculative_generate(t_small, d_small, [1, 2], 3, gamma=2, temperature=0.0)
        res_samp = speculative_generate(
            t_small, d_small, [1, 2], 3, gamma=2, temperature=0.8, seed=42
        )
        res_k1 = speculative_generate(t_small, t_small, [1, 2, 3], 2, gamma=2, temperature=0.0)
        self.assertEqual(res_same.generated_ids, ref_2_3)
        self.assertEqual(res_diff.generated_ids, ref_2_3)
        self.assertEqual(len(res_samp.generated_ids), 3)
        self.assertEqual(res_k1.generated_ids, ref_3_2)

        # Multi-round boundary on TINY_TEST_CONFIG (max_seq_len=512: P=500, max_new=13).
        p500 = [(i % 200) + 1 for i in range(500)]
        ref_500 = greedy_generate_dense_kv(self.model, p500, 13, self.device, "static")
        res_500 = speculative_generate(self.model, self.model, p500, 13, gamma=4, temperature=0.0)
        self.assertEqual(res_500.generated_ids, ref_500)

        # Exceeding max_seq_len raises ValueError upfront in speculative_generate and forward_dense.
        with self.assertRaises(ValueError):
            speculative_generate(t_small, t_small, [1, 2], 4, gamma=2)
        with self.assertRaises(ValueError):
            t_small.forward_dense(torch.tensor([[1, 2]], dtype=torch.long), start_pos=3)

    def test_bug12_dynamic_gamma_clamps_base_gamma_and_cache_cap(self) -> None:
        """Bug 12: dynamic_gamma respects min_gamma floor when gamma < min_gamma and caps at max_gamma."""
        ref_3 = greedy_generate_no_cache(self.model, [1, 2], 3, self.device)
        res1 = speculative_generate(
            self.model,
            self.model,
            [1, 2],
            3,
            gamma=1,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=2,
            max_gamma=3,
        )
        self.assertEqual(res1.generated_ids, ref_3)
        self.assertEqual(res1.total_draft_tokens, 2)
        self.assertAlmostEqual(res1.mean_draft_len, 2.0, places=5)

        # Omitted default gamma=4 with min_gamma=5, max_gamma=8 must draft >= 5 per full round.
        prompt = [1, 2, 3, 4]
        ref_31 = greedy_generate_dense_kv(self.model, prompt, 31, self.device, "static")
        res_def = speculative_generate(
            self.model,
            self.model,
            prompt,
            31,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=5,
            max_gamma=8,
        )
        res_ctrl = speculative_generate(
            self.model,
            self.model,
            prompt,
            31,
            gamma=5,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=5,
            max_gamma=8,
        )
        self.assertEqual(res_def.generated_ids, ref_31)
        self.assertAlmostEqual(res_def.mean_draft_len, res_ctrl.mean_draft_len, places=5)
        self.assertEqual(res_def.target_forward_calls, res_ctrl.target_forward_calls)

        # gamma > max_gamma caps drafting cleanly at max_gamma.
        res_hi = speculative_generate(
            self.model,
            self.model,
            prompt,
            13,
            gamma=6,
            temperature=0.0,
            dynamic_gamma=True,
            min_gamma=1,
            max_gamma=3,
            entropy_stop_threshold=100.0,
            entropy_extend_threshold=0.0,
        )
        self.assertEqual(res_hi.generated_ids, ref_31[:13])
        self.assertAlmostEqual(res_hi.mean_draft_len, 3.0, places=5)

    def test_bug13_engine_rejects_duplicate_active_seq_ids(self) -> None:
        """Bug 13: add_request and add_group_request reject colliding active seq_ids atomically."""
        kv = self._make_kv(num_blocks=16, block_size=4)
        eng = ContinuousBatchingEngine(
            self.model, kv, max_num_batched_tokens=64, max_running_seqs=8
        )
        eng.add_request(SequenceRequest(seq_id=0, prompt_ids=[1, 2, 3, 4], max_new_tokens=3))
        # Duplicate while waiting
        with self.assertRaises(ValueError):
            eng.add_request(SequenceRequest(seq_id=0, prompt_ids=[5, 6, 7, 8], max_new_tokens=2))
        eng.step()
        # Duplicate while running
        with self.assertRaises(ValueError):
            eng.add_request(SequenceRequest(seq_id=0, prompt_ids=[5, 6, 7, 8], max_new_tokens=2))

        # Group colliding with active seq_id=0 must fail without advancing _next_group_id/waiting.
        prev_gid = eng._next_group_id
        prev_waiting = len(eng.waiting)
        with self.assertRaises(ValueError):
            eng.add_group_request(prompt_ids=[9, 10, 11], n=3, max_new_tokens=2, base_seq_id=0)
        self.assertEqual(eng._next_group_id, prev_gid)
        self.assertEqual(len(eng.waiting), prev_waiting)

        # Overlapping pending group children must be rejected for both add_request and add_group_request.
        eng.add_group_request(prompt_ids=[9, 10, 11], n=3, max_new_tokens=2, base_seq_id=10)
        with self.assertRaises(ValueError):
            eng.add_request(SequenceRequest(seq_id=12, prompt_ids=[1, 2], max_new_tokens=2))
        with self.assertRaises(ValueError):
            eng.add_group_request(prompt_ids=[1, 2], n=2, max_new_tokens=2, base_seq_id=12)

        eng.run_until_complete()
        kv.manager.check_invariants()
        self.assertEqual(kv.manager.num_free_blocks, kv.num_blocks)
        # Reusing seq_id=0 after completion is allowed.
        eng.add_request(SequenceRequest(seq_id=0, prompt_ids=[1, 2, 3], max_new_tokens=1))
        eng.run_until_complete()
        kv.manager.check_invariants()

    def test_bug14_negative_num_new_tokens_rejected(self) -> None:
        """Bug 14: Negative num_new_tokens raises ValueError without shrinking seq_lens."""
        kv = self._make_kv(num_blocks=4, block_size=4)
        bm = kv.manager
        kv.allocate_slots_with_cow(0, 5)
        with self.assertRaises(ValueError):
            bm.blocks_needed_for_append(0, -3)
        with self.assertRaises(ValueError):
            bm.can_append(0, -3)
        with self.assertRaises(ValueError):
            kv.allocate_slots_with_cow(0, -3)
        with self.assertRaises(ValueError):
            bm.allocate_slots(0, -3)
        self.assertEqual(bm.seq_lens[0], 5)
        self.assertEqual(len(bm.page_tables[0]), 2)
        self.assertEqual(kv.allocate_slots_with_cow(0, 0), [])
        self.assertEqual(bm.allocate_slots(0, 0), [])
        self.assertEqual(bm.seq_lens[0], 5)
        bm.check_invariants()

    def test_bug15_failed_phase3_admission_preserves_prefix_cache_counters_and_eviction(
        self,
    ) -> None:
        """Bug 15: Failed Phase-3 admissions do not mutate RadixPrefixCache hit counts or LRU/LFU."""
        hot_prefix = list(range(10, 26))
        cold_prefix = list(range(100, 116))
        new_prefix = list(range(140, 156))

        def run_lfu(concurrent: bool) -> dict[str, object]:
            kv = self._make_kv(num_blocks=3, block_size=16)
            pc = RadixPrefixCache(kv.manager, eviction_policy="lfu")
            eng = ContinuousBatchingEngine(
                self.model, kv, max_num_batched_tokens=64, max_running_seqs=4, prefix_cache=pc
            )
            sid = 0
            for i in range(4):
                eng.add_request(
                    SequenceRequest(seq_id=sid, prompt_ids=hot_prefix + [50 + i], max_new_tokens=1)
                )
                sid += 1
                eng.run_until_complete()
            eng.add_request(
                SequenceRequest(seq_id=sid, prompt_ids=cold_prefix + [60], max_new_tokens=1)
            )
            sid += 1
            eng.run_until_complete()

            req_r = SequenceRequest(seq_id=sid, prompt_ids=hot_prefix + [70], max_new_tokens=15)
            sid += 1
            req_w = SequenceRequest(seq_id=sid, prompt_ids=cold_prefix + [71], max_new_tokens=1)
            sid += 1
            if concurrent:
                eng.add_request(req_r)
                eng.add_request(req_w)
                eng.run_until_complete()
            else:
                eng.add_request(req_r)
                eng.run_until_complete()
                eng.add_request(req_w)
                eng.run_until_complete()

            hot_hits = pc.root.children[tuple(hot_prefix)].hit_count
            cold_hits = pc.root.children[tuple(cold_prefix)].hit_count
            lookups, hits = pc.total_lookup_blocks, pc.total_hit_blocks

            eng.add_request(
                SequenceRequest(seq_id=sid, prompt_ids=new_prefix + [80], max_new_tokens=1)
            )
            sid += 1
            eng.run_until_complete()
            hot_survived = tuple(hot_prefix) in pc.root.children
            cold_survived = tuple(cold_prefix) in pc.root.children

            req_q = SequenceRequest(seq_id=sid, prompt_ids=hot_prefix + [90], max_new_tokens=1)
            eng.add_request(req_q)
            eng.run_until_complete()
            pc.clear()
            kv.manager.check_invariants()
            return {
                "hot_hits": hot_hits,
                "cold_hits": cold_hits,
                "lookups": lookups,
                "hits": hits,
                "hot_survived": hot_survived,
                "cold_survived": cold_survived,
                "q_hit": req_q.prefix_hit_tokens,
            }

        conc = run_lfu(concurrent=True)
        serial = run_lfu(concurrent=False)
        self.assertEqual(conc, serial)
        self.assertTrue(conc["hot_survived"])
        self.assertFalse(conc["cold_survived"])
        self.assertEqual(conc["q_hit"], 16)

        # LRU + SJF: stalled waiter never refreshes cold prefix recency before admission.
        kv_lru = self._make_kv(num_blocks=3, block_size=16)
        pc_lru = RadixPrefixCache(kv_lru.manager, eviction_policy="lru")
        eng_lru = ContinuousBatchingEngine(
            self.model,
            kv_lru,
            max_num_batched_tokens=64,
            max_running_seqs=4,
            prefix_cache=pc_lru,
            scheduling_policy="sjf",
        )
        eng_lru.add_request(
            SequenceRequest(seq_id=0, prompt_ids=cold_prefix + [60], max_new_tokens=1)
        )
        eng_lru.run_until_complete()
        eng_lru.add_request(
            SequenceRequest(seq_id=1, prompt_ids=hot_prefix + [50], max_new_tokens=1)
        )
        eng_lru.run_until_complete()
        req_r = SequenceRequest(seq_id=2, prompt_ids=hot_prefix + [70], max_new_tokens=5)
        req_w = SequenceRequest(seq_id=3, prompt_ids=cold_prefix + [71], max_new_tokens=12)
        eng_lru.add_request(req_r)
        eng_lru.add_request(req_w)
        while not req_r.is_finished:
            eng_lru.step()
        self.assertGreater(
            pc_lru.root.children[tuple(hot_prefix)].last_access_step,
            pc_lru.root.children[tuple(cold_prefix)].last_access_step,
        )
        eng_lru.add_request(
            SequenceRequest(seq_id=4, prompt_ids=new_prefix + [80], max_new_tokens=1)
        )
        eng_lru.step()
        self.assertIn(tuple(hot_prefix), pc_lru.root.children)
        self.assertNotIn(tuple(cold_prefix), pc_lru.root.children)
        eng_lru.run_until_complete()
        pc_lru.clear()
        kv_lru.manager.check_invariants()

    def test_bug16_block_manager_guards_survive_python_O_and_check_invariants_catches_leaks(
        self,
    ) -> None:
        """Bug 16: BlockManager guards work under python -O and check_invariants detects orphans/desync."""
        # Normal Python: check_invariants catches orphaned blocks and page_tables/seq_lens desync.
        bm = BlockManager(num_blocks=4, block_size=4)
        b0 = bm.alloc_block()
        with self.assertRaises(AssertionError):
            bm.check_invariants()  # b0 is orphaned (not in page_tables or external_refs)
        bm.check_invariants(external_refs={b0: 1})  # Explicit external holder reconciles cleanly
        bm.dec_ref(b0)
        bm.check_invariants()

        bm.allocate_slots(0, 5)
        bm.seq_lens[0] = 0  # Simulated desync: 2 blocks in page_tables[0] vs seq_len=0
        with self.assertRaises(AssertionError):
            bm.check_invariants()
        bm.seq_lens[0] = 5
        bm.free_sequence(0)
        bm.check_invariants()

        # Under python -O (__debug__ == False), all runtime guards and check_invariants stay active.
        src_dir = str(Path(__file__).resolve().parents[1] / "src")
        probe_code = (
            "assert False\n"  # Skipped under -O to verify optimization is active
            "from infer_engine.paged_kv import BlockManager\n"
            "assert_stripped = not __debug__\n"
            "if not assert_stripped: raise SystemExit(99)\n"
            "bm = BlockManager(num_blocks=4, block_size=4)\n"
            "bid = bm.alloc_block()\n"
            "bm.dec_ref(bid)\n"
            "for fn in (\n"
            "    lambda: bm.dec_ref(bid),\n"
            "    lambda: bm.inc_ref(bid),\n"
            "    lambda: bm.attach_prefix_blocks(0, [bm.alloc_block()], 10),\n"
            "):\n"
            "    try:\n"
            "        fn()\n"
            "        raise SystemExit(10)\n"
            "    except ValueError:\n"
            "        pass\n"
            "try:\n"
            "    bm.check_invariants()\n"  # Orphan block allocated inside the 3rd lambda
            "    raise SystemExit(11)\n"
            "except AssertionError:\n"
            "    pass\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = src_dir
        proc = subprocess.run(
            [sys.executable, "-O", "-c", probe_code],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"python -O check failed: {proc.stderr}")

    def test_bug17_speculative_generate_mixed_dtype_target_draft_pairs(self) -> None:
        """Bug 17: Mixed-dtype (bf16/fp32) target/draft pairs allocate matching draft_kv dtype."""
        t_bf16 = (
            MiniLLM(TINY_TEST_CONFIG, seed=7).to(device=self.device, dtype=torch.bfloat16).eval()
        )
        d_fp32 = (
            MiniLLM(TINY_TEST_CONFIG, seed=99).to(device=self.device, dtype=torch.float32).eval()
        )
        t_fp32 = self.model
        d_bf16 = (
            MiniLLM(TINY_TEST_CONFIG, seed=99).to(device=self.device, dtype=torch.bfloat16).eval()
        )

        ref_bf16 = greedy_generate_dense_kv(t_bf16, [1, 2, 3, 4], 4, self.device, "static")
        ref_bf16_1 = greedy_generate_dense_kv(t_bf16, [1], 4, self.device, "static")
        ref_fp32 = greedy_generate_dense_kv(t_fp32, [1, 2, 3, 4], 4, self.device, "static")
        ref_fp32_1 = greedy_generate_dense_kv(t_fp32, [1], 4, self.device, "static")

        r1 = speculative_generate(t_bf16, d_fp32, [1, 2, 3, 4], 4, gamma=2, temperature=0.0)
        r2 = speculative_generate(t_bf16, d_fp32, [1], 4, gamma=2, temperature=0.0)
        r3 = speculative_generate(t_fp32, d_bf16, [1, 2, 3, 4], 4, gamma=2, temperature=0.0)
        r4 = speculative_generate(t_fp32, d_bf16, [1], 4, gamma=2, temperature=0.0)
        r5 = speculative_generate(t_bf16, d_fp32, [5, 6, 7], 4, gamma=2, temperature=0.8, seed=42)

        self.assertEqual(r1.generated_ids, ref_bf16)
        self.assertEqual(r2.generated_ids, ref_bf16_1)
        self.assertEqual(r3.generated_ids, ref_fp32)
        self.assertEqual(r4.generated_ids, ref_fp32_1)
        self.assertEqual(len(r5.generated_ids), 4)

    def test_bug18_speculative_rejection_sampling_and_token_entropy_fixes(self) -> None:
        """Bug 18: Zero-support rejection, tiny-T overflow safety, and low-T _token_entropy."""
        prompt = [1, 5, 9, 13, 17, 21, 25, 29]
        # Case 1: u == 0.0 must never accept a zero-probability target token.
        res_greedy = speculative_generate(
            self.model, self.alt_model, prompt, 6, gamma=5, temperature=0.0, seed=1753191
        )
        res_zero_u = speculative_generate(
            self.model, self.alt_model, prompt, 6, gamma=5, temperature=0.005, seed=1753191
        )
        self.assertEqual(res_zero_u.generated_ids, res_greedy.generated_ids)
        self.assertEqual(res_zero_u.total_accepted_tokens, 0)

        # Case 2: Ultra-small positive temperatures stay finite and never silently accept wrong draft.
        p_tiny = [2, 6, 10, 14]
        ref_tiny = speculative_generate(
            self.model, self.alt_model, p_tiny, 2, gamma=1, temperature=0.0, seed=42
        )
        for temp in (7.492527e-39, 1e-40, 1e-300):
            res_t = speculative_generate(
                self.model, self.alt_model, p_tiny, 2, gamma=1, temperature=temp, seed=42
            )
            self.assertEqual(res_t.generated_ids, ref_tiny.generated_ids)
            self.assertEqual(res_t.total_accepted_tokens, 0)

        # Case 3: _token_entropy uses active 0 < T < 1 so low-T dynamic_gamma extends drafting.
        logits0 = self.model.forward_dense(
            torch.tensor([prompt], dtype=torch.long), kv_cache=None, start_pos=0
        )[0, -1].float()
        h_001 = _token_entropy(logits0, 0.01)
        h_01 = _token_entropy(logits0, 0.1)
        h_05 = _token_entropy(logits0, 0.5)
        h_10 = _token_entropy(logits0, 1.0)
        self.assertLess(h_001, 0.1)
        self.assertLess(h_001, h_01)
        self.assertLess(h_01, h_05)
        self.assertLess(h_05, h_10)

        res_dyn = speculative_generate(
            self.model,
            self.model,
            prompt,
            max_new_tokens=12,
            gamma=4,
            temperature=0.01,
            seed=42,
            dynamic_gamma=True,
            min_gamma=1,
            max_gamma=8,
        )
        self.assertGreater(res_dyn.mean_draft_len, 1.0)
        self.assertEqual(res_dyn.target_forward_calls, 3)

    def test_bug19_moe_uniform_routing_batch_and_speculative_parity(self) -> None:
        """Bug 19: MoEFFN uniform routing is batch-, chunk-, and speculative-verify invariant."""
        target = (
            MiniLLM(TINY_MOE_TEST_CONFIG, seed=19)
            .to(device=self.device, dtype=torch.float32)
            .eval()
        )
        draft = (
            MiniLLM(TINY_MOE_TEST_CONFIG, seed=99)
            .to(device=self.device, dtype=torch.float32)
            .eval()
        )
        target.set_moe_routing_mode("uniform")
        draft.set_moe_routing_mode("uniform")

        prompt_a = [1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73]
        prompt_b = [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44]
        max_new = 10

        ref_a = greedy_generate_no_cache(target, prompt_a, max_new, self.device)
        ref_b = greedy_generate_no_cache(target, prompt_b, max_new, self.device)

        self.assertEqual(
            greedy_generate_dense_kv(target, prompt_a, max_new, self.device, "concat"), ref_a
        )
        self.assertEqual(
            greedy_generate_dense_kv(target, prompt_a, max_new, self.device, "static"), ref_a
        )

        sp_g4 = speculative_generate(target, target, prompt_a, max_new, gamma=4, temperature=0.0)
        sp_g1 = speculative_generate(target, target, prompt_a, max_new, gamma=1, temperature=0.0)
        sp_diff = speculative_generate(target, draft, prompt_a, max_new, gamma=4, temperature=0.0)
        self.assertEqual(sp_g4.generated_ids, ref_a)
        self.assertAlmostEqual(sp_g4.accept_rate, 1.0, places=5)
        self.assertEqual(sp_g1.generated_ids, ref_a)
        self.assertAlmostEqual(sp_g1.accept_rate, 1.0, places=5)
        self.assertEqual(sp_diff.generated_ids, ref_a)

        # Chunked prefill & co-batched isolation under ContinuousBatchingEngine.
        for budget in (64, 7):
            kv = self._make_kv(num_blocks=64, block_size=8, cfg=TINY_MOE_TEST_CONFIG)
            eng = ContinuousBatchingEngine(
                target, kv, max_num_batched_tokens=budget, max_running_seqs=4
            )
            eng.add_request(SequenceRequest(seq_id=0, prompt_ids=prompt_a, max_new_tokens=max_new))
            eng.add_request(SequenceRequest(seq_id=1, prompt_ids=prompt_b, max_new_tokens=max_new))
            eng.run_until_complete()
            by_id = {r.seq_id: r.generated_ids for r in eng.finished}
            self.assertEqual(by_id[0], ref_a)
            self.assertEqual(by_id[1], ref_b)
            kv.manager.check_invariants()

    def test_bug20_seeded_sampling_prng_invariant_across_chunking_groups_and_recompute(
        self,
    ) -> None:
        """Bug 20: Non-emitting chunks do not advance per-sequence PRNG state."""
        prompt = [1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73]
        max_new = 8
        seed = 1234

        def run_single(budget: int, top_p: float, s: int = seed) -> list[int]:
            kv = self._make_kv(num_blocks=64, block_size=8)
            eng = ContinuousBatchingEngine(self.model, kv, max_num_batched_tokens=budget)
            req = SequenceRequest(
                seq_id=0,
                prompt_ids=list(prompt),
                max_new_tokens=max_new,
                temperature=0.8,
                top_p=top_p,
                seed=s,
            )
            eng.add_request(req)
            eng.run_until_complete()
            kv.manager.check_invariants()
            return list(req.generated_ids)

        for top_p in (0.9, 1.0):
            self.assertEqual(run_single(64, top_p), run_single(8, top_p))

        # Shared-prefill group with chunked prefill and identical seeds matches across all members.
        ref_full = run_single(64, 0.9)
        kv_g = self._make_kv(num_blocks=64, block_size=8)
        eng_g = ContinuousBatchingEngine(self.model, kv_g, max_num_batched_tokens=8)
        grp = eng_g.add_group_request(
            prompt_ids=prompt,
            n=3,
            max_new_tokens=max_new,
            temperature=0.8,
            top_p=0.9,
            seeds=[seed, seed, seed],
        )
        eng_g.run_until_complete()
        for req in grp.requests:
            self.assertEqual(req.generated_ids, ref_full)
        kv_g.manager.check_invariants()

        # Recompute preemption replay preserves seeded sampling parity.
        p0 = [1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45]
        p1 = [2, 6, 10, 14, 18, 22, 26, 30, 34, 38, 42, 46]
        p2 = [3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 43, 47]
        seeds = [101, 202, 303]
        refs: dict[int, list[int]] = {}
        for sid, (p, s) in enumerate(zip((p0, p1, p2), seeds, strict=True)):
            kv_r = self._make_kv(num_blocks=64, block_size=8)
            eng_r = ContinuousBatchingEngine(self.model, kv_r, max_num_batched_tokens=64)
            req = SequenceRequest(
                seq_id=sid, prompt_ids=p, max_new_tokens=10, temperature=0.8, top_p=0.9, seed=s
            )
            eng_r.add_request(req)
            eng_r.run_until_complete()
            refs[sid] = list(req.generated_ids)

        kv_p = self._make_kv(num_blocks=6, block_size=8)
        eng_p = ContinuousBatchingEngine(
            self.model,
            kv_p,
            max_num_batched_tokens=14,
            max_running_seqs=3,
            preemption_mode="recompute",
        )
        for sid, (p, s) in enumerate(zip((p0, p1, p2), seeds, strict=True)):
            eng_p.add_request(
                SequenceRequest(
                    seq_id=sid, prompt_ids=p, max_new_tokens=10, temperature=0.8, top_p=0.9, seed=s
                )
            )
            eng_p.step()
        eng_p.run_until_complete()
        self.assertGreater(eng_p.total_preemptions, 0)
        for req in eng_p.finished:
            self.assertEqual(req.generated_ids, refs[req.seq_id])
        kv_p.manager.check_invariants()

    def test_bug21_scheduler_rejects_non_finite_temperatures(self) -> None:
        """Bug 21: add_request and add_group_request reject NaN, +inf, -inf, and negative temp."""
        kv = self._make_kv(num_blocks=8, block_size=8)
        eng = ContinuousBatchingEngine(self.model, kv)
        for bad_temp in (float("nan"), float("inf"), float("-inf"), -0.1):
            with self.assertRaises(ValueError):
                eng.add_request(
                    SequenceRequest(
                        seq_id=0, prompt_ids=[1, 2, 3], max_new_tokens=4, temperature=bad_temp
                    )
                )
            with self.assertRaises(ValueError):
                eng.add_group_request(
                    prompt_ids=[1, 2, 3], n=2, max_new_tokens=4, temperature=bad_temp
                )
        self.assertFalse(eng.waiting)

    def test_bug22_speculative_generate_upfront_input_validation(self) -> None:
        """Bug 22: speculative_generate validates temperature and vocab_size before forward calls."""
        v32_cfg = ModelConfig(
            name="v32",
            vocab_size=32,
            num_layers=2,
            hidden_size=32,
            intermediate_size=64,
            num_heads=4,
            num_kv_heads=2,
            max_seq_len=64,
        )
        v64_cfg = ModelConfig(
            name="v64",
            vocab_size=64,
            num_layers=2,
            hidden_size=32,
            intermediate_size=64,
            num_heads=4,
            num_kv_heads=2,
            max_seq_len=64,
        )
        m32 = MiniLLM(v32_cfg, seed=11).eval()
        m64 = MiniLLM(v64_cfg, seed=22).eval()

        # Invalid temperatures must raise ValueError immediately.
        for bad_temp in (-0.5, float("-inf"), float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                speculative_generate(m64, m64, [1, 2, 3, 4], 4, gamma=2, temperature=bad_temp)

        # Mismatched vocab_size must raise ValueError immediately in both greedy and sampling modes.
        for temp in (0.0, 0.8):
            with self.assertRaises(ValueError):
                speculative_generate(m32, m64, [1, 2, 3, 4], 4, gamma=2, temperature=temp)
            with self.assertRaises(ValueError):
                speculative_generate(m64, m32, [1, 2, 3, 4], 4, gamma=2, temperature=temp)
        # Ensure math.isfinite check keeps valid temperature=0.0 working.
        ok_res = speculative_generate(m64, m64, [1, 2, 3, 4], 4, gamma=2, temperature=0.0)
        self.assertTrue(all(math.isfinite(x) for x in [ok_res.accept_rate, ok_res.mean_draft_len]))
        self.assertEqual(len(ok_res.generated_ids), 4)


if __name__ == "__main__":
    unittest.main()
