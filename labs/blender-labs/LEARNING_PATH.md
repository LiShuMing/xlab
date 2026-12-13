# Blender 学习路径（工程师视角 + 亲子科普双轨）

面向已有系统/代码工程背景的学习者，学 Blender 最容易踩的坑是**像传统 CG 美术生一样从“背 100 个快捷键、手工拉点建人脸、手展 UV”开始**——投入几十小时却做不出和工作/生活强相关的作品。

本学习路径遵循**二八减法原则**：用代码、物理引擎、程序化节点和 AI 协同拿走 80% 创造力，只学真正产生杠杆的 20% 核心概念。

---

## 1. 减法原则：什么值得深挖，什么不必死磕

| 类别 | 值得投入（80% 杠杆） | 不必死磕（按需查或交给 AI / 资产库） |
| --- | --- | --- |
| **交互与操作** | 视口导航（缩放/旋转/平移）、相机视角切换（`0`）、空格播动画、Outliner 对象树、关键帧时间轴 | 上百个手工多边形建模快捷键、雕刻笔刷手感 |
| **数据与脚本** | `bpy.data` / `bpy.context`、父子层级与 Empty 枢轴、约束（`TRACK_TO` / `COPY_LOCATION`）、Slotted Action 关键帧、无头 CLI | 死背旧版 Blender 2.8/3.x 过时 `bpy.ops` 写法 |
| **材质与光影** | Principled BSDF 核心参数（Metallic/Roughness/Transmission/Emission）、三点布光、AgX 曝光直觉、程序化 Noise/Voronoi 节点 | 手工拆复杂角色 UV 贴图、手绘 4K 皮肤纹理 |
| **高级玩法** | Geometry Nodes 思路、Rigid Body 刚体物理、STL 3D 打印导出、EEVEE vs Cycles 选型与 Metal 加速 | 复杂人体写实骨骼蒙皮（Rigging）、毛发动力学、重度合成调色 |

---

## 2. 工程师主线：4 阶段递进路线

### Stage 1：数据模型、坐标系与 `bpy` 自动化闭环（1～2 天）
- **核心目标**：建立“3D 场景 = 可复现代码”的心智模型，跑通无头构建 → 预览 → 验收 → 出片。
- **必懂概念**：
  - 右手坐标系（Z 轴朝上）、欧拉角 vs 四元数、Empty 空物体作为旋转枢轴（避免父子旋转耦合与万向锁）；
  - `bpy.data`（持久化数据库）与 `bpy.context`（当前状态）、约束系统（`TRACK_TO`、`COPY_LOCATION`）；
  - 无头模式 `blender --background --python script.py -- <args>`。
- **对应实验**：
  - 通读并修改 [`01-gyroscope/gyro_demo.py`](01-gyroscope/gyro_demo.py)（观察嵌套枢轴如何构造三轴万向节）；
  - 通读并修改 [`02-sun-earth-moon/sun_earth_moon.py`](02-sun-earth-moon/sun_earth_moon.py)（体会 `COPY_LOCATION` 如何在公转中保持地轴惯性方向不变）。
- **验收标准**：能改脚本参数独立重渲一版不同配色、不同镜头轨道的新视频。

### Stage 2：光影、PBR 材质节点与双渲染引擎调优（2～3 天）
- **核心目标**：摆脱“塑料感”和“过曝发白”，理解渲染画质与渲染耗时的定量权衡。
- **必懂概念**：
  - Principled BSDF 物理直觉（金属 `Metallic=1` 控制镜面色，非金属看 `Base Color` + `Roughness`；玻璃看 `Transmission` + `IOR`）；
  - 程序化纹理（`TexCoord` → `Noise`/`Voronoi` → `ColorRamp`/`MapRange` → `Roughness`/`Bump`/`Base Color`），无需外挂贴图即可做出拉丝金属、海洋大陆、月球环形山；
  - **AgX** 视图变换与曝光控制（避免高自发光被压白）；
  - **EEVEE 实时迭代 vs Cycles 路径追踪终稿**，以及 macOS Metal `kernel_optimization_level` 调优。
- **动手练习**：
  - 在 `01-gyroscope` 中对比 `samples=16 / 64 / 128` 与 `kernel_opt=OFF / FULL` 的耗时与画质；
  - 在 `02-sun-earth-moon` 中尝试切换 `earth.visible_shadow = True / False`，亲眼观察比例模型下的“人工月全食”现象。

### Stage 3：物理仿真、程序化节点与虚实结合（1 周）
- **核心目标**：让物理引擎和节点图帮你“自动生成复杂运动与复杂几何”，而不是手 K 上百个关键帧。
- **必懂概念**：
  - **Rigid Body（刚体物理）**：主动体（Active）vs 被动体（Passive）、质量/摩擦/弹性、物理烘焙（Bake）；
  - **Geometry Nodes**：把建模变成“实例化 + 属性计算 + 条件过滤”的函数式/向量化流水线；
  - **3D 打印导出**：保证网格水密（Manifold）、合适壁厚、单位设为毫米并导出 `.stl`。
- **动手练习（后续可沉淀为实验 03/04）**：
  - 写一个 80 行 `bpy` 脚本，按字母点阵自动生成 200 块彩色多米诺骨牌并用一颗钢球推倒；
  - 设计一个带定制文字浮雕的钥匙扣/书包挂牌，导出 `.stl` 检查尺寸并实际 3D 打印。

### Stage 4：LLM 协同工作流与工程化资产管线（持续演进）
- **核心目标**：将 Blender 接入 AI Coding Agent / MCP 工作流，建立“声明式脚本 + 空间自省 + 视觉审片 + 外部 AI 3D 资产编排”的完整生产力闭环。
- **必懂概念**：
  - 混合管线分工：AI 文生/图生 3D 模型（`.glb`/`.fbx`）负责复杂有机体，Blender + `bpy` 负责场景编排、统一尺度、打光运镜与出片；
  - 场景空间自省（AABB + 相机视锥投影检测）+ 多模态看图迭代；
  - 实时 MCP 联动与 GUI 手调参数回写代码。
- **延伸阅读**：详见 [LLM_WORKFLOW.md](LLM_WORKFLOW.md)。

---

## 3. 亲子科普实战轨（面向一年级 / 6～7 岁小朋友）

带低龄小朋友玩 Blender 的核心原则不是“教他用软件”，而是**让孩子当导演和点子王，家长 + AI 当魔法师**，每次控制在 15～20 分钟内完成一个小成果：

| 玩法主题 | 对应一年级认知/兴趣点 | 建议渲染模式 | 互动方式 |
| --- | --- | --- | --- |
| **日-地-月光影模型**（已落地实验 02） | 昼夜交替、月相变化、四季地轴倾斜 | EEVEE 实时视口 | 打开 `.blend` 按空格播/停、拖时间轴手拨昼夜、切换 3 个相机视角、360° 自由旋转 |
| **数一数有几个小正方体** | 一年级数学“立体图形拼搭与遮挡计数” | EEVEE 实时视口 | 先看正面猜总数 → 鼠标旋转验证 → 一键“爆炸拆开”数清楚 |
| **专属名字多米诺骨牌** | 因果连锁反应、重力与动量直觉 | EEVEE + Rigid Body | 孩子选颜色和排列形状，按空格键“发球推倒”，反复改球重/斜坡角度重玩 |
| **涂鸦复活 & 睡前小电影** | 想象力表达、古诗/故事理解 | AI 图生 3D + EEVEE | 孩子纸上画怪兽/火箭 → 生成 3D 模型进场景 → 录孩子自己配音合成 10 秒小短片 |
| **专属 3D 打印书包挂牌** | 从数字模型到物理实物的创造闭环 | 导出 `.stl` | 一起在屏幕上调大小和名字浮雕 → 在线 3D 打印寄到家 |

---

## 4. 权威文档与高信噪比参考

- **官方 Python API 手册**：<https://docs.blender.org/api/current/>（查阅 RNA 属性与版本变更的第一权威来源，写脚本前优先以本机实测探测为准）
- **Blender 官方用户手册**：<https://docs.blender.org/manual/en/latest/>（重点读 *Rendering → Cycles / EEVEE*、*Modeling → Geometry Nodes*、*Physics → Rigid Body*）
- **开源免费资产库（搭配脚本编排）**：
  - **Poly Haven**（<https://polyhaven.com/>）：CC0 免费 HDRI 环境光、PBR 贴图与高质量模型，极其适合与 `bpy` 脚本搭配快速提升画面质感。
- **Blender Developer Docs（内核架构文档）**：<https://developer.blender.org/docs/>（深入了解 SDNA、RNA、Depsgraph、Cycles 与 EEVEE 设计决策）。
