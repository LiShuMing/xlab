"""Blender 5.x lab 02: Interactive Sun-Earth-Moon 3D orbital & light/shadow model.

Designed for real-time EEVEE rendering verification and 1st-grade astronomy
exploration (day/night terminator, Earth's inertial 23.4 deg axial tilt,
lunar phases, and orbital motion).

Usage:
  blender --background --python 02-sun-earth-moon/sun_earth_moon.py -- --mode preview
  blender --background --python 02-sun-earth-moon/sun_earth_moon.py -- --mode video --camera both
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
    configure_mp4_output,
    configure_png_output,
    inspect_scene_summary,
    set_linear_fcurves,
    set_smooth,
    write_scene_report,
)

EARTH_ORBIT_R = 7.2
MOON_ORBIT_R = 2.45
SUN_R = 1.60
EARTH_R = 1.05
MOON_R = 0.34
AXIAL_TILT_DEG = 23.4
MOON_INCLINATION_DEG = 6.0

HERO_OBJECTS_CLOSEUP = ["Sun_Core", "Earth", "Moon"]
HERO_OBJECTS_OVERVIEW = ["Sun_Core", "Earth", "Moon", "Earth_Orbit_Track"]


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    default_out = LAB_ROOT / ".local" / "02-sun-earth-moon"
    parser = argparse.ArgumentParser(description="Build & render Sun-Earth-Moon 3D demo.")
    parser.add_argument(
        "--mode",
        choices=("preview", "video"),
        default="preview",
        help="preview: save .blend + dual PNGs + scene_report.json; video: render MP4.",
    )
    parser.add_argument(
        "--camera",
        choices=("hero", "overview", "both"),
        default="both",
        help="Which camera to render in video mode.",
    )
    parser.add_argument(
        "--out-dir",
        default=str(default_out),
        help="Output directory for .blend, PNG, JSON report, and MP4.",
    )
    parser.add_argument("--frames", type=int, default=144, help="Total animation frames.")
    parser.add_argument("--fps", type=int, default=24, help="Animation FPS.")
    parser.add_argument("--width", type=int, default=1280, help="Render width.")
    parser.add_argument("--height", type=int, default=720, help="Render height.")
    return parser.parse_args(argv)


def reset_scene_keep_ui() -> None:
    """Reset objects while preserving Blender's standard GUI layout & Timeline."""
    bpy.ops.wm.read_factory_settings(use_empty=False)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for datablock_coll in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
        bpy.data.worlds,
        bpy.data.actions,
    ):
        for item in list(datablock_coll):
            if item.users == 0:
                datablock_coll.remove(item)


def new_shader_material(name: str) -> tuple[bpy.types.Material, bpy.types.NodeTree]:
    mat = bpy.data.materials.new(name=name)
    nt = mat.node_tree
    nt.nodes.clear()
    return mat, nt


def configure_starry_world(scene: bpy.types.Scene) -> None:
    """Deep space backdrop with crisp procedural stars and minimal ambient fill."""
    world = bpy.data.worlds.new("SpaceWorld")
    scene.world = world
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 1.0

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")

    # Star layer 1: crisp white/blue distant stars
    vor1 = nt.nodes.new("ShaderNodeTexVoronoi")
    vor1.inputs["Scale"].default_value = 165.0
    ramp1 = nt.nodes.new("ShaderNodeValToRGB")
    ramp1.color_ramp.elements[0].position = 0.0
    ramp1.color_ramp.elements[0].color = (1.0, 0.98, 0.94, 1.0)
    ramp1.color_ramp.elements[1].position = 0.075
    ramp1.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)

    # Star layer 2: sparse slightly larger bright stars
    vor2 = nt.nodes.new("ShaderNodeTexVoronoi")
    vor2.inputs["Scale"].default_value = 72.0
    ramp2 = nt.nodes.new("ShaderNodeValToRGB")
    ramp2.color_ramp.elements[0].position = 0.0
    ramp2.color_ramp.elements[0].color = (0.82, 0.92, 1.0, 1.0)
    ramp2.color_ramp.elements[1].position = 0.045
    ramp2.color_ramp.elements[1].color = (0.0, 0.0, 0.0, 1.0)

    # Very dark cosmic background so Earth/Moon night sides stay crisp
    nebula_noise = nt.nodes.new("ShaderNodeTexNoise")
    nebula_noise.inputs["Scale"].default_value = 2.6
    nebula_noise.inputs["Detail"].default_value = 4.0
    nebula_ramp = nt.nodes.new("ShaderNodeValToRGB")
    nebula_ramp.color_ramp.elements[0].position = 0.35
    nebula_ramp.color_ramp.elements[0].color = (0.002, 0.004, 0.011, 1.0)
    nebula_ramp.color_ramp.elements[1].position = 0.80
    nebula_ramp.color_ramp.elements[1].color = (0.008, 0.016, 0.036, 1.0)

    add_stars = nt.nodes.new("ShaderNodeMix")
    add_stars.data_type = "RGBA"
    add_stars.blend_type = "ADD"
    add_stars.inputs["Factor"].default_value = 1.0

    add_bg = nt.nodes.new("ShaderNodeMix")
    add_bg.data_type = "RGBA"
    add_bg.blend_type = "ADD"
    add_bg.inputs["Factor"].default_value = 1.0

    nt.links.new(tex_coord.outputs["Generated"], vor1.inputs["Vector"])
    nt.links.new(vor1.outputs["Distance"], ramp1.inputs["Fac"])
    nt.links.new(tex_coord.outputs["Generated"], vor2.inputs["Vector"])
    nt.links.new(vor2.outputs["Distance"], ramp2.inputs["Fac"])
    nt.links.new(tex_coord.outputs["Generated"], nebula_noise.inputs["Vector"])
    nt.links.new(nebula_noise.outputs["Fac"], nebula_ramp.inputs["Fac"])

    nt.links.new(ramp1.outputs["Color"], add_stars.inputs["A"])
    nt.links.new(ramp2.outputs["Color"], add_stars.inputs["B"])
    nt.links.new(nebula_ramp.outputs["Color"], add_bg.inputs["A"])
    nt.links.new(add_stars.outputs["Result"], add_bg.inputs["B"])
    nt.links.new(add_bg.outputs["Result"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def make_sun_material() -> bpy.types.Material:
    mat, nt = new_shader_material("Sun_Surface")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 3.4

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 6.0
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.68
    noise.inputs["Distortion"].default_value = 0.9

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.28
    ramp.color_ramp.elements[0].color = (0.90, 0.14, 0.01, 1.0)
    mid = ramp.color_ramp.elements.new(0.56)
    mid.color = (1.0, 0.48, 0.03, 1.0)
    ramp.color_ramp.elements[2].position = 0.84
    ramp.color_ramp.elements[2].color = (1.0, 0.88, 0.28, 1.0)

    nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def make_sun_corona_material() -> bpy.types.Material:
    """Soft solar halo fading smoothly to exact 0 alpha well before silhouette."""
    mat, nt = new_shader_material("Sun_Corona_Halo")
    mat.surface_render_method = "BLENDED"
    mat.use_transparent_shadow = False

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_shader = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1.0, 0.44, 0.04, 1.0)
    emit.inputs["Strength"].default_value = 2.6

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.50
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0

    # Clamp outer rim so alpha smoothly hits 0 before sphere edge
    map_r = nt.nodes.new("ShaderNodeMapRange")
    map_r.clamp = True
    map_r.inputs["From Min"].default_value = 0.22
    map_r.inputs["From Max"].default_value = 0.92
    map_r.inputs["To Min"].default_value = 0.0
    map_r.inputs["To Max"].default_value = 1.0

    pow_node = nt.nodes.new("ShaderNodeMath")
    pow_node.operation = "POWER"
    pow_node.inputs[1].default_value = 3.6
    mul_node = nt.nodes.new("ShaderNodeMath")
    mul_node.operation = "MULTIPLY"
    mul_node.inputs[1].default_value = 0.58

    nt.links.new(lw.outputs["Facing"], inv.inputs[1])
    nt.links.new(inv.outputs["Value"], map_r.inputs["Value"])
    nt.links.new(map_r.outputs["Result"], pow_node.inputs[0])
    nt.links.new(pow_node.outputs["Value"], mul_node.inputs[0])
    nt.links.new(mul_node.outputs["Value"], mix_shader.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix_shader.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_shader.inputs[2])
    nt.links.new(mix_shader.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_earth_material() -> bpy.types.Material:
    """Vibrant storybook/planetarium Earth: oceans, continents, highlands, polar caps."""
    mat, nt = new_shader_material("Earth_Surface")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")

    # Continent mask via 3D fractal noise
    land_noise = nt.nodes.new("ShaderNodeTexNoise")
    land_noise.inputs["Scale"].default_value = 2.35
    land_noise.inputs["Detail"].default_value = 8.0
    land_noise.inputs["Roughness"].default_value = 0.56
    land_noise.inputs["Distortion"].default_value = 0.25

    land_ramp = nt.nodes.new("ShaderNodeValToRGB")
    land_ramp.color_ramp.elements[0].position = 0.44
    land_ramp.color_ramp.elements[0].color = (0.02, 0.14, 0.46, 1.0)  # Deep ocean
    c_shallow = land_ramp.color_ramp.elements.new(0.505)
    c_shallow.color = (0.04, 0.34, 0.72, 1.0)  # Coastal ocean
    c_green = land_ramp.color_ramp.elements.new(0.535)
    c_green.color = (0.11, 0.54, 0.20, 1.0)  # Lush land
    c_desert = land_ramp.color_ramp.elements.new(0.67)
    c_desert.color = (0.64, 0.56, 0.26, 1.0)  # Warm highlands / desert
    land_ramp.color_ramp.elements[-1].position = 0.78
    land_ramp.color_ramp.elements[-1].color = (0.86, 0.86, 0.88, 1.0)  # High mountain snow

    # Polar ice caps from |Z| of Object coordinates (Earth radius = 1.05)
    sep_xyz = nt.nodes.new("ShaderNodeSeparateXYZ")
    abs_z = nt.nodes.new("ShaderNodeMath")
    abs_z.operation = "ABSOLUTE"
    ice_ramp = nt.nodes.new("ShaderNodeValToRGB")
    ice_ramp.color_ramp.elements[0].position = 0.82
    ice_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    ice_ramp.color_ramp.elements[1].position = 0.92
    ice_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)

    mix_ice = nt.nodes.new("ShaderNodeMix")
    mix_ice.data_type = "RGBA"
    mix_ice.inputs["B"].default_value = (0.92, 0.96, 1.0, 1.0)

    # Ocean is glossy (low roughness), land is matte (higher roughness)
    rough_ramp = nt.nodes.new("ShaderNodeValToRGB")
    rough_ramp.color_ramp.elements[0].position = 0.49
    rough_ramp.color_ramp.elements[0].color = (0.22, 0.22, 0.22, 1.0)  # Ocean sheen
    rough_ramp.color_ramp.elements[1].position = 0.54
    rough_ramp.color_ramp.elements[1].color = (0.80, 0.80, 0.80, 1.0)  # Matte land

    # Subtle elevation bump on continents
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.12
    bump.inputs["Distance"].default_value = 0.02

    nt.links.new(tex_coord.outputs["Object"], land_noise.inputs["Vector"])
    nt.links.new(land_noise.outputs["Fac"], land_ramp.inputs["Fac"])
    nt.links.new(land_noise.outputs["Fac"], rough_ramp.inputs["Fac"])
    nt.links.new(land_noise.outputs["Fac"], bump.inputs["Height"])

    nt.links.new(tex_coord.outputs["Object"], sep_xyz.inputs["Vector"])
    nt.links.new(sep_xyz.outputs["Z"], abs_z.inputs[0])
    nt.links.new(abs_z.outputs["Value"], ice_ramp.inputs["Fac"])

    nt.links.new(ice_ramp.outputs["Color"], mix_ice.inputs["Factor"])
    nt.links.new(land_ramp.outputs["Color"], mix_ice.inputs["A"])
    nt.links.new(mix_ice.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(rough_ramp.outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_earth_clouds_material() -> bpy.types.Material:
    mat, nt = new_shader_material("Earth_Clouds")
    mat.surface_render_method = "BLENDED"
    mat.use_transparent_shadow = False

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.98, 0.99, 1.0, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.92

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 3.8
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.58
    noise.inputs["Distortion"].default_value = 0.55

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.56
    ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    ramp.color_ramp.elements[1].position = 0.76
    ramp.color_ramp.elements[1].color = (0.72, 0.72, 0.72, 1.0)

    nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Alpha"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_atmosphere_material() -> bpy.types.Material:
    """Thin sky-blue Fresnel rim glow around Earth."""
    mat, nt = new_shader_material("Earth_Atmosphere")
    mat.surface_render_method = "BLENDED"
    mat.use_transparent_shadow = False

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_shader = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (0.18, 0.62, 1.0, 1.0)
    emit.inputs["Strength"].default_value = 1.6

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.25
    pow_node = nt.nodes.new("ShaderNodeMath")
    pow_node.operation = "POWER"
    pow_node.inputs[1].default_value = 3.5
    mul_node = nt.nodes.new("ShaderNodeMath")
    mul_node.operation = "MULTIPLY"
    mul_node.inputs[1].default_value = 0.55

    nt.links.new(lw.outputs["Facing"], pow_node.inputs[0])
    nt.links.new(pow_node.outputs["Value"], mul_node.inputs[0])
    nt.links.new(mul_node.outputs["Value"], mix_shader.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix_shader.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_shader.inputs[2])
    nt.links.new(mix_shader.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_moon_material() -> bpy.types.Material:
    """Cratered lunar regolith with maria patches and sharp shadow response."""
    mat, nt = new_shader_material("Moon_Surface")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.94

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")

    # Lunar dark maria vs light highlands
    maria = nt.nodes.new("ShaderNodeTexNoise")
    maria.inputs["Scale"].default_value = 3.2
    maria.inputs["Detail"].default_value = 6.0
    maria.inputs["Roughness"].default_value = 0.6

    color_ramp = nt.nodes.new("ShaderNodeValToRGB")
    color_ramp.color_ramp.elements[0].position = 0.36
    color_ramp.color_ramp.elements[0].color = (0.34, 0.34, 0.36, 1.0)  # Dark lunar maria
    color_ramp.color_ramp.elements[1].position = 0.66
    color_ramp.color_ramp.elements[1].color = (0.84, 0.83, 0.79, 1.0)  # Bright highlands

    # Voronoi craters for bump relief
    craters = nt.nodes.new("ShaderNodeTexVoronoi")
    craters.inputs["Scale"].default_value = 11.0
    crater_ramp = nt.nodes.new("ShaderNodeValToRGB")
    crater_ramp.color_ramp.elements[0].position = 0.0
    crater_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    rim = crater_ramp.color_ramp.elements.new(0.28)
    rim.color = (0.95, 0.95, 0.95, 1.0)
    crater_ramp.color_ramp.elements[-1].position = 0.45
    crater_ramp.color_ramp.elements[-1].color = (0.55, 0.55, 0.55, 1.0)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.45
    bump.inputs["Distance"].default_value = 0.03

    nt.links.new(tex_coord.outputs["Object"], maria.inputs["Vector"])
    nt.links.new(maria.outputs["Fac"], color_ramp.inputs["Fac"])
    nt.links.new(color_ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nt.links.new(tex_coord.outputs["Object"], craters.inputs["Vector"])
    nt.links.new(craters.outputs["Distance"], crater_ramp.inputs["Fac"])
    nt.links.new(crater_ramp.outputs["Color"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_emissive_material(
    name: str,
    color: tuple[float, float, float, float],
    strength: float,
) -> bpy.types.Material:
    mat, nt = new_shader_material(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = color
    emit.inputs["Strength"].default_value = strength
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def make_translucent_orbit_material(
    name: str,
    color: tuple[float, float, float, float],
    strength: float,
    alpha: float,
) -> bpy.types.Material:
    mat, nt = new_shader_material(name)
    mat.surface_render_method = "BLENDED"
    mat.use_transparent_shadow = False
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_shader = nt.nodes.new("ShaderNodeMixShader")
    mix_shader.inputs["Fac"].default_value = alpha
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = color
    emit.inputs["Strength"].default_value = strength
    nt.links.new(transp.outputs["BSDF"], mix_shader.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_shader.inputs[2])
    nt.links.new(mix_shader.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_pin_marker(
    name: str,
    parent: bpy.types.Object,
    lat_deg: float,
    lon_deg: float,
    head_color: tuple[float, float, float, float],
) -> None:
    """Attach a vivid kid-friendly 3D mini flag on Earth's surface to track Day/Night."""
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    nx = math.cos(lat) * math.cos(lon)
    ny = math.cos(lat) * math.sin(lon)
    nz = math.sin(lat)
    normal = Vector((nx, ny, nz)).normalized()
    quat = normal.to_track_quat("Z", "Y")

    mast_len = 0.36
    base_pos = normal * EARTH_R
    mast_pos = base_pos + normal * (mast_len * 0.5)
    head_pos = base_pos + normal * (mast_len + 0.04)

    pole_mat = make_emissive_material(f"{name}_Pole_Mat", (0.94, 0.96, 1.0, 1.0), 1.4)
    flag_mat = make_emissive_material(f"{name}_Flag_Mat", head_color, 1.85)

    bpy.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=0.017, depth=mast_len, location=mast_pos
    )
    mast = bpy.context.active_object
    mast.name = f"{name}_Mast"
    mast.rotation_euler = quat.to_euler()
    mast.visible_shadow = False
    set_smooth(mast, True)
    mast.data.materials.append(pole_mat)
    mast.parent = parent

    # Small glowing finial sphere at top of flagpole
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=20, ring_count=12, radius=0.042, location=head_pos
    )
    finial = bpy.context.active_object
    finial.name = f"{name}_Finial"
    finial.visible_shadow = False
    set_smooth(finial, True)
    finial.data.materials.append(flag_mat)
    finial.parent = parent

    # Triangular 3D pennant flag waving off the mast (parented to mast local coords)
    mesh = bpy.data.meshes.new(f"{name}_Pennant_Mesh")
    z_top = mast_len * 0.5
    z_bot = z_top - 0.19
    verts = [
        (0.0, -0.008, z_top),
        (0.0, 0.008, z_top),
        (0.0, -0.008, z_bot),
        (0.0, 0.008, z_bot),
        (0.28, -0.005, 0.5 * (z_top + z_bot)),
        (0.28, 0.005, 0.5 * (z_top + z_bot)),
    ]
    faces = [
        (0, 2, 4),
        (1, 5, 3),
        (0, 1, 3, 2),
        (0, 4, 5, 1),
        (2, 3, 5, 4),
    ]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    flag_obj = bpy.data.objects.new(f"{name}_Flag", mesh)
    bpy.context.collection.objects.link(flag_obj)
    flag_obj.visible_shadow = False
    flag_obj.data.materials.append(flag_mat)
    flag_obj.parent = mast


def build_sun_earth_moon(frames: int) -> dict[str, bpy.types.Object]:
    end_key = frames + 1

    # 1. SUN at origin (mesh casts NO shadow so internal Point Light shines cleanly)
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=SUN_R, location=(0.0, 0.0, 0.0)
    )
    sun = bpy.context.active_object
    sun.name = "Sun_Core"
    sun.visible_shadow = False
    set_smooth(sun, True)
    sun.data.materials.append(make_sun_material())

    # Gentle slow sun spin
    sun.rotation_euler = (0.0, 0.0, 0.0)
    sun.keyframe_insert("rotation_euler", frame=1)
    sun.rotation_euler = (0.0, 0.0, 2.0 * math.pi)
    sun.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(sun)

    # Outer glowing solar corona shell
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=SUN_R * 1.65, location=(0.0, 0.0, 0.0)
    )
    corona = bpy.context.active_object
    corona.name = "Sun_Corona"
    corona.visible_shadow = False
    set_smooth(corona, True)
    corona.data.materials.append(make_sun_corona_material())

    # Primary Sunlight Point Light at Sun center
    bpy.ops.object.light_add(type="POINT", location=(0.0, 0.0, 0.0))
    sun_light = bpy.context.active_object
    sun_light.name = "Sun_Light"
    sun_light.data.energy = 6800.0
    sun_light.data.color = (1.0, 0.96, 0.88)
    sun_light.data.shadow_soft_size = 0.25
    sun_light.data.use_shadow = True

    # Earth orbital track ring around Sun
    bpy.ops.mesh.primitive_torus_add(
        major_segments=160,
        minor_segments=16,
        major_radius=EARTH_ORBIT_R,
        minor_radius=0.013,
        location=(0.0, 0.0, 0.0),
    )
    earth_track = bpy.context.active_object
    earth_track.name = "Earth_Orbit_Track"
    earth_track.visible_shadow = False
    set_smooth(earth_track, True)
    earth_track.data.materials.append(
        make_translucent_orbit_material(
            "Earth_Orbit_Mat", (0.20, 0.68, 1.0, 1.0), strength=1.2, alpha=0.52
        )
    )

    # 2. EARTH ORBIT RIG (keeps Earth's 23.4 deg tilt fixed in inertial space)
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    earth_orbit_pivot = bpy.context.active_object
    earth_orbit_pivot.name = "Earth_Orbit_Pivot"

    earth_orbit_pivot.rotation_euler = (0.0, 0.0, 0.0)
    earth_orbit_pivot.keyframe_insert("rotation_euler", frame=1)
    earth_orbit_pivot.rotation_euler = (0.0, 0.0, 2.0 * math.pi)
    earth_orbit_pivot.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(earth_orbit_pivot)

    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(EARTH_ORBIT_R, 0.0, 0.0))
    earth_pos_marker = bpy.context.active_object
    earth_pos_marker.name = "Earth_Pos_Marker"
    earth_pos_marker.parent = earth_orbit_pivot

    # Inertial root follows Earth's location without inheriting orbital rotation
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(EARTH_ORBIT_R, 0.0, 0.0))
    earth_inertial = bpy.context.active_object
    earth_inertial.name = "Earth_Inertial_Root"
    copy_loc = earth_inertial.constraints.new(type="COPY_LOCATION")
    copy_loc.target = earth_pos_marker

    # Fixed 23.4 deg axial tilt (always points toward Polaris)
    bpy.ops.object.empty_add(
        type="PLAIN_AXES",
        location=(0.0, 0.0, 0.0),
        rotation=(0.0, math.radians(AXIAL_TILT_DEG), 0.0),
    )
    earth_tilt = bpy.context.active_object
    earth_tilt.name = "Earth_Axial_Tilt_23_4"
    earth_tilt.parent = earth_inertial

    # Visible glowing axis rod & North Pole beacon so kids clearly see the tilt
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=24, radius=0.018, depth=EARTH_R * 2.85, location=(0.0, 0.0, 0.0)
    )
    axis_rod = bpy.context.active_object
    axis_rod.name = "Earth_Axis_Rod"
    axis_rod.visible_shadow = False
    set_smooth(axis_rod, True)
    axis_rod.data.materials.append(
        make_emissive_material("Axis_Rod_Mat", (0.78, 0.92, 1.0, 1.0), 1.8)
    )
    axis_rod.parent = earth_tilt

    bpy.ops.mesh.primitive_cone_add(
        vertices=24,
        radius1=0.065,
        radius2=0.0,
        depth=0.14,
        location=(0.0, 0.0, EARTH_R * 1.46),
    )
    north_tip = bpy.context.active_object
    north_tip.name = "North_Pole_Arrow"
    north_tip.visible_shadow = False
    set_smooth(north_tip, True)
    north_tip.data.materials.append(
        make_emissive_material("North_Arrow_Mat", (1.0, 0.82, 0.18, 1.0), 3.0)
    )
    north_tip.parent = earth_tilt

    # Earth daily spin pivot (6 full days per orbit -> 1 second/day at 144f/24fps)
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    earth_spin = bpy.context.active_object
    earth_spin.name = "Earth_Daily_Spin"
    earth_spin.parent = earth_tilt

    earth_spin.rotation_euler = (0.0, 0.0, 0.0)
    earth_spin.keyframe_insert("rotation_euler", frame=1)
    earth_spin.rotation_euler = (0.0, 0.0, 6.0 * 2.0 * math.pi)
    earth_spin.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(earth_spin)

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=72, ring_count=36, radius=EARTH_R, location=(0.0, 0.0, 0.0)
    )
    earth = bpy.context.active_object
    earth.name = "Earth"
    # Prevent scaled-up Earth from artificially eclipsing every Full Moon;
    # Earth's own day/night hemisphere shading remains 100% crisp via Sun_Light.
    earth.visible_shadow = False
    set_smooth(earth, True)
    earth.data.materials.append(make_earth_material())
    earth.parent = earth_spin

    # Kid-friendly day/night flags on opposite sides of Northern Hemisphere
    make_pin_marker(
        "Flag_China_Red",
        earth_spin,
        lat_deg=34.0,
        lon_deg=155.0,
        head_color=(1.0, 0.04, 0.04, 1.0),
    )
    make_pin_marker(
        "Flag_Opposite_Blue",
        earth_spin,
        lat_deg=34.0,
        lon_deg=-25.0,
        head_color=(0.02, 0.62, 1.0, 1.0),
    )

    # Drifting wispy clouds
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=EARTH_R * 1.022, location=(0.0, 0.0, 0.0)
    )
    clouds = bpy.context.active_object
    clouds.name = "Earth_Clouds"
    clouds.visible_shadow = False
    set_smooth(clouds, True)
    clouds.data.materials.append(make_earth_clouds_material())
    clouds.parent = earth_tilt

    clouds.rotation_euler = (0.0, 0.0, 0.0)
    clouds.keyframe_insert("rotation_euler", frame=1)
    clouds.rotation_euler = (0.0, 0.0, 5.0 * 2.0 * math.pi)
    clouds.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(clouds)

    # Atmosphere blue Fresnel rim
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64, ring_count=32, radius=EARTH_R * 1.06, location=(0.0, 0.0, 0.0)
    )
    atmo = bpy.context.active_object
    atmo.name = "Earth_Atmosphere"
    atmo.visible_shadow = False
    set_smooth(atmo, True)
    atmo.data.materials.append(make_atmosphere_material())
    atmo.parent = earth_tilt

    # 3. MOON ORBIT RIG (6 deg orbital tilt so Full Moon is clearly illuminated)
    bpy.ops.object.empty_add(
        type="PLAIN_AXES",
        location=(0.0, 0.0, 0.0),
        rotation=(math.radians(MOON_INCLINATION_DEG), 0.0, 0.0),
    )
    moon_plane = bpy.context.active_object
    moon_plane.name = "Moon_Orbit_Plane_6deg"
    moon_plane.parent = earth_inertial

    bpy.ops.mesh.primitive_torus_add(
        major_segments=120,
        minor_segments=16,
        major_radius=MOON_ORBIT_R,
        minor_radius=0.010,
        location=(0.0, 0.0, 0.0),
    )
    moon_track = bpy.context.active_object
    moon_track.name = "Moon_Orbit_Track"
    moon_track.visible_shadow = False
    set_smooth(moon_track, True)
    moon_track.data.materials.append(
        make_translucent_orbit_material(
            "Moon_Orbit_Mat", (0.88, 0.92, 1.0, 1.0), strength=1.1, alpha=0.48
        )
    )
    moon_track.parent = moon_plane

    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    moon_pivot = bpy.context.active_object
    moon_pivot.name = "Moon_Orbit_Pivot"
    moon_pivot.parent = moon_plane

    # 2 full lunar months per orbit (3 seconds per full moon-phase cycle)
    moon_pivot.rotation_euler = (0.0, 0.0, math.radians(-55.0))
    moon_pivot.keyframe_insert("rotation_euler", frame=1)
    moon_pivot.rotation_euler = (0.0, 0.0, math.radians(-55.0) + 2.0 * 2.0 * math.pi)
    moon_pivot.keyframe_insert("rotation_euler", frame=end_key)
    set_linear_fcurves(moon_pivot)

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=48, ring_count=24, radius=MOON_R, location=(MOON_ORBIT_R, 0.0, 0.0)
    )
    moon = bpy.context.active_object
    moon.name = "Moon"
    set_smooth(moon, True)
    moon.data.materials.append(make_moon_material())
    moon.parent = moon_pivot

    return {
        "sun": sun,
        "earth_orbit_pivot": earth_orbit_pivot,
        "earth_inertial": earth_inertial,
        "moon": moon,
    }


def build_cameras(
    scene: bpy.types.Scene, refs: dict[str, bpy.types.Object]
) -> dict[str, bpy.types.Object]:
    # Camera 1: Planetarium Solar System Overview
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.0, 0.0, 0.0))
    sun_target = bpy.context.active_object
    sun_target.name = "Target_Solar_Center"

    bpy.ops.object.camera_add(location=(0.0, -19.2, 12.8))
    cam_overview = bpy.context.active_object
    cam_overview.name = "Cam_1_Overview"
    cam_overview.data.lens = 35.0
    cam_overview.data.clip_end = 500.0
    t1 = cam_overview.constraints.new(type="TRACK_TO")
    t1.target = sun_target
    t1.track_axis = "TRACK_NEGATIVE_Z"
    t1.up_axis = "UP_Y"

    # Camera 2: Hero Earth-Moon Day/Night & Moon Phase Follow Cam
    orbit_pivot = refs["earth_orbit_pivot"]
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(4.9, 0.0, 0.0))
    hero_target = bpy.context.active_object
    hero_target.name = "Target_Earth_Moon_Hero"
    hero_target.parent = orbit_pivot

    bpy.ops.object.camera_add(location=(7.8, -9.2, 2.75))
    cam_hero = bpy.context.active_object
    cam_hero.name = "Cam_2_DayNight_Moon"
    cam_hero.data.lens = 25.0
    cam_hero.data.clip_end = 500.0
    cam_hero.parent = orbit_pivot
    t2 = cam_hero.constraints.new(type="TRACK_TO")
    t2.target = hero_target
    t2.track_axis = "TRACK_NEGATIVE_Z"
    t2.up_axis = "UP_Y"

    # Camera 3: Earth-side view watching Moon phases directly
    bpy.ops.object.camera_add(location=(0.0, 0.0, 1.45))
    cam_moon = bpy.context.active_object
    cam_moon.name = "Cam_3_Moon_Phases"
    cam_moon.data.lens = 48.0
    cam_moon.data.clip_end = 500.0
    cam_moon.parent = refs["earth_inertial"]
    t3 = cam_moon.constraints.new(type="TRACK_TO")
    t3.target = refs["moon"]
    t3.track_axis = "TRACK_NEGATIVE_Z"
    t3.up_axis = "UP_Y"

    scene.camera = cam_hero
    return {
        "overview": cam_overview,
        "hero": cam_hero,
        "moon": cam_moon,
    }


def configure_viewport_for_interactive_play() -> None:
    """Set 3D Viewport in saved .blend to Rendered EEVEE camera view for instant play."""
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                for space in area.spaces:
                    if space.type == "VIEW_3D":
                        space.shading.type = "RENDERED"
                        space.overlay.show_relationship_lines = False
                        space.region_3d.view_perspective = "CAMERA"


def configure_eevee_render(
    scene: bpy.types.Scene,
    *,
    width: int,
    height: int,
    fps: int,
    frames: int,
) -> None:
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 32
    scene.eevee.taa_samples = 16

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = frames

    configure_agx_color_management(
        scene,
        look="AgX - Medium High Contrast",
        exposure=0.0,
    )


def render_mp4(
    scene: bpy.types.Scene,
    camera: bpy.types.Object,
    out_path: Path,
) -> float:
    scene.camera = camera
    configure_mp4_output(scene, out_path, crf="HIGH", preset="GOOD")
    t0 = time.perf_counter()
    bpy.ops.render.render(animation=True)
    return time.perf_counter() - t0


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    reset_scene_keep_ui()
    scene = bpy.context.scene
    configure_starry_world(scene)
    refs = build_sun_earth_moon(args.frames)
    cams = build_cameras(scene, refs)
    configure_eevee_render(
        scene,
        width=args.width,
        height=args.height,
        fps=args.fps,
        frames=args.frames,
    )
    configure_viewport_for_interactive_play()

    blend_path = out_dir / "sun_earth_moon.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    print(f"[SEM] Saved interactive project: {blend_path}")

    if args.mode == "preview":
        preview_frame = min(10, args.frames)

        # Deterministic dual-camera spatial introspection report for LLM verification
        hero_report = inspect_scene_summary(
            scene,
            camera=cams["hero"],
            frame=preview_frame,
            hero_names=HERO_OBJECTS_CLOSEUP,
        )
        overview_report = inspect_scene_summary(
            scene,
            camera=cams["overview"],
            frame=preview_frame,
            hero_names=HERO_OBJECTS_OVERVIEW,
        )
        combined_report = {
            "blender_version": hero_report["blender_version"],
            "engine": hero_report["engine"],
            "frame": preview_frame,
            "warnings": hero_report["warnings"] + overview_report["warnings"],
            "cameras": {
                "hero": hero_report,
                "overview": overview_report,
            },
        }
        report_path = out_dir / "scene_report.json"
        write_scene_report(combined_report, report_path)
        print(
            f"[SEM] Scene report: {report_path} "
            f"(warnings={len(combined_report['warnings'])})"
        )
        for warning in combined_report["warnings"]:
            print(f"[SEM][WARN] {warning}")

        # Preview 1: Hero Earth-Moon Day/Night + Moon phases
        hero_png = out_dir / "preview_daynight_moon.png"
        scene.camera = cams["hero"]
        configure_png_output(scene, hero_png)
        scene.frame_set(preview_frame)
        t0 = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        print(f"[SEM] Rendered hero preview: {hero_png} ({time.perf_counter() - t0:.2f}s)")

        # Preview 2: Solar System Overview
        over_png = out_dir / "preview_overview.png"
        scene.camera = cams["overview"]
        configure_png_output(scene, over_png)
        scene.frame_set(preview_frame)
        t1 = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        print(f"[SEM] Rendered overview preview: {over_png} ({time.perf_counter() - t1:.2f}s)")
    else:
        if args.camera in ("hero", "both"):
            mp4 = out_dir / "video_1_daynight_moon.mp4"
            dt = render_mp4(scene, cams["hero"], mp4)
            print(f"[SEM] Rendered {mp4} ({args.frames}f @ {args.fps}fps in {dt:.2f}s)")
        if args.camera in ("overview", "both"):
            mp4 = out_dir / "video_2_solar_overview.mp4"
            dt = render_mp4(scene, cams["overview"], mp4)
            print(f"[SEM] Rendered {mp4} ({args.frames}f @ {args.fps}fps in {dt:.2f}s)")


if __name__ == "__main__":
    main()
