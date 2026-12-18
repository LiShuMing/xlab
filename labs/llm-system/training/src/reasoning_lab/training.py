"""Small, explicit SFT and GRPO loops with optimizer-boundary checkpoints.

两条训练分支共用同一套 LoRA 参数：

    stage=sft    把 solver 的答案当监督信号，逐 token 做交叉熵（教师强制）
    stage=grpo   让模型自己采样一组答案，用程序化 reward 算出组内优势再更新

两者都在同一个 ``optimizer`` 上、同一个 ``step()`` 里落地；区别只在“监督信号从哪里来”。
基座权重始终冻结（见 model.freeze_base），所以一次 run 的产物只是一个 10M 的 adapter 增量。

每个 step 的顺序固定：前向 -> 反向 -> 断言门禁 -> 裁剪 -> step() -> 写 metrics。
门禁（梯度有限、基座无梯度、新旧策略一致）都是“出错即崩”而不是警告：
训练脚本静默地跑偏，比直接失败贵得多。
"""

from __future__ import annotations

import json
import shutil
import statistics
import sys
import time
from collections import deque
from pathlib import Path

import torch

from .evaluation import evaluate
from .generation import (
    answer_text,
    encode_prompt,
    generate_batch,
    response_log_probs_batch,
    sft_loss_sum,
)
from .logging import duration, get_logger
from .runs import load_checkpoint, restore_rng, rng_state, save_checkpoint
from .runtime import empty_cache
from .tasks import verify

log = get_logger("train")


def _create_paged_rollout_engine(model, cfg):
    """Lazily load `PagedRolloutEngine` from sibling `bridge/` + `engine/` inside `llm-system`."""
    system_root = Path(__file__).resolve().parents[3]
    for sub in ("engine/src", "bridge/src"):
        candidate = system_root / sub
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    from llm_system_bridge.grpo_rollout import PagedRolloutEngine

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


def normalized_advantages(rewards: torch.Tensor) -> torch.Tensor:
    """组内标准化：a_i = (r_i - mean(r)) / std(r)。

    GRPO 不需要价值网络（critic），而是用“同一道题的 group_size 个答案”彼此比较：
    高于组均值的答案得到正优势，低于的得到负优势。标准化后 advantage 与 reward 的
    绝对尺度无关，0/1 奖励和连续奖励可以共用同一套学习率。

    clamp_min(1e-6) 处理“整组全对或全错”的退化情况：此时 std=0，不 clamp 会得到 nan。
    这种组本身没有学习信号，归一化后梯度为 0，自然跳过。
    """
    if not torch.isfinite(rewards).all():
        raise ValueError("Non-finite reward is an infrastructure failure")
    return (rewards - rewards.mean()) / rewards.std(unbiased=False).clamp_min(1e-6)


def grpo_loss(
    current,
    old,
    reference,
    advantage,
    beta: float,
    epsilon: float,
    reduction: str = "mean",
):
    """PPO 风格的裁剪目标，外加一项对参考策略的 KL 惩罚。

    三个 logprob 的含义必须分清：
        old        采样那一刻的策略（detach 的常量）
        reference  训练开始前的策略快照（也 detach），用来防止模型跑得太远
        current    当前正在更新的策略，带计算图

    ratio = exp(current - old)，理想情况下初始恰为 1。
    min(ratio*a, clip(ratio)*a) 是“悲观估计”：优势为正时不让 ratio 涨过 1+eps，
    优势为负时不让它跌过 1-eps，一次更新不会把某个 token 的概率推得太极端。

    KL 项用 k3 估计：kl = p/ref - log(p/ref) - 1，恒非负且无偏；
    beta 控制“允许离参考策略多远”，太大则学不动，太小则容易崩。
    """
    ratio = (current - old).exp()
    clipped = ratio.clamp(1 - epsilon, 1 + epsilon)
    log_ref_ratio = reference - current
    kl = log_ref_ratio.exp() - log_ref_ratio - 1
    per_token = -(torch.minimum(ratio * advantage, clipped * advantage) - beta * kl)
    if reduction == "mean":
        loss = per_token.mean()
    elif reduction == "sum":
        loss = per_token.sum()
    else:
        raise ValueError(f"Unsupported reduction: {reduction}")
    return loss, {
        "kl": kl.detach().mean().item(),
        "kl_sum": kl.detach().sum().item(),
        "tokens": int(current.numel()),
        "ratio_min": ratio.detach().min().item(),
        "ratio_max": ratio.detach().max().item(),
        "clip_fraction": ((ratio.detach() - 1).abs() > epsilon).float().mean().item(),
    }


def grpo_group_loss(
    currents: list[torch.Tensor],
    olds: list[torch.Tensor],
    references: list[torch.Tensor],
    advantages: torch.Tensor,
    beta: float,
    epsilon: float,
    loss_norm: str = "sequence",
    max_new_tokens: int = 64,
) -> tuple[torch.Tensor, list[dict]]:
    """整组候选的聚合损失，支持三种长度归一化口径：

    - sequence   标准 GRPO：每条回答先按自身长度求平均，再跨候选求平均（长错答惩罚偏轻）
    - token      DAPO 口径：组内所有 token 等权，除以本组生成总 token 数消除组内长度偏置
    - max_tokens Dr. GRPO 口径：除以固定常数 group_size * max_new_tokens，彻底解耦回答长度
    """
    reduction = "mean" if loss_norm == "sequence" else "sum"
    losses, details = [], []
    for current, previous, anchor, advantage in zip(
        currents, olds, references, advantages, strict=True
    ):
        loss, detail = grpo_loss(
            current, previous, anchor, advantage, beta, epsilon, reduction=reduction
        )
        losses.append(loss)
        details.append(detail)
    stacked = torch.stack(losses)
    if loss_norm == "sequence":
        return stacked.mean(), details
    if loss_norm == "token":
        total_tokens = sum(c.numel() for c in currents)
        return stacked.sum() / total_tokens, details
    if loss_norm == "max_tokens":
        return stacked.sum() / (len(currents) * max_new_tokens), details
    raise ValueError(f"Unsupported loss_norm: {loss_norm}")


def train(
    model,
    tokenizer,
    train_tasks: list[dict],
    dev_tasks: list[dict],
    cfg,
    run,
    monitor,
    start_time: float,
) -> dict:
    params = [p for p in model.parameters() if p.requires_grad]
    # 只有 A/B 会进优化器；基座参数连 .grad 都不会有（requires_grad=False），
    # 所以“LoRA 微调”不是一种训练阶段，而是这个参数集合决定的更新范围
    optimizer = torch.optim.AdamW(
        params,
        lr=cfg.learning_rate,
        betas=tuple(cfg.betas),
        eps=cfg.eps,
        weight_decay=cfg.weight_decay,
    )
    source_tasks = train_tasks
    deduplicated_rows = 0
    if cfg.stage == "grpo":
        # 多解数据集会把同一 task_id 展开成多行供 SFT 监督；GRPO 只用题目与判卷器，
        # 按 task_id 去重才能让每道题等权被抽样，避免开阔迷宫隐式获得 3 倍权重
        seen_ids: set[str] = set()
        unique_tasks = []
        for item in train_tasks:
            if item["task_id"] not in seen_ids:
                seen_ids.add(item["task_id"])
                unique_tasks.append(item)
        deduplicated_rows = len(train_tasks) - len(unique_tasks)
        source_tasks = unique_tasks
        if deduplicated_rows:
            log.info(
                "deduplicated %d expanded multi-answer rows into %d unique GRPO questions",
                deduplicated_rows,
                len(source_tasks),
            )
    encoded = []
    for task in source_tasks:
        prompt = encode_prompt(tokenizer, task["prompt"])
        # 答案后面拼一个 EOS：让模型学会“说完了要停”，这是降低截断率的关键一步
        answer = tokenizer.encode(task["answer"], add_special_tokens=False) + [
            tokenizer.eos_token_id
        ]
        # SFT 只需容纳 prompt+answer；GRPO 还要留出 max_new_tokens 的生成空间
        needed = len(answer) if cfg.stage == "sft" else cfg.max_new_tokens
        if len(prompt) + needed <= cfg.max_length:
            encoded.append((task, prompt, answer))
    if not encoded:
        raise ValueError("No training examples fit max_length")
    log.info(
        "encoded %d/%d train examples, filtered %d over max_length=%d",
        len(encoded),
        len(source_tasks),
        len(source_tasks) - len(encoded),
        cfg.max_length,
    )
    log.info(
        "updating %d LoRA tensors (%.2fM parameters) lr=%g accumulation=%d budget=%d updates",
        len(params),
        sum(p.numel() for p in params) / 1e6,
        cfg.learning_rate,
        cfg.accumulation,
        cfg.steps,
    )
    # An explicit seed-per-epoch permutation supports exact cursor replay without a loader process.
    # 不用 DataLoader：loader 的迭代器状态无法写入 checkpoint，resume 时无法精确复现
    # “下一步该喂哪道题”。这里用 (epoch, offset) 加每轮固定种子洗牌代替，
    # 只要给出 cursor 就能算出同样的样本，断点续训才真正等价
    import random

    order_cache = {}

    def at(cursor):
        epoch, offset = divmod(cursor, len(encoded))
        if epoch not in order_cache:
            order_cache.clear()
            order = list(range(len(encoded)))
            random.Random(cfg.seed + epoch).shuffle(order)
            order_cache[epoch] = order
        return encoded[order_cache[epoch][offset]]

    cursor, step, elapsed_prior, best, skipped_groups = 0, 0, 0.0, -1.0, 0
    # GRPO 需要一份“训练开始前”的 adapter 快照当参考策略；SFT 不需要
    reference = model.adapter_state() if cfg.stage == "grpo" else None
    if cfg.resume:
        saved = load_checkpoint(Path(cfg.resume), model, run.protocol, optimizer, run.device)
        cursor, step = saved["cursor"], saved["step"]
        skipped_groups = int(saved.get("skipped_groups", 0))
        elapsed_prior, best, reference = (
            saved["elapsed_seconds"],
            saved["best_dev"],
            saved["reference"],
        )
        if cfg.stage == "grpo" and reference is None:
            raise ValueError("GRPO resume checkpoint lacks its original reference adapter")
        log.info(
            "resumed step=%d cursor=%d best_dev=%.4f elapsed_prior=%s",
            step,
            cursor,
            best,
            duration(elapsed_prior),
        )
        monitor.event("resume_loaded", step=step, cursor=cursor, best_dev=best)
    reference_device = (
        {name: tensor.to(run.device) for name, tensor in reference.items()}
        if reference is not None
        else None
    )
    deadline = start_time + max(0.0, cfg.max_seconds - elapsed_prior)
    log.info("deadline in %s", duration(max(0.0, deadline - time.monotonic())))
    unit_times: list[float] = []
    paging_strikes = 0
    last_swap_out = monitor.initial["swap_out_bytes"]
    reason = "step_budget"
    checkpoints = run.path / "checkpoints"
    if cfg.resume and best >= 0:
        # Preserve the previously selected candidate even when no resumed step beats it.
        prior_best = Path(cfg.resume).parent / "best.pt"
        if not prior_best.exists():
            raise ValueError("Full resume requires the sibling best.pt; otherwise use warm start")
        candidate = torch.load(prior_best, map_location="cpu", weights_only=True)
        if candidate["protocol"] != run.protocol or candidate["best_dev"] != best:
            raise ValueError("Resume best checkpoint provenance mismatch")
        checkpoints.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prior_best, checkpoints / "best.pt")
    evaluated_step = None
    rollout_engine = (
        _create_paged_rollout_engine(model, cfg)
        if cfg.stage == "grpo" and cfg.rollout_backend == "paged"
        else None
    )

    def save(name):
        save_checkpoint(
            checkpoints / f"{name}.pt",
            model,
            optimizer,
            step,
            cursor,
            run.protocol,
            run.device,
            elapsed_prior + time.monotonic() - start_time,
            reference,
            best,
            skipped_groups=skipped_groups,
        )
        log.debug("checkpoint %s.pt step=%d cursor=%d", name, step, cursor)

    def dev_eval():
        nonlocal best, evaluated_step
        empty_cache(run.device)
        with monitor.phase("evaluation", {}, origin="dev_quick", step=step):
            # A fixed seed per question makes repeated dev checks comparable and RNG-neutral.
            # 只跑 dev 前 50 题、每题 1 个候选：这一步是“选 checkpoint”，不是产出证据，
            # 所以只看 single_success_rate，且绝不能拿去和 full dev 的结果比
            report = evaluate(
                model,
                tokenizer,
                dev_tasks[:50],
                cfg,
                run.path / "eval" / f"step-{step:06d}",
                deadline,
                samples=1,
            )
        evaluated_step = step
        rate = report["single_success_rate"] or 0.0
        # 必须 complete 才能参与比较：超预算的半成品评测里成功率的含义不确定
        improved = report["complete"] and rate > best
        log.info(
            "dev quick step=%d complete=%s samples=%d single=%.4f%s",
            step,
            report["complete"],
            report["samples"],
            rate,
            " new best" if improved else "",
        )
        monitor.event("dev_quick", step=step, single=rate, improved=improved)
        if improved:
            best = report["single_success_rate"]
            save("best")
        return report

    try:
        while step < cfg.steps:
            if time.monotonic() >= deadline:
                reason = "time_budget"
                log.warning("stopping at step %d: time budget exhausted", step)
                monitor.event("stop", reason=reason, step=step)
                break
            metrics = {"step": step + 1, "stage": cfg.stage}
            started = time.monotonic()
            model.train()
            optimizer.zero_grad(set_to_none=True)
            if cfg.stage == "sft":
                # 梯度累积：显存里一次只放 accumulation 个样本，但把梯度攒到一起再更新。
                # 每个样本先除以“全批 target token 数”再 backward，
                # 效果等价于一次大 batch 的按 token 平均损失
                examples = [at(cursor + i) for i in range(cfg.accumulation)]
                target_tokens = sum(len(answer) for _, _, answer in examples)
                total_loss = 0.0
                with monitor.phase("sft_forward_backward", metrics, step=step + 1):
                    for _task, prompt, answer in examples:
                        loss_sum, _ = sft_loss_sum(model, prompt, answer)
                        (loss_sum / target_tokens).backward()
                        total_loss += loss_sum.detach().item()
                cursor += cfg.accumulation
                metrics.update(
                    loss=total_loss / target_tokens,
                    supervised_tokens=target_tokens,
                    input_tokens=sum(len(p) + len(a) - 1 for _, p, a in examples),
                )
            else:
                # GRPO 一步：累积 cfg.accumulation 个有效题目组后再 optimizer.step()。
                # - skip_zero_variance=True 时动态跳过全对/全错同质组，避免无信号题反传 +beta*KL；
                # - 单步更新（mu=1）直接令 old = current.detach()，省去冗余 old 全量前向；
                # - 每完成一个有效组立即除以 accumulation 反传释放激活图，峰值显存不随累积数增长。
                step_start_cursor = cursor
                step_start_skipped = skipped_groups
                step_start_rng = rng_state(run.device)
                step_rewards: list[float] = []
                step_group_rewards: list[list[float]] = []
                step_details: list[dict] = []
                step_gaps: list[torch.Tensor] = []
                step_ratio_drifts: list[torch.Tensor] = []
                step_peak_kv_blocks = 0
                step_cow_copies = 0
                step_prefix_hits = 0
                total_loss = 0.0
                generated_tokens = 0
                mixed_groups = 0
                step_skipped = 0
                aborted_reason: str | None = None
                prefetched: deque[tuple[dict, list[int], list]] = deque()

                for _group_idx in range(cfg.accumulation):
                    consecutive_skips = 0
                    while True:
                        if time.monotonic() >= deadline:
                            aborted_reason = "time_budget"
                            break
                        if rollout_engine is not None:
                            if not prefetched:
                                batch_n = max(1, cfg.rollout_prompt_batch_size)
                                batch_tasks = []
                                batch_prompts = []
                                for _ in range(batch_n):
                                    t_item, p_item, _ans = at(cursor)
                                    cursor += 1
                                    batch_tasks.append(t_item)
                                    batch_prompts.append(p_item)
                                with monitor.phase("rollout", metrics, step=step + 1):
                                    sample_groups, r_metrics = rollout_engine.rollout_batch(
                                        batch_prompts,
                                        cfg.group_size,
                                        cfg.max_new_tokens,
                                        temperature=cfg.temperature,
                                        eos_id=tokenizer.eos_token_id,
                                    )
                                step_peak_kv_blocks = max(
                                    step_peak_kv_blocks, r_metrics.peak_kv_blocks
                                )
                                step_cow_copies += r_metrics.cow_copies
                                step_prefix_hits += r_metrics.prefix_cache_hit_tokens
                                for t_item, p_item, s_grp in zip(
                                    batch_tasks, batch_prompts, sample_groups, strict=True
                                ):
                                    prefetched.append((t_item, p_item, s_grp))
                            task, prompt, samples = prefetched.popleft()
                        else:
                            task, prompt, _answer = at(cursor)
                            cursor += 1
                            with monitor.phase("rollout", metrics, step=step + 1):
                                samples = generate_batch(
                                    model,
                                    prompt,
                                    cfg.group_size,
                                    cfg.max_new_tokens,
                                    cfg.temperature,
                                    tokenizer.eos_token_id,
                                )
                        rewards = []
                        generated_tokens += sum(len(s.token_ids) for s in samples)
                        with monitor.phase("verification", metrics, step=step + 1):
                            for candidate, sample in enumerate(samples):
                                text = answer_text(tokenizer, sample.token_ids)
                                # reward 就是 0/1：程序化验证器判对为 1，判错为 0
                                verdict = verify(task, text)
                                rewards.append(float(verdict.correct))
                                run.log(
                                    "responses",
                                    {
                                        "step": step + 1,
                                        "task_id": task["task_id"],
                                        "candidate": candidate,
                                        "prompt": task["prompt"],
                                        "output": text,
                                        "tokens": len(sample.token_ids),
                                        "finish_reason": sample.finish_reason,
                                        **verdict.to_dict(),
                                    },
                                )
                        is_mixed = len(set(rewards)) > 1
                        if is_mixed or not cfg.skip_zero_variance:
                            break
                        skipped_groups += 1
                        step_skipped += 1
                        consecutive_skips += 1
                        if consecutive_skips >= cfg.max_skip_groups:
                            aborted_reason = "no_mixed_groups"
                            break

                    if aborted_reason is not None:
                        break

                    if is_mixed:
                        mixed_groups += 1
                    step_rewards.extend(rewards)
                    step_group_rewards.append(rewards)
                    advantages = normalized_advantages(torch.tensor(rewards, device=run.device))
                    response_ids = [s.token_ids for s in samples]

                    # MPS BF16 在 no_grad 与 enable_grad 下可能分派不同内核；
                    # 参考策略保持 enable_grad + detach，确保与当前策略算子路径严格一致。
                    if cfg.kl_beta > 0:
                        with (
                            monitor.phase("reference", metrics, step=step + 1),
                            torch.enable_grad(),
                        ):
                            model.eval()
                            with model.adapters_as(reference_device):
                                ref = [
                                    t.detach()
                                    for t in response_log_probs_batch(
                                        model, prompt, response_ids, cfg.temperature
                                    )
                                ]
                    else:
                        ref = None

                    model.train()
                    with monitor.phase("policy_forward_backward", metrics, step=step + 1):
                        currents = response_log_probs_batch(
                            model, prompt, response_ids, cfg.temperature
                        )
                        # 单步 on-policy 更新前权重未变，old 与 current 分布恒等：
                        # 直接复用 current.detach() 免去每组一次冗余全量前向
                        old = [c.detach() for c in currents]
                        gaps = torch.cat(
                            [(o - s.log_probs).abs() for o, s in zip(old, samples, strict=True)]
                        )
                        ratio_drifts = torch.cat(
                            [
                                ((o - s.log_probs).exp() - 1.0).abs()
                                for o, s in zip(old, samples, strict=True)
                            ]
                        )
                        if gaps.max().item() > cfg.max_logprob_gap:
                            run.log(
                                "metrics",
                                {
                                    "step": step + 1,
                                    "event": "logprob_gap_rejected",
                                    "gap_max": gaps.max().item(),
                                },
                            )
                            raise FloatingPointError(
                                "Rollout/scoring logprob gap exceeds the protocol limit; "
                                "use FP32 or investigate precision/cache paths before training"
                            )
                        anchors = ref if ref is not None else [o.clone() for o in old]
                        group_loss, details = grpo_group_loss(
                            currents,
                            old,
                            anchors,
                            advantages,
                            cfg.kl_beta,
                            cfg.clip_eps,
                            loss_norm=cfg.loss_norm,
                            max_new_tokens=cfg.max_new_tokens,
                        )
                        scaled_loss = group_loss / cfg.accumulation
                        scaled_loss.backward()
                        total_loss += scaled_loss.detach().item()
                        step_details.extend(details)
                        step_gaps.append(gaps)
                        step_ratio_drifts.append(ratio_drifts)

                if prefetched and aborted_reason is None:
                    # Rewind cursor past any prefetched prompts not consumed in this step.
                    cursor -= len(prefetched)
                    prefetched.clear()

                if aborted_reason is not None:
                    # 半步累积不是合法的检查点边界：清空未提交梯度并回退游标与随机源
                    optimizer.zero_grad(set_to_none=True)
                    cursor = step_start_cursor
                    skipped_groups = step_start_skipped
                    restore_rng(step_start_rng, run.device)
                    reason = aborted_reason
                    log.warning("stopping at step %d: %s", step, reason)
                    monitor.event("stop", reason=reason, step=step)
                    break

                all_gaps = torch.cat(step_gaps)
                all_ratio_drifts = torch.cat(step_ratio_drifts)
                metrics.update(
                    loss=total_loss,
                    rollout_backend=cfg.rollout_backend,
                    reward_mean=statistics.mean(step_rewards),
                    rewards=step_group_rewards[0] if cfg.accumulation == 1 else step_group_rewards,
                    mixed_reward_group=mixed_groups > 0,
                    mixed_groups=mixed_groups,
                    skipped_homogeneous_groups=step_skipped,
                    generated_tokens=generated_tokens,
                    cached_full_logprob_gap_mean=all_gaps.mean().item(),
                    cached_full_logprob_gap_max=all_gaps.max().item(),
                    rollout_train_ratio_drift_mean=all_ratio_drifts.mean().item(),
                    rollout_train_ratio_drift_max=all_ratio_drifts.max().item(),
                    kl=statistics.mean(d["kl"] for d in step_details),
                    ratio_min=min(d["ratio_min"] for d in step_details),
                    ratio_max=max(d["ratio_max"] for d in step_details),
                    clip_fraction=statistics.mean(d["clip_fraction"] for d in step_details),
                )
                if rollout_engine is not None:
                    metrics.update(
                        rollout_peak_kv_blocks=step_peak_kv_blocks,
                        rollout_cow_copies=step_cow_copies,
                        rollout_prefix_hit_tokens=step_prefix_hits,
                    )
            finite = torch.stack(
                [torch.isfinite(p.grad).all() for p in params if p.grad is not None]
            )
            if not bool(finite.all()):
                raise FloatingPointError("Non-finite adapter gradient")
            # 关键不变量：任何一次 step 都不能让基座拿到梯度，否则“只训 LoRA”就成了假话
            if any(p.grad is not None for p in model.parameters() if not p.requires_grad):
                raise RuntimeError("Frozen base received gradients")
            with monitor.phase("optimizer", metrics, step=step + 1):
                # 按范数裁剪，防止单个异常批次把 adapter 推飞；
                # 只传 params，因为只有它有梯度
                grad_norm = torch.nn.utils.clip_grad_norm_(params, cfg.max_grad_norm)
                optimizer.step()
            if rollout_engine is not None:
                # LoRA weights changed: invalidate cached prefix KV to stay on-policy.
                rollout_engine.invalidate_prefix_cache()
            step += 1
            seconds = time.monotonic() - started
            work_tokens = max(
                1,
                metrics.get("input_tokens") or metrics.get("generated_tokens") or 1,
            )
            unit_seconds = seconds / work_tokens
            unit_times.append(unit_seconds)
            memory = monitor.snapshot()
            step_pageout_bytes = max(0, memory["swap_out_bytes"] - last_swap_out)
            last_swap_out = memory["swap_out_bytes"]
            metrics.update(
                step=step,
                cursor=cursor,
                grad_norm=float(grad_norm),
                learning_rate=cfg.learning_rate,
                update_seconds=seconds,
                seconds_per_token=unit_seconds,
                step_pageout_bytes=step_pageout_bytes,
                elapsed_seconds=elapsed_prior + time.monotonic() - start_time,
            )
            run.log("metrics", metrics)
            print(json.dumps(metrics, ensure_ascii=False, allow_nan=False), flush=True)
            reward = f" reward={metrics['reward_mean']:.3f}" if "reward_mean" in metrics else ""
            log.debug(
                "step %d/%d loss=%.4f grad_norm=%.3f update=%s%s",
                step,
                cfg.steps,
                metrics["loss"],
                metrics["grad_norm"],
                duration(seconds),
                reward,
            )
            if step % cfg.save_every == 0:
                save("latest")
            if step % cfg.eval_every == 0:
                dev_eval()
                memory = monitor.snapshot()
                last_swap_out = memory["swap_out_bytes"]
            # 软限额取“配置上限”与“设备预算的 90%”中更小的那个，
            # 提前停比被系统强杀好，至少能把 latest/final 写下来；
            # 变长序列会让 MPS 缓存池保留大量空闲块，接近高水位时先 empty_cache 再复测，
            # 回收后仍超限才是真正的活跃显存越界
            memory_field, capacity_field = (
                ("cuda_reserved_bytes", "cuda_total_bytes")
                if run.device == "cuda"
                else ("mps_driver_bytes", "mps_recommended_bytes")
            )
            limit = min(
                cfg.memory_soft_limit_gib * 2**30,
                memory.get(capacity_field, float("inf")) * 0.9,
            )
            if run.device == "mps" and memory.get("mps_driver_bytes", 0) > limit * 0.85:
                before_driver = memory.get("mps_driver_bytes", 0)
                empty_cache(run.device)
                memory = monitor.snapshot()
                last_swap_out = memory["swap_out_bytes"]
                monitor.event(
                    "mps_cache_trimmed",
                    step=step,
                    before_bytes=before_driver,
                    after_bytes=memory.get("mps_driver_bytes", 0),
                )
            used = memory.get(memory_field, 0)
            if used > limit:
                reason = "memory_budget"
                log.warning(
                    "stopping after step %d: %s %.2f GiB exceeds the %.2f GiB limit",
                    step,
                    memory_field,
                    used / 2**30,
                    limit / 2**30,
                )
                monitor.event("stop", reason=reason, step=step)
                break
            # 换页降速判据：按单 token 归一化耗时比较（排除动态跳过同质组或长回答的工作量波动），
            # 且要求本步新增至少 64 MiB swap-out（排除历史累计噪音），连续两步触发才停机。
            if (
                len(unit_times) >= 6
                and step_pageout_bytes >= 64 * 2**20
                and unit_seconds > 2 * statistics.median(unit_times[-6:-1])
            ):
                paging_strikes += 1
            else:
                paging_strikes = 0
            if paging_strikes >= 2:
                reason = "paging_slowdown"
                log.warning(
                    "stopping after step %d: per-token cost %.4fs exceeded 2x %.4fs median "
                    "for 2 steps while step pageout grew %.1f MiB",
                    step,
                    unit_seconds,
                    statistics.median(unit_times[-6:-1]),
                    step_pageout_bytes / 2**20,
                )
                monitor.event("stop", reason=reason, step=step)
                break
        if reason == "step_budget":
            log.info("stopping at step %d: update budget reached", step)
        save("latest")
        save("final")
        if evaluated_step != step and time.monotonic() < deadline:
            dev_eval()
    except BaseException:
        # A partial optimizer step is not a resumable checkpoint boundary.
        run.status("failed", last_completed_step=step, cursor=cursor)
        raise
    full_dev = None
    candidate = checkpoints / "best.pt"
    # 只在预算内且环境健康时跑完整评测：内存/换页停止意味着机器已不稳定，
    # 这时测出的一列数字不可信，不如如实报告“本轮没有可比证据”
    if (
        candidate.exists()
        and time.monotonic() < deadline
        and reason
        not in {
            "memory_budget",
            "paging_slowdown",
        }
    ):
        # Weights-only candidate selection must not rewind the final optimizer/RNG checkpoint.
        # 只临时换权重跑评测（with 退块自动恢复），不去回滚 optimizer 与 RNG：
        # 选模是“看哪个权重更好”，不是“把训练退回那一步”
        selected = torch.load(candidate, map_location="cpu", weights_only=True)
        empty_cache(run.device)
        with model.adapters_as(selected["adapter"]), monitor.phase("full_dev", {}, step=step):
            full_dev = evaluate(
                model, tokenizer, dev_tasks, cfg, run.path / "eval" / "dev-full", deadline
            )
        log.info(
            "full dev complete=%s samples=%d single=%s any=%s failures=%s",
            full_dev["complete"],
            full_dev["samples"],
            full_dev["single_success_rate"],
            full_dev["any_success_rate"],
            full_dev["failure_reasons"],
        )
        monitor.event("full_dev", step=step, single=full_dev["single_success_rate"])
    else:
        # A stop reason that skips selection leaves the run without a comparable evaluation.
        log.warning(
            "skipping full dev: stop reason=%s candidate=%s budget_left=%s",
            reason,
            candidate.exists(),
            duration(max(0.0, deadline - time.monotonic())),
        )
    # Include final evaluation cost in resume budgets, preserving final policy/optimizer pairing.
    save("latest")
    save("final")
    summary = {
        "stop_reason": reason,
        "updates": step,
        "cursor": cursor,
        "skipped_homogeneous_groups": skipped_groups,
        "deduplicated_train_rows": deduplicated_rows,
        "training_examples_available": len(encoded),
        "filtered_examples": len(source_tasks) - len(encoded),
        "distinct_examples_seen_upper_bound": min(cursor, len(encoded)),
        "best_dev_quick": best if best >= 0 else None,
        "candidate_checkpoint": str(candidate) if candidate.exists() else None,
        "full_dev": full_dev,
        "elapsed_seconds": elapsed_prior + time.monotonic() - start_time,
        "observed_memory_high_water": monitor.high_water,
        "monitor_error": monitor.error,
        # 单次 run 永远不构成“训练已收敛”的证据：接受与否只能由 compare 的三态输出决定
        "convergence_established": False,
    }
    run.status("complete", **summary)
    log.info(
        "run complete stop_reason=%s updates=%d cursor=%d elapsed=%s",
        reason,
        step,
        cursor,
        duration(summary["elapsed_seconds"]),
    )
    return summary
