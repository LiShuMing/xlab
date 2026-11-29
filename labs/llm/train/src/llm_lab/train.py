"""Train a tiny model with deterministic batch sampling and resume."""

import math
import time
from contextlib import nullcontext
from pathlib import Path

import torch
from torch.nn import functional as F
from torch.nn.attention import SDPBackend, sdpa_kernel

from . import checkpoint
from .data import prepare
from .model import LanguageModel, ModelConfig
from .runtime import device_for, environment, synchronize
from .tokenizer import PAD


@torch.no_grad()
def evaluate(model: LanguageModel, data: tuple, device: torch.device, batch_size: int) -> float:
    model.eval()
    total, count = 0.0, 0
    x, y = data
    for start in range(0, len(x), batch_size):
        target = y[start : start + batch_size].to(device)
        logits = model(x[start : start + batch_size].to(device))
        total += F.cross_entropy(
            logits.flatten(0, 1), target.flatten(), ignore_index=PAD, reduction="sum"
        ).item()
        count += int((target != PAD).sum().item())
    return total / count


def train(
    config: dict,
    out: Path,
    device_name: str,
    data_path: Path | None = None,
    resume: Path | None = None,
) -> dict:
    c = ModelConfig(**config["model"])
    t = config["training"]
    steps, batch = t["steps"], t["batch_size"]
    if steps <= 0 or batch <= 0 or not math.isfinite(t["learning_rate"]) or t["learning_rate"] <= 0:
        raise ValueError("steps, batch_size and learning_rate must be positive")
    device = device_for(device_name)
    precision = t.get("precision", "fp32")
    attention = t.get("attention", "explicit")
    warmup = t.get("warmup_steps", 0)
    if precision not in {"fp32", "bf16"} or attention not in {"explicit", "sdpa"}:
        raise ValueError("Expected precision fp32/bf16 and attention explicit/sdpa")
    if type(warmup) is not int or warmup < 0:
        raise ValueError("warmup_steps must be a nonnegative integer")
    use_bf16 = precision == "bf16"
    use_sdpa = attention == "sdpa"
    is_cuda = device.type == "cuda"
    if use_bf16 and (not is_cuda or not torch.cuda.is_bf16_supported(including_emulation=False)):
        raise ValueError("bf16 requires a CUDA device with native BF16 support")
    if use_sdpa and (not use_bf16 or c.kind != "tiny"):
        raise ValueError("sdpa requires the Tiny Transformer with CUDA bf16")
    torch.set_num_threads(t.get("threads", 4))
    torch.manual_seed(t["seed"])
    rng = torch.Generator().manual_seed(t["seed"])
    train_data, valid_data, provenance = prepare(data_path, c.context_length, t["seed"])
    model = LanguageModel(c).to(device)
    start = 0
    payload = None
    if resume:
        model, payload = checkpoint.load(resume, device)
        if model.config != c or payload["data"] != provenance:
            raise ValueError("Resume model or data differs from checkpoint")
        if payload["training"]["batch_size"] != batch:
            raise ValueError("Resume batch_size differs from checkpoint")
        saved_precision = payload["training"].get("precision", "fp32")
        saved_attention = payload["training"].get("attention", "explicit")
        if (saved_precision, saved_attention) != (precision, attention):
            raise ValueError("Resume precision or attention differs from checkpoint")
        rng.set_state(payload["batch_rng"])
        torch.set_rng_state(payload["torch_rng"])
        if is_cuda and "cuda_rng" in payload:
            torch.cuda.set_rng_state(payload["cuda_rng"], device)
        start = payload["step"]
    optimizer = torch.optim.AdamW(model.parameters(), lr=t["learning_rate"])
    if payload:
        optimizer.load_state_dict(payload["optimizer"])
        if payload["training"]["learning_rate"] != t["learning_rate"]:
            raise ValueError("Resume learning_rate differs from checkpoint")
    if start >= steps:
        raise ValueError("steps is total target and must exceed checkpoint step")
    initial = evaluate(model, valid_data, device, batch)
    history = []
    targets_per_window = (train_data[1] != PAD).sum(dim=1)
    warmup = min(warmup, steps - start - 1)
    measurement_start = start + warmup
    measured_tokens = total_tokens = 0
    synchronize(device)
    begin = time.perf_counter()
    measured_begin = begin
    model.train()
    backend = sdpa_kernel(SDPBackend.FLASH_ATTENTION) if use_sdpa else nullcontext()
    with backend:
        for step in range(start, steps):
            if step == measurement_start:
                synchronize(device)
                if is_cuda:
                    torch.cuda.reset_peak_memory_stats(device)
                measured_begin = time.perf_counter()
            indices = torch.randint(len(train_data[0]), (batch,), generator=rng)
            tokens = int(targets_per_window[indices].sum().item())
            total_tokens += tokens
            if step >= measurement_start:
                measured_tokens += tokens
            x, y = (part[indices].to(device) for part in train_data)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16) if use_bf16 else nullcontext():
                logits = model(x, use_sdpa=use_sdpa)
                loss = F.cross_entropy(logits.flatten(0, 1), y.flatten(), ignore_index=PAD)
            if not torch.isfinite(loss).item():
                raise ValueError("Nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            if (step + 1) % max(1, (steps - start) // 5) == 0 or step + 1 == steps:
                record = {"step": step + 1, "train_loss": loss.item()}
                history.append(record)
                print(record, flush=True)
    synchronize(device)
    end = time.perf_counter()
    peak_memory = torch.cuda.max_memory_allocated(device) if is_cuda else None
    peak_reserved = torch.cuda.max_memory_reserved(device) if is_cuda else None
    # A common FP32 explicit-attention evaluation compares the learned weights.
    final = evaluate(model, valid_data, device, batch)
    checkpoint.save(
        out / "last.pt",
        {
            "format_version": 1,
            "model_config": c.to_dict(),
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict(),
            "step": steps,
            "training": t,
            "data": provenance,
            "batch_rng": rng.get_state(),
            "torch_rng": torch.get_rng_state(),
            **({"cuda_rng": torch.cuda.get_rng_state(device)} if is_cuda else {}),
        },
    )
    report = {
        "environment": environment(),
        "device": str(device),
        "dtype": "bfloat16" if use_bf16 else "float32",
        "attention_backend": "flash_attention" if use_sdpa else "explicit",
        "validation_dtype": "float32",
        "float32_matmul_precision": torch.get_float32_matmul_precision(),
        "parameters": sum(p.numel() for p in model.parameters()),
        "config": config,
        "data": provenance,
        "initial_validation_loss": initial,
        "final_validation_loss": final,
        "training_seconds": end - begin,
        "training_tokens": total_tokens,
        "warmup_steps": warmup,
        "measured_steps": steps - measurement_start,
        "measured_tokens": measured_tokens,
        "measured_seconds": end - measured_begin,
        "tokens_per_second": measured_tokens / (end - measured_begin),
        "peak_cuda_allocated_bytes": peak_memory,
        "peak_cuda_reserved_bytes": peak_reserved,
        "start_step": start,
        "history": history,
        "checkpoint": str(out / "last.pt"),
    }
    return report
