# AGENTS.md — labs/async-io（Tier 3 异步 I/O：io_uring 与 kqueue）

先读根 `RULES.md` 与 `AGENTS.md`。改动服务端实验前必读 [server/AGENTS.md](server/AGENTS.md)。

## 定位与前置条件

- 两层独立 C++20 异步 I/O 实验：`uring/`（Linux `io_uring` 协程封装）与 `server/`（`io_uring` / macOS `kqueue` 双后端服务端），共享 `common/` 测量辅助，不互相链接。
- **宿主要求**：`uring/` 需 Linux 内核支持 `io_uring` 与 `liburing`；`server/` 可在 macOS（`kqueue`）或 Linux（`io_uring`）构建。

## 硬性不变量

1. **离线且仅绑 loopback**：测试与压测默认绑定 `127.0.0.1` 随机端口，禁止依赖外网或固定公网端口。
2. **诚实汇报平台差异**：Linux `io_uring` 与 macOS `kqueue` 不可互替验证；无法在当前宿主构建的后端须明确标注 `skipped`/`blocked`。
3. **产物隔离**：编译输出、基准结果写入 `build/` 或 `.local/`，不得提交二进制或大体积压测日志。

## 验证命令

```bash
python3 tools/lab.py doctor async-io
python3 tools/lab.py test async-io
```

## 已知陷阱

- 容器或受限沙箱的 seccomp 策略可能禁用 `io_uring_setup` 系统调用，遇到 `EPERM`/`ENOSYS` 属于宿主限制而非代码回归，须如实报告。
