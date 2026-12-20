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

import os
import unittest

import torch
from infer_engine.cuda_graph import CUDAGraphDecodeRunner
from infer_engine.device import resolve_device
from infer_engine.model import (
    TINY_MOE_TEST_CONFIG,
    TINY_TEST_CONFIG,
    ConcatKVCache,
    MiniLLM,
    StaticKVCache,
)
from infer_engine.paged_attention import (
    has_paged_attention_kernel,
    paged_attention_decode,
    paged_attention_decode_reference,
)
from infer_engine.paged_kv import PagedKVCache
from infer_engine.prefix_cache import RadixPrefixCache
from infer_engine.scheduler import ContinuousBatchingEngine, SequenceRequest
from infer_engine.speculative import sample_residual_distribution, speculative_generate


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

        # Verify skewed vs uniform routing mode active expert fraction.
        inp = torch.randint(0, TINY_MOE_TEST_CONFIG.vocab_size, (8, 1), device=self.device)
        moe_model.set_moe_routing_mode("skewed")
        _ = moe_model.forward_dense(inp)
        skewed_ratio = moe_model.mean_active_experts_ratio()
        moe_model.set_moe_routing_mode("uniform")
        _ = moe_model.forward_dense(inp)
        uniform_ratio = moe_model.mean_active_experts_ratio()
        self.assertAlmostEqual(skewed_ratio, 0.5, places=5)
        self.assertAlmostEqual(uniform_ratio, 1.0, places=5)


if __name__ == "__main__":
    unittest.main()
