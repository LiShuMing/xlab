# `03-verified-hashmap/` — 开放寻址线性探测哈希表（Rattle vs C++20）

本实验对齐本仓库的 `labs/hashmap`（`LinearMap` 开放寻址线性探测 + 墓碑删除 + SplitMix64 `Mix` 整数哈希），提供 **Rattle** 与 **C++20** 两份严格同哈希、同扩容阈值、同查询轨迹与同校验和的对照实现：

- **同源哈希函数**：与 `labs/hashmap/maps/maps.h` 完全一致的 64 位整数混合函数 `mix(u64)`。
- **开放寻址不变量**：容量恒为 2 的幂（`mask = cap - 1`）、占用率阈值 `0.75`（保证槽位中恒至少存在 1 个 `Empty` 槽，从而保证探测循环必终止）；Rattle 版本在探测热循环中通过无越界检查的 `slot_at` / `slot_at_mut` 访问槽位。
- **确定性对照负载**：`N = 65,536` 个 `u64` 键（表容量 `131,072` 槽），`16,384` 次 50% 命中/50% 未命中洗牌查询 × `200` 轮（共 `3,276,800` 次查找），外加 `4,096` 组 `churn`（删/插替代/删替代/恢复）动态正确性校验。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| [rattle/src/main.rt](rattle/src/main.rt) | Rattle 实现：开放寻址线性探测表、无边界检查槽位访问、327 万次查找基准与动态 churn 自检 |
| [cpp/hashmap_bench.cc](cpp/hashmap_bench.cc) | C++20 同算法对照实现（与 Rattle 校验和逐位一致） |

## 运行命令

```sh
# 1. 运行 Rattle 正确性与契约审计（免容器，直接调用 PATH 中的 rattle）
python3 labs/verified-kernels/lab.py run-examples --only hashmap-linear

# 2. 运行 Rattle dev vs Rattle -O3 --whole-program vs C++20 -O3 绑核性能对拍并导出 bench-report-v1.1
make -C labs/verified-kernels bench-compare
```
