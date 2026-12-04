# maze：3×3 课程能不能打破答案长度模板

实验线：`maze-curriculum-v1`。数据、配置与产物都在 `.local/maze-curriculum/`，
与上一轮的 `maze-1024` 并存，不覆盖任何旧结果。

## 结论

不能，至少在这一组规模下不能。

三类证据一致指向同一件事：

1. **配对比较不显著。** 课程 SFT 对纯 4×4 SFT：pass@1 从 0.160 降到 0.151，
   `delta = -0.0088`，95% CI `[-0.0238, +0.0063]`，判定 `insufficient_evidence`。
   点估计略负，区间跨零。
2. **混合组比例确实上升了，但代价是稳定性。** 有梯度的题（4 个候选里对 1 至 3 个）
   从 25 题升到 32 题（12.5% → 16.0%），同时全对题从 19 题掉到 14 题。
   多出来的"信号"主要来自原本会做的题开始摇摆，而不是原本不会的题被攻克。
3. **课程本身没被学会。** 在全部 51 道 3×3 上，模型 pass@1 只有 0.172、pass@4 0.451，
   75% 的失败仍是撞墙。注意这 51 道全部出现在训练集里，属于内测，分数已经偏高。

所以瓶颈不在"3×3 占训练集的比例"，而在一个更早的前提：
**路径更短并不等于更容易学会。** 3×3 与 4×4 对 0.6B + LoRA 200 步来说，
是同一道难题的两个尺寸，不是两个难度。

## 1. 实验设计

上一轮结论给出的第一条杠杆是"把 3×3 加入训练，看是否形成按网格判断步数的行为"。
落地时先量了题目空间，得到一个硬约束。

### 1.1 3×3 只有 51 道题

3×3 网格里 S 固定在 (0,0)、G 固定在 (2,2)，其余 7 格各是墙或通路，共 128 种布局。
枚举后只有 51 种从 S 可走到 G，且这 51 种的解长度全部是 4：

```
3x3 distinct solvable: 51
path length dist: {4: 51}
total layouts: 128
```

4×4 的答案恒为 6（S(0,0) 到 G(3,3) 的曼哈顿距离），3×3 恒为 4。
两个尺寸各自对应一个固定长度，这一点在解读结果时是关键。

### 1.2 交错而不是追加

训练按数据游标顺序取样本，200 步只覆盖 train 的前 200 行。如果把 3×3 追加到末尾，
它永远不会被训练到。所以生成器新增了 `extra_train`：先按原顺序生成四个 split，
再把简单档按每 4 条基础样本插 1 条的方式交错进 train。

```python
for index, row in enumerate(splits["train"]):
    merged.append(row)
    if (index + 1) % every == 0:
        merged.append(easy[((index + 1) // every - 1) % len(easy)])
```

结果：train 从 1000 行变成 1250 行，其中 3×3 有 250 行；前 200 步实际看到
160 道 4×4 加 40 道 3×3。

### 1.3 dev/test/ood 一个字节都没变

课程化只改训练集。三个评测 split 的哈希与 `maze-v1` 完全一致：

| split | maze-v1 | maze-curriculum-v1 | hash 相同 |
| --- | --- | --- | --- |
| train | 1000 | 1250 | 否 |
| dev | 200 | 200 | 是 |
| test | 400 | 400 | 是 |
| ood | 200 | 200 | 是 |
| dev-quick | 50 | 50 | 是 |

这带来一个直接后果：评测协议的 `task_hash` 只由 dev 题集决定，所以本轮基线
**不需要重跑**。实测两份 summary 的 `protocol` 字段逐字段相同，配对比较直接可用。
原计划的 60 分钟 baseline 被取消，机器时间省下来了。

### 1.4 预算与上一轮一致

`max_new_tokens` 1024、`max_length` 1280、temperature 0.7、每题材 4 个候选、
SFT 200 步、LoRA rank/alpha 16/16、learning rate 1e-4。和 `maze-1024` 唯一的差别
就是训练集。

## 2. 结果

### 2.1 三个指标的对照

| 指标 | baseline | 4×4 SFT | 课程 SFT |
| --- | --- | --- | --- |
| pass@1 | 0.000 | 0.160 | 0.151 |
| pass@4 | 0.000 | 0.220 | 0.230 |
| 有梯度的题（对 1 至 3 个） | 0 | 25（12.5%） | 32（16.0%） |
| 全错题 | 200 | 156 | 154 |
| 全对题 | 0 | 19 | 14 |
| 失败分类 | format 800 | wall 672 | wall 671、not_at_goal 6、format 2 |
| 评测耗时 | 3592 s | 99 s | 125 s |

课程的 pass@4 高了 1 个百分点、pass@1 低了 0.9 个百分点，两者都在 200 题的噪声内。
"有梯度的题"从 25 升到 32 是本轮唯一方向明确的变化。

### 2.2 逐题配对：87% 的题没动

同一套 dev 题、同一候选 seed，直接对齐每一题：

| 变化 | 题数 |
| --- | --- |
| 完全不变 | 174 |
| 全错 → 有对的 | 9 |
| 有对的 → 全错 | 7 |
| 部分对且变差 | 10 |

净增加 2 道有信号的题。剩下的 7 道"新信号"来自全对题退化：19 道全对里有 5 道
不再稳定全对，退化后落在 1 到 3 对的区间，于是被计入混合组。

这解释了为什么混合组上升而 pass@1 下降：模型没有变强，只是变得不那么自信。
对 GRPO 来说这不完全是坏事（有梯度总比零梯度好），但不能把它说成能力提升。

## 3. 诊断：3×3 也没学会

用 `final.pt` 在 51 道 3×3 全集上评测（`diag-3x3`）：

| 指标 | 3×3 | 4×4 |
| --- | --- | --- |
| pass@1 | 0.172 | 0.151 |
| pass@4 | 0.451 | 0.230 |
| 失败分类 | wall 154、not_at_goal 8、format 7 | wall 671 |

3×3 的 pass@1 只比 4×4 高 2 个百分点。这 51 道题全部出现在训练集里（250 行 3×3
由 51 道循环而来），前 200 步实际覆盖其中 40 道，所以这是一次内测。内测 17% 说明
模型既没有记住这 51 道，也没有从中抽出可迁移的规则。

"路径更短所以更容易"这个假设因此不成立：3×3 的失败率（75% 撞墙）和 4×4（84% 撞墙）
是同一个量级，差别远小于"少走两步"应该带来的差别。

## 4. 为什么长度模板打不破

4×4 的参考答案全部是最短解，长度恒为 6；3×3 恒为 4。训练数据里不存在"同一个网格、
不同长度的正确解"这样的样本，所以模型完全可以只学到一张映射表：

```
边长 4 → 输出 6 个方向
边长 3 → 输出 4 个方向
```

这张表和"看障碍、绕开障碍"在训练集上无法区分，因为训练集里每个网格只有一条答案。
要打破它，必须让同一个网格出现多条不同长度、都正确的答案，让"长度"不再能由网格尺寸
单独决定。3×3 只是给映射表加了一行，没有增加行内的多样性。

这也解释了逐题配对的 174 题不变：模型的主体行为由 4×4 的最短解决定，3×3 只在
少数边界样本上改变了末端 token 数。

## 5. 配对比较与成本

| 比较 | delta | 95% CI | 判定 |
| --- | --- | --- | --- |
| 课程 SFT vs baseline | +0.1513 | [+0.1088, +0.1963] | accept |
| 课程 SFT vs 4×4 SFT | -0.0088 | [-0.0238, +0.0063] | insufficient_evidence |

第一条说明 SFT 本身有效（baseline 全 format 失败，SFT 后格式问题只剩 2 例）。
第二条是本次实验要回答的问题，答案是没有可测量的收益。

成本：课程 SFT 200 步分两轮跑完（首轮 48 秒到第 160 步触发 paging_slowdown，
用 `latest.pt` 续跑 3.3 分钟到 200 步），合计约 4 分钟；dev 全量评测 125 秒；
3×3 诊断 26 秒。baseline 的 3592 秒没有重跑。

## 6. 局限

- 单 seed、单 LoRA 配置、单 200 步预算。结论的适用范围不超出这个设置。
- 3×3 只有 51 道题，且与训练集重叠，诊断分数是乐观估计，不能当作泛化能力。
- 只考察最短解。任务本身允许任意合法路径，但训练数据里没有非最短解，
  所以"会不会绕路"这个问题没有被测试。
- `insufficient_evidence` 不等于"证明没有效果"，只说明 200 题的量级分辨不出
  小于 2 个百分点的差别。

## 7. 下一轮候选

按信息量排序，而不是按实现成本：

1. **多解监督。** 对同一道 4×4，用 BFS 枚举多条合法路径（长度 6、8、10），
   作为多条训练记录。这是唯一能直接让"长度"脱离网格尺寸的动作，也和本次
   诊断的根因对应。需要改动数据生成与去重键（从 task_id 改为 task_id + answer）。
2. **先把可学性拉起来，再谈 GRPO。** 课程化失败说明 0.6B + 200 步在 4×4 上
   只到 15% 附近。继续这个配置做 GRPO，有效信号只有 32 道题，且同题候选强相关，
   预期收益有限。更稳的顺序是换更大模型或更长训练，先把 SFT 推到 50% 以上。
3. **不要在 3×3 比例上继续加码。** 已测到的证据是：即使 51 道题全部进入训练集，
   模型也没有学会它们。加大比例只会让更多步数花在同一张映射表的重复上。

## 8. 复现

```bash
cd labs/reasoning-lab

# 数据集：3×3 全集插入 train，dev/test/ood 与 maze-v1 一致
uv run --locked reasoning-lab data --task maze --output .local/data/maze-curriculum-v1 \
  --seed 42 --difficulty L2 --train 1000 --dev 200 --test 400 --ood 200 \
  --extra-maze-size 3 --extra-count 51 --extra-every 4

# 课程 SFT；被 paging_slowdown 中断时用 latest.pt 续跑
bash .local/maze-curriculum/resume-loop.sh

# 配对比较（左为上一轮 candidate，右为本轮 candidate，协议相同）
bash lab.sh compare \
  .local/maze-1024/candidate/20261110-004630-635438_maze_eval_42/eval/dev \
  .local/maze-curriculum/sft-runs/20261110-201656-861375_maze_sft_42/eval/dev-full \
  --output .local/maze-curriculum/comparison-vs-4x4.json

# 3×3 诊断
uv run --locked python .local/maze-curriculum/eval-3x3.py \
  .local/maze-curriculum/sft-runs/20261110-201656-861375_maze_sft_42/checkpoints/final.pt \
  .local/maze-curriculum/diag-3x3
```

## 附：产物清单

| 路径 | 内容 |
| --- | --- |
| `.local/data/maze-curriculum-v1/` | 课程数据集，train 1250 行 |
| `.local/maze-curriculum/sft-runs/` | 两次 SFT 运行（首次 paging 中断 + 续跑一圈） |
| `.local/maze-curriculum/sft-runs/*/eval/dev-full/` | 200 题 × 4 候选的逐题结果 |
| `.local/maze-curriculum/diag-3x3/` | 51 道 3×3 的诊断评测 |
| `.local/maze-curriculum/comparison.json` | 课程 SFT vs baseline |
| `.local/maze-curriculum/comparison-vs-4x4.json` | 课程 SFT vs 纯 4×4 SFT |
| `.local/maze-curriculum/resume-loop.sh` | paging 中断后的续跑脚本 |
| `.local/maze-curriculum/eval-3x3.py` | 3×3 诊断脚本 |
