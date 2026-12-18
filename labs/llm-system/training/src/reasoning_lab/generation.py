"""One sampling distribution for rollout and policy scoring: temperature only.

这个文件只有三件事：把 prompt 变成 token、自回归采样出 answer、对给定 answer 算 logprob。

关键约定：**采样和打分用同一个分布**（同一个 temperature、同一个 chat template）。
GRPO 的更新量正比于新旧策略的 logprob 比，两边口径不一致时比值就不是 1，
会把“分布差异”误当成“策略改进”。没有 top-k / top-p / repetition penalty，
就是为了让这个分布能被精确复现。
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass

import torch


@dataclass
class Sample:
    """一次生成的全部产物。

    token_ids       生成的 token（不含 prompt）
    log_probs       每个 token 在采样分布下的 log 概率，长度与 token_ids 相同
    finish_reason   "eos" 表示自然结束，"max_tokens" 就是被截断
    token_seconds   每个 token 生成完时的累计秒数，用于算吞吐
    """

    token_ids: list[int]
    log_probs: torch.Tensor
    finish_reason: str
    token_seconds: list[float]


def encode_prompt(tokenizer, prompt: str) -> list[int]:
    """套上对话模板再分词。

    ``apply_chat_template`` 会插入 Qwen 的特殊标记（user/assistant 分段、思考开关）。
    ``enable_thinking=False`` 关掉 Qwen3 的思考模式，否则模型会先输出一段推理再给答案，
    与「只输出一个表达式」的格式要求直接冲突。
    ``add_generation_prompt=True`` 补上「轮到 assistant 说话」的前缀，模型才知道该接着写。
    """
    encoded = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=True,
        add_generation_prompt=True,
        enable_thinking=False,
        return_dict=False,
    )
    if isinstance(encoded, Mapping):
        encoded = encoded["input_ids"]
    if not isinstance(encoded, list) or not encoded or not all(type(t) is int for t in encoded):
        raise ValueError("Chat template must produce one nonempty list of token IDs")
    return encoded


def answer_text(tokenizer, tokens: list[int]) -> str:
    # Strip EOS only. Other special tokens remain visible to the format validator.
    # 只剥结束符、保留其余特殊 token：如果模型输出了不该出现的标记，
    # 要让验证器看到并报格式错误，而不是在解码阶段悄悄抹掉
    eos = tokenizer.eos_token_id
    return tokenizer.decode([token for token in tokens if token != eos], skip_special_tokens=False)


@torch.no_grad()
def generate(
    model,
    prompt: list[int],
    max_new_tokens: int,
    temperature: float,
    eos_id: int | None,
    use_cache: bool = True,
) -> Sample:
    """自回归采样：一次 prefill，然后每步只前向 1 个新 token。

    第一步把整个 prompt 送进模型（prefill），同时建立 KV cache；
    之后每步只送刚生成的那 1 个 token（decode），历史信息从 cache 里读。
    ``@torch.no_grad()`` 是因为采样只做推理，不建计算图；
    需要梯度的那条路径在下面的 ``response_log_probs`` 里。
    """
    if not prompt or max_new_tokens < 1 or temperature < 0:
        raise ValueError("Invalid generation arguments")
    was_training = model.training
    # 推理必须切 eval：否则 dropout / batchnorm 等训练态行为会让同 seed 不可复现
    model.eval()
    try:
        device = next(model.parameters()).device
        ids = torch.tensor([prompt], device=device, dtype=torch.long)
        # history 是完整序列（含 prompt），ids 是“下一步要送进模型的部分”
        history, cache = ids, None
        responses, log_probs, times = [], [], []
        started = time.perf_counter()
        reason = "max_tokens"
        for _ in range(max_new_tokens):
            # 有 cache 时：第 0 步送 prompt 全部，第 1 步起只送 1 个 token；
            # 推理只需最后一个位置的 logits，logits_to_keep=1 省掉整段 prompt 的大词表投影
            inputs = ids if use_cache else history
            logits, cache = model(
                inputs, past_key_values=cache, use_cache=use_cache, logits_to_keep=1
            )
            scores = logits[0, -1].float()  # 只看最后一个位置：它预测下一个 token
            # 温度缩放后再 log_softmax。temperature=0 时走下面的 argmax，这里的 1.0 只是防除零
            distribution = (scores / (temperature or 1.0)).log_softmax(-1)
            token = (
                scores.argmax() if temperature == 0 else torch.multinomial(distribution.exp(), 1)[0]
            )
            token_id = int(token.item())
            # 记下采样分布下的 logprob，GRPO 用它算重要性比值
            log_probs.append(distribution[token_id])
            responses.append(token_id)
            times.append(time.perf_counter() - started)
            if token_id == eos_id:
                reason = "eos"
                break
            ids = token.reshape(1, 1)
            if not use_cache:
                history = torch.cat((history, ids), -1)
        return Sample(responses, torch.stack(log_probs).detach(), reason, times)
    finally:
        # 恢复调用前的 train/eval 状态，避免采样把训练循环的状态改掉
        model.train(was_training)


@torch.no_grad()
def generate_batch(
    model,
    prompt: list[int],
    count: int,
    max_new_tokens: int,
    temperature: float,
    eos_id: int | None,
    use_cache: bool = True,
    seeds: list[int] | None = None,
) -> list[Sample]:
    """同题多候选共享 Prefill + 活跃集 Batch Decode。

    评测（samples=4）与 GRPO（group_size=4）对同一道题的 prompt 完全一致：
    1. 先以 batch=1 跑一次 prompt prefill（logits_to_keep=1），避免重复算 K/V；
    2. 首 token 采样后，把 KV cache 沿 batch 维广播给未结束的候选并行 decode；
    3. 某个候选提前采到 EOS 时立即缩紧活跃 batch，剩余候选不陪跑空转；
    4. 传入 seeds 时为每个候选绑定独立 torch.Generator，保证与单条固定 seed 等价。
    """
    if not prompt or count < 1 or max_new_tokens < 1 or temperature < 0:
        raise ValueError("Invalid generation arguments")
    if seeds is not None and len(seeds) != count:
        raise ValueError("seeds length must equal count")
    if not use_cache:
        from .runtime import seed_all

        results = []
        for idx in range(count):
            if seeds is not None:
                seed_all(seeds[idx])
            results.append(generate(model, prompt, max_new_tokens, temperature, eos_id, False))
        return results
    if count == 1 and seeds is None:
        return [generate(model, prompt, max_new_tokens, temperature, eos_id, True)]

    was_training = model.training
    model.eval()
    try:
        device = next(model.parameters()).device
        gen_device = device.type if device.type in {"cpu", "mps", "cuda"} else "cpu"
        generators = (
            [torch.Generator(device=gen_device).manual_seed(int(s)) for s in seeds]
            if seeds is not None
            else None
        )
        responses: list[list[int]] = [[] for _ in range(count)]
        log_probs: list[list[torch.Tensor]] = [[] for _ in range(count)]
        times: list[list[float]] = [[] for _ in range(count)]
        reasons = ["max_tokens"] * count

        started = time.perf_counter()
        prompt_ids = torch.tensor([prompt], device=device, dtype=torch.long)
        logits, single_cache = model(prompt_ids, use_cache=True, logits_to_keep=1)
        scores = logits[0, -1].float()
        distribution = (scores / (temperature or 1.0)).log_softmax(-1)
        if temperature == 0:
            first_tokens = [int(scores.argmax().item())] * count
        elif generators is not None:
            probs = distribution.exp()
            first_tokens = [
                int(torch.multinomial(probs, 1, generator=gen).item()) for gen in generators
            ]
        else:
            probs = distribution.exp()
            first_tokens = [int(torch.multinomial(probs, 1).item()) for _ in range(count)]

        first_elapsed = time.perf_counter() - started
        active: list[int] = []
        for idx, token_id in enumerate(first_tokens):
            responses[idx].append(token_id)
            log_probs[idx].append(distribution[token_id])
            times[idx].append(first_elapsed)
            if token_id == eos_id:
                reasons[idx] = "eos"
            else:
                active.append(idx)

        if active and max_new_tokens > 1:
            batch_size = len(active)
            cache = [
                (
                    k.expand(batch_size, -1, -1, -1).contiguous(),
                    v.expand(batch_size, -1, -1, -1).contiguous(),
                )
                for k, v in single_cache
            ]
            del single_cache
            ids = torch.tensor(
                [[responses[idx][-1]] for idx in active], device=device, dtype=torch.long
            )
            for step in range(1, max_new_tokens):
                if not active:
                    break
                logits, cache = model(ids, past_key_values=cache, use_cache=True, logits_to_keep=1)
                step_scores = logits[:, -1].float()
                step_dist = (step_scores / (temperature or 1.0)).log_softmax(-1)
                if temperature == 0:
                    next_tokens = [int(v) for v in step_scores.argmax(-1).tolist()]
                elif generators is not None:
                    probs = step_dist.exp()
                    next_tokens = [
                        int(torch.multinomial(probs[pos], 1, generator=generators[cand]).item())
                        for pos, cand in enumerate(active)
                    ]
                else:
                    next_tokens = [
                        int(v) for v in torch.multinomial(step_dist.exp(), 1).squeeze(-1).tolist()
                    ]
                elapsed = time.perf_counter() - started
                keep_positions: list[int] = []
                next_active: list[int] = []
                next_ids: list[list[int]] = []
                for pos, (cand, token_id) in enumerate(zip(active, next_tokens, strict=True)):
                    responses[cand].append(token_id)
                    log_probs[cand].append(step_dist[pos, token_id])
                    times[cand].append(elapsed)
                    if token_id == eos_id:
                        reasons[cand] = "eos"
                    else:
                        keep_positions.append(pos)
                        next_active.append(cand)
                        next_ids.append([token_id])
                if not next_active or step == max_new_tokens - 1:
                    break
                if len(keep_positions) != len(active):
                    select = torch.tensor(keep_positions, device=device, dtype=torch.long)
                    cache = [
                        (k.index_select(0, select), v.index_select(0, select)) for k, v in cache
                    ]
                active = next_active
                ids = torch.tensor(next_ids, device=device, dtype=torch.long)

        return [
            Sample(responses[i], torch.stack(log_probs[i]).detach(), reasons[i], times[i])
            for i in range(count)
        ]
    finally:
        model.train(was_training)


def response_log_probs(
    model, prompt: list[int], response: list[int], temperature: float
) -> torch.Tensor:
    """用 teacher forcing 一次前向，算出整段 response 在当前策略下的 logprob。

    这里允许模型“看到答案”：不是生成，而是**重新打分**。拼接 prompt+response 后
    一次前向，用 logits_to_keep=len(response) 只投影回答段的词表分数。

    对齐关系（最容易写错的地方）：
        位置 i 的输出 logits 预测的是 ids[i+1]
        所以末尾 len(response) 个位置恰与 ids[len(prompt):] 逐项对应

    除以 temperature 是为了与采样时的分布口径一致；不一致的话重要性比值不等于 1。
    返回的每项都带计算图，GRPO 要靠它回传梯度。
    """
    if not response or temperature <= 0:
        raise ValueError("Policy scoring requires response tokens and positive temperature")
    device = next(model.parameters()).device
    ids = torch.tensor([prompt + response], device=device, dtype=torch.long)
    logits, _ = model(ids[:, :-1], logits_to_keep=len(response))
    scores = logits[0].float() / temperature
    targets = ids[0, len(prompt) :]
    return scores.log_softmax(-1).gather(-1, targets[:, None]).squeeze(-1)


def response_log_probs_batch(
    model, prompt: list[int], responses: list[list[int]], temperature: float
) -> list[torch.Tensor]:
    """同题多条候选回答的一次性批量打分。

    因因果注意力（is_causal=True）天然屏蔽右侧未来位置，直接对回答末尾做右填充：
    无需构造 padding mask，也不会偏移有效 token 的 RoPE 位置，还能复用
    logits_to_keep=max_response_len 跳过整段 prompt 的 lm_head 投影。
    """
    if not responses or any(not r for r in responses) or temperature <= 0:
        raise ValueError("Policy scoring requires non-empty responses and positive temperature")
    if len(responses) == 1:
        return [response_log_probs(model, prompt, responses[0], temperature)]
    device = next(model.parameters()).device
    max_resp = max(len(r) for r in responses)
    padded = [prompt + r + [0] * (max_resp - len(r)) for r in responses]
    ids = torch.tensor(padded, device=device, dtype=torch.long)
    logits, _ = model(ids[:, :-1], logits_to_keep=max_resp)
    results = []
    prompt_len = len(prompt)
    for idx, response in enumerate(responses):
        resp_len = len(response)
        scores = logits[idx, :resp_len].float() / temperature
        targets = ids[idx, prompt_len : prompt_len + resp_len]
        results.append(scores.log_softmax(-1).gather(-1, targets[:, None]).squeeze(-1))
    return results


def sft_loss_sum(model, prompt: list[int], response: list[int]) -> tuple[torch.Tensor, int]:
    """Shift once and supervise answer/EOS tokens only; return sum for accumulation.

    监督信号只盖住 answer：prompt 位置的 logits 不产生 loss，否则模型会去学“复述题目”，
    而那不是我们想强化的能力。logits_to_keep=len(response) 在进入 norm 与 lm_head 前切片，
    避免为整段 prompt 物化 151936 维的大词表张量。

    返回的是 token 级**求和**而不是平均：调用方把多个样本的 sum 加总后再除以总 target
    token 数，这样长答案与短答案在同一批里按 token 加权，而不是每个样本等权。
    第二个返回值就是这批的 target token 数，供外部做归一化。
    """
    device = next(model.parameters()).device
    ids = torch.tensor([prompt + response], device=device, dtype=torch.long)
    logits, _ = model(ids[:, :-1], logits_to_keep=len(response))
    # 与 response_log_probs 相同的偏移：第 len(prompt)-1 个位置预测 answer 的第一个 token
    answer_logits = logits[0]
    targets = ids[0, len(prompt) :]
    # FP32 计交叉熵：低精度下 log_softmax 的 exp/sum 容易累积误差
    return torch.nn.functional.cross_entropy(answer_logits.float(), targets, reduction="sum"), len(
        response
    )
