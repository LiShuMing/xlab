# AGENTS.md — labs/interpreter（Tier 2 解释器与 LLVM JIT 三路对照）

先读根 `RULES.md` 与 `AGENTS.md`。本目录包含三条互不依赖的执行路线：树遍历、自举解释器与 LLVM JIT。

## 子目录边界

| 目录 | 路线 | 构建与验证 |
| --- | --- | --- |
| `tree-walk/` | C++ AST 树遍历解释器 | CMake / `build.sh` |
| `self-hosting/` | C 自举解释器（`xc.c` / `xc-tutor.c`） | `make -C labs/interpreter/self-hosting test` |
| `jit/` | C++ + LLVM 后端 JIT | CMake（需本机 LLVM 开发头文件） |

## 硬性不变量

1. **三路完全隔离**：`tree-walk/`、`self-hosting/`、`jit/` 之间不互相 include 或链接；删掉任意两路其余仍可独立构建运行。
2. **离线零网络**：所有构建、示例与测试完全离线，不下载外部工具链或第三方库。
3. **构建产物隔离**：编译输出放独立构建目录或 `.local/`，不得提交二进制或 `.o` 文件。

## 验证命令

```bash
python3 tools/lab.py test interpreter
```

## 已知陷阱

- `jit/` 依赖宿主 LLVM 版本 API（不同 LLVM 主版本 IRBuilder/ORC JIT 接口有差异），升级或修改前先核对 `jit/CMakeLists.txt` 与宿主 `llvm-config --version`。
