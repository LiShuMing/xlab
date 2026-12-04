# maze：一题多解与它撑起的 GRPO

实验线：`maze-multisol-v1`。数据、配置与产物在 `.local/maze-multisol/`，
GRPO 对照组在 `.local/maze-1024/grpo-runs/`，与既有实验并存，不覆盖旧结果。

## 结论

一题多解把 SFT 的 pass@1 拉低 3.4 个百分点，再让 GRPO 把这 3.4 个点补回来。
补完之后，它仍然不如"直接拿最短解 SFT 的权重做 GRPO"。

2×2 因子设计（dev 200 题，pass@1）：

| | 无 GRPO | GRPO 100 步 | GRPO 带来的变化 |
| --- | --- | --- | --- |
| 最短解 SFT | 0.1600 | **0.1725** | +0.0125 |
| 多解 SFT | 0.1263 | 0.1613 | +0.0350 |

行看是数据的效应：多解把两个起点各拉低 3.4 和 1.1 个百分点。
列看是 GRPO 的效应：两个起点各提升 1.25 和 3.5 个百分点。
最好的格子是最短解加 GRPO（0.1725），但它相对纯 SFT 也不显著
（`+0.0125`，95% CI `[-0.0063, +0.0312]`，insufficient_evidence）。

GRPO 确实在工作，机制也能被逐题看到：它把"偶尔对"收敛成"稳定对"。
问题是它能利用的题太少——dev 上只有 25 道题在 4 个候选里出现分歧，
其余 175 道要么全对要么全错，组内标准差为零，拿不到梯度。

## 1. 为什么是一题多解

`MAZE-CURRICULUM.md` 定位到的根因是：4×4 的参考答案恒为 6 个字符，
训练集里每张网格只有一条答案，于是"输出长度 = 网格尺寸"这张映射表与
"看障碍绕路"在数据上无法区分，模型没有理由学后者。3×3 课程只是给映射表
加了一行（3 → 4），没有增加行内多样性，所以无效。

一题多解直接攻击这一点：同一张 4×4 网格，同时给出长度 6、8、10 的正确答案。
长度不再能由尺寸推断，模型只能看具体障碍。

### 1.1 枚举方法

`maze_paths` 在题内做深度优先枚举，只收目标长度恰好的路径，靠"曼哈顿距离
大于剩余步数"剪枝。verifier 本来就不要求最短，所以绕路解与最短解等价。

300 道真实题的枚举结果：

| 可用长度组合 | 题数 |
| --- | --- |
| 6、8、10 | 135 |
| 6、8 | 99 |
| 只有 6 | 66 |

平均每题 2.23 条，300 题 0.01 秒。1000 道训练题展开后是 2039 行：

| 每题的答案条数 | 题数 |
| --- | --- |
| 1 | 294 |
| 2 | 373 |
| 3 | 333 |

答案长度分布：长度 6 有 1000 条、长度 8 有 706 条、长度 10 有 333 条。
展开出的 2039 条答案全部通过 verifier 复核（生成时只校验过最短解）。

### 1.2 评测口径没有变

`task_id` 的含义不变（仍由题目内容决定），train 内允许同一 `task_id` 多行。
dev/test/ood 仍是一题一行，哈希与 `maze-v1` 完全一致：

```
dev        hash_equal=True
test       hash_equal=True
ood        hash_equal=True
dev-quick  hash_equal=True
```

因此评测协议不变，上一轮的 baseline 与各 candidate 都能直接参与配对比较，
不需要重跑基准。

## 2. 多解 SFT：单用是负收益

200 步、与 `maze-1024-sft` 相同的预算，只换训练集（1000 行变 2039 行），
2.6 分钟一次跑完。

| 指标 | 4×4 SFT | 多解 SFT |
| --- | --- | --- |
| pass@1 | 0.160 | 0.126 |
| pass@4 | 0.220 | 0.235 |
| 混合组（对 1 至 3 个） | 25（12.5%） | 41（20.5%） |
| 全对题 | 19 | 6 |
| 全错题 | 156 | 153 |

配对比较：`delta = -0.0338`，CI `[-0.0563, -0.0125]`，判定 reject。

逐题配对：

| 变化 | 题数 |
| --- | --- |
| 完全不变 | 164 |
| 全错 → 有对的 | 9 |
| 有对的 → 全错 | 6 |
| 部分对且变差 | 20 |
| 部分对且变好 | 1 |

全对题从 19 掉到 6，20 道题在保持"有对有错"的前提下对得更少。
模型学到了一件事：同一张网格有多条合法路径；代价是它不再确定哪条能走通。
这是把确定性换成多样性，从任务分数看是亏的。

## 3. GRPO 把损失补回来了

从多解 SFT 的 `final.pt` warm start，100 步、group_size 4、学习率 1e-5、
kl_beta 0.02，5.1 分钟跑完。

| 指标 | 多解 SFT | 多解 + GRPO |
| --- | --- | --- |
| pass@1 | 0.1263 | 0.1613 |
| pass@4 | 0.235 | 0.190 |
| 混合组 | 41（20.5%） | 15（7.5%） |
| 全对题 | 6 | 23 |
| 全错题 | 153 | 162 |

配对比较：`+0.0350`，CI `[+0.0138, +0.0563]`，判定 accept。

分布的变化比均值更能说明发生了什么：GRPO 之后 4 个候选里出现 2 个正确的题
变成 0 道，混合组从 41 压到 15，全对题从 6 抬到 23。这是组内相对优化的行为：
某道题只要 4 个候选里有一个对，组内就有方差，advantage 会把策略推向正确方向；
全对组和全错组标准差为零，拿不到梯度，保持原样。

它没有创造新能力，只是把多解 SFT 制造的"不确定但有希望"收敛成稳定成功。

## 4. 但它没有超过直接监督

与纯 4×4 SFT 对照：`delta = +0.0013`，CI `[-0.0112, +0.0150]`，
判定 insufficient_evidence。200 题里 177 题行为完全相同。

于是补了对照组：从 4×4 SFT 的 `final.pt` warm start，同样 100 步 GRPO，
数据集换回 `maze-v1`，4.8 分钟跑完。

| 指标 | 4×4 SFT | 4×4 + GRPO |
| --- | --- | --- |
| pass@1 | 0.1600 | 0.1725 |
| pass@4 | 0.2200 | 0.2400 |
| 混合组 | 25（12.5%） | 26（13.0%） |
| 全对题 | 19 | 22 |
| 全错题 | 156 | 152 |

逐题配对（4×4 GRPO 相对 4×4 SFT）：完全不变 163 题，部分对变好 10 题、
变差 7 题，全错转有对 12 题，有对转全错 8 题。净增 7 道有信号的题。

与多解 GRPO 对照：`+0.0112`，CI `[-0.0037, +0.0275]`，同样 insufficient_evidence。

## 5. 为什么多解拖累了 GRPO

两种起点给 GRPO 的燃料不同：

| 起点 | 全对 | 混合（有梯度） | 全错（无梯度） |
| --- | --- | --- | --- |
| 4×4 SFT | 19 | 25 | 156 |
| 多解 SFT | 6 | 41 | 153 |

表面看多解给了 GRPO 更多燃料（41 对 25），GRPO 也确实用上了（+3.5 个百分点，
是 4×4 起点 +1.25 的两倍多）。但它同时把 13 道本来全对的题打散成了混合题。

GRPO 把这 41 道混合题收敛成 23 道全对，看起来是"学会了"；可这 23 道里有相当
一部分是 SFT 本来就做对的，只是被多解训练弄得不稳定，又被 GRPO 重新稳定回来。
一个"弄乱再学会"的循环，净产出接近零。

反过来，4×4 SFT 的 25 道混合题是自然方差：模型本来就在这些题上摇摆，GRPO 在
不牺牲已有 19 道全对的前提下把它们往正确方向推。这才是 GRPO 该被使用的位置。

结论：**多解监督制造的是人工方差，不是能力。** 它让 SFT 变差、让 GRPO 显得
有效，但整条链路没有超过不掺这一手的基线。

## 6. 局限

- 单 seed、单 LoRA 配置、SFT 200 步 + GRPO 100 步。100 步只消化了有方差题的一部分，
  加步数还有空间，但会加深对 dev 的选择偏差。
- dev 同时承担 `eval_every` 选模与最终报告，属于事后选择证据。
  test 与 OOD 从未参与任何决策，是唯一干净的检验集，本轮没有使用。
- 多解只覆盖长度 6、8、10。更长的绕路解没有枚举，66 道题（6.6%）仍只有一条答案。
- GRPO 的两个对照都在 dev 上比较，dev 与训练集不重叠，但同属 4×4 分布。

## 7. 下一轮候选

1. **把 GRPO 步数加到 300 至 500。** 每 100 步 5 分钟，成本极低。观察全对题是否
   继续上升、混合组是否被吃干净；若混合组归零，说明该起点已到上限。
2. **用 test split 做一次冻结验证。** 现有全部结论都在 dev 上且 dev 参与了选模。
   test 400 题从未用于任何决策，是唯一能回答"这是不是真的"的集合。
3. **不要再在 SFT 阶段加多解。** 已经证明它单独使用是 reject、配合 GRPO 也不如
   直接基线。它唯一的用处是作为 GRPO 机制的对照样本。
4. 若继续追分数，瓶颈是"全错题 152 道"，不是"混合组不够"。GRPO 对这批题无能为力，
   需要更大模型或更长 SFT，而不是更强的策略梯度。

## 8. 复现

```bash
cd labs/reasoning-lab

# 多解数据集：train 展开成 2039 行，dev/test/ood 与 maze-v1 一致
uv run --locked reasoning-lab data --task maze --output .local/data/maze-multisol-v1 \
  --seed 42 --difficulty L2 --train 1000 --dev 200 --test 400 --ood 200 \
  --multi-answer-lengths 6,8,10 --multi-answer-per-length 1

# 两条 SFT 路线
bash lab.sh run --config configs/maze-1024-sft.yaml
bash lab.sh run --config configs/maze-multisol-sft.yaml

# 两条 GRPO 路线（通过 --adapter 显式指定对应 SFT checkpoint，避免配置文件硬编码本机目录）
bash lab.sh run --config configs/maze-1024-grpo.yaml --adapter "$MAZE_SFT_RUN/checkpoints/best.pt"
bash lab.sh run --config configs/maze-multisol-grpo.yaml --adapter "$MULTISOL_SFT_RUN/checkpoints/best.pt"

# 五组配对比较
bash lab.sh compare <4x4-sft>/eval/dev <multisol-sft>/eval/dev-full \
  --output .local/maze-multisol/comparison-vs-4x4.json
bash lab.sh compare <multisol-sft>/eval/dev-full <multisol-grpo>/eval/dev-full \
  --output .local/maze-multisol/comparison-grpo-vs-sft.json
bash lab.sh compare <4x4-sft>/eval/dev <multisol-grpo>/eval/dev-full \
  --output .local/maze-multisol/comparison-grpo-vs-4x4.json
bash lab.sh compare <4x4-sft>/eval/dev <4x4-grpo>/eval/dev-full \
  --output .local/maze-1024/comparison-grpo-vs-sft.json
bash lab.sh compare <multisol-grpo>/eval/dev-full <4x4-grpo>/eval/dev-full \
  --output .local/maze-multisol/comparison-grpo-4x4-vs-grpo-multisol.json
```

## 附：五组配对比较

| 左 | 右 | delta | 95% CI | 判定 |
| --- | --- | --- | --- | --- |
| 4×4 SFT | 多解 SFT | -0.0338 | [-0.0563, -0.0125] | reject |
| 多解 SFT | 多解 GRPO | +0.0350 | [+0.0138, +0.0563] | accept |
| 4×4 SFT | 多解 GRPO | +0.0013 | [-0.0112, +0.0150] | insufficient_evidence |
| 4×4 SFT | 4×4 GRPO | +0.0125 | [-0.0063, +0.0312] | insufficient_evidence |
| 多解 GRPO | 4×4 GRPO | +0.0112 | [-0.0037, +0.0275] | insufficient_evidence |

## 附：产物清单

| 路径 | 内容 |
| --- | --- |
| `.local/data/maze-multisol-v1/` | 多解数据集，train 2039 行 |
| `.local/maze-multisol/sft-runs/20261110-215202-249544_maze_sft_42/` | 多解 SFT |
| `.local/maze-multisol/grpo-runs/20261110-215545-521681_maze_grpo_42/` | 多解起点 GRPO |
| `.local/maze-1024/grpo-runs/20261110-220316-067250_maze_grpo_42/` | 最短解起点 GRPO |
| `.local/maze-multisol/comparison-*.json` | 多解相关的三组配对 |
| `.local/maze-1024/comparison-grpo-vs-sft.json` | 最短解路线的 GRPO 收益 |
