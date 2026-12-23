# `05-verified-concurrency/` — 无锁并发结构：Chase-Lev 双端队列与精确上限计数器（Rattle vs C++20）

本实验对齐本仓库的 `labs/runtime/pool`（Work-Stealing 线程池）与 `labs/counting/impl/05_lim_atomic.c`（`perfbook` 原子打包精确上限计数器），验证多线程无锁内存序与精确资源守恒不变量，并提供 Rattle 与 C++20 同构 4 线程对拍：

1. **Chase-Lev 无锁工作窃取双端队列（Work-Stealing Deque）**：
   - 容量 4,096（2 的幂环形缓冲），owner 线程无锁 `push`/`pop`，3 个 thief 线程并发 CAS `steal`。
   - **Exactly-Once 所有权压力断言**：投入 `200,000` 个唯一任务 ID（`1..=200,000`），全部被消费完后逐个验证 `seen[id] == 1`（零丢任务、零重复执行）且任务和严格等于 `20,000,100,000`。
2. **Perfbook `05_lim_atomic` 精确上限计数器（Packed Atomic Limit Counter）**：
   - 每线程将 `(counter: u32, countermax: u32)` 打包进单个 64 位缓存行对齐原子字，快路径本线程 CAS 零锁递增；全局余额不足时慢路径通过 `atomic_exchange(0, AcqRel)` 原子窃回全部线程本地预留，保证严格守恒。
   - **4 线程 4× 超额并发压测**：总上限 `100,000`，4 线程各尝试 `add(1)` `100,000` 次（共 `400,000` 次尝试），断言严格准入 `100,000`、拒绝 `300,000`、随后并发 `sub(1)` 精确归零 `0`。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| [rattle/src/main.rt](rattle/src/main.rt) | Rattle 实现（`std::sync::atomic` + `std::thread::scope` + `Mutex`）：Chase-Lev 4 线程压测 + 上限计数器 4 线程压测 |
| [cpp/concurrency_bench.cc](cpp/concurrency_bench.cc) | C++20 同构对照实现（`std::atomic` + `std::thread` + `std::mutex`，校验和逐位一致） |

## 运行命令

```sh
# 1. 运行 Rattle 多线程无锁正确性与契约审计（免容器）
python3 labs/verified-kernels/lab.py run-examples --only concurrency-lockfree

# 2. 运行 Rattle dev / Rattle -O3 vs C++20 -O3 4 核绑核对拍
python3 labs/verified-kernels/lab.py bench-compare --only concurrency-lockfree --repeats 5
```
