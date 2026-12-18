# xlab 项目路由索引

更新日期：2026-11-29。相对路径属于 xlab；外部链接指向已迁移项目的当前仓库。

本表按当前目录、实际源码和构建清单整理，包含语言实验室、独立项目、
工作区成员、跨语言应用及第三方子模块。目录存在不代表已验证构建成功；
Windows 原生支持范围以 [WINDOWS.md](WINDOWS.md) 为准。

## 使用方式

本索引不将“目录存在”视为测试通过；每个项目的环境与最小验证命令写在该项目自己的 README 里。
`pylab` 是语言/算法/数据库学习实验；
`labs/llm/` 下 `env`、`train`、`bench` 分别负责环境、训练实验和评测。

1. 已知项目名：搜索项目名或路径，例如 `query-engine`、`py-email`。
2. 已知需求：先查下面的“按任务路由”，再进入对应语言表。
3. 修改代码前：读取目标目录的 `AGENTS.md` 和构建清单；
   README 中的历史设计不一定等于当前实现。
4. “旧目录”保留用于定位，不应当作为可运行项目入口。
5. 第三方声明不等于 gitlink；先查本文末尾的状态说明，不要默认递归下载全部依赖。

## 按任务路由

| 需求或关键词 | 优先定位 |
| --- | --- |
| Linux 配置总览、容器监控、CPU/NUMA、网络/存储、perf/BPF、基准测试 | [kernel-lens](labs/linux/kernel-lens/README.md) |
| macOS / Apple Silicon GPU、CPU、内存压力、推理进程、vLLM 性能 TUI | [mac-lens](labs/mac-lens/README.md) |
| LLM 可观测性、Prometheus、OpenTelemetry、Jaeger、SSE 请求链路 | [llm-observability](labs/llm-observability/README.md) |
| Datus-Agent、Data Agent、语义层 Dosi、EXPLAIN 熔断、OTLP 追踪、Cygnus 治理元数据 | [datus-lab](labs/datus-lab/README.md)、[验证方案](labs/datus-lab/PLAN.md)、[实测报告](labs/datus-lab/RESULTS.md) |
| Blender、3D 渲染、Cycles Metal、EEVEE、bpy 脚本、LLM 3D 协同、天文日地月模型 | [blender-labs](labs/blender-labs/README.md)、[原理剖析](labs/blender-labs/ARCHITECTURE.md)、[学习路径](labs/blender-labs/LEARNING_PATH.md)、[LLM 协同分析](labs/blender-labs/LLM_WORKFLOW.md) |
| 工作日记、菜单栏、提醒、SwiftUI | [carina/apps/daylog](https://github.com/LiShuMing/carina/tree/main/apps/daylog)（刻白，已迁移） |
| Kubernetes、控制面、MVCC、Informer | [labs/k8s-lab/](labs/k8s-lab/) |
| LLM 训练与推理实验 | [labs/llm/train/](labs/llm/train/) |
| Ray Task/Actor、资源调度、Ray Data、shuffle、对象生命周期 | [labs/raylab/](labs/raylab/) |
| 缓存淘汰与准入、FIFO/LRU/LFU/SLRU/W-TinyLFU/ARC | [labs/cache/](labs/cache/) |
| 并行计数、perfbook 第 5 章、LL/SC vs LSE、缓存行伪共享 | [labs/counting/](labs/counting/) |
| SlateDB、OpenDAL、阿里云 OSS、存算分离 LSM、Writer Fencing、Foyer 缓存 | [labs/slatedb-oss/](labs/slatedb-oss/)、[内核剖析](docs/systems/slatedb/slatedb-deep-dive.md) |
| TypeScript 实验报告可视化、JSON 基准聚合对比面板 | [labs/lab-viewer/](labs/lab-viewer/) |
| Qwen3 本机持续实验、LoRA、SFT、GRPO、凑数/迷宫/SQL 程序奖励 | [labs/llm-system/training/](labs/llm-system/training/) |
| C++ 数据结构、并发、协程、COW、一致性哈希 | [cc/cclab/](cc/cclab/) |
| LeetCode、LCR、面试题、基础算法 | [cc/algo/](cc/algo/)、[rust/rlab/tools/leetcode/](rust/rlab/tools/leetcode/)、[python/pylab/](python/pylab/) |
| KV、MemTable、SkipList、Arena | [labs/tinykv/](labs/tinykv/) |
| 向量化执行、Hash Aggregate、Join、Sort、Top-N | [vela/execution/](https://github.com/LiShuMing/vela/tree/main/backends/cpp/execution/) |
| 线程池、work stealing、任务调度 | [labs/runtime/pool/](labs/runtime/pool/)、[rust/rlab/tools/thread-pool/](rust/rlab/tools/thread-pool/) |
| MPMC、MPSC、队列内存回收 | [rust/rlab/tools/lockfree-queue/](rust/rlab/tools/lockfree-queue/) |
| Bloom、Split Block、XOR Filter | [rust/rlab/tools/bloom_filter/](rust/rlab/tools/bloom_filter/) |
| 数据库、SQL、存储引擎 | 原 `rust/rdb/` 已移除；相关实验见 [vela](https://github.com/LiShuMing/vela) |
| Volcano、Cascades、优化器算法对照 | [labs/query-optimizer/](labs/query-optimizer/) |
| 多数据库优化器源码分析 | [labs/optimizer-research/optimizer-evidence](labs/optimizer-research/optimizer-evidence)、[labs/optimizer-research/optimizer-scanner](labs/optimizer-research/optimizer-scanner) |
| LLVM、JIT、表达式编译 | [labs/interpreter/jit/](labs/interpreter/jit/) |
| OCaml、函数式编程、AST、解释器、常量折叠 | [ocaml/](ocaml/)、[学习教程](ocaml/TUTORIAL.md) |
| Lean 4、归纳证明、优化正确性、定理证明 | [lean4/](lean4/)、[学习教程](lean4/TUTORIAL.md) |
| 增量计算、IVM、DBSP、差分数据流 | [labs/ivm/](labs/ivm/)（含 [Stream 代数](labs/ivm/dbsp/) 与 [SQL/Iceberg 验证器](labs/ivm/sql-verifier/README.md)），第三方见 `rust/thirdparty/` |
| Linux io_uring、异步 I/O、Reactor | [labs/async-io/uring/](labs/async-io/uring/)、[labs/runtime/reactor/](labs/runtime/reactor/)、[labs/async-io/server/](labs/async-io/server/) |
| 缺页、页表遍历、TLB、RCU 宽限期与 stall | [labs/linux/](labs/linux/)、[rcu 笔记](labs/linux/rcu/README.md) |
| eBPF、bpftrace、sched_ext 调度器、libbpf CO-RE、RingBuffer、BPF Verifier、XDP | [labs/ebpf/](labs/ebpf/)、[深度原理与讲稿](labs/ebpf/DEEP_DIVE.md)、[实测结果](labs/ebpf/RESULTS.md) |
| eBPF、bpftrace、sched_ext、libbpf CO-RE、RingBuffer、Verifier、XDP | [labs/ebpf/](labs/ebpf/)、[实测结果](labs/ebpf/RESULTS.md) |
| SIMD、AVX2、汇编、系统调用、栈与 libc 链接 | [labs/lowlevel/](labs/lowlevel/) |
| LLVM IR、opt pass、优化器、SSA | [labs/lowlevel/llvm/](labs/lowlevel/llvm/)（含手写 IR、自写 new PM 插件与逐 pass diff） |
| Python C API、Cython、嵌入式 Python | [cc/projects/cpython/](cc/projects/cpython/) |
| Iceberg、Java/JVM、Spark、Scala、Groovy | [java/xlab-iceberg/](java/xlab-iceberg/)、[java/xlab-itest/](java/xlab-itest/) |
| LLM 数学/代码评测、Strata benchmark | [labs/llm/bench/](labs/llm/bench/) |
| Strata 只读代码审查 | [python/projects/strata-review/](python/projects/strata-review/) |
| AI 沙盒、Agent 工作台 | [orion](https://github.com/LiShuMing/orion)、[lyra](https://github.com/LiShuMing/lyra) |
| 邮件、newsletter、Gmail 摘要 | [Lyra email-digest](https://github.com/LiShuMing/lyra/tree/main/modules/email-digest) |
| 产品 release notes、数据库产品情报 | [carina/modules/product-intelligence](https://github.com/LiShuMing/carina/tree/main/modules/product-intelligence) |
| 技术信号、X/Reddit、OpenCLI、日报 | [carina/modules/tech-radar/](https://github.com/LiShuMing/carina/tree/main/modules/tech-radar/) |
| LLM 深度研究报告 | [carina/modules/research-report](https://github.com/LiShuMing/carina/tree/main/modules/research-report) |
| Git 变更分析、仓库收集 | [lyra/modules/developer-tools](https://github.com/LiShuMing/lyra/tree/main/modules/developer-tools) |
| 投资、周期、股票 | [invest-lab](https://github.com/LiShuMing/invest-lab)、[lyra/backend/invest/](https://github.com/LiShuMing/lyra/tree/main/backend/invest/) |
| 心理陪护、对话记忆、微信 | [lyra/backend/ego/](https://github.com/LiShuMing/lyra/tree/main/backend/ego/)、[lyra/backend/wechat/](https://github.com/LiShuMing/lyra/tree/main/backend/wechat/) |
| 个人知识工作台、采集、日报、博客与文库 | [carina](https://github.com/LiShuMing/carina/tree/main) |
| 统一个人工作台、技术雷达、投资与对话 | [lyra/](https://github.com/LiShuMing/lyra/tree/main/) |
| 个人上下文、llm-wiki、Go API | [lyra/llm-wiki/](https://github.com/LiShuMing/lyra/tree/main/llm-wiki/) |
| PyTorch、micrograd、自动求导 | [labs/llm/torch/](labs/llm/torch/) |
| NumPy、pandas、Jupyter | [labs/llm/numpy-pandas/](labs/llm/numpy-pandas/) |
| scikit-learn、表格预测、Pipeline、防数据泄漏、HistGB、概率校准、LLM 路由器 | [labs/sklearn/](labs/sklearn/)、[学习计划](labs/sklearn/STUDY_PLAN.md) |
| GPU、CUDA/ROCm、本地模型 | [labs/llm/env/](labs/llm/env/) |
| GPU Roofline、CUDA/Triton 融合算子、CUDA Graph、单卡共享干扰 | [labs/gpu-kernel/](labs/gpu-kernel/) |
| 迷你推理引擎、Paged KV、Continuous Batching、Prefix Cache、投机解码、Metal/Triton PagedAttention、GRPO Rollout 桥接 | [labs/llm-system/](labs/llm-system/)（[engine](labs/llm-system/engine/) / [bridge](labs/llm-system/bridge/)） |
| NanoJev、System-1 并行决策模型、boolean/choice/score 概率推理、Apple Silicon MPS | [labs/nanojev/](labs/nanojev/) |
| Windows 构建、兼容性 | [tools/build-windows.ps1](tools/build-windows.ps1)、[WINDOWS.md](WINDOWS.md) |

## 主题实验室（labs/）

按机制组织、语言只是实现手段的实验。每个 lab 自包含（可在目录内直接构建/运行），
放置规则与独立性约束见 [labs/README.md](labs/README.md)。

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [labs/linux/](labs/linux/) | 内核机制的用户态镜像：缺页/RSS、页表遍历、TLB 微基准，以及 pthread 模拟 RCU 宽限期（自报 QS、强制 QS、stall 检测；对应 Linux 7.0.0 `kernel/rcu/tree.c`） | [README](labs/linux/README.md)、[Makefile](labs/linux/Makefile)、[rcu 笔记](labs/linux/rcu/README.md) |
| [labs/ebpf/](labs/ebpf/) | Linux eBPF 实机实验台：bpftrace Page Cache / Futex 两段延迟、Linux 7.0 `sched_ext` 双 DSQ 调度器、libbpf CO-RE + RingBuffer + Verifier 画廊、TCP `netem` 与 XDP 拦截 | [README](labs/ebpf/README.md)、[DEEP_DIVE](labs/ebpf/DEEP_DIVE.md)、[RESULTS](labs/ebpf/RESULTS.md)、[Makefile](labs/ebpf/Makefile) |
| [labs/ebpf/](labs/ebpf/) | Linux 7.0 eBPF 实验台：`bpftrace` Page Cache/Futex 观测、`sched_ext` 双 DSQ 调度器、`libbpf + CO-RE + RingBuffer` 与 Verifier 画廊、TCP `netem` 与 XDP 拦截 | [README](labs/ebpf/README.md)、[Makefile](labs/ebpf/Makefile)、[RESULTS](labs/ebpf/RESULTS.md) |
| [labs/linux/kernel-lens/](labs/linux/kernel-lens/) | Rust 系统配置总览、容器资源观测、可选 CPU/内存/线程/TCP 回环/文件基准 | [README](labs/linux/kernel-lens/README.md)、[Cargo.toml](labs/linux/kernel-lens/Cargo.toml) |
| [labs/mac-lens/](labs/mac-lens/) | Rust macOS 推理性能 TUI：整机 Apple GPU/CPU/内存压力、swap、磁盘/网络、候选进程及可选回环 vLLM Prometheus | [README](labs/mac-lens/README.md)、[Cargo.toml](labs/mac-lens/Cargo.toml) |
| [labs/llm-observability/](labs/llm-observability/) | 本地 LLM 可观测性平台：原生 Prometheus/Jaeger、系统 exporter、流式 traces 与生命周期脚本 | [README](labs/llm-observability/README.md)、[pyproject.toml](labs/llm-observability/pyproject.toml) |
| [labs/datus-lab/](labs/datus-lab/) | Datus-Agent 四阶段本地验证实验台：零拷贝环境体检、OTLP 追踪配置、四大机制确定性反例验证、实机 E2E 与 Cygnus 治理元数据脱敏导出 | [README](labs/datus-lab/README.md)、[PLAN](labs/datus-lab/PLAN.md)、[RESULTS](labs/datus-lab/RESULTS.md)、[Makefile](labs/datus-lab/Makefile) |
| [labs/blender-labs/](labs/blender-labs/) | Blender 5.x 内核原理、学习路径、LLM 空间自省+视觉审片双闭环分析，及 Cycles Metal 陀螺仪 / EEVEE 日-地-月 3D 渲染实验 | [README](labs/blender-labs/README.md)、[ARCHITECTURE](labs/blender-labs/ARCHITECTURE.md)、[LEARNING_PATH](labs/blender-labs/LEARNING_PATH.md)、[LLM_WORKFLOW](labs/blender-labs/LLM_WORKFLOW.md)、[Makefile](labs/blender-labs/Makefile) |
| [labs/llm/](labs/llm/) | 大模型三阶段：GPU 环境与诊断、Tiny Transformer 训练、量化评测 | [README](labs/llm/README.md)、[train](labs/llm/train/README.md)、[bench](labs/llm/bench/README.md) |
| [labs/sklearn/](labs/sklearn/) | LLM 时代 scikit-learn 四周学习计划与 8 组可复现实验：防泄漏 Pipeline、切分、正则化对拍、HistGB、概率校准/阈值、置换重要性、无监督异常与 LLM 路由 | [README](labs/sklearn/README.md)、[STUDY_PLAN](labs/sklearn/STUDY_PLAN.md)、[lab.py](labs/sklearn/lab.py) |
| [labs/gpu-kernel/](labs/gpu-kernel/) | 单卡 GPU Roofline 标定、CUDA C++ / Triton 融合算子、CUDA Graph 与单卡多进程干扰实验 | [README](labs/gpu-kernel/README.md)、[Makefile](labs/gpu-kernel/Makefile)、[RESULTS](labs/gpu-kernel/RESULTS.md) |
| [labs/llm-system/](labs/llm-system/) | 一体化 LLM 推理引擎与 RLVR 后训练实验室：mini-vLLM Serving 引擎（[engine/](labs/llm-system/engine/)）、真实 Qwen3 LoRA/SFT/GRPO 后训练（[training/](labs/llm-system/training/)）及零拷贝 Paged KV / COW / Metal MSL 桥接层（[bridge/](labs/llm-system/bridge/)） | [README](labs/llm-system/README.md)、[Makefile](labs/llm-system/Makefile)、[engine/RESULTS](labs/llm-system/engine/RESULTS.md) |
| [labs/nanojev/](labs/nanojev/) | NanoJev（0.6B 并行 System-1 决策模型）跨平台构建、权重管理、三原语冒烟与本地服务调度环境 | [README](labs/nanojev/README.md)、[Makefile](labs/nanojev/Makefile)、[pyproject.toml](labs/nanojev/pyproject.toml) |
| [labs/daft/](labs/daft/) | Daft native 列式执行、batch 与 UDF 可复现实验 | [README](labs/daft/README.md)、[实验入口](labs/daft/lab.py) |
| [labs/raylab/](labs/raylab/) | Ray 调度、数据流水线、shuffle、故障恢复与对象生命周期实验 | [README](labs/raylab/README.md)、[启动器](labs/raylab/lab.py)、[依赖](labs/raylab/requirements.txt) |
| [labs/cache/](labs/cache/) | 六种缓存策略的确定性轨迹重放、行为观测和离线报告 | [README](labs/cache/README.md)、[Makefile](labs/cache/Makefile)、[CMakeLists](labs/cache/CMakeLists.txt) |
| [labs/k8s-lab/](labs/k8s-lab/) | 纯标准库 mini Kubernetes 控制面（Go 1.26.2）：MVCC store、apiserver、informer、workqueue、ReplicaSet controller、kubelet 模拟 | [README](labs/k8s-lab/README.md)、[go.mod](labs/k8s-lab/go.mod)、[AGENTS](labs/k8s-lab/AGENTS.md) |
| [labs/ivm/](labs/ivm/) | 增量视图维护（Incremental View Maintenance）与 DBSP 代数结构原型：join 增量公式、ZSet/Stream | [README](labs/ivm/README.md)、[Python join](labs/ivm/pyivm/ivm.py)、[Rust](labs/ivm/rust/README.md)、[dbsp](labs/ivm/dbsp/dbsp.py) |
| [labs/slatedb-oss/](labs/slatedb-oss/) | SlateDB + OpenDAL 阿里云 OSS 存算分离 E2E、Foyer 缓存/Group Commit 基准、薄 HTTP KV 服务与 DuckDB 同桶对比 | [README](labs/slatedb-oss/README.md)、[Cargo.toml](labs/slatedb-oss/Cargo.toml) |
| [labs/lab-viewer/](labs/lab-viewer/) | 零依赖 TypeScript 实验报告聚合器与离线 HTML/Markdown 对比面板 | [README](labs/lab-viewer/README.md)、[package.json](labs/lab-viewer/package.json) |
| [labs/hashmap/](labs/hashmap/) | 哈希表策略、固定键 perfect hash 对照与离线性能报告 | [README](labs/hashmap/README.md)、[CMakeLists](labs/hashmap/CMakeLists.txt) |
| [labs/counting/](labs/counting/) | 参考 `perfbook` 第 5 章的 7 种并行计数器实现与 ARM64 LL/SC vs LSE、128B 缓存行伪共享实测 | [README](labs/counting/README.md)、[Makefile](labs/counting/Makefile) |
| [labs/lowlevel/](labs/lowlevel/) | 贴硬件的优化三件套：SIMD 的标量/SSE（Streaming SIMD Extensions）/AVX2（Advanced Vector Extensions 2）写法对照、NASM（Netwide Assembler）系统调用与 libc 链接教程、LLVM（Low Level Virtual Machine）18 的 IR（Intermediate Representation）四层实验 | [README](labs/lowlevel/README.md)、[Makefile](labs/lowlevel/Makefile)、[llvm](labs/lowlevel/llvm/README.md) |

## C、C++ 及扩展工具

`cc/projects/` 是独立项目集合；其余目录是语言实验室或辅助工具。
保留磁盘上的原始拼写，例如 `extentions`、`py-extention`、`learn-balel`。

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [cc/cclab/](cc/cclab/) | 核心 C++ 实验室；数据结构、并发、协程、COW | [README](cc/cclab/README.md)、[AGENTS](cc/cclab/AGENTS.md)、[CMakeLists](cc/cclab/CMakeLists.txt) |
| [cc/algo/](cc/algo/) | 算法与刷题集合 | [README](cc/algo/README.md)、[Makefile](cc/algo/Makefile) |
| [cc/ccbench/](cc/ccbench/) | C++ benchmark 实验室 | [CMakeLists](cc/ccbench/CMakeLists.txt)、[build.sh](cc/ccbench/build.sh) |
| [cc/srlab/](cc/srlab/) | SR Lab CMake scaffold 与实验；共享第三方依赖 | [README](cc/srlab/README.md)、[CMakeLists](cc/srlab/CMakeLists.txt) |
| [cc/projects/cpython/](cc/projects/cpython/) | Python/C/C++ 互操作项目集合 | [README](cc/projects/cpython/README.md) |
| [cc/projects/cpython/cpython/](cc/projects/cpython/cpython/) | 在 C++ 中嵌入 Python | [CMakeLists](cc/projects/cpython/cpython/CMakeLists.txt)、[main.cc](cc/projects/cpython/cpython/main.cc) |
| [cc/projects/cpython/py-extention/](cc/projects/cpython/py-extention/) | Python C API 与 Cython 扩展示例 | [setup.py](cc/projects/cpython/py-extention/setup.py) |
| [cc/projects/cpython/skiplist-extention/](cc/projects/cpython/skiplist-extention/) | SkipList 的 Python 原生扩展 | [CMakeLists](cc/projects/cpython/skiplist-extention/CMakeLists.txt)、[setup.py](cc/projects/cpython/skiplist-extention/setup.py) |
| [labs/interpreter/tree-walk/](labs/interpreter/tree-walk/) | Flex/Bison 词法、语法、AST 与解释执行 | [README](labs/interpreter/tree-walk/README.md)、[CMakeLists](labs/interpreter/tree-walk/CMakeLists.txt) |
| [labs/async-io/uring/](labs/async-io/uring/) | Linux io_uring C++20 协程封装 | [README](labs/async-io/uring/README.md)、[CMakeLists](labs/async-io/uring/CMakeLists.txt) |
| [labs/tinykv/](labs/tinykv/) | TinyKV；MemTable、SkipList、Arena | [README](labs/tinykv/README.md)、[CMakeLists](labs/tinykv/CMakeLists.txt) |
| [cc/projects/learn-balel/](cc/projects/learn-balel/) | Bazel 构建学习；主程序、数学库与测试 | [TASK](cc/projects/learn-balel/TASK.md)、[BUILD](cc/projects/learn-balel/BUILD)、[MODULE.bazel](cc/projects/learn-balel/MODULE.bazel) |
| [labs/interpreter/jit/](labs/interpreter/jit/) | LLVM JIT 表达式编译与性能比较 | [CMakeLists](labs/interpreter/jit/CMakeLists.txt)、[源码](labs/interpreter/jit/src/) |
| [labs/runtime/reactor/](labs/runtime/reactor/) | 协程调度、Reactor、Seastar-lite 实验 | [README](labs/runtime/reactor/README.md)、[CMakeLists](labs/runtime/reactor/CMakeLists.txt) |
| [vela/execution/](https://github.com/LiShuMing/vela/tree/main/backends/cpp/execution/) | vagg 向量化查询执行引擎 | [README](https://github.com/LiShuMing/vela/blob/main/backends/cpp/execution/README.md)、[CMakeLists](https://github.com/LiShuMing/vela/blob/main/backends/cpp/execution/CMakeLists.txt) |
| [labs/runtime/pool/](labs/runtime/pool/) | WSTP 全局队列与 work-stealing 线程池 | [README](labs/runtime/pool/README.md)、[CMakeLists](labs/runtime/pool/CMakeLists.txt) |
| [labs/async-io/server/](labs/async-io/server/) | Linux/macOS 网络与 I/O 后端实验 | [README](labs/async-io/server/README.md)、[CMakeLists](labs/async-io/server/CMakeLists.txt) |
| [labs/interpreter/self-hosting/](labs/interpreter/self-hosting/) | C 编写的自解释 C interpreter | [README](labs/interpreter/self-hosting/README.md)、[xc.c](labs/interpreter/self-hosting/xc.c) |
| [cc/extentions/gdb-extension/](cc/extentions/gdb-extension/) | GDB/StarRocks 调试脚本 | [sr_gdbinit.py](cc/extentions/gdb-extension/sr_gdbinit.py) |
| [cc/tools/duckdb/](cc/tools/duckdb/) | DuckDB/DuckLake SQL 实验脚本 | [duckdb.sql](cc/tools/duckdb/duckdb.sql) |

算法集合的进一步路由：

| 路径 | 分区 |
| --- | --- |
| [cc/algo/src/algo/](cc/algo/src/algo/) | 基础算法与数据结构 |
| [cc/algo/src/cpp/](cc/algo/src/cpp/) | C++ 语言实验 |
| [cc/algo/src/dailyprogrammer/](cc/algo/src/dailyprogrammer/) | Daily Programmer |
| [cc/algo/src/hackerrank/](cc/algo/src/hackerrank/) | HackerRank |
| [cc/algo/src/highfun/](cc/algo/src/highfun/) | 当前本地新增实验目录；未纳入既有构建清单的可能性需检查 |
| [cc/algo/src/lcr/](cc/algo/src/lcr/) | LCR |
| [cc/algo/src/leetcode/](cc/algo/src/leetcode/) | LeetCode |
| [cc/algo/src/msjd/](cc/algo/src/msjd/) | 面试经典题目 |
| [cc/algo/src/oi/](cc/algo/src/oi/) | 竞赛练习与带执行轨迹的教学例子；[时间线段树 + 可回滚并查集](cc/algo/src/oi/README.md) |

`cc/algo/src/include/` 是共享头文件，不是独立项目。

## Rust

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [rust/rlab/](rust/rlab/) | Rust 算法、异步、并发工具工作区 | [README](rust/rlab/README.md)、[workspace Cargo.toml](rust/rlab/Cargo.toml) |
| [rust/rlab/lib/rlab/](rust/rlab/lib/rlab/) | 核心库；排序、数学及语言实验 | [Cargo.toml](rust/rlab/lib/rlab/Cargo.toml) |
| [rust/rlab/tools/rlab-tools/](rust/rlab/tools/rlab-tools/) | 排序 benchmark CLI、DWARF addr2line | [Cargo.toml](rust/rlab/tools/rlab-tools/Cargo.toml)、[源码](rust/rlab/tools/rlab-tools/src/) |
| [rust/rlab/tools/thread-pool/](rust/rlab/tools/thread-pool/) | Rust 线程池、builder 与并发任务 | [README](rust/rlab/tools/thread-pool/README.md)、[Cargo.toml](rust/rlab/tools/thread-pool/Cargo.toml) |
| [rust/rlab/tools/lockfree-queue/](rust/rlab/tools/lockfree-queue/) | MPMC/MPSC API 与 Crossbeam 队列 | [README](rust/rlab/tools/lockfree-queue/README.md)、[Cargo.toml](rust/rlab/tools/lockfree-queue/Cargo.toml) |
| [rust/rlab/tools/bloom_filter/](rust/rlab/tools/bloom_filter/) | Bloom、Split Block、XOR Filter | [Cargo.toml](rust/rlab/tools/bloom_filter/Cargo.toml) |
| [rust/rlab/tools/leetcode/](rust/rlab/tools/leetcode/) | Rust 算法题与题目工具 | [Cargo.toml](rust/rlab/tools/leetcode/Cargo.toml) |

## Python

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [python/pylab/](python/pylab/) | 核心 Python 实验室、算法、数据库及 benchmark 工具（**活跃**） | [README](python/pylab/README.md)、[AGENTS](python/pylab/AGENTS.md) |
| [python/projects/py-toydb/](python/projects/py-toydb/) | ToyDB 文档数据库（**活跃**，CI 覆盖） | [README](python/projects/py-toydb/README.md)、[pyproject.toml](python/projects/py-toydb/pyproject.toml) |
| [python/projects/strata-review/](python/projects/strata-review/) | 本地 Strata 只读 Git diff/代码审查工具（**活跃**） | [README](python/projects/strata-review/README.md)、[strata_review.py](python/projects/strata-review/strata_review.py) |
| [Lyra email-digest](https://github.com/LiShuMing/lyra/tree/main/modules/email-digest) | Gmail/newsletter 邮件摘要；安装后命令 `my-email` | [README](https://github.com/LiShuMing/lyra/blob/main/modules/email-digest/README.md)、[pyproject.toml](https://github.com/LiShuMing/lyra/blob/main/modules/email-digest/pyproject.toml) |
| [Lyra daily-learning](https://github.com/LiShuMing/lyra/tree/main/modules/daily-learning) | Telegram/SQLite 每日学习 Agent | [README](https://github.com/LiShuMing/lyra/blob/main/modules/daily-learning/README.md)、[源码](https://github.com/LiShuMing/lyra/tree/main/modules/daily-learning/src/) |
| [labs/llm/numpy-pandas/](labs/llm/numpy-pandas/) | NumPy/pandas Jupyter 学习空间 | [README](labs/llm/numpy-pandas/README.md)、[notebooks](labs/llm/numpy-pandas/notebooks/) |
| [labs/llm/torch/](labs/llm/torch/) | PyTorch 学习、micrograd、自动求导 | [README](labs/llm/torch/README.md)、[micrograd](labs/llm/torch/micrograd/) |
| [carina/modules/tech-radar/](https://github.com/LiShuMing/carina/tree/main/modules/tech-radar/) | 技术信号采集、SQLite、日报；命令 `tech-radar` | [README](https://github.com/LiShuMing/carina/blob/main/modules/tech-radar/README.md)、[pyproject.toml](https://github.com/LiShuMing/carina/blob/main/modules/tech-radar/pyproject.toml) |
| [python/tools/](python/tools/) | StarRocks 分区/锁日志分析及 Hacker News 示例脚本 | [目录](python/tools/) |
| [labs/query-optimizer/](labs/query-optimizer/) | 教学用 Python 规划器；Volcano/Cascades 对照与 join reorder | [README](labs/query-optimizer/README.md)、[核心代码](labs/query-optimizer/optimizer/) |
| [lyra/backend/](https://github.com/LiShuMing/lyra/tree/main/backend/) | Lyra 跨语言应用的 Python/FastAPI 后端 | [app.py](https://github.com/LiShuMing/lyra/blob/main/backend/app.py)、[项目配置](https://github.com/LiShuMing/lyra/blob/main/pyproject.toml) |

旧目录与遗留位置：

| 当前目录 | 扫描结果与路由建议 |
| --- | --- |
| `python/projects/py-invest/`（历史路径，当前不存在） | 未发现项目源码或构建清单；投资功能优先查 [invest-lab](https://github.com/LiShuMing/invest-lab) 与 [lyra/backend/invest/](https://github.com/LiShuMing/lyra/tree/main/backend/invest/) |
| `python/projects/py-paper/`（历史路径，当前不存在） | `paper-agent/` 下未发现项目源码或构建清单；该历史路径不作为当前维护入口 |
| `python/projects/py-radar/`（历史路径，当前不存在） | 不恢复历史输出数据；当前雷达功能见 [lyra/backend/radar/](https://github.com/LiShuMing/lyra/tree/main/backend/radar/) |
| `python/projects/py-scrapy/`（历史路径，当前不存在） | `blog_crawler/` 下未发现项目源码或构建清单 |

## Java、Scala、Groovy

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [java/xlab-iceberg/](java/xlab-iceberg/) | Apache Iceberg 实验 | [README](java/xlab-iceberg/README.md)、[build.gradle.kts](java/xlab-iceberg/build.gradle.kts) |
| [java/xlab-itest/](java/xlab-itest/) | JVM 学习、数据库集成测试和 benchmark 集合 | [README](java/xlab-itest/README.md)、[settings.gradle.kts](java/xlab-itest/settings.gradle.kts) |
| [java/xlab-itest/xlab-framework/](java/xlab-itest/xlab-framework/) | 集成测试框架 | [build.gradle.kts](java/xlab-itest/xlab-framework/build.gradle.kts) |
| [java/xlab-itest/xlab-itest/](java/xlab-itest/xlab-itest/) | 集成测试实现 | [build.gradle.kts](java/xlab-itest/xlab-itest/build.gradle.kts) |
| [java/xlab-itest/xlab-benchmark/](java/xlab-itest/xlab-benchmark/) | JVM/数据库 benchmark | [build.gradle.kts](java/xlab-itest/xlab-benchmark/build.gradle.kts) |
| [java/xlab-itest/xlab-groovy/](java/xlab-itest/xlab-groovy/) | Groovy 实验 | [build.gradle](java/xlab-itest/xlab-groovy/build.gradle) |
| [java/xlab-itest/xlab-interview/](java/xlab-itest/xlab-interview/) | JVM、并发、类加载、面试实验 | [pom.xml](java/xlab-itest/xlab-interview/pom.xml) |
| [java/xlab-itest/xlab-jlib/](java/xlab-itest/xlab-jlib/) | Java 库与数据结构 | [pom.xml](java/xlab-itest/xlab-jlib/pom.xml) |
| [java/xlab-itest/xlab-scala/](java/xlab-itest/xlab-scala/) | Scala 学习实验 | [build.sbt](java/xlab-itest/xlab-scala/build.sbt) |
| [java/xlab-itest/xlab-spark/](java/xlab-itest/xlab-spark/) | Spark/Scala 测试实验 | [pom.xml](java/xlab-itest/xlab-spark/pom.xml) |
| [java/xlab-itest/xlab-spring/](java/xlab-itest/xlab-spring/) | Spring 应用实验 | [README](java/xlab-itest/xlab-spring/README.md)、[pom.xml](java/xlab-itest/xlab-spring/pom.xml) |

当前 Gradle settings 只声明 `xlab-framework`、`xlab-itest`、
`xlab-benchmark`、`xlab-groovy` 四个子项目。其他目录存在独立 Maven/SBT
清单，不能假定根 Gradle 命令会构建它们。

## Go

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [go/golab/](go/golab/) | Go 算法练习（LeetCode），每个源文件自带 `main` | [Makefile](go/golab/Makefile)、[源码](go/golab/src/leetcode/) |
| [lyra/llm-wiki/](https://github.com/LiShuMing/lyra/tree/main/llm-wiki/) | 个人上下文维护 POC、CLI 与服务 | [README](https://github.com/LiShuMing/lyra/blob/main/llm-wiki/README.md)、[go.mod](https://github.com/LiShuMing/lyra/blob/main/llm-wiki/go.mod)、[Makefile](https://github.com/LiShuMing/lyra/blob/main/llm-wiki/Makefile) |

mini Kubernetes 控制面按主题归入 [labs/k8s-lab/](labs/k8s-lab/)，其并发测试运行 `go test -race ./...`；`go/golab` 没有 `go.mod`，用其 `Makefile`（`make leetcode_<id>`）构建运行。旧 `go/hello/` 不存在。

## OCaml 与 Lean 4

| 项目目录 | 用途 | 入口 |
| --- | --- | --- |
| [ocaml/](ocaml/) | 类型、模式匹配、Map、带显式错误的解释器和常量折叠 | [README](ocaml/README.md)、[教程](ocaml/TUTORIAL.md)、[Dune](ocaml/dune-project) |
| [lean4/](lean4/) | 列表归纳、自然数 AST 和常量折叠正确性证明 | [README](lean4/README.md)、[教程](lean4/TUTORIAL.md)、[Lake](lean4/lakefile.lean) |

Haskell 的四个旧项目及语言指南已按所有者要求移除，不再作为开发入口。
它们不是新项目的等价迁移。

## JavaScript、TypeScript 与跨语言应用

这些项目分布于 xlab 的其他语言目录和已迁移的独立仓库，前后端应按所属应用一起定位。

| 项目目录 | 技术与用途 | 入口 |
| --- | --- | --- |
| [carina](https://github.com/LiShuMing/carina/tree/main) | Python/FastAPI + PostgreSQL + React/TypeScript；原 Panming | [README](https://github.com/LiShuMing/carina/blob/main/README.md)、[pyproject.toml](https://github.com/LiShuMing/carina/blob/main/pyproject.toml)、[web](https://github.com/LiShuMing/carina/tree/main/web/) |
| [lyra/](https://github.com/LiShuMing/lyra/tree/main/) | React/Vite + Python/FastAPI + Go；统一个人工作台 | [package.json](https://github.com/LiShuMing/lyra/blob/main/package.json)、[pyproject.toml](https://github.com/LiShuMing/lyra/blob/main/pyproject.toml)、[部署说明](https://github.com/LiShuMing/lyra/blob/main/docs/deployment.md) |
| [lyra/src/](https://github.com/LiShuMing/lyra/tree/main/src/) | React 前端页面、组件与客户端逻辑 | [pages](https://github.com/LiShuMing/lyra/tree/main/src/pages/)、[components](https://github.com/LiShuMing/lyra/tree/main/src/components/) |
| [lyra/backend/ego/](https://github.com/LiShuMing/lyra/tree/main/backend/ego/) | 对话、记忆与陪护业务模块 | [目录](https://github.com/LiShuMing/lyra/tree/main/backend/ego/) |
| [lyra/backend/invest/](https://github.com/LiShuMing/lyra/tree/main/backend/invest/) | 投资业务模块 | [cli.py](https://github.com/LiShuMing/lyra/blob/main/backend/invest/cli.py) |
| [lyra/backend/radar/](https://github.com/LiShuMing/lyra/tree/main/backend/radar/) | 技术雷达业务模块 | [cli.py](https://github.com/LiShuMing/lyra/blob/main/backend/radar/cli.py) |
| [lyra/backend/wechat/](https://github.com/LiShuMing/lyra/tree/main/backend/wechat/) | 微信集成业务模块 | [目录](https://github.com/LiShuMing/lyra/tree/main/backend/wechat/) |
| [lyra/llm-wiki/](https://github.com/LiShuMing/lyra/tree/main/llm-wiki/) | Go 个人上下文维护子项目 | [README](https://github.com/LiShuMing/lyra/blob/main/llm-wiki/README.md) |

## Shell、GPU 与仓库辅助入口

| 目录或文件 | 用途 | 入口 |
| --- | --- | --- |
| [shell/bin/](shell/bin/) | SSH/SCP、历史记录导出、SQLite 等个人脚本 | [README](shell/bin/README.md) |
| [shell/docker/](shell/docker/) | Docker 与 Folly 构建脚本 | [Dockerfile](shell/docker/Dockerfile)、[build_folly.sh](shell/docker/build_folly.sh) |
| [shell/fio/](shell/fio/) | fio I/O 测试配置 | [1.fio](shell/fio/1.fio)、[build.sh](shell/fio/build.sh) |
| [shell/mysql/](shell/mysql/) | MySQL 并发、TPCH benchmark 脚本 | [目录](shell/mysql/) |
| [tools/](tools/) | 仓库级工具与本机环境/多仓校验 | [build-windows.ps1](tools/build-windows.ps1)、[healthcheck.sh](tools/healthcheck.sh)、[check_workspace_env.py](tools/check_workspace_env.py) |
| [cmake/](cmake/) | 共享 CMake 依赖与编译选项 | [XlabDependencies.cmake](cmake/XlabDependencies.cmake) |
| [docs/](docs/) | 系统设计、系统剖析、方法与归档 | [文档导航](docs/README.md)、[Cygnus books](https://github.com/LiShuMing/cygnus/tree/main/books)、[systems](docs/systems/)、[playbooks](docs/playbooks/) |

## 第三方依赖与历史参考目录

下面的路径保留原有参考目录，不能仅凭列表判断源码已恢复。
当前 `.gitmodules` 仅包含 **2 个固定 gitlink**（GoogleTest 和 Benchmark）。
其他条目是包/显式源码依赖或参考目录，不应当作为已恢复的子模块。
未知用途仍按未知记录。

### C 参考项目

历史目录条目共 2 个。

| 名称 | 声明路径 |
| --- | --- |
| chibicc | `c/chibicc` |
| minilisp | `c/minilisp` |

### C++ 依赖与参考项目

历史目录条目共 49 个。

| 名称 | 声明路径 |
| --- | --- |
| C-Plus-Plus | `cc/thirdparty/C-Plus-Plus` |
| ClangBuildAnalyzer | `cc/thirdparty/ClangBuildAnalyzer` |
| Clickhouse | `cc/thirdparty/Clickhouse` |
| Radix-Hash-Join | `cc/thirdparty/Radix-Hash-Join` |
| abseil-cpp | `cc/thirdparty/abseil-cpp` |
| arrow | `cc/thirdparty/arrow` |
| babylon | `cc/thirdparty/babylon` |
| benchmark | `cc/thirdparty/benchmark` |
| boost | `cc/thirdparty/boost` |
| brpc | `cc/thirdparty/brpc` |
| btop | `cc/thirdparty/btop` |
| clang_combined_time_trace | `cc/thirdparty/clang_combined_time_trace` |
| concurrentqueue | `cc/thirdparty/concurrentqueue` |
| datasketch-cpp | `cc/thirdparty/datasketch-cpp` |
| dlmalloc | `cc/thirdparty/dlmalloc` |
| doris | `cc/thirdparty/doris` |
| duckdb | `cc/thirdparty/duckdb` |
| duckdb_ivm | `cc/thirdparty/duckdb_ivm` |
| fast_float | `cc/thirdparty/fast_float` |
| fastgrind | `cc/thirdparty/fastgrind` |
| flight-benchmark | `cc/thirdparty/flight-benchmark` |
| fmt | `cc/thirdparty/fmt` |
| folly | `cc/thirdparty/folly` |
| glog | `cc/thirdparty/glog` |
| googletest | `cc/thirdparty/googletest` |
| gperftools | `cc/thirdparty/gperftools` |
| hardware-effects | `cc/thirdparty/hardware-effects` |
| json | `cc/thirdparty/json` |
| junction | `cc/thirdparty/junction` |
| leveldb | `cc/thirdparty/leveldb` |
| libchef | `cc/thirdparty/libchef` |
| libcoro | `cc/thirdparty/libcoro` |
| liburing4cpp | `cc/thirdparty/liburing4cpp` |
| lua | `cc/thirdparty/lua` |
| mimalloc | `cc/thirdparty/mimalloc` |
| muduo | `cc/thirdparty/muduo` |
| noisepage | `cc/thirdparty/noisepage` |
| parquet-format | `cc/thirdparty/parquet-format` |
| perf-tools | `cc/thirdparty/perf-tools` |
| robin-hood-hashing | `cc/thirdparty/robin-hood-hashing` |
| rocksdb | `cc/thirdparty/rocksdb` |
| seastar | `cc/thirdparty/seastar` |
| simde | `cc/thirdparty/simde` |
| simple-sqlite | `cc/thirdparty/simple-sqlite` |
| sqlite | `cc/thirdparty/sqlite` |
| templight-tools | `cc/thirdparty/templight-tools` |
| velox | `cc/thirdparty/velox` |
| wren | `cc/thirdparty/wren` |
| x86-simd-sort | `cc/thirdparty/x86-simd-sort` |

### Rust 参考项目

历史目录条目共 14 个。

| 名称 | 声明路径 |
| --- | --- |
| arroyo | `rust/thirdparty/arroyo` |
| datafusion | `rust/thirdparty/datafusion` |
| dbeel | `rust/thirdparty/dbeel` |
| denormalized | `rust/thirdparty/denormalized` |
| differential-dataflow | `rust/thirdparty/differential-dataflow` |
| feldera | `rust/thirdparty/feldera` |
| materialize | `rust/thirdparty/materialize` |
| optd | `rust/thirdparty/optd` |
| osblog | `rust/thirdparty/osblog` |
| risingwave | `rust/thirdparty/risingwave` |
| sqleibniz | `rust/thirdparty/sqleibniz` |
| tantivy | `rust/thirdparty/tantivy` |
| timely-dataflow | `rust/thirdparty/timely-dataflow` |
| toydb | `rust/thirdparty/toydb` |

### Python 参考项目

历史目录条目共 4 个。

| 名称 | 声明路径 |
| --- | --- |
| Python | `python/thirdparty/Python` |
| parquet-python | `python/thirdparty/parquet-python` |
| pydbsp | `python/thirdparty/pydbsp` |
| tinydb | `python/thirdparty/tinydb` |

## 索引维护

- 新建、移动或删除项目时，同步更新本文件的目录、用途、入口与任务路由。
- Rust 工作区成员以 `Cargo.toml` 为准，JVM 子项目以各自 Gradle/Maven/SBT 清单为准。
- Python 项目不能只靠 `pyproject.toml` 发现：无打包清单的脚本项目也应保留。
- 有独立业务用途或清单的嵌套项目单独列出；`src/`、`tests/`、`docs/`、
  构建产物、虚拟环境、数据输出通常不是独立项目。
- 第三方目录与依赖审计清单同步；仅需保留的声明在 `.gitmodules` 中。状态必须实际检查，不把参考路径视为已下载。
- 本文件承担项目路由；仓库规则仍以 [AGENTS.md](AGENTS.md) 为准。
