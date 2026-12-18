# 实验 02：日-地-月 3D 光影运转模型（EEVEE 实时渲染 + 亲子天文科普）

本实验面向**实时光栅化渲染（EEVEE）机制验证**与**小学一年级亲子天文科普互动**，用纯 Python（`bpy`）生成一套既可输出双机位 720p 循环视频、又可在 Blender GUI 中 60fps 实时播控的日-地-月 3D 模型。

---

## 核心技术与设计亮点

1. **地轴 23.4° 惯性空间平行（真实四季原理）**：
   - 地球公转枢轴 `Earth_Orbit_Pivot` 带动定位锚点 `Earth_Pos_Marker` 绕太阳公转；
   - `Earth_Inertial_Root` 不直接做公转枢轴的子对象，而是通过 **`COPY_LOCATION` 约束** 仅跟随位置、不继承公转旋转，使 23.4° 倾斜地轴与金色北极箭头始终指向同一宇宙方向（北极星方向）。
2. **多尺度教学模型的光影避坑**：
   - 太阳中心放置主点光源 `Sun_Light`，同时把太阳球体与日冕设 `visible_shadow = False`，避免光源被太阳自身外壳遮挡。
   - 为让孩子看清大陆与红蓝小旗，地球视觉半径按教学比例放大；通过 `earth.visible_shadow = False` 消除“地球放大后阴影锥误挡满月形成人工月全食”的穿帮，同时保留地球自身 100% 锐利的昼夜晨昏线。
3. **全程序化星球材质（零外部贴图）**：
   - 地球：3D 分形 `Noise` 区分深海/浅海/陆地/高原/雪山、`|Z|` 生成两极冰盖、海洋低粗糙度反光 + 陆地哑光、独立漂移云层 + 蓝色 Fresnel 大气辉光；
   - 月球：双层节点组合（`Noise` 月海与高地反照率 + `Voronoi` 环形山凹凸贴图）。
4. **三机位叙事设计**：
   - `Cam_1_Overview`：太阳系俯瞰全景（观察地球公转、地轴平行与月球公转两圈）；
   - `Cam_2_DayNight_Moon`：绑定到公转参考系的特写跟拍机位（太阳在左、地球居中展示昼夜交替与红蓝小旗、月球环绕展现月相变化）；
   - `Cam_3_Moon_Phases`：“站在地球看月相”专用机位（在 GUI 内一键切换）。
5. **LLM 空间自省闭环**：`preview` 模式自动导出 `scene_report.json`，同时校验 `Cam_2_DayNight_Moon` 与 `Cam_1_Overview` 两个机位下的天体包围盒与视锥占比。

---

## 前置条件

- Blender 5.x（验证基线：`Blender 5.3.1` + `Apple M2 Pro Metal EEVEE`）。
- 输出默认落盘到 `../.local/02-sun-earth-moon/`（不纳入 Git）。

---

## 运行命令

在 `labs/blender-labs/` 目录执行：

```bash
# 1. 生成可实时互动的 sun_earth_moon.blend + 双视角预览 PNG + scene_report.json
make preview-02

# 2. 渲染两段 6 秒 720p 循环科普 MP4（144 帧 @ 24fps，M2 Pro EEVEE 约 0.71s/帧）
make video-02

# 3. 在 Blender GUI 中打开工程文件，按空格键即可实时播放并 360° 拖动探索
make open-02
```

也可单独渲染某一个机位：

```bash
blender --background --python 02-sun-earth-moon/sun_earth_moon.py -- \
  --mode video --camera hero --frames 144 --fps 24 --width 1280 --height 720
```

---

## 亲子互动讲解指南（一年级科普玩法）

打开 `.local/02-sun-earth-moon/sun_earth_moon.blend` 或播放两段 MP4 时，可按以下 4 步引导：

1. **白天和黑夜（看 `Cam_2_DayNight_Moon` / `video_1_daynight_moon.mp4`）**：
   - 地球北半球相对两侧插着**小红旗**与**小蓝旗**；太阳只能照亮地球的一半。转到亮面就是白天，转到暗面就是黑夜，此时另一面的小蓝旗正好迎来白天。
2. **月相为什么一会儿像月牙、一会儿像满月**：
   - 月亮本身不发光，只反射太阳光；它转到太阳和地球之间时只能看到细弯月牙，转到侧面是一半亮的弦月，转到地球外侧时整面被照亮成为满月。
3. **歪着脖子转的地球与四季（看 `Cam_1_Overview` / `video_2_solar_overview.mp4`）**：
   - 观察地球顶部的金色北极箭头，它在绕太阳公转一整圈的过程中始终保持 23.4° 朝向同一方向——北极歪向太阳时日照多（夏天），背离太阳时日照少（冬天）。
4. **让孩子亲手操控**：
   - 在 Blender 窗口中按 **`空格`** 随时播放/暂停，拖动底部时间轴蓝条手动“拨动地球自转与月相”；
   - 在右上角 Outliner 中切换 `Cam_1_Overview` / `Cam_2_DayNight_Moon` / `Cam_3_Moon_Phases`，选中后按 **`⌘ + 0`** 切入对应视角。
