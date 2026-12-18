# 实验 01：三轴精密陀螺仪（Cycles Metal 路径追踪与 PBR 材质）

本实验用纯 Python（`bpy`）从零构建一个影棚级 3D 精密三轴万向节陀螺仪场景，重点验证四项工程能力：

1. **嵌套空物体枢轴（Empty Pivot）与无缝循环动画**：通过三层父子空物体（`Z 360°` → 局部 `X 360°` → 局部 `Y 720°`）配合对称机械销钉，实现零穿模的三轴刚体联动；利用 Blender 5.x Slotted Action 线性关键帧（帧 `1` 与帧 `N+1` 同态、渲染 `1..N`）保证视频首尾无缝循环。
2. **Cycles 物理级 PBR 材质与三点冷暖布光**：拉丝钛金属、玫瑰金、彩虹薄膜镀层铬（`Thin Film Thickness`）、高折射水晶玻璃罩（`IOR=1.32`）、多面体发光琥珀晶核，以及程序化微粗糙度黑曜石反光地面。
3. **macOS Apple Silicon Metal 性能避坑**：通过 `--kernel-opt` 参数可复现并量化验证 Cycles Metal `kernel_optimization_level='OFF'` 对比默认 `'FULL'` 的启动/渲染耗时差异。
4. **LLM 空间自省闭环**：`preview` 模式自动导出 `scene_report.json`，输出世界包围盒（AABB）与相机视锥裁剪检测，在投入整段视频 GPU 算力前以确定性数据发现构图切边问题。

---

## 前置条件

- Blender 5.x（本机验证基线：`Blender 5.3.1` + 内置 `Python 3.13.13` + `Apple M2 Pro 16-core Metal GPU`；同时自动兼容 CUDA / OPTIX / HIP / ONEAPI / CPU）。
- 所有生成产物默认输出至 `../.local/01-gyroscope/`（已纳入根 `.gitignore`，不进入 Git）。

---

## 运行命令

在 `labs/blender-labs/` 目录执行统一调度入口：

```bash
# 1. 生成 demo_scene.blend + 1280x720 预览 PNG + scene_report.json
make preview-01

# 2. 渲染 4 秒无缝循环 MP4（960x540 @ 24fps, 96 帧, 16 samples + OIDN 降噪）
make video-01

# 3. 在 Blender GUI 中打开工程文件（macOS）
make open-01
```

也可以直接向脚本传自定义参数（如渲染 1080p 或对比 Metal 内核优化模式）：

```bash
blender --background --python 01-gyroscope/gyro_demo.py -- \
  --mode preview --width 1920 --height 1080 --samples 64 --kernel-opt OFF

blender --background --python 01-gyroscope/gyro_demo.py -- \
  --mode video --frames 96 --fps 24 --width 1280 --height 720 --samples 24
```

---

## 场景层级与关键机制

```text
Gyro_Root (垂直微幅正弦悬浮)
├── Glass_Shell (折射水晶玻璃罩, IOR=1.32)
├── Orbit_Tilt (22° / -14° 倾斜轨道面)
│   └── Orbit_Spin (逆向公转 360°)
│       └── Orbit_Node_1..6 (6 颗青色发光 / 镀铬微卫星)
└── Gimbal_Outer_Pivot (绕 Z 轴 360°)
    ├── Outer_Ring (拉丝钛金外环) + Outer_To_Mid_Pin_Neg/Pos
    └── Gimbal_Middle_Pivot (绕局部 X 轴 360°)
        ├── Middle_Ring (拉丝玫瑰金中环) + Mid_To_Inner_Pin_Neg/Pos
        └── Gimbal_Inner_Pivot (绕局部 Y 轴 720°)
            ├── Inner_Ring (彩虹薄膜镀铬内环)
            ├── Energy_Core (平直着色琥珀发光晶核)
            └── Geodesic_Cage (Wireframe 金属几何笼)
```

---

## 实测参考数据（Apple M2 Pro 16-core Metal GPU）

| 测试项 | 分辨率 / 采样 | Metal 内核模式 | 实测耗时 | 关键发现 |
| --- | --- | --- | --- | --- |
| 首帧预览（默认内核） | `1280×720` / `64` | `FULL` | `156.5s` | 无头每次新进程触发 `MTLCompilerService` 重编特化内核 |
| 首帧预览（关闭特化优化） | `1280×720` / `64` | `OFF` | `11.9s` | **13× 加速**，且画质与路径追踪结果一致 |
| 4 秒循环动画（96 帧 MP4） | `960×540` / `16` + OIDN | `OFF` | ~`2.8 min` | 平均 ~`1.7s/帧`，输出 H.264 MP4 约 `1.2 MB` |
