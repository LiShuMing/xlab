"""Phase A3 & A4 Real Qwen3-0.6B Experiments on Apple Silicon MPS / CUDA.

A3 (Equal-Time-Budget GRPO Comparison, 90s per arm from Countdown SFT adapter):
  - Arm 1: naive_g4     (rollout_backend=naive, group_size=4, accumulation=4)
  - Arm 2: paged_g4_b4  (rollout_backend=paged, group_size=4, prompt_batch=4, accumulation=4)
  - Arm 3: paged_g12_b4 (rollout_backend=paged, group_size=12, prompt_batch=4, accumulation=4)
  Measures completed steps, rollout tok/s, skipped homogeneous groups, real BF16
  Train-Infer logprob gap & ratio drift, and post-GRPO Countdown dev-50 accuracy.

A4 (M3.2 Confidence Early-Abort Pareto Frontier on 40 Countdown dev prompts x n=8):
  Sweeps `min_step_conf_threshold` and measures Token/KV savings vs Pass@1 / Pass@8 / Maj@8.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path

import torch
from infer_engine.device import empty_cache, probe_device_env, resolve_device
from llm_system_bridge.grpo_rollout import PagedRolloutEngine
from reasoning_lab.config import Config
from reasoning_lab.data import load_dataset
from reasoning_lab.evaluation import evaluate
from reasoning_lab.generation import answer_text, encode_prompt
from reasoning_lab.model import load_model
from reasoning_lab.runs import Run
from reasoning_lab.runtime import Monitor, seed_all
from reasoning_lab.tasks import verify
from reasoning_lab.training import train
from transformers import AutoTokenizer

SYSTEM_ROOT = Path(__file__).resolve().parents[1]
TRAIN_ROOT = SYSTEM_ROOT / "training"
MODEL_DIR = TRAIN_ROOT / ".local" / "models" / "qwen3-0.6b"
DATA_DIR = TRAIN_ROOT / ".local" / "data" / "countdown-v1"


def _discover_latest_sft_ckpt(train_root: Path) -> Path:
    sft_runs = train_root / ".local" / "sft-runs"
    candidates = sorted(sft_runs.glob("*/checkpoints/best.pt")) if sft_runs.is_dir() else []
    if not candidates:
        raise FileNotFoundError(
            f"No SFT checkpoint found under {sft_runs}; pass --sft-ckpt explicitly."
        )
    return candidates[-1]


def _load_sft_adapter_state(ckpt_path: Path) -> dict[str, torch.Tensor]:
    payload = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    return payload["adapter"]


def _run_grpo_arm(
    arm_name: str,
    *,
    rollout_backend: str,
    group_size: int,
    prompt_batch_size: int,
    max_seconds: float,
    device: torch.device,
    tokenizer,
    train_tasks: list[dict],
    dev_tasks: list[dict],
    sft_adapter: dict[str, torch.Tensor],
    out_root: Path,
) -> dict:
    print(
        f"\n=== Phase A3 Arm: {arm_name} "
        f"(backend={rollout_backend}, G={group_size}, B_prompt={prompt_batch_size}, {max_seconds}s) ===",
        flush=True,
    )
    seed_all(42)
    dtype = torch.bfloat16 if device.type in ("mps", "cuda") else torch.float32
    model, _ = load_model(MODEL_DIR, device=str(device), dtype=dtype, rank=16, alpha=16.0)
    model.load_adapter(sft_adapter)

    arm_dir = out_root / arm_name
    cfg = Config(
        stage="grpo",
        task="countdown",
        model=str(MODEL_DIR),
        data=str(DATA_DIR),
        output=str(arm_dir),
        device=str(device),
        dtype="bfloat16" if dtype == torch.bfloat16 else "float32",
        seed=42,
        rank=16,
        alpha=16.0,
        max_length=256,
        max_new_tokens=32,
        temperature=0.7,
        steps=200,
        max_seconds=max_seconds,
        learning_rate=1e-5,
        accumulation=4,
        group_size=group_size,
        kl_beta=0.02,
        clip_eps=0.2,
        max_logprob_gap=2.0,  # Measure real BF16 tail-token mismatch without aborting the 90s study.
        skip_zero_variance=True,
        max_skip_groups=128,
        loss_norm="max_tokens",
        eval_every=999,
        save_every=999,
        rollout_backend=rollout_backend,
        rollout_prompt_batch_size=prompt_batch_size,
        rollout_kv_blocks=512,
        hypothesis=f"Phase A3 equal-time GRPO comparison: {arm_name}",
        change=arm_name,
    ).validate()

    run = Run(cfg, str(device), {"hash": "qwen3-0.6b"}, {"data": "countdown-v1"})
    t0 = time.monotonic()
    with Monitor(run.path / "system.jsonl", str(device)) as mon:
        train_res = train(model, tokenizer, train_tasks, dev_tasks[:50], cfg, run, mon, t0)

    # Evaluate post-GRPO policy on fixed 40 dev questions x 4 samples for clean Pass@1 / Pass@4.
    eval_deadline = time.monotonic() + 180.0
    eval_rep = evaluate(
        model,
        tokenizer,
        dev_tasks[:40],
        cfg,
        run.path / "eval" / "post_grpo_dev40",
        eval_deadline,
        samples=4,
    )

    metric_rows = [
        json.loads(line)
        for line in (run.path / "metrics.jsonl").read_text().splitlines()
        if line.strip()
    ]
    step_rows = [r for r in metric_rows if "rollout_backend" in r]
    total_rollout_s = sum(r.get("rollout_seconds", 0.0) for r in step_rows)
    total_gen_toks = sum(r.get("generated_tokens", 0) for r in step_rows)
    total_skipped = sum(r.get("skipped_homogeneous_groups", 0) for r in step_rows)
    total_mixed = sum(r.get("mixed_groups", 0) for r in step_rows)
    gap_means = [r["cached_full_logprob_gap_mean"] for r in step_rows]
    gap_maxs = [r["cached_full_logprob_gap_max"] for r in step_rows]
    drift_means = [r["rollout_train_ratio_drift_mean"] for r in step_rows]
    drift_maxs = [r["rollout_train_ratio_drift_max"] for r in step_rows]
    rewards = [r["reward_mean"] for r in step_rows]

    summary = {
        "arm": arm_name,
        "rollout_backend": rollout_backend,
        "group_size": group_size,
        "prompt_batch_size": prompt_batch_size,
        "budget_seconds": max_seconds,
        "completed_updates": train_res["updates"],
        "stop_reason": train_res.get("stop_reason", train_res.get("reason", "unknown")),
        "total_generated_tokens": total_gen_toks,
        "total_rollout_seconds": round(total_rollout_s, 2),
        "rollout_tok_per_s": round(total_gen_toks / max(total_rollout_s, 1e-6), 1),
        "mixed_groups": total_mixed,
        "skipped_homogeneous_groups": total_skipped,
        "skip_rate_pct": round(total_skipped / max(1, total_mixed + total_skipped) * 100.0, 1),
        "train_reward_mean": round(statistics.mean(rewards), 4) if rewards else 0.0,
        "logprob_gap_mean": round(statistics.mean(gap_means), 5) if gap_means else 0.0,
        "logprob_gap_max": round(max(gap_maxs), 5) if gap_maxs else 0.0,
        "ratio_drift_mean": round(statistics.mean(drift_means), 5) if drift_means else 0.0,
        "ratio_drift_max": round(max(drift_maxs), 5) if drift_maxs else 0.0,
        "rollout_peak_kv_blocks": max(
            (r.get("rollout_peak_kv_blocks", 0) for r in step_rows), default=0
        ),
        "dev40_pass1_pct": round((eval_rep["single_success_rate"] or 0.0) * 100.0, 1),
        "dev40_pass4_pct": round((eval_rep["any_success_rate"] or 0.0) * 100.0, 1),
    }
    print(json.dumps(summary, indent=2), flush=True)
    del model
    empty_cache(device)
    return summary


def _run_early_abort_pareto(
    device: torch.device,
    tokenizer,
    dev_tasks: list[dict],
    sft_adapter: dict[str, torch.Tensor],
) -> dict:
    """Phase A4: Sweep confidence early-abort threshold on 40 real Countdown dev prompts x n=8."""
    print(
        "\n=== Phase A4: Confidence Early-Abort Pareto Sweep (40 dev prompts x n=8) ===", flush=True
    )
    dtype = torch.bfloat16 if device.type in ("mps", "cuda") else torch.float32
    model, _ = load_model(MODEL_DIR, device=str(device), dtype=dtype, rank=16, alpha=16.0)
    model.load_adapter(sft_adapter)
    model.eval()

    tasks = dev_tasks[:40]
    prompts = [encode_prompt(tokenizer, t["prompt"]) for t in tasks]
    group_size = 8
    max_new_tokens = 32
    window_size = 8
    seeds = [[5000 + p * 31 + g for g in range(group_size)] for p in range(len(prompts))]

    # First run baseline (no abort) to collect top-5 logprob distribution for calibrated thresholds.
    engine = PagedRolloutEngine(
        model,
        num_kv_blocks=1024,
        block_size=16,
        max_seq_len=256,
        max_num_batched_tokens=512,
        max_running_seqs=64,
        enable_prefix_cache=True,
    )

    # Run in chunks of 8 prompts (64 concurrent trajectories)
    def eval_threshold(
        rollout_engine: PagedRolloutEngine,
        thresh: float | None,
        label: str,
    ) -> tuple[dict, list[float]]:
        rollout_engine.invalidate_prefix_cache()
        total_toks = 0
        total_aborted = 0
        peak_blocks = 0
        total_ms = 0.0
        pass1_hits = 0
        passk_hits = 0
        majk_hits = 0
        window_confs: list[float] = []

        for chunk_start in range(0, len(prompts), 8):
            chunk_prompts = prompts[chunk_start : chunk_start + 8]
            chunk_tasks = tasks[chunk_start : chunk_start + 8]
            chunk_seeds = seeds[chunk_start : chunk_start + 8]
            sample_groups, m = rollout_engine.rollout_batch(
                chunk_prompts,
                group_size,
                max_new_tokens,
                temperature=0.7,
                eos_id=tokenizer.eos_token_id,
                seeds_per_prompt=chunk_seeds,
                min_step_conf_threshold=thresh,
                conf_top_k=5,
                conf_window_size=window_size,
            )
            total_toks += m.total_generated_tokens
            total_aborted += m.aborted_low_conf
            peak_blocks = max(peak_blocks, m.peak_kv_blocks)
            total_ms += m.wall_ms

            # Also inspect finished requests' first-window confidences on baseline run
            if thresh is None:
                for req in rollout_engine.engine.finished[-len(chunk_prompts) * group_size :]:
                    if len(req.token_topk_logprobs) >= window_size:
                        w = req.token_topk_logprobs[:window_size]
                        window_confs.append(sum(w) / len(w))

            for t, grp in zip(chunk_tasks, sample_groups, strict=True):
                texts = [answer_text(tokenizer, s.token_ids).strip() for s in grp]
                verdicts = [verify(t, txt).correct for txt in texts]
                pass1_hits += sum(verdicts)
                if any(verdicts):
                    passk_hits += 1
                # Majority vote among non-aborted trajectories (fall back to all if all aborted)
                kept = [
                    (txt, ok)
                    for s, txt, ok in zip(grp, texts, verdicts, strict=True)
                    if s.finish_reason != "low_confidence"
                ]
                pool = kept if kept else list(zip(texts, verdicts, strict=True))
                counts = Counter(txt for txt, _ in pool)
                top_ans = counts.most_common(1)[0][0]
                if verify(t, top_ans).correct:
                    majk_hits += 1

        n_q = len(tasks)
        row = {
            "label": label,
            "threshold": None if thresh is None else round(thresh, 4),
            "total_generated_tokens": total_toks,
            "aborted_low_conf": total_aborted,
            "aborted_pct": round(total_aborted / (n_q * group_size) * 100.0, 1),
            "peak_kv_blocks": peak_blocks,
            "wall_ms": round(total_ms, 1),
            "pass1_pct": round(pass1_hits / (n_q * group_size) * 100.0, 1),
            "pass8_pct": round(passk_hits / n_q * 100.0, 1),
            "maj8_pct": round(majk_hits / n_q * 100.0, 1),
        }
        return row, window_confs

    base_row, confs = eval_threshold(engine, None, "baseline_no_abort")
    confs_sorted = sorted(confs)

    def quantile(p: float) -> float:
        return confs_sorted[min(len(confs_sorted) - 1, int(len(confs_sorted) * p))]

    rows = [base_row]
    for label, pct in (("prune_p25", 0.25), ("prune_p50", 0.50), ("prune_p75", 0.75)):
        r, _ = eval_threshold(engine, quantile(pct), label)
        r["token_savings_pct"] = round(
            (1.0 - r["total_generated_tokens"] / max(1, base_row["total_generated_tokens"]))
            * 100.0,
            1,
        )
        r["kv_savings_pct"] = round(
            (1.0 - r["peak_kv_blocks"] / max(1, base_row["peak_kv_blocks"])) * 100.0, 1
        )
        rows.append(r)

    base_row["token_savings_pct"] = 0.0
    base_row["kv_savings_pct"] = 0.0
    for r in rows:
        print(json.dumps(r), flush=True)
    del model, engine
    empty_cache(device)
    return {
        "num_prompts": len(tasks),
        "group_size": group_size,
        "window_size": window_size,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--sft-ckpt", type=Path, default=None)
    parser.add_argument("--max-seconds", type=float, default=90.0)
    args = parser.parse_args()

    sft_ckpt = args.sft_ckpt or _discover_latest_sft_ckpt(TRAIN_ROOT)
    device = resolve_device("auto")
    env = probe_device_env(device)
    print(f"Device: {env['device_name']} [{env['arch_tag']}] ({env['total_memory_gib']} GiB)")
    tokenizer = AutoTokenizer.from_pretrained(str(args.model_dir), local_files_only=True)
    train_tasks = load_dataset(args.data_dir, "train")
    dev_tasks = load_dataset(args.data_dir, "dev")
    sft_adapter = _load_sft_adapter_state(sft_ckpt)

    # Baseline SFT dev-40 accuracy before GRPO
    dtype = torch.bfloat16 if device.type in ("mps", "cuda") else torch.float32
    sft_model, _ = load_model(args.model_dir, device=str(device), dtype=dtype, rank=16, alpha=16.0)
    sft_model.load_adapter(sft_adapter)
    base_cfg = Config(
        stage="eval",
        task="countdown",
        device=str(device),
        dtype="bfloat16" if dtype == torch.bfloat16 else "float32",
        max_length=256,
        max_new_tokens=32,
        temperature=0.7,
    ).validate()
    out_root = SYSTEM_ROOT / ".local" / "phase_a_runs" / time.strftime("%Y%m%d-%H%M%S")
    sft_eval = evaluate(
        sft_model,
        tokenizer,
        dev_tasks[:40],
        base_cfg,
        out_root / "sft_baseline_dev40",
        time.monotonic() + 180.0,
        samples=4,
    )
    sft_summary = {
        "dev40_pass1_pct": round((sft_eval["single_success_rate"] or 0.0) * 100.0, 1),
        "dev40_pass4_pct": round((sft_eval["any_success_rate"] or 0.0) * 100.0, 1),
    }
    print(f"SFT baseline (dev-40): {sft_summary}", flush=True)
    del sft_model
    empty_cache(device)

    arms = []
    for name, backend, gsize, pbatch in (
        ("naive_g4", "naive", 4, 1),
        ("paged_g4_b4", "paged", 4, 4),
        ("paged_g12_b4", "paged", 12, 4),
    ):
        arms.append(
            _run_grpo_arm(
                name,
                rollout_backend=backend,
                group_size=gsize,
                prompt_batch_size=pbatch,
                max_seconds=args.max_seconds,
                device=device,
                tokenizer=tokenizer,
                train_tasks=train_tasks,
                dev_tasks=dev_tasks,
                sft_adapter=sft_adapter,
                out_root=out_root,
            )
        )

    a4 = _run_early_abort_pareto(device, tokenizer, dev_tasks, sft_adapter)
    artifact = {
        "environment": env,
        "sft_baseline": sft_summary,
        "phase_a3_equal_time_grpo": arms,
        "phase_a4_early_abort_pareto": a4,
    }
    out_path = SYSTEM_ROOT / ".local" / "phase_a_grpo.json"
    out_path.write_text(json.dumps(artifact, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nARTIFACT={out_path}")


if __name__ == "__main__":
    main()
