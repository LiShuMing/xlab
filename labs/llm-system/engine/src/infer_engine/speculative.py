"""M2.4 & M3.1: Lossless Speculative Decoding with Entropy-Adaptive Dynamic Gamma.

Uses a small Draft model to propose tokens autoregressively, then verifies all
proposed tokens in a SINGLE batched forward pass of the Target model.
  - Greedy mode (`temperature == 0`): accepts longest matching prefix + 1 bonus token.
  - Sampling mode (`temperature > 0`): exact rejection sampling with adjusted residual
    distribution `norm(max(0, p_target - p_draft))`, mathematically guaranteed to match
    sampling directly from the Target distribution!
  - M3.1 improvements:
    1. Merges the full-accept draft catch-up token into the next draft step via a 2-token
       `draft_pending_tokens` batch, eliminating one redundant draft forward launch.
    2. Optional entropy-gated dynamic gamma (`dynamic_gamma=True`): stops drafting early
       on high-entropy branching tokens and extends up to `max_gamma` on low-entropy spans.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import torch
import torch.nn.functional as F

from infer_engine.device import synchronize
from infer_engine.model import MiniLLM, StaticKVCache


@dataclass(frozen=True)
class SpeculativeResult:
    generated_ids: list[int]
    total_draft_tokens: int
    total_accepted_tokens: int
    target_forward_calls: int
    accept_rate: float
    mean_tokens_per_target_step: float
    wall_ms: float
    mean_draft_len: float = 0.0
    draft_forward_calls: int = 0


def sample_residual_distribution(
    p_target: torch.Tensor,
    p_draft: torch.Tensor,
    generator: torch.Generator | None = None,
) -> int:
    """Sample from normalized max(0, p_target - p_draft) for lossless rejection sampling."""
    diff = torch.clamp(p_target - p_draft, min=0.0)
    total = diff.sum()
    probs = p_target if total.item() <= 1e-12 else diff / total
    return int(torch.multinomial(probs, num_samples=1, generator=generator).item())


def _temperature_softmax(logits_f32: torch.Tensor, temperature: float) -> torch.Tensor:
    """Overflow-safe FP32 softmax over shifted logits for any finite `temperature > 0`."""
    logits = logits_f32.float()
    max_val = logits.max(dim=-1, keepdim=True).values
    if temperature <= torch.finfo(torch.float32).tiny:
        # Subnormal/tiny temperature collapses onto argmax (uniform over exact ties) without NaN.
        is_max = (logits == max_val).float()
        return is_max / is_max.sum(dim=-1, keepdim=True)
    shifted = logits - max_val
    return F.softmax(shifted / temperature, dim=-1)


def _token_entropy(logits_f32: torch.Tensor, temperature: float) -> float:
    """Compute Shannon entropy H(p) = -sum(p * log(p + eps)) for a 1-D logit vector."""
    eff_temp = temperature if temperature > 0.0 else 1.0
    probs = _temperature_softmax(logits_f32, eff_temp)
    return max(0.0, float(-(probs * torch.log(probs + 1e-12)).sum().item()))


@torch.no_grad()
def speculative_generate(
    target_model: MiniLLM,
    draft_model: MiniLLM,
    prompt_ids: list[int],
    max_new_tokens: int,
    *,
    gamma: int = 4,
    temperature: float = 0.0,
    seed: int = 42,
    dynamic_gamma: bool = False,
    min_gamma: int = 1,
    max_gamma: int = 8,
    entropy_stop_threshold: float | None = None,
    entropy_extend_threshold: float | None = None,
) -> SpeculativeResult:
    """Run Speculative Decoding with Static KV caches for both Draft and Target models."""
    if not prompt_ids or max_new_tokens < 1:
        raise ValueError("prompt_ids must be non-empty and max_new_tokens >= 1")
    if gamma < 1 or min_gamma < 1 or max_gamma < min_gamma:
        raise ValueError("Invalid gamma / min_gamma / max_gamma configuration")
    if not (math.isfinite(temperature) and temperature >= 0.0):
        raise ValueError("temperature must be finite and >= 0")
    if target_model.cfg.vocab_size != draft_model.cfg.vocab_size:
        raise ValueError(
            "target_model and draft_model must have matching vocab_size "
            f"({target_model.cfg.vocab_size} != {draft_model.cfg.vocab_size})"
        )
    max_cached_tokens = len(prompt_ids) + max_new_tokens - 1
    max_supported_len = min(target_model.cfg.max_seq_len, draft_model.cfg.max_seq_len)
    if max_cached_tokens > max_supported_len:
        raise ValueError(
            f"Prompt + max_new_tokens - 1 ({max_cached_tokens}) exceeds model "
            f"max_seq_len ({max_supported_len})"
        )

    stop_threshold = 0.672 if entropy_stop_threshold is None else entropy_stop_threshold
    extend_threshold = 0.1 if entropy_extend_threshold is None else entropy_extend_threshold
    base_gamma = min(max(gamma, min_gamma), max_gamma) if dynamic_gamma else gamma
    effective_max_gamma = max_gamma if dynamic_gamma else gamma

    target_param = next(target_model.parameters())
    draft_param = next(draft_model.parameters())
    device = target_param.device
    if draft_param.device != device:
        raise ValueError(
            f"target_model ({device}) and draft_model ({draft_param.device}) "
            "must reside on the same device"
        )
    target_dtype = target_param.dtype
    draft_dtype = draft_param.dtype
    max_len = len(prompt_ids) + max_new_tokens + effective_max_gamma + 4

    target_kv = StaticKVCache(
        target_model.cfg.num_layers,
        1,
        target_model.cfg.num_kv_heads,
        max_len,
        target_model.cfg.head_dim,
        device=device,
        dtype=target_dtype,
    )
    draft_kv = StaticKVCache(
        draft_model.cfg.num_layers,
        1,
        draft_model.cfg.num_kv_heads,
        max_len,
        draft_model.cfg.head_dim,
        device=device,
        dtype=draft_dtype,
    )

    gen = torch.Generator(device=device)
    gen.manual_seed(seed)

    synchronize(device)
    t0 = time.perf_counter()
    prompt_tensor = torch.tensor([prompt_ids], device=device, dtype=torch.long)

    # Prefill both models on the prompt.
    target_logits = target_model.forward_dense(prompt_tensor, target_kv, start_pos=0)
    _ = draft_model.forward_dense(prompt_tensor, draft_kv, start_pos=0)
    target_pos = len(prompt_ids)
    draft_pos = len(prompt_ids)

    # Emit the first token directly from Target prefill logits.
    if temperature <= 0.0:
        first_tok = int(torch.argmax(target_logits[0, -1]).item())
    else:
        probs = _temperature_softmax(target_logits[0, -1], temperature)
        first_tok = int(torch.multinomial(probs, num_samples=1, generator=gen).item())

    generated: list[int] = [first_tok]
    target_calls = 1
    draft_calls = 1  # prompt prefill
    total_draft = 0
    total_accepted = 0
    draft_rounds = 0

    # Pending tokens not yet written into draft_kv:
    # - Normal / after rejection: [last_accepted_or_bonus_token]
    # - After full acceptance:    [last_accepted_draft_token, bonus_token]
    # Merged into a single forward_dense call on the next draft step 0, avoiding an extra launch.
    draft_pending_tokens: list[int] = [first_tok]

    while len(generated) < max_new_tokens:
        remaining = max_new_tokens - len(generated)
        draft_rounds += 1
        step_cap = min(max_gamma if dynamic_gamma else gamma, remaining)

        # 1. Draft proposes up to step_cap tokens autoregressively.
        draft_tokens: list[int] = []
        draft_probs_list: list[torch.Tensor] = []
        cur_batch: list[int] = draft_pending_tokens
        for step_idx in range(step_cap):
            inp = torch.tensor([cur_batch], device=device, dtype=torch.long)
            d_logits = draft_model.forward_dense(inp, draft_kv, start_pos=draft_pos)[0, -1].float()
            draft_pos += len(cur_batch)
            draft_calls += 1

            if temperature <= 0.0:
                next_d = int(torch.argmax(d_logits).item())
                d_prob = F.one_hot(
                    torch.tensor(next_d, device=device), num_classes=d_logits.shape[-1]
                ).float()
            else:
                d_prob = _temperature_softmax(d_logits, temperature)
                next_d = int(torch.multinomial(d_prob, num_samples=1, generator=gen).item())
            draft_tokens.append(next_d)
            draft_probs_list.append(d_prob)
            cur_batch = [next_d]

            if dynamic_gamma:
                proposed = step_idx + 1
                entropy = _token_entropy(d_logits, temperature)
                if proposed >= min_gamma and entropy > stop_threshold:
                    break
                if proposed >= base_gamma and entropy >= extend_threshold:
                    break

        k_steps = len(draft_tokens)
        total_draft += k_steps

        # 2. Target verifies proposed draft tokens in ONE batched pass. Omit the trailing draft
        # token when k_steps == remaining because no bonus token is needed after full acceptance,
        # keeping positions <= max_seq_len - 1 at the exact context boundary.
        verify_ids = [generated[-1]] + (draft_tokens[:-1] if k_steps == remaining else draft_tokens)
        verify_tensor = torch.tensor([verify_ids], device=device, dtype=torch.long)
        t_logits_all = target_model.forward_dense(verify_tensor, target_kv, start_pos=target_pos)[
            0
        ].float()
        target_calls += 1

        # 3. Accept / Reject loop (exact Leviathan et al. rule).
        accepted = 0
        bonus_token: int | None = None
        for i in range(k_steps):
            cand = draft_tokens[i]
            t_logits = t_logits_all[i]
            if temperature <= 0.0:
                t_best = int(torch.argmax(t_logits).item())
                if cand == t_best:
                    accepted += 1
                else:
                    bonus_token = t_best
                    break
            else:
                p_t = _temperature_softmax(t_logits, temperature)
                if not torch.isfinite(p_t).all():
                    raise RuntimeError("Non-finite target probability distribution in verification")
                p_d = draft_probs_list[i]
                pt_c = float(p_t[cand].item())
                pd_c = float(p_d[cand].item())
                u = float(torch.rand((), device=device, generator=gen).item())
                if pt_c > 0.0 and (pt_c >= pd_c or u * pd_c < pt_c):
                    accepted += 1
                else:
                    bonus_token = sample_residual_distribution(p_t, p_d, generator=gen)
                    break

        total_accepted += accepted
        generated.extend(draft_tokens[:accepted])

        # 4. Emit bonus token and update logical KV positions without redundant draft launch.
        if accepted == k_steps and len(generated) < max_new_tokens:
            last_t_logits = t_logits_all[k_steps]
            if temperature <= 0.0:
                bonus_token = int(torch.argmax(last_t_logits).item())
            else:
                p_last = _temperature_softmax(last_t_logits, temperature)
                bonus_token = int(torch.multinomial(p_last, num_samples=1, generator=gen).item())
            generated.append(bonus_token)
            # target_kv now contains up through draft_tokens[-1] (target_pos + k_steps).
            # draft_kv ends 1 slot behind (at draft_pos == target_pos + k_steps): defer
            # writing [draft_tokens[-1], bonus_token] to the next round's single batched launch.
            target_pos += k_steps + 1
            draft_pos = target_pos - 1
            draft_pending_tokens = [draft_tokens[-1], bonus_token]
        elif bonus_token is not None and len(generated) < max_new_tokens:
            generated.append(bonus_token)
            target_pos += accepted + 1
            draft_pos = target_pos
            draft_pending_tokens = [bonus_token]

    synchronize(device)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    accept_rate = total_accepted / max(1, total_draft)
    mean_toks = len(generated) / max(1, target_calls)
    mean_draft_len = total_draft / max(1, draft_rounds)
    return SpeculativeResult(
        generated_ids=generated[:max_new_tokens],
        total_draft_tokens=total_draft,
        total_accepted_tokens=total_accepted,
        target_forward_calls=target_calls,
        accept_rate=accept_rate,
        mean_tokens_per_target_step=mean_toks,
        wall_ms=wall_ms,
        mean_draft_len=mean_draft_len,
        draft_forward_calls=draft_calls,
    )
