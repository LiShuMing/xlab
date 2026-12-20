#!/usr/bin/env python3
"""OpenVLA 零大模型下载、离线可运行的 0->1 全景调试脚本（4 步串联）。"""

from __future__ import annotations

import argparse

import numpy as np
import torch
from _common import (
    build_offline_llama_like_tokenizer,
    build_tiny_openvla_model,
    ensure_openvla_importable,
    get_device,
    section,
)
from transformers import PreTrainedTokenizerFast


def demo_action_tokenizer(tokenizer: PreTrainedTokenizerFast):
    from prismatic.vla.action_tokenizer import ActionTokenizer

    section("实验 1: ActionTokenizer（连续 7-DoF 动作 <-> 词表末尾 256 个 Token）")
    action_tokenizer = ActionTokenizer(tokenizer, bins=256, min_action=-1, max_action=1)
    raw_action = np.array([0.42, -0.78, 0.05, 0.12, -0.33, 0.91, 1.0], dtype=np.float32)
    dim_names = ["dx", "dy", "dz", "droll", "dpitch", "dyaw", "gripper"]

    action_str = action_tokenizer(raw_action)
    action_token_ids = np.array(tokenizer.encode(action_str, add_special_tokens=False))
    decoded_action = action_tokenizer.decode_token_ids_to_actions(action_token_ids)
    abs_err = np.abs(raw_action - decoded_action)

    print(f"Base vocab_size         : {tokenizer.vocab_size} (含 <PAD> 后 len={len(tokenizer)})")
    print(f"action_token_begin_idx  : {action_tokenizer.action_token_begin_idx}")
    print(f"对应 Token IDs          : {action_token_ids.tolist()}")
    print(f"\n{'维度':<10} {'原始值':>10} {'Token ID':>10} {'解码值':>10} {'绝对误差':>10}")
    for name, r, tid, d, e in zip(
        dim_names, raw_action, action_token_ids, decoded_action, abs_err, strict=True
    ):
        print(f"{name:<10} {r:>10.4f} {tid:>10d} {d:>10.4f} {e:>10.5f}")
    print(f"最大绝对误差: {abs_err.max():.5f}")
    return action_tokenizer


def demo_prompt_and_collator(
    tokenizer: PreTrainedTokenizerFast,
    action_tokenizer,
) -> dict[str, torch.Tensor]:
    from prismatic.models.backbones.llm.prompting import PurePromptBuilder
    from prismatic.util.data_utils import IGNORE_INDEX, PaddedCollatorForActionPrediction

    section("实验 2: PurePromptBuilder + IGNORE_INDEX(-100) 掩码 + Collator")
    samples = [
        (
            "pick up the red bowl",
            np.array([0.42, -0.78, 0.05, 0.12, -0.33, 0.91, 1.0], dtype=np.float32),
        ),
        (
            "open drawer",
            np.array([-0.15, 0.25, 0.60, 0.0, 0.0, -0.50, -1.0], dtype=np.float32),
        ),
    ]

    instances: list[dict[str, object]] = []
    for idx, (instruction, action) in enumerate(samples):
        prompt_builder = PurePromptBuilder("openvla")
        prompt_builder.add_turn("human", f"What action should the robot take to {instruction}?")
        prompt_builder.add_turn("gpt", action_tokenizer(action))
        prompt_text = prompt_builder.get_prompt()

        prompt_text_spaced = prompt_text.replace("</s>", " </s>")
        input_ids = [tokenizer.bos_token_id] + tokenizer.encode(
            prompt_text_spaced, add_special_tokens=False
        )
        labels = list(input_ids)
        labels[: -(len(action) + 1)] = [IGNORE_INDEX] * (len(labels) - (len(action) + 1))

        instances.append(
            {
                "pixel_values": torch.randn(6, 224, 224, dtype=torch.float32),
                "input_ids": torch.tensor(input_ids, dtype=torch.long),
                "labels": torch.tensor(labels, dtype=torch.long),
                "dataset_name": "bridge_orig",
            }
        )

        if idx == 0:
            print(f"样本 0 完整 Prompt:\n  {prompt_text!r}")
            print(f"样本 0 input_ids 长度: {len(input_ids)}")
            for pos, (tid, lbl) in enumerate(zip(input_ids, labels, strict=True)):
                tok_str = tokenizer.convert_ids_to_tokens(tid)
                mark = "计算 Loss" if lbl != IGNORE_INDEX else "IGNORE (-100)"
                print(f"  pos={pos:02d}  id={tid:5d}  tok={tok_str:<16}  label={lbl:6d}  [{mark}]")

    collator = PaddedCollatorForActionPrediction(
        model_max_length=tokenizer.model_max_length,
        pad_token_id=tokenizer.pad_token_id,
        padding_side="right",
    )
    batch = collator(instances)
    print("\nCollator 打包后的 Batch Tensor Shapes：")
    for k, v in batch.items():
        if isinstance(v, torch.Tensor):
            print(f"  {k:<16}: shape={tuple(v.shape)}, dtype={v.dtype}")
        else:
            print(f"  {k:<16}: {v}")
    return batch


def demo_multimodal_forward_and_predict(
    tokenizer: PreTrainedTokenizerFast,
    action_tokenizer,
    batch: dict[str, torch.Tensor],
    device: torch.device,
    real_vit: bool = False,
) -> None:
    mode = "原版双ViT结构" if real_vit else "微型双ViT极速模式"
    section(f"实验 3: OpenVLAForActionPrediction.forward() 逐层张量流 ({mode}, device={device})")

    torch.manual_seed(42)
    model = build_tiny_openvla_model(tokenizer.vocab_size, real_vit=real_vit).to(device)
    model.eval()

    trace_log: list[str] = []

    def make_hook(name: str):
        def _hook(_module, inp, out):
            def fmt(x) -> str:
                if isinstance(x, torch.Tensor):
                    return str(tuple(x.shape))
                if isinstance(x, (tuple, list)):
                    return "[" + ", ".join(fmt(i) for i in x if isinstance(i, torch.Tensor)) + "]"
                if hasattr(x, "logits") and isinstance(x.logits, torch.Tensor):
                    if x.loss is not None:
                        return f"logits={tuple(x.logits.shape)}, loss={float(x.loss):.4f}"
                    return f"logits={tuple(x.logits.shape)}"
                return type(x).__name__

            trace_log.append(f"  {name:<36} | in={fmt(inp)}  ->  out={fmt(out)}")

        return _hook

    hooks = [
        model.vision_backbone.featurizer.register_forward_hook(
            make_hook("1. vision.featurizer (路1/DINOv2)")
        ),
        model.vision_backbone.fused_featurizer.register_forward_hook(
            make_hook("2. vision.fused_featurizer (路2/SigLIP)")
        ),
        model.vision_backbone.register_forward_hook(make_hook("3. vision_backbone (双路通道拼接)")),
        model.projector.register_forward_hook(make_hook("4. projector (3层 FusedMLP)")),
        model.language_model.model.embed_tokens.register_forward_hook(
            make_hook("5. llm.embed_tokens (文本Embedding)")
        ),
        model.language_model.register_forward_hook(make_hook("6. language_model (Llama 前向)")),
    ]

    pixel_values = batch["pixel_values"].to(device)
    input_ids = batch["input_ids"].to(device)
    attention_mask = batch["attention_mask"].to(device)
    labels = batch["labels"].to(device)

    with torch.no_grad():
        output = model(
            input_ids=input_ids,
            attention_mask=attention_mask,
            pixel_values=pixel_values,
            labels=labels,
            output_projector_features=True,
        )

    for h in hooks:
        h.remove()

    for line in trace_log:
        print(line)

    n_patches = output.projector_features.shape[1]
    text_len = input_ids.shape[1]
    print(
        f"\n序列拼接核对: <BOS>(1) + 视觉Patches({n_patches}) + 其余文本({text_len - 1}) "
        f"= {1 + n_patches + (text_len - 1)} == logits.shape[1]({output.logits.shape[1]})"
    )

    action_logits = output.logits[:, n_patches:-1]
    action_preds = action_logits.argmax(dim=2)
    action_gt = labels[:, 1:].to(action_preds.device)
    mask = action_gt > action_tokenizer.action_token_begin_idx
    action_acc = ((action_preds == action_gt) & mask).sum().float() / mask.sum().float()
    continuous_pred = torch.tensor(
        action_tokenizer.decode_token_ids_to_actions(action_preds[mask].cpu().numpy())
    )
    continuous_gt = torch.tensor(
        action_tokenizer.decode_token_ids_to_actions(action_gt[mask].cpu().numpy())
    )
    action_l1 = torch.nn.functional.l1_loss(continuous_pred, continuous_gt)
    print(
        f"训练指标核算 (随机权重): loss={output.loss.item():.4f}, "
        f"action_acc={action_acc.item():.4f}, action_l1={action_l1.item():.4f}"
    )

    section("实验 4: OpenVLAForActionPrediction.predict_action() 自回归推理 + 反归一化")
    infer_prompt = "In: What action should the robot take to pick up the red bowl?\nOut:"
    infer_ids = torch.tensor(
        [[tokenizer.bos_token_id] + tokenizer.encode(infer_prompt, add_special_tokens=False)],
        dtype=torch.long,
        device=device,
    )
    infer_pixels = torch.randn(1, 6, 224, 224, dtype=torch.float32, device=device)

    step_counter = {"n": 0}

    def track_gen_step(_module, args, kwargs):
        step_counter["n"] += 1
        step = step_counter["n"]
        ids = kwargs.get("input_ids")
        if ids is None and args:
            ids = args[0]
        emb = kwargs.get("inputs_embeds")
        has_kv = kwargs.get("past_key_values") is not None
        if emb is not None:
            print(
                f"  generate 第 {step} 步 [Prefill]: inputs_embeds={tuple(emb.shape)}, past_kv={has_kv}"
            )
        elif ids is not None:
            print(
                f"  generate 第 {step} 步 [Decode ]: input_ids={tuple(ids.shape)}, past_kv={has_kv}"
            )

    gen_hook = model.language_model.register_forward_pre_hook(track_gen_step, with_kwargs=True)
    with torch.no_grad():
        predicted_action = model.predict_action(
            input_ids=infer_ids,
            pixel_values=infer_pixels,
            unnorm_key="bridge_orig",
            do_sample=False,
        )
    gen_hook.remove()
    print(f"\n输出 7-DoF 物理动作向量: {np.round(predicted_action, 5).tolist()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenVLA 零下载本地调试脚本")
    parser.add_argument("--real-vit", action="store_true", help="使用原版 DINOv2+SigLIP 结构")
    parser.add_argument("--cpu", action="store_true", help="强制使用 CPU")
    args = parser.parse_args()

    ensure_openvla_importable()
    device = get_device(force_cpu=args.cpu)
    print(f"运行环境: torch={torch.__version__}, device={device}, real_vit={args.real_vit}")

    tokenizer = build_offline_llama_like_tokenizer(vocab_size=32000)
    action_tokenizer = demo_action_tokenizer(tokenizer)
    batch = demo_prompt_and_collator(tokenizer, action_tokenizer)
    demo_multimodal_forward_and_predict(
        tokenizer, action_tokenizer, batch, device=device, real_vit=args.real_vit
    )


if __name__ == "__main__":
    main()
