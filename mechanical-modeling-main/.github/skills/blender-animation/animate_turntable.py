"""Turntable animation from a finalized hero .blend.  RUNS INSIDE BLENDER.

Reopen an already-set-up still-render .blend (perfect material + studio
lighting + hero camera) and add a constant-speed turntable: the CARD spins
about its vertical axis while the camera, lights, and reflector cards stay
fixed -- so the textured cover's highlight sweep plays across it as it turns.

Invoke (no system ffmpeg/PIL needed -- Blender's bundled FFmpeg encodes):

    "/Applications/Blender.app/Contents/MacOS/Blender" --background \
        <hero>.blend --python animate_turntable.py -- \
        <NFRAMES> <FPS> <RESX> <RESY> <SAMPLES> <OUT>

OUT ending in .mp4 -> H.264 video (background becomes BLACK; mp4 has no
alpha). OUT without an extension -> a directory of PNG frames (alpha kept;
resumable; encode separately or with webm/VP9 for a transparent video).

Hard-won lessons baked in (see the SKILL.md table):
  * Blender 5.0 removed Action.fcurves (slotted actions). Set the default
    new-keyframe interpolation to LINEAR BEFORE inserting keyframes instead
    of editing fcurves afterward.
  * Rotate the OBJECT, not the camera, for a transparent/studio hero: the
    studio reflectors stay put so the finish reads consistently; nothing
    drags a floor/shadow around (there is no floor on a cutout).
  * Spin only the real card meshes; EXCLUDE the 1-poly emitter helpers
    (ReflectorCard / FrontSoftbox / MarkLight) or the lighting rotates too.
  * Pivot at the card bbox center + matrix_parent_inverse keeps every part
    in place; keyframe 360 deg at frame N+1 (one past the last rendered
    frame) so the loop is seamless with no duplicate frame.
"""
import bpy, os, sys, math
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
N      = int(a[0])     # frames to render (full revolution)
FPS    = int(a[1])
RESX   = int(a[2]); RESY = int(a[3])
SAMPLES= int(a[4])
OUT    = a[5]

sc = bpy.context.scene

# Card parts = multi-poly meshes; the studio light-cards are 1-poly emitters.
parts   = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.polygons) > 1]
helpers = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.polygons) <= 1]
print("[anim] spinning %d card meshes; keeping %d light-cards fixed: %s"
      % (len(parts), len(helpers), [h.name for h in helpers]))

# Turntable pivot at the card's world bbox center.
mn = Vector(( 1e18,) * 3); mx = Vector((-1e18,) * 3)
for o in parts:
    for c in o.bound_box:
        w = o.matrix_world @ Vector(c)
        mn = Vector((min(mn.x, w.x), min(mn.y, w.y), min(mn.z, w.z)))
        mx = Vector((max(mx.x, w.x), max(mx.y, w.y), max(mx.z, w.z)))
center = (mn + mx) * 0.5
R = max((mx - mn).length * 0.5, 1e-6)

# --- Turntable fill rig -------------------------------------------------------
# The hero lighting is tuned for ONE front angle, so as the card spins its other
# faces fall dark. Add soft fills AROUND the card + a camera-side fill (lights
# whatever face currently points at the camera) + a gentle world lift, WITHOUT
# removing the hero rig (the front hero angle still reads as before). Energies
# scale off the brightest existing area light so this works at any scene scale.
# These run only at animation time; the saved still .blend is untouched.
import math as _m
_areas = [o for o in bpy.data.objects if o.type == 'LIGHT' and o.data.type == 'AREA']
_ref = max((o.data.energy for o in _areas), default=R * R * 4.0)
def _fill(name, az_deg, el_deg, dist_mult, e_frac, size_mult):
    az = _m.radians(az_deg); el = _m.radians(el_deg)
    d = Vector((_m.cos(el) * _m.cos(az), _m.cos(el) * _m.sin(az), _m.sin(el)))
    loc = center + d * (R * dist_mult)
    ld = bpy.data.lights.new(name, 'AREA'); ld.energy = _ref * e_frac; ld.size = R * size_mult
    lo = bpy.data.objects.new(name, ld); lo.location = loc
    lo.rotation_euler = (center - loc).to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(lo)
for _az in range(0, 360, 60):                      # ring every 60deg -> no dark azimuth
    _fill("TT_Ring_%d" % _az, _az, 30.0, 2.6, 0.22, 1.8)
if sc.camera:                                      # camera-side fill (front face always lit)
    _cl = Vector(sc.camera.location)
    _ld = bpy.data.lights.new("TT_CamFill", 'AREA'); _ld.energy = _ref * 0.45; _ld.size = R * 2.5
    _lo = bpy.data.objects.new("TT_CamFill", _ld); _lo.location = _cl
    _lo.rotation_euler = (center - _cl).to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(_lo)
_w = sc.world                                      # gentle ambient lift
if _w and _w.use_nodes:
    for _n in _w.node_tree.nodes:
        if _n.type == 'BACKGROUND' and 'Strength' in _n.inputs:
            _n.inputs['Strength'].default_value *= 1.3
print("[anim] turntable fills: 6 ring + cam fill (ref=%.0f) + world x1.3" % _ref)
# -----------------------------------------------------------------------------

pivot = bpy.data.objects.new("TurntablePivot", None)
pivot.location = center
sc.collection.objects.link(pivot)
for o in parts:
    o.parent = pivot
    o.matrix_parent_inverse = pivot.matrix_world.inverted()   # keep world position

# Constant-speed full revolution about world Z (the card's vertical axis).
try:
    bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'
except Exception as e:
    print("[anim] linear-default warn:", e)
pivot.rotation_euler = (0, 0, 0);            pivot.keyframe_insert("rotation_euler", frame=1)
pivot.rotation_euler = (0, 0, 2 * math.pi);  pivot.keyframe_insert("rotation_euler", frame=N + 1)

sc.frame_start = 1; sc.frame_end = N          # render 1..N; frame N+1 == frame 1 (seamless)
sc.render.fps = FPS
sc.render.resolution_x = RESX; sc.render.resolution_y = RESY
sc.cycles.samples = SAMPLES

if OUT.lower().endswith(".mp4"):
    # Blender 5.0: 'FFMPEG' only appears in file_format AFTER media_type='VIDEO'
    # is set. (Setting file_format='FFMPEG' first raises "enum FFMPEG not found"
    # -- FFmpeg IS present, the API just moved.) mp4/H.264 has no alpha, so a
    # transparent film composites over black (fine/premium for a turntable).
    ims = sc.render.image_settings
    ims.media_type = 'VIDEO'
    ims.file_format = 'FFMPEG'
    sc.render.ffmpeg.format = 'MPEG4'
    sc.render.ffmpeg.codec = 'H264'
    sc.render.ffmpeg.constant_rate_factor = 'HIGH'
    sc.render.ffmpeg.ffmpeg_preset = 'GOOD'
    try: sc.render.ffmpeg.audio_codec = 'NONE'
    except Exception: pass
    sc.render.filepath = os.path.abspath(OUT)
else:
    sc.render.image_settings.file_format = 'PNG'
    os.makedirs(OUT, exist_ok=True)
    sc.render.filepath = os.path.join(os.path.abspath(OUT), "frame_")

print("[anim] rendering frames 1..%d @ %dx%d %dspp %dfps -> %s"
      % (N, RESX, RESY, SAMPLES, FPS, OUT))
bpy.ops.render.render(animation=True)
done = OUT.endswith(".mp4") and os.path.exists(OUT)
print("[anim] DONE ->", OUT, (os.path.getsize(OUT) if done else "(frames)"))
