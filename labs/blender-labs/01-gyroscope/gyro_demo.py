"""Blender 5.x lab 01: Studio-lit 3-axis kinetic gyroscope 3D scene & loop video.

Usage:
  blender --background --python 01-gyroscope/gyro_demo.py -- --mode preview
  blender --background --python 01-gyroscope/gyro_demo.py -- --mode video
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from common.bpy_helpers import (  # noqa: E402
    configure_agx_color_management,
    configure_cycles_gpu,
    configure_mp4_output,
    configure_png_output,
    inspect_scene_summary,
    set_linear_fcurves,
    set_smooth,
    write_scene_report,
)

HERO_OBJECTS = [
    "Pedestal_Lower",
    "Pedestal_Upper",
    "Outer_Ring",
    "Middle_Ring",
    "Inner_Ring",
    "Energy_Core",
    "Glass_Shell",
]


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    default_out = LAB_ROOT / ".local" / "01-gyroscope"
    parser = argparse.ArgumentParser(description="Render Blender 3D gyroscope demo.")
    parser.add_argument(
        "--mode",
        choices=("preview", "video"),
        default="preview",
        help="preview: save .blend + render still PNG + scene_report.json; video: render MP4 loop.",
    )
    parser.add_argument(
        "--out-dir",
        default=str(default_out),
        help="Output directory for .blend, PNG, JSON report, and MP4.",
    )
    parser.add_argument("--frames", type=int, default=96, help="Total animation frames.")
    parser.add_argument("--fps", type=int, default=24, help="Video frame rate.")
    parser.add_argument("--width", type=int, default=1280, help="Render width.")
    parser.add_argument("--height", type=int, default=720, help="Render height.")
    parser.add_argument(
        "--samples",
        type=int,
        default=0,
        help="Cycles samples (0 = auto: 64 for preview, 24 for video).",
    )
    parser.add_argument(
        "--kernel-opt",
        choices=("OFF", "INTERSECT", "FULL"),
        default="OFF",
        help="Cycles Metal kernel_optimization_level (OFF avoids slow per-process shader compile).",
    )
    return parser.parse_args(argv)


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_pbr_material(
    name: str,
    base_color: tuple[float, float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.4,
    coat_weight: float = 0.0,
    coat_roughness: float = 0.05,
    transmission: float = 0.0,
    ior: float = 1.45,
    emission_color: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
    thin_film_thickness: float = 0.0,
    noise_roughness: tuple[float, float, float] | None = None,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    bsdf.inputs["Base Color"].default_value = base_color
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = ior
    bsdf.inputs["Coat Weight"].default_value = coat_weight
    bsdf.inputs["Coat Roughness"].default_value = coat_roughness
    bsdf.inputs["Transmission Weight"].default_value = transmission
    if thin_film_thickness > 0.0 and "Thin Film Thickness" in bsdf.inputs:
        bsdf.inputs["Thin Film Thickness"].default_value = thin_film_thickness
    if emission_color is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_color
        bsdf.inputs["Emission Strength"].default_value = emission_strength

    if noise_roughness is not None:
        scale, r_min, r_max = noise_roughness
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 6.0
        noise.inputs["Roughness"].default_value = 0.6
        ramp = nt.nodes.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value = 0.25
        ramp.inputs["From Max"].default_value = 0.75
        ramp.inputs["To Min"].default_value = r_min
        ramp.inputs["To Max"].default_value = r_max
        nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Value"])
        nt.links.new(ramp.outputs["Result"], bsdf.inputs["Roughness"])

    return mat


def configure_world(scene: bpy.types.Scene) -> None:
    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.012, 0.018, 0.032, 1.0)
    bg.inputs["Strength"].default_value = 0.45
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def build_studio_floor() -> None:
    # Dark obsidian floor with subtle procedural sheen
    bpy.ops.mesh.primitive_plane_add(size=36.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "Studio_Floor"
    floor_mat = make_pbr_material(
        "Obsidian_Floor",
        (0.018, 0.022, 0.032, 1.0),
        metallic=0.15,
        roughness=0.18,
        coat_weight=0.35,
        coat_roughness=0.12,
        noise_roughness=(3.5, 0.11, 0.26),
    )
    floor.data.materials.append(floor_mat)

    # Subtle curved backdrop cyclorama behind the sculpture
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=64,
        radius=12.0,
        depth=12.0,
        end_fill_type="NOTHING",
        location=(0.0, 0.0, 6.0),
    )
    wall = bpy.context.active_object
    wall.name = "Studio_Backdrop"
    set_smooth(wall, True)
    wall_mat = make_pbr_material(
        "Matte_Backdrop",
        (0.014, 0.018, 0.028, 1.0),
        metallic=0.0,
        roughness=0.88,
    )
    wall.data.materials.append(wall_mat)


def build_pedestal() -> None:
    dark_metal = make_pbr_material(
        "Anodized_Pedestal",
        (0.055, 0.065, 0.082, 1.0),
        metallic=0.92,
        roughness=0.28,
        coat_weight=0.25,
        noise_roughness=(18.0, 0.22, 0.34),
    )
    cyan_glow = make_pbr_material(
        "Cyan_Accent_Glow",
        (0.04, 0.70, 1.0, 1.0),
        metallic=0.0,
        roughness=0.2,
        emission_color=(0.04, 0.72, 1.0, 1.0),
        emission_strength=3.0,
    )

    # Lower machined disc
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=96, radius=1.95, depth=0.14, location=(0.0, 0.0, 0.07)
    )
    base_lower = bpy.context.active_object
    base_lower.name = "Pedestal_Lower"
    bevel = base_lower.modifiers.new("Bevel", "BEVEL")
    bevel.width = 0.025
    bevel.segments = 4
    set_smooth(base_lower, True)
    base_lower.data.materials.append(dark_metal)

    # Upper machined disc
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=96, radius=1.55, depth=0.14, location=(0.0, 0.0, 0.21)
    )
    base_upper = bpy.context.active_object
    base_upper.name = "Pedestal_Upper"
    bevel2 = base_upper.modifiers.new("Bevel", "BEVEL")
    bevel2.width = 0.022
    bevel2.segments = 4
    set_smooth(base_upper, True)
    base_upper.data.materials.append(dark_metal)

    # Glowing recessed cyan light ring on pedestal top edge
    bpy.ops.mesh.primitive_torus_add(
        major_segments=96,
        minor_segments=24,
        major_radius=1.50,
        minor_radius=0.016,
        location=(0.0, 0.0, 0.28),
    )
    ring_glow = bpy.context.active_object
    ring_glow.name = "Pedestal_Glow_Ring"
    set_smooth(ring_glow, True)
    ring_glow.data.materials.append(cyan_glow)


def add_pivot_pins(
    name_prefix: str,
    parent: bpy.types.Object,
    axis: str,
    inner_r: float,
    outer_r: float,
    mat: bpy.types.Material,
) -> None:
    """Create two symmetric axle pins bridging two concentric gimbal rings."""
    pin_len = (outer_r - inner_r) + 0.05
    mid_r = 0.5 * (inner_r + outer_r)
    for sign, suffix in ((-1.0, "Neg"), (1.0, "Pos")):
        if axis == "X":
            loc = (sign * mid_r, 0.0, 0.0)
            rot = (0.0, math.pi / 2.0, 0.0)
        else:
            loc = (0.0, sign * mid_r, 0.0)
            rot = (math.pi / 2.0, 0.0, 0.0)
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=24, radius=0.026, depth=pin_len, location=loc, rotation=rot
        )
        pin = bpy.context.active_object
        pin.name = f"{name_prefix}_Pin_{suffix}"
        set_smooth(pin, True)
        pin.data.materials.append(mat)
        pin.parent = parent


def build_gyroscope(frames: int) -> bpy.types.Object:
    center = (0.0, 0.0, 2.08)

    titanium_mat = make_pbr_material(
        "Brushed_Titanium",
        (0.28, 0.33, 0.40, 1.0),
        metallic=0.96,
        roughness=0.22,
        coat_weight=0.35,
        coat_roughness=0.06,
        noise_roughness=(24.0, 0.16, 0.28),
    )
    copper_gold_mat = make_pbr_material(
        "Brushed_RoseGold",
        (0.92, 0.58, 0.34, 1.0),
        metallic=0.98,
        roughness=0.17,
        coat_weight=0.25,
        coat_roughness=0.05,
        noise_roughness=(28.0, 0.13, 0.22),
    )
    chrome_mat = make_pbr_material(
        "Iridescent_Chrome",
        (0.84, 0.90, 0.96, 1.0),
        metallic=1.0,
        roughness=0.09,
        thin_film_thickness=420.0,
    )
    pin_mat = make_pbr_material(
        "Dark_Steel_Pin",
        (0.14, 0.16, 0.20, 1.0),
        metallic=0.95,
        roughness=0.20,
    )
    glass_mat = make_pbr_material(
        "Crystal_Shell_Glass",
        (0.88, 0.96, 1.0, 1.0),
        metallic=0.0,
        roughness=0.025,
        transmission=0.95,
        ior=1.32,
        coat_weight=0.55,
        coat_roughness=0.02,
    )
    core_mat = make_pbr_material(
        "Amber_Energy_Core",
        (1.0, 0.36, 0.04, 1.0),
        metallic=0.25,
        roughness=0.14,
        coat_weight=0.4,
        emission_color=(1.0, 0.30, 0.03, 1.0),
        emission_strength=4.2,
    )
    cage_mat = make_pbr_material(
        "Core_Gold_Cage",
        (0.96, 0.76, 0.42, 1.0),
        metallic=1.0,
        roughness=0.16,
    )
    node_glow_mat = make_pbr_material(
        "Orbit_Node_Cyan",
        (0.05, 0.76, 1.0, 1.0),
        metallic=0.0,
        roughness=0.12,
        emission_color=(0.05, 0.76, 1.0, 1.0),
        emission_strength=3.2,
    )

    # Root floating pivot (subtle vertical hover loop)
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=center)
    root = bpy.context.active_object
    root.name = "Gyro_Root"

    # Outer gimbal pivot: 1 full turn around Z
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    outer_pivot = bpy.context.active_object
    outer_pivot.name = "Gimbal_Outer_Pivot"
    outer_pivot.parent = root

    bpy.ops.mesh.primitive_torus_add(
        major_segments=120,
        minor_segments=36,
        major_radius=1.44,
        minor_radius=0.068,
        location=(0.0, 0.0, 0.0),
        rotation=(math.pi / 2.0, 0.0, 0.0),
    )
    outer_ring = bpy.context.active_object
    outer_ring.name = "Outer_Ring"
    set_smooth(outer_ring, True)
    outer_ring.data.materials.append(titanium_mat)
    outer_ring.parent = outer_pivot

    add_pivot_pins("Outer_To_Mid", outer_pivot, "X", 1.13, 1.44, pin_mat)

    # Middle gimbal pivot: 1 full turn around local X
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    mid_pivot = bpy.context.active_object
    mid_pivot.name = "Gimbal_Middle_Pivot"
    mid_pivot.parent = outer_pivot

    bpy.ops.mesh.primitive_torus_add(
        major_segments=110,
        minor_segments=32,
        major_radius=1.13,
        minor_radius=0.058,
        location=(0.0, 0.0, 0.0),
        rotation=(0.0, math.pi / 2.0, 0.0),
    )
    mid_ring = bpy.context.active_object
    mid_ring.name = "Middle_Ring"
    set_smooth(mid_ring, True)
    mid_ring.data.materials.append(copper_gold_mat)
    mid_ring.parent = mid_pivot

    add_pivot_pins("Mid_To_Inner", mid_pivot, "Y", 0.84, 1.13, pin_mat)

    # Inner gimbal pivot: 2 full turns around local Y
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    inner_pivot = bpy.context.active_object
    inner_pivot.name = "Gimbal_Inner_Pivot"
    inner_pivot.parent = mid_pivot

    bpy.ops.mesh.primitive_torus_add(
        major_segments=96,
        minor_segments=28,
        major_radius=0.84,
        minor_radius=0.048,
        location=(0.0, 0.0, 0.0),
    )
    inner_ring = bpy.context.active_object
    inner_ring.name = "Inner_Ring"
    set_smooth(inner_ring, True)
    inner_ring.data.materials.append(chrome_mat)
    inner_ring.parent = inner_pivot

    # Core assembly: faceted amber glowing crystal + refractive glass shell + wireframe cage
    bpy.ops.mesh.primitive_ico_sphere_add(
        subdivisions=2, radius=0.30, location=(0.0, 0.0, 0.0)
    )
    core = bpy.context.active_object
    core.name = "Energy_Core"
    set_smooth(core, False)  # Faceted crystal look
    core.data.materials.append(core_mat)
    core.parent = inner_pivot

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=0.51, location=(0.0, 0.0, 0.0)
    )
    glass_shell = bpy.context.active_object
    glass_shell.name = "Glass_Shell"
    set_smooth(glass_shell, True)
    glass_shell.data.materials.append(glass_mat)
    glass_shell.parent = root

    bpy.ops.mesh.primitive_ico_sphere_add(
        subdivisions=1, radius=0.56, location=(0.0, 0.0, 0.0)
    )
    cage = bpy.context.active_object
    cage.name = "Geodesic_Cage"
    wire = cage.modifiers.new("Wireframe", "WIREFRAME")
    wire.thickness = 0.018
    wire.use_even_offset = True
    cage.data.materials.append(cage_mat)
    cage.parent = inner_pivot

    # Orbiting micro-satellites in an inclined ring
    bpy.ops.object.empty_add(
        type="PLAIN_AXES",
        location=(0.0, 0.0, 0.0),
        rotation=(math.radians(22.0), math.radians(-14.0), 0.0),
    )
    orbit_tilt = bpy.context.active_object
    orbit_tilt.name = "Orbit_Tilt"
    orbit_tilt.parent = root

    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    orbit_spin = bpy.context.active_object
    orbit_spin.name = "Orbit_Spin"
    orbit_spin.parent = orbit_tilt

    num_satellites = 6
    orbit_r = 2.02
    for idx in range(num_satellites):
        angle = 2.0 * math.pi * idx / num_satellites
        x = orbit_r * math.cos(angle)
        y = orbit_r * math.sin(angle)
        radius = 0.055 if idx % 2 == 0 else 0.038
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=24, ring_count=16, radius=radius, location=(x, y, 0.0)
        )
        sat = bpy.context.active_object
        sat.name = f"Orbit_Node_{idx + 1}"
        set_smooth(sat, True)
        sat.data.materials.append(node_glow_mat if idx % 2 == 0 else chrome_mat)
        sat.parent = orbit_spin

    # Seamless loop keyframes: frame 1 == frame (frames + 1), rendered range 1..frames
    end_key = frames + 1

    # Start at aesthetically offset angles so frame 1 already looks 3D
    outer_pivot.rotation_euler = (0.0, 0.0, math.radians(24.0))
    outer_pivot.keyframe_insert("rotation_euler", frame=1)
    outer_pivot.rotation_euler = (0.0, 0.0, math.radians(24.0) + 2.0 * math.pi)
    outer_pivot.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(outer_pivot)

    mid_pivot.rotation_euler = (math.radians(32.0), 0.0, 0.0)
    mid_pivot.keyframe_insert("rotation_euler", frame=1)
    mid_pivot.rotation_euler = (math.radians(32.0) + 2.0 * math.pi, 0.0, 0.0)
    mid_pivot.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(mid_pivot)

    inner_pivot.rotation_euler = (0.0, math.radians(40.0), 0.0)
    inner_pivot.keyframe_insert("rotation_euler", frame=1)
    inner_pivot.rotation_euler = (0.0, math.radians(40.0) + 4.0 * math.pi, 0.0)
    inner_pivot.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(inner_pivot)

    orbit_spin.rotation_euler = (0.0, 0.0, 0.0)
    orbit_spin.keyframe_insert("rotation_euler", frame=1)
    orbit_spin.rotation_euler = (0.0, 0.0, -2.0 * math.pi)
    orbit_spin.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(orbit_spin)

    # Gentle vertical hover wave on root (seamless sine wave)
    for step in range(9):
        frame = 1 + round(frames * step / 8)
        phase = 2.0 * math.pi * step / 8.0
        root.location = (center[0], center[1], center[2] + 0.07 * math.sin(phase))
        root.keyframe_insert("location", frame=frame)

    return root


def add_area_light(
    name: str,
    location: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    color: tuple[float, float, float],
    size: float,
    size_y: float | None = None,
) -> bpy.types.Object:
    bpy.ops.object.light_add(type="AREA", location=location)
    light_obj = bpy.context.active_object
    light_obj.name = name
    light = light_obj.data
    light.energy = energy
    light.color = color
    if size_y is not None:
        light.shape = "RECTANGLE"
        light.size = size
        light.size_y = size_y
    else:
        light.shape = "DISK"
        light.size = size

    direction = Vector(
        (target[0] - location[0], target[1] - location[1], target[2] - location[2])
    )
    light_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return light_obj


def build_lighting() -> None:
    aim = (0.0, 0.0, 1.95)
    # Warm-white key light (front right high)
    add_area_light(
        "Key_Light",
        location=(4.6, -4.2, 4.8),
        target=aim,
        energy=360.0,
        color=(1.0, 0.96, 0.90),
        size=2.8,
        size_y=2.2,
    )
    # Cool cyan rim/fill strip (left rear)
    add_area_light(
        "Cyan_Rim_Light",
        location=(-5.2, 1.8, 3.2),
        target=aim,
        energy=320.0,
        color=(0.24, 0.80, 1.0),
        size=1.4,
        size_y=4.4,
    )
    # Warm amber accent rim (back right)
    add_area_light(
        "Amber_Rim_Light",
        location=(3.8, 4.4, 2.8),
        target=aim,
        energy=260.0,
        color=(1.0, 0.56, 0.22),
        size=2.0,
        size_y=3.0,
    )
    # Overhead studio softbox
    add_area_light(
        "Top_Softbox",
        location=(0.0, -0.8, 6.8),
        target=(0.0, 0.0, 2.0),
        energy=135.0,
        color=(0.88, 0.94, 1.0),
        size=4.2,
        size_y=1.8,
    )


def build_camera(scene: bpy.types.Scene, frames: int) -> bpy.types.Object:
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 1.85))
    cam_target = bpy.context.active_object
    cam_target.name = "Camera_Target"

    bpy.ops.object.camera_add(location=(0.0, -8.3, 2.90))
    cam = bpy.context.active_object
    cam.name = "Studio_Camera"
    cam.data.lens = 40.0
    cam.data.dof.use_dof = True
    cam.data.dof.focus_object = cam_target
    cam.data.dof.aperture_fstop = 5.6

    track = cam.constraints.new(type="TRACK_TO")
    track.target = cam_target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    # Subtle seamless camera orbit & elevation breathe
    base_dist = 8.45
    for step in range(17):
        frame = 1 + round(frames * step / 16)
        phase = 2.0 * math.pi * step / 16.0
        azim = math.radians(16.0) * math.sin(phase)
        dist = base_dist - 0.42 * math.cos(phase)
        cam_x = dist * math.sin(azim)
        cam_y = -dist * math.cos(azim)
        cam_z = 2.85 + 0.25 * math.sin(phase)
        cam.location = (cam_x, cam_y, cam_z)
        cam.keyframe_insert("location", frame=frame)

    scene.camera = cam
    return cam


def configure_render(
    scene: bpy.types.Scene,
    *,
    width: int,
    height: int,
    fps: int,
    frames: int,
    samples: int,
    kernel_opt: str,
) -> str:
    device_used = configure_cycles_gpu(
        scene,
        samples=samples,
        kernel_opt=kernel_opt,
        max_bounces=8,
    )

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = frames

    configure_agx_color_management(
        scene,
        look="AgX - Medium High Contrast",
        exposure=0.15,
    )
    return device_used


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    clear_scene()
    scene = bpy.context.scene
    configure_world(scene)
    build_studio_floor()
    build_pedestal()
    build_gyroscope(args.frames)
    build_lighting()
    build_camera(scene, args.frames)

    samples = args.samples or (64 if args.mode == "preview" else 24)
    device_used = configure_render(
        scene,
        width=args.width,
        height=args.height,
        fps=args.fps,
        frames=args.frames,
        samples=samples,
        kernel_opt=args.kernel_opt,
    )

    blend_path = out_dir / "demo_scene.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    print(f"[GYRO] Saved project: {blend_path}")
    print(
        f"[GYRO] Render device: {device_used} | {args.width}x{args.height} "
        f"| samples={samples} | kernel_opt={args.kernel_opt}"
    )

    t0 = time.perf_counter()
    if args.mode == "preview":
        preview_frame = min(18, args.frames)
        report = inspect_scene_summary(
            scene,
            frame=preview_frame,
            hero_names=HERO_OBJECTS,
        )
        report_path = out_dir / "scene_report.json"
        write_scene_report(report, report_path)
        print(
            f"[GYRO] Scene report: {report_path} "
            f"(objects={report['object_count']}, warnings={len(report['warnings'])})"
        )
        for warning in report["warnings"]:
            print(f"[GYRO][WARN] {warning}")

        png_path = out_dir / "preview_still.png"
        configure_png_output(scene, png_path)
        scene.frame_set(preview_frame)
        bpy.ops.render.render(write_still=True)
        elapsed = time.perf_counter() - t0
        print(f"[GYRO] Preview rendered: {png_path} ({elapsed:.2f}s)")
    else:
        mp4_path = out_dir / "demo_video.mp4"
        configure_mp4_output(scene, mp4_path, crf="HIGH", preset="GOOD")
        bpy.ops.render.render(animation=True)
        elapsed = time.perf_counter() - t0
        print(
            f"[GYRO] Video rendered: {mp4_path} "
            f"({args.frames} frames @ {args.fps}fps in {elapsed:.2f}s)"
        )


if __name__ == "__main__":
    main()
