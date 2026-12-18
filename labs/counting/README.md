# counting —— 并行计数问题与 ARM64 硬件行为实验

参考 Paul E. McKenney 的 *Is Parallel Programming Hard, And, If So, What Can You Do About It?*（`perfbook` 第 5 章 *Counting*），用现代 C11 `<stdatomic.h>` 实现一套覆盖完整演进谱系的 7 种并行计数器，并在 **ARM64（Apple Silicon）** 上量化验证弱内存序、原子指令演进（LL/SC vs LSE）、128 字节缓存行伪共享与读写混合交叉点。

## 环境与前置条件

- **当前实测环境**：ARM64 macOS（Apple Silicon，**Apple M4 Pro：10 P-core + 4 E-core，128B 缓存行，macOS Darwin 24.5.0**）。
- **跨平台抽象（`common/os_platform.h`）**：通过 `OS_MACOS` / `OS_LINUX` / `OS_WINDOWS` 与 `ARCH_ARM64` / `ARCH_X86_64` 宏统一封装线程、互斥锁（POSIX `pthread_mutex_t` / Windows `SRWLOCK`）、单调高精度计时、休眠、缓存行对齐、CPU 拓扑与亲和性/QoS，便于直接扩展到 Linux 与 Windows：
  - **Linux（ARM64 / x86_64）**：`Makefile` 自动检测平台，直接 `make test && make bench` 即可；`os_thread_tune_worker` 自动按 `pthread_setaffinity_np` 绑核。
  - **Windows（MSVC / Clang-CL / MinGW-w64）**：`01`~`05` 与 `07` 均零 POSIX 依赖，可用 Clang-CL/MSVC 直接编译（例如 `clang-cl /std:c11 /O2 /Icommon impl\05_lim_atomic.c bench\bench_runner.c`）；`06_lim_sig.c` 依赖 `OS_HAS_POSIX_SIGNALS`（已用宏隔离，Windows 上建议用 `05_lim_atomic.c` 或基于 `FlushProcessWriteBuffers()` 扩展）。
- **工具链**：Apple Clang 17+ / GCC 11+ / Clang-CL、`make`、`objdump`。

## 目录结构与 7 种实现谱系

```text
labs/counting/
├── common/
│   ├── os_platform.h          # OS_MACOS/OS_LINUX/OS_WINDOWS & ARCH_* 宏、锁/线程/计时/对齐/绑核抽象
│   └── counter.h              # 统一计数器接口（编译期链接，避免间接调用污染快路径）
├── impl/
│   ├── 01_atomic.c            # T0 基线：全局 atomic_fetch_add（对照 perfbook count_atomic.c）
│   ├── 02_stat_perthread.c    # T1a 统计计数：每线程局部普通读写（对照 count_stat.c）
│   ├── 03_stat_end.c          # T1b 生命周期：支持动态线程退出汇总（对照 count_end.c）
│   ├── 04_lim_simple.c        # T2 近似上限：本地额度 + 全局锁 balance（对照 count_lim.c）
│   ├── 05_lim_atomic.c        # T3 精确上限：64-bit 位打包 + 本地 CAS + 原子窃取（对照 count_lim_atomic.c）
│   ├── 06_lim_sig.c           # T4 精确上限：零原子 RMW 快路径 + SIGUSR1 4 状态窃取机（对照 count_lim_sig.c）
│   └── 07_striped.c           # T5 工程对照：Striped 无竞争本地原子加（类 LongAdder / per-CPU）
├── tests/test_invariants.c    # 守恒性、线程动态启停、上下界不变量与多轮 fill/drain 压测
├── bench/bench_runner.c       # 统一压测驱动（支持线程数、读写比、batch、repeats 中位数、公平性 fair）
└── Makefile
```

| 梯队 | 实现 | 快路径同步开销 | 上下界控制 | 读复杂度 |
| :--- | :--- | :--- | :--- | :--- |
| T0 | `01_atomic` | 跨核竞争原子 RMW（`ldadd` / `ldxr+stxr`） | 无 | $O(1)$ |
| T1a | `02_stat_perthread` | 纯本地 `ldr/add/str`（零锁、零 RMW） | 无 | $O(N)$ |
| T1b | `03_stat_end` | 纯本地 `ldr/add/str`（退出时加锁归并） | 无 | $O(N)$ + 锁 |
| T2 | `04_lim_simple` | 纯本地 `ldr/add/str`（额度用尽加锁借还） | 近似上下界 | $O(N)$ + 锁 |
| T3 | `05_lim_atomic` | 本地无竞争 `cas`（慢路径 `swpal` 窃取） | **精确上下界** | $O(N)$ + 锁 |
| T4 | `06_lim_sig` | `ldapr`（RCpc acquire）+ 纯读写 + 编译器屏障 | **精确上下界** | $O(N)$ + 锁 |
| T5 | `07_striped` | 本地无竞争 `ldadd` | 无 | $O(S)$ |

## 快速开始

```sh
cd labs/counting

make all               # 编译全部 7 个测试、7 个基准及 ARM64 专项对照二进制（产物落在 bin/）
make test              # 运行 7 种实现的正确性与上下界不变量压测
make test-tsan         # 开启 ThreadSanitizer (-fsanitize=thread) 验证零数据竞态
make disasm            # 反汇编对比各实现的 ARM64 counter_add 快路径指令
make bench             # 运行完整 4 组基准实验（可用 DURATION_MS=300 缩短时间）
make report            # 采集 CSV 基准并导出 .local/bench-report.json（bench-report-v1）
make clean             # 清理 bin/
```

单独运行某一实现并输出 CSV，或将 CSV 转换为符合 `docs/contracts/bench-report-v1.schema.json` 契约的 JSON 供 [lab-viewer](../lab-viewer/README.md) 聚合展示：

```sh
./bin/bench_06_lim_sig --threads 8 --batch 4096 --duration-ms 500 --csv
python3 -m unittest tests/test_report.py -v
```

---

## ARM64 关键实现细节与反汇编核验

### 1. Apple Clang 下强制生成 ARMv8.0 LL/SC 的坑
在 `arm64-apple-darwin` 上，Apple Clang 默认 `-mcpu` 为 `apple-m1`（自带 `+lse`），仅传 `-march=armv8-a+nolse` 不会关闭 LSE。必须同时传 **`-mcpu=generic -march=armv8-a+nolse -mno-outline-atomics`** 才能真正生成 ARMv8.0 的 `ldxr/stxr` 循环。

实测反汇编对比（`make disasm`）：

```asm
; bench_01_atomic_llsc (-mcpu=generic -march=armv8-a+nolse -mno-outline-atomics)
LBB5_1:
    ldxr    x9, [x8]
    add     x9, x9, x0
    stxr    w10, x9, [x8]
    cbnz    w10, LBB5_1

; bench_01_atomic_lse (-march=armv8.1-a)
    ldadd   x0, x8, [x8]

; bench_02_stat_perthread (CACHE_LINE_SIZE=128 -> lsl #7)
    lsl     x9, x9, #7
    ldr     x11, [x10, x9]
    add     x8, x11, x8
    str     x8, [x10, x9]
```

### 2. `06_lim_sig` 在 ARM64 弱内存序下的同步边界
- **必须先 `acquire` 读 `theft`，再读 `counter` / `countermax`**：防止 ARM64 推测读在观测到 `THEFT_IDLE`（由 flusher 以 `stlr` 释放）之前提前读到旧的 `countermax`。
- Apple M4 上编译器将 `memory_order_acquire` 映射为 ARMv8.3 的 **`ldapr`**（Load-Acquire RCpc，无需等待前置 `stlr` 排空），比传统 `ldar` 更轻量。
- 所有 7 个实现（含信号窃取状态机 `06_lim_sig`）均已通过 `make test` 及 `make test-tsan`（TSan 零告警）。

---

## Apple M4 Pro 实测结果（10 P-core + 4 E-core，128B Cache Line）

> 测试参数：`DURATION_MS=300 WARMUP_MS=80 batch=1024`，单位为 **Mops/s**（越高越好）。

### 实验 1：纯写多核扩展性（1 → 14 线程）

| 实现 | T=1 | T=2 | T=4 | T=8 | T=10 (满 P-core) | T=14 (含 E-core) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `01_atomic`（跨核竞争 `ldadd`） | 360.8 | 202.7 | 108.4 | 35.4 | **33.3** | 83.6 |
| `02_stat_perthread`（纯本地读写） | 982.8 | 1946.9 | 3826.5 | 6038.0 | **7330.2** | 6424.4 |
| `03_stat_end`（含线程退出归并） | 950.2 | 1901.8 | 3092.8 | 6668.4 | **7514.0** | 6761.0 |
| `04_lim_simple`（近似上限） | 778.9 | 1256.7 | 1625.0 | 1035.1 | 1011.1 | 1006.8 |
| `05_lim_atomic`（本地 `cas` 精确上限） | 464.6 | 877.8 | 1401.3 | 934.3 | 825.0 | 906.2 |
| `06_lim_sig`（信号窃取精确上限） | 655.6 | 1203.5 | 1469.8 | 1038.8 | 922.4 | 972.5 |
| `07_striped`（无竞争本地 `ldadd`） | 552.6 | 1088.0 | 1746.7 | 2842.2 | **4447.3** | 3463.4 |

**核心结论：**
1. **三层开销拆解（T=10）**：跨核竞争原子加（`33.3 Mops/s`，`300 ns/op`） → 消除跨核竞争后的本地原子加 `07_striped`（`4447 Mops/s`，**133×**） → 进一步消除原子 RMW 的纯读写 `02_stat`（`7330 Mops/s`，**220×**）。
2. **精确上限快路径对比（T=1）**：`06_lim_sig`（`655.6 Mops/s`）利用 `ldapr` 避开原子 CAS，单核快路径比 `05_lim_atomic`（`464.6 Mops/s`）快 **41%**；高并发下当 `batch=1024` 时，三类限额计数器受限于每 512 次操作一次的全局锁补充，吞吐收敛至 ~1000 Mops/s（调大 `--batch` 可线性抬升该平台）。
3. **异构核拐点**：线程数超过 10 个 P-core（T=14）时，线程溢出至 E-core 并与系统后台任务争抢，无锁纯写实现总吞吐小幅回落。

### 实验 2：ARM64 v8.0 LL/SC（`ldxr/stxr`）vs v8.1+ LSE（`ldadd`）

| 线程数 | `v8.0-llsc` (Mops/s) | `v8.1-lse` (Mops/s) | LSE / LLSC |
| ---: | ---: | ---: | ---: |
| 1 | 439.3 | 385.6 | 0.88× |
| 2 | 143.4 | 216.7 | 1.51× |
| 4 | 128.5 | 134.4 | 1.05× |
| 10 | 56.3 | 86.9 | **1.54×** |
| 14 | 49.1 | 112.9 | **2.30×** |

单核无竞争下 LL/SC 一次命中略快；高并发（10~14 线程）下 LL/SC 因排他监视器频繁失效重试持续塌缩，LSE 领先达 **1.5× ~ 2.3×**。

### 实验 3：Apple Silicon 128B 缓存行伪共享（`8B` vs `64B` vs `128B`）

| 线程数 | `cl=8` (Mops/s) | `cl=64` (x86 习惯对齐) | `cl=128` (M4 真实缓存行) | `128B` vs `64B` |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 924.6 | 819.8 | 961.4 | 1.17× |
| 2 | 743.9 | 1672.1 | 1938.9 | 1.16× |
| 4 | 996.2 | 2608.8 | 3772.7 | 1.45× |
| 8 | 789.4 | 3973.0 | 6618.9 | 1.67× |
| 10 | 617.9 | 3765.0 | **8013.9** | **2.13×** |

> 沿用 x86 的 `alignas(64)` 在 Apple Silicon 上会让相邻两个线程的计数器落进同一个 128B 缓存行，10 核下直接损失 **53% 吞吐**；不对齐（8B）则损失 **92% 吞吐**（13× 差距）。

### 实验 4：读写混合比例对 $O(N)$ 读开销的影响（T=8）

| 读比例 | `01_atomic` | `02_stat_perthread` | `04_lim_simple` | `07_striped` |
| ---: | ---: | ---: | ---: | ---: |
| 0.0% | 51.9 | 5538.5 | 1003.5 | 3981.9 |
| 0.1% | 37.3 | 4064.0 | 633.4 | 3051.7 |
| 1.0% | 36.2 | 2223.0 | 284.2 | 1375.8 |
| 10.0% | 47.8 | 472.4 | 77.5 | 326.6 |

当读比例上升到 10% 时，`02_stat_perthread` 扫描全部 64 槽位时吞吐从 5538 降至 472 Mops/s；在优化为仅扫描活跃区间 `0..max_tid` 后，T=8 `read=10%` 立即从 **472 提升至 1662 Mops/s（3.52×）**。

### 实验 5：限额计数器 `batch` 大小与全局锁天花板（T=8，纯写）

| `batch` | `04_lim_simple` (Mops/s) | `05_lim_atomic` (Mops/s) | `06_lim_sig` (Mops/s) | `06_lim_sig` vs `05_lim_atomic` |
| ---: | ---: | ---: | ---: | ---: |
| 256 | 407.2 | 304.1 | 373.1 | +22.7% |
| 1024 | 996.6 | 897.2 | 1004.0 | +11.9% |
| 8192 | 4440.7 | 3292.2 | 4024.0 | +22.2% |
| 65536 | **5807.7** | **3645.6** | **4982.0** | **+36.7%** |

> 当 `batch` 放大到 `65536` 解除全局互斥锁瓶颈后，零原子 RMW 快路径的 `06_lim_sig` 在 8 核下依然稳定领先 `05_lim_atomic` **36.7%**；同时修复 macOS 异构核 QoS 策略（仅在 `T <= P_cores` 时设 `USER_INTERACTIVE`）后，`02_stat_perthread` 在 T=10/14 分别达到 **9439 / 9982 Mops/s**（`fair=0.95 / 0.68`，其中 0.68 正好反映 E-core 与 P-core 的算力比），而 `01_atomic` 在 T=10 暴露出严重的缓存行粘性饥饿（`fair=0.27`）。

---

## 参考来源

- 算法设计演进与状态机模型参考 Paul E. McKenney, *Is Parallel Programming Hard, And, If So, What Can You Do About It?*（`perfbook`），第 5 章 *Counting* 及上游示例仓库 `CodeSamples/count/`（上游代码许可为 GPLv2）。本目录源码为使用标准 C11 `<stdatomic.h>` 面向 ARM64 独立重写的教学与基准实现。
