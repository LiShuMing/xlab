#!/usr/bin/env python3
"""工业力控打磨/按压微仿真 -> 多模态黑匣子（500Hz 力控 Parquet + 25Hz 视频 MP4）+ 异常力峰值窗口检索原型。"""

from __future__ import annotations

import argparse
import json
import pathlib

import imageio
import mujoco
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

# 最小原生 MuJoCo 接触打磨场景：3-DoF 末端磨头在带“凸起毛刺”的金属工件表面滑动并实时采集六维接触力/力矩
GRINDING_XML = """
<mujoco model="industrial_grinding_micro">
  <option timestep="0.002" gravity="0 0 -9.81" integrator="implicitfast"/>
  <visual>
    <global offwidth="320" offheight="240"/>
  </visual>
  <worldbody>
    <light pos="0.3 -0.4 0.8" dir="-0.3 0.4 -0.8" diffuse="0.9 0.9 0.9"/>
    <camera name="workcell_cam" pos="0.38 -0.42 0.28" xyaxes="0.74 0.67 0 -0.28 0.31 0.91"/>

    <!-- 工作台与带凸起毛刺的工件表面 -->
    <geom name="table" type="plane" size="1 1 0.05" rgba="0.18 0.20 0.23 1"/>
    <body name="workpiece" pos="0 0 0.04">
      <geom name="base_plate" type="box" size="0.22 0.12 0.04" rgba="0.55 0.58 0.62 1" friction="0.6 0.005 0.0001"/>
      <!-- 模拟来料合模线凸起毛刺（触发接触力尖峰） -->
      <geom name="burr_ridge" type="capsule" fromto="0.02 -0.08 0.042 0.02 0.08 0.042" size="0.0065"
            rgba="0.85 0.45 0.20 1" friction="0.9 0.005 0.0001"/>
    </body>

    <!-- 3-DoF 力控打磨头（X 进给、Y 横移、Z 下压） -->
    <body name="grinder_head" pos="-0.14 0 0.15">
      <joint name="slide_x" type="slide" axis="1 0 0" range="-0.25 0.25" damping="8.0"/>
      <joint name="slide_y" type="slide" axis="0 1 0" range="-0.15 0.15" damping="8.0"/>
      <joint name="slide_z" type="slide" axis="0 0 1" range="-0.12 0.12" damping="12.0"/>
      <geom name="spindle" type="cylinder" size="0.025 0.035" rgba="0.20 0.55 0.82 1" mass="1.2"/>
      <body name="abrasive_tip" pos="0 0 -0.045">
        <site name="ft_site" pos="0 0 0.01" size="0.008" rgba="0.95 0.2 0.2 1"/>
        <geom name="tip_geom" type="sphere" size="0.015" rgba="0.90 0.78 0.25 1" mass="0.2"
              friction="0.6 0.005 0.0001"/>
      </body>
    </body>
  </worldbody>

  <actuator>
    <position name="act_x" joint="slide_x" kp="220"/>
    <position name="act_y" joint="slide_y" kp="220"/>
    <position name="act_z" joint="slide_z" kp="260"/>
  </actuator>

  <sensor>
    <force name="tip_force" site="ft_site"/>
    <torque name="tip_torque" site="ft_site"/>
  </sensor>
</mujoco>
"""


def run_and_record(out_dir: pathlib.Path, duration_s: float = 2.4, force_threshold_n: float = 28.0) -> None:
    model = mujoco.MjModel.from_xml_string(GRINDING_XML)
    data = mujoco.MjData(model)
    renderer = mujoco.Renderer(model, height=240, width=320)

    sim_hz = round(1.0 / model.opt.timestep)  # 500 Hz
    cam_hz = 25
    cam_stride = sim_hz // cam_hz
    total_steps = int(duration_s * sim_hz)

    rows: dict[str, list] = {
        "step": [],
        "ts_ms": [],
        "video_frame_idx": [],
        "qpos_x": [],
        "qpos_y": [],
        "qpos_z": [],
        "cmd_x": [],
        "cmd_z": [],
        "fx": [],
        "fy": [],
        "fz": [],
        "tx": [],
        "ty": [],
        "tz": [],
        "force_norm": [],
    }
    frames: list[np.ndarray] = []

    for step in range(total_steps):
        t = step * model.opt.timestep
        # 阶段 1 (0~0.4s): 下压接近接触；阶段 2 (0.4~2.4s): 沿 X 匀速掠过工件并撞上毛刺凸起
        if t < 0.4:
            cmd_x = 0.0
            cmd_z = -0.025 * (t / 0.4)
        else:
            frac = (t - 0.4) / (duration_s - 0.4)
            cmd_x = 0.28 * frac
            cmd_z = -0.025

        data.ctrl[0] = cmd_x
        data.ctrl[1] = 0.0
        data.ctrl[2] = cmd_z
        mujoco.mj_step(model, data)

        # 读取 500 Hz 六维力/力矩传感器
        fx, fy, fz = data.sensordata[0:3]
        tx, ty, tz = data.sensordata[3:6]
        f_norm = float(np.linalg.norm([fx, fy, fz]))

        if step % cam_stride == 0:
            renderer.update_scene(data, camera="workcell_cam")
            frames.append(renderer.render().copy())

        rows["step"].append(step)
        rows["ts_ms"].append(round(t * 1000.0, 3))
        rows["video_frame_idx"].append(len(frames) - 1)
        rows["qpos_x"].append(float(data.qpos[0]))
        rows["qpos_y"].append(float(data.qpos[1]))
        rows["qpos_z"].append(float(data.qpos[2]))
        rows["cmd_x"].append(float(cmd_x))
        rows["cmd_z"].append(float(cmd_z))
        rows["fx"].append(float(fx))
        rows["fy"].append(float(fy))
        rows["fz"].append(float(fz))
        rows["tx"].append(float(tx))
        rows["ty"].append(float(ty))
        rows["tz"].append(float(tz))
        rows["force_norm"].append(f_norm)

    renderer.close()

    out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = out_dir / "telemetry_500hz.parquet"
    video_path = out_dir / "workcell_25hz.mp4"
    meta_path = out_dir / "meta.json"

    table = pa.table(rows)
    pq.write_table(table, parquet_path, compression="zstd")
    imageio.mimsave(video_path, np.stack(frames), fps=cam_hz)

    # 模拟工业黑匣子按“法向/合接触力超限窗口”做毫秒级多模态切片检索
    loaded = pq.read_table(parquet_path)
    f_arr = loaded["force_norm"].to_numpy()
    ts_arr = loaded["ts_ms"].to_numpy()
    vidx_arr = loaded["video_frame_idx"].to_numpy()

    peak_idx = int(np.argmax(f_arr))
    peak_force = float(f_arr[peak_idx])
    peak_ts = float(ts_arr[peak_idx])
    over_mask = f_arr >= force_threshold_n
    win_mask = (ts_arr >= peak_ts - 200.0) & (ts_arr <= peak_ts + 200.0)
    win_frames = sorted({int(i) for i in vidx_arr[win_mask]})

    meta = {
        "schema": "industrial-blackbox-v0",
        "sim_hz": sim_hz,
        "cam_hz": cam_hz,
        "total_telemetry_rows": len(f_arr),
        "total_video_frames": len(frames),
        "force_threshold_n": force_threshold_n,
        "peak_force_n": round(peak_force, 2),
        "peak_ts_ms": peak_ts,
        "over_threshold_samples": int(over_mask.sum()),
        "anomaly_window_ms": [round(max(0.0, peak_ts - 200.0), 1), round(peak_ts + 200.0, 1)],
        "matched_video_frame_range": [win_frames[0], win_frames[-1]] if win_frames else [],
        "files": {
            "telemetry": parquet_path.name,
            "video": video_path.name,
        },
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("=== Industrial Grinding Force Blackbox Demo ===")
    print(f"Telemetry : {parquet_path} ({parquet_path.stat().st_size} bytes, {len(f_arr)} rows @ {sim_hz}Hz)")
    print(f"Video     : {video_path} ({video_path.stat().st_size} bytes, {len(frames)} frames @ {cam_hz}Hz)")
    print(
        f"Anomaly   : peak_force={meta['peak_force_n']}N @ {peak_ts:.1f}ms | "
        f">={force_threshold_n}N samples={meta['over_threshold_samples']} | "
        f"window={meta['anomaly_window_ms']}ms -> video frames {meta['matched_video_frame_range']}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="MuJoCo 6-axis force blackbox recorder & query demo")
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path(".local/blackbox"))
    parser.add_argument("--duration", type=float, default=2.4)
    parser.add_argument("--force-threshold", type=float, default=28.0)
    args = parser.parse_args()
    run_and_record(args.out_dir, duration_s=args.duration, force_threshold_n=args.force_threshold)


if __name__ == "__main__":
    main()
