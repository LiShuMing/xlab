# blender-labs —— 3D 渲染引擎原理、程序化脚本与 LLM 协同实验台

前置条件：macOS（Apple Silicon Metal GPU 加速）/ Linux / Windows，安装 Blender 5.x（本机验证基线：**Blender 5.3.1** + 内置 **Python 3.13.13** + **Apple M2 Pro 16-core Metal GPU**）。无需外部 pip 依赖：实验脚本直接运行在 Blender 内置 CPython 中，离线单测仅依赖宿主机 Python 标准库。

本实验室从**系统工程与 AI Agent 协同**视角切入 Blender，回答三个核心问题：
1. **Blender 底层是如何实现的？**（内存型 3D 数据库 `Main/SDNA/RNA`、双几何拓扑、Depsgraph CoW 求值与双渲染引擎）→ 见 [ARCHITECTURE.md](ARCHITECTURE.md)
2. **工程师（以及带一年级小朋友做科普/亲子创作的家长）如何高效学习 Blender？**（抓 80% 自动化/原理主干、砍掉手工美术苦力）→ 见 [LEARNING_PATH.md](LEARNING_PATH.md)
3. **LLM 如何与 Blender 配合才能真正好用、不翻车？**（四大交互范式权衡、空间自省 + 多模态视觉审片双闭环与最小 Tool 协议设计）→ 见 [LLM_WORKFLOW.md](LLM_WORKFLOW.md)

---

## 快速开始

```bash
# macOS 安装 Blender（若尚未安装）
brew install --cask blender

cd labs/blender-labs
make doctor           # 核对 Blender 版本、内置 Python、Metal/CUDA 设备与 5.x API
make doctor-eevee     # 附带跑一次极简无头 EEVEE 渲染烟雾测试
make test             # 运行离线单测（检查脚本语法、隔离规范与可选 Blender 烟雾校验）

# 实验 01：三轴精密陀螺仪（Cycles Metal 路径追踪 + PBR 金属/折射玻璃）
make preview-01       # 生成 .local/01-gyroscope/ 下的 .blend、720p 预览 PNG 与空间自省 JSON
make video-01         # 渲染 4 秒无缝循环 MP4（960x540 @ 24fps, 96 帧）
make open-01          # 在 macOS Blender GUI 中打开工程文件

# 实验 02：日-地-月 3D 光影运转模型（EEVEE 实时渲染 + 一年级亲子天文科普）
make preview-02       # 生成 .local/02-sun-earth-moon/ 下的互动 .blend、双视角 PNG 与自省 JSON
make video-02         # 渲染 6 秒双机位 720p 循环 MP4（地月昼夜月相特写 + 太阳系全景）
make open-02          # 在 Blender GUI 打开，按空格键即可实时播放并 360° 旋转讲解
```

---

## 实验清单

| 实验目录 | 主题 | 渲染引擎 | 核心机制与实测结论 | 入口 |
| --- | --- | --- | --- | --- |
| [`01-gyroscope/`](01-gyroscope/) | 三轴精密陀螺仪（影棚级 PBR 展示） | Cycles (Metal GPU) | 嵌套层级刚体运动、PBR 拉丝金属/彩虹薄膜/折射玻璃、AgX 色彩管理；实测关闭 Metal `kernel_optimization_level`（`FULL` → `OFF`）后单帧 720p 64-sample 从 **156.5s → 11.9s（13× 加速）** | [README](01-gyroscope/README.md) |
| [`02-sun-earth-moon/`](02-sun-earth-moon/) | 日-地-月 3D 光影运转模型（亲子科普） | EEVEE (Metal 实时) | `COPY_LOCATION` 保持地轴 23.4° 惯性空间平行（真实四季）、中心点光源 + 屏蔽太阳自阴影投射清晰晨昏线、地球放缩防月全食误蚀、红蓝昼夜小旗 + 环形山月相；720p 单帧 **0.71s** | [README](02-sun-earth-moon/README.md) |

### 后续演进方向（规划中）

- `03-domino-physics/`：Rigid Body 刚体物理引擎实验（程序化按姓名/图案排布彩色多米诺骨牌 + 弹珠连锁机关，兼顾物理仿真参数调优与亲子互动）。
- `04-geometry-nodes/`：Geometry Nodes 向量化 Field 节点图（代码生成节点网络、参数化建筑/数据结构 3D 可视化）。
- `05-mcp-bridge/`：轻量本地 Blender Bridge / 最小 6 原语控制面（将 [LLM_WORKFLOW.md](LLM_WORKFLOW.md) 中的声明式脚本 + 空间自省 + GUI 回读闭环工程化落地）。

---

## 目录结构

```text
labs/blender-labs/
├── README.md                    # 本文件：总览、快速开始与实验清单
├── ARCHITECTURE.md              # Blender 底层原理剖析（Main/SDNA/RNA、BMesh、Depsgraph、Cycles/EEVEE）
├── LEARNING_PATH.md             # 工程师 + 亲子科普双轨分阶段学习路径
├── LLM_WORKFLOW.md              # LLM 与 Blender 协同交互范式分析与双闭环架构设计
├── Makefile                     # 统一调度入口（doctor / preview-* / video-* / open-* / test / clean）
├── common/
│   ├── __init__.py
│   └── bpy_helpers.py           # Blender 5.x 共享工具：Slotted Action、Metal 配置、AgX、视锥自省 JSON
├── scripts/
│   └── doctor.py                # 本机 Blender / Python / GPU / EEVEE 体检工具
├── 01-gyroscope/
│   ├── README.md
│   └── gyro_demo.py             # 实验 01：三轴精密陀螺仪（Cycles Metal GPU）
├── 02-sun-earth-moon/
│   ├── README.md
│   └── sun_earth_moon.py        # 实验 02：日-地-月 3D 光影运转模型（EEVEE 实时 + 亲子科普）
└── tests/
    └── test_blender_lab.py      # 离线结构与语法单测（含可选 Blender CLI 冒烟校验）
```

---

## 仓库边界与产物约定

- **代码即真相（Code as Source of Truth）**：Git 仅跟踪 `.py`、`.md`、`Makefile` 等纯文本源码，所有生成的 `.blend`、`.png`、`.mp4` 和自检 `.json` 统一落盘到 `.local/`（已纳入根 `.gitignore`），可随时通过 `make preview-*` / `make video-*` 确定性复现。
- **独立隔离**：本 lab 不引用仓库内其他主题或兄弟语言目录，所有共享逻辑仅上提至 `common/`，受 `tools/test_lab_isolation.py` 约束。
