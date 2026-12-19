# k8s-lab 迭代路线与 Open Backlog

从 [AGENTS.md](AGENTS.md) 拆出的长期规划与多 Agent 接手基线（不变量与验证命令留在 `AGENTS.md`）。

## 迭代路线（按教学价值排序）

### P1 控制器叙事

- [ ] Deployment 控制器：在 RS 之上加一层，教学滚动更新（maxSurge/maxUnavailable、revision 历史、rollback）——“控制器管理控制器”的最佳教材。
- [ ] rate-limited workqueue：指数退避 + bucket，替掉现在的 requeue + 50ms sleep；教学点：为什么重试必须限速（热循环打爆 apiserver）。
- [ ] GC（ownerReferences + 级联删除）：删 RS 时回收其 Pod，替掉现在的孤儿 Pod 容忍；教学点：finalizer 与级联语义。

### P2 存储更像 etcd

- [ ] 事件保留窗口的显式 compaction：watch resume 早于窗口时返回 too old，迫使 informer relist（现在只是静默少回放）；教学点：k8s 410 Gone 与 informer 的关系。
- [ ] WAL + snapshot 持久化：重启后恢复 revision 与对象；教学点：崩溃恢复与日志截断。
- [ ] 多 revision 历史读（Get-at-revision）：教学 MVCC 读语义。

### P3 补全数据面

- [ ] scheduler：独立调度控制器，按资源打分把未绑定 Pod 绑到多个模拟节点；教学点：filter/score、assume-Pod 与乐观绑定。
- [ ] 多节点 kubelet + 节点心跳：NodeReady 条件、失联后 Pod 驱逐；教学点：lease/心跳与 taint-based eviction。
- [ ] Pod 失败注入：按 image 名模拟 CrashLoopBackOff，观察控制器反应。

### P4 界面与可观测性

- [ ] HTTP API + kubectl-lite CLI：把 apiserver 暴露成 REST（GET/POST/PUT/DELETE + watch chunking），教学 k8s API 的 HTTP 语义与 chunked watch。
- [ ] Event 对象：控制器动作发 Event，demo 输出 describe 风格视图；教学为何把“发生过什么”做成一等对象。
- [ ] metrics：reconcile 时延/队列深度/冲突率，对标 controller-runtime 指标体系。

**已评估、明确不做**：接入 client-go（违背“自己造机器”）、真实 etcd/gRPC（会转移学习焦点）、`envtest`/`kind`（本机无 Docker、拿不到控制面二进制）。

## Open Backlog / Handoff（2026-11-28 多 Agent 复核基线）

1. **P1 `rate-limited workqueue`（首轮仅迁移 `ReplicaSetController`）**：
   - 现状 `internal/controller/replicaset.go` 失败后先 `Done(key)` 再 `Add(key)` 并固定 `50 ms` sleep，单 worker 会阻塞其他就绪键 B，多 worker 可能在退避窗口内提前重取失败键 A。
   - 约定先交付确定性回归用例（在真实 worker 上用最小包内接缝 `reconcileFunc` + Go 标准库 `testing/synctest` 复现单 worker B 被阻塞与双 worker 提前重试 A），再按 `Queue` → 延迟退避/指数退避实现。
   - `kubelet`、`scheduler` 和全局 token bucket 排在单键指数退避之后独立验证。
2. **已复现的测试同步缺口（`internal/informer`）**：
   - `TestRelistOnWatchBreak` 在 `WaitForSync` 与 `Store().Len() == 2` 后立即调用 `f.breakLatestWatch()`，存在合法交错使 `len(f.watches) == 0` 时断开静默 no-op；需在 fake 锁保护下确认首个 watch 已注册后再触发断开。
3. **覆盖率与文档漂移债**：
   - `internal/` 现已有 9 个带测试的包（含已落地的 `internal/scheduler` 与 `internal/routing`），需同步更新 `README.md` 与 `docs/architecture.md`。
   - `internal/apis` 覆盖率因新增 Node/GPU/PodGroup 字段降至 `70.6%`（低于 ≥ 80% 要求），需补齐单测。
   - `replicaset.go` 批量创建/删除 Pod 中途失败时可能残留未发起操作的 expectation 计数，需独立回归用例核实。
