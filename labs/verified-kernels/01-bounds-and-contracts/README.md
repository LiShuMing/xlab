# `01-bounds-and-contracts/` — Phase 1 Rattle 样例与契约审计

本目录存放可直接由自举产出的 `rattle` 编译器编译执行的 `.rt` 样例与契约审计对照代码：

| 样例 | 模式 | 演示重点 |
| --- | --- | --- |
| [bounds_sum/src/main.rt](bounds_sum/src/main.rt) | 原生 Rattle（`#![never_panics]` + `requires`/`ensures` 契约） | 用前置条件约束切片边界、零 panic 累加求校验和，并用 `std::io::write` 直接系统调用输出 |
| [varint_codec/src/main.rt](varint_codec/src/main.rt) | `#![dialect(Rust)]` | 实现存储/列存热点内核 LEB128 无符号 Varint 编解码，执行 7 组边界值（`0..u64::MAX`）往返校验与截断缓冲报错测试 |
| [spec_loophole_demo/src/lib.rt](spec_loophole_demo/src/lib.rt) | 反面教材（审计演示） | 故意包含 `ensures { true }` 空洞契约与 `unsafe extern "C"` / `#[unsafe(no_mangle)]` FFI 边界，用于验证 `lab.py audit --fail-on-warning` 自动拦截 |

## 快速运行

```sh
# 1. 一键编译、执行并审计全部 Phase 1 Rattle 样例（自动复用 PATH / RATTLE_HOME / ~/xwork/rattle）
make -C labs/verified-kernels test-rattle

# 2. 单独运行某一个样例或输出 JSON 统计
python3 labs/verified-kernels/lab.py run-examples --only bounds-sum
python3 labs/verified-kernels/lab.py run-examples --json

# 3. 单独体验契约审计拦截反面教材（预期返回退出码 1）
python3 labs/verified-kernels/lab.py audit \
  --source labs/verified-kernels/01-bounds-and-contracts/spec_loophole_demo/src/lib.rt \
  --fail-on-warning
```
