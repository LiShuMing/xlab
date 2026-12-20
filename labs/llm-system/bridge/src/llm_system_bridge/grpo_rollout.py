"""GRPO / Pass@k Rollout Engine powered by infer-engine on real reasoning-lab Qwen3 models.

Brings all Phase 2 & Phase 3 serving mechanisms directly to real Qwen3-0.6B (+ LoRA) rollouts:
  - Shared Prompt Prefill + True Tail-Block Copy-on-Write Fork (`add_group_request`)
  - Cross-Prompt Radix Prefix Cache (LFU / LRU) for shared chat & task templates
  - Zero-copy Metal MSL / Triton PagedAttention Decode Kernel (eliminating torch.cat KV)
  - GPU-fused `logprob / entropy / top-k confidence` telemetry & optional early-abort pruning
  - Drop-in `reasoning_lab.generation.Sample` output compatible with GRPO policy scoring
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import torch
from infer_engine.device import synchronize
from infer_engine.paged_kv import PagedKVCache
from infer_engine.prefix_cache import RadixPrefixCache
from infer_engine.scheduler import ContinuousBatchingEngine, SequenceRequest
from reasoning_lab.generation import Sample
from reasoning_lab.model import Qwen3

from llm_system_bridge.qwen3_adapter import Qwen3PagedAdapter


@dataclass(frozen=True)
class RolloutBatchMetrics:
    """Serving & memory telemetry collected over a rollout batch."""

    num_prompts: int
    group_size: int
    total_trajectories: int
    total_prefill_tokens: int
    total_generated_tokens: int
    peak_kv_blocks: int
    cow_copies: int
    prefix_cache_hit_tokens: int
    prefix_cache_hit_rate: float
    aborted_low_conf: int
    eos_finished: int
    wall_ms: float
    gen_tok_per_s: float
    cuda_graph_captures: int = 0
    cuda_graph_replays: int = 0


def _request_to_sample(req: SequenceRequest, started_s: float, device: torch.device) -> Sample:
    """Convert a finished `SequenceRequest` into a `reasoning_lab.generation.Sample`."""
    token_seconds: list[float] = []
    if req.generated_ids:
        t = max(0.0, req.first_token_time_s - started_s)
        token_seconds.append(t)
        for delta_ms in req.itl_ms:
            t += delta_ms / 1000.0
            token_seconds.append(t)
    log_probs = torch.tensor(req.token_logprobs, device=device, dtype=torch.float32)
    reason = req.finish_reason or "max_tokens"
    return Sample(
        token_ids=list(req.generated_ids),
        log_probs=log_probs,
        finish_reason=reason,
        token_seconds=token_seconds,
    )


class PagedRolloutEngine:
    """Reusable serving-backed rollout engine for real Qwen3 (+ LoRA) GRPO & Pass@k."""

    def __init__(
        self,
        qwen3: Qwen3,
        *,
        num_kv_blocks: int = 512,
        block_size: int = 16,
        max_seq_len: int = 4096,
        max_num_batched_tokens: int = 512,
        max_running_seqs: int = 64,
        enable_prefix_cache: bool = True,
        eviction_policy: str = "lfu",
        scheduling_policy: str = "fifo",
        use_paged_attention_kernel: bool = True,
        use_cuda_graph: bool | None = None,
    ) -> None:
        self.qwen3 = qwen3
        param = next(qwen3.parameters())
        self.device = param.device
        self.dtype = param.dtype
        enable_cuda_graph = (
            (self.device.type == "cuda" and use_paged_attention_kernel)
            if use_cuda_graph is None
            else bool(use_cuda_graph and self.device.type == "cuda" and use_paged_attention_kernel)
        )
        self.use_cuda_graph = enable_cuda_graph
        self.adapter = Qwen3PagedAdapter(
            qwen3,
            max_seq_len=max_seq_len,
            use_paged_attention_kernel=use_paged_attention_kernel,
            use_cuda_graph=enable_cuda_graph,
        )
        self.paged_kv = PagedKVCache(
            num_layers=self.adapter.cfg.num_layers,
            num_blocks=num_kv_blocks,
            num_kv_heads=self.adapter.cfg.num_kv_heads,
            block_size=block_size,
            head_dim=self.adapter.cfg.head_dim,
            device=self.device,
            dtype=self.dtype,
            extra_scratch_block=enable_cuda_graph,
        )
        self.prefix_cache: RadixPrefixCache | None = (
            RadixPrefixCache(self.paged_kv.manager, eviction_policy=eviction_policy)
            if enable_prefix_cache
            else None
        )
        self.engine = ContinuousBatchingEngine(
            model=self.adapter,
            paged_kv=self.paged_kv,
            max_num_batched_tokens=max_num_batched_tokens,
            max_running_seqs=max_running_seqs,
            prefix_cache=self.prefix_cache,
            scheduling_policy=scheduling_policy,
        )

    def warmup_cuda_graphs(self, batch_sizes: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64)) -> None:
        """Pre-capture CUDA Graph decode buckets outside timed rollouts."""
        self.adapter.warmup_cuda_graphs(self.paged_kv, batch_sizes=batch_sizes)

    def invalidate_cuda_graphs(self) -> None:
        """Drop captured CUDA Graphs if model storage addresses are replaced."""
        self.adapter.invalidate_cuda_graphs()

    def invalidate_prefix_cache(self) -> None:
        """Clear cached KV prefixes (call after LoRA weights are updated in GRPO training)."""
        if self.prefix_cache is not None:
            self.prefix_cache.evict(self.paged_kv.manager.num_blocks)
            self.paged_kv.manager.check_invariants()

    @torch.no_grad()
    def rollout_batch(
        self,
        prompts: list[list[int]],
        group_size: int,
        max_new_tokens: int,
        *,
        temperature: float = 0.7,
        top_p: float = 1.0,
        eos_id: int | None = None,
        seeds_per_prompt: list[list[int]] | None = None,
        min_step_conf_threshold: float | None = None,
        conf_top_k: int = 5,
        conf_window_size: int = 16,
    ) -> tuple[list[list[Sample]], RolloutBatchMetrics]:
        """Run `len(prompts) * group_size` trajectories concurrently with COW Fork + RadixCache."""
        if not prompts or group_size < 1 or max_new_tokens < 1:
            raise ValueError("prompts must be non-empty; group_size and max_new_tokens >= 1")
        if seeds_per_prompt is not None and len(seeds_per_prompt) != len(prompts):
            raise ValueError("seeds_per_prompt length must match prompts")

        was_training = self.qwen3.training
        self.qwen3.eval()
        try:
            prefill_before = self.engine.total_prefill_tokens
            gen_before = self.engine.total_generated_tokens
            abort_before = self.engine.total_aborted_low_conf
            cow_before = self.paged_kv.manager.total_cow_copies
            hit_before = self.prefix_cache.total_hit_blocks if self.prefix_cache else 0
            lookup_before = self.prefix_cache.total_lookup_blocks if self.prefix_cache else 0
            cg_cap_before = self.adapter.cuda_graph_captures
            cg_rep_before = self.adapter.cuda_graph_replays
            self.engine.peak_used_blocks = self.paged_kv.manager.num_used_blocks

            synchronize(self.device)
            started_s = time.perf_counter()
            groups = []
            for idx, prompt in enumerate(prompts):
                seeds = None if seeds_per_prompt is None else seeds_per_prompt[idx]
                grp = self.engine.add_group_request(
                    prompt_ids=prompt,
                    n=group_size,
                    max_new_tokens=max_new_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    seeds=seeds,
                    eos_token_id=eos_id,
                    record_token_metrics=True,
                    conf_top_k=conf_top_k,
                    min_step_conf_threshold=min_step_conf_threshold,
                    conf_window_size=conf_window_size,
                )
                groups.append(grp)
                # Prefix-aware priming: let prompt 0 finish prefill and populate RadixPrefixCache
                # before admitting prompts 1..N so shared task/chat prefixes hit immediately.
                if (
                    idx == 0
                    and len(prompts) > 1
                    and self.prefix_cache is not None
                    and min_step_conf_threshold is None
                ):
                    while not grp.requests[0].is_prefill_done:
                        self.engine.step()

            self.engine.run_until_complete()
            synchronize(self.device)
            wall_ms = (time.perf_counter() - started_s) * 1000.0
            self.paged_kv.manager.check_invariants()

            samples_by_prompt: list[list[Sample]] = []
            eos_finished = 0
            for grp in groups:
                grp_samples: list[Sample] = []
                for req in grp.requests:
                    s = _request_to_sample(req, started_s, self.device)
                    if s.finish_reason == "eos":
                        eos_finished += 1
                    grp_samples.append(s)
                samples_by_prompt.append(grp_samples)

            prefill_delta = self.engine.total_prefill_tokens - prefill_before
            gen_delta = self.engine.total_generated_tokens - gen_before
            abort_delta = self.engine.total_aborted_low_conf - abort_before
            cow_delta = self.paged_kv.manager.total_cow_copies - cow_before
            hit_blocks = (
                (self.prefix_cache.total_hit_blocks - hit_before) if self.prefix_cache else 0
            )
            lookup_blocks = (
                (self.prefix_cache.total_lookup_blocks - lookup_before) if self.prefix_cache else 0
            )
            hit_tokens = hit_blocks * self.paged_kv.block_size
            metrics = RolloutBatchMetrics(
                num_prompts=len(prompts),
                group_size=group_size,
                total_trajectories=len(prompts) * group_size,
                total_prefill_tokens=prefill_delta,
                total_generated_tokens=gen_delta,
                peak_kv_blocks=self.engine.peak_used_blocks,
                cow_copies=cow_delta,
                prefix_cache_hit_tokens=hit_tokens,
                prefix_cache_hit_rate=(hit_blocks / lookup_blocks) if lookup_blocks > 0 else 0.0,
                aborted_low_conf=abort_delta,
                eos_finished=eos_finished,
                wall_ms=round(wall_ms, 2),
                gen_tok_per_s=round(gen_delta / max(wall_ms / 1000.0, 1e-6), 1),
                cuda_graph_captures=self.adapter.cuda_graph_captures - cg_cap_before,
                cuda_graph_replays=self.adapter.cuda_graph_replays - cg_rep_before,
            )
            return samples_by_prompt, metrics
        finally:
            self.qwen3.train(was_training)

    def rollout_group(
        self,
        prompt_ids: list[int],
        group_size: int,
        max_new_tokens: int,
        *,
        temperature: float = 0.7,
        top_p: float = 1.0,
        eos_id: int | None = None,
        seeds: list[int] | None = None,
        min_step_conf_threshold: float | None = None,
        conf_top_k: int = 5,
        conf_window_size: int = 16,
    ) -> tuple[list[Sample], RolloutBatchMetrics]:
        """Convenience wrapper for a single prompt's `group_size` rollouts."""
        seeds_arg = None if seeds is None else [seeds]
        batches, metrics = self.rollout_batch(
            [prompt_ids],
            group_size,
            max_new_tokens,
            temperature=temperature,
            top_p=top_p,
            eos_id=eos_id,
            seeds_per_prompt=seeds_arg,
            min_step_conf_threshold=min_step_conf_threshold,
            conf_top_k=conf_top_k,
            conf_window_size=conf_window_size,
        )
        return batches[0], metrics


def _build_paged_rollout_engine(model: Qwen3, cfg) -> PagedRolloutEngine:
    max_running = max(32, cfg.rollout_prompt_batch_size * cfg.group_size)
    max_batched = max(512, cfg.rollout_prompt_batch_size * (cfg.max_length // 2))
    return PagedRolloutEngine(
        model,
        num_kv_blocks=cfg.rollout_kv_blocks,
        block_size=16,
        max_seq_len=cfg.max_length,
        max_num_batched_tokens=max_batched,
        max_running_seqs=max_running,
        enable_prefix_cache=True,
        eviction_policy="lfu",
    )


def register_with_training() -> None:
    """Register the `paged` rollout engine into `reasoning_lab.training` (top-down DI)."""
    from reasoning_lab.training import register_rollout_backend

    register_rollout_backend("paged", _build_paged_rollout_engine)


register_with_training()
