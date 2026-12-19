# AGENTS.md — labs/llm-system（Tier 3 推理引擎、RLVR 训练与机制实验台）

先读根 `RULES.md` 与 `AGENTS.md`。修改训练子模块前必读 [training/AGENTS.md](training/AGENTS.md)。

## 四层结构与依赖方向

- `mechanisms/`（FlashAttention-2 / RingAttention / Selective SSM 微对拍）
- `engine/`（mini-vLLM、Paged KV、投机解码、Metal/Triton 算子、Sparse MoE）
- `training/`（Qwen3 + LoRA + SFT/GRPO）
- `bridge/`（`engine/` + `training/` 融合桥接，反向禁止被底三层依赖）

## 硬性不变量

1. **CPU 离线冒烟必过**：`make -C labs/llm-system test-engine-cpu` 须在无 GPU、无真实模型权重的环境下可执行。
2. **权重、检查点与日志隔离**：模型下载、LoRA checkpoint、评估日志一律写入 `.local/` 或外部缓存，严禁提交大文件。
3. **诚实标注后端**：MPS / CUDA / CPU 路径测试结果分别记录，严禁把 CPU 冒烟冒充 CUDA/Metal 实机验证。

## 验证命令

```bash
python3 tools/lab.py test llm-system
python3 tools/lab.py lint llm-system
```

## 已知陷阱

- 投机解码或 Paged KV 调度改动必须与逐 token 贪婪参考解码做逐位一致（token-for-token）对拍，防止 KV block 回收错位引发静默乱码。
