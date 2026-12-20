# OpenVLA 架构剖析、离线专题实验与学习结论沉淀

本目录沉淀了针对开源项目 [OpenVLA](https://github.com/openvla/openvla)（`$OPENVLA_DIR`，默认
`$HOME/xwork/openvla`）的**架构总结、6 专题零下载可执行实验集与逐专题学习结论**。

所有实验脚本均直接调用 OpenVLA 原始源码类（`ActionTokenizer`、`PurePromptBuilder`、
`PaddedCollatorForActionPrediction`、`OpenVLAConfig`、`OpenVLAForActionPrediction`、
`RLDSBatchTransform`、`VLARegistry` 等），使用随机权重微型结构或静态源码解析，**无需下载 7B
权重与 124 GB OXE 数据集**，在 Apple Silicon MPS 或 CPU 上数秒即可完整复现。

---

## 前置条件与快速运行

- 外部仓库：`$OPENVLA_DIR`（默认 `$HOME/xwork/openvla`）
- 轻量隔离环境：`$OPENVLA_DIR/.venv`（Python 3.10 + `torch>=2.2.0,<2.5.0` + `transformers==4.40.1`
  + `tokenizers==0.19.1` + `timm==0.9.10` + `peft==0.11.1` + `draccus==0.8.0`，跳过 `tensorflow` /
  `dlimp` / `flash-attn`）

```bash
cd labs/vla-lab

# 1. 若目标机器尚未构建 OpenVLA 轻量 .venv，先一键构建
make sync-openvla

# 2. 跑 0->1 全景调试脚本（ActionTokenizer -> Prompt/Mask -> Forward 张量流 -> predict_action）
make openvla-flow

# 3. 跑单个专题实验（t1 ~ t6）
make openvla-topic TOPIC=t1

# 4. 一键运行全部 6 个专题并导出汇总报告至 .local/openvla-study-summary.md
make openvla-study
```

---

## 1. OpenVLA 整体架构总结

### 1.1 一句话本质

OpenVLA 是构建在 **Prismatic VLM** 底座之上的 7B 自回归 Vision-Language-Action (VLA) 模型：将连续
7-DoF 机器人末端动作离散化为 256 个等宽桶，直接覆写 **Llama-2 词表末尾最少使用的 256 个 Token**，
从而把「看图 + 听指令 → 输出控制动作」统一为标准的 VLM 下一 Token 预测任务。

```text
RGB 图像 (224×224)                      文本指令 ("pick up the bowl")
       │                                             │
       ├──► DINOv2 (ViT-L/14, 空间几何) ──┐           │ PurePromptBuilder:
       │      (取倒数第 2 层 256 patches) │           │ "In: What action should the robot take to ...?\nOut:"
       └──► SigLIP (ViT-SO400M/14, 语义) ─┤           │
              (取倒数第 2 层 256 patches) │           ▼
                                          ▼      Llama-2 Tokenizer + Embedding
                                 通道维拼接 (dim=2)
                                          │
                                          ▼
                               3层 FusedMLPProjector
                             (D_vis -> 4*D_vis -> D_llm -> D_llm)
                                          │
                                          ▼
           多模态序列拼接: [<BOS>, 256 个视觉 Patch Embeds, 文本指令 Embeds]
                                          │
                                          ▼
                                 Llama-2 7B Backbone
                        (训练: 仅对末尾 7 动作 + </s> 算 CrossEntropy Loss)
                        (推理: 自回归生成 7 个动作 Token ID)
                                          │
                                          ▼
                      ActionTokenizer 解码 (词表末尾 256 Token -> [-1, 1])
                                          │
                                          ▼
                   按数据集 [q01, q99] 分位数反归一化 (unnorm_key) -> 连续 7-DoF 动作
```

### 1.2 代码库「双轨实现」边界（阅读源码首要前提）

| 轨道 | 核心代码路径（位于 `$OPENVLA_DIR`） | 职责 |
| :--- | :--- | :--- |
| **原生 Prismatic 轨** | `prismatic/models/vlms/prismatic.py`<br>`prismatic/models/vlas/openvla.py`<br>`vla-scripts/train.py` | 配合 PyTorch FSDP + `draccus` (`prismatic/conf/vla.py`) 做大规模预训练与全量微调 |
| **HuggingFace 兼容轨** | `prismatic/extern/hf/{configuration,modeling,processing}_prismatic.py`<br>`vla-scripts/finetune.py` · `vla-scripts/deploy.py` | 完整镜像原生模型逻辑，封装为 `AutoModelForVision2Seq`，用于 PEFT LoRA 微调、REST 部署与真机/仿真评测 |

两条轨道权重通过 `vla-scripts/extern/convert_openvla_weights_to_hf.py` 互通；仓库根目录 `scripts/` 为
上游 `prismatic-vlms` 遗留的纯 VLM 脚本，研究 OpenVLA 时可跳过。

### 1.3 端侧（Apple Silicon 24 GB）学习能力边界

| 能力 | 24 GB Apple Silicon 可行性 | 结论与策略 |
| :--- | :---: | :--- |
| 源码精读 + 离线 6 专题机制实验 | **完全可行（秒级）** | 本目录 6 个脚本全量在 MPS 上约 24 秒跑通 |
| 轻量环境单步调试 `prismatic.*` | **完全可行** | 需注意 `prismatic/__init__.py` 级联导入 `rlds -> dlimp -> tensorflow`，轻量环境通过 `_common.stub_rlds_if_missing()` 无侵入绕开 |
| 加载真实 `openvla-7b` 单图推理 | **勉强可行（~15 GB 权重）** | 需改 `attn_implementation="sdpa"` 与 `mps`，预留 ~20 GB 磁盘 |
| `train.py` (FSDP) / `finetune.py` (LoRA) | **不可直接跑** | 硬编码 CUDA / `flash-attn` / `bitsandbytes`，7B LoRA 需 >=27 GB 显存，OXE/Bridge 数据 >120 GB |

---

## 2. 六专题学习计划与实验脚本索引

| 专题 | 脚本 | 核心关注点 | 对应 OpenVLA 源码 | 当前状态 |
| :---: | :--- | :--- | :--- | :---: |
| **全景** | `debug_openvla_flow.py` | 串联 `ActionTokenizer` → `PurePromptBuilder` + `-100` Mask → `forward` 逐层张量 → `predict_action` | 全链路 | 已完成 |
| **专题 1** | `t1_action_tokenizer.py` | 256-bin 边界数学、`[q01, q99]` vs `[min, max]`、`29871` 空 Token | `prismatic/vla/action_tokenizer.py`<br>`prismatic/models/vlas/openvla.py` | **已精讲** |
| **专题 2** | `t2_vision_and_forward.py` | DINOv2+SigLIP 双视觉拼接、`LayerScale` 补丁、Projector、5 种 Stage 冻结 | `prismatic/models/backbones/vision/dinosiglip_vit.py`<br>`prismatic/models/vlms/prismatic.py`<br>`prismatic/extern/hf/modeling_prismatic.py` | 脚本就绪，待精讲 |
| **专题 3** | `t3_rlds_oxe_pipeline.py` | OXE Magic Soup++ 混合权重、多本体 `configs.py`、`RLDSBatchTransform` | `prismatic/vla/datasets/datasets.py`<br>`prismatic/vla/datasets/rlds/oxe/{mixtures,configs}.py` | 脚本就绪，待精讲 |
| **专题 4** | `t4_fsdp_training_strategy.py` | `VLARegistry` 实验矩阵、FSDP `auto_wrap_policy` 切分粒度、梯度累积与调度 | `prismatic/conf/vla.py`<br>`prismatic/training/strategies/fsdp.py`<br>`vla-scripts/train.py` | 脚本就绪，待精讲 |
| **专题 5** | `t5_lora_deploy_eval.py` | PEFT LoRA (`all-linear`) 与 `merge_and_unload`、`json_numpy`、LIBERO 两大陷阱 | `vla-scripts/{finetune,deploy}.py`<br>`experiments/robot/{robot,openvla}_utils.py` | 脚本就绪，待精讲 |
| **专题 6** | `t6_architecture_evolution.py` | 自回归 vs OFT 并行 Chunk 解码延迟对比、256-bin vs FAST DCT 频域压缩 | 结合专题 1–5 源码与实测 | 脚本就绪，待精讲 |

---

## 3. 已沉淀专题结论

### 专题 1 已沉淀结论：动作表征、词表映射与 `q01/q99` 归一化

1. **覆写词表末尾 256 个 Token 而非新增 Embedding**（`action_tokenizer.py:13-48`）：
   - Llama-2 SentencePiece 词表（32000）按频次排序，尾部 256 个槽位（`31744..31999`）几乎不出现在机器人指令中；直接覆写可保持 `embed_tokens` / `lm_head` 维度零改动。
   - **HF 轨关键细节**（`modeling_prismatic.py:503-505`）：训练时为 GPU Tensor Core 对齐把词表 pad 到 64 倍数（`32064`），因此 `OpenVLAForActionPrediction` 解码前必须先减回 `pad_to_multiple_of`（`32064 - 64 = 32000`），否则动作索引整体偏移 64 格。
2. **256 个边界点 vs 255 个区间中心的边界折叠**（`action_tokenizer.py:31-68`）：
   - `np.linspace(-1, 1, 256)` 切出 255 个等宽区间（单区间宽 `2/255 ≈ 0.00784`，最大量化半宽误差 `1/255 ≈ 0.00392`）。
   - `action == +1.0` 踩在右端点上使 `np.digitize` 返回 `256`（Token ID `31744`），解码时必须通过 `np.clip(discretized - 1, 0, 254)` 将其安全折叠到最后一个区间中心 `+0.99608`。
   - `action_token_begin_idx = 32000 - (256 + 1) = 31743` 多减 1，保证训练指标筛选 `action_gt > action_token_begin_idx` 严格包含最小动作 Token `31744`。
3. **`[q01, q99]` 分位数归一化抗离群点与多本体保护**（`rlds/utils/data_utils.py:76-101`、`openvla.py:94-120`）：
   - 实测（`t1_action_tokenizer.py` 实验 1.2）：`[-0.03, +0.03] m` 正常动作混入 1% `±0.50 m` 离群毛刺时，`[min, max]` 会导致正常动作仅占 `17 / 256` 个桶（分辨率坍塌 15 倍），而 `BOUNDS_Q99` 让正常动作完整保留 `255 / 256` 个桶。
   - 配套保护：`zeros_mask` 将未使用的自由度（`min == max`）强制清零；`mask[-1] = False` 保护二值夹爪维；`unnorm_key` 解决多机器人联合训练时的物理尺度映射。
4. **推理时必须补特殊空 Token `29871`（`▁`）**（`openvla.py:58-64`、`modeling_prismatic.py:510-515`）：
   - 训练时 `"Out: <actions>"` 冒号后的空格会被 Llama SentencePiece 切成独立 Token `29871`；推理时输入以 `"Out:"` 结尾缺少该 Token，不手动补齐会导致第 1 步预测成 `29871`、整个 7 维动作右移错位 1 维。

### 关键跨专题基准实测数据（Apple M4 Pro MPS，微型模型对照）

- **LoRA 注入与合并**（`t5_lora_deploy_eval.py`）：`target_modules="all-linear"` 同时覆盖 `vision_backbone`（98 层）、`projector`（3 层）与 `language_model`（15 层）；3 步微调 Loss `10.4749 -> 9.9292`；`merge_and_unload()` 合并前后 logits 最大数值差异 `2.26e-06`。
- **架构演进延迟与压缩**（`t6_architecture_evolution.py`）：
  - 并行解码（OFT 风格，单次前向出 8 步 Chunk）：`19.45 ms` vs 原生 OpenVLA 自回归 8 步：`460.17 ms`（**23.7x 加速**）。
  - FAST 风格 DCT-II + 量化压缩 50Hz 32 步 × 7 维轨迹：从 `224` 个离散 Token 压至 `60` 个非零频域系数（压缩 `3.7x`，尚未叠加 BPE）。

> 专题 2–6 精讲结论将随着后续学习由用户或后续 Agent 逐一追加至本节，并同步更新 [../AGENTS.md](../AGENTS.md) 中的进度台账。
