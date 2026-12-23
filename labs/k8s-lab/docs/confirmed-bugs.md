# Confirmed bugs — k8s-lab

Specular confirmed 34 bugs so far.

| Bug | What happens | Reproduction |
|---|---|---|
| [Bug 1](#bug-1-replicaset-批量增删-pod-中途失败后停止调谐副本数和就绪状态持续偏离目标) | ReplicaSet 批量增删 Pod 中途失败后停止调谐，副本数和就绪状态持续偏离目标 | Public API (`repro/test_bugMC-1_batch.sh`) |
| [Bug 2](#bug-2-pod-重列遗漏创建或删除通知后replicaset-持续跳过调谐无法补建副本) | Pod 重列遗漏创建或删除通知后，ReplicaSet 持续跳过调谐，无法补建副本 | Controlled timing (`repro/test_bugMC-2_relist.sh`) |
| [Bug 3](#bug-3-pod-首次-list-前replicaset-控制器多建副本并在缩容时删除原有的-running-pod) | Pod 首次 LIST 前，ReplicaSet 控制器多建副本并在缩容时删除原有的 Running Pod | Public API (`repro/test_bugMC-3_startup.sh`) |
| [Bug 4](#bug-4-podgroup-首个成员绑定后发生取消冲突或删除导致-gpu-持续被占用且剩余成员无法调度) | PodGroup 首个成员绑定后发生取消、冲突或删除，导致 GPU 持续被占用且剩余成员无法调度 | Reproduced (`repro/test_bugMC-4_gang.sh`) |
| [Bug 5](#bug-5-同组两个-pod-的-minavailable-依次为-23-时要求-3-个成员的-pod-提前绑定-gpu-并进入-running) | 同组两个 Pod 的 MinAvailable 依次为 2、3 时，要求 3 个成员的 Pod 提前绑定 GPU 并进入 Running | Public API (`repro/test_bugMC-5_mixed_minavailable.sh`) |
| [Bug 6](#bug-6-并发创建节点并绑定-pod-时verifyclusterinvariants-误报节点不存在) | 并发创建节点并绑定 Pod 时，`VerifyClusterInvariants` 误报节点不存在 | Public API (`repro/test_bugMC-7_snapshot.sh`) |
| [Bug 7](#bug-7-调度器与-kubelet-同时运行时未分配-gpu-的-pod-被标为-running-并计入就绪副本) | 调度器与 kubelet 同时运行时，未分配 GPU 的 Pod 被标为 Running 并计入就绪副本 | Public API (`repro/test_bugMC-8_gpu_adoption.sh`) |
| [Bug 8](#bug-8-两个节点的-kubelet-并发处理已绑定的-pending-pod-时同一-pod-的启动被发布并计数两次) | 两个节点的 kubelet 并发处理已绑定的 Pending Pod 时，同一 Pod 的启动被发布并计数两次 | Public API (`repro/test_bugMC-9_double_start.sh`) |
| [Bug 9](#bug-9-gpu-重新分配后kubelet-将终态-pod-恢复为-running导致两个运行中的-pod-占用同一张卡) | GPU 重新分配后，kubelet 将终态 Pod 恢复为 Running，导致两个运行中的 Pod 占用同一张卡 | Public API (`repro/test_bugMC-10_terminal_gpu.sh`) |
| [Bug 10](#bug-10-replicaset-缓存滞后时重复写入相同状态产生额外通知并导致并发扩容发生版本冲突) | ReplicaSet 缓存滞后时重复写入相同状态，产生额外通知并导致并发扩容发生版本冲突 | Public API (`repro/test_bugMC-14_status.sh`) |
| [Bug 11](#bug-11-watch-使用未来版本游标订阅时实时流会交付低于或等于游标的事件) | Watch 使用未来版本游标订阅时，实时流会交付低于或等于游标的事件 | Public API (`repro/test_bugMC-15_future_watch.sh`) |
| [Bug 12](#bug-12-store-关闭后未取消的-informer-持续重列控制器反复处理未变化的-replicaset) | Store 关闭后未取消的 informer 持续重列，控制器反复处理未变化的 ReplicaSet | Public API (`repro/test_bugMC-16_closed_relist.sh`) |
| [Bug 13](#bug-13-普通-update-使用零版本并与同名重建交错时新-pod-继承旧-uid-和创建时间导致-gpu-分配顺序错误) | 普通 Update 使用零版本并与同名重建交错时，新 Pod 继承旧 UID 和创建时间，导致 GPU 分配顺序错误 | Public API (`repro/test_bugMC-22_identity.sh`) |
| [Bug 14](#bug-14-pod-事件在-list-与-watch-之间被淘汰后replicaset-持续误报副本数并可能多建或漏建-pod) | Pod 事件在 LIST 与 Watch 之间被淘汰后，ReplicaSet 持续误报副本数并可能多建或漏建 Pod | Controlled timing (`repro/test_bugMC-24_watch_suffix.sh`) |
| [Bug 15](#bug-15-replicaset-多-worker-在成功后补记旧失败导致后续-pod-补建和扩容额外延迟) | ReplicaSet 多 worker 在成功后补记旧失败，导致后续 Pod 补建和扩容额外延迟 | Controlled timing (`repro/test_bugMC-26_retry.sh`) |
| [Bug 16](#bug-16-三人-podgroup-的-minavailable-为-2-时第三个-pod-在-gpu-充足的情况下仍无限等待) | 三人 PodGroup 的 MinAvailable 为 2 时，第三个 Pod 在 GPU 充足的情况下仍无限等待 | Public API (`repro/test_bugMC-27_gang_progress.sh`) |
| [Bug 17](#bug-17-非默认命名空间的-pod-在同域-gpu-空闲时仍无法自动绑定) | 非默认命名空间的 Pod 在同域 GPU 空闲时仍无法自动绑定 | Public API (`repro/test_bugMC-28_namespace.sh`) |
| [Bug 18](#bug-18-在-informer-首次分发后注册控制器已有-replicaset-在无新事件时一直缺少目标副本) | 在 informer 首次分发后注册控制器，已有 ReplicaSet 在无新事件时一直缺少目标副本 | Public API (`repro/test_bugMC-29_late_registration.sh`) |
| [Bug 19](#bug-19-移除-pod-的归属标签后原-replicaset-不补建副本状态仍显示满额) | 移除 Pod 的归属标签后，原 ReplicaSet 不补建副本，状态仍显示满额 | Public API (`repro/test_bugMC-30_owner.sh`) |
| [Bug 20](#bug-20-pod-订阅中断期间删除唯一副本后replicaset-无法自动补建状态仍显示一个副本) | Pod 订阅中断期间删除唯一副本后，ReplicaSet 无法自动补建，状态仍显示一个副本 | Public API (`repro/test_bugMC-31_relist.sh`) |
| [Bug 21](#bug-21-订户修改-watch-事件中的-pod-后其他订户历史回放和-informer-缓存读到未提交的值) | 订户修改 Watch 事件中的 Pod 后，其他订户、历史回放和 Informer 缓存读到未提交的值 | Public API (`repro/test_bugCR-D-37_watch.sh`) |
| [Bug 22](#bug-22-informer-回调原地修改模板标签后replicaset-控制器创建的-pod-不匹配服务端选择器) | Informer 回调原地修改模板标签后，ReplicaSet 控制器创建的 Pod 不匹配服务端选择器 | Public API (`repro/test_bugCR-D-38_informer.sh`) |
| [Bug 23](#bug-23-原地修改-replicaset-读取副本会在版本不变时改写模板控制器使用未提交的-gpu-编号创建-pod) | 原地修改 ReplicaSet 读取副本会在版本不变时改写模板，控制器使用未提交的 GPU 编号创建 Pod | Public API (`repro/test_bugCR-D-39_template.sh`) |
| [Bug 24](#bug-24-创建-pod-时保留客户端填写的-uid-和创建时间导致两个-pod-身份重复后创建者优先获得唯一的-gpu) | 创建 Pod 时保留客户端填写的 UID 和创建时间，导致两个 Pod 身份重复、后创建者优先获得唯一的 GPU | Public API (`repro/test_bugCR-D-40_metadata.sh`) |
| [Bug 25](#bug-25-replicaset-接受含负数的-pod-模板首次创建或删除后补建副本持续失败) | ReplicaSet 接受含负数的 Pod 模板，首次创建或删除后补建副本持续失败 | Public API (`repro/test_bugCR-D-44_template.sh`) |
| [Bug 26](#bug-26-合法的-252-或-253-字节-replicaset-名称导致首个-pod-持续创建失败) | 合法的 252 或 253 字节 ReplicaSet 名称导致首个 Pod 持续创建失败 | Public API (`repro/test_bugCR-D-45_long_name.sh`) |
| [Bug 27](#bug-27-replicaset-从-11-缩至-10-个副本时误删较早创建的-web-9保留最新的-web-10) | ReplicaSet 从 11 缩至 10 个副本时误删较早创建的 web-9，保留最新的 web-10 | Public API (`repro/test_bugCR-D-46_scale_down.sh`) |
| [Bug 28](#bug-28-单副本-replicaset-创建校验失败后持续重试特定名称下修正模板仍无法创建-pod) | 单副本 ReplicaSet 创建校验失败后持续重试，特定名称下修正模板仍无法创建 Pod | Public API (`repro/test_bugCR-D-47_retry.sh`) |
| [Bug 29](#bug-29-反复创建缩容并删除不同名称的-replicaset-后控制器仍为每个历史名称占用堆内存) | 反复创建、缩容并删除不同名称的 ReplicaSet 后，控制器仍为每个历史名称占用堆内存 | Public API (`repro/test_bugCR-D-48_retention.sh`) |
| [Bug 30](#bug-30-退避基数为-2ns上限为-5ns-时同一键第二次重试等待-5ns-而非-4ns) | 退避基数为 2ns、上限为 5ns 时，同一键第二次重试等待 5ns 而非 4ns | Public API (`repro/test_bugCR-D-50_odd_cap.sh`) |
| [Bug 31](#bug-31-小显存请求先到且大卡编号较小时两个-pod-在-gpu-充足的节点上持续无法成组绑定) | 小显存请求先到且大卡编号较小时，两个 Pod 在 GPU 充足的节点上持续无法成组绑定 | Public API (`repro/test_bugCR-D-52_gang_order.sh`) |
| [Bug 32](#bug-32-慢消费者测试在-1224-次写入未使待发队列越界时误报关闭超时) | 慢消费者测试在 1224 次写入未使待发队列越界时误报关闭超时 | Public API (`repro/test_bugCR-D-53_slow_consumer.py`) |
| [Bug 33](#bug-33-testwatcheventsupdatecache-在-update-已记录但版本尚未写入时误报-lastresourceversion--5-want-6) | TestWatchEventsUpdateCache 在 Update 已记录但版本尚未写入时误报 LastResourceVersion = 5, want 6 | Controlled timing (`repro/test_bugCR-D-54_last_rv.py`) |
| [Bug 34](#bug-34-控制器在读取和提交之间更新-replicaset-状态时testscaledown-因版本冲突偶发失败) | 控制器在读取和提交之间更新 ReplicaSet 状态时，TestScaleDown 因版本冲突偶发失败 | Controlled timing (`repro/test_bugCR-D-55_scale_down.py`) |

## Bug 1: ReplicaSet 批量增删 Pod 中途失败后停止调谐，副本数和就绪状态持续偏离目标

**Prior report** · Partly reported

**Location**: internal/controller/replicaset.go:318–320,334–340,345–352

### Impact

**控制器在实际增删通知全部处理完毕后，仍无法完成扩缩容或更新 ReplicaSet 状态。**

| 场景 | 目标副本 | 实际运行 | 状态副本 | 就绪副本 |
|---|---:|---:|---:|---:|
| 批量创建中途失败 | 3 | 1 | 0 | 0 |
| 批量删除中途失败 | 0 | 2 | 4 | 4 |

两种情况下，客户端通过 API 都能观察到错误结果。缓存已经与 API 一致，控制器继续处理新事件，但受影响的 ReplicaSet 无法自行收敛。

### Trigger scenario

使用单进程内存 store、apiserver、两个真实 informer、一个 ReplicaSet worker 和一个 kubelet。两个场景分别独立运行。

**创建场景**

1. 创建无 owner 的 `web-1`。
2. 创建目标副本数为 3 的 `web`。
3. 控制器成功创建 `web-0`，第二次创建因同名失败，第三次未执行。
4. 错误重排后，客户端删除占名 Pod。

**删除场景**

1. 等待 `web` 的 4 个副本全部就绪，将目标改为 0。
2. 控制器成功删除 `web-3`。
3. 并发客户端观察到该 Pod 消失，先行删除 `web-2`。
4. 控制器删除 `web-2` 时收到 `ErrNotFound`，余下两次删除未执行。

两组测试均等待实际通知送达，随后每隔 1.1 秒更新一次 ReplicaSet 元数据，共四次，保持目标副本数不变。

### Root cause

`internal/controller/replicaset.go:334–340,345–352` 先登记整批操作的 expectations。循环首次失败时只撤销当前失败项，随即返回，未执行的尾项仍占用计数。

`internal/store/store.go:129–138,184–196` 中，同名创建和删除不存在对象均在 `commit` 前返回，不产生对应通知。

结合实际送达的回调，按源码计算残留计数如下。

| 路径 | 预登记 | 失败补偿 | 实际通知 | 残留 |
|---|---:|---:|---:|---:|
| 创建 | 3 | 1 | 1 | 1 |
| 删除 | 4 | 1 | 2 | 1 |

删除路径的两条通知分别来自控制器和并发客户端。

`internal/controller/replicaset.go:318–320` 检查到残留计数后直接返回 `nil`，跳过副本差异计算及状态更新。`:253–271` 的 worker 将该轮记录为成功并调用 `Forget`，而 `internal/workqueue/ratelimiter.go:222–225` 仅清除退避记录。

未发起的操作没有后续通知，计数也没有超时清理机制。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |
| Public API | 3/8 |

第一行为创建，第二行为删除。删除测试另外五次由控制器先完成删除，均正常收敛。

- [可执行复现脚本](../repro/test_bugMC-1_batch.sh)
- 源码提交 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- Go `1.27.4 linux/amd64`，启用 `-race`
- 外部 Go 模块引用共享只读源码，未修改产品代码。

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
set -o pipefail
timeout -k 10s 4m bash <specular-output>/repro/test_bugMC-1_batch.sh < /dev/null 2>&1 | tee <specular-output>/confirmation/MC-1/repro.log
```

**创建路径原始输出**，见 `repro.log:7–14`。

```text
reconcile default/web failed: create pod web-1: store: object already exists (rate-limited requeue)
client removed unowned web-1
CREATE delivered=+web-0 errors=1 requeues=1 desired=3 owned=1 running=1 status=0 ready=0
CREATE wake=1 skipped=5 workerOK=5
CREATE wake=2 skipped=6 workerOK=6
CREATE wake=3 skipped=7 workerOK=7
CREATE wake=4 skipped=8 workerOK=8
CREATE STALLED desired=3 owned=1 running=1 status=0 ready=0 cacheEqual=true wakeups=4 samples=174 elapsed=4.416s
```

**删除路径原始输出**，见 `repro.log:107–114,153`。

```text
DELETE client observed web-3 absent, removed web-2
reconcile default/web failed: store: object not found (rate-limited requeue)
DELETE delivered=+web-0,+web-1,+web-2,+web-3,-web-3,-web-2 errors=1 requeues=1 desired=0 owned=2 running=2 status=4 ready=4
DELETE wake=1 skipped=6 workerOK=18
DELETE wake=2 skipped=7 workerOK=19
DELETE wake=3 skipped=8 workerOK=20
DELETE wake=4 skipped=9 workerOK=21
DELETE STALLED desired=0 owned=2 running=2 status=4 ready=4 cacheEqual=true wakeups=4 samples=174 elapsed=4.42s
DELETE public API stalled=3/8
```

`cacheEqual=true` 表明缓存与 API 对象一致。`skipped` 和 `workerOK` 同步增长，证明后续调谐持续执行并提前成功返回。预期创建场景最终五项计数全部为 3，删除场景全部为 0。

**独立对照组**均正常收敛。将同名失败移至批次末项，或正常执行 4→0 缩容，得到以下原始输出。

```text
CONTROL last-item collision recovered desired=3 owned=3 running=3 status=3 ready=3 events=+web-0,+web-1,+web-3
CONTROL normal 4->0 desired=0 owned=0 running=0 status=0 ready=0 events=+web-0,+web-1,+web-2,+web-3,-web-3,-web-2,-web-1,-web-0
```

测试进程正常结束，复现断言全部通过。

```text
PASS
ok  	github.com/LiShuMing/xlab/labs/k8s-lab/probe	27.590s
```

### Suggested fix

保留整批操作前的 expectations 登记。在错误分支持锁扣除失败项及所有尚未尝试的尾项，计数下限为零，同时保留已成功提交、仍待通知的操作。

增加创建和删除中途失败的回归用例，覆盖通知先于或晚于错误补偿到达的时序。

本次仅完成缺陷确认，未实施或验证修复。

**Reproduction test** · batch.sh (`repro/test_bugMC-1_batch.sh`)

## Bug 2: Pod 重列遗漏创建或删除通知后，ReplicaSet 持续跳过调谐，无法补建副本

**Prior report** · Partly reported

**Location**: `internal/informer/informer.go:225,235`、`internal/controller/replicaset.go:175,188,318`

### Impact

ReplicaSet 的实际 Pod 数量为 0，用户将目标副本数设置为 2 后，控制器仍不创建 Pod。

两条触发路径均实际复现。重新订阅后，工作线程完成了 8 次调谐，全部因预期未满足而跳过。持续观察至少 6 秒，实际副本数和缓存均为 0。缩容路径还保留了错误的 `status.replicas=1`。

### Trigger scenario

1. 启动真实的 API Server、Pod Informer、ReplicaSet Informer 和控制器。
2. Pod 订阅因消费滞后被存储层取消，此时发生以下任一情况。
   - **短命 Pod**：控制器成功创建 Pod，用户在 Add 通知送达前将其删除。
   - **缩容删除**：已有一个正常观察到的 Pod，控制器将副本数从 1 缩至 0，删除成功，但 Delete 通知未送达。
3. Informer 重新执行 LIST，获得准确的空快照并恢复 WATCH。
4. 用户再次请求扩容。控制器收到新的 ReplicaSet 事件，却持续跳过副本调整。

### Root cause

`internal/informer/informer.go:225-238` 直接用新快照替换缓存，只为仍然存在的对象派发 Add。已经消失的 Pod 不产生回调。

`internal/controller/replicaset.go:175-196` 依靠 Add 和 Delete 回调分别扣减创建、删除预期。重列后，这两种预期都可能残留。

`internal/controller/replicaset.go:318-321` 在计算副本差异之前检查预期，未满足便返回 `nil`。工作线程将其视为成功，不安排错误重试。预期计数自身也没有过期机制。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/3 |
| Controlled timing | 1/1 |
| Public API | 0/3 |
| Controlled timing | 1/1 |

前两行对应短命 Pod，后两行对应缩容删除。

[复现脚本](../../../../repro/test_bugMC-2_relist.sh) 使用 Go 1.27.4 和 `-race`，直接引用未经修改的目标源码。

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 5m ../../repro/test_bugMC-2_relist.sh < /dev/null 2>&1 | tee ../MC-2/repro.log
```

Level 1 仅延迟一个无关 Pod 的回调，并通过真实 API 产生 2200 次无关 Pod 变更，由存储层自行触发慢消费者驱逐。独立 Watch 核实目标操作已经提交。

**短命 Pod 的实际输出**

```text
delayed short web-0: ADDED@1205 DELETED@1206 watches=2 watchFrom=2207 web-0(Add,Delete)=(0,0) api=0 cache=0 status=0
delayed short desired=1 api=0 cache=0 status=0 skippedDelta=1
delayed short stable>=6s desired=2 api=0 cache=0 status=0 passesDelta=8 skippedDelta=8 errors=0 retries=0 podRV=2231
```

**缩容删除的实际输出**

```text
delayed scale web-0: DELETED@1207 watches=2 watchFrom=2208 web-0(Add,Delete)=(0,0) api=0 cache=0 status=1
delayed scale desired=1 api=0 cache=0 status=1 skippedDelta=1
delayed scale stable>=6s desired=2 api=0 cache=0 status=1 passesDelta=8 skippedDelta=8 errors=0 retries=0 podRV=2232
```

**正常通知对照组**

```text
control short desired=2 api=2 cache=2 status=2
control scale desired=2 api=2 cache=2 status=2
both paths observed, both delivery controls converged, all workers stopped
```

正确行为应与对照组一致，在缓存恢复准确后重新计算副本差异，最终达到目标副本数。

### Suggested fix

建议在重列完成时，根据快照版本和已成功提交的操作重新核销预期，并将受影响的 ReplicaSet 重新入队。

对于删除，可以通过新旧快照差异补发删除通知。对于从未进入缓存的短命 Pod，还需要结合操作提交版本判断预期是否已经被新快照覆盖。

保留正常缓存滞后期间的防重复创建保护，避免无条件清空全部预期。本次未修改或验证修复代码。

**Reproduction test** · relist.sh (`repro/test_bugMC-2_relist.sh`)

## Bug 3: Pod 首次 LIST 前，ReplicaSet 控制器多建副本并在缩容时删除原有的 Running Pod

**Prior report** · Partly reported

**Location**: `internal/controller/replicaset.go:232,326,334,350`，`internal/informer/informer.go:225`

### Impact

已有一个 Running Pod、目标副本数为 1 时，启动新的 ReplicaSet 控制器可能导致原 Pod 被删除，kubelet 额外启动替代 Pod。

**副本数最终恢复到 1，但原 Pod 的 UID 永久丢失。** 实测中，原 Pod 在替代 Pod 进入 Running 之前已经被删除。

本次验证覆盖模拟控制面的对象生命周期，未运行真实容器，也未证明无限扩容。

### Trigger scenario

1. 同一内存 API Server 中存在 `web` ReplicaSet，目标副本数为 1，已有归属它的 `web-1`，名称 `web-0` 可用。
2. 并发启动新的 ReplicaSet informer、控制器 worker、Pod informer 和 kubelet。
3. ReplicaSet 首次 LIST 完成并触发调谐，此时 Pod 首次 LIST 尚未完成。
4. worker 从空缓存计算缺额，创建 `web-0`。
5. Pod 首次 LIST 读取两个副本，触发后续缩容，控制器删除已有的 `web-1`。
6. kubelet 将替代 Pod `web-0` 转为 Running。

### Root cause

- `internal/controller/replicaset.go:232-242` 直接启动 worker，未等待两个 informer 完成首次同步。
- `internal/controller/replicaset.go:128-131,151-152,318` 中，新控制器的 `expectations`（尚待观察的创建和删除计数）初始为空，首次调谐可直接通过检查。
- `internal/controller/replicaset.go:326-336` 根据尚未填充的 Pod 缓存计算缺额并创建副本。
- `internal/informer/informer.go:105-119` 按缓存键排序。`internal/controller/replicaset.go:343-350` 从列表末尾删除多余副本，因此 `web-1` 会先于新建的 `web-0` 被删除。

已有的期望计数机制能够抑制当前控制器发出写入后的重复操作，但无法判断首次缓存是否已经就绪。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 350/500 |
| Public API | 328/500 |

第一组已有 Pending Pod，第二组已有 Running Pod。两组均仅统计额外创建先于首次 Pod LIST 提交、首次快照包含两个副本的试次。

复现脚本为 [test_bugMC-3_startup.sh](../../repro/test_bugMC-3_startup.sh)。使用 Go 1.27.4，通过外部临时客户端模块运行真实控制器、informer、API Server 和 kubelet，未修改目标源码。

执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
export LC_ALL=C
set -eo pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-3_startup.sh -n 500 -controls 30 < /dev/null 2>&1 | tee ../MC-3/reproduction.log
```

实际输出节选如下。

```text
warm=false barrier=false beforeList=350/500 otherOrder=59 unchangedUID=91
warm=false barrier=true beforeList=0/30 otherOrder=0 unchangedUID=30
warm=true barrier=false trial=2
before rv=14 desired=1 owned=1 old=web-1 uid=cd4852d6c62323f496c8bf6e64ea36f7 phase=Running
watch rv=15 ADDED web-0 uid=7e507f659a27f0ceffc8d46361f1aa0e phase=""
watch rv=17 DELETED web-1 uid=cd4852d6c62323f496c8bf6e64ea36f7 phase="Running"
watch rv=20 MODIFIED web-0 uid=7e507f659a27f0ceffc8d46361f1aa0e phase=""
watch rv=21 MODIFIED web-0 uid=7e507f659a27f0ceffc8d46361f1aa0e phase="Running"
initialPodList rv=16 owned=2 addedRV=15 deletedRV=17
after desired=1 owned=1 ready=1 survivor=web-0 get(web-1)=store: object not found kubeletStarts=1
warm=true barrier=false beforeList=328/500 otherOrder=96 unchangedUID=76
warm=true barrier=true beforeList=0/30 otherOrder=0 unchangedUID=30
```

版本号 `15 → 16 → 17 → 21` 分别对应额外创建、首次 LIST、删除原 Running Pod、替代 Pod 进入 Running。原对象最终无法通过 API 获取。

预期行为是保留已满足目标的原 Pod，无需额外创建、删除或启动。

**负对照**在启动 worker 前等待两份缓存同步。两组共 60 次全部保留原 UID，未发生额外创建。

### Suggested fix

在 `ReplicaSetController.Run` 启动 worker 前，调用两个 informer 的 `WaitForSync(ctx)`。同步失败或上下文取消时退出，保留现有 `expectations` 机制处理同步后的缓存滞后。

建议补充已有 Running Pod 的启动回归测试，同时断言原 UID 保持不变、创建和删除计数为零、kubelet 无额外启动。

调用方等待同步的方案已通过负对照验证。尚未修改或测试控制器源码补丁。

**Reproduction test** · startup.sh (`repro/test_bugMC-3_startup.sh`)

## Bug 4: PodGroup 首个成员绑定后发生取消、冲突或删除，导致 GPU 持续被占用且剩余成员无法调度

**Location**: internal/scheduler/scheduler.go:265

### Impact

已复现。调度器提交成组绑定时发生中断，会留下仅部分成员绑定的状态。已绑定成员持续占用 GPU，剩余成员无法达到 `MinAvailable` 门槛，其他需要完整节点资源的任务也无法调度。

三轮实验共捕获 **218 次失败后部分绑定**。每次连续重试 12 轮均未恢复。进一步验证的 7 个样本中，重新启动调度器后，其他 CPU 任务全部成功，受影响的组员和双卡任务仍然等待。外部删除占卡成员后，双卡任务立即得到两张卡。

影响已在 k8s-lab 真实内存控制面中验证，GPU 为节点声明的模拟设备。

### Trigger scenario

1. 创建具有两张可用 GPU 的 Ready 节点。
2. 创建同属 `train` 的 Pod `a`、`b`，各请求一张 GPU，均设置 `MinAvailable=2`。
3. 调用 `ScheduleOnce`，调度器完成整组规划，并成功提交 `a` 的绑定。
4. 独立客户端通过一次一致性 LIST 观察到 `a` 已绑定、`b` 未绑定，随后发生以下任一操作：
   - 调用方取消调度上下文。
   - 客户端按当前对象版本修改 `b` 的标签。
   - 客户端删除 `b`，随后重新创建同规格成员。
5. 调度器返回已绑定数量 `1` 和对应错误。
6. 使用有效上下文重新调度，`a` 持续占卡，`b` 始终未绑定。

### Root cause

`internal/scheduler/scheduler.go:249-253` 调用 `planUnitAtomic` 完成整组规划，再将各组的绑定操作展开至同一个 `commits` 列表。

`planUnitAtomic` 在 `scheduler.go:284-290` 实现的回滚只恢复本轮规划使用的临时 GPU 空闲表。

实际提交发生在 `scheduler.go:257-268`。每个 Pod 独立检查上下文并调用 `api.Update`。后续取消或更新失败时，函数直接返回已经成功绑定的数量，之前提交的绑定继续生效。

`internal/apiserver/apiserver.go:120-138` 和 `internal/store/store.go:159-175` 对单个对象执行版本检查和提交。`store.go:202-219` 的一致性 LIST 可以直接读到两次提交之间的状态。

后续重试无法自行修复：

- `scheduler.go:201-207` 扣除已绑定成员的 GPU，并将该成员排除在候选列表之外。
- `scheduler.go:246-247` 因剩余候选成员只有一个，跳过整个组。
- `scheduler.go:340-341` 因节点只剩一张空闲 GPU，拒绝独立双卡任务。

因此，在组员数量、门槛和已有绑定保持不变时，每次重新调度都会得到相同结果。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 100/100（首轮，部分可见） |
| Public API | 0/100（首轮，取消） |
| Public API | 0/100（首轮，冲突） |
| Public API | 7/100（首轮，删除） |
| Public API | 100/100（第二轮，部分可见） |
| Public API | 88/100（第二轮，取消） |
| Public API | 24/100（第二轮，冲突） |
| Public API | 9/100（第二轮，删除） |
| Public API | 54/100（普通构建，部分可见） |
| Public API | 64/100（普通构建，取消） |
| Public API | 14/100（普通构建，冲突） |
| Public API | 12/100（普通构建，删除） |

[可执行复现脚本](../../repro/test_bugMC-4_gang.sh)

源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，Go 1.27.4，linux/amd64。脚本使用外部临时 Go 模块引用只读源码，未修改被测实现。

首轮使用 12 个并发读取客户端。第二轮增加至 96 个客户端并同步启动。第三轮保持 96 个客户端，关闭 Go 竞态检测器。

**实际执行命令**

```bash
cd <specular-output>/confirmation/shared-worktree
export LC_ALL=C
set -euo pipefail
```

首轮使用初版脚本。

```bash
timeout -k 10s 5m ../../repro/test_bugMC-4_gang.sh < /dev/null 2>&1 | tee ../MC-4/repro.log
```

调整客户端并发后执行。

```bash
timeout -k 10s 5m ../../repro/test_bugMC-4_gang.sh < /dev/null 2>&1 | tee ../MC-4/repro-96.log
```

关闭竞态检测器执行。

```bash
RACE=false timeout -k 10s 5m ../../repro/test_bugMC-4_gang.sh < /dev/null 2>&1 | tee ../MC-4/repro-plain.log
```

**普通构建的决定性原始输出**

```text
observe LIST a=n[0] rv=5 b="" rv=4 then bound=2 err=<nil>
batch observe 54/100
cancel LIST a=n[0] rv=5 b="" rv=4 then bound=1 err=context canceled
cancel retries=12 newlyBound=0 a=[0] b="" allocated=1 free=1 recreatedB=false
cancel restarted Run: cpu=12/12 elapsed=361ms b=unbound wide=unbound free=1 VerifyClusterInvariants=nil
cancel external Delete(a): wide=[0 1]
batch cancel 64/100
conflict LIST a=n[0] rv=5 b="" rv=4 then bound=1 err=store: conflict, resourceVersion is stale: got 4, current is 6
conflict retries=12 newlyBound=0 a=[0] b="" allocated=1 free=1 recreatedB=false
conflict restarted Run: cpu=12/12 elapsed=361ms b=unbound wide=unbound free=1 VerifyClusterInvariants=nil
conflict external Delete(a): wide=[0 1]
batch conflict 14/100
delete LIST a=n[0] rv=5 b="" rv=4 then bound=1 err=store: object not found
delete retries=12 newlyBound=0 a=[0] b="" allocated=1 free=1 recreatedB=true
delete restarted Run: cpu=12/12 elapsed=362ms b=unbound wide=unbound free=1 VerifyClusterInvariants=nil
delete external Delete(a): wide=[0 1]
batch delete 12/100
```

预期整组提交成功时绑定两个成员，提交失败时该组零占用。实际三种失败路径都返回 `bound=1`，并在后续重试中保持 `allocated=1`。

成功路径中独立 LIST 观察到的部分状态属于补充证据。持续影响由失败返回、重试和实际调度结果共同确认。

**独立对照实验**

```text
control cards=1 bound=0 allocated=0
control cards=2 bound=2 allocated=2
```

资源不足时规划正确撤销，资源充足且无并发中断时整组成功，说明缺陷位于提交阶段。

### Suggested fix

保留调度单元的组边界，通过 apiserver 提供整组条件绑定操作。

存储层在同一临界区内验证全部成员的存在性、对象版本和绑定条件。验证全部通过后统一提交，任一条件失败则整组零写入。取消也应在这一提交边界处理。

同时增加取消、版本冲突、删除重建、并发 LIST 和失败后重试的回归测试。单纯事后逐笔撤销仍会留下可被客户端观察的部分发布窗口。

修复建议尚未实施或验证。

**Reproduction test** · gang.sh (`repro/test_bugMC-4_gang.sh`)

## Bug 5: 同组两个 Pod 的 MinAvailable 依次为 2、3 时，要求 3 个成员的 Pod 提前绑定 GPU 并进入 Running

**Location**: `internal/scheduler/scheduler.go:232-249`

### Impact

调度器允许尚未满足最低成员数量的 Pod 占用 GPU 并进入 `Running`。

实测两个成员占满节点的两块 GPU，后续三轮调度均未纠正绑定，另一个独立的单卡请求无法获得资源。显式删除高门槛 Pod 后，该请求才获得释放的 GPU。

### Trigger scenario

1. 创建一个 Ready 节点，提供两块 GPU。
2. 在同一命名空间依次创建两个属于同一 `PodGroup` 的 Pending Pod，各请求一块 GPU，`MinAvailable` 分别为 2、3。
3. 调用 `Scheduler.ScheduleOnce`。
4. 通过 API 读取绑定结果，再启动真实 informer 和 kubelet。
5. 重复调度三轮，并提交独立的单卡请求。

整个过程无写冲突、取消或故障注入。

### Root cause

- `internal/apis/types.go:99-102` 在每个 Pod 上声明独立的 `MinAvailable`。
- `internal/apiserver/apiserver.go:281-290` 仅校验门槛非负，允许同组成员声明不同值。
- `internal/scheduler/scheduler.go:212-218` 按创建时间、名称排序。
- `internal/scheduler/scheduler.go:232-239` 仅从首个成员记录组门槛，后续成员只追加到列表。
- `internal/scheduler/scheduler.go:246-249` 使用首个门槛检查组大小并截取待调度成员，未复核每个成员的最低要求。
- `internal/scheduler/scheduler.go:256-269` 将两项绑定提交至 API。

因此，门槛较低的成员排在前面时，调度器按两人完成规划和提交。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 2/2 |

两次正向试验分别通过 `Create` 直接形成混合门槛，以及通过 `Update` 将第二个成员的门槛从 2 提高至 3。

[复现脚本](../../repro/test_bugMC-5_mixed_minavailable.sh) 使用独立的临时 Go 模块引用只读源码，启用 `-race`，未修改目标代码。

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
export LC_ALL=C
set -o pipefail
timeout -k 10s 5m ../../repro/test_bugMC-5_mixed_minavailable.sh < /dev/null 2>&1 | tee ../MC-5/repro.log
```

关键原始输出：

```text
create min=[2,3] members=2 bound=2 allocated=2 free=0 GPUcheck=ok
create before-kubelet pod=pod-5 min=3 node=node-2 gpu=[2] phase=Pending
create after-retries=3 kubelet-started=2 pod=pod-5 min=3 node=node-2 gpu=[2] phase=Running
create other-bound=0 other-node=""
create delete=pod-5 other-bound=1 other-gpu=[2]
update min=[2,3] members=2 bound=2 allocated=2 free=0 GPUcheck=ok
update before-kubelet pod=pod-5 min=3 node=node-2 gpu=[2] phase=Pending
update after-retries=3 kubelet-started=2 pod=pod-5 min=3 node=node-2 gpu=[2] phase=Running
```

**预期行为**是拒绝不一致的组配置，或等待满足所有被选成员的门槛。实际结果是门槛为 3 的成员在组内仅有两人时获得绑定并进入 `Running`。

**对照试验**仅改变门槛组合，节点资源和请求保持一致。

```text
reverse min=[3,2] members=2 bound=0 allocated=0 free=2 GPUcheck=ok
reverse other-bound=1 other-node="node-2"
both-three min=[3,3] members=2 bound=0 allocated=0 free=2 GPUcheck=ok
both-two min=[2,2] members=2 bound=2 allocated=2 free=0 GPUcheck=ok
```

对照结果证实，混合门槛的调度结果取决于首个成员的值。测试中的 `PASS` 表示异常行为和对照结果均符合复现断言。

### Suggested fix

在组装调度单元时检测同组成员的 `MinAvailable` 是否一致。发现不一致时跳过整组并报告配置错误，避免按首值继续规划。

在 `internal/scheduler/scheduler_test.go` 补充 `[2,3]`、`[3,2]`、`[2,2]`、`[3,3]` 和调度前修改门槛的回归用例。

本次仅验证缺陷，未实施或测试修复。

**Reproduction test** · mixed_minavailable.sh (`repro/test_bugMC-5_mixed_minavailable.sh`)

## Bug 6: 并发创建节点并绑定 Pod 时，`VerifyClusterInvariants` 误报节点不存在

**Location**: `internal/scheduler/scheduler.go:462,466,492–494`

### Impact

`VerifyClusterInvariants` 会对合法的 GPU 绑定返回错误，导致调用方错误地判定集群违反设备分配约束。

实际复现中，客户端条件更新和真实调度器绑定两条路径均触发误报。即使随后独立复检成功，原调用已经返回错误，消费该结果的 Go 测试仍然失败。

影响限于并发检查的准确性。未观察到 GPU 重复分配、存储损坏或静态检查误报。

### Trigger scenario

同一命名空间内只有一个请求 GPU 的 Pod 和一个待创建节点。

| 顺序 | 检查器 | 写入方 | 实际存储版本 |
|---|---|---|---|
| 1 | | 创建未绑定的 Pending Pod `p` | 2 |
| 2 | LIST nodes，得到空列表 | | 2 |
| 3 | | 创建 Ready 节点 `n`，包含 GPU 1 | 3 |
| 4 | | 将 `p` 绑定到 `n`，分配 GPU 1 | 4 |
| 5 | LIST pods，得到已绑定的 `p` | | 4 |
| 6 | 使用旧节点表，返回未知节点错误 | | 4 |

三个真实版本均满足设备约束。从未出现 Pod 已绑定但节点不存在的状态。

### Root cause

`internal/scheduler/scheduler.go:462,466` 分两次读取集群对象。

```go
nodeObjs, err := api.List("nodes", namespace)
```

```go
podObjs, err := api.List("pods", namespace)
```

`internal/apiserver/apiserver.go:209–217` 将两次请求分别转交给 `Store.List`。后者在 `internal/store/store.go:202–219` 独立获取和释放读锁。

因此，节点创建及 Pod 绑定可以发生在两次读取之间。检查器没有比较版本，直接使用旧节点表执行 `scheduler.go:492–494`。

```go
devs, ok := nodeGPUs[p.Spec.NodeName]
if !ok {
    return fmt.Errorf("pod %s bound to unknown node %q", p.Name, p.Spec.NodeName)
}
```

这里每次读取自身都具有原子性，但组合结果可能不对应任何真实的集群状态。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 41/4096 |
| Public API | 15/4096 |
| Public API | 912/4096 |
| Public API | 112/4096 |

四行依次对应普通运行的 `Update`、`ScheduleOnce`，以及开启 `-race` 后的 `Update`、`ScheduleOnce`。每轮使用独立存储和八个并发检查调用，按至少出现一次误报的轮次计数。

**复现脚本**：[test_bugMC-7_snapshot.sh](../../repro/test_bugMC-7_snapshot.sh)

使用 Go 1.27.4，在外部临时 Go 模块中引用只读源码。未修改目标源码，未注入状态，未增加延时。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree

timeout -k 10s 5m ../../repro/test_bugMC-7_snapshot.sh </dev/null

timeout -k 10s 5m ../../repro/test_bugMC-7_snapshot.sh -race </dev/null
```

**普通运行的关键原始输出**

```text
    snapshot_test.go:149: writes: pod@2 node="" -> node n@3 GPU=1 -> pod@4 node="n" GPUs=[1]
    snapshot_test.go:149: VerifyClusterInvariants returned: pod p bound to unknown node "n"
    snapshot_test.go:149: independent recheck=<nil>; original error=pod p bound to unknown node "n"; test failed=true
    snapshot_test.go:154: Update: false errors=41/32768 calls, affected=41/4096 trials, stable errors=0/4096
    snapshot_test.go:154: ScheduleOnce: false errors=15/32768 calls, affected=15/4096 trials, stable errors=0/4096
--- FAIL: TestConcurrent (0.56s)
```

**开启 `-race` 的关键原始输出**

```text
    snapshot_test.go:154: Update: false errors=1003/32768 calls, affected=912/4096 trials, stable errors=0/4096
    snapshot_test.go:154: ScheduleOnce: false errors=120/32768 calls, affected=112/4096 trials, stable errors=0/4096
--- FAIL: TestConcurrent (1.88s)
```

两次执行均因误报断言失败而退出，退出码为 `1`。未出现 Go 数据竞争检测报告。

**串行对照**

```text
    snapshot_test.go:77: pending: <nil>
    snapshot_test.go:79: node present: <nil>
    snapshot_test.go:81: bound: <nil>
    snapshot_test.go:83: node deleted: pod p bound to unknown node "n"
    snapshot_test.go:85: pod deleted: <nil>
--- PASS: TestSerial (0.00s)
```

合法绑定预期返回 `nil`。对照证明，真实删除节点后才应出现上述错误。全部 16,384 次写入完成后的独立复检均通过。

### Suggested fix

建议在 `apiserver.Server` 增加同时读取节点和 Pod 的一致快照接口，由存储层在同一读锁内完成两类对象的读取和深拷贝。

也可以复用 `Store.ListWithRevision`，检查两次读取返回的全局版本是否一致。版本不同则重新读取，重试耗尽时明确返回快照不一致错误，避免错误判定设备违规。

本次仅完成缺陷确认，未实施或验证修复。

**Reproduction test** · snapshot.sh (`repro/test_bugMC-7_snapshot.sh`)

## Bug 7: 调度器与 kubelet 同时运行时，未分配 GPU 的 Pod 被标为 Running 并计入就绪副本

**Location**: `internal/kubelet/kubelet.go:180-186,200-207`、`internal/scheduler/scheduler.go:201-207,496-497`

### Impact

请求一张 GPU 的 Pod 在未获得任何设备时被标记为 `Running`。ReplicaSet 控制器随后将其计入 `ReadyReplicas`，而集群仍显示所有 GPU 空闲。

直接创建 Pod 时复现 **31/32 次**，通过 ReplicaSet 创建时复现 **19/32 次**。全部 50 次异常均未在后续调度中恢复。

影响已在真实 Go 控制面中验证。该项目模拟容器生命周期，未执行物理 GPU 工作负载。

### Trigger scenario

1. 创建两个 Ready 节点，每个节点拥有一张显存为 16 MiB 的 GPU。
2. 同时运行 Scheduler 和 kubelet，共享 Pod informer，即负责监听资源变化并维护缓存的组件。
3. 创建尚未绑定的 Pod，指定 `GPURequest=1`、`GPUMemoryMiB=8`。
4. kubelet 先完成条件更新，仅写入 `NodeName`。
5. kubelet 将 Pod 标记为 `Running`，调度器随后跳过该 Pod。

### Root cause

`internal/kubelet/kubelet.go:180-186` 在节点名为空时直接代绑，没有判断调度器是否启用，也没有分配 GPU。

`internal/apiserver/apiserver.go:281-290` 未校验已绑定 Pod 的设备数量是否满足请求。资源版本检查允许第一个合法版本的更新成功，因此无法阻止这种不完整绑定。

随后发生两个关键动作：

- `internal/kubelet/kubelet.go:200-207` 无条件写入 `Running` 并记录启动成功。
- `internal/scheduler/scheduler.go:201-207` 将已有节点名的 Pod 视为已调度对象，仅扣除已有设备分配，随后跳过。

最终，`internal/controller/replicaset.go:374-393` 根据 `Running` 计算并写入就绪副本数。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 31/32 |
| Public API | 19/32 |

第一组直接创建 Pod，第二组通过 ReplicaSet 创建。两组均使用真实并发工作线程、公开 Go API 和真实存储，没有修改目标源码。

[复现脚本](../../../../repro/test_bugMC-8_gpu_adoption.sh)

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 3m bash ../../repro/test_bugMC-8_gpu_adoption.sh < /dev/null > ../MC-8/run.log 2>&1
```

**直接创建 Pod 的原始输出：**

```text
direct ADDED pod=gpu rv=4 phase="Pending" node="" request=1 assigned=[]
direct MODIFIED pod=gpu rv=5 phase="Pending" node="node-3" request=1 assigned=[]
direct MODIFIED pod=gpu rv=6 phase="Running" node="node-3" request=1 assigned=[]
direct ScheduleOnce=[0 0 0 0 0] fresh=0 GET rv=6 phase=Running assigned=[] started=1 allocated=0 free=2
direct VerifyClusterInvariants: pod gpu requested 1 GPUs but assigned []
```

**ReplicaSet 消费错误状态的原始输出：**

```text
rs MODIFIED pod=gpu-0 rv=7 phase="" node="node-3" request=1 assigned=[]
rs MODIFIED pod=gpu-0 rv=8 phase="Running" node="node-3" request=1 assigned=[]
rs GET ReadyReplicas=1 replicas=1 desired=1
rs ScheduleOnce=[0 0 0 0 0] fresh=0 GET rv=8 phase=Running assigned=[] started=1 allocated=0 free=2
rs VerifyClusterInvariants: pod gpu-0 requested 1 GPUs but assigned []
```

**批次统计：**

```text
batch=direct missing=31/32
batch=rs missing=19/32
```

**独立对照组**让调度器先完成绑定，再启动 kubelet，得到预期结果：

```text
control MODIFIED pod=gpu rv=5 phase="Pending" node="node-3" request=1 assigned=[0]
control MODIFIED pod=gpu rv=6 phase="Running" node="node-3" request=1 assigned=[0]
control ScheduleOnce=[0 0 0 0 0] fresh=0 GET rv=6 phase=Running assigned=[0] started=1 allocated=1 free=1
control VerifyClusterInvariants: <nil>
```

### Suggested fix

为 kubelet 增加明确的调度模式配置。

- 启用独立调度器时，禁止 kubelet 认领未绑定 Pod。
- 写入 `Running` 前，重新确认节点归属及 GPU 分配数量满足请求。
- 保留无调度器演示模式下 CPU Pod 的原有代绑行为。

建议增加 Scheduler、kubelet 和 ReplicaSet 同时运行的并发回归测试。此次仅确认缺陷，修复方案尚未实施或验证。

**Reproduction test** · gpu_adoption.sh (`repro/test_bugMC-8_gpu_adoption.sh`)

## Bug 8: 两个节点的 kubelet 并发处理已绑定的 Pending Pod 时，同一 Pod 的启动被发布并计数两次

**Location**: internal/kubelet/kubelet.go:192-209

### Impact

Pod 始终绑定在 `node-a`，但两个节点均报告启动成功。实际只有一次 `Pending → Running` 转换，两个 `Started()` 读数合计却为 2。Watch 和 informer 还收到额外一次 `Running → Running` 更新。

缓存同步、重新调度、刷新标签、删除 Pod 及 worker 退出均未纠正重复计数。

影响范围为模拟控制面的状态发布、启动计数和日志。该实验系统不运行实际容器，本次测试的 GPU 分配保持正确。

### Trigger scenario

1. 创建两个 Ready 节点和一个 Pending Pod，调用 `ScheduleOnce` 将 Pod 绑定到 `node-a`，分配 GPU 1。
2. 两个节点的 kubelet 共享 Pod informer，各自通过独立队列处理同一个 Pod。两者首次读取均看到 Pending。
3. 第一个 worker 使用版本 5 提交 Running，生成版本 6。
4. 第二个 worker 重读到版本 6 的 Running，继续提交 Running，生成版本 7。两次调用均成功返回，各自增加一次启动计数。

### Root cause

`internal/kubelet/kubelet.go:145-147,163-173` 检查缓存和首次读取的阶段。180–189 行对已经绑定的 Pod 跳过绑定操作，却没有排除其他节点拥有的 Pod。

**第二次读取刷新了资源版本，却没有重新判断启动条件。** `internal/kubelet/kubelet.go:192-202` 直接使用最新版本提交 Running。

`internal/apiserver/apiserver.go:145-169` 接受相同状态的更新。`internal/store/store.go:159-175` 检查版本是否匹配，第二次提交使用了正确的新版本，因此不会触发冲突重试。

两次成功提交分别执行 `internal/kubelet/kubelet.go:206-209` 的计数和日志操作。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 94/1000 |
| Public API | 11/100 |

[复现脚本](../../repro/test_bugMC-9_double_start.sh) 已实际执行。源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，环境为 Go 1.27.4 linux/amd64。脚本在外部临时模块中引用原始源码，共享工作树未修改。

第一批运行 1,000 次。补充核验的实际命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
export LC_ALL=C
set -o pipefail
timeout -k 10s 5m <specular-output>/repro/test_bugMC-9_double_start.sh 100 < /dev/null 2>&1 | tee <specular-output>/confirmation/MC-9/public-api-100.log | tail -n 32
```

预期仅绑定节点成功启动一次，计数为 `[1 0]`。两批单 kubelet 对照均符合预期。

双 kubelet 核验批次的关键原始输出：

```text
scheduled uid=0cff0fbf6892d73501a183c39fa435b7 rv=5 phase=Pending node=node-a gpu=[1]
watch MODIFIED uid=0cff0fbf6892d73501a183c39fa435b7 rv=6 node=node-a informer=Pending@5->Running@6
watch MODIFIED uid=0cff0fbf6892d73501a183c39fa435b7 rv=7 node=node-a informer=Running@6->Running@7
synced rv=7 Started(node-a,node-b)=[1 1]
after 160ms rv=7 phase=Running rescheduled=0 Started=[1 1]
after metadata refresh rv=8 Started=[1 1]
after delete and worker exit cached=0 Started=[1 1]
kubelet: pod default/solo now Running on node-b
kubelet: pod default/solo now Running on node-a
first match trial=9
Public API: reproduced=11/100
```

第一批原始汇总：

```text
Public API: reproduced=94/1000
```

相同 UID、未变更的完整 Spec、连续两个不同资源版本和 `[1 1]` 共同证明重复发布。脚本对第二个事件采用 3 ms 观察窗口，可能漏计延迟到达的事件。

### Suggested fix

在识别到 Pod 已绑定其他节点时立即返回。使用末次读取的对象重新检查 UID、节点归属和阶段。已经 Running 时直接返回。

只有同一份快照满足启动条件时，才使用该快照的资源版本提交状态，并在成功完成转换后计数。保留现有冲突重试机制。

建议补充双节点回归测试，断言同一 UID 只产生一次启动发布，且仅绑定节点计数。本次未实施或验证修复。

**Reproduction test** · double_start.sh (`repro/test_bugMC-9_double_start.sh`)

## Bug 9: GPU 重新分配后，kubelet 将终态 Pod 恢复为 Running，导致两个运行中的 Pod 占用同一张卡

**Location**: `internal/kubelet/kubelet.go:145,171,200`，`internal/scheduler/scheduler.go:198,203,513`

### Impact

集群只有一张可用 GPU 时，API 返回两个具有不同 UID 的 `Running` Pod，且两者均绑定 `node-2/1`。ReplicaSet 控制器进一步将两个副本计为就绪，写回 `readyReplicas=2`。

重复调度和 kubelet 重新同步均未消除冲突。实测中，手动删除旧 Pod 后设备独占性恢复。

已验证的影响范围是 k8s-lab 模拟控制面的设备分配和就绪状态。未执行真实 GPU 硬件负载。

### Trigger scenario

1. 创建两个 Ready 节点，其中 `node-2` 只有一张 GPU，`node-3` 没有 GPU。
2. 创建请求一张 GPU 的 Pod `p4`，由调度器分配设备，再由 kubelet 将其启动。
3. 停止 kubelet，通过正常的 `UpdateStatus` 将 `p4` 标记为 `Succeeded` 或 `Failed`，保留其对象和设备绑定。
4. 创建同样请求一张 GPU 的 `p5`。调度器将 `node-2/1` 分配给 `p5`。
5. 恢复 kubelet。它处理初始 LIST 中的两个 Pod，将旧 Pod 和新 Pod 都置为 `Running`。
6. 通过 API 读取两个 Pod，并执行 `VerifyClusterInvariants`，观察重复分配。

### Root cause

调度器与 kubelet 对终态 Pod 的处理存在不一致。

| 代码位置 | 实际行为 |
|---|---|
| `internal/scheduler/scheduler.go:198-207` | 计算剩余设备前跳过 `Succeeded` 和 `Failed`，允许重新分配其 GPU。 |
| `internal/scheduler/scheduler.go:261-265` | 将设备绑定提交给新 Pod。 |
| `internal/kubelet/kubelet.go:145,171` | 缓存检查和首次 API 读取只排除 `Running`，终态 Pod 仍能继续启动。 |
| `internal/kubelet/kubelet.go:192-202` | 再次读取最新对象后直接写入 `Running`，没有终态检查。 |
| `internal/apiserver/apiserver.go:145-158` | `UpdateStatus` 保留原有 Spec，因此旧设备绑定仍然存在。 |

`internal/store/store.go:159-175` 的乐观并发检查只比较当前对象的资源版本。新 Pod 的绑定更新不会改变旧 Pod 的版本，因此旧 Pod 的状态更新能够成功提交。

`internal/scheduler/scheduler.go:513-514` 可以检测到重复分配，但没有自动纠正行为。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 9/9 |

[可执行复现脚本](../../repro/test_bugMC-10_terminal_gpu.sh) 已实际执行。使用 Go 1.27.4，通过外部临时 Go module 引用只读源码，启用 `-race -count=3`。未修改被测源码。

测试版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`。

**实际执行命令**

```bash
export LC_ALL=C
cd <specular-output>/confirmation/shared-worktree || exit 1
chmod +x ../../repro/test_bugMC-10_terminal_gpu.sh
timeout -k 10s 5m ../../repro/test_bugMC-10_terminal_gpu.sh < /dev/null > ../MC-10/reproduction.log 2>&1
```

**预期行为**

旧 Pod 保持终态。新 Pod 独占重新分配的 GPU，`VerifyClusterInvariants` 返回 `nil`。

**实际输出原文**

```text
API p4 Running -> Succeeded rv=7 retained=node-2/[1]
WATCH rv=9 p5 phase="Pending" node=node-2 GPU=[1]
after reuse VerifyClusterInvariants=<nil>
WATCH rv=10 p4 phase="Running" node=node-2 GPU=[1]
WATCH rv=11 p5 phase="Running" node=node-2 GPU=[1]
API p4=Running p5=Running starts=2 same-device=node-2/1
VerifyClusterInvariants=GPU node-2/1 double-booked by pods p4 and p5
after 5 passes + fresh LIST + z-check Running: ownerRVs=10,11 unchanged; VerifyClusterInvariants=GPU node-2/1 double-booked by pods p4 and p5
manual delete of old Pod: VerifyClusterInvariants=<nil>
```

设备重新分配后，首次检查仍然通过。随后旧 Pod 在版本 10 恢复为 `Running`，新 Pod 在版本 11 进入 `Running`，设备独占检查明确报告 `double-booked`。

`Failed` 分支也触发相同问题。ReplicaSet 场景进一步证明控制器消费了错误状态。

```text
API p4 Running -> Failed rv=7 retained=node-2/[1]
```

```text
API job-0=Running job-1=Running starts=2 same-device=node-2/1
API job replicas=2 readyReplicas=2
VerifyClusterInvariants=GPU node-2/1 double-booked by pods job-0 and job-1
```

**阴性对照**

在 kubelet 恢复前删除旧 Pod，三次试验均只启动一个 Pod，设备独占检查通过。

```text
CONTROL deleted before restart: starts=1 VerifyClusterInvariants=<nil>
```

三个正向场景各复现 3/3。脚本退出码为 0，表示针对上述异常行为的断言全部成立。

### Suggested fix

在 `Kubelet.syncPod` 中统一判断 Pod 是否允许启动。

- 对 `Running`、`Succeeded` 和 `Failed` 直接返回。
- 在缓存读取、首次 API 读取以及最终状态写入前的最新对象读取处应用相同检查。
- 保留资源版本校验，兼容当前控制器创建的初始 Phase 为空的 Pod。

建议增加调度器与 kubelet 联合回归测试，覆盖两种终态、设备重新分配、kubelet 重启和 ReplicaSet 就绪计数。

本次仅确认缺陷，尚未实施或验证修复。

**Reproduction test** · terminal_gpu.sh (`repro/test_bugMC-10_terminal_gpu.sh`)

## Bug 10: ReplicaSet 缓存滞后时重复写入相同状态，产生额外通知并导致并发扩容发生版本冲突

**Prior report** · Partly reported

**Location**: internal/controller/replicaset.go:379,388,392-393，internal/store/store.go:170-174

### Impact

控制器在 ReplicaSet 状态已经正确时再次提交相同状态，导致 `resourceVersion` 从 4 增至 5，并额外产生一次可回放的 `MODIFIED` 事件。

使用真实 `Get` 返回版本进行扩容的两批共 6,000 次试验中，观察到 **11 次重复写入，其中 8 次导致扩容请求返回 `ErrConflict`**，目标副本数仍为 1。

缓存追平后，控制器能够停止重复写入。已经产生的版本变化、通知和请求失败无法自动撤销。未观察到无限自激循环。

### Trigger scenario

1. 创建期望副本数为 1 的 ReplicaSet，以及归属于它的一个 Pending Pod。ReplicaSet 初始状态为 `(0,0)`。
2. 启动两个独立的 informer 和一个控制器 worker。两个初始 LIST 已完成，但 Add 回调尚未全部执行。
3. worker 取出 ReplicaSet 对应的 key。Pod Add 回调再次将同一个 key 标记为需要处理。
4. 第一次 reconcile 计算出状态 `(1,0)`，提交成功，版本变为 4。
5. 第二次 reconcile 在 ReplicaSet 缓存收到上次更新前执行。缓存仍显示 `(0,0)`，服务端已经是 `(1,0)`。
6. 控制器取得最新版本 4，再次提交 `(1,0)`，版本变为 5。此前读取版本 4 的扩容客户端随即发生版本冲突。

整个过程无需故障注入或多个 worker 同时处理同一个 key。

### Root cause

`internal/controller/replicaset.go:379` 的幂等判断仅比较缓存中的状态。

```go
if rs.Status.Replicas == ownedCount && rs.Status.ReadyReplicas == ready {
    return nil
}
```

随后第 388–393 行虽然重新读取服务端对象，却只使用它的版本，没有重新比较状态。

```go
cur, err := c.api.Get("replicasets", ns, name)
// ...
rv := parseRV(cur.GetObjectMeta().ResourceVersion)
if _, err := c.api.UpdateStatus("replicasets", statusCopy, rv); err != nil {
```

`internal/apiserver/apiserver.go:154-158` 合并状态后调用存储层。`internal/store/store.go:167-174` 检查版本匹配后直接递增修订并提交事件。

因此，乐观并发控制允许这次等值写入。工作队列的去重机制也允许正在处理的 key 再次进入队列。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/100 |
| Public API | 7/3000 |
| Public API | 0/100 |
| Public API | 4/3000 |

表中统计重复写入的触发次数，包含未触发的复跑批次。

复现脚本为 [test_bugMC-14_status.sh](../../repro/test_bugMC-14_status.sh)。使用 Go 1.27.4 和 `go test -race`，通过外部临时 Go 模块引用只读源码。未修改被测源码。

执行目录为：

```bash
cd <specular-output>/confirmation/shared-worktree
```

最终复验命令：

```bash
set -o pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-14_status.sh public-get </dev/null 2>&1 | tee ../MC-14/public-get-final.log
```

关键原始输出：

```text
trial=1366 mode=public-get
watch MODIFIED rv=4 replicas=1 ready=0
scale GET rv=4 replicas=1 ready=0
watch MODIFIED rv=5 replicas=1 ready=0 equal_except_resourceVersion=true
caught up: cache rv=5 server rv=5 controller_adds=4
resumed watch after rv=4: MODIFIED rv=5
scale 1->2 using rv=4: err=store: conflict, resourceVersion is stale: got 4, current is 5 stored_spec_replicas=1
mode=public-get trials=3000 duplicate_MODIFIED=4 scale_conflicts=3 accepted_scales=2997
--- PASS: TestStatus (2.47s)
```

`equal_except_resourceVersion=true` 表明两个完整对象除版本外完全相等。重新订阅仍收到版本 5 的事件，扩容请求实际失败。

预期行为是第二次 reconcile 跳过写入，版本保持为 4，扩容成功。

**负对照** 将首次 Pod Add 回调推迟至 ReplicaSet 缓存追平后。

```bash
timeout -k 10s 5m bash ../../repro/test_bugMC-14_status.sh control </dev/null
```

```text
before Pod Add callback: cache rv=4 replicas=1 ready=0; GET rv=4 replicas=1 ready=0
caught up: cache rv=4 server rv=4 controller_adds=3
scale 1->2 using rv=4: err=<nil> stored_spec_replicas=2
mode=control trials=20 duplicate_MODIFIED=0 scale_conflicts=0 accepted_scales=20
```

### Suggested fix

保留第 379 行缓存快速判断。在第 388 行取得最新 ReplicaSet 后，再比较服务端实际状态与本次计算结果。若相同则直接返回，否则继续使用最新版本执行 `UpdateStatus`。

建议在 `TestReconcileIdempotent` 附近增加缓存尚未追平时的回归测试，断言只产生一次状态更新。

本次仅确认缺陷，未实施或验证修复。

**Reproduction test** · status.sh (`repro/test_bugMC-14_status.sh`)

## Bug 11: Watch 使用未来版本游标订阅时，实时流会交付低于或等于游标的事件

**Location**: internal/store/store.go:263-266

### Impact

调用方指定 `sinceResourceVersion=4` 时，`Server.Watch` 和 `ServerListWatch.Watch` 均成功建立订阅，却收到了版本 3 和 4 的事件。按照接口约定，调用方只能收到版本严格大于 4 的事件。

实测两条订阅流均返回 `[3 4 5 7]`，预期为 `[5 7]`。已交付的错误事件无法撤回。

标准 informer 使用同一存储的 LIST 返回版本建立订阅，本次对照实验中运行正常。没有观察到控制器缓存损坏或调度异常。

### Trigger scenario

使用全新的单进程内存存储，无需并发竞争、故障或特殊配置。

1. 通过 `Server.Create` 创建 Pending 状态的 Pod，获得版本 2。
2. 调用 `Server.Watch("pods", 4)`，订阅成功。
3. 使用原版本 2，通过 `Server.Update` 修改该 Pod 的标签，产生版本 3。
4. 调用方从订阅通道读取到版本 3 的 `MODIFIED` 事件，违反订阅下界。
5. 继续创建 Pod，产生版本 4 和 5。调用方同时收到了应排除的版本 4 和合法的版本 5。

### Root cause

`internal/store/store.go:343-344` 明确规定订阅从给定版本之后开始。

```go
// Watch subscribes to changes on keys under prefix, starting AFTER the
// given resourceVersion.
```

历史回放在 `internal/store/store.go:372` 同时检查版本和前缀。

```go
ev.ResourceVersion > sinceResourceVersion && strings.HasPrefix(ev.Key, prefix)
```

但 `internal/store/store.go:82-89,363-378` 定义和注册的 watcher 没有保存初始版本下界。

后续写入进入 `commit`，在 `internal/store/store.go:263-266` 仅检查 watcher 是否关闭以及键前缀是否匹配。

```go
if w.closed || !strings.HasPrefix(key, w.prefix) {
    continue
}
```

因此，符合前缀的版本 3 和 4 均进入 `pending`，最终由 `internal/store/store.go:432` 的 `pump` 发送。

`internal/apiserver/apiserver.go:222-227` 和 `internal/informer/listwatch.go:27-38` 均未补充版本过滤，错误事件直接到达调用方。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 40/40 |
| Public API | 40/40 |

两行分别对应首次运行和独立复核，合计 **80/80**。每轮分别以 `Update`、`UpdateStatus`、`Create`、`Delete` 作为首次实时写入，每种操作均触发 10/10 次。两个调用入口观察同一次写入，不重复计数。

- 测试脚本：[test_bugMC-15_future_watch.sh](../../repro/test_bugMC-15_future_watch.sh)
- 源码版本：`6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- 运行环境：Go 1.27.4，linux/amd64
- 执行方式：临时 Go 模块引用只读源码，运行 `go run -race -mod=readonly .`
- 源码修改：无
- 复核退出码：`0`

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
set -o pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-15_future_watch.sh </dev/null 2>&1 | tee ../MC-15/reproduction-confirm.log
```

关键原始输出：

```text
go version go1.27.4 linux/amd64
seed=2 resource=pods since=4 watchError=<nil> operation=Update
Server.Watch since=4 received=MODIFIED key=/pods/default/web rv=3 objectRV=3 allowed=false
Server.Watch since=4 received=ADDED key=/pods/default/boundary rv=4 objectRV=4 allowed=false
Server.Watch since=4 received=ADDED key=/pods/default/after rv=5 objectRV=5 allowed=true
Server.Watch since=4 received=ADDED key=/pods/default/last rv=7 objectRV=7 allowed=true
live since=4 Server.Watch=[3 4 5 7] ServerListWatch.Watch=[3 4 5 7] expected=[5 7]
controls LIST(2)+WATCH=[3 4 5 7] replaySince4At5=[5 7] informerWithSeed=[2 3 4 5 7] lastRV=7
operation=Update belowCursor=10/10 controlsPassed=10/10
```

其余三类写入的原始统计：

```text
operation=UpdateStatus belowCursor=10/10 controlsPassed=10/10
operation=Create belowCursor=10/10 controlsPassed=10/10
operation=Delete belowCursor=10/10 controlsPassed=10/10
```

**对照实验**

| 订阅条件 | 实际结果 | 判断 |
|---|---|---|
| 当前版本 2，指定游标 4 | `[3 4 5 7]` | 违反版本下界 |
| 当前版本 5，指定游标 4 | `[5 7]` | 回放及后续实时交付正确 |
| LIST 返回 2，以游标 2 订阅 | `[3 4 5 7]` | 正常 |
| 标准 informer，包含初始回调 | `[2 3 4 5 7]` | 正常，最终版本 7 |

版本 6 对应 Node 写入，所有 Pod 订阅均正确排除了该事件，说明前缀过滤正常。

### Suggested fix

在 watcher 注册时保存不可变的 `sinceResourceVersion`，实时分发入队前增加版本检查，跳过 `rv <= w.sinceResourceVersion` 的事件。

建议回放和实时分发共用相同的版本及前缀匹配规则，并补充未来游标、等于游标、首次合法版本和跨资源写入的回归测试。

本次仅完成缺陷确认，未修改源码，尚未验证建议修复。

**Reproduction test** · future_watch.sh (`repro/test_bugMC-15_future_watch.sh`)

## Bug 12: Store 关闭后未取消的 informer 持续重列，控制器反复处理未变化的 ReplicaSet

**Location**: `internal/informer/informer.go:210–253`、`internal/store/store.go:357–361`、`internal/informer/listwatch.go:30–36`

### Impact

Store 关闭后，只要 informer 的上下文仍然有效，控制器就会持续处理没有变化的对象。

三轮实测中，约 15 毫秒内分别额外完成 **191、109、229 次 ReplicaSet 协调**。存储版本始终为 2，错误和失败重试次数均为 0。正常关闭顺序的对照组仅完成初始协调。

队列去重能够合并部分请求，但无法消除重复工作。未观察到对象数据损坏。

### Trigger scenario

1. 通过 `Server.Create` 创建目标副本数为零、状态已经收敛的 ReplicaSet。
2. 启动真实的 ReplicaSet、Pod informer 和单 worker 控制器，等待缓存同步及首次协调完成。
3. 保持上下文有效，调用 `Store.Close()`。
4. 已有 WATCH 关闭，informer 重新 LIST。后续 WATCH 均立即闭流，重复触发 `OnAdd` 和控制器协调。
5. 显式取消上下文后，各组件正常退出。

另行验证了首次 LIST 后、WATCH 注册前关闭 Store 的顺序，以及未注册资源 `deployments` 的适配器路径。

### Root cause

- `internal/store/store.go:451–462` 的 `Close()` 永久设置关闭标记，同时保留对象供最终读取。
- `internal/store/store.go:229–246` 的 `ListWithRevision()` 仍返回完整快照。
- `internal/store/store.go:357–361` 对关闭后的 WATCH 返回已经关闭的通道。
- `internal/informer/informer.go:224–238` 每轮重新替换缓存并分发已有对象的 `OnAdd`。
- `internal/informer/informer.go:249–253` 收到闭流后直接返回，外层 `Run()` 在 `210–216` 行立即开始下一轮。
- `internal/informer/listwatch.go:30–36` 将未知资源错误转换为相同的闭流信号。

该循环没有区分暂时断开和永久关闭，也没有重试等待。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

[可执行复现脚本](../../repro/test_bugMC-16_closed_relist.sh) 使用 Go 1.27.4，在独立临时模块中引用原始源码，启用 `-race`，未修改共享工作树。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
set -eo pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-16_closed_relist.sh < /dev/null 2>&1 | tee ../MC-16/repro.log
```

**真实控制器输出**

```text
trial=1 closeFirst=true elapsed=15.060271ms rv=2->2 synced=true ctx=<nil> adds=[1 89 188 270] completed=[1 62 130 192] errors=0 retries=0
trial=2 closeFirst=true elapsed=15.028488ms rv=2->2 synced=true ctx=<nil> adds=[1 32 67 158] completed=[1 21 45 110] errors=0 retries=0
trial=3 closeFirst=true elapsed=15.029253ms rv=2->2 synced=true ctx=<nil> adds=[1 106 223 316] completed=[1 76 160 230] errors=0 retries=0
```

`completed` 是实际成功完成的协调次数。三个连续采样区间均持续增长。

**空快照与未知资源路径**

```text
trial=1 resource=pods closeBeforeWatch=true rv=1 synced=true list=32 watch=32 stop=32 elapsed=184.556µs exit=context canceled
trial=1 resource=deployments closeBeforeWatch=false rv=1 synced=true list=32 watch=32 stop=32 elapsed=423.742µs exit=context canceled
```

两条路径均在完成 32 轮真实调用后由测试取消上下文。

**正常关闭顺序对照组**

```text
trial=1 closeFirst=false elapsed=15.493084ms rv=2->2 synced=true ctx=<nil> adds=[1 1 1 1] completed=[1 1 1 1] errors=0 retries=0
trial=1 closeFirst=false joined=true
trial=1 closeFirst=true joined=true
```

```text
--- PASS: TestClosedRelist (0.10s)
PASS
```

预期行为是永久关闭后停止重列，或者采用可取消、有界的重试等待。测试通过表示成功捕获异常行为。

### Suggested fix

1. 让 `ListWatch` 能够明确传递永久关闭和未知资源错误，遇到终止性错误时退出反射循环。
2. 对连续立即闭流增加支持 `ctx.Done()` 的指数退避，正常恢复后重置。
3. 保留暂时断流后的重新同步能力，并增加永久关闭、未知资源和取消退出的回归测试。

本次仅确认问题，未实施或验证修复。

**Reproduction test** · closed_relist.sh (`repro/test_bugMC-16_closed_relist.sh`)

## Bug 13: 普通 Update 使用零版本并与同名重建交错时，新 Pod 继承旧 UID 和创建时间，导致 GPU 分配顺序错误

**Location**: `internal/apiserver/apiserver.go:126–138`，`internal/store/store.go:167–175`

### Impact

重建后的 Pod 会丢失新创建时分配的 UID 和创建时间。错误字段进入实际存储，后续 `Get`、`List` 和 `Delete` 均返回旧值。

实际调度器使用创建时间决定调度顺序。在两个 Pod 竞争一个模拟 GPU 的实验中，较晚创建的 Pod 获得了 GPU，原本应当优先调度的 Pod 继续等待。第二轮调度及后续状态更新均未纠正这一结果。

### Trigger scenario

1. 创建 Pod `z-recreated`，随后创建另一个等待调度的 Pod `a-waiting`。
2. 客户端调用 `Server.Update("pods", pod, 0)` 更新标签，服务端读取原 Pod。
3. 另一个客户端删除原 Pod，并在相同命名空间以相同名称创建新 Pod。
4. 第一个请求完成写入，新 Pod 的 UID 和创建时间变为原 Pod 的值。
5. 调用 `Scheduler.ScheduleOnce`，两个 Pod 竞争唯一可用的 GPU。

触发条件是普通更新显式使用零版本。内置调度器自身使用非零版本，本实验中它是错误数据的消费者。

### Root cause

`Server.Update` 的读取与提交分别加锁。

- `internal/apiserver/apiserver.go:126` 读取当前对象。
- `internal/apiserver/apiserver.go:132–133` 从读取结果复制 UID 和创建时间。
- `internal/apiserver/apiserver.go:138` 将调用者指定的版本原样传给存储。
- `internal/store/store.go:167–175` 在预期版本为零时跳过版本比较，整体替换当前对象。

删除和同名重建可以发生在上述读取与提交之间。此时存储中的对象已经更换，待提交对象仍携带先前读取的字段。`internal/store/store.go:465–467` 只重新填写 `ResourceVersion`，因此不会纠正这些字段。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 16/20000 |
| Public API | 13/20000 |
| Public API | 10/20000 |
| Public API | 11/20000 |

前两行是原有 `GOMAXPROCS=88` 的普通更新和 GPU 调度实验，后两行是本次 `GOMAXPROCS=2` 的对应补测。合计 **50/80000** 次观察到错误身份，其中 **24 次**进一步验证了错误 GPU 分配。

测试文件为 [test_bugMC-22_identity.sh](../../repro/test_bugMC-22_identity.sh)。使用外部 Go 模块引用原始源码，未修改共享工作树，未注入状态，未添加延迟或时序钩子。

本次实际执行命令：

```bash
set -o pipefail
export LC_ALL=C
cd <specular-output>/confirmation/shared-worktree
GOMAXPROCS=2 timeout -k 10s 5m ../../repro/test_bugMC-22_identity.sh </dev/null 2>&1 | tee ../MC-22/repro-p2.log
```

退出码为 `0`。以下是关键原始输出：

```text
sample gpu=1 expected=0 request_uid="" request_time_zero=true
Create z-recreated rv=2 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label=""
Create a-waiting rv=3 uid=0c92341438ee76ce47bc9ac23e1453d8 created=2026-12-21T15:34:17.746146127Z label=""
Delete z-recreated rv=4 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label=""
Create z-recreated rv=5 uid=ffb223de3d39e585e833ee9319deb671 created=2026-12-21T15:34:17.746216731Z label=""
Update z-recreated rv=6 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label="train"
Get z-recreated rv=6 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label="train"
List z-recreated rv=6 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label="train"
ScheduleOnce pass=1 bound=1 z-recreated="node"[0] a-waiting=""[]
ScheduleOnce pass=2 bound=0 z-recreated="node"[0] a-waiting=""[]
UpdateStatus z-recreated rv=9 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label="train"
FinalDelete z-recreated rv=10 uid=423ac1ef2855a24fc1f2b5f451a750c0 created=2026-12-21T15:34:17.746141259Z label="train"
```

重建时 `rv=5` 的 UID 为 `ffb223de...`，随后的 `rv=6` 恢复成已删除对象的 `423ac1ef...`。请求本身没有提供 UID 或创建时间。

**对照实验**中，串行执行相同操作保留了新对象的身份，GPU 正确分配给 `a-waiting`。旧的非零版本也按预期收到冲突错误。

```text
control missing=store: object not found stale=store: conflict, resourceVersion is stale: got 2, current is 5 serial_zero_kept_new_identity=true
ScheduleOnce pass=1 bound=1 z-recreated=""[] a-waiting="node"[0]
ScheduleOnce pass=2 bound=0 z-recreated=""[] a-waiting="node"[0]
```

### Suggested fix

普通 `Server.Update` 应确保用于恢复服务端字段的读取结果与最终提交针对同一个存储版本。

建议在调用者传零版本时，使用内部读取获得的 `ResourceVersion` 做条件提交。若发生并发修改，返回 `ErrConflict`，由调用者重新读取并决定是否重试。若需要保留无条件更新语义，则应在同一存储写锁内依据当前对象恢复受保护字段。

建议补充删除、同名重建与普通更新交错的回归测试，同时覆盖非零版本冲突和串行零版本更新。

本次仅确认问题，未实施或验证修复。

**Reproduction test** · identity.sh (`repro/test_bugMC-22_identity.sh`)

## Bug 14: Pod 事件在 LIST 与 Watch 之间被淘汰后，ReplicaSet 持续误报副本数并可能多建或漏建 Pod

**Prior report** · Partly reported

**Location**: `internal/store/store.go:319,371–378`、`internal/informer/informer.go:224–255`

### Impact

ReplicaSet 控制器可以在正常完成调谐后持续报告错误的副本状态。

在期望副本数为 1 的实际测试中，观察到以下结果。

| 被淘汰的 Pod 事件 | 实际后果 |
|---|---|
| Create | 控制器额外创建一个 Pod，实际有 2 个，状态报告 1 个 |
| Update | Pod 已移除归属标签，控制器仍将其计入副本，实际归属数为 0 |
| UpdateStatus | Pod 已经 Running，控制器仍报告 0 个就绪副本 |
| Delete | Pod 已删除，控制器未补建，实际为 0 个，状态报告 1 个 |

受影响的 Watch 仍能接收其他 Pod 的新事件。连续三次额外调谐均未纠正偏差。

**只要受影响的对象没有进一步变化且 Watch 持续开放，错误就可以无限期存在。** 显式取消 Watch、重新 LIST 并再次调谐后，四种情况均恢复正常。

### Trigger scenario

使用单进程内存 Store、默认历史容量 4096 和正常的 apiserver 写入接口。

1. Pod informer 完成一次空 LIST，得到非零资源版本 `1`。
2. 在首次 Watch 注册前，另一个 goroutine 通过 apiserver 创建归属于 `web` 的 Pod，资源版本推进至 `2`。
3. 通过 apiserver 创建一个 ReplicaSet，再执行 4095 次合法的条件更新，共产生 4096 条其他资源事件。
4. 全局历史环覆盖版本 `2` 的 Pod 创建事件。
5. informer 使用原游标 `1` 注册 Watch。Store 接受注册，却无法回放已经丢失的 Pod 事件。
6. informer 保持已同步状态。创建另一个无归属的 Pod，确认原 Watch 仍在正常接收实时事件。
7. 启动真实 ReplicaSet 控制器。控制器根据缺失该 Pod 的缓存执行调谐，额外创建一个副本。

修改 Pod 归属标签、更新 Pod 状态或删除 Pod，也可以通过相同的历史覆盖过程触发。

### Root cause

`internal/store/store.go:95–109,254–273,299–321` 使用全局事件环保存所有资源的写入。事件进入历史环后，才根据各 Watch 的前缀进行分发。因此，ReplicaSet 写入也可以淘汰 Pod 事件。

`internal/store/store.go:371–378` 在注册 Watch 时只遍历仍然留存的事件。

```go
s.forEachEvent(func(ev WatchEvent) {
    if ev.ResourceVersion > sinceResourceVersion && strings.HasPrefix(ev.Key, prefix) {
        w.pending = append(w.pending, ev)
    }
})
id := s.nextID
s.nextID++
s.watchers[id] = w
```

这里缺少对非零游标与最早留存版本之间历史缺口的检查。即使所需事件已被覆盖，Watch 仍会注册成功。

`internal/informer/informer.go:224–255` 在 LIST 完成后设置 `hasSynced=true`，随后通过 Watch 接收增量事件。只有收到通道关闭信号，才会返回外层循环重新 LIST。

`internal/informer/informer.go:266–286` 仅更新当前收到事件对应的缓存键。其他 Pod 的事件可以推进 `lastRV`，却无法修复遗漏对象的状态。

现有两项保护均未阻止该后果。

- `internal/store/store.go:267–273` 的慢消费者保护针对已注册 Watch 的事件积压。本次丢失发生在注册之前。
- `internal/controller/replicaset.go:318–357` 的 expectations 保护跟踪控制器自身发出的创建和删除操作，无法识别此前已经遗漏的外部变更。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/5 |
| Controlled timing | 4/4 |

复现脚本为 [test_bugMC-24_watch_suffix.sh](../../repro/test_bugMC-24_watch_suffix.sh)。

- 源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`。
- 使用 Go 1.27.4、`-race` 和独立的外部 Go module。
- Level 1 通过 `testing/synctest` 和首次 Watch 调用前的等待控制执行顺序。
- 使用真实 Store、apiserver、ServerListWatch、Informer 和单 worker ReplicaSetController。
- 保留默认历史容量，未修改源码、注入状态或伪造事件。实验未启动 scheduler 和 kubelet。

实际执行命令如下。

```bash
export LC_ALL=C
cd <specular-output>/confirmation/MC-24
set -o pipefail
timeout -k 10s 3m ../../repro/test_bugMC-24_watch_suffix.sh ../shared-worktree '^TestControlled$' < /dev/null 2>&1 | tee controlled.log | tail -n 80
```

以下为实际输出。`api`、`cache` 和 `status` 中的两个数字分别表示归属副本数和就绪副本数。

```text
Create writes=4095 LIST=1 change=2 synced=true lists=1 idleRV=2 api=1/0 cache=1/0
Create markerRV=4098 extraReconciles=3 desired=1 api=1/0 cache=1/0 status=1/0 created=0 lists=1
Create writes=4096 LIST=1 change=2 synced=true lists=1 idleRV=1 api=1/0 cache=0/0
Create markerRV=4099 extraReconciles=3 desired=1 api=2/0 cache=1/0 status=1/0 created=1 lists=1
Create explicitStop+reconcile lists=2 api=1/0 status=1/0
Update markerRV=4100 extraReconciles=3 desired=1 api=0/0 cache=1/0 status=1/0 created=0 lists=1
UpdateStatus markerRV=4100 extraReconciles=3 desired=1 api=1/1 cache=1/0 status=1/0 created=0 lists=1
Delete markerRV=4100 extraReconciles=3 desired=1 api=0/0 cache=1/0 status=1/0 created=0 lists=1
Delete explicitStop+reconcile lists=2 api=1/0 status=1/0
```

**决定性证据**是 `writes=4096` 时已经出现 `synced=true`、`api=1/0`、`cache=0/0`。后续 `markerRV=4099` 证明实时事件仍在送达，但三次额外调谐后，实际副本数已经变为 2，控制器仍报告 1。

正确行为应当是完整回放所需事件，或者立即关闭无法续传的 Watch，使 informer 重新获取快照。

**边界对照**使用 4095 次其他资源写入。四种操作均正确回放，控制器最终状态均与 API 一致。这组对照未计入上表的复现次数。

**恢复对照**在记录错误结果后显式取消 Watch。四种操作均发生第二次 LIST，随后调谐恢复一致。

### Suggested fix

在 `Store.Watch` 持有 `s.mu`、创建并注册 watcher 之前，检查非零续传游标是否仍具备完整的回放条件。

当历史非空且满足以下条件时，应拒绝增量续传。

```go
sinceResourceVersion != 0 &&
sinceResourceVersion < oldestRetainedRV-1
```

可以复用现有 Store 已关闭分支的返回方式，返回已关闭的通道和空操作的 `stop` 函数，由 informer 现有逻辑重新 LIST。

同时保留以下行为。

- `sinceResourceVersion == 0` 继续表示回放全部留存事件。
- `sinceResourceVersion == oldestRetainedRV-1` 仍可完整续传。
- 已注册 watcher 的输出通道继续由 `pump` 唯一关闭。

建议将 4095/4096 两侧的边界对照和四种 Pod 操作加入回归测试，并将过期游标用例改为断言自动重列及最终状态一致。

本次仅确认缺陷，未实施或验证修复。

**Reproduction test** · watch_suffix.sh (`repro/test_bugMC-24_watch_suffix.sh`)

## Bug 15: ReplicaSet 多 worker 在成功后补记旧失败，导致后续 Pod 补建和扩容额外延迟

**Location**: `internal/controller/replicaset.go:255,266,271`，`internal/workqueue/ratelimiter.go:219,224`

### Impact

两个 worker 处理同一个 ReplicaSet 时，较早的失败可能在较新的成功之后重新增加退避计数。

实测后续连续两次 Pod 创建失败时，第二次退避从预期的 **10 ms 增加到 20 ms**。删除唯一副本后，真实 Pod Watch 收到补建事件的时间从约 15 ms 延长至约 25 ms。

控制器最终能够收敛，但副本不足的时间已经延长。

### Trigger scenario

1. 启动两个 worker，创建目标副本数为 1 的 `default/web`，提前用无归属标签的 Pod 占用 `web-0`。
2. Worker A 创建 `web-0` 失败。处理期间更新 ReplicaSet，使同键再次入队。
3. A 执行 `Done`，暂缓失败记账。Worker B 成功创建 `web-1`，完成状态更新和 `Forget`。
4. A 恢复执行，调用 `AddRateLimited`，将已清零的失败计数重新增加到 1。
5. 在首次延迟重试到期前，占用 `web-2` 和 `web-3`，随后删除 `web-1` 或将目标副本数提高到 2。
6. 两次新的创建失败后，控制器错误地按第三次连续失败计算退避，延迟创建 `web-4`。

### Root cause

`internal/controller/replicaset.go:253–271` 在执行重试记账前释放了同键处理权。

- `queue.go:143–151` 的 `Done` 删除 processing 标记，并立即重新入队 dirty 键。
- `replicaset.go:264–266` 在日志和取消检查之后才调用 `AddRateLimited`。
- `replicaset.go:270–271` 允许后续成功先执行 `Forget`。
- `ratelimiter.go:57–82` 使用互斥锁分别保护 `When` 和 `Forget`，但没有维护调谐完成顺序。

因此，即使同键的两次 `reconcile` 没有并行执行，记账仍然可以发生逆序。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | Yes |
| Controlled timing | 10/10 |
| Public API | 0/20 |
| Controlled timing | 10/10 |
| Controlled timing | 3/3 |
| Public API | 0/20 |
| Controlled timing | 10/10 |
| Controlled timing | 3/3 |

测试文件为 [test_bugMC-26_retry.sh](../../../../repro/test_bugMC-26_retry.sh)。

使用 Go 1.27.4，在外部临时模块中引用原始源码。通过传入的 `context.Context` 控制已有 `Err()` 调用的等待时机，返回值始终来自真实父上下文。没有修改控制器源码、队列状态或 API 返回结果。

最终执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
set -eo pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-26_retry.sh -race < /dev/null 2>&1 | tee ../MC-26/final.log
```

**关键原始输出**

```text
scale/late status=1 successes=3 errors=1 requeues=0 skipped=0
scale/late before new demand: successes=3 requeues=1
scale/late t=15ms API owned=1 desired=2
scale/late t=25ms API owned=2 desired=2 web-3 to web-4=20ms
delete/control t=15ms API owned=1 desired=1
delete/control t=25ms API owned=1 desired=1 web-3 to web-4=10ms
delete/late t=15ms API owned=0 desired=1
delete/late t=25ms API owned=1 desired=1 web-3 to web-4=20ms
delete/late after recovery: first retry=5ms owned=1
Controlled timing: delayed-creation=10/10 controls-on-time=10/10
```

主机时钟下的真实 Watch 进一步确认了延迟。

```text
wall late=false watch=Added/web-4 since-delete=15.252332ms web-3-to-web-4=10.408078ms
wall late=true watch=Added/web-4 since-delete=25.599604ms web-3-to-web-4=20.366762ms
wall late=false watch=Added/web-4 since-delete=15.299192ms web-3-to-web-4=10.316214ms
wall late=true watch=Added/web-4 since-delete=25.736814ms web-3-to-web-4=20.428417ms
wall late=false watch=Added/web-4 since-delete=15.356137ms web-3-to-web-4=10.219117ms
wall late=true watch=Added/web-4 since-delete=25.687816ms web-3-to-web-4=20.365626ms
Controlled timing (wall): delayed-creation=3/3 controls-under-20ms=3/3
--- PASS: TestNativeWatch (0.13s)
PASS
```

对照组使用相同的对象、操作和配置，只调整首次失败记账与第二次成功的执行顺序。10 次确定性对照均在预期时间完成。

### Suggested fix

将 `c.queue.Done(key)` 移到成功路径的 `Forget` 和失败路径的 `AddRateLimited` 之后，使同键处理权覆盖本轮重试记账。

保留现有取消检查和关闭语义，并增加双 worker 回归测试，验证成功后的失败从基础退避重新开始。

本次仅确认缺陷，未修改源码或验证修复补丁。

**Reproduction test** · retry.sh (`repro/test_bugMC-26_retry.sh`)

## Bug 16: 三人 PodGroup 的 MinAvailable 为 2 时，第三个 Pod 在 GPU 充足的情况下仍无限等待

**Location**: `internal/scheduler/scheduler.go:201,246,249`

### Impact

三个同组 Pod 各请求一张 GPU，节点有三张满足要求的 GPU。调度器成功绑定前两个成员后，第三个成员持续处于 `Pending`，剩余一张 GPU 空闲。

**三次独立试验全部复现。** 每次额外执行 40 轮调度均未取得进展。只要组成员和门槛保持不变，调度器就无法自行恢复。

### Trigger scenario

1. 创建一个 Ready 节点，配置三张 GPU，显存分别为 16、8、8 MiB。
2. 创建三个同组 Pod，各请求一张 GPU、8 MiB 显存，设置 `MinAvailable=2`。
3. 启动真实 informer 和 `Scheduler.Run`。
4. 前两个 Pod 成功绑定，第三个 Pod 单独留在待调度列表。
5. 持续执行调度，第三个 Pod 始终无法获得剩余 GPU。

整个过程无需并发冲突、取消操作或写入失败。

### Root cause

`internal/scheduler/scheduler.go:201-209` 对已经绑定的 Pod 扣减 GPU 库存后直接跳过。后续分组仅包含未绑定成员。

`internal/scheduler/scheduler.go:246-249` 每轮执行以下判断。

```go
if len(u.pods) < u.minAvailable {
    continue
}
planned, ok := s.planUnitAtomic(cluster, u.pods[:u.minAvailable])
```

| 调度轮次 | 未绑定成员 | 门槛 | 新增绑定 |
|---|---:|---:|---:|
| 首轮 | 3 | 2 | 2 |
| 第二轮 | 1 | 2 | 0 |
| 后续各轮 | 1 | 2 | 0 |

调度器没有将已绑定的活跃成员计入组准入条件。第三个成员因此永远无法进入设备选择和绑定阶段。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

[可执行复现脚本](../../repro/test_bugMC-27_gang_progress.sh) · [完整运行日志](repro.log)

验证版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，使用 Go 1.27.4 和 `-race`。通过外部临时 Go 模块引用只读源码，没有修改目标代码。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
set -o pipefail
timeout -k 10s 5m bash ../../repro/test_bugMC-27_gang_progress.sh < /dev/null 2>&1 | tee ../MC-27/repro.log
```

关键原始输出如下。

```text
worker min=2 p4=[1] p5=[2] p6=[] allocated=2 free=1
retry=1 elapsed_ms=26 bound=0 err=nil ready=true free=1 p6=Pending node="" gpu=[] rv=5
retry=40 elapsed_ms=1000 bound=0 err=nil ready=true free=1 p6=Pending node="" gpu=[] rv=5
worker probe=[3] p6=[] free=0
probe deleted: bound=0 free=1 p6.node="" gpu=[]
```

预期第三个 Pod 最终获得 GPU。实际经过 40 轮重试，其资源版本仍为 5，节点和设备均未分配。额外提交的同资源需求、无分组 Pod 成功获得第三张卡，证明设备可用且调度工作线程仍在运行。

**对照试验**仅将 `MinAvailable` 改为 3，三个成员全部成功绑定。

```text
worker min=3 p4=[1] p5=[2] p6=[3] allocated=3 free=0
```

### Suggested fix

在构建调度单元时统计同组已绑定的非终态成员。首次准入保留最小资源预留要求，达到门槛后允许剩余成员使用可用资源继续调度。

若严格遵循上游设计中的整组原子预留要求，应对当前已到齐的全部成员一起规划，并补充三人组门槛为二的回归测试。

本次仅确认缺陷，修复建议尚未实施或验证。

**Reproduction test** · gang_progress.sh (`repro/test_bugMC-27_gang_progress.sh`)

## Bug 17: 非默认命名空间的 Pod 在同域 GPU 空闲时仍无法自动绑定

**Location**: `internal/scheduler/scheduler.go:103-115,136,173-177`，`internal/apiserver/apiserver.go:209-217`

### Impact

独立运行自动调度器时，非默认命名空间中满足调度条件的 Pod 会持续处于 `Pending`，即使同域节点已就绪且 GPU 空闲。

实际复现 **6/6 次**。同一调度器同时成功绑定了 30 个 `default` 命名空间的对照 Pod。显式调用 `ScheduleOnce(ctx, "tenant")` 后，原 Pod 均立即获得节点和 GPU。

### Trigger scenario

1. 启动 API Server、Pod 和 Node informer，以及独立的 `Scheduler.Run`。
2. 在 `tenant` 创建一个 Ready、可调度的节点，提供一张 16 MiB GPU。
3. 在相同命名空间创建一个未绑定的 Pending Pod，请求一张 GPU，最低显存要求为 8 MiB。
4. 等待自动调度。初始 LIST 和运行期间 WATCH 两条路径均能触发该现象。

### Root cause

`internal/scheduler/scheduler.go:103-115` 将 Pod 和 Node 的新增、更新、删除事件统一转换为固定队列键 `reschedule`，丢失来源命名空间。

worker 在第 136 行固定执行：

```go
_, err := s.ScheduleOnce(ctx, "default")
```

`ScheduleOnce` 在第 173、177 行分别查询该命名空间的节点和 Pod。`internal/apiserver/apiserver.go:209-217` 使用包含命名空间的路径前缀过滤对象，因此查询结果不包含 `tenant` 的资源。

空计划返回 `(0, nil)`。worker 仅对错误重新入队，后续重复触发仍然查询 `default`，无法自行恢复。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |
| Public API | 3/3 |

两行分别对应初始 LIST 和实时 WATCH 两组实验。

[复现脚本](../../repro/test_bugMC-28_namespace.sh) 使用外部 Go 模块加载只读源码，开启 `-race`，没有修改被测代码。

**实际执行命令**

```bash
cd <specular-output>/confirmation/shared-worktree
set -euo pipefail
timeout -k 10s 5m ../../repro/test_bugMC-28_namespace.sh < /dev/null 2>&1 | tee ../MC-28/reproduction.log | tail -n 105
```

**关键原始输出**

```text
START path=list callbacks=tenant/gpu,tenant/job worker=Queue.Get/Cond.Wait default(nodes,pods)=(0,0) tenant(nodes,pods)=(1,1)
QUIET path=list elapsed_ms=1000 rv=3 workerWaiting=true
EVENTS nodes tenant/spare add,update,delete delivered worker=waiting jobRV=3
EVENTS pods tenant/done add,update,delete delivered worker=waiting jobRV=3
LIVE default/probe-5 node=gpu assigned=[0] tenant/job node="" rv=3
STALLED path=list elapsed_ms=4328 samples=233 defaultBound=5/5 tenant/job phase=Pending node="" assigned=[] rv=3 free=1 allocated=0
EXPLICIT namespace=tenant bound=1 node="gpu" assigned=[0] free=0 allocated=1 invariant=OK
```

```text
STALLED path=watch elapsed_ms=4336 samples=234 defaultBound=5/5 tenant/job phase=Pending node="" assigned=[] rv=3 free=1 allocated=0
EXPLICIT namespace=tenant bound=1 node="gpu" assigned=[0] free=0 allocated=1 invariant=OK
```

每次持续观察 4.328–4.336 秒，超过调度器 25 ms 错误重试间隔的 170 倍。目标节点和 Pod 的资源版本始终分别为 2、3，期间调度线程持续处理其他请求。

预期自动调度应产生与显式调度相同的绑定结果。实际只有显式指定 `tenant` 后才完成绑定。

### Suggested fix

将调度队列的去重键改为事件对应的命名空间，worker 使用出队的命名空间调用 `ScheduleOnce`。

保留同域事件合并和既有错误重试机制，补充多命名空间初始 LIST、WATCH、节点变更及删除事件的回归测试。

本次仅确认缺陷，未实施或验证修复。

**Reproduction test** · namespace.sh (`repro/test_bugMC-28_namespace.sh`)

## Bug 18: 在 informer 首次分发后注册控制器，已有 ReplicaSet 在无新事件时一直缺少目标副本

**Location**: `internal/informer/informer.go:291-298`

### Impact

已有 ReplicaSet 期望运行一个 Pod，控制器启动后却始终没有创建 Pod。API 和 informer 缓存中的期望副本数均为 1，实际副本数和状态副本数持续为 0。

实际测试还确认，同一机制会导致以下问题。

- 缩容至零副本时，已有 Pod 无法被删除。
- Scheduler 启动后，已有的可调度 Pod 无法获得节点和 GPU 分配。
- Kubelet 启动后，已绑定至本节点的 Pod 持续处于 `Pending`。

在监听正常且没有相关新事件的条件下，系统不会自行恢复。更新相关对象或主动断开监听触发重新 LIST 后可以恢复。

### Trigger scenario

1. 通过 `apiserver.Server.Create` 创建 `default/web`，设置 `spec.replicas=1`，初始没有 Pod。
2. 启动 ReplicaSet 和 Pod 的 informer，完成初始 LIST、缓存填充和已有对象的 Add 分发。
3. 在两个真实 WATCH 均已建立后，调用 `NewReplicaSetController` 注册事件处理器，并通过 `Run(ctx, 1)` 启动工作线程。
4. 保持存储、监听和控制器正常运行，不再写入相关对象。

预期控制器根据缓存中的期望状态创建一个 Pod。实际工作线程持续等待空队列。

该顺序可通过组件公开接口实现。`cmd/demo/main.go:81-83,104-107` 采用预先注册的启动顺序，因此默认演示程序避开了这一触发条件。

### Root cause

`internal/informer/informer.go:224-242` 在首次 LIST 后更新缓存，随后逐个调用 `dispatchAdd` 分发已有对象。

`internal/informer/informer.go:291-295` 的注册逻辑只有追加操作。

```go
func (in *Informer) AddHandler(h ResourceEventHandler) {
	in.hmu.Lock()
	defer in.hmu.Unlock()
	in.handlers = append(in.handlers, h)
}
```

`dispatchAdd` 在第 298 行取得处理器快照。第 317–322 行复制出的快照不会包含随后注册的处理器，注册过程也没有为新处理器补发缓存对象。

后续各组件均依赖事件触发首次工作。

| 组件 | 注册位置 | 等待首次任务的位置 |
|---|---|---|
| ReplicaSetController | `internal/controller/replicaset.go:168,196` | `internal/controller/replicaset.go:248` |
| Scheduler | `internal/scheduler/scheduler.go:105,112` | `internal/scheduler/scheduler.go:132` |
| Kubelet | `internal/kubelet/kubelet.go:88` | `internal/kubelet/kubelet.go:110` |

这些组件启动时没有独立扫描存量对象。`internal/workqueue/queue.go:129` 在队列为空时等待条件变量，错误重试又需要先执行一次任务才会启动。

另外，`internal/store/store.go:371-375` 只回放高于 LIST 版本的事件。`internal/informer/informer.go:245-257` 在健康监听期间没有周期性重新 LIST 的机制。因此，缓存已经包含正确对象，也无法保证晚注册的控制器获得首次任务。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

测试文件：[test_bugMC-29_late_registration.sh](../../repro/test_bugMC-29_late_registration.sh)

测试环境为 Go 1.27.4、Linux amd64，源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`。

测试在独立临时 Go 模块中引用只读工作树的原始实现，执行 `go test -race -mod=readonly -count=1 -timeout=2m -v .`。没有修改被测源码。

实际执行命令如下。

```bash
B=<specular-output>
WORK="$B/confirmation/MC-29"
cd "$B/confirmation/shared-worktree"
timeout -k 10s 5m bash ../..//repro/test_bugMC-29_late_registration.sh < /dev/null > "$WORK/repro.log" 2>&1
```

五个晚注册用例包括两次副本创建、一次缩容、一次调度和一次 Kubelet 启动。四个预注册对照用例均正常收敛，未计入复现次数。

**关键原始输出**

```text
WATCH rs-create late=true replicasets rv=2 cache=1
WATCH rs-create late=true pods rv=2 cache=0
QUIET rs-create t=31s rv=2 desired=1 cached=1 status=0 owned=0 adds=0 reconciles=0 errors=0 retries=0 queueWait=1 watchWait=2 pumpWait=2
STALLED rs-create checks=311 relists=0 desired=1 cached=1 status=0 owned=0 adds=0 reconciles=0 errors=0 retries=0
OTHER KEY reconciled, web unchanged desired=1 cached=1 status=0 owned=0 adds=1 reconciles=1 errors=0 retries=0
CONVERGED rs-create RS-label-update desired=1 cached=1 status=1 owned=1 adds=4 reconciles=4 errors=0 retries=0
CONVERGED rs-create pre-registered desired=1 cached=1 status=1 owned=1 adds=3 reconciles=3 errors=0 retries=0
CONVERGED rs-relist explicit-watch-stop-and-relist desired=1 cached=1 status=1 owned=1 adds=3 reconciles=3 errors=0 retries=0
STALLED rs-delete checks=51 relists=0 desired=0 cached=0 status=0 owned=1 adds=0 reconciles=0 errors=0 retries=0
STALLED scheduler checks=51 relists=0 ready=true node="" GPUs=[]
STALLED kubelet checks=51 relists=0 node="n1" phase=Pending started=0
--- PASS: TestLateRegistration (51.16s)
```

主例连续检查 311 次，持续 31 秒。期间目标保持不变，两个 informer 和两个 WATCH 发送线程均处于正常等待状态，控制器没有入队、调谐、错误或重试记录。

随后通过 API 创建另一个 ReplicaSet，同一工作线程成功处理了新对象，原目标仍然缺少 Pod。仅更新原目标的标签后，副本立即收敛。这一对照排除了工作线程未启动或整体停止运行的解释。

测试的 `PASS` 表示停滞条件及恢复对照的断言全部成立。

### Suggested fix

建议在 informer 层为运行期间新注册的处理器提供已有缓存对象的初始 Add 通知。

- 协调注册、缓存快照与事件分发的顺序，避免遗漏并发变更。
- 仅向新增处理器补发已有对象，避免重复通知其他处理器。
- 保持锁外执行用户回调，允许回调再次注册处理器。
- 增加覆盖晚注册、并发更新与删除、重新 LIST 的回归测试。

短期可以沿用演示程序的启动顺序，在运行 informer 之前完成所有处理器注册。该顺序已通过对照测试验证。上述代码修复建议尚未实施或验证。

**Reproduction test** · late_registration.sh (`repro/test_bugMC-29_late_registration.sh`)

## Bug 19: 移除 Pod 的归属标签后，原 ReplicaSet 不补建副本，状态仍显示满额

**Location**: `internal/controller/replicaset.go:183-187`

### Impact

单副本 ReplicaSet 失去唯一 Pod 的归属后，实际归属副本数降为 0，`Status.Replicas` 仍为 1。启用 kubelet 时，`ReadyReplicas` 也错误地保持为 1。

两种配置均持续观察了 30 秒，各采样 601 次。缓存与存储一致，控制器没有重新调谐，真实调用方 `waitConverged` 超时。没有后续相关事件时，该状态可以无限持续。

### Trigger scenario

1. 启动真实 API Server、Pod 和 ReplicaSet informer，以及一个控制器 worker。
2. 创建 `spec.replicas=1` 的 ReplicaSet `web`，等待副本和状态收敛。
3. 通过 `Server.Get` 读取 `web-0`，删除 `k8s-lab.owner` 标签，携带当前 `resourceVersion` 调用 `Server.Update`。
4. 保持 watch 正常连接，不再修改资源。

预期控制器为 `web` 补建一个副本。实际原 Pod 成为孤儿，`web` 长期没有归属副本。

### Root cause

`internal/informer/informer.go:273-275,305` 正确读取旧对象、更新缓存，并将新旧对象交给回调。

`internal/controller/replicaset.go:183-187` 的回调丢弃了旧对象。

```go
UpdateFunc: func(_ string, _, newObj apis.Object) {
    if owner := newObj.GetObjectMeta().Labels[OwnerLabel]; owner != "" {
        enqueue(ownerKeyOf(newObj))
    }
},
```

移除标签后，新 owner 为空，原 ReplicaSet 没有入队。

- `internal/controller/replicaset.go:248` 的 worker 等待队列提供工作。
- `internal/workqueue/queue.go:124-130` 在空队列上阻塞。
- `internal/controller/replicaset.go:326-342,405` 的副本计数与补建逻辑因此没有执行。
- `internal/informer/informer.go:245-256` 在健康 watch 上等待新事件，没有周期性重新 LIST。

失败重试也无法恢复，因为本次更新没有产生调谐错误。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/2 |
| Public API | 2/2 |

首批两次因测试错误地要求延迟重试线程已经启动，提前结束，未完成持续性验证。修正这项观测断言后，两种配置均完整复现。目标源码始终未修改。

**测试文件**：[test_bugMC-30_owner.sh](../../repro/test_bugMC-30_owner.sh)

**执行命令**

```bash
cd <specular-output>/confirmation/shared-worktree
set -o pipefail
LC_ALL=C timeout -k 10s 5m ../../repro/test_bugMC-30_owner.sh < /dev/null 2>&1 | tee ../MC-30/owner-verified.log
```

使用 Go 1.27.4，在外部临时目录编译原始源码和演示程序，启用 `-race`。

**仅启动控制器的实际输出**

```text
before kubelet=false desired=1 owned=[web-0] status=1 ready=0
callback key=default/web-0 owner="web"->"" rv=3->5
delivered apiRV=5 informerRV=5 owner=""
  (warning: web did not converge to 1/0 in time)
t=30s workerInGet=true informers=2 pumps=2 retryLoop=false revision=5 owned=0 status=1
gap duration>=30s samples=601 desired=1 owned=0 cachedOwned=0 status=1 ready=0 addsDelta=0 runsDelta=0 errors=0 retries=0
```

**同时启动 kubelet 的实际输出**

```text
before kubelet=true desired=1 owned=[web-0] status=1 ready=1
callback key=default/web-0 owner="web"->"" rv=6->9
delivered apiRV=9 informerRV=9 owner=""
  (warning: web did not converge to 1/1 in time)
t=30s workerInGet=true informers=2 pumps=2 retryLoop=false revision=9 owned=0 status=1
ReplicaSet/web  desired=1  observed=1  ready=1  rv=8
gap duration>=30s samples=601 desired=1 owned=0 cachedOwned=0 status=1 ready=1 addsDelta=0 runsDelta=0 errors=0 retries=0
```

`owned=0`、`cachedOwned=0`、`status=1` 直接证明副本缺口和状态失真。`addsDelta=0`、`runsDelta=0` 证明更新送达后没有新的入队或调谐。

**恢复与对照实验**

```text
control otherRS probe=[probe-0] webOwned=0 workerAdvanced=true
control RSmetadataUpdate desired=1 owned=[web-1] orphan=web-0
control deleteOwned removed=web-1 owned=[web-2]
--- PASS: TestOwnerRemoval (60.26s)
    --- PASS: TestOwnerRemoval/controller (30.13s)
    --- PASS: TestOwnerRemoval/with-kubelet (30.13s)
PASS
```

同一 worker 能处理其他 ReplicaSet。仅更新原 ReplicaSet 的元数据即可补建 `web-1`，随后正常删除 `web-1` 也能自动补建 `web-2`。测试通过表示缺陷及对照行为均符合复现断言。

### Suggested fix

修改 Pod 的 `UpdateFunc`，归属变化时同时通知旧属主和新属主，并处理旧对象为空的情况。

```go
UpdateFunc: func(_ string, oldObj, newObj apis.Object) {
    newOwner := newObj.GetObjectMeta().Labels[OwnerLabel]
    if oldObj != nil {
        oldOwner := oldObj.GetObjectMeta().Labels[OwnerLabel]
        if oldOwner != "" && oldOwner != newOwner {
            enqueue(ownerKeyOf(oldObj))
        }
    }
    if newOwner != "" {
        enqueue(ownerKeyOf(newObj))
    }
},
```

保留原有创建、删除事件的 expectations 计数逻辑。建议补充移除归属、转移归属、归属不变及旧对象为空的回归测试。

本次只完成缺陷确认，未修改或验证修复代码。

**Reproduction test** · owner.sh (`repro/test_bugMC-30_owner.sh`)

## Bug 20: Pod 订阅中断期间删除唯一副本后，ReplicaSet 无法自动补建，状态仍显示一个副本

**Location**: `internal/informer/informer.go:225,235–242`，`internal/controller/replicaset.go:188–192,248`

### Impact

单副本 ReplicaSet 的最后一个 Pod 被删除后，客户端持续读到 `spec.replicas=1`、`status.replicas=1`，实际 Pod 数却为 0。启用 kubelet 时，`readyReplicas` 也可能仍为 1。

**控制器不会自行恢复该副本。** 两批共 6 次试验均观察到此现象。期间同一工作线程仍能正常处理其他 ReplicaSet。更新原 ReplicaSet 的标签后，控制器才补建 Pod。

### Trigger scenario

1. 创建单副本 ReplicaSet，等待 Pod 创建完成、缓存同步、状态收敛。
2. 保持 ReplicaSet 订阅和控制器运行，仅取消 Pod WATCH 订阅。
3. 在下一次 LIST 获取快照之前，通过 `Server.Delete` 删除唯一受管 Pod。
4. Pod informer 重列得到空快照，随后从包含此次删除的版本重新订阅。
5. 原 ReplicaSet 没有其他事件或待执行的重试，副本缺额持续存在。

### Root cause

`internal/informer/informer.go:224–242` 重列时直接替换缓存，并且只对新快照中的对象调用 `dispatchAdd`。旧缓存中已经消失的对象没有对应的删除回调。

正常情况下，`internal/controller/replicaset.go:188–192` 从被删除 Pod 的标签取得属主，再将其加入工作队列。空快照缺少这个对象，因此无法触发入队。

另外，`internal/store/store.go:371–375` 只回放版本严格大于订阅起始版本的事件。删除事件即使还保存在日志中，也不会再次交给这次重新订阅的 informer。

工作线程在 `internal/controller/replicaset.go:248` 等待队列任务，缺少周期性重新入队机制。此时创建和删除的待确认计数均已清零，单独清理这些计数无法恢复调谐。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |
| Public API | 3/3 |

第一批为普通运行，第二批为启用 Go 竞态检测的运行。两批均使用未修改的源码。

- [复现脚本](../../repro/test_bugMC-31_relist.sh)
- 源码版本 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- Go 1.27.4，Linux amd64

从 `.specular-output/confirmation/shared-worktree` 执行，普通运行的实际命令为：

```bash
LC_ALL=C timeout -k 10s 4m ../../repro/test_bugMC-31_relist.sh </dev/null >../MC-31/reproduction.log 2>&1
```

竞态检测批次的等效复跑命令为：

```bash
LC_ALL=C GOFLAGS=-race timeout -k 10s 4m ../../repro/test_bugMC-31_relist.sh </dev/null >../MC-31/reproduction-race.log 2>&1
```

脚本在独立临时 Go 模块中运行，通过原始 WATCH 返回的取消函数断开订阅，无源码修改、状态注入或人为延迟重列。

**普通运行的关键原始输出**

```text
trial=2 kubelet=true
deleteRV=8 relistItems=0 resumedAfter=8 cache=0 retainedDelete=true ownerDeleteCallbacks=0
quiet=6s enqueueDelta=0 reconcileDelta=0 skipDelta=0 retries=0 depth=0
otherConvergences=6 workerSuccessDelta=24 podRV=37 errors=0 retries=0
elapsed=12.119s samples=600 owner=default/web desired=1 status=1 ready=1 actual=0 cache=0 ownerDeleteCallbacks=0
afterOwnerLabelUpdate desired=1 actual=1 replacement=web-1 freshUID=true
```

```text
publicAPI=3/3
--- PASS: TestRelist (36.39s)
```

**竞态检测批次的关键原始输出**

```text
otherConvergences=6 workerSuccessDelta=25 podRV=36 errors=0 retries=0
elapsed=12.153s samples=600 owner=default/web desired=1 status=1 ready=1 actual=0 cache=0 ownerDeleteCallbacks=0
afterOwnerLabelUpdate desired=1 actual=1 replacement=web-1 freshUID=true
```

```text
publicAPI=3/3
--- PASS: TestRelist (36.47s)
```

预期行为是重列后控制器发现副本缺额并自动补建。实际结果是缓存正确地变为空，但属主没有再次入队。`PASS` 表示复现脚本成功检测到该异常。

**持续订阅对照组**

```text
continuous=true deleteCallbacks=1 replaced=web-0->web-1 actual=1
```

相同的删除操作在订阅正常时可以自动恢复。

### Suggested fix

在 informer 重列替换缓存时比较旧快照与新快照，保留已经消失的旧对象。完成缓存替换并释放锁后，对这些对象分发删除通知，让现有控制器回调能够重新入队旧属主。

建议补充单副本断流删除的回归测试，验证无需修改 ReplicaSet 就能自动补建，同时保留连续订阅和空快照的对照测试。

本次仅确认问题，尚未实施或验证修复。

**Reproduction test** · relist.sh (`repro/test_bugMC-31_relist.sh`)

## Bug 21: 订户修改 Watch 事件中的 Pod 后，其他订户、历史回放和 Informer 缓存读到未提交的值

**Location**: `internal/store/store.go:254-266,371-375,430-435`，`internal/store/watch.go:18-24`

### Impact

一个订户仅在本地修改收到的 Pod 标签，就能改变其他订户、历史回放和 Informer 缓存看到的内容，期间没有提交任何新的 Pod 写入。

实测同一资源版本出现三种不同结果。

| 读取位置 | 实际标签 | 预期标签 |
|---|---|---|
| 服务端 `Get` | `blue` | `blue` |
| 第二个实时订户 | `client-a` | `blue` |
| 首次历史回放 | `client-a` | `blue` |
| 再次历史回放 | `client-c` | `blue` |
| Informer 缓存 | `client-c` | `blue` |

创建、更新、状态更新和删除事件均受到影响。Go 竞态检测器还确认了订户修改对象与真实 `Cache.Get` 并发读取之间的数据竞争。

权威存储保持正确。缓存可以通过同一对象的新事件或重新 LIST 恢复，但已经交付的错误通知和保留日志中的错误历史版本不会自动修复。

### Trigger scenario

1. 启动真实 `apiserver.Server` 和 `Informer`，完成初始 LIST。
2. 客户端 A、B 分别通过 `Server.Watch` 订阅 Pods。
3. 通过 `Server.Create` 创建标签为 `blue` 的 Pod，等待 Informer 应用该版本。
4. A 将收到的事件对象标签改为 `client-a`，不提交更新。
5. B 读取事件，客户端 C 从创建前的版本订阅并读取回放。两者均得到 `client-a`。
6. C 将回放对象标签改为 `client-c`。
7. 创建另一个 Pod，等待 Informer 同步到更高版本，再读取原 Pod 的缓存及历史回放。两者均得到 `client-c`。

### Root cause

`internal/store/store.go:254-266` 只执行一次深拷贝。

```go
ev := WatchEvent{
    Type:            typ,
    Key:             key,
    Object:          obj.DeepCopyObject(),
    ResourceVersion: rv,
}
s.appendEvent(ev)
```

随后每个匹配的订户都执行：

```go
w.pending = append(w.pending, ev)
```

`internal/store/watch.go:24` 的 `Object` 是接口字段，其动态值为 `*apis.Pod`。复制 `WatchEvent` 结构体仍然保留相同的对象指针。

历史回放在 `store.go:371-375` 重复上述浅拷贝，`pump` 在 `store.go:430-435` 直接发送事件。

`internal/informer/informer.go:270,274` 又将 `ev.Object` 直接存入缓存。即使 `Cache.Get` 在第 102 行执行深拷贝，复制的也已经是其他订户修改过的内容。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |
| Public API | 3/3 |
| Public API | 1/1 |

前两批分别为首次运行和最终脚本复跑，每轮覆盖四种写入操作。第三批为并发竞态检测。

**测试文件**：[test_bugCR-D-37_watch.sh](../../repro/test_bugCR-D-37_watch.sh)

使用 Go 1.27.4、Linux amd64、`CGO_ENABLED=1`。测试建立独立临时 Go 模块，直接依赖指定的只读源码，没有修改被测实现。

**实际执行命令**

```bash
cd <specular-output>/confirmation/shared-worktree

timeout -k 10s 5m ../../repro/test_bugCR-D-37_watch.sh -run '^TestDirect$' -count=3 < /dev/null > ../CR-D-37/direct.log 2>&1

timeout -k 10s 5m ../../repro/test_bugCR-D-37_watch.sh -run '^TestDirect$' -count=3 < /dev/null > ../CR-D-37/direct-final.log 2>&1

timeout -k 10s 5m ../../repro/test_bugCR-D-37_watch.sh -run '^TestCopied$' -count=3 < /dev/null > ../CR-D-37/copied.log 2>&1

timeout -k 10s 5m ../../repro/test_bugCR-D-37_watch.sh -run '^TestConcurrent$' < /dev/null > ../CR-D-37/concurrent.log 2>&1
```

**关键原始输出**

```text
    watch_test.go:194: Create rv=2 committed=blue liveB=client-a replayC=client-a replayD=client-c cache=blue->client-a->client-c synced=3 GET=blue
    watch_test.go:197: expected all deliveries=blue and cache=blue
    watch_test.go:194: Update rv=4 committed=green liveB=client-a replayC=client-a replayD=client-c cache=green->client-a->client-c synced=5 GET=green
    watch_test.go:194: UpdateStatus rv=6 committed=green liveB=client-a replayC=client-a replayD=client-c cache=green->client-a->client-c synced=7 GET=green
    watch_test.go:194: Delete rv=8 committed=green liveB=client-a replayC=client-a replayD=client-c cache=absent->absent->absent synced=9 GET=absent
```

创建事件的 `rv=2` 已经应用，缓存随后推进到 `synced=3`，原对象仍返回错误标签。删除事件也携带了错误的最后状态。

**并发检测原始输出**

```text
WARNING: DATA RACE
Write at 0x00c0003103a8 by goroutine 13:
  github.com/LiShuMing/xlab/labs/k8s-lab/watchcheck.TestConcurrent.func1()
```

```text
Previous read at 0x00c0003103a8 by goroutine 8:
  github.com/LiShuMing/xlab/labs/k8s-lab/internal/apis.(*Pod).DeepCopyObject()
      <specular-output>/confirmation/shared-worktree/internal/apis/types.go:126 +0x6e
  github.com/LiShuMing/xlab/labs/k8s-lab/internal/informer.(*Cache).Get()
      <specular-output>/confirmation/shared-worktree/internal/informer/informer.go:102 +0x10e
```

```text
    testing.go:1867: race detected during execution of test
--- FAIL: TestConcurrent (0.00s)
```

**阴性对照**

仅将客户端的编辑操作改为先调用 `DeepCopyObject()`，三轮、共 12 个操作全部通过。

```text
    watch_test.go:194: Create rv=2 committed=blue liveB=blue replayC=blue replayD=blue cache=blue->blue->blue synced=3 GET=blue
--- PASS: TestCopied (0.01s)
```

### Suggested fix

让保留日志持有内部快照，在 `Store.pump` 发送每个事件前为该订户创建独立对象副本。

```go
for _, ev := range batch {
    ev.Object = ev.Object.DeepCopyObject()
    select {
    case w.ch <- ev:
    case <-w.done:
        return
    }
}
```

该位置同时覆盖实时分发和历史回放，并允许深拷贝在存储锁外执行。

建议补充多订户隔离、回放对象隔离及并发缓存读取回归测试。此次未修改源码，修复方案尚未执行验证。

**Reproduction test** · watch.sh (`repro/test_bugCR-D-37_watch.sh`)

## Bug 22: Informer 回调原地修改模板标签后，ReplicaSet 控制器创建的 Pod 不匹配服务端选择器

**Location**: `internal/informer/informer.go:131-145,235-237,269-275,297-312`

### Impact

扩展处理器修改事件参数后，后续处理器和缓存读取者会看到未经 API Server 更新的值。实际 ReplicaSet 控制器因此创建了标签为 `app=web` 的 Pod，而服务端模板及选择器仍为 `app=Web`。

状态回写随后恢复了缓存内容，但控制器经过四次协调，仍保留了不匹配选择器的 Pod，并报告副本数为 1。

仅使用现有内置只读处理器时，未观察到这一触发条件。

### Trigger scenario

1. 创建 ReplicaSet，目标副本数为 1，模板标签和选择器均为 `app=Web`。
2. 在同一 informer 上，先注册一个扩展处理器，再注册 ReplicaSet 控制器。
3. 扩展处理器为生成入队分组键，在 Add 或副本数变化的 Update 回调中原地将模板标签转换为小写。
4. 控制器消费队列中的 key，从缓存重新读取 ReplicaSet，并创建 Pod。
5. 等待状态回写完成，再通过一次独立的元数据更新触发协调，检查 Pod 和服务端选择器是否匹配。

初始 LIST、断线后重新 LIST、WATCH Added 和 WATCH Modified 均可触发。

### Root cause

`internal/informer/informer.go:136,144` 将输入对象直接保存到缓存。

```go
c.objects[keyOf(obj)] = obj
c.objects[key] = obj
```

随后，`:235-237,269-275` 将相同对象交给事件分发函数。`:297-312` 依次调用处理器，`snapshotHandlers` 只复制处理器列表，没有复制事件对象。

因此，扩展处理器修改的嵌套 `Labels` map 同时属于缓存对象。即使 `Cache.Get` 和 `Cache.List` 在 `:93-120` 执行深拷贝，也只能复制已经被修改的内容。

实际消费链路如下。

- `internal/controller/replicaset.go:301` 重新读取缓存中的 ReplicaSet。
- `:424-441` 复制模板并通过 API Server 创建 Pod。
- `:401-409` 按 namespace 和 `OwnerLabel` 统计已有 Pod，没有重新校验模板标签与选择器。
- `:378-380` 在副本数和就绪数符合预期时直接返回。

这解释了缓存恢复后，错误的 Pod 标签仍然保留的原因。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |

[可执行复现脚本](../../repro/test_bugCR-D-38_informer.sh) 使用真实 store、API Server、两个 informer、工作队列和 ReplicaSet 控制器。测试在外部临时 Go 模块中执行，共享源码工作树未修改。

复现命令：

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 5m ../../repro/test_bugCR-D-38_informer.sh < /dev/null
```

脚本实际执行的测试命令为：

```bash
go test -race -mod=readonly -count=1 -timeout=90s -v .
```

保留的完整执行记录使用 `go1.27.4 linux/amd64`。关键原始输出如下。

```text
LIST copy=false rv=2 api=Web next=web get=web list=web afterSync=Web reconciles=4 status=1 pod=site-0 app=web selectorMatches=false unchanged=true
RELIST copy=false rv=2 api=Web next=web get=web list=web afterSync=Web reconciles=4 status=1 pod=site-0 app=web selectorMatches=false unchanged=true
ADDED copy=false rv=2 api=Web next=web get=web list=web afterSync=Web reconciles=4 status=1 pod=site-0 app=web selectorMatches=false unchanged=true
MODIFIED copy=false rv=3 api=Web next=web get=web list=web afterSync=Web reconciles=4 status=1 pod=site-0 app=web selectorMatches=false unchanged=true
DELETE copy=false returned=Web next=web absent=true
copy=false completed=20
```

其中 `api=Web` 与 `next=web get=web list=web` 证明同一资源版本的事件和缓存值发生偏差。`afterSync=Web`、`selectorMatches=false` 和 `unchanged=true` 共同证明缓存恢复后，已经创建的 Pod 仍然错误。

**独立对照组**在扩展处理器修改参数前调用 `DeepCopyObject()`，其他操作保持一致。20 次全部得到正确结果。

```text
MODIFIED copy=true rv=3 api=Web next=Web get=Web list=Web afterSync=Web reconciles=4 status=1 pod=site-0 app=Web selectorMatches=true unchanged=true
DELETE copy=true returned=Web next=Web absent=true
copy=true completed=20
--- PASS: TestInformer (0.16s)
PASS
ok  	github.com/LiShuMing/xlab/labs/k8s-lab/confirmation	1.192s
```

删除路径也完成验证。删除事件参数仍可影响后续回调，但对应缓存项已经移除，`absent=true`。

测试的 `PASS` 表示预设的异常行为断言及对照断言均成立。

### Suggested fix

建议在 `dispatchAdd`、`dispatchUpdate`、`dispatchDelete` 中为每个处理器分别提供独立的深拷贝。Update 的旧对象需要保留 `nil` 语义。

这样可以同时隔离缓存和各个处理器之间的可变对象。对于现有扩展，修改参数前自行调用 `DeepCopyObject()` 是已验证的临时规避方式。

本次未修改产品源码，尚未验证产品侧修复及其额外分配开销。

**Reproduction test** · informer.sh (`repro/test_bugCR-D-38_informer.sh`)

## Bug 23: 原地修改 ReplicaSet 读取副本会在版本不变时改写模板，控制器使用未提交的 GPU 编号创建 Pod

**Location**: `internal/apis/types.go:224-229,248-261`、`internal/store/store.go:136`

### Impact

调用者修改 ReplicaSet 副本中的 `AssignedGPUs` 元素或 `DeletionTimestamp` 指向的时间，会同时改变存储对象和缓存内容，`resourceVersion` 保持不变。

三轮测试均观察到控制器使用未提交的 GPU 1 创建 Pod，原始配置指定的是 GPU 0。副本数收敛后，调度器仍保留该设备选择。

另外，过期更新被拒绝后，已发生的模板变化仍然存在。删除返回值的修改也会影响历史事件回放。

### Trigger scenario

1. 创建具有 GPU 0、GPU 1 的节点 `worker`。
2. 创建单副本 ReplicaSet，模板指定 `NodeName=worker`、`GPURequest=1`、`AssignedGPUs=[0]`。
3. 调用 `Server.Get` 获取副本，将其中的 `AssignedGPUs[0]` 改为 `1`，不提交更新。
4. 再次调用 `Get`，随后启动真实 informer 和 ReplicaSet 控制器。
5. 等待控制器回写副本数，执行 `ScheduleOnce`，读取实际创建的 Pod。

时间指针的独立测试使用非空模板 `DeletionTimestamp`，通过修改其指向的时间验证复制隔离。

### Root cause

`internal/apis/types.go:225-229` 的模板复制实现为：

```go
func (t PodTemplateSpec) DeepCopy() PodTemplateSpec {
    out := t
    out.Labels = copyLabels(t.Labels)
    return out
}
```

结构体赋值保留了 GPU 切片的底层数组和时间指针。`ReplicaSet.DeepCopyObject` 在第 256 行直接使用该结果。

因此，`Store.Create`、`Get`、`Update`、历史事件和 informer 缓存所依赖的深拷贝均未隔离这两个字段。调用结束后的原地修改不会经过版本递增及事件提交逻辑。

`internal/controller/replicaset.go:301,336,437,441` 从缓存取得 ReplicaSet，并将模板 `Spec` 用于创建 Pod，最终使未提交的设备选择成为实际 Pod 配置。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

[复现脚本](../../repro/test_bugCR-D-39_template.sh) 使用外部 Go 模块引用原始源码，启用 `-race`，未修改共享工作树。

**实际执行命令**

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 5m <specular-output>/repro/test_bugCR-D-39_template.sh < /dev/null 2>&1 | tee <specular-output>/confirmation/CR-D-39/repro.log | tail -n 96
```

**关键原始输出**

```text
draft edit=true submitted=false gpuBefore=0 freshGet=1 rv=3->3 revision=3
controller edit=true cacheGPU=1 statusRV=5 replicas=1 pod=train-0 node=worker assigned=[1] scheduledAgain=0
```

预期未提交的修改只影响调用者副本，新的 `Get` 和实际 Pod 均应保留 GPU 0。实际结果显示，版本仍为 3 时，存储已经返回 GPU 1。

**未修改草稿的对照组**

```text
draft edit=false submitted=false gpuBefore=0 freshGet=0 rv=3->3 revision=3
controller edit=false cacheGPU=0 statusRV=5 replicas=1 pod=train-0 node=worker assigned=[0] scheduledAgain=0
```

**时间指针、冲突及删除回放**

```text
Create.input 0/2030-01-01T00:00:00Z -> Get=1/2030-01-01T00:01:00Z cache=1/2030-01-01T00:01:00Z rv=3->3 revision=3
controls: labels, image and whole-field replacement isolated
Update rejected=ErrConflict stored=1/2031-01-01T00:04:00Z rv=5
after Delete: atDelete=1/2031-01-01T00:04:00Z replay=DELETED rv=6 fields=0/2031-01-01T00:05:00Z
```

三轮均通过复现断言。脚本中的 `PASS` 表示观察到了预期异常且对照检查通过。

### Suggested fix

在 `PodTemplateSpec.DeepCopy` 中独立复制 `Spec.AssignedGPUs` 底层数组，并为非空 `DeletionTimestamp` 分配独立时间值。可复用 `internal/apis/types.go:128-134` 中独立 Pod 的复制逻辑。

补充模板级别的回归测试，覆盖写入后修改输入、读取后修改副本、缓存隔离和删除事件回放。

本次仅确认缺陷，未实施或验证修复。

**Reproduction test** · template.sh (`repro/test_bugCR-D-39_template.sh`)

## Bug 24: 创建 Pod 时保留客户端填写的 UID 和创建时间，导致两个 Pod 身份重复、后创建者优先获得唯一的 GPU

**Location**: `internal/apiserver/apiserver.go:243-248`, `internal/scheduler/scheduler.go:212-218`

### Impact

两个不同名称的 Pod 可以具有相同的 UID，违反对象身份唯一性约定。客户端提供的创建时间还会影响实际调度结果，使后创建的 Pod 优先获得有限的 GPU。

正常更新、状态更新和再次调度均未纠正上述结果。删除占用 GPU 的 Pod 后，等待中的 Pod 可以获得资源。测试未发现 GPU 重复分配或永久泄漏。

### Trigger scenario

1. 创建一个 Ready 节点，配置一块模拟 GPU。
2. 在同一命名空间依次创建 `a-first` 和 `z-second`，每个 Pod 均申请一块 GPU。
3. 第二个 Pod 创建时分别测试复用首个 UID、填写较早的非零创建时间，以及同时填写两项。
4. 两个 Pod 创建完成后执行 `ScheduleOnce`，通过 `Get` 和 `List` 检查身份及绑定结果。
5. 执行 `Update`、`UpdateStatus` 和再次调度，验证结果是否自行恢复。

### Root cause

`internal/apiserver/apiserver.go:101-112` 的 `Server.Create` 在请求副本上执行默认值填充和校验。

`internal/apiserver/apiserver.go:243-248` 仅在 UID 为空或创建时间为零时生成对应字段。客户端提供的非空值因此得到保留，后续校验也没有拒绝这些值。

`internal/store/store.go:122-139,465-468` 按资源键判断对象是否存在，仅重新设置 `ResourceVersion`。不同名称的对象可以保存相同的 UID。

`internal/scheduler/scheduler.go:212-218` 直接按照存储中的 `CreationTimestamp` 排序，再通过第 265 行的 `api.Update` 提交绑定。因此，创建时保留的时间会实际改变资源分配顺序。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

三种预填输入各执行一次，空字段对照组单独统计。

- 测试文件 test_bugCR-D-40_metadata.sh (`repro/test_bugCR-D-40_metadata.sh`)
- 源码版本 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- Go 版本 `1.27.4`
- 执行方式为树外临时 Go 模块引用只读源码，未修改目标源码。
- 执行退出码为 `0`。

执行目录为 `<specular-output>/confirmation/shared-worktree`。

实际执行命令：

```bash
timeout -k 10s 5m bash ../../repro/test_bugCR-D-40_metadata.sh < /dev/null > ../CR-D-40/reproduction.log 2>&1
```

关键原始输出：

```text
control createRV=3,4 listUIDEqual=false secondTime=2026-12-21T17:09:19.204270151Z secondEarlier=false
control bound=1 winner=a-first node=node gpu=[0] waiting=z-second waitingNode=""
uid-only createRV=3,4 listUIDEqual=true secondTime=2026-12-21T17:09:19.204433049Z secondEarlier=false
uid-only bound=1 winner=a-first node=node gpu=[0] waiting=z-second waitingNode=""
time-only createRV=3,4 listUIDEqual=false secondTime=2000-01-01T00:00:00Z secondEarlier=true
time-only bound=1 winner=z-second node=node gpu=[0] waiting=a-first waitingNode=""
both createRV=3,4 listUIDEqual=true secondTime=2000-01-01T00:00:00Z secondEarlier=true
both bound=1 winner=z-second node=node gpu=[0] waiting=a-first waitingNode=""
both afterUpdateAndStatus metadataKept=true retryBound=0 sameBinding=true gpuCheck=<nil>
both deleted=z-second nextBound=1 remaining=a-first gpu=[0]
observed=3/3 (control excluded)
```

| 输入 | 实际 UID | 获得 GPU 的 Pod |
|---|---|---|
| 对照组，均不填写 | 不同 | `a-first` |
| 仅填写已有 UID | 相同 | `a-first` |
| 仅填写较早时间 | 不同 | `z-second` |
| 同时填写两项 | 相同 | `z-second` |

`createRV=3,4` 确认实际创建顺序。`listUIDEqual=true` 证明重复 UID 已经通过存储对外可见。`time-only` 组证明仅改变创建时间就足以改变调度结果。

预期服务端应拒绝或丢弃客户端提供的这两个字段。若接受创建请求，应生成独立 UID 和服务端创建时间，并保持本场景中对照组的调度顺序。

### Suggested fix

在 `Server.Create` 的请求深拷贝上清空 `UID` 和 `CreationTimestamp`，再复用现有默认值生成逻辑。也可以明确拒绝预填这两个字段的创建请求。

保留 `Update` 对既有身份字段的保护，避免修改共用默认值逻辑时影响更新语义。

补充覆盖预填 UID、预填时间、同时预填及调度顺序的回归测试。本次未实施或验证修复。

**Reproduction test** · metadata.sh (`repro/test_bugCR-D-40_metadata.sh`)

## Bug 25: ReplicaSet 接受含负数的 Pod 模板，首次创建或删除后补建副本持续失败

**Location**: internal/apiserver/apiserver.go:273-290, internal/controller/replicaset.go:431-442

### Impact

用户可以成功写入控制器无法实现的 ReplicaSet 配置。新建时无法创建 Pod，更新已有 ReplicaSet 后，原 Pod 一旦删除便无法补建。

六组测试均出现目标副本数为 1、实际 Pod 数持续为 0 的情况。控制器持续重试，直到用户显式修正模板才恢复。

### Trigger scenario

1. 使用源码版本 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，启动内存存储、API Server、两个 informer 和一个 ReplicaSet 控制器工作线程。
2. 设置 `replicas=1`，选择器与模板标签均为 `app=web`。
3. 分别将模板中的 `GPURequest`、`GPUMemoryMiB` 或 `MinAvailable` 单独设为 `-1`。
4. 通过 Create 新建 ReplicaSet，或者通过 Update 修改健康的 ReplicaSet，待缓存收到更新后删除原 Pod。
5. 保持模板不变，观察实际 Pod 数和控制器重试结果。

### Root cause

`internal/apiserver/apiserver.go:108,135` 的 Create 和 Update 均调用 `validate`。

第 273–290 行中，ReplicaSet 分支只检查副本数和选择器，三个非负约束仅在 Pod 分支执行。

`internal/controller/replicaset.go:437-442` 将模板中的 `PodSpec` 原样复制给子 Pod，并调用 `c.api.Create("pods", pod)`，此时触发负值校验。

创建失败后，第 334–340 行抵消本次预期创建，第 256–268 行重新入队。重试使用新的 Pod 名称，但保留相同的负数参数，因此持续失败。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 6/6 |

[复现脚本](../../repro/test_bugCR-D-44_template.sh) 使用临时外部 Go 模块引用只读源码，运行真实控制器和 API Server，启用 `-race`，未修改源码。

执行目录为 `<specular-output>`。

```bash
export LC_ALL=C; timeout -k 10s 5m ./repro/test_bugCR-D-44_template.sh < /dev/null > confirmation/CR-D-44/repro.log 2>&1
```

以下为实际输出节选。

```text
    template_test.go:130: CONTROL direct Pod rejected: apiserver: pods "direct": spec.gpuRequest must be >= 0, got -1
    template_test.go:171: ACCEPTED Update gpuRequest=-1 rv=5 confirmed by Get
    template_test.go:176: deleted existing Pod web-0
    template_test.go:31: reconcile default/web failed: create pod web-1: apiserver: pods "web-1": spec.gpuRequest must be >= 0, got -1 (rate-limited requeue)
    template_test.go:31: reconcile default/web failed: create pod web-13: apiserver: pods "web-13": spec.gpuRequest must be >= 0, got -1 (rate-limited requeue)
OBSERVED Update gpuRequest=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=5 elapsed=5.291s
CONTROL Update gpuRequest=0 after explicit Update desired=1 pods=1 newPod=web-14
```

六组用例的实际观测结果如下。

```text
OBSERVED Create minAvailable=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=2 elapsed=5.291s
OBSERVED Update minAvailable=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=5 elapsed=5.29s
OBSERVED Update gpuMemoryMiB=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=5 elapsed=5.29s
OBSERVED Update gpuRequest=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=5 elapsed=5.291s
OBSERVED Create gpuMemoryMiB=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=2 elapsed=5.291s
OBSERVED Create gpuRequest=-1 desired=1 pods=0 rejections=13 requeues=13 unchangedRV=2 elapsed=5.301s
```

**预期行为**是父对象写入前拒绝非法模板，更新失败时保留原有对象。

**实际行为**是父对象写入成功，累计 78 次子 Pod 创建均被拒绝。

**对照实验**中，六次直接创建同参数 Pod 均被拒绝。将模板对应字段显式改回 0 后，六组均成功创建一个新 Pod。

### Suggested fix

提取共享的 `PodSpec` 非负校验函数，在 Pod 和 ReplicaSet 两个校验分支中调用。模板错误应指向 `spec.template.spec` 下的具体字段。

为 Create 和 Update 分别补充负值拒绝、零值接受及更新失败保留原对象的回归测试。

本次仅确认缺陷，未实施或测试修复。

**Reproduction test** · template.sh (`repro/test_bugCR-D-44_template.sh`)

## Bug 26: 合法的 252 或 253 字节 ReplicaSet 名称导致首个 Pod 持续创建失败

**Location**: `internal/controller/replicaset.go:419-442`, `internal/apiserver/apiserver.go:309-312`

### Impact

API 成功接受 ReplicaSet，但控制器无法创建首个 Pod，用户声明的副本数无法兑现。

实测 252 字节父名、期望副本数为 1 时，经过 12 秒、19 次创建失败和限速重排队，实际 Pod 数及 kubelet 启动数仍为 0。

该问题也影响自愈。251 字节父名可以创建前 10 个 Pod，但删除其中一个后，补建序号达到 `10`，实际副本数持续停留在 9，ReplicaSet 状态仍显示 10。

### Trigger scenario

1. 启动真实的内存存储、API Server、两个 informer、ReplicaSet 控制器和 kubelet，等待缓存同步。
2. 通过 `Server.Create` 提交名称为 252 个合法 ASCII 字节、selector 非空、模板有效、`spec.replicas=1` 的 ReplicaSet。
3. 控制器收到事件，生成首个 Pod 名称并调用 API 创建。
4. API 拒绝超长名称。控制器持续重试，每次使用新的序号，始终无法创建 Pod。

### Root cause

`internal/apiserver/apiserver.go:270-272,309-312` 对 ReplicaSet 和 Pod 使用相同的 253 字节名称上限。

`internal/controller/replicaset.go:419-433` 先递增序号，再生成名称：

```go
seq := c.podSeq[ns+"/"+rsName]
c.podSeq[ns+"/"+rsName] = seq + 1
```

```go
Name: fmt.Sprintf("%s-%d", rsName, seq),
```

生成逻辑没有预留后缀空间。

| 父名长度 | 后缀 | Pod 名长度 | 结果 |
|---:|---|---:|---|
| 251 | `-0` | 253 | 成功 |
| 252 | `-0` | 254 | 拒绝 |
| 253 | `-0` | 255 | 拒绝 |
| 251 | `-10` | 254 | 拒绝 |

创建失败后，`replicaset.go:336-340` 清除本次单副本创建预期，`replicaset.go:256-267` 将任务重新入队。重试机制正常运行，但无法消除名称超限条件。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 4/4 |

测试文件：[test_bugCR-D-45_long_name.sh](../../repro/test_bugCR-D-45_long_name.sh)

源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，运行环境为 Go 1.27.4、Linux amd64。

使用工作树外的临时 Go 模块引用原始源码，实际执行带 `-race` 的测试。未修改共享工作树，未注入内部状态。

**实际执行命令**

工作目录为 `<specular-output>`。

```bash
timeout -k 10s 5m bash repro/test_bugCR-D-45_long_name.sh < /dev/null > confirmation/CR-D-45/reproduction.log 2>&1
```

**关键原始输出**

```text
    longname_test.go:87: ACCEPT path=create parent=252 initial=1 rv=2
    longname_test.go:160: CLIENT path=create parent=252 t=4s desired=1 pods=0 status=0 ready=0 started=0 errors=11 requeues=11
    longname_test.go:160: CLIENT path=create parent=252 t=8s desired=1 pods=0 status=0 ready=0 started=0 errors=15 requeues=15
    longname_test.go:160: CLIENT path=create parent=252 t=12s desired=1 pods=0 status=0 ready=0 started=0 errors=19 requeues=19
    longname_test.go:185: REJECT path=create parent=252 suffix=-0 child=254 error="must be at most 253 characters"
    longname_test.go:185: REJECT path=create parent=252 suffix=-18 child=255 error="must be at most 253 characters"
```

另外三个触发场景也观察到持续的副本缺口。

```text
    longname_test.go:160: CLIENT path=create parent=253 t=12s desired=1 pods=0 status=0 ready=0 started=0 errors=19 requeues=19
    longname_test.go:160: CLIENT path=scale parent=252 t=12s desired=1 pods=0 status=0 ready=0 started=0 errors=19 requeues=19
    longname_test.go:160: CLIENT path=replace parent=251 t=12s desired=10 pods=9 status=10 ready=10 started=10 errors=19 requeues=19
    longname_test.go:185: REJECT path=replace parent=251 suffix=-10 child=254 error="must be at most 253 characters"
```

**独立对照组**

```text
    longname_test.go:114: READY path=create parent=251 child=253 pods=1 ready=1 started=1
    longname_test.go:114: READY path=replace parent=250 child=253 pods=10 ready=10 started=11
```

两个对照组均成功收敛。四个触发用例和两个对照用例的断言全部通过，进程退出码为 0。逐条核对了控制器原始日志中的 76 次名称拒绝记录，序号和长度均符合上述计算。

### Suggested fix

在 `createPod` 中集中处理生成名称的长度约束：

- 为完整的十进制序号及连字符动态预留空间。
- 超限时缩短父名部分，并保留稳定的区分标识，避免不同长父名截断后产生冲突。
- `OwnerLabel` 保留完整父名，维持现有归属语义。
- 增加 251、252、253 字节父名及序号从 9 增至 10 的创建、扩容和自愈回归测试。

以上为修复建议，本次未修改或验证修复代码。

**Reproduction test** · long_name.sh (`repro/test_bugCR-D-45_long_name.sh`)

## Bug 27: ReplicaSet 从 11 缩至 10 个副本时误删较早创建的 web-9，保留最新的 web-10

**Location**: internal/controller/replicaset.go:345-350

### Impact

缩容违反了优先删除最新副本的约定。5 次独立实验均删除了已运行的 `web-9`，保留了最后创建的 `web-10`。

副本数和就绪数均正常收敛到 10，但被删除的副本无法自动恢复。重新启动控制器、重新加载缓存并完成调谐后，错误的副本集合仍然存在。

### Trigger scenario

1. 启动真实的 API Server、两个 informer、单工作线程的 ReplicaSet 控制器和 kubelet。
2. 创建 `default/web`，设置 `spec.replicas=11`，等待全部 Pod 进入 `Running`。
3. 读取最新的 `resourceVersion`，通过 `Server.Update` 将副本数改为 10。
4. 通过 WATCH、LIST 和 GET 检查删除事件及存活副本身份。

### Root cause

`internal/controller/replicaset.go:419-433` 使用递增且不补零的十进制序号生成 Pod 名称。

`internal/informer/informer.go:105-119` 使用 `sort.Strings(keys)` 排序。`internal/controller/replicaset.go:401-409` 过滤归属关系时保留该顺序，得到：

```text
web-0 web-1 web-10 web-2 web-3 web-4 web-5 web-6 web-7 web-8 web-9
```

`internal/controller/replicaset.go:346-350` 从列表末尾删除多余副本，因此选择了 `web-9`。

后续调谐只比较副本数量和就绪数量，无法识别删除目标错误。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

[复现脚本](< repro/test_bugCR-D-46_scale_down.sh >)

源码版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，使用 Go 1.27.4 和 `-race`。测试通过外部 Go 模块引用只读源码，未修改目标仓库。

实际执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 5m <specular-output>/repro/test_bugCR-D-46_scale_down.sh < /dev/null
```

关键原始输出：

```text
scale=11->10 ADDED=[web-0 web-1 web-2 web-3 web-4 web-5 web-6 web-7 web-8 web-9 web-10] DELETED=[web-9] expected=[web-10]
converged desired=10 observed=10 ready=10 LIST=[web-0 web-1 web-10 web-2 web-3 web-4 web-5 web-6 web-7 web-8]
after-scale GET web-9=ErrNotFound web-10=original-UID
after-relist-and-reconcile GET web-9=ErrNotFound web-10=original-UID
```

预期删除 `web-10`，实际删除 `web-9`。WATCH 记录证实创建顺序，GET 和 UID 校验证实实际对象身份。

两组单数位序号对照均符合预期：

```text
scale=4->2 ADDED=[web-0 web-1 web-2 web-3] DELETED=[web-3 web-2] expected=[web-3 web-2]
scale=10->9 ADDED=[web-0 web-1 web-2 web-3 web-4 web-5 web-6 web-7 web-8 web-9] DELETED=[web-9] expected=[web-9]
```

### Suggested fix

在 ReplicaSet 缩容分支内显式按创建时间选择删除目标。创建时间相同时，使用控制器生成的数字序号确定顺序，并为其他名称提供确定性的排序规则。

保持共享 `Cache.List()` 的排序行为不变。在现有 `TestScaleDown` 中补充 11→10 和跨位数批量缩容的副本身份断言。

本次仅确认问题，未实施或验证修复。

**Reproduction test** · scale_down.sh (`repro/test_bugCR-D-46_scale_down.sh`)

## Bug 28: 单副本 ReplicaSet 创建校验失败后持续重试，特定名称下修正模板仍无法创建 Pod

**Location**: `internal/controller/replicaset.go:255-272,334-340,419-442`，`internal/workqueue/ratelimiter.go:57-75`

### Impact

控制器对持续校验失败的创建请求没有重试次数限制。实测同一资源版本仅发生一次事件入队，却连续触发了 14 次失败。

当 ReplicaSet 名称长度为 251 字符时，重试还会耗尽符合名称长度限制的序号。**第 10 次失败后，即使用户修正模板，控制器仍无法创建所需的 Pod。** 实测修正后又发生 12 次名称校验失败，11.009 秒后 API 仍显示期望副本数为 1、实际为 0。

### Trigger scenario

1. 启动真实内存存储、API Server、两个 informer 和单个 ReplicaSet worker，等待缓存同步。
2. 创建名称为 251 字符、目标副本数为 1、标签匹配、模板 `GPURequest=-1` 的 ReplicaSet。API 接受该对象。
3. 保持对象不变，等待控制器自动创建失败 10 次。
4. 使用最新 `resourceVersion` 将模板的 `GPURequest` 更新为 0。
5. 持续通过 `Get` 和 `List` 检查 ReplicaSet 状态及实际 Pod 数量。

### Root cause

- `internal/apiserver/apiserver.go:274-290` 对 ReplicaSet 和 Pod 分别进行校验。ReplicaSet 的模板可以携带负数 `GPURequest`，实际创建 Pod 时才被拒绝。
- `internal/controller/replicaset.go:334-340` 在创建失败后抵消唯一的创建预期，因此下一轮仍满足执行条件。
- `internal/controller/replicaset.go:255-272` 对所有调谐错误安排限速重试，没有区分确定性校验错误，也没有检查累计重试次数。
- `internal/workqueue/ratelimiter.go:57-75` 将等待时间限制在 1 秒以内，达到上限后依然允许继续重试。
- `internal/controller/replicaset.go:419-442` 在创建请求通过校验前递增 `podSeq`。251 字符的名称加上 `-9` 恰好达到 253 字符，加上 `-10` 则达到 254 字符，违反 `internal/apiserver/apiserver.go:309-312` 的长度限制。

因此，持续重试会消耗可用序号，并使后续合法模板无法收敛。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |
| Public API | 1/1 |

两批分别验证了持续重试的实际后果，以及第 9 次与第 10 次失败之间的临界差异。成功恢复的对照组未计入表中。

**测试文件**

[repro/test_bugCR-D-47_retry.sh](../../repro/test_bugCR-D-47_retry.sh)

使用 Go 1.27.4 和 `-race`，通过独立 Go 模块引用原始源码。共享工作树未修改。

**实际执行命令**

```bash
cd <specular-output>
LC_ALL=C GOFLAGS='-run=^TestValidationRetries$/^(boundary-control|late)$' timeout -k 10s 2m ./repro/test_bugCR-D-47_retry.sh < /dev/null > confirmation/CR-D-47/boundary.log 2>&1
```

脚本内部执行：

```bash
go test -race -mod=readonly -count=1 -v -timeout 75s .
```

**第一批原始输出**

```text
short unchanged rv=2 adds=1 errors=9 requeues=9 conflicts=0 skipped=0 gpuRejects=9 pods=0
short unchanged rv=2 adds=1 errors=14 requeues=14 conflicts=0 skipped=0 gpuRejects=14 pods=0
short corrected desired=1 observed=1 pods=1 suffix=-14 podNameLen=6 nameRejects=0
```

资源版本始终为 2，事件入队次数始终为 1。达到最大退避间隔后，失败次数仍从 9 增长至 14。

**第二批原始输出**

```text
late accepted nameLen=251 rv=2 desired=1 gpu=-1
late unchanged rv=2 adds=1 errors=10 requeues=10 conflicts=0 skipped=0 gpuRejects=10 pods=0
late corrected rv=3 gpu=0 afterFailures=10
late corrected rv=3 gpu=0 desired=1 observed=0 pods=0 adds=2 gpuRejects=10 nameRejects=12 requeues=22 elapsed=11.009s
late deleted missing=true successfulPasses=2 additionalErrors=0
late controller and informers stopped
--- PASS: TestValidationRetries (15.58s)
```

**临界对照组**

```text
boundary-control unchanged rv=2 adds=1 errors=9 requeues=9 conflicts=0 skipped=0 gpuRejects=9 pods=0
boundary-control corrected rv=3 gpu=0 afterFailures=9
boundary-control corrected desired=1 observed=1 pods=1 suffix=-9 podNameLen=253 nameRejects=0
```

同名、同模板的对象在第 9 次失败后修正可以成功收敛。多一次自动重试就会改变结果。

预期行为是限制确定性校验失败的自动重试，并允许修正后的合法配置正常创建副本。测试中的 `PASS` 表示成功捕获并断言了异常行为。

### Suggested fix

1. 复用 Pod 字段校验逻辑，在 ReplicaSet 创建和更新时校验模板。
2. 将确定性校验错误与临时错误区分开，停止对同一错误配置的持续自动重试，由后续配置变更重新触发调谐。
3. 生成 Pod 名称时为序号预留长度，并保证名称唯一性，避免失败重试耗尽可用名称。

以上为修复建议，本次未修改源码或验证补丁。

**Reproduction test** · retry.sh (`repro/test_bugCR-D-47_retry.sh`)

## Bug 29: 反复创建、缩容并删除不同名称的 ReplicaSet 后，控制器仍为每个历史名称占用堆内存

**Location**: `internal/controller/replicaset.go:83–131,301–307,419–421`

### Impact

**已复现持续性内存增长。** 在活动 ReplicaSet 和 Pod 均为零的情况下，额外使用 3,072 个不同名称，使控制器三个记账位置在垃圾回收后仍多占用 **400,752 字节**。

两类 Pod 事件回调各额外保留了 3,072 个键字符串。后续正常调谐和事件历史覆盖均未释放这些内存。

本次未观察到副本数错误、调谐停滞或内存耗尽。

### Trigger scenario

1. 启动真实存储、API 服务、两个 informer 和单工作协程的 ReplicaSetController。
2. 创建副本数为 1 的 ReplicaSet，等待实际 Pod 数和状态收敛。
3. 使用最新 `resourceVersion` 将副本数缩至 0，等待 Pod 删除及状态归零，再删除 ReplicaSet。
4. 保持控制器运行，使用不同名称重复上述操作。

整个过程中最多同时存在一个 ReplicaSet 和一个 Pod。

### Root cause

| 代码位置 | 行为 |
|---|---|
| `replicaset.go:94–124` | `cre`、`del` 计数归零后仍保留对应键 |
| `replicaset.go:128–131` | 缺失键与零计数具有相同的满足条件 |
| `replicaset.go:301–307` | ReplicaSet 消失后直接返回，未清理记账状态 |
| `replicaset.go:419–421` | `podSeq` 持续保存每个历史键的下一个序号 |

`workqueue/ratelimiter.go:78–82,223–225` 中的 `Forget` 仅清理重试失败次数，无法释放上述三张表的记录。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |
| Public API | 1/1 |

第一批测量存活内存，第二批增加存活键字符串计数。每批均包含独立的固定名称对照组。

- **版本** `6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- **环境** Go 1.27.4，Linux amd64
- **脚本** [test_bugCR-D-48_retention.sh](../../repro/test_bugCR-D-48_retention.sh)
- **源码修改** 无。通过外部临时 Go 模块执行，共享工作树保持干净。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 5m bash ../../repro/test_bugCR-D-48_retention.sh < /dev/null > ../CR-D-48/reproduction.log 2>&1
timeout -k 10s 5m bash ../../repro/test_bugCR-D-48_retention.sh < /dev/null > ../CR-D-48/keys.log 2>&1
```

两组各完成 5,120 次生命周期操作。每次采样前执行四轮垃圾回收，通过 Go 运行时堆分析统计存活分配。

| 测量项 | 固定名称 | 不同名称 |
|---|---:|---:|
| 剩余 ReplicaSet / Pod | 0 / 0 | 0 / 0 |
| 创建预期分配 | 208 B | 109,216 B |
| 删除预期分配 | 208 B | 109,216 B |
| 名称序号分配 | 232 B | 182,968 B |
| 创建回调存活键 | 1 | 3,073 |
| 删除回调存活键 | 1 | 3,073 |

第二批关键原始输出如下。

```text
distinct=false cycles=5120 RS=0 pods=0 cached=0 errors=0 reconciles=35803 heap_B=6227648 cre_B=208 del_B=208 seq_B=232 addKeys=1 deleteKeys=1
distinct=true cycles=4096 RS=0 pods=0 cached=0 errors=0 reconciles=28665 heap_B=6792848 cre_B=109216 del_B=109216 seq_B=182968 addKeys=3073 deleteKeys=3073
distinct=true cycles=5120 RS=0 pods=0 cached=0 errors=0 reconciles=35833 heap_B=6784256 cre_B=109216 del_B=109216 seq_B=182968 addKeys=3073 deleteKeys=3073
distinct=true final_fixed_name_writes=7168 replay_capacity=4096 created=5120 deleted=5120
recreated=unit-000001 first_pod=unit-000001-0 next_pod=unit-000001-1
controller released: cre_B=0 del_B=0 seq_B=0 addKeys=0 deleteKeys=0
additional_deleted_names=3072 extra_live_bytes_at_three_sites=400752
```

预期已完成操作的记账内存应随活动工作量保持有界。实测内存随历史名称数量增长，释放控制器实例后才归零。

### Suggested fix

- 在持锁的观察回调中，最后一个在途操作完成时删除对应的预期计数键。
- 为 Pod 命名采用控制器级单调序号，或结合对象唯一标识与生命周期内序号，避免永久保存历史名称。
- 补充同名重建、孤儿 Pod、迟到事件及大量名称轮换的回归测试，确保不会引入名称碰撞。

本次仅完成确认，未实施或验证修复。

**Reproduction test** · retention.sh (`repro/test_bugCR-D-48_retention.sh`)

## Bug 30: 退避基数为 2ns、上限为 5ns 时，同一键第二次重试等待 5ns 而非 4ns

**Location**: `internal/workqueue/ratelimiter.go:66`

### Impact

指数退避提前一次达到上限。实测 `When` 返回 `[2ns 5ns 5ns]`，队列消费者第二次领取任务也多等待了 1ns。

该问题影响自定义退避参数的调用方。当前 ReplicaSet 控制器固定使用 `5ms/1s`，不触发此边界。

### Trigger scenario

1. 调用 `NewExponentialFailureRateLimiter(2*time.Nanosecond, 5*time.Nanosecond)`。
2. 对同一键连续调用两次 `When`，期间不调用 `Forget`。
3. 第一次返回 `2ns`，第二次返回 `5ns`，跳过预期的 `4ns`。

### Root cause

`internal/workqueue/ratelimiter.go:65-69` 在倍增前执行以下判断。

```go
if delay >= r.maxDelay/2 {
    return r.maxDelay
}
delay *= 2
```

当上限为 `2k+1` 纳秒时，整数除法得到 `k`。若当前延迟恰好为 `k`，条件提前成立，而倍增后的 `2k` 仍小于上限。

`RateLimitingQueue.AddRateLimited` 在 `ratelimiter.go:219` 直接将错误返回值传给 `AddAfter`，后者在第 187 行据此计算截止时间。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |
| Controlled timing | 1/1 |

[复现脚本](../../repro/test_bugCR-D-50_odd_cap.sh) 使用真实工作队列实现，通过外部 Go 测试模块运行，未修改共享工作树。队列交付时间使用标准库 `testing/synctest` 精确测量。

执行命令为

```bash
cd <specular-output>/confirmation/shared-worktree
timeout -k 10s 3m bash <specular-output>/repro/test_bugCR-D-50_odd_cap.sh < /dev/null
```

关键原始输出如下。

```text
When base=2ns cap=5ns got=[2ns 5ns 5ns] want=[2ns 4ns 5ns] count=3
Queue.Get key=default/web waits=[2ns 5ns 5ns] want=[2ns 4ns 5ns] second-extra=1ns
```

对照实验均符合预期。

```text
control independent=2ns after-Forget=2ns
control Queue.Get base=2ns cap=6ns waits=[2ns 4ns 6ns]
control Queue.Get base=2ns cap=7ns waits=[2ns 4ns 7ns]
control Queue.Get base=5ms cap=1s waits=[5ms 10ms 20ms 40ms 80ms 160ms 320ms 640ms 1s]
```

### Suggested fix

将第 66 行的比较改为严格大于。

```go
if delay > r.maxDelay/2 {
    return r.maxDelay
}
```

这允许奇数上限下的合法倍增，同时保留乘法溢出保护。建议补充奇数上限、偶数上限及极大持续时间的回归测试。

本次只执行缺陷确认，未修改源码或验证修复版本。

**Reproduction test** · odd_cap.sh (`repro/test_bugCR-D-50_odd_cap.sh`)

## Bug 31: 小显存请求先到且大卡编号较小时，两个 Pod 在 GPU 充足的节点上持续无法成组绑定

**Location**: internal/scheduler/scheduler.go:281-302,334-344,398-400

### Impact

**5 次独立实验全部复现。** 两张 GPU 始终空闲，两个 Pod 存在合法的独占分配方案，但调度器持续返回零绑定且无错误。

实际调度循环仍能正常处理其他 CPU Pod。只要设备配置、成员顺序和资源需求保持不变，成组请求就无法自行取得进展。

### Trigger scenario

1. 创建一个可调度的 Ready 节点，GPU 0 和 GPU 1 的显存分别为 80 MiB、16 MiB，均未设置 `NVLinkGroup`。
2. 依次创建同属一个 `PodGroup` 的两个 Pod，均设置 `MinAvailable=2`，各请求一张 GPU，显存需求依次为 16 MiB、80 MiB。
3. 执行调度并持续触发后续调度轮次。

合法分配方案如下。

| Pod | 显存需求 | 可行设备 | 实际绑定 |
|---|---:|---|---|
| `a-small` | 16 MiB | GPU 1 | 无 |
| `b-large` | 80 MiB | GPU 0 | 无 |

### Root cause

- `scheduler.go:212-218` 按创建时间和名称确定成员顺序。
- `scheduler.go:334-344` 仅根据当前成员需求过滤设备。
- `scheduler.go:398-400` 在没有拓扑分组时按设备编号升序选取，导致第一个成员预留唯一的大卡。
- `scheduler.go:281-302` 在第二个成员无法分配时撤销全部预留，未尝试交换设备。
- `scheduler.go:249-251,270` 跳过规划失败的组，返回零绑定且无错误。

后续调度重新构建相同的资源快照，重复相同的选择。预留回滚保证了本次规划没有部分占用，但无法恢复调度进展。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

[复现脚本](../../repro/test_bugCR-D-52_gang_order.sh) 使用真实的 API Server、Scheduler、Informer 和内存存储，通过独立临时 Go 模块引用只读源码，启用 `-race`，未修改目标源码。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/shared-worktree
export LC_ALL=C
set -o pipefail
timeout -k 10s 5m bash ../../repro/test_bugCR-D-52_gang_order.sh < /dev/null 2>&1 | tee ../CR-D-52/run.log
```

关键原始输出如下。

```text
trial=1 pass=1 bound=0 err=<nil>
trial=1 pass=8 bound=0 err=<nil>
trial=1 worker_cpu_bound=10/10 elapsed_ms=403 free=2/2 small=(node="" gpu=[] rv=3) large=(node="" gpu=[] rv=4)
Public API: stalled feasible groups=5/5
```

每次实验显式执行 8 轮调度，随后由真实调度循环依次绑定 10 个新建的 CPU Pod。期间持续核对节点、目标成员的资源版本和 GPU 空闲数量。

预期两个成员能够在一轮内完成绑定。实际每次实验结束时，两张 GPU 均空闲，两个成员仍未绑定。

**独立对照实验**仅改变一个条件，均成功完成整组绑定并通过设备一致性检查。

```text
control=large-first bound=2 err=<nil> small=n[1] large=n[0] verify=<nil>
control=swap-ids-only bound=2 err=<nil> small=n[0] large=n[1] verify=<nil>
```

### Suggested fix

在 `planUnitAtomic` 内对成员优先采用约束更严格的请求，针对单卡场景优先选择满足显存要求的最小容量设备。

若需要覆盖多节点、多卡及拓扑约束组合，建议在贪心规划失败后尝试其他可行匹配，同时保留整组预留和失败撤销语义。

建议将上述两个顺序对照纳入回归测试。修复方案尚未实施或验证。

**Reproduction test** · gang_order.sh (`repro/test_bugCR-D-52_gang_order.sh`)

## Bug 32: 慢消费者测试在 1224 次写入未使待发队列越界时误报关闭超时

**Location**: `internal/store/store_test.go:427-439`

### Impact

原版 `TestWatchSlowConsumerForceClosed` 在普通运行的 130 次测试中出现 **2 次误报**，均导致 `go test` 退出码为 1。

触发时订阅仍能正常交付全部事件。测试错误地要求关闭订阅，等待两秒后失败，同时跳过后续新订阅的验证。已确认的影响限于测试可靠性，未观察到存储层事件丢失。

### Trigger scenario

1. 创建空 Store，调用 `Watch("/pods/", 0)`，暂不读取事件。
2. 连续创建 200 个匹配的 Pod，随后 `pump` 取走整批事件。
3. 容量为 64 的通道被填满，剩余 136 项停留在 `pump` 的局部批次中。
4. 再创建 1024 个 Pod，令 `pending` 恰好达到上限。
5. 测试调用 `expectClosed`，排空全部 1224 个事件后，仍因订阅保持开启而超时失败。

### Root cause

`internal/store/store.go:266-267` 的驱逐条件为：

```go
w.pending = append(w.pending, ev)
if len(w.pending) > maxPending {
```

`maxPending` 为 1024。与此同时，`store.go:411-415` 将整个待发队列转移到局部批次：

```go
batch = w.pending
w.pending = nil
```

因此，首批取走 200 项时，最终待发数量为 `1224 - 200 = 1024`，不满足严格越界条件。

`store_test.go:433` 使用固定写入次数推定已经越界，`store_test.go:439` 随即要求关闭。该推定依赖 goroutine 的调度顺序。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/30 |
| Public API | 0/30 |
| Public API | 1/100 |

第二批启用了 `-race`。三批均运行原版测试，没有修改生产代码或原测试。

**复现脚本**：[test_bugCR-D-53_slow_consumer.py](../../repro/test_bugCR-D-53_slow_consumer.py)

验证版本为 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`，使用 Go 1.27.4、Linux amd64。脚本通过只读文件链接在外部临时目录构建，未修改共享工作树。

执行命令：

```bash
cd <specular-output>/confirmation/shared-worktree

timeout -k 10s 5m python3 <specular-output>/repro/test_bugCR-D-53_slow_consumer.py < /dev/null

timeout -k 10s 5m python3 <specular-output>/repro/test_bugCR-D-53_slow_consumer.py --race --count 30 < /dev/null

timeout -k 10s 5m python3 <specular-output>/repro/test_bugCR-D-53_slow_consumer.py --count 100 < /dev/null
```

原始失败输出：

```text
=== RUN   TestWatchSlowConsumerForceClosed
    store_test.go:439: timed out waiting for channel close
--- FAIL: TestWatchSlowConsumerForceClosed (2.00s)
```

三批实际统计：

```text
original: trials=30 pass=29 fail=1 close_timeouts=1 go_exit=1
original: trials=30 pass=30 fail=0 close_timeouts=0 go_exit=0
original: trials=100 pass=99 fail=1 close_timeouts=1 go_exit=1
```

#### 边界对照

另行运行受控调度对照，通过公开 API 创建事件，在读锁保护下观察队列长度，没有注入状态。

```bash
timeout -k 10s 5m python3 <specular-output>/repro/test_bugCR-D-53_slow_consumer.py --controls < /dev/null
```

实际输出：

```text
    backlog_test.go:56: batch=200 buffered=64 pending=0
    backlog_test.go:68: writes=1224 buffered=64 pending=1024 registered=true
    backlog_test.go:94: deadline=2s drained=1224 pending=0 closed=false
    backlog_test.go:104: same_watch_followup_rv=1226 closed_after_stop=true
```

该订阅收到了全部 1224 个事件，两秒后仍能接收新事件。相同首批大小下，在排空之前额外写入一项，结果为：

```text
    backlog_test.go:76: writes=1225 registered=false closed=true
```

另一组对照先填满通道，再让 `pump` 取走完整的 1024 项批次：

```text
    backlog_test.go:56: batch=64 buffered=64 pending=0
    backlog_test.go:56: batch=1024 buffered=64 pending=0
    backlog_test.go:68: writes=2112 buffered=64 pending=1024 registered=true
    backlog_test.go:76: writes=2113 registered=false closed=true
```

这些结果验证了实际驱逐条件。原版测试自然失败时的具体批次大小未做插桩记录，200 项的精确调度由独立对照验证。

### Suggested fix

建议仅调整 `internal/store/store_test.go:433` 的写入次数：

```go
for i := range 2*maxPending + cap(ch) + 1 {
```

在空库、无读取的测试条件下，尚未触发驱逐时最多可以容纳：

| 所在位置 | 最大事件数 |
|---|---:|
| 通道缓冲 | 64 |
| `pump` 局部批次 | 1024 |
| 共享 `pending` | 1024 |
| 合计 | 2112 |

因此第 2113 次写入可以保证触发驱逐。保持生产代码的严格越界语义和现有关闭断言。

已通过独立对照验证该边界。未修改原测试文件，未执行修复后的完整回归。

**Reproduction test** · slow_consumer.py (`repro/test_bugCR-D-53_slow_consumer.py`)

## Bug 33: TestWatchEventsUpdateCache 在 Update 已记录但版本尚未写入时误报 LastResourceVersion = 5, want 6

**Location**: internal/informer/informer_test.go:173-185

### Impact

`TestWatchEventsUpdateCache` 可能在 informer 正常处理更新时错误地报告测试失败，导致测试进程以退出码 1 结束。

受控时序下，两批正式实验共 **10/10 次复现**。即使随后 `lastRV` 正常推进到 6，删除事件也完成处理，本次测试仍然失败。

已确认的影响限于测试可靠性，未发现生产环境中的版本丢失或缓存损坏。

### Trigger scenario

在原始 `TestWatchEventsUpdateCache` 中，以下执行顺序即可触发：

1. informer 完成初始 LIST，版本为 1。
2. 测试发送 `Added(5)`，informer 完成处理。
3. 测试发送 `Modified(6)`，informer 更新缓存并调用 `OnUpdate`。
4. `OnUpdate` 记录事件并释放记录器锁。此时 informer 尚未写入 `lastRV = 6`。
5. 测试协程观察到一次 Update，结束轮询，读取 `LastResourceVersion()` 得到 5，调用 `t.Errorf`。
6. informer 恢复执行并推进版本，随后处理 `Deleted(7)`。测试最终仍返回 `FAIL`。

### Root cause

测试等待的条件与实际断言的条件不同。

`internal/informer/informer_test.go:174-185` 只等待回调记录出现：

```go
return kinds == 1
```

随后立即检查版本：

```go
if in.LastResourceVersion() != 6 {
    t.Errorf("LastResourceVersion = %d, want 6", in.LastResourceVersion())
}
```

`internal/informer/informer_test.go:34-38,46-52` 中，`OnUpdate` 和 `snapshot` 使用同一把 `r.mu`，因此测试可以安全地观察到回调记录。

但 `internal/informer/informer.go:272-285` 的执行顺序为：

```go
in.cache.upsert(key, ev.Object)
in.dispatchUpdate(key, old, ev.Object)
```

回调返回后才执行：

```go
in.mu.Lock()
if ev.ResourceVersion > in.lastRV {
    in.lastRV = ev.ResourceVersion
}
in.mu.Unlock()
```

`LastResourceVersion()` 在 `informer.go:193-198` 使用另一把锁 `in.mu`。记录器释放 `r.mu` 无法保证后续版本写入已经完成。

这是异步断言的同步缺口。即使所有内存访问都按照程序顺序执行，仍然存在上述交错。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/1000 |
| Controlled timing | 0/1 |
| Controlled timing | 1/1 |
| Controlled timing | 5/5 |
| Controlled timing | 5/5 |

**复现脚本**：[test_bugCR-D-54_last_rv.py](../../repro/test_bugCR-D-54_last_rv.py)

- 源码版本 `6fea1fa65e7a4ecaca336882e87a257c4098cd61`
- Go 1.27.4 linux/amd64，`-race`，`GOMAXPROCS=4`
- GDB 15.2，non-stop 模式
- 使用仓库原始测试、事件和回调实现，未修改源码或注入状态。
- 在共享工作树之外通过符号链接构建测试程序，使用 `go test -c -race -mod=readonly -buildvcs=false`。
- 在 `Modified` 回调返回后、`informer.go:281` 获取版本锁之前暂停 informer 100ms，允许测试协程继续运行。

**实际执行命令**

```bash
cd <specular-output>/confirmation/CR-D-54
export LC_ALL=C
timeout -k 10s 5m python3 ../../repro/test_bugCR-D-54_last_rv.py ../shared-worktree --mode baseline --count 1000 < /dev/null > level0.log 2>&1
timeout -k 10s 5m python3 ../../repro/test_bugCR-D-54_last_rv.py ../shared-worktree --mode timed --count 5 < /dev/null > timed-4.log 2>&1
timeout -k 10s 5m python3 ../../repro/test_bugCR-D-54_last_rv.py ../shared-worktree --mode control --count 5 < /dev/null > control-2.log 2>&1
```

**关键原始输出**，摘自 `timed-4.log` 第一轮：

```text
=== RUN   TestWatchEventsUpdateCache
hit informer.go:281 #1 lastRV=1
hit informer.go:275 #1 lastRV=5
hit informer.go:281 #2 lastRV=5
pause 100ms
    informer_test.go:184: LastResourceVersion = 5, want 6
resume
hit informer.go:281 #3 lastRV=5
hit informer.go:281 #4 lastRV=6
--- FAIL: TestWatchEventsUpdateCache (0.11s)
FAIL
[Inferior 1 (process 7420) exited with code 01]
exit=1
```

该批汇总：

```text
Controlled timing: 5/5
```

预期测试等待版本推进后通过。实际测试在暂停期间报告错误，恢复执行后已观察到 `lastRV=6`，最终仍退出失败。

脚本成功退出表示复现结果符合校验条件。原始 Go 测试子进程的实际退出码为 1。

**负对照**

将相同的 100ms 暂停移到 `informer.go:275` 的回调执行之前，并将后续观察点移至删除路径。五次测试全部通过：

```text
--- PASS: TestWatchEventsUpdateCache (0.11s)
PASS
[Inferior 1 (process 6541) exited normally]
exit=0
Before callback control: 0/5
```

该结果支持触发条件位于回调记录可见与版本写入完成之间。

### Suggested fix

仅修改 `internal/informer/informer_test.go:181-185`，让原有 `waitFor` 同时等待回调次数和资源版本满足预期：

```go
return kinds == 1 && in.LastResourceVersion() == 6
```

移除后面独立的单次版本检查，保留现有三秒超时和后续删除事件顺序。

这样既能检测版本始终未推进的异常，也允许正常事件处理完成。无需调整生产 informer 的回调顺序。

该修复为建议，尚未实施或验证。

**Reproduction test** · last_rv.py (`repro/test_bugCR-D-54_last_rv.py`)

## Bug 34: 控制器在读取和提交之间更新 ReplicaSet 状态时，TestScaleDown 因版本冲突偶发失败

**Prior report** · Partly reported

**Location**: internal/controller/replicaset_test.go:149-168

### Impact

`TestScaleDown` 会因正常的并发状态更新而失败，测试进程返回退出码 1。缩容目标未写入，后续 Pod 删除及保留对象的断言均未执行。

**已在原始测试中复现。** 调整 Go 运行时调度后，200 次独立运行中有 39 次因该冲突失败，另一次验证中有 3/20 次复现。

影响范围是测试稳定性。存储层正确拒绝了过期版本，没有观察到存储数据损坏。

### Trigger scenario

使用默认单 worker 控制器、真实 API Server 和两个 informer。

1. 测试创建 `default/web`，期望副本数为 4，ReplicaSet 版本为 2。
2. 控制器创建四个 Pod，测试通过 `api.List` 观察到数量达到 4。
3. 测试执行 `api.Get`，读取版本 2。
4. 控制器执行 `UpdateStatus`，将 ReplicaSet 版本推进至 7。
5. 测试使用版本 2 提交 `Spec.Replicas=2`，收到 `ErrConflict`，随后执行 `t.Fatalf`。

### Root cause

`internal/controller/replicaset_test.go:149` 只等待 Pod 数量达到 4。Pod 已进入存储时，控制器仍可能等待 informer 完成事件处理及状态同步。

- `replicaset.go:378-396` 在观察到副本数量变化后写入状态。
- `apiserver.go:120-159` 的普通更新与状态更新共享同一对象版本。
- `store.go:167-168` 拒绝过期的条件更新。
- `replicaset_test.go:155-168` 虽然定义了重新读取并提交的闭包，但只调用一次，遇到冲突立即失败。

控制器自身的重排队机制只能重试控制器的操作，无法重放测试端未成功提交的缩容请求。

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/3000 |
| Controlled timing | 0/4 |
| Controlled timing | 39/200 |
| Controlled timing | 3/20 |

复现脚本为 [test_bugCR-D-55_scale_down.py](../../../../repro/test_bugCR-D-55_scale_down.py)。

使用 Go 1.27.4、Linux amd64、`-race`，在外部临时目录链接原始 Go 文件并编译运行。未修改源码，未注入状态。

实际执行命令如下。

```bash
cd <specular-output>/confirmation/CR-D-55

timeout -k 10s 5m ../../repro/test_bugCR-D-55_scale_down.py ../shared-worktree --count 3000 < /dev/null > original.log 2>&1

GOMAXPROCS=4 GOMEMLIMIT=1MiB timeout -k 10s 5m ../../repro/test_bugCR-D-55_scale_down.py ../shared-worktree --count 1500 < /dev/null > gc.log 2>&1

GOMAXPROCS=4 GOMEMLIMIT=1MiB GORACE=atexit_sleep_ms=0 timeout -k 10s 5m ../../repro/test_bugCR-D-55_scale_down.py ../shared-worktree --isolated --count 200 < /dev/null > isolated.log 2>&1

timeout -k 10s 30s ../../repro/test_bugCR-D-55_scale_down.py ../shared-worktree --count 200 --recount isolated.log < /dev/null > recount.log 2>&1

GOMAXPROCS=4 GOMEMLIMIT=1MiB timeout -k 10s 5m ../../repro/test_bugCR-D-55_scale_down.py ../shared-worktree --isolated --count 20 < /dev/null > verify.log 2>&1
```

**决定性输出**，摘自 `verify.log:143-155`。

```text
trial=6 exit=1
=== RUN   TestScaleDown
    replicaset_test.go:66: rs default/web: created pod web-0

    replicaset_test.go:66: rs default/web: created pod web-1

    replicaset_test.go:66: rs default/web: created pod web-2

    replicaset_test.go:66: rs default/web: created pod web-3

    replicaset_test.go:167: scale down: store: conflict, resourceVersion is stale: got 2, current is 7
--- FAIL: TestScaleDown (0.02s)
FAIL
```

200 次独立运行的复核结果如下。

```text
versions: {'2->7': 36, '7->8': 2, '2->8': 1}
trials=200 passed=147 scale_down_conflicts=39 other=14
```

恢复默认 `GORACE` 后再次验证。

```text
versions: {'2->7': 3}
trials=20 passed=11 scale_down_conflicts=3 other=6
```

预期行为是遇到版本冲突后重新读取对象并提交缩容，最终检查剩余两个 Pod。实际行为是在第一次冲突时终止测试。

### Suggested fix

在 `replicaset_test.go:166-168` 复用现有 `waitFor` 和 `scaleDown` 闭包，针对 `errors.Is(err, apiserver.ErrConflict)` 执行有界重试。每次重试重新读取 ReplicaSet 并设置目标副本数，其他错误立即失败。

保留存储层版本检查和原有缩容结果断言。

本次仅完成确认与复现，未实施或验证修复。

**Reproduction test** · scale_down.py (`repro/test_bugCR-D-55_scale_down.py`)
