# 验证记录

日期：2026-11-08。机器：Apple M4 Pro，24GB 统一内存，macOS 15.5 arm64。
Python 3.11.15，torch 2.15.0，transformers 5.22.2；精确依赖见 `uv.lock`。

## 已执行

- CPU 单元检查：33 项通过，覆盖解析器、分数、重复数字、split、权重加载、HF 对照、
  SFT 标签/冻结/累积/checkpointing、GRPO 优势/梯度、恢复、配对比较、trace 与报告转义。
- MPS doctor：FP32 与 BF16 的小张量 forward/backward/AdamW 检查均通过，未启用 CPU fallback。
- CPU 与 MPS 随机小模型：cached/full、padding、eager/SDPA 通过；SFT 三更新、GRPO 两更新。
- 小模型 GRPO 初始 ratio=1，所有组奖励为零时任务梯度为零。
- CPU checkpoint：optimizer、RNG 恢复后下一次更新与连续训练精确一致。
- 凑数正式快照：1000 train / 200 dev / 400 test / 200 OOD，语义主键跨 split 不重叠。

## 官方 Qwen3-0.6B 检查

固定 revision：`c1899de289a04d12100db370d81485cdf75e47ca`。

- HF CPU FP32 参考与手写模型 MPS FP32：最大 logits 差 `9.73e-5`，平均 `9.75e-6`。
- cached/full 最大差 0；eager/SDPA 和单条/左 padding 最大差约 `1.24e-5`。
- 基础参数 596,049,920；rank16 adapter 10,092,544；共享 embedding 检查通过。
- MPS FP32 与 BF16 均执行了三个真实 SFT 更新，梯度有限，基础参数无梯度。
- 修正后 MPS FP32 GRPO 执行两次更新，更新前 ratio=1、初始 KL=0；
  第二组奖励为 `[0, 1, 1, 0]`，梯度范数约 2.97，rollout/full 最大 logprob 差约 `2.41e-5`。
- 正式 dev-quick 50 题、每题一候选、temperature=0.7、最多 64 输出 token：
  成功率 0/50，50 条均为表达式解析失败，12 条截断。输出普遍附解释或 Markdown。
  这一结果用于定位协议学习问题，不是完整 dev/test/OOD 成绩。
- 推理 benchmark 完成 eager 无 cache、eager cache、SDPA cache 各三轮，固定 32 输出 token；
  九次 token IDs 一致。系统有显著换页与背景负载，因此不把测得吞吐当作稳态性能承诺。

## 实测发现及处理

本机 torch 2.15.0 的 BF16/MPS 在 no_grad 与 grad-enabled full forward 之间存在差异，
一次固定回答的最大 logprob 差约 0.333。早期 BF16 GRPO 因此出现 ratio 偏移与伪 KL，
对应 run 已标为 invalidated，不能用于选模。

当前旧策略与参考评分改用 grad-enabled 后立即 detach，与 live policy 路径一致。
rollout/full logprob gap 超过 0.05 或更新前 current/old 差超过 1e-4 即拒绝更新。
默认 GRPO 保持 FP32；没有把 BF16 小张量探针或 SFT 可用解释成 BF16 GRPO 可用。

真实小集的三步 SFT/两步 GRPO 仅有两道开发题，不提供训练收益的统计证据。
随机小模型检查不证明预训练模型有任务能力；没有宣称 200/100 更新正式候选已完成。

## 复核命令

```bash
bash lab.sh test
python3 ../../tools/test_lab_isolation.py
uv run --locked python scripts/validate_real.py
```

最后一条在隔离小快照中检查 Base → SFT → 完整恢复 → GRPO → 配对比较。
运行后 `.local/acceptance/<时间戳>/summary.json` 记录各 run 与验收状态。
本次真实 MPS 全链路验收已通过，记录目录为 `.local/acceptance/20261108-211331-826706/`：
Base、三步 SFT、完整恢复到第四步、两步 GRPO、两组严格同协议配对比较和 HTML 报告均完成。
仓库独立性守卫通过三项检查；该守卫是仓库维护检查，不是本项目运行依赖。

原始本机产物均位于忽略的 `.local/`，文档不含机器标识符或进程清单。
本记录不是整个 xlab 的构建认证。

## 2026-11-28 CUDA 与输出层验证

RTX 5070 Ti，WSL2，PyTorch `2.10.0+cu128`。CUDA FP32/BF16 doctor 均通过。
随机小模型完成 3 步 SFT、2 步 GRPO、checkpoint 保存和评测。CUDA 测试验证了
优化器和设备 RNG 恢复，并对拍了保留位置的 FP32 logits、KV Cache、LoRA 梯度。
全套 40 项测试通过，Hugging Face 对照使用 Transformers 5.22.2。

单层随机 Qwen3 使用 151,936 词表、BF16 基座、FP32 LoRA、256-token 输入和 KV
Cache。两组各预热 5 次，交错测量各 30 次，采用 CUDA Event 中位数。
保留全部 logits 与仅保留末位的预填充耗时分别为 5.88 ms 和 5.40 ms。
相对常驻基线的峰值已分配显存分别为 76.19 MiB 和 13.00 MiB。
这次 BF16 首 token 贪心结果一致，末位 logits 最大绝对差为 0.5。
该结果只覆盖单层预填充，正式 Qwen3 权重和任务正确率仍需独立验证。

## 2026-11-28 真实 Qwen3-0.6B CUDA 验收

同一张 RTX 5070 Ti，PyTorch `2.10.0+cu128`、Transformers `5.22.2`，使用 FP32，
CUDA SDPA 和 rank 16 LoRA。[官方 Qwen3-0.6B 固定版本](https://huggingface.co/Qwen/Qwen3-0.6B/tree/c1899de289a04d12100db370d81485cdf75e47ca) 的 safetensors 通过完整 SHA-256 校验。
此处 Base 指同一份官方权重在加载训练 adapter 前的基线。

| 阶段 | 更新和游标 | 验收 dev 正确数 | 峰值已分配显存 |
| --- | --- | ---: | ---: |
| Base | 仅评测 | 0/8 | 2,412.17 MiB |
| SFT | 3 / 3 | 1/8 | 2,632.56 MiB |
| 完整恢复 | 从 3 恢复至 4 / 4 | 1/8 | 2,605.78 MiB |
| GRPO | 2 / 2 | 1/8 | 2,654.44 MiB |

每个验收 dev 为两题、每题四候选。Base 八条输出均因格式解析失败。
GRPO 两步更新前 ratio 均为 1.0，缓存与全量评分的最大 logprob 差为 `8.29e-6`。
第一组四个奖励均为零，梯度为零。第二组奖励为 `[1, 1, 0, 1]`，梯度范数为 2.916。
分段恢复通过优化器及 CUDA RNG 状态加载。修复了评测收到 `cuda:0` 时同步和
RNG 快照的设备识别，并复跑了 40 项测试。两题结果用于流程验收。

### Logits A/B

用恢复后第 4 步的同一份 final adapter，在另建的 Countdown dev 快照上评测 24 题。
每题一候选，FP32、seed 42、temperature 0.7、输出上限 64，启用相同 KV Cache。
两次分别按完整→按需、按需→完整执行。权重常驻后计时，墙钟涵盖分词、生成、判题和
评测落盘。只切换输出层投影范围。耗时为两个整轮的中位数，显存为 PyTorch allocator 峰值。

| 输出投影 | 24 题整轮墙钟 | 峰值已分配 | 峰值保留 | dev 正确率 |
| --- | ---: | ---: | ---: | ---: |
| 完整 logits | 30.19 s | 2,382.66 MiB | 2,482 MiB | 3/24（12.5%） |
| 按需 logits | 30.69 s | 2,363.05 MiB | 2,380 MiB | 3/24（12.5%） |

四次各生成 290 token。每轮 A/B 的 24 条 token 序列和判题结果逐条一致。
已分配峰值下降 19.61 MiB。相对常驻基线的额外峰值由 61.78 MiB 降至 42.17 MiB。
本轮未观察到端到端提速。KV Cache 路径在预填充后每步只输入一个 token，
因此减少输出投影的位置主要发生在预填充阶段。

四阶段日志和报告位于 `.local/acceptance/20261128-221704-387564/`。
A/B 逐题结果、权重与环境指纹和总表位于 `.local/logits-ab/20261128-222109-540859/`。
