# LLM 可观测性平台优化路线图

目标是在共享内存的开发机上复现一次推理延迟变化，并判断变化发生在请求处理、
调度、提交、结果物化还是系统背景。先量化观测成本，再做执行路径归因。

[README](README.md) 记录运行步骤，[DESIGN](DESIGN.md) 定义观测契约。
下表沿用 M1–M5 的验收范围，区分代码交付和真实模型验收。机器数据、路径、模型参数、
原始请求与报告只写入忽略的 `.local/`。

## 交付顺序

| 优先级 | 范围 | 交付物 | 通过条件 |
| --- | --- | --- | --- |
| P0 · M1 | 环境与采样 | Python 预检、环境诊断、独立快慢采样 | 无模型可启动、重复启停、合成 trace 与主机探针通过 |
| P1 · M2 | 本地通用 SSE | `benchmark.sh` 的 openai 模式 | 缺少 IDs 或 usage 时对应指标留空，错误与截断不会重发 |
| P1 · M4 | 观测开销 | 六组条件、分位数、换页预算、单次解析 | 合成输入可复核，真实模型跨组成本待测 |
| P2 · M3 | 埋点边界 | 独立的运行时、调度器、Metal 和导入校验 | 共享 batch、pending 关联回归通过，拆分后待真机复验 |
| P2 · M2/M4 | 故障验收 | 真实取消、错误、OTLP 中断与恢复实验 | 待兼容模型环境，保留失败和恢复的两组归档 |
| P3 · M5 | 设备归因 | 必要时独立采集 Metal 时间线 | 仅在可复现的 host 长尾无法解释时开展 |

## 目标架构与运行边界

```text
显式命令 ── manager ── Prometheus ← host exporter / 模型 metrics
          └─ model ─── vLLM API → Core → Scheduler → Metal Runner → MLX
单次 SSE → client ──── middleware ────────┘
               └───── OTLP → Jaeger ← request spans + shared batch Links
benchmark / controlled / investigate → 私有实验归档
```

- 通用路径只依赖本地 HTTP SSE。已有 llama.cpp 等兼容服务可直接测首段可见内容和
  E2E，无需接管服务。显式模型生命周期只用于受支持的 vLLM。
- 深层路径限定 vLLM 0.33.0、UniProcExecutor 和已复核的 Metal paged text 接口。
  [vLLM Metal 0.33.0 的系统要求](https://github.com/vllm-project/vllm-metal/blob/v0.33.0/README.md#requirements)
  为 Apple Silicon 和 macOS 15+。旧系统先完成平台与客户端验收。
  `doctor.sh --python MODEL_PYTHON` 读取包元数据，真实导入和签名仍由启动预检验证。
- [trace_hooks.py](src/llm_observe/trace_hooks.py) 核对上游文件，
  [instrumentation.py](src/llm_observe/instrumentation.py) 连接 API 和 Core，
  [trace_runtime.py](src/llm_observe/trace_runtime.py) 管理时钟、请求与共享批次。
  [调度器](src/llm_observe/trace_scheduler.py) 和 [Metal](src/llm_observe/trace_metal.py)
  按同一 SchedulerOutput 关联，pending resolve 回到原批次。跨进程执行器需另行设计稳定标识。

## P0 · 降低采样干扰

[HostCollector](src/llm_observe/exporter.py) 使用两个 monotonic 周期，错过周期就跳过，
避免补采突发。抓取只读快照；失败删除失效用量，保留成功时间、耗时和状态。

| 周期 | 信号 | 设计依据 |
| --- | --- | --- |
| 1 s | VM、GPU、CPU | CPU 取累计时间差分，首样本和计数器回退不生成利用率 |
| 5 s | 进程、负载、压力、swap 存量 | 只查询已知进程及受管模型子进程，隔离慢命令 |
| 2 s | Prometheus 默认抓取 | 保留聚合趋势，短请求用前后计数器及 trace 复核 |

复测时在同等负载交替运行旧版与新版采样器，每轮至少 30 s。分别记录成功次数、
最大间隔、采样器及子进程 CPU 时间。建议验收目标为稳定窗口中快速采样完成率 ≥ 95%，
慢探针超时不阻塞快速采样。CPU 节省与模型速度分别报告。

## P1 · 测量观测开销

每组使用同一模型、量化、输入、生成上限、实际 KV、prefix 策略和并发。
先 B=1、短上下文、小模型，再扩大到 B=4。固定 KV 必须能容纳目标上下文。
每次只运行一个明确条件，模型启停与参数变更由独立命令显式完成。

| 条件 | 平台 | 客户端导出 | 服务端要求 | 解释 |
| --- | --- | --- | --- | --- |
| `bare` | 停止 | 无 | 外部原生服务 | 无本实验平台的客户端基线 |
| `monitored` | 运行 | 无 | 同一外部服务 | 相对 bare 观察监控栈开销 |
| `base` | 运行 | 有 | 受管 `--no-instrument` | 基础 API 和 vLLM tracing |
| `off` | 运行 | 有 | 受管 `--instrument` | 保留适配器，关闭请求详细阶段 |
| `compact` | 运行 | 有 | 同上 | 首输出窗口 |
| `full` | 运行 | 有 | 同上 | 完整 decode 调查 |

`bare` 和 `monitored` 不验证外部服务内部配置。只有独立确认服务未启用 tracing，
且模型和工作量相同，才能把 bare 作为全关闭对照。所有组都保留相同的 SSE 读取和归档。
受管组验证运行身份与三层 trace。跨重启比较采用 A/B/A 恢复复测。
同进程开销结论优先使用 [controlled.py](src/llm_observe/controlled.py) 的交错对照。

- `benchmark.sh` 每次串行生成 `warmups + rounds` 条，预热不计入统计。
  p50 取中位数，p95 取升序第 `ceil(0.95 × n)` 项，同时报告有效样本数。
  小样本 p95 只作描述。缺少 token IDs 时首可见内容单列，禁止按 SSE 块推算 token 数。
- `controlled.sh` 热身前采集两次 VM 快照，用实际时间差计算整机换入和换出之和。
  `--max-swap-mib-s` 可设置预算，超限在首次生成前失败。按空闲窗口设定预算，
  保留原始压力级别；单次预检无法保证后续整轮都稳定。
- 每个抓取快照只解析一次。计数器回退、指标缺失、时钟偏差超过 50 ms、
  输入输出 IDs 不匹配或直方图窗口不完整时，拒绝通过受控实验。保留失败轮次。
- 私有报告记录请求数、首 token、首可见内容、E2E 和有效 token 速率。
  `run.sh compare` 核对输入及输出一致性，计算跨组变化和可选的 E2E 中位数回归预算。
  另外核对缓存命中和系统背景。不要从单次请求推断吞吐上限。

## P2–P3 · 故障与长尾验收

1. 在隔离模型上分别复现自然结束、请求错误与客户端取消。核对 ASGI 终态、
   Core 注册表清理、KV 引用释放，下一条正常请求不能继承上条上下文。
2. 在隔离 OTLP 接收端制造不可达窗口。分别记录生成结果、队列丢失、导出超时和恢复。
   生成路径不得同步重试；缺少必要 span 时链路验收必须失败。禁止停止无关监听进程。
3. 固定 KV 和工作量，按 async on → off → on 复测。比较首调度到首输出、采样到
   Core 发布、下一批 host 提交的重叠区间及 decode 吞吐。不同层级先裁剪再合并。
4. 若长尾稳定集中于提交或物化边界，再单独采集设备时间线，与无 profiler 轮次交叉验证。
   不增加 GPU 同步；整机换页、设备利用率和 host wall−CPU 均不能单独证明 GPU 分页。

## 回归与回退

按 [开发与验证](README.md#开发与验证) 运行 pytest、Ruff、原生配置、合成 smoke 与幂等启停。
兼容环境上再执行 `probe.sh`、`investigate.sh` 和固定 KV 对照。任一阶段失败均保留归档，
不得把合成结果升级为真实模型通过。需要隔离详细埋点时显式选择 `--no-instrument`，
需要恢复模型参数时按原 profile 显式重启。停止监控不会停止模型或清除数据。
