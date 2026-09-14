"""
blender_render_job.py -- runs INSIDE Blender (``bpy``), not the FreeCAD venv.
============================================================================
Driven by ``blender_render.py`` via::

    blender --background --python blender_render_job.py -- <config.json>

The single argument after ``--`` is a JSON file produced by
``blender_render.py`` describing what to render. This script:

  1. wipes the scene and imports the glTF/glb the FreeCAD side exported,
  2. assigns a Principled-BSDF material per object from the config's
     ``materials`` map (matched by object-name substring),
  3. builds a *scale-invariant* studio rig -- gradient world for ambient
     + reflections, key / fill / rim area lights, and a soft floor --
     sized relative to the imported model's bounding sphere so it works
     for a 2 mm cap or a 300 mm board with no tuning,
  4. frames a 3/4 hero camera on the bounding box,
  5. renders with Cycles on the GPU (Metal on Apple silicon) + denoise.

Everything is wrapped in try/except with prints to stderr so the parent
process can surface failures; a non-zero exit means "no image written".
"""

import bpy
import sys
import os
import json
import math
from mathutils import Vector


def _log(*a):
    print("[blender_render_job]", *a)
    sys.stdout.flush()


def _argv_after_ddash():
    argv = sys.argv
    if "--" in argv:
        return argv[argv.index("--") + 1:]
    return []


# ----------------------------------------------------------------------
#  Material handling
# ----------------------------------------------------------------------
def _set_bsdf_input(bsdf, names, value):
    """Set the first matching Principled-BSDF input (names differ across
    Blender versions, e.g. 'Transmission' -> 'Transmission Weight')."""
    for n in names:
        if n in bsdf.inputs:
            try:
                bsdf.inputs[n].default_value = value
                return True
            except Exception:
                pass
    return False


def _make_material(name, pbr):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        for n in nt.nodes:
            if n.type == "BSDF_PRINCIPLED":
                bsdf = n
                break
    if bsdf is None:
        return mat
    bc = pbr.get("base_color", [0.8, 0.8, 0.8])
    _set_bsdf_input(bsdf, ["Base Color"], (bc[0], bc[1], bc[2], 1.0))
    _set_bsdf_input(bsdf, ["Metallic"], float(pbr.get("metallic", 0.0)))
    roughness = float(pbr.get("roughness", 0.5))
    _set_bsdf_input(bsdf, ["Roughness"], roughness)
    tr = float(pbr.get("transmission", 0.0))
    if tr > 0.0:
        _set_bsdf_input(bsdf, ["Transmission Weight", "Transmission"], tr)
    aniso = float(pbr.get("anisotropic", 0.0))
    if aniso > 0.0:
        # Stretches the specular highlight directionally (brushed-metal look).
        _set_bsdf_input(bsdf, ["Anisotropic"], aniso)
        # CRITICAL: pin the anisotropy tangent to a fixed axis. With no UV
        # map the Principled BSDF defaults to a RADIAL tangent pinwheeling
        # around the object origin, which makes the highlight form a star/
        # cross centred on the part (dark fore/aft, bright left/right
        # radiating from the centre). A uniform world-X tangent makes the
        # streak run consistently along the brush direction instead.
        _set_axis_tangent(nt, bsdf, vec=(1.0, 0.0, 0.0))
    if pbr.get("brushed"):
        _add_brushed_grain(nt, bsdf, base_roughness=roughness)
    if pbr.get("textured"):
        _add_plastic_grain(nt, bsdf)
    if pbr.get("texture_maps"):
        _apply_texture_set(nt, bsdf, pbr["texture_maps"], base_color=bc,
                           tile_mm=float(pbr.get("texture_tile_mm", 6.0)))
    if pbr.get("worn"):
        _add_worn(nt, bsdf)
    return mat


def _set_axis_tangent(nt, bsdf, *, vec=(1.0, 0.0, 0.0)):
    """Feed the Principled-BSDF Tangent input a uniform world-space vector
    so anisotropy runs along a fixed axis (no radial-around-origin star).
    A constant vector projected onto each face's tangent plane is uniform
    on the flat lid and never singular at the centre -- unlike the default
    radial tangent or a UV tangent (we have no UVs on tessellated CAD)."""
    if "Tangent" not in bsdf.inputs:
        return
    try:
        comb = nt.nodes.new("ShaderNodeCombineXYZ")
        comb.inputs[0].default_value = vec[0]
        comb.inputs[1].default_value = vec[1]
        comb.inputs[2].default_value = vec[2]
        nt.links.new(comb.outputs["Vector"], bsdf.inputs["Tangent"])
    except Exception as e:
        _log("axis-tangent setup failed:", e)



def _add_brushed_grain(nt, bsdf, *, strength=1.5, base_roughness=0.45):
    """Add a LINEAR brushed-metal grain running along the part's long (X)
    axis -- the standard "black brushed metal" node recipe.

    A flat metallic face with no texture renders as featureless satin paint.
    We drive a Noise texture from OBJECT coordinates through a Mapping node
    that is heavily STRETCHED along X (so the pattern is near-constant ALONG
    the brush) and finely tiled across Y/Z (so it varies rapidly ACROSS it)
    -> many tight parallel streaks = a clean linear brush. That lengthwise
    noise then does TWO things:

      (1) ROUGHNESS STREAKS (the dominant brushed signature) -- a ColorRamp
          maps the noise into crisp glossy/dull bands feeding the BSDF
          Roughness, so lengthwise lines are alternately mirror-bright and
          matte and reflections smear into visible parallel streaks. This,
          together with the BSDF Anisotropic highlight stretch + world-X
          tangent, is what makes the brush OBVIOUS rather than flat satin.
      (2) BUMP -- a SUBTLE directional bump perturbs the normal so the grain
          catches a little light (kept low, ~0.07, so it never lumps the
          silhouette or dishes the flat lid).
    """
    tex = nt.nodes.new("ShaderNodeTexCoord")

    def _streak_noise(scale, distortion, detail=8.0, roughness=0.92):
        """One lengthwise streak field: Object coords (in MM) stretched nearly
        CONSTANT along X (long streaks) and fine across Z/Y (thin lines), with
        DISTORTION so the lines waver irregularly instead of marching straight."""
        m = nt.nodes.new("ShaderNodeMapping")
        try:
            m.inputs["Scale"].default_value = scale
        except Exception:
            pass
        nz = nt.nodes.new("ShaderNodeTexNoise")
        try:
            nz.inputs["Detail"].default_value = detail
            if "Roughness" in nz.inputs:
                nz.inputs["Roughness"].default_value = roughness
            if "Distortion" in nz.inputs:
                nz.inputs["Distortion"].default_value = distortion
        except Exception:
            pass
        nt.links.new(tex.outputs["Object"], m.inputs["Vector"])
        nt.links.new(m.outputs["Vector"], nz.inputs["Vector"])
        return nz

    # IRREGULAR brush: a real brushed finish is NEVER evenly-spaced parallel
    # columns. Combine TWO streak fields at INCOMMENSURATE across-frequencies
    # (1.0 vs 0.61 -> their beat never repeats over the card) and give each a
    # high DISTORTION so the lines wander -> no repetitive ranks. (CRITICAL:
    # Object coords are in MM, so the across-scale is ~1, not 55 -- a 55 averages
    # to smooth grey.) Average them, then drive roughness + a subtle bump.
    # ACROSS-axis frequency must stay RESOLVABLE at the camera distance. On a
    # full-card hero shot a ~300 mm cover spans ~1500 px, so a 1 mm streak
    # period (old across-scale ~1.0) is already near sub-pixel and averages to
    # smooth grey (the AGENTS.md (0.18,55,55) trap). Coarsen the across-scale to
    # ~0.4/0.3 -> ~2.5-3.5 mm streaks that actually read as a brush. ALONG-axis
    # frequency is raised (0.008 -> ~0.02) to kill the old ~125 mm single broad
    # hump that warped the glossy mirror into a "sheet-metal bend"; the streaks
    # stay long (period ~40-50 mm) but no longer fold the reflection. Lower
    # DISTORTION keeps the lines reading as straight brush, not blobby warps.
    n1 = _streak_noise((0.020, 0.42, 0.46), distortion=0.9)
    n2 = _streak_noise((0.028, 0.29, 0.32), distortion=1.1, detail=9.0)
    add = nt.nodes.new("ShaderNodeMath"); add.operation = "ADD"
    nt.links.new(n1.outputs["Fac"], add.inputs[0])
    nt.links.new(n2.outputs["Fac"], add.inputs[1])
    half = nt.nodes.new("ShaderNodeMath"); half.operation = "MULTIPLY"
    half.inputs[1].default_value = 0.5
    nt.links.new(add.outputs[0], half.inputs[0])
    grain = half.outputs[0]

    # The cover must read as a BASELINE PERFECT-BLACK SHINY metal whose brushed
    # look comes from INDENTATIONS that catch the light -- NOT from roughness
    # streaks (those make a dull grey with darker lines, which the user rejected).
    # So we do NOT touch Roughness here (the base material stays uniformly shiny);
    # the irregular grain drives ONLY a BUMP. A steep ColorRamp first sharpens the
    # grain into crisp groove lines, so the bump reads as fine indentations rather
    # than soft undulations; on the shiny black they bend the reflection into
    # bright, wavy, non-repetitive brush lines.
    sharp = nt.nodes.new("ShaderNodeValToRGB")
    try:
        scr = sharp.color_ramp
        scr.elements[0].position = 0.42
        scr.elements[1].position = 0.58
    except Exception:
        pass
    nt.links.new(grain, sharp.inputs["Fac"])

    bump = nt.nodes.new("ShaderNodeBump")
    try:
        bump.inputs["Strength"].default_value = strength
    except Exception:
        pass
    nt.links.new(sharp.outputs["Color"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])




def _add_plastic_grain(nt, bsdf, *, strength=0.2, scale=2.5):
    """Fine ISOTROPIC micro-bump for injection-molded plastic. A reflective
    plastic part (e.g. a DDR socket / connector body) with a perfectly smooth
    normal reads as a CG mirror; a subtle random bump breaks the reflection so
    it reads as real molded plastic. Isotropic (no direction) -- unlike the
    lengthwise brushed-metal grain."""
    tex = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    try:
        noise.inputs["Scale"].default_value = scale
        if "Detail" in noise.inputs:
            noise.inputs["Detail"].default_value = 2.0
    except Exception:
        pass
    nt.links.new(tex.outputs["Object"], noise.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    try:
        bump.inputs["Strength"].default_value = strength
        if "Distance" in bump.inputs:
            bump.inputs["Distance"].default_value = 0.03
    except Exception:
        pass
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    if "Normal" in bsdf.inputs:
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _apply_texture_set(nt, bsdf, maps, *, base_color, tile_mm=6.0):
    """Box-project a PBR texture set (BaseColor/Roughness/Displacement) onto
    the BSDF. 1 BU == 1 mm (the scale fix), so the texture tiles every
    ``tile_mm`` mm. BaseColor is MULTIPLIED by the material diffuse so a light
    plastic texture tints to the part colour (e.g. black IC epoxy)."""
    def _img(path, noncolor):
        try:
            im = bpy.data.images.load(path, check_existing=True)
            im.colorspace_settings.name = "Non-Color" if noncolor else "sRGB"
            return im
        except Exception as e:
            _log("texture load failed:", path, e)
            return None
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    s = 1.0 / max(tile_mm, 1e-3)
    try:
        mp.inputs["Scale"].default_value = (s, s, s)
    except Exception:
        pass
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    def tex(path, noncolor):
        im = _img(path, noncolor)
        if not im:
            return None
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = im
        n.projection = "BOX"
        n.projection_blend = 0.3
        nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])
        return n

    if maps.get("base"):
        b = tex(maps["base"], False)
        if b:
            mix = nt.nodes.new("ShaderNodeMixRGB")
            mix.blend_type = "MULTIPLY"
            mix.inputs["Fac"].default_value = 1.0
            mix.inputs["Color2"].default_value = (base_color[0], base_color[1],
                                                  base_color[2], 1.0)
            nt.links.new(b.outputs["Color"], mix.inputs["Color1"])
            nt.links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])
    if maps.get("rough"):
        r = tex(maps["rough"], True)
        if r and "Roughness" in bsdf.inputs:
            nt.links.new(r.outputs["Color"], bsdf.inputs["Roughness"])
    if maps.get("disp"):
        d = tex(maps["disp"], True)
        if d:
            bump = nt.nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = 0.30
            if "Distance" in bump.inputs:
                bump.inputs["Distance"].default_value = 0.02
            nt.links.new(d.outputs["Color"], bump.inputs["Height"])
            if "Normal" in bsdf.inputs:
                nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _add_worn(nt, bsdf):
    """Make a silkscreen marking read laser-etched: a noise mask fades patches
    of the text toward a dark ablated tone (uneven coverage), instead of a
    crisp uniform decal. Drives the BSDF Base Color."""
    cur = bsdf.inputs["Base Color"].default_value
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    try:
        noise.inputs["Scale"].default_value = 3.0     # mm (1 BU == 1 mm)
        if "Detail" in noise.inputs:
            noise.inputs["Detail"].default_value = 4.0
    except Exception:
        pass
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    try:
        ramp.color_ramp.elements[0].position = 0.42
        ramp.color_ramp.elements[1].position = 0.66
    except Exception:
        pass
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    mix = nt.nodes.new("ShaderNodeMixRGB")
    mix.inputs["Color1"].default_value = (0.07, 0.07, 0.07, 1.0)   # ablated/faded
    mix.inputs["Color2"].default_value = (cur[0], cur[1], cur[2], 1.0)
    nt.links.new(ramp.outputs["Color"], mix.inputs["Fac"])
    nt.links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])


def _import_ply(filepath):
    """Import a .ply and return the newly-created mesh object. Handles the
    operator rename between Blender versions (wm.ply_import vs
    import_mesh.ply)."""
    before = set(bpy.data.objects)
    if hasattr(bpy.ops.wm, "ply_import"):
        bpy.ops.wm.ply_import(filepath=filepath)
    else:
        bpy.ops.import_mesh.ply(filepath=filepath)
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    return new[0] if new else None


def _auto_smooth(obj, angle_deg=30.0):
    """Smooth shading that KEEPS hard edges sharper than ``angle_deg``.

    Blanket ``polygon.use_smooth = True`` averages vertex normals across
    EVERY edge, which (a) rounds off 90-degree box edges -- the PCB / gold
    fingers 'bulge' -- and (b) dishes large flat faces -- the lid looks
    like it curves toward the recessed AMD logo because the flat-top
    normals get blended into the recess walls. An Edge Split modifier
    splits edges above the angle so those stay crisp, while gentle
    curvature (BGA balls, fillets) still renders smooth.

    Edge Split is pure data-API, so it works reliably in ``--background``
    on every Blender version. (The modern ``shade_smooth_by_angle``
    operator needs a UI context headless Blender doesn't always provide,
    so we use it only as a secondary path.)"""
    me = obj.data
    for p in me.polygons:
        p.use_smooth = True
    try:
        mod = obj.modifiers.new(name="AutoSmooth", type="EDGE_SPLIT")
        mod.use_edge_angle = True
        mod.use_edge_sharp = False
        mod.split_angle = math.radians(angle_deg)
        return
    except Exception as e:
        _log("auto-smooth edge-split unavailable, trying operator:", e)
    try:
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle_deg))
    except Exception as e:
        _log("auto-smooth operator failed (leaving blanket smooth):", e)



# ----------------------------------------------------------------------
#  Scene scaffolding
# ----------------------------------------------------------------------
def _scene_bounds(mesh_objs):
    """World-space bbox min/max over all mesh objects."""
    mn = Vector((1e18, 1e18, 1e18))
    mx = Vector((-1e18, -1e18, -1e18))
    for o in mesh_objs:
        for corner in o.bound_box:
            w = o.matrix_world @ Vector(corner)
            mn.x, mn.y, mn.z = min(mn.x, w.x), min(mn.y, w.y), min(mn.z, w.z)
            mx.x, mx.y, mx.z = max(mx.x, w.x), max(mx.y, w.y), max(mx.z, w.z)
    center = (mn + mx) * 0.5
    radius = max((mx - center).length, 1e-6)
    return mn, mx, center, radius


def _build_world(strength, top, bottom, camera_black=False):
    world = bpy.data.worlds.new("StudioWorld")
    bpy.context.scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = strength
    # Vertical gradient environment so metals reflect a soft sky->floor
    # falloff instead of a flat colour.
    texco = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (bottom[0], bottom[1], bottom[2], 1)
    ramp.color_ramp.elements[1].position = 0.75
    ramp.color_ramp.elements[1].color = (top[0], top[1], top[2], 1)
    nt.links.new(texco.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    if camera_black:
        # PURE-BLACK background to the camera, but the dim gradient is still
        # seen by glossy/diffuse rays so metals keep a soft environment
        # reflection (otherwise they go dead-flat). A Light Path "Is Camera
        # Ray" mix routes black to the camera and the gradient to everything
        # else -- this is what makes "black background" actually black instead
        # of a dark-grey lit world.
        lp = nt.nodes.new("ShaderNodeLightPath")
        mix = nt.nodes.new("ShaderNodeMixRGB")
        mix.inputs["Color2"].default_value = (0.0, 0.0, 0.0, 1.0)
        nt.links.new(ramp.outputs["Color"], mix.inputs["Color1"])
        nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
        nt.links.new(mix.outputs["Color"], bg.inputs["Color"])
    else:
        nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def _add_area_light(name, loc, target, energy, size, color=(1, 1, 1)):
    data = bpy.data.lights.new(name, type="AREA")
    data.energy = energy
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    d = (Vector(target) - Vector(loc))
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return obj


def _add_sun_light(name, loc, target, energy, *, angle_deg=2.0,
                   color=(1, 1, 1)):
    """A directional SUN aimed from ``loc`` toward ``target``.

    Why a sun (not another area light): a sun has a tiny ANGULAR size, so
    (a) it casts crisp, realistic parallel shadows and (b) a mirror/polished
    surface returns its reflection as a tight, bright GLINT -- exactly what
    makes the polished-silver logo SPARKLE and streaks the brushed-black lid,
    which a big soft area light can never do (it only ever reflects as a dull
    even blob). Only the sun's ROTATION matters; ``loc`` just defines the
    aim direction. ``angle_deg`` is the solar disk size: small = sharper
    shadow + tighter glint."""
    data = bpy.data.lights.new(name, type="SUN")
    data.energy = energy
    data.color = color
    try:
        data.angle = math.radians(angle_deg)
    except Exception:
        pass
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    d = (Vector(target) - Vector(loc))
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return obj


def _add_spot_light(name, loc, target, energy, *, spot_deg=55.0, blend=0.5,
                    radius=0.0, color=(1, 1, 1)):
    """A cone SPOT aimed from ``loc`` toward ``target``.

    Why a spot is what creates SHADOW/GRADIENT on a flat face: a flat face
    lit by a SUN (parallel rays) or by a DISTANT/BROAD light is uniformly
    illuminated -- every point gets the same intensity, so it renders as one
    flat colour. A spot is a POINT source with (a) inverse-square falloff and
    (b) a CONE that only covers PART of the face, so it makes a bright POOL
    that fades into shadow across the surface. ``spot_deg`` is the full cone
    angle; ``blend`` softens the cone edge (0=hard, 1=very soft); ``radius``
    is the source size (bigger -> softer penumbra)."""
    data = bpy.data.lights.new(name, type="SPOT")
    data.energy = energy
    data.color = color
    data.spot_size = math.radians(spot_deg)
    data.spot_blend = blend
    try:
        data.shadow_soft_size = radius
    except Exception:
        pass
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    d = (Vector(target) - Vector(loc))
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return obj


def _set_cycles_invisible_to_camera(obj):
    """Make a helper plane a STUDIO REFLECTOR / FLAG: the camera never sees
    it (so it doesn't appear in frame) and it casts no shadow, but glossy +
    diffuse rays still see it -- so a metallic surface REFLECTS it. This is the
    digital version of a photographer's softbox / black flag held just out of
    frame to shape the highlight on a chrome / brushed-metal part.

    Ray-visibility moved API location across Blender versions, so set both."""
    for attr in ("visible_camera", "visible_shadow"):
        try:
            setattr(obj, attr, False)
        except Exception:
            pass
    try:
        obj.cycles_visibility.camera = False
        obj.cycles_visibility.shadow = False
    except Exception:
        pass


def _add_reflector_card(name, loc, target, size, strength, *,
                        c_lo=(0.02, 0.02, 0.03), c_hi=(1.0, 1.0, 1.0),
                        grad_lo=0.15, grad_hi=0.85):
    """A camera-invisible EMISSIVE panel that the metal cover reflects as a
    smooth bright->dim GRADIENT (a studio softbox with a graduated face).

    A flat metallic panel cannot be 'lit' into a bright pool -- it shows the
    REFLECTION of whatever faces it. Reflecting a uniform environment -> a flat
    tone. So we give it something STRUCTURED to reflect: a big emissive card
    whose face ramps from dim (``c_lo``) to bright (``c_hi``) along its local
    X. The cover then mirrors that ramp as a diagonal bright-to-dark sweep --
    the non-uniform shading the user wants, and the way real product shots of
    black-anodised metal are made. ``strength`` is the emission radiance."""
    mesh = bpy.data.meshes.new(name + "Mesh")
    s = size * 0.5
    mesh.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)],
                     [], [(0, 1, 2, 3)])
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    # Aim the plane's +Z (its emitting normal) at the target (the cover).
    obj.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat(
        "Z", "Y").to_euler()
    mat = bpy.data.materials.new(name + "Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = strength
    # Gradient across the card's local X (Generated coords 0..1).
    texco = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    cr = ramp.color_ramp
    cr.elements[0].position = grad_lo
    cr.elements[0].color = (c_lo[0], c_lo[1], c_lo[2], 1.0)
    cr.elements[1].position = grad_hi
    cr.elements[1].color = (c_hi[0], c_hi[1], c_hi[2], 1.0)
    nt.links.new(texco.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["X"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    obj.data.materials.append(mat)
    _set_cycles_invisible_to_camera(obj)
    return obj


def _add_dark_flag(name, loc, target, size):
    """A camera-invisible BLACK panel (a photographer's 'flag' / negative
    fill). The cover reflects it as a DARK band -- essential on a BRIGHT
    (white) background, where the cover would otherwise mirror the bright
    world uniformly and stay flat. With a flag on one side and the bright
    reflector card on the other, the cover shows a real bright->dark sweep on
    EVERY background, not just the dim black one."""
    mesh = bpy.data.meshes.new(name + "Mesh")
    s = size * 0.5
    mesh.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)],
                     [], [(0, 1, 2, 3)])
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat(
        "Z", "Y").to_euler()
    mat = bpy.data.materials.new(name + "Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf:
        _set_bsdf_input(bsdf, ["Base Color"], (0.0, 0.0, 0.0, 1.0))
        _set_bsdf_input(bsdf, ["Metallic"], 0.0)
        _set_bsdf_input(bsdf, ["Roughness"], 1.0)
        _set_bsdf_input(bsdf, ["Specular IOR Level", "Specular"], 0.0)
    obj.data.materials.append(mat)
    _set_cycles_invisible_to_camera(obj)
    return obj


def _build_lighting(center, radius, *, mult=1.0, key_offset=None,
                    key_world_z=None, key_size_r=0.22, sun_energy=4.0,
                    key_energy_mult=1.0, fill_energy_mult=1.0,
                    spot_energy_mult=1.0, spot_deg=55.0, spot_blend=0.5,
                    softbox_energy_mult=1.0, reflector_strength=11.0,
                    reflector_z=None):
    c = Vector(center)
    R = radius
    # Energies scale with R^2 (irradiance ~ power / distance^2, and the
    # lights sit ~a few R away). Tuned so AgX gives bright but unclipped
    # metal highlights. ``mult`` brightens everything (e.g. for a black
    # background, where there is no bounce from a bright world/floor).
    e = (R * R) * 30.0 * mult

    if key_world_z is not None:
        # ---- Dedicated STANDING-CARD rig (Oriole GPU HyperCard) ----------
        # The broad lid FACE points -Y toward the hero camera and is
        # brushed_black_aluminum -- a METAL (metallic=1.0, roughness~0.38).
        # Metal has almost NO diffuse response, so a lamp shining ON it does
        # NOT paint a bright pool; the cover's tone is the (slightly blurred)
        # REFLECTION of whatever faces it. A SUN (parallel rays) or a big
        # frontal area light therefore just gives a flat, uniform sheen -- the
        # "completely flat colour" + "Fill over-lighting the top" the user saw.
        #
        # Real product shots of black-anodised metal SHAPE it with REFLECTORS,
        # not lamps: a bright softbox held to one side and a black flag to the
        # other, so the panel mirrors a smooth bright->dark SWEEP. We build the
        # digital equivalent -- two CAMERA-INVISIBLE cards in the cover's
        # reflection path (so they never show in frame, only in the metal):
        #   * ReflectorCard -- a big EMISSIVE card, graded bright->dim across
        #                its face, on the +X / upper-front side. Its reflection
        #                is the bright part of the sweep. THIS is what breaks
        #                the flat cover (and it works on white OR black, since
        #                it's reflected directly, independent of the world).
        #   * DarkFlag   -- a big BLACK card on the -X / lower-front side. The
        #                cover mirrors it as the DARK part of the sweep -- vital
        #                on a white background, where the cover would otherwise
        #                mirror the bright world uniformly and go flat again.
        # Lamps then only do what lamps do well on metal -- crisp GLINTS:
        #   * Key  -- a SMALL bright area light -> the sharp glint that makes
        #             the polished-silver AMD logo / step-trim sparkle.
        #   * KeySun -- a modest crisp SUN: hard, realistic shadows on the 3D
        #             COMPONENTS + one tight sparkle.
        #   * Fill -- now GENUINELY dim and SMALL, parked low to one side, so it
        #             only lifts the deepest component shadows and can NOT wash
        #             the cover flat (the old big frontal Fill was the culprit).
        rz = float(reflector_z) if reflector_z is not None else float(key_world_z)
        cover_pt = Vector((c.x, c.y, rz))   # aim helpers at the cover face

        # Bright graded softbox card: in front (-Y), pushed to +X and a little
        # high, tilted to face the cover. Large + close so its reflection
        # covers the whole cover and its gradient reads as a diagonal sweep.
        refl_loc = c + Vector((1.45, -1.55, 0.75)) * R
        _add_reflector_card("ReflectorCard", refl_loc, cover_pt,
                            size=R * 4.4,
                            strength=reflector_strength * softbox_energy_mult,
                            c_lo=(0.02, 0.02, 0.03), c_hi=(1.0, 0.99, 0.97),
                            grad_lo=0.10, grad_hi=0.95)
        # Black negative-fill flag on the opposite (-X / low) front side so the
        # far side of the cover reflects black -> the dark end of the sweep.
        # Big + close so it occludes a wide chunk of the (possibly bright white)
        # world from the cover's reflection -- that is what keeps the dark side
        # dark even on a white background.
        flag_loc = c + Vector((-1.15, -1.15, -0.7)) * R
        _add_dark_flag("DarkFlag", flag_loc, cover_pt, size=R * 6.2)

        # Small close Key glint (sparkles the polished-silver logo/trim).
        ko = Vector(tuple(key_offset)) if key_offset else Vector((0.8, -2.0, 0.4))
        key_loc = c + ko * R
        key_loc = Vector((key_loc.x, key_loc.y, float(key_world_z)))
        _add_area_light("Key", key_loc, cover_pt,
                        energy=e * 0.5 * key_energy_mult,
                        size=R * float(key_size_r), color=(1.0, 0.98, 0.95))
        # Modest crisp sun: crisp component shadows + a single sharp sparkle.
        _add_sun_light("KeySun", c + Vector((0.7, -2.4, 0.8)) * R, c,
                       energy=sun_energy * mult, angle_deg=2.0,
                       color=(1.0, 0.97, 0.92))
        # Genuinely dim + SMALL fill, parked low-left, aimed at the lower
        # components (not the cover) so it lifts shadow without flooding metal.
        _add_area_light("Fill", c + Vector((-1.7, -2.2, -0.5)) * R,
                        c + Vector((-0.3, 0.0, -0.6)) * R,
                        energy=e * 0.05 * fill_energy_mult, size=R * 1.2,
                        color=(0.92, 0.95, 1.0))
        return

    # ---- Default rig (MI350 etc.: flat parts viewed from above) -----------
    # ``key_offset`` (in units of R) lets a caller move the KEY light.
    # Defaults to the original front-left-top key.
    ko = Vector(tuple(key_offset)) if key_offset else Vector((-1.6, -1.9, 2.2))
    key_loc = c + ko * R
    _add_area_light("Key",  key_loc, c,
                    energy=e * 1.0, size=R * 2.2, color=(1.0, 0.98, 0.95))
    _add_area_light("Fill", c + Vector((2.2, -1.2, 0.9)) * R, c,
                    energy=e * 0.35, size=R * 3.0, color=(0.92, 0.95, 1.0))
    _add_area_light("Rim",  c + Vector((0.6, 2.4, 1.6)) * R, c,
                    energy=e * 0.8, size=R * 1.6, color=(1.0, 1.0, 1.0))
    _add_area_light("Top",  c + Vector((0.0, 0.0, 3.2)) * R, c,
                    energy=e * 0.5, size=R * 4.0, color=(1.0, 1.0, 1.0))


def _build_studio_lighting(center, radius, *, mult=1.0, key_world_z=None,
                           reflector_strength=14.0, sun_energy=3.0,
                           fill_energy_mult=1.0, key_energy_mult=1.0,
                           key_offset=None, key_size_r=2.2):
    """BRIGHT, EVEN product-shot rig for the blue-hero look (the AMD MI350P
    marketing shot), as opposed to ``_build_lighting``'s moody-dark standing-
    card rig.

    The target is NOT a moody black shot -- it is a brightly, evenly lit studio
    card on a colour backdrop. So instead of a dim world + tiny glints + a black
    negative-fill flag (which keep the cover dark), this rig floods the card
    with soft light and shapes the metal cover with a BRIGHT graded reflector:

      * ReflectorCard -- a big camera-invisible emissive panel, graded
        bright->dim, parked upper-front. The brushed-metal cover mirrors it as
        the broad bright->dark SHEEN SWEEP (a light can't paint a pool on metal;
        the cover shows the reflection of this softbox). ``c_lo`` is kept GREY
        (not black) so the dark end of the sweep is still a luminous gunmetal,
        not black.
      * Key  -- a big SOFT area softbox, upper-front-left: the main modelling
        light + a soft broad highlight on the bracket / components.
      * Fill -- a big soft frontal-right fill so the lower half / components are
        well exposed (no crushed blacks like the moody rig).
      * KeySun -- a crisp sun for the sharp chrome GLINT on the polished-silver
        AMD logo + the realistic contact shadow on the floor.
      * Rim  -- a high back-rim that pops the top edge off the background.

    The bright gradient WORLD (set by the "blue" preset) does the ambient and
    supplies the soft environment reflection the metals need.
    """
    c = Vector(center)
    R = radius
    e = (R * R) * 30.0 * mult
    rz = float(key_world_z) if key_world_z is not None else c.z
    cover_pt = Vector((c.x, c.y, rz))

    # Broad bright sheen sweep across the brushed cover. Big + close + tilted to
    # face the cover; c_lo near-black so the sweep runs bright->dark on the black
    # cover (not a uniform wash). The brushed anisotropy stretches its reflection
    # into the lengthwise streaks.
    _add_reflector_card("ReflectorCard", c + Vector((0.55, -1.6, 1.05)) * R,
                        cover_pt, size=R * 2.4, strength=reflector_strength,
                        c_lo=(0.02, 0.02, 0.03), c_hi=(1.0, 1.0, 1.0),
                        grad_lo=0.05, grad_hi=0.97)
    # FRONTAL softbox -- a big, fairly uniform emissive card on the CAMERA side,
    # filling the broad face's reflection cone. This is what makes the FLAT
    # high-reflectivity silver (the AMD wordmark + shelf) read BRIGHT: a flat
    # mirror facing the camera otherwise reflects the dark space behind the lens
    # and goes dark. The black cover (base ~0.05) only returns ~5% of it, so it
    # stays dark -- the base-colour gap keeps cover and silver separated. Kept
    # camera-invisible so it never shows in frame.
    _add_reflector_card("FrontSoftbox", c + Vector((-0.65, -1.9, 0.35)) * R,
                        cover_pt, size=R * 1.35,
                        strength=reflector_strength * 0.42,
                        c_lo=(0.85, 0.86, 0.92), c_hi=(1.0, 1.0, 1.0),
                        grad_lo=0.2, grad_hi=0.9)
    # Small reflector on the RIGHT edge: the concentrated left reflector leaves
    # the Oriole/PRISM marks + silver shelf in the dark, so this lights just that
    # band (aimed at the +X edge) so the orange "Oriole" + the silver shelf with
    # black "PRISM 6.4Tbps" read, without re-flooding the black cover.
    _add_reflector_card("MarkLight", c + Vector((1.75, -1.7, 0.45)) * R,
                        c + Vector((0.95, 0.0, 0.12)) * R, size=R * 1.5,
                        strength=reflector_strength * 0.7,
                        c_lo=(0.45, 0.46, 0.52), c_hi=(1.0, 1.0, 1.0),
                        grad_lo=0.2, grad_hi=0.9)

    # Main soft key softbox, upper-front-left. DIM: a shiny-black mirror reflects
    # any big area light as a grey wash, so the Key is kept low -- the reflector +
    # frontal softbox carry the cover sheen / glints / silver, and the base-colour
    # gap keeps the silver bright. Raise key_energy_mult if components crush.
    ko = Vector(tuple(key_offset)) if key_offset else Vector((-1.25, -2.4, 1.35))
    _add_area_light("Key", c + ko * R, cover_pt,
                    energy=e * 0.22 * key_energy_mult,
                    size=R * float(key_size_r), color=(1.0, 0.99, 0.97))
    # Soft frontal fill (front-right) -- DIM, just lifts the component shadows
    # without washing the shiny cover to grey.
    _add_area_light("Fill", c + Vector((1.9, -2.1, 0.25)) * R, c,
                    energy=e * 0.16 * fill_energy_mult, size=R * 3.4,
                    color=(0.95, 0.97, 1.0))
    # Sun for the glint on the polished-silver logo/trim + the engraving rake.
    # A LARGE angular size (8 deg) so the CONTACT SHADOW is soft/blurred (the
    # user found the old razor shadow too sharp). The engraving still reads:
    # its recess walls are <0.3 mm tall, so the penumbra there is ~0.3*tan(8)
    # = 0.04 mm (negligible), while the ground shadow of the ~110 mm-tall card
    # gets a wide, soft penumbra.
    _add_sun_light("KeySun", c + Vector((-0.95, -1.6, 0.80)) * R, c,
                   energy=sun_energy * mult, angle_deg=8.0,
                   color=(1.0, 0.98, 0.94))
    # High back-rim to separate the top edge from the background -- DIM (it too
    # reflects off the shiny cover).
    _add_area_light("Rim", c + Vector((0.5, 0.4, 2.5)) * R, c,
                    energy=e * 0.18, size=R * 2.4, color=(1.0, 1.0, 1.0))


def _build_floor(mn, center, radius, color, *, mode="diffuse"):
    """Floor plane under the model. ``mode``:
      * ``"diffuse"``        -- soft matte studio floor (default),
      * ``"shadow_catcher"`` -- invisible except for the part's own contact
        shadow (with ``film_transparent`` -> a transparent PNG carrying only
        the drop shadow, ready to composite over white in PowerPoint),
      * ``"glossy"``         -- dark, slightly reflective "black glass" floor
        that grounds the part with a tasteful reflection (marketing look).
    """
    plane = bpy.data.meshes.new("FloorMesh")
    s = radius * 30.0
    z = mn.z
    verts = [(-s + center.x, -s + center.y, z), (s + center.x, -s + center.y, z),
             (s + center.x, s + center.y, z), (-s + center.x, s + center.y, z)]
    plane.from_pydata(verts, [], [(0, 1, 2, 3)])
    plane.update()
    obj = bpy.data.objects.new("Floor", plane)
    bpy.context.scene.collection.objects.link(obj)
    if mode == "shadow_catcher":
        # Cycles shadow catcher: the plane renders ONLY the shadow the part
        # casts on it, written into the alpha when film_transparent is on.
        try:
            obj.is_shadow_catcher = True
        except Exception as e:
            _log("shadow catcher unavailable on this Blender:", e)
    mat = bpy.data.materials.new("FloorMat")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        _set_bsdf_input(bsdf, ["Base Color"], (color[0], color[1], color[2], 1))
        _set_bsdf_input(bsdf, ["Metallic"], 0.0)
        _set_bsdf_input(bsdf, ["Roughness"], 0.18 if mode == "glossy" else 0.55)
    obj.data.materials.append(mat)
    return obj


def _setup_backdrop_composite(scene, color):
    """Composite the rendered (transparent-film) image over a FLAT CONSTANT
    colour so the background is perfectly uniform and CANNOT be affected by
    scene lighting or stray reflections (an optional alternative to the
    camera-colour world used by the ``black`` preset).

    Blender 5.0 reworked the scene compositor into a NODE GROUP: there is no
    ``scene.node_tree`` and no ``CompositorNodeComposite`` node any more --
    instead a ``CompositorNodeTree`` is assigned to
    ``scene.compositing_node_group`` and its result leaves through a
    ``NodeGroupOutput`` (+ an interface output socket). We build that, with a
    fallback to the legacy ``scene.node_tree`` API on Blender <= 4.x.
    Returns True on success.
    """
    rgba = (color[0], color[1], color[2], 1.0)

    def _wire_alpha_over(over, rl_image_socket, links):
        """Put the flat colour BEHIND the render. Blender 5.0 renamed/reordered
        the AlphaOver sockets to ('Background', 'Foreground', 'Factor', ...) --
        the old code addressed them as inputs[1]/inputs[2] and so fed the render
        into the FACTOR socket (background stayed a default grey). Address by
        NAME, with index fallbacks for older Blender ('Image' x2)."""
        bg = over.inputs.get("Background")
        fg = over.inputs.get("Foreground")
        if bg is None or fg is None:
            # Legacy: two sockets both named 'Image' -> [1]=lower, [2]=upper.
            bg, fg = over.inputs[1], over.inputs[2]
        bg.default_value = rgba
        links.new(rl_image_socket, fg)
        return over.outputs["Image"]

    try:
        if hasattr(scene, "compositing_node_group"):
            ng = bpy.data.node_groups.new("StudioComposite",
                                          "CompositorNodeTree")
            scene.compositing_node_group = ng
            ng.interface.new_socket(name="Image", in_out="OUTPUT",
                                    socket_type="NodeSocketColor")
            rl = ng.nodes.new("CompositorNodeRLayers")
            over = ng.nodes.new("CompositorNodeAlphaOver")
            gout = ng.nodes.new("NodeGroupOutput")
            out_sock = _wire_alpha_over(over, rl.outputs["Image"], ng.links)
            ng.links.new(out_sock, gout.inputs[0])
        else:
            scene.use_nodes = True
            nt = scene.node_tree
            nt.nodes.clear()
            rl = nt.nodes.new("CompositorNodeRLayers")
            over = nt.nodes.new("CompositorNodeAlphaOver")
            comp = nt.nodes.new("CompositorNodeComposite")
            out_sock = _wire_alpha_over(over, rl.outputs["Image"], nt.links)
            nt.links.new(out_sock, comp.inputs["Image"])
        scene.render.use_compositing = True
        return True
    except Exception as e:
        _log("backdrop composite setup failed:", e)
        return False


def _build_camera(center, radius, *, lens_mm, direction):
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.lens = lens_mm
    cam_data.sensor_width = 36.0
    cam = bpy.data.objects.new("Cam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam

    d = Vector(direction).normalized()
    fov = 2.0 * math.atan((cam_data.sensor_width / 2.0) / lens_mm)
    dist = (radius / math.sin(fov / 2.0)) * 1.18
    loc = Vector(center) + d * dist
    cam.location = loc
    aim = (Vector(center) - loc)
    cam.rotation_euler = aim.to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_start = max(dist - radius * 4.0, radius * 0.001)
    cam_data.clip_end = dist + radius * 50.0
    return cam


_VIEW_DIRS = {
    "iso":      (-1.0, -1.0, 0.75),
    "iso_left": (1.0, -1.0, 0.75),
    "front":    (0.0, -1.0, 0.18),
    "top":      (0.0, -0.001, 1.0),
    "right":    (1.0, 0.0, 0.18),
    "hero":     (-0.75, -1.0, 0.55),
    # Flatter, lower 3/4 for the bright blue marketing hero: closer to head-on
    # to the broad cover face (small +Z so we only just look over the top edge)
    # and less swung to the left than ``hero``, matching the AMD MI350P shot.
    # Pair with a LONG lens (~115 mm) so perspective stays gentle.
    "hero_blue": (-0.5, -1.0, 0.08),
}


# ----------------------------------------------------------------------
#  Render
# ----------------------------------------------------------------------
def _enable_gpu():
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dtype in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = dtype
                break
            except Exception:
                continue
        try:
            prefs.refresh_devices()
        except Exception:
            pass
        any_on = False
        for d in prefs.devices:
            d.use = True
            any_on = any_on or (d.type != "CPU")
        return any_on
    except Exception as e:
        _log("GPU enable failed:", e)
        return False


def main():
    args = _argv_after_ddash()
    if not args:
        _log("no config json passed")
        sys.exit(2)
    cfg = json.load(open(args[0]))

    out = cfg["out"]
    width = int(cfg.get("width", 1920))
    height = int(cfg.get("height", 1200))
    samples = int(cfg.get("samples", 128))
    engine = cfg.get("engine", "CYCLES")
    film_transparent = bool(cfg.get("film_transparent", False))
    view = cfg.get("view", "hero")
    lens = float(cfg.get("lens_mm", 80.0))
    want_floor = bool(cfg.get("floor", True))
    parts = cfg.get("parts", [])
    default_pbr = cfg.get("default_material",
                          {"base_color": [0.6, 0.6, 0.62],
                           "metallic": 0.0, "roughness": 0.5})

    # --- Background preset -----------------------------------------------
    # ``background`` (optional) selects a studio look; when absent the legacy
    # gradient-world + grey-floor behaviour is preserved (other builders).
    #
    # The two presets solve the exact problems the user hit -- a background
    # that goes grey when it should be white, and a "black" that is still
    # subtly lit:
    #   * "white" -> a PURE TRANSPARENT PNG (film transparent, RGBA, alpha=0
    #     background). Dropped on a white slide it reads white and can NEVER go
    #     the dull grey of an under-lit solid-white world. NO floor -> a CLEAN
    #     cutout: the background is alpha=0 EVERYWHERE except the part itself
    #     (no semi-opaque contact-shadow blob that reads as "not transparent").
    #   * "black" -> a PERFECTLY ABSORBENT flat black. The world emits CONSTANT
    #     pure black to the CAMERA (a fixed backdrop colour, NOT a lit surface,
    #     so no light can brighten it and nothing reflects into it), while a
    #     dim gradient is kept for REFLECTION rays so the metals still pick up a
    #     soft environment sheen. No floor (the part floats on pure black).
    # This camera-colour route is version-robust (no compositor); an explicit
    # ``backdrop_color`` can still force the after-render flat-composite path.
    background = cfg.get("background")
    light_mult = float(cfg.get("light_mult", 1.0))
    key_offset = cfg.get("key_offset")  # [x,y,z] in units of R, or None
    key_world_z = cfg.get("key_world_z")  # absolute world Z (mm) for Key, or None
    # Standing-card rig knobs (ignored unless key_world_z is set):
    #   key_size_r      -- KEY area-light size in units of R. SMALL (~0.2)
    #                      gives a crisp glint; large (~2) a dull soft blob.
    #   sun_energy      -- crisp front SUN irradiance (sparkle + hard shadow).
    #   key_energy_mult -- extra multiplier on the KEY energy only.
    key_size_r = float(cfg.get("key_size_r", 0.22))
    sun_energy = float(cfg.get("sun_energy", 4.0))
    key_energy_mult = float(cfg.get("key_energy_mult", 1.0))
    # Spot/fill shaping (standing-card rig only):
    #   fill_energy_mult -- scales the dim shadow-lift Fill (down to dim a
    #                       too-bright top edge).
    #   spot_energy_mult -- scales the main KeySpot pool that gradients the
    #                       flat cover.
    #   spot_deg/spot_blend -- KeySpot cone full-angle (deg) + soft-edge.
    fill_energy_mult = float(cfg.get("fill_energy_mult", 1.0))
    spot_energy_mult = float(cfg.get("spot_energy_mult", 1.0))
    spot_deg = float(cfg.get("spot_deg", 55.0))
    spot_blend = float(cfg.get("spot_blend", 0.5))
    # Softbox = the big, close, side-raking area light that gives a metallic
    # (mirror-ish) cover its bright-to-dark SWEEP (a light cannot paint a
    # diffuse pool on metal; the cover shows the REFLECTION of this panel).
    softbox_energy_mult = float(cfg.get("softbox_energy_mult", 1.0))
    # Reflector card emission radiance (the graded studio softbox the metal
    # cover reflects). Tune UP for a brighter cover, DOWN for a moodier one.
    reflector_strength = float(cfg.get("reflector_strength", 11.0))
    # Absolute world-Z (mm) the cover-shaping cards aim at (cover face mid-
    # height); defaults to key_world_z when omitted.
    reflector_z = cfg.get("reflector_z")
    world_strength = cfg.get("world_strength", 0.55)
    world_top = cfg.get("world_top", [0.55, 0.58, 0.62])
    world_bottom = cfg.get("world_bottom", [0.18, 0.18, 0.20])
    floor_color = cfg.get("floor_color", [0.32, 0.33, 0.35])
    floor_mode = "diffuse"
    world_camera_black = False
    # Optional view-transform override. The default (AgX) is a filmic transform
    # that desaturates saturated colours and lifts blacks -- great for a moody
    # studio, but it greys out a true-black cover and a vivid backdrop. The blue
    # marketing hero sets this to "Standard" for punchy blacks + saturated blue.
    view_transform = cfg.get("view_transform")
    # ``backdrop_color``: [r,g,b] flat constant comp backdrop (composited AFTER
    # the render), or None for the preset default. ``"auto"`` lets the preset
    # decide; the presets below default it to None (they use transparency /
    # the camera-colour world instead of the compositor).
    backdrop_color = cfg.get("backdrop_color", "auto")
    if background == "white":
        # CLEAN transparent cutout: no floor at all -> the entire background is
        # alpha=0 (no contact-shadow blob). A soft bright world is kept ONLY
        # for the part's reflections (the camera never sees it).
        film_transparent = True
        want_floor = False
        world_strength = 1.15
        world_top = [0.95, 0.96, 0.98]
        world_bottom = [0.80, 0.82, 0.86]
        if backdrop_color == "auto":
            backdrop_color = None            # transparent -> never grey
    elif background == "black":
        # Opaque film + a CONSTANT pure-black backdrop emitted to camera rays
        # (perfectly absorbent, unaffected by the lights), with a dim gradient
        # kept for reflection rays so metals keep a soft sheen. No floor.
        film_transparent = False
        want_floor = False
        world_camera_black = True
        world_strength = 0.40
        world_top = [0.12, 0.13, 0.15]
        world_bottom = [0.0, 0.0, 0.0]
        if light_mult == 1.0:
            light_mult = 1.5
        if backdrop_color == "auto":
            backdrop_color = None
    elif background in ("blue", "clear"):
        # BRIGHT studio card in the AMD MI350P look. ``blue`` composites it over
        # a solid azure backdrop; ``clear`` leaves the background TRANSPARENT (a
        # clean cutout to drop on any slide). NO contact-shadow floor: Blender
        # casts a physical shadow whose softness/distance is tied to the lights,
        # so it can't give PowerPoint's parametric drop-shadow (blur/offset/
        # opacity) cleanly -- per the user, we ship a CLEAN cutout and they add a
        # drop shadow in PowerPoint/Illustrator. (Re-enable want_floor +
        # shadow_catcher, and raise the KeySun angle, if a baked soft shadow is
        # wanted instead.) A MEDIUM neutral world gives the silver its bright
        # chrome read while the BLACK cover stays black -- the base-colour gap,
        # not a dim world, separates them.
        film_transparent = True
        want_floor = False
        floor_mode = "shadow_catcher"
        # DIM world: the cover is a GLOSSY black metal, so it mirrors the
        # environment -- a bright world makes the dark mirror read flat grey. A
        # dim world keeps it dark/black; the concentrated reflector + softbox
        # then reflect as the bright sheen sweep + streaks + chrome highlights.
        # DARK world so the SHINY-BLACK cover mirror reads BLACK (it reflects the
        # environment); the concentrated reflector/softbox then glint off the
        # bump grooves as bright brush lines, while the flat areas stay black.
        world_strength = 0.11
        world_top = [0.46, 0.49, 0.56]
        world_bottom = [0.13, 0.15, 0.19]
        # Punchy marketing look: true-black cover, crisp chrome, saturated blue.
        if view_transform is None:
            view_transform = "Standard"
        if backdrop_color == "auto":
            backdrop_color = [0.34, 0.60, 0.82] if background == "blue" else None
    if backdrop_color == "auto":
        backdrop_color = None
    # ``world_strength_mult`` (applied AFTER the preset) lets a builder DIM the
    # environment. On a metallic cover the tone IS the reflected world, so a
    # bright uniform world flattens it; dimming the world darkens the metal and
    # lets the close softbox/glints provide the contrast + sweep.
    world_strength = float(world_strength) * float(
        cfg.get("world_strength_mult", 1.0))
    if backdrop_color is not None:
        film_transparent = True

    # 1) clean scene + import each part mesh, assign its material directly
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh_objs = []
    mat_cache = {}
    for part in parts:
        obj = _import_ply(part["file"])
        if obj is None:
            _log("WARN: failed to import", part["file"])
            continue
        obj.name = part["name"]
        pbr = part.get("pbr") or default_pbr
        ckey = json.dumps(pbr, sort_keys=True)
        if ckey not in mat_cache:
            mat_cache[ckey] = _make_material(part["name"] + "_mat", pbr)
        obj.data.materials.clear()
        obj.data.materials.append(mat_cache[ckey])
        mesh_objs.append(obj)

    if not mesh_objs:
        _log("no mesh objects imported"); sys.exit(3)
    _log(f"imported {len(mesh_objs)} part meshes "
         f"({len(mat_cache)} unique materials):",
         [o.name for o in mesh_objs][:12])

    # Smooth shading that PRESERVES hard edges (see _auto_smooth): without
    # an angle threshold, flat faces dish (lid looks curved near the logo)
    # and box edges bulge (PCB / gold fingers look swollen).
    for o in mesh_objs:
        _auto_smooth(o, angle_deg=30.0)

    # 2) bounds + rig
    mn, mx, center, radius = _scene_bounds(mesh_objs)
    _log(f"bounds center={tuple(round(v,3) for v in center)} radius={radius:.3f}")
    _log(f"background={background!r} light_mult={light_mult} "
         f"film_transparent={film_transparent} floor_mode={floor_mode}")
    _build_world(strength=world_strength, top=world_top, bottom=world_bottom,
                 camera_black=world_camera_black)
    # ``lighting`` selects the rig: "studio" = the bright, even product-shot rig
    # (blue hero); anything else = the legacy scale-invariant / moody standing-
    # card rig in ``_build_lighting``.
    lighting = cfg.get("lighting")
    if lighting == "studio":
        _build_studio_lighting(center, radius, mult=light_mult,
                               key_world_z=key_world_z,
                               reflector_strength=reflector_strength,
                               sun_energy=sun_energy,
                               fill_energy_mult=fill_energy_mult,
                               key_energy_mult=key_energy_mult,
                               key_offset=key_offset, key_size_r=key_size_r)
    else:
        _build_lighting(center, radius, mult=light_mult, key_offset=key_offset,
                        key_world_z=key_world_z, key_size_r=key_size_r,
                        sun_energy=sun_energy, key_energy_mult=key_energy_mult,
                        fill_energy_mult=fill_energy_mult,
                        spot_energy_mult=spot_energy_mult,
                        spot_deg=spot_deg, spot_blend=spot_blend,
                        softbox_energy_mult=softbox_energy_mult,
                        reflector_strength=reflector_strength,
                        reflector_z=reflector_z)
    if want_floor:
        _build_floor(mn, center, radius, floor_color, mode=floor_mode)

    # 4) camera
    direction = _VIEW_DIRS.get(view, _VIEW_DIRS["hero"])
    # ``view_yaw_deg`` rotates the camera azimuth about world Z (the card-
    # HEIGHT axis, per the PCIe full-/half-height convention) so the part can
    # be turned left/right of head-on. Positive = camera swings counter-
    # clockwise seen from above (the part appears to rotate to the LEFT).
    # Done on the camera (not the model) so the brushed-grain tangent stays
    # aligned to world X.
    yaw = float(cfg.get("view_yaw_deg", 0.0) or 0.0)
    if abs(yaw) > 1e-6:
        a = math.radians(yaw)
        ca, sa = math.cos(a), math.sin(a)
        dx, dy, dz = direction
        direction = (ca * dx - sa * dy, sa * dx + ca * dy, dz)
        _log(f"view_yaw_deg={yaw} -> direction={tuple(round(v,3) for v in direction)}")
    _build_camera(center, radius, lens_mm=lens, direction=direction)

    # 5) render settings
    sc = bpy.context.scene
    # ------------------------------------------------------------------
    # SCALE CONVENTION (permanent, for ALL renders / all future agents):
    # FreeCAD geometry is in MILLIMETRES, and the bridge tessellates it 1:1
    # into Blender units. Blender's default unit is the METRE, so without
    # this a 300 mm card reads as 300 m and lights land "100s of metres"
    # away -- and every texture/bump/displacement scale becomes guesswork.
    # Declaring 1 Blender unit = 1 mm makes the scene physically sane and,
    # crucially, makes ALL texture/bump/Mapping scales here interpretable in
    # MILLIMETRES. Render output is unchanged (Cycles is unit-agnostic and
    # lights are bounding-box-relative); this only fixes the unit frame.
    # DO NOT remove. Tune every texture/bump/Mapping value in mm.
    # ------------------------------------------------------------------
    try:
        sc.unit_settings.system = "METRIC"
        sc.unit_settings.scale_length = 0.001          # 1 BU == 1 mm
        sc.unit_settings.length_unit = "MILLIMETERS"
    except Exception as e:
        _log("unit-scale set failed:", e)
    sc.render.engine = engine
    sc.render.resolution_x = width
    sc.render.resolution_y = height
    sc.render.film_transparent = film_transparent
    sc.render.image_settings.file_format = "PNG"
    # RGBA so the alpha channel is written -- a transparent background (per the
    # user's Output Properties brief). For a baked backdrop AlphaOver fills the
    # alpha to opaque, so RGBA is correct for both paths.
    sc.render.image_settings.color_mode = "RGBA"
    # Flat constant backdrop (e.g. pure black) composited in AFTER the render,
    # so the background can never be touched by illumination. None -> leave the
    # film transparent / use the preset's camera-colour world instead.
    if backdrop_color is not None:
        if _setup_backdrop_composite(sc, backdrop_color):
            _log(f"backdrop composite over flat colour {tuple(backdrop_color)}")
        else:
            _log("backdrop composite unavailable; film stays transparent")
    if engine == "CYCLES":
        gpu = _enable_gpu()
        sc.cycles.device = "GPU" if gpu else "CPU"
        sc.cycles.samples = samples
        sc.cycles.use_denoising = True
        try:
            sc.cycles.denoiser = "OPENIMAGEDENOISE"
        except Exception:
            pass
        _log("cycles device:", sc.cycles.device, "samples:", samples)

    if view_transform:
        try:
            sc.view_settings.view_transform = view_transform
            _log("view_transform ->", view_transform)
        except Exception as e:
            _log("view_transform set failed:", e)

    sc.render.filepath = out

    # Save a fully set-up, SELF-CONTAINED .blend so the user can reopen and
    # re-render / tweak without rebuilding the model from FreeCAD. Imported PLY
    # meshes + procedural materials/world/lights are all in-memory, so the
    # .blend has no external dependencies. Saved BEFORE the render so the
    # reusable scene survives even a slow/interrupted render.
    blend_out = cfg.get("blend_out")
    if blend_out:
        try:
            os.makedirs(os.path.dirname(blend_out) or ".", exist_ok=True)
            # Don't leave a ".blend1" backup beside every render.
            try:
                bpy.context.preferences.filepaths.save_version = 0
            except Exception:
                pass
            bpy.ops.wm.save_as_mainfile(filepath=blend_out)
            _log("saved blend ->", blend_out)
        except Exception as e:
            _log("blend save failed:", e)

    _log("rendering ->", out)
    bpy.ops.render.render(write_still=True)
    ok = os.path.exists(out) and os.path.getsize(out) > 0
    _log("done. exists:", ok)
    sys.exit(0 if ok else 4)


if __name__ == "__main__":
    main()

