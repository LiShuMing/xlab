# `04-verified-cache/` — SIEVE 与 S3-FIFO 缓存淘汰引擎（Rattle vs C++20）

本实验对齐本仓库的 `labs/cache`（[ALGORITHMS.md](../../cache/ALGORITHMS.md) 中的 SIEVE NSDI'24 与 S3-FIFO SOSP'23 语义），以**零节点堆分配的连续槽位池 + 复用无边界检查开放寻址 `LinearMap`** 实现 Rattle 与 C++20 两份严格同构的对照版本：

- **SIEVE（NSDI'24）**：固定容量侵入式环形槽位池 + 淘汰游标 `hand` + 1-bit `visited` 位；命中零移动链表节点，未命中时 `hand` 巡游并顺手清零 `visited`（至多扫描 2 圈必终止并找到受害者）。
- **S3-FIFO（SOSP'23）**：10% `Small` FIFO + 90% `Main` FIFO + 90% 仅键 `Ghost` FIFO，驻留项携带 2-bit 饱和频率计数（`0..3`），命中仅递增计数不重排队列。
- **确定性三段混合轨迹（200,000 次访问 × 5 轮 × 2 策略 = 2,000,000 次缓存操作，容量 `C = 4,096`）**：
  1. 80,000 次偏斜热点访问（80% 落入前 1,024 热键）；
  2. 40,000 次顺序一次性扫描穿插 10% 热键点查（检验抗扫描能力）；
  3. 80,000 次热点漂移与工作集复用。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| [rattle/src/main.rt](rattle/src/main.rt) | Rattle 实现：无边界检查 `LinearMap` + SIEVE/S3-FIFO 槽位池引擎、不变量自检与 200 万次操作基准 |
| [cpp/cache_bench.cc](cpp/cache_bench.cc) | C++20 同构对照实现（同槽位池与 `LinearMap`，与 Rattle 命中数/晋升数/校验和逐位一致） |

## 运行命令

```sh
# 1. 运行 Rattle 正确性与契约审计（免容器）
python3 labs/verified-kernels/lab.py run-examples --only cache-sieve-s3fifo

# 2. 运行 Rattle dev / Rattle -O3 vs C++20 -O3 单核绑核对拍
python3 labs/verified-kernels/lab.py bench-compare --only cache-sieve-s3fifo --repeats 5
```
