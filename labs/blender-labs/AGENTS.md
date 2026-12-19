# AGENTS.md — labs/blender-labs（Tier 3 Blender 5.x 渲染与脚本实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录涵盖 Blender 内核架构剖析与程序化 3D 渲染双闭环实验。

## 定位与前置条件

- `01-gyroscope/`（Cycles Metal 陀螺仪）与 `02-sun-earth-moon/`（EEVEE 日-地-月）复用 `common/` 与 `scripts/`；架构文档见 `ARCHITECTURE.md` 与 `LLM_WORKFLOW.md`。
- **宿主要求**：离线单测只需 Python 3.11+ 标准库；真实渲染需要本机安装 Blender 5.x（Apple Silicon Metal / Linux / Windows）。

## 硬性不变量

1. **离线单测与真机渲染解耦**：`make -C labs/blender-labs test` 必须在无 Blender GUI、无网络环境下通过，验证纯几何/参数/脚本生成逻辑。
2. **媒体产物绝不入库**：渲染图片、视频、`.blend` 缓存一律写入 `.local/`（被 `.gitignore` 忽略），严禁提交二进制媒体文件。
3. **LLM 协同显式触发**：不得在默认 `doctor` 或 `test` 中读取 `$HOME/.env` 或调用在线模型。

## 验证命令

```bash
python3 tools/lab.py test blender-labs
python3 tools/lab.py doctor blender-labs
python3 tools/lab.py lint blender-labs
```

## 已知陷阱

- 不同 Blender 小版本对 EEVEE Next / Cycles 设备枚举属性名可能调整，新增场景脚本须先通过 `doctor` / `doctor-eevee` 校验 API 存在性。
