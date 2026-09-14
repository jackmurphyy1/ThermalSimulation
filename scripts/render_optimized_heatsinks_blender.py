#!/usr/bin/env python3
"""Blender product-preview render of the optimized-heatsinks thermal card.

Run headless:
  /Applications/Blender.app/Contents/MacOS/Blender -b -P \
      scripts/render_optimized_heatsinks_blender.py

Reads the STL meshes + colour manifest written by
`render_optimized_heatsinks_export.py` and renders a single hero PNG to
  ThermalSimExpansion11/renders/heatsinks_optimized_1200lfm.png

CAD-mesh render rules honoured (tessellated CAD has hard edges, no UVs):
  * FLAT shading only -- every polygon use_smooth=False, so blanket
    smooth-shading never dishes the flat fin faces or bulges the box edges.
  * NO anisotropy on the copper BSDF -- a UV-less mesh would otherwise get a
    radial tangent -> star/pinwheel highlight around the origin.
"""
import json
import os
import sys

import bpy
import mathutils

HERE = os.path.dirname(os.path.abspath(bpy.data.filepath or __file__))
# When run via `-P`, __file__ is the script path; derive ROOT from it.
SCRIPT = os.path.abspath(__file__) if "__file__" in globals() else HERE
ROOT = os.path.dirname(os.path.dirname(SCRIPT))
RENDER_DIR = os.path.join(ROOT, "ThermalSimExpansion11", "renders")
MANIFEST = os.path.join(RENDER_DIR, "_meshes", "manifest.json")
OUT_PNG = os.path.join(RENDER_DIR, "heatsinks_optimized_1200lfm.png")

RES_X, RES_Y = 1600, 1000
SAMPLES = 96
# (name, camera offset direction from target)
VIEWS = [
    ("heatsinks_optimized_1200lfm", mathutils.Vector((0.45, -1.0, 0.55))),   # hero 3/4
    ("heatsinks_optimized_1200lfm_fincomb", mathutils.Vector((1.0, -0.28, 0.32))),  # end-on fin comb
]


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name, rgb, metallic):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    r, g, b = rgb
    bsdf.inputs["Base Color"].default_value = (r, g, b, 1.0)
    bsdf.inputs["Metallic"].default_value = float(metallic)
    # rougher for matte parts, satiny for metal; NO anisotropy (avoid pinwheel)
    bsdf.inputs["Roughness"].default_value = 0.35 if metallic > 0.5 else 0.6
    if "Anisotropic" in bsdf.inputs:
        bsdf.inputs["Anisotropic"].default_value = 0.0
    return mat


def import_stl(path):
    before = set(bpy.data.objects)
    bpy.ops.wm.stl_import(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    return new[0] if new else bpy.context.active_object


def main():
    reset_scene()
    with open(MANIFEST) as fh:
        items = json.load(fh)

    objs = []
    gmin = mathutils.Vector((1e9, 1e9, 1e9))
    gmax = mathutils.Vector((-1e9, -1e9, -1e9))
    for it in items:
        obj = import_stl(it["stl"])
        obj.name = it["name"]
        mat = make_material(it["name"] + "_mat", it["rgb"], it["metallic"])
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        # FLAT shading -- never smooth-all on tessellated CAD
        for poly in obj.data.polygons:
            poly.use_smooth = False
        objs.append(obj)
        for corner in obj.bound_box:
            w = obj.matrix_world @ mathutils.Vector(corner)
            gmin = mathutils.Vector((min(gmin[i], w[i]) for i in range(3)))
            gmax = mathutils.Vector((max(gmax[i], w[i]) for i in range(3)))

    center = (gmin + gmax) * 0.5
    size = gmax - gmin
    max_dim = max(size)

    # ---- backdrop floor just under the card ----
    bpy.ops.mesh.primitive_plane_add(size=max_dim * 6,
                                     location=(center.x, center.y, gmin.z - 0.2))
    floor = bpy.context.active_object
    floor.data.materials.append(make_material("floor_mat", (0.30, 0.31, 0.34), 0.0))

    # ---- camera + framing + render, once per view ----
    scene = bpy.context.scene
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.type = "ORTHO"
    cam_data.clip_end = max_dim * 12
    cam = bpy.data.objects.new("Cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    aspect = RES_X / RES_Y

    def frame_and_render(name, view_dir):
        offset = view_dir.normalized()
        cam.location = center + offset * (max_dim * 2.5)
        look = center - cam.location
        rot = look.to_track_quat("-Z", "Y")
        cam.rotation_euler = rot.to_euler()
        right = rot @ mathutils.Vector((1, 0, 0))
        up = rot @ mathutils.Vector((0, 1, 0))
        ex = ey = 0.0
        for o in objs:
            for corner in o.bound_box:
                w = o.matrix_world @ mathutils.Vector(corner)
                d = w - cam.location
                ex = max(ex, abs(d.dot(right)))
                ey = max(ey, abs(d.dot(up)))
        cam_data.ortho_scale = max(2 * ex, 2 * ey * aspect) * 1.12
        out = os.path.join(RENDER_DIR, name + ".png")
        scene.render.filepath = out
        print("[render] view=%s bbox min=%s max=%s max_dim=%.1f ortho=%.1f"
              % (name, tuple(round(v, 1) for v in gmin),
                 tuple(round(v, 1) for v in gmax), max_dim, cam_data.ortho_scale))
        bpy.ops.render.render(write_still=True)
        print("[render] wrote", out)

    # ---- lighting ----
    world = bpy.data.worlds.new("W")
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (0.72, 0.75, 0.80, 1.0)
    bg.inputs["Strength"].default_value = 0.6
    bpy.context.scene.world = world

    sun_d = bpy.data.lights.new("Sun", "SUN")
    sun_d.energy = 3.2
    sun_d.angle = 0.12
    sun = bpy.data.objects.new("Sun", sun_d)
    sun.rotation_euler = mathutils.Euler((0.6, 0.2, -0.9))
    bpy.context.scene.collection.objects.link(sun)

    area_d = bpy.data.lights.new("Fill", "AREA")
    area_d.energy = 400.0
    area_d.size = max_dim
    fill = bpy.data.objects.new("Fill", area_d)
    fill.location = center + mathutils.Vector((-0.6, 0.8, 1.0)) * max_dim
    flook = center - fill.location
    fill.rotation_euler = flook.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(fill)

    # ---- render settings ----
    scene.render.engine = "CYCLES"
    try:
        scene.cycles.device = "CPU"
    except Exception:
        pass
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.render.resolution_x = RES_X
    scene.render.resolution_y = RES_Y
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "AgX" if "AgX" in [
        v.name for v in scene.view_settings.bl_rna.properties["view_transform"].enum_items
    ] else "Filmic"
    scene.render.image_settings.file_format = "PNG"
    os.makedirs(RENDER_DIR, exist_ok=True)

    for name, view_dir in VIEWS:
        frame_and_render(name, view_dir)


if __name__ == "__main__":
    main()
