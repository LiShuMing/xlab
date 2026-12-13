"""Shared Blender 5.x helpers for rendering, animation, and LLM scene introspection.

This module is imported inside Blender's bundled Python runtime (`bpy`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


def set_linear_fcurves(obj: bpy.types.Object) -> None:
    """Set all keyframe interpolations on an object's action to LINEAR.

    Handles both Blender 5.x Slotted Actions (`layers -> strips -> channelbag`)
    and legacy Blender 4.x `action.fcurves`.
    """
    anim = obj.animation_data
    if not anim or not anim.action:
        return
    action = anim.action
    if hasattr(action, "layers") and action.layers:
        for layer in action.layers:
            for strip in layer.strips:
                bag = strip.channelbag(anim.action_slot)
                if bag:
                    for fc in bag.fcurves:
                        for kp in fc.keyframe_points:
                            kp.interpolation = "LINEAR"
    elif hasattr(action, "fcurves"):
        for fc in action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def set_smooth(obj: bpy.types.Object, smooth: bool = True) -> None:
    """Apply flat or smooth polygon shading to a mesh object."""
    if obj.type != "MESH" or not obj.data:
        return
    mesh = obj.data
    mesh.polygons.foreach_set("use_smooth", [smooth] * len(mesh.polygons))
    mesh.update()


def configure_agx_color_management(
    scene: bpy.types.Scene,
    *,
    look: str = "AgX - Medium High Contrast",
    exposure: float = 0.0,
) -> None:
    """Configure AgX filmic view transform with safe fallback for look names."""
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = look
    except TypeError:
        pass
    scene.view_settings.exposure = exposure


def configure_cycles_gpu(
    scene: bpy.types.Scene,
    *,
    samples: int,
    kernel_opt: str = "OFF",
    max_bounces: int = 8,
) -> str:
    """Configure Cycles on best available GPU backend (Metal / CUDA / HIP / CPU).

    Setting `kernel_opt='OFF'` on macOS Metal avoids multi-minute per-process
    specialized shader compilation during script-driven iteration.
    """
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences

    device_used = "CPU"
    for backend in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        if backend == "METAL" and hasattr(prefs, "kernel_optimization_level"):
            try:
                prefs.kernel_optimization_level = kernel_opt
            except TypeError:
                pass
        prefs.refresh_devices()
        matched = [d for d in prefs.devices if d.type == backend]
        if matched:
            for dev in prefs.devices:
                dev.use = dev.type == backend
            scene.cycles.device = "GPU"
            device_used = f"GPU ({backend}: {matched[0].name})"
            break
    else:
        scene.cycles.device = "CPU"

    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.03
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = max_bounces
    scene.cycles.diffuse_bounces = min(3, max_bounces)
    scene.cycles.glossy_bounces = min(4, max_bounces)
    scene.cycles.transmission_bounces = min(6, max_bounces)
    scene.cycles.transparent_max_bounces = min(6, max_bounces)
    return device_used


def configure_mp4_output(
    scene: bpy.types.Scene,
    filepath: Path,
    *,
    crf: str = "HIGH",
    preset: str = "GOOD",
) -> None:
    """Configure Blender 5.x H.264 MP4 output settings."""
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "VIDEO"
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = crf
    scene.render.ffmpeg.ffmpeg_preset = preset
    scene.render.filepath = str(filepath)


def configure_png_output(scene: bpy.types.Scene, filepath: Path) -> None:
    """Configure Blender 5.x single-frame PNG output settings."""
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(filepath)


def inspect_scene_summary(
    scene: bpy.types.Scene,
    *,
    camera: bpy.types.Object | None = None,
    frame: int | None = None,
    hero_names: list[str] | None = None,
) -> dict[str, Any]:
    """Export deterministic spatial telemetry (world AABB & camera frustum coverage).

    Designed for LLM-in-the-loop verification: catches out-of-frame clipping,
    tiny/oversized hero framing, and missing camera/light bindings before
    spending GPU time on full video renders.
    """
    if frame is not None:
        scene.frame_set(frame)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    cam = camera or scene.camera

    objects_info: list[dict[str, Any]] = []
    warnings: list[str] = []
    hero_set = set(hero_names or [])

    for obj in scene.objects:
        eval_obj = obj.evaluated_get(depsgraph)
        entry: dict[str, Any] = {
            "name": obj.name,
            "type": obj.type,
            "world_location": [round(v, 4) for v in eval_obj.matrix_world.translation],
        }
        if obj.type == "MESH" and eval_obj.bound_box:
            corners = [eval_obj.matrix_world @ Vector(c) for c in eval_obj.bound_box]
            xs = [c.x for c in corners]
            ys = [c.y for c in corners]
            zs = [c.z for c in corners]
            entry["world_aabb"] = {
                "min": [round(min(xs), 4), round(min(ys), 4), round(min(zs), 4)],
                "max": [round(max(xs), 4), round(max(ys), 4), round(max(zs), 4)],
            }
            if cam is not None:
                ndc = [world_to_camera_view(scene, cam, c) for c in corners]
                us = [p.x for p in ndc]
                vs = [p.y for p in ndc]
                depths = [p.z for p in ndc]
                in_front = all(d > 0.0 for d in depths)
                clipped = (
                    not in_front
                    or min(us) < 0.0
                    or max(us) > 1.0
                    or min(vs) < 0.0
                    or max(vs) > 1.0
                )
                entry["camera_ndc"] = {
                    "u_range": [round(min(us), 4), round(max(us), 4)],
                    "v_range": [round(min(vs), 4), round(max(vs), 4)],
                    "width_pct": round((max(us) - min(us)) * 100.0, 2),
                    "height_pct": round((max(vs) - min(vs)) * 100.0, 2),
                    "in_front": in_front,
                    "clipped": clipped,
                }
                if obj.name in hero_set and clipped:
                    warnings.append(
                        f"Hero object '{obj.name}' clips camera '{cam.name}' frustum: "
                        f"u={entry['camera_ndc']['u_range']}, v={entry['camera_ndc']['v_range']}"
                    )
        objects_info.append(entry)

    return {
        "blender_version": ".".join(str(x) for x in bpy.app.version),
        "engine": scene.render.engine,
        "frame": scene.frame_current,
        "resolution": [scene.render.resolution_x, scene.render.resolution_y],
        "camera": cam.name if cam else None,
        "object_count": len(objects_info),
        "warnings": warnings,
        "objects": objects_info,
    }


def write_scene_report(report: dict[str, Any], out_path: Path) -> None:
    """Persist scene introspection summary as formatted JSON."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
