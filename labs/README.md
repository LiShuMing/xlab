# labs —— 按主题组织的实验

这里按「要搞懂的机制」组织，不按「用什么语言写」组织。每个实验自包含：进入目录就能
构建、运行、复现结论，不读父目录，也不依赖同仓库的其它语言目录。

> 跨 Lab 离线 HTML 出版页：[基准报告（DASHBOARD.html）](DASHBOARD.html) · [迭代路线图（ROADMAP.html）](ROADMAP.html) · [变更记录（CHANGELOG.html）](CHANGELOG.html)（对应源文件：[ROADMAP.md](ROADMAP.md) / [CHANGELOG.md](CHANGELOG.md)）。

| 主题 | 内容 | 入口 |
| --- | --- | --- |
| `query-optimizer/` | 关系代数、Volcano 与 Cascades 计划枚举和代价对照 | [query-optimizer/README.md](query-optimizer/README.md) |
| `optimizer-research/` | 优化器源码扫描和结构化证据分析，两个独立 Python 包 | [optimizer-research/README.md](optimizer-research/README.md) |
| `tinykv/` | C++20 内存 MemTable、Arena 和 SkipList | [tinykv/README.md](tinykv/README.md) |
| `linux/` | 内核机制的用户态镜像：延迟缺页 → 页表遍历 → TLB（Translation Lookaside Buffer）→ RCU（Read-Copy-Update）宽限期，以及 Rust kernel-lens 配置总览、实时观测与可选基准 | [linux/README.md](linux/README.md) |
| `ebpf/` | Linux 7.0 eBPF 实机实验台：`bpftrace` Page Cache 与 Futex 两段延迟拆解、`sched_ext` 双 DSQ 调度器、`libbpf CO-RE + RingBuffer` 与 Verifier 拒绝画廊、TCP `netem` 观测与 XDP 拦截 | [ebpf/README.md](ebpf/README.md) |
| `mac-lens/` | macOS 推理性能观察：Apple GPU、CPU、内存压力与 swap、磁盘/网络、进程及可选 vLLM 指标 | [mac-lens/README.md](mac-lens/README.md) |
| `llm-observability/` | LLM 请求链路、Prometheus 指标、OTel traces 与系统背景的可复现实验平台 | [llm-observability/README.md](llm-observability/README.md) |
| `datus-lab/` | Datus-Agent 四阶段本地验证实验台：OTLP 全链路观测、EXPLAIN 成本熔断 / 结果压缩 / OS 沙箱 / 作用域隔离实测与 Cygnus 治理元数据脱敏演练 | [datus-lab/README.md](datus-lab/README.md) |
| `blender-labs/` | Blender 5.x 内核原理剖析、工程师+亲子学习路径、LLM 协同双闭环架构，以及 Cycles Metal 陀螺仪与 EEVEE 日-地-月 3D 渲染实验 | [blender-labs/README.md](blender-labs/README.md) |
| `llm/` | 大语言模型（Large Language Model）：环境、训练、评测三阶段，外加 PyTorch 与 NumPy/pandas 基础 | [llm/README.md](llm/README.md) |
| `sklearn/` | LLM 时代视角下的 scikit-learn 学习计划与 8 组确定性机制实验：零泄漏 Pipeline、切分语义、正则化对拍、HistGB、概率校准与代价阈值、Nested CV / 置换重要性、无监督异常与 LLM 路由 | [sklearn/README.md](sklearn/README.md) |
| `gpu-kernel/` | 单卡 GPU Roofline 标定、CUDA C++ / Triton 融合算子（Fused RMSNorm / Online Softmax）与 CUDA Graph / 单卡共享实验 | [gpu-kernel/README.md](gpu-kernel/README.md) |
| `llm-system/` | 一体化 LLM 推理引擎、机制对拍与 RLVR 后训练实验台：`engine/`（mini-vLLM、Paged KV、投机解码、Metal MSL / Triton PagedAttention、Sparse MoE）、`training/`（真实 Qwen3 + LoRA + SFT/GRPO + 程序判题）、`bridge/`（用引擎直接驱动真实 Qwen3 GRPO 组采样）与 `mechanisms/`（FlashAttention-2 / RingAttention / Selective SSM 极小对拍实验） | [llm-system/README.md](llm-system/README.md) |
| `llama-cpp/` | `llama.cpp` 源码架构剖析、RTX 5070 Ti (`sm_120`) + AVX-512 编译基准、异构调度与 `nsys`/`ncu` 分层性能实验台 | [llama-cpp/README.md](llama-cpp/README.md) |
| `nanojev/` | NanoJev（0.6B 并行 System-1 决策模型）的跨平台构建、权重下载、三原语冒烟与本地服务调度环境（支持 Apple Silicon MPS/CPU 与 CUDA） | [nanojev/README.md](nanojev/README.md) |
| `vla-lab/` | LeRobot × OpenVLA 开发、仿真与源码研究实验台：主干浅克隆/环境同步、PushT/ALOHA/MetaWorld 仿真冒烟、推理延迟×Action Chunking 消融、OpenVLA 架构剖析与 6 专题零下载离线实验集（`openvla-study/`）、LeRobot 架构全景与 Diffusion 16 组实机消融专题（`lerobot-study/`，含双线多 Agent 交接台账）以及 MuJoCo 500Hz 六维力黑匣子（Parquet+MP4）原型 | [vla-lab/README.md](vla-lab/README.md) |
| `hashmap/` | 哈希表策略、固定键 perfect hash 对照与离线性能报告 | [hashmap/README.md](hashmap/README.md) |
| `cache/` | 缓存淘汰与准入：确定性轨迹、策略行为、参数对照和离线报告 | [cache/README.md](cache/README.md) |
| `raylab/` | Ray 资源调度、数据流水线、shuffle、故障恢复与对象生命周期 | [raylab/README.md](raylab/README.md) |
| `counting/` | 参考 `perfbook` 第 5 章的 7 种并行计数器实现（原子加、Per-Thread 统计、近似/原子/信号窃取上限与 Striped 对照），以及 ARM64 LL/SC vs LSE、128B 缓存行伪共享实测 | [counting/README.md](counting/README.md) |
| `daft/` | Daft 列式执行引擎的可复现实验 | [daft/README.md](daft/README.md) |
| `interpreter/` | 源码到结果的三条路：树遍历解释、自举解释、LLVM（Low Level Virtual Machine）后端 JIT（Just-In-Time compilation，即时编译） | [interpreter/README.md](interpreter/README.md) |
| `async-io/` | Linux 异步 I/O 的库与服务两层：io_uring 协程封装 + io_uring / kqueue 双后端服务器 | [async-io/README.md](async-io/README.md) |
| `runtime/` | 两种调度模型：单线程 reactor 与 work-stealing 线程池 | [runtime/README.md](runtime/README.md) |
| `k8s-lab/` | 从零实现的 mini Kubernetes 控制面：MVCC 存储、apiserver、informer、workqueue、ReplicaSet 控制器、kubelet 模拟 | [k8s-lab/README.md](k8s-lab/README.md) |
| `ivm/` | 增量视图维护（Incremental View Maintenance）：Python join 公式、DBSP 代数、Rust 时间序列与 SQL/Iceberg 验证器 | [ivm/README.md](ivm/README.md) |
| `slatedb-oss/` | 存算分离对象存储 LSM 验证：SlateDB 经 OpenDAL 直连阿里云 OSS（无 `s3s`）的 E2E、Foyer 缓存与 Group Commit 基准、薄 HTTP KV 服务及 DuckDB 同桶对比 | [slatedb-oss/README.md](slatedb-oss/README.md) |
| `lab-viewer/` | 零依赖 TypeScript 实验报告聚合与离线 HTML/Markdown 可视化对比面板 | [lab-viewer/README.md](lab-viewer/README.md) |
| `libs/` | 跨实验共享基础设施库：离线报告前端交互脚本（`report_ui/`）与纯标准库基准脚手架及 `bench-report-v1` 封装（`bench_report/`） | [libs/README.md](libs/README.md) |
| `lowlevel/` | 贴硬件的优化：SIMD（Single Instruction Multiple Data，单指令多数据）的标量/SSE（Streaming SIMD Extensions）/AVX2（Advanced Vector Extensions 2）写法对照，NASM（Netwide Assembler）系统调用与 libc 链接教程，LLVM（Low Level Virtual Machine）IR（Intermediate Representation，中间表示）与自写优化 pass 插件 | [lowlevel/README.md](lowlevel/README.md) |
| `verified-kernels/` | 形式化验证的底层热点内核实验台：无 Docker `rust:1-bookworm` OCI Rootfs 隔离基座（`unshare`/`taskset`/`.local/bazelrc` + Docker 备选）、统一 `lab.py`（`tracks`/`audit`/`diff`）与 `LLM_WORKFLOW.md` | [verified-kernels/README.md](verified-kernels/README.md) |

## 放什么

| 你手上的东西 | 放哪 | 判据 |
| --- | --- | --- |
| 练某语言的语法、标准库、工具链 | `cc/`、`python/`、`rust/`、`go/` … | 换语言后练习失去意义 |
| 搞懂某个机制、系统或产品 | `labs/<topic>/` | 换语言实现后主题依然成立 |
| 结论性知识，没有可执行代码 | `docs/` | 删掉代码后内容依然成立 |
| 仓库自身的维护脚本 | `tools/` | 服务于仓库，不服务于某个主题 |

`labs/` 收「以理解机制为目的」的实验：既可以是同一机制的多语言实现，也可以是单一语言的
机制复现（如 `k8s-lab/` 复现 Kubernetes 控制面）。面向交付的完整应用
（如 `python/projects/py-toydb`、`strata-review`）留在语言目录：语言就是它们的组织维度。

## 内部约定

1. **语言不出现在主题层。** `labs/linux/` 下直接是实验；只有同一实验存在第二种语言实现时，
   才在叶子层出现 `c/`、`rust/`、`python/`。
2. **实验是单元，不是库。** 每个实验自带源码与运行说明；`labs/<topic>/Makefile` 只做调度，
   不写编译细节。
3. **共享代码只能上提。** 同主题共享放 `labs/<topic>/common/`，跨主题共享放 `labs/libs/`；
   禁止用 `..` 越出本主题去引用兄弟语言目录（`python/`、`cc/`、`rust/` 等）或未声明的其他主题。
4. **每个实验可单独删除。** 除在 [tools/modules.toml](../tools/modules.toml) 中显式声明的
   `allowed_deps`（如 `libs`、`lab-viewer`）外，删掉任一语言目录或另一个主题，本实验的构建与运行不变。
   这条由 `tools/test_lab_isolation.py` 守着。
5. **入口与环境约定。** 前置条件（内核版本、glibc、CUDA（Compute Unified Device Architecture）、
   Python 版本）写在实验 README 顶部，不假设宿主环境；提供 `Makefile` 的实验推荐统一暴露
   `help`、`doctor`、`test`、`clean` 目标，并将所有运行输出写入 `.local/`。

## 快速开始

```sh
make -C labs/linux all          # 页表 / TLB 实验 + RCU 模拟
make -C labs/linux run_rcu      # 跑 RCU 的三个场景
make -C labs/counting test      # perfbook 7 种并行计数器正确性压测（支持 test-tsan / bench / disasm）
cd labs/llm/bench && python -m pytest tests -q
cd labs/sklearn && ./setup.sh && ./run.sh run all
cd labs/llm/train && ./scripts/setup.sh
cd labs/daft && ./env.sh
cd labs/k8s-lab && go run ./cmd/demo   # mini Kubernetes 控制面
cd labs/ivm && python3 -m unittest discover -s pyivm -p 'test_*.py'   # IVM join 用例
cd labs/slatedb-oss && cargo test && cargo run -- --backend oss --bucket xlab-slatedb-dev   # SlateDB + OpenDAL OSS E2E
make -C labs/lowlevel     # SIMD 基准、NASM 教程与 LLVM IR 实验（需 AVX2、NASM 2.x 与 LLVM 18）
make -C labs/gpu-kernel test && make -C labs/gpu-kernel roofline   # RTX GPU 对拍测试与 Roofline 标定
make -C labs/llama-cpp check-env   # llama.cpp 实验环境体检与构建/基准调度入口
make -C labs/datus-lab test && make -C labs/datus-lab doctor   # Datus-Agent 本地验证实验台离线单测与体检
make -C labs/blender-labs doctor && make -C labs/blender-labs test   # Blender 5.x 实验台体检与单测
make -C labs/vla-lab check-env && make -C labs/vla-lab openvla-anatomy && make -C labs/vla-lab blackbox-demo   # LeRobot×OpenVLA 体检、两代 VLA 对照与 MuJoCo 力控黑匣子原型
make -C labs/verified-kernels doctor && make -C labs/verified-kernels test   # 形式化验证底层内核实验台体检与离线单测（无 Docker OCI Rootfs 基座）
```
