# Blender 底层实现原理剖析（系统工程视角）

从软件架构看，Blender 并不是传统意义上“画图 + 调 OpenGL 的桌面客户端”，而是一个**以 C/C++ 实现的内存型 3D 数据库 + 增量 DAG 求值引擎 + 多后端渲染/仿真管线**，上层 UI 布局、插件与自动化能力统一挂在嵌入式 CPython（`bpy`）之上。

理解这套分层后，用脚本写 3D、调优渲染性能、或设计 LLM 交互协议都会顺理成章。

---

## 1. 整体分层架构

```text
  用户操作 (GUI)  /  自动化脚本 (bpy)  /  动画曲线 (F-Curve / Driver)
                         │
                         │  (全部统一通过 RNA 反射层读写，带边界校验 / Notifier / Undo)
                         ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │  Main 内存数据库：ID Data-Blocks (引用计数) + SDNA 自描述 Schema      │
  │                    ◄══════════►  .blend 二进制结构 dump              │
  └──────────────────────┬──────────────────────────────────────────────┘
                         │  (只读快照 / Copy-on-Write 隔离原始数据与求值数据)
                         ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │  Depsgraph (细粒度依赖 DAG + TBB 多线程增量求值)                       │
  │    ├── 变换与约束 (Parent / TrackTo / CopyLocation)                  │
  │    ├── 几何求值 (Modifiers / Geometry Nodes 向量化 Field)             │
  │    └── 物理仿真 (Rigid Body Bullet / Cloth / Fluid)                  │
  └──────────────────────┬──────────────────────────────────────────────┘
                         │  (Evaluated 场景快照)
            ┌────────────┴────────────┐
            ▼                         ▼
    Cycles (物理路径追踪)       EEVEE (实时光栅化引擎)
    BVH + Wavefront 队列       Metal / Vulkan 图形管线
    Metal / CUDA / CPU         屏幕空间光追 + 虚拟阴影图
            └────────────┬────────────┘
                         ▼
         Compositor (节点后期) / VSE (多轨剪辑) ──► 内嵌 FFmpeg 封装 MP4
```

---

## 2. 数据层：`Main`、`ID Data-Blocks`、`SDNA` 与 `RNA`

这是 Blender 最具“数据库内核”气质的设计，也是它运行快、跨版本兼容性极强且全功能可脚本化的根源。

### 2.1 `Main` 内存数据库与 ID 数据块
- 场景中的所有核心实体——`Object`、`Mesh`、`Material`、`Camera`、`Light`、`Image`、`World`、`Action`、`Scene`——本质上都是继承自统一头结构 `ID` 的**数据块（Data-Block）**，全部登记在名为 `Main`（对应 Python 中的 `bpy.data`）的内存集合里。
- 数据块之间通过带引用计数（`users`）的指针互联：100 个物体可以共享同一份 `Mesh` 或 `Material`（类似共享指针与零拷贝实例化），只有当引用计数归零且未设置 Fake User 时才会在存盘/清理阶段被回收。

### 2.2 SDNA（Structure DNA）：自描述二进制持久化
- **编译期元信息生成**：构建 Blender 时，工具 `makesdna` 会解析核心 C/C++ 头文件里的结构体定义，生成每个结构体的字段名、类型、数组维度、字节大小与偏移表（即 **SDNA**）。
- **存盘机制**：保存 `.blend` 时，Blender 几乎直接把内存中的 `ID` 结构体按块（`BHead` + 原始内存字节）顺序写入磁盘，并在文件尾部附上当前版本的 **SDNA 表**。
- **跨版本读写**：加载 `.blend` 时，Blender 将文件内的旧 SDNA 与当前运行程序的 SDNA 做字段级对齐（按名称匹配字段、自动处理指针宽度 32/64 位、字节序转换、新增字段补默认值、删除字段忽略），再经版本补丁函数（`do_versions`）修正语义变更。
- **工程收益**：几乎接近 `memcpy` 的极速持久化，同时十年之前的 `.blend` 仍可被新版直接打开。

### 2.3 RNA：统一运行时反射与数据访问契约
- 编译期工具 `makesrna` 在底层 DNA 结构体之上生成一层强类型反射包装 **RNA**，统一定义每个属性的合法范围、读写回调、依赖图脏标记（`DEG_id_tag_update`）以及 UI 通知事件。
- **一处定义、四处复用**：GUI 面板控件、动画关键帧系统、撤销栈（Undo）以及 Python `bpy` API 全部经由 RNA 操作底层数据。
- 这正是 Blender 极其适合与 LLM / 自动化脚本协同的底层原因：**你在界面里能拖动或勾选的任何参数，理论上都天然对应一条稳定的 RNA 属性路径，可直接写代码或打关键帧。**

---

## 3. 几何与求值层：`Mesh` / `BMesh`、`Geometry Nodes` 与 `Depsgraph`

### 3.1 读写分离的双几何表示
Blender 对同一网格在不同工作模式采用两种截然不同的内存数据结构：

| 模式 | 数据结构 | 内存布局与优势 | 典型用途 |
| --- | --- | --- | --- |
| **Object / 渲染态** | `Mesh`（CustomData / Attribute） | **SoA（Structure of Arrays）** 连续数组：顶点坐标、面索引、UV、法线、颜色等属性分列存放，缓存局部性极佳，适合 SIMD、多线程与直接上传 GPU 缓冲 | 视口渲染、修改器管线、Cycles/EEVEE 场景同步、Geometry Nodes |
| **Edit / 交互建模态** | `BMesh`（Radial Edge） | 非流形拓扑图结构（支持任意 N-gon 多边形，维护顶点-边-环-面邻接指针），局部增删点边面代价接近 $O(1)$ | 交互挤出、倒角、环切、布尔切割、`bmesh` Python 拓扑建模 |

进出 Edit Mode 时在两者间转换——典型的“OLAP 列存读优化 vs OLTP 图拓扑写优化”分离思想。

### 3.2 `Depsgraph`（依赖图）与 Copy-on-Write 求值
3D 场景充满隐式依赖：父子层级变换、约束（如本实验室实验 02 的 `COPY_LOCATION` 和 `TRACK_TO`）、骨骼蒙皮、修改器栈、驱动表达式、粒子与刚体物理。

- **原始态 vs 求值态隔离**：用户与脚本写入的是 `Original` 数据块；`Depsgraph` 为当前视图层/渲染任务维护一张细粒度 DAG，并对每个受影响对象克隆出独立的 `Evaluated` 副本（**Copy-on-Write**）。
- **增量多线程调度**：当时间轴推进一帧或某个参数变更时，仅对脏节点下游子图做并行求值（底层使用 Intel TBB），既保证交互视口高帧率，又让渲染引擎与脚本自省（`obj.evaluated_get(depsgraph)`）拿到一致的无竞态快照。

### 3.3 `Geometry Nodes`：向量化字段（Field）执行引擎
Geometry Nodes 并非逐顶点解释执行，而是将节点图编译为**基于连续数组切片（Span/IndexMask）的向量化数据流**。其中的 `Field`（场）是一种惰性求值表达式树，直到汇入某个消费几何上下文的节点（如 `Set Position`）时才按块批量求值——思想与现代列式数据库执行引擎的延迟物化（Late Materialization）和向量化表达式求值高度同源。

---

## 4. 双渲染引擎：`Cycles` vs `EEVEE`

Blender 同时内置两种互补的渲染器，对应本实验室的两个实测实验：

| 维度 | Cycles（实验 01：陀螺仪） | EEVEE（实验 02：日-地-月） |
| --- | --- | --- |
| **核心算法** | **物理级路径追踪（Path Tracing）**：对渲染方程做蒙特卡洛积分，光线在 BVH 中求交，按材质 BSDF 弹射采样 | **实时光栅化 + 混合光线近似**：现代 GPU 光栅化管线 + 屏幕空间光追（SSRT）+ 虚拟阴影图（VSM） |
| **工程架构** | **Wavefront Path Tracing**：将求交、着色、阴影测试拆分到独立队列分批调度，大幅缓解 GPU 线程束发散 | 基于统一 GPU 后端抽象层（macOS 走 **Metal**，Linux/Win 走 Vulkan/OpenGL） |
| **物理真实度** | 极高：精确折射/焦散/多跳全局光照/物理景深，配 OpenImageDenoise 降噪 | 良好：直接光照、自发光、透明混合与行星晨昏线极清晰；复杂玻璃多跳折射弱于 Cycles |
| **单帧耗时（M2 Pro 实测）** | 1280×720 64-sample 约 **11.9s**（关闭专用内核重编）；960×540 16-sample 约 **3.5s** | 1280×720 32-sample 仅 **0.71s**（实时视口 60fps 流畅拖动） |
| **最佳场景** | 产品写实静帧、玻璃/金属/复杂反光终稿出片 | 交互式演示、科普动画、物理预演、快速多轮迭代 |

---

## 5. 跨平台 UI、颜色管理与视频流水线

- **GHOST 与 GPU 自绘 UI**：底层通过 `GHOST` 抽象各操作系统窗口与输入事件；所有面板、节点编辑器与时间轴均由 GPU 直接绘制，不依赖 Qt/AppKit 原生控件，从而与 3D 视口实现零拷贝融合。
- **AgX 色彩管理**：Blender 5.x 默认使用 **AgX** 视图变换（取代老版 Filmic），高亮度像素会自然向柔和去饱和高光滚落，避免传统 sRGB 过曝色偏。实践中需注意：**极高的 `Emission Strength`（如 `> 6~10`）在 AgX 下会发白去饱和**——本实验室在实验 01（晶核/青色光环）与实验 02（太阳纹理/红蓝旗帜）中均通过下调自发光强度（至 `1.8~4.2`）显著提升了色彩层次。
- **视频封装**：时间轴逐帧触发 Depsgraph 求值 → 渲染器出帧 → 可选经由 Compositor（后期合成）或 VSE（音视频剪辑）→ 由内嵌 **FFmpeg** 直接编码为 H.264 MP4。

---

## 6. Blender 5.3 + macOS Apple Silicon 实测踩坑记录

在本机（macOS 14.8.9 + Apple M2 Pro + Blender 5.3.1）跑通实验 01/02 时验证到的 4 个高价值工程细节：

1. **Cycles Metal 默认内核优化导致无头启动慢 13 倍**：
   - Blender 5.3.1 的 `cycles.preferences.kernel_optimization_level` 默认为 `'FULL'`，每次独立启动 `blender --background` 若遇到新着色器组合会触发 `MTLCompilerService` 重编译专用内核，导致实验 01 首帧耗时 **156.5s**。
   - 在脚本中显式设置 `prefs.kernel_optimization_level = 'OFF'` 使用预编译通用 Metal 内核后，同画质 1280×720 64-sample 单帧骤降至 **11.9s**（**13× 加速**），非常适合脚本化与 LLM 多轮迭代。
2. **Blender 5.x 移除旧版 `action.fcurves`**：
   - 5.x 全面启用 Slotted Actions，`hasattr(action, 'fcurves')` 为 `False`；修改关键帧插值（如循环动画必备的 `'LINEAR'`）必须遍历 `action.layers -> strips -> channelbag(anim.action_slot).fcurves`（已封装在 `common/bpy_helpers.py`）。
3. **视频输出新增 `media_type`**：
   - Blender 5.x 中设置 MP4 输出需先设 `scene.render.image_settings.media_type = 'VIDEO'`（对应 `file_format = 'FFMPEG'`），静帧输出切回 `media_type = 'IMAGE'`。
4. **`Material.use_nodes` 已进入弃用周期**：
   - 新建材质默认已启用节点树，不再需要显式写 `mat.use_nodes = True`（5.3 会产生预计 6.0 移除的 `DeprecationWarning`）。

---

## 7. 延伸源码阅读入口（官方仓库 `blender/blender`）

如果想按上述架构直接读 C/C++ 源码，优先看以下目录：
- `source/blender/makesdna/` & `makesrna/`：SDNA 序列化与 RNA 反射代码生成器
- `source/blender/blenkernel/`：`Main` 数据库、`ID` 生命周期与各数据块核心逻辑
- `source/blender/bmesh/`：Radial Edge 拓扑建模内核
- `source/blender/depsgraph/`：依赖图构建、关系追踪与 CoW 增量求值
- `source/blender/nodes/geometry/`：Geometry Nodes 节点与向量化 Field 执行
- `intern/cycles/`：Wavefront Path Tracing、BVH 与 Metal/CUDA 设备后端
- `source/blender/draw/engines/eevee/`：现代 EEVEE 实时渲染管线
