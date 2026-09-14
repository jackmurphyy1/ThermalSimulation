---
name: blender-animation
description: >
  Use when the user asks for an ANIMATION of a built model — a turntable,
  camera fly-through, exploded-view, or any rendered motion/video. Covers
  the working TURNTABLE pipeline (reopen the finalized hero .blend, spin
  the object, render PNG frames, encode an animated WebP) and the
  Blender-5.0 / no-ffmpeg gotchas. Do NOT use for stills (see
  blender-render) or geometry (see freecad-part-builder).
---

# Skill: Blender animation (turntable IMPLEMENTED)

Turntable is built and working; fly-through / exploded-view reuse the same
machinery and are not yet wired. The bundled script is
`animate_turntable.py` in this folder.

## The working approach (proven on the Oriole hero)

Do **not** rebuild the scene from FreeCAD. **Reopen the finalized still
`.blend`** (it already has the perfect material + studio lighting + hero
camera) and add motion — same "reopen the saved `.blend`" workflow as the
still iterations (AGENTS.md §8.9b).

1. **Spin the OBJECT, not the camera.** For a transparent/studio hero this
   keeps the reflector cards fixed so the textured cover's highlight sweep
   plays across it as it turns, and nothing drags a floor/shadow around
   (a cutout has no floor). Parent the card to a pivot empty at its bbox
   center and keyframe a constant-speed Z revolution.
2. **Spin only the real card meshes; exclude the light-card helpers.** The
   studio reflectors/softbox/mark light are 1-poly emitter planes — filter
   `len(mesh.polygons) > 1` so the lighting stays put.
3. **Render straight to MP4.** Blender 5.0 HAS FFmpeg — the API just moved:
   set `image_settings.media_type='VIDEO'` FIRST, then `file_format='FFMPEG'`
   (`ffmpeg.format='MPEG4'`, `codec='H264'`). mp4 has no alpha, so a
   transparent film composites over a clean black background (premium for a
   turntable, where the lit finish pops on black).
4. **Need a transparent video?** mp4 can't carry alpha — render a PNG
   sequence instead and encode an animated **WebP** (full color + alpha)
   with system Pillow, or VP9/webm.

### Run it

```bash
# DIRECT MP4 (OUT ends in .mp4 -> the script sets media_type=VIDEO + FFMPEG):
"/Applications/Blender.app/Contents/MacOS/Blender" --background \
    projects/<part>/renders/<Name>_hero.blend \
    --python .github/skills/blender-animation/animate_turntable.py -- \
    120 30 1920 1080 64 projects/<part>/renders/<Name>_turntable.mp4
#   args: NFRAMES FPS RESX RESY SAMPLES OUT

# TRANSPARENT WEBP (OUT without an extension -> PNG frames, then Pillow):
#   ...same command with OUT = .../turntable_frames, then:
/usr/bin/python3 - <<'PY'
from PIL import Image; import glob
fr=sorted(glob.glob('projects/<part>/renders/turntable_frames/frame_*.png'))
im=[Image.open(f).convert('RGBA') for f in fr]
im[0].save('projects/<part>/renders/<Name>_turntable.webp', save_all=True,
           append_images=im[1:], duration=int(1000/30), loop=0, quality=88, method=4)
PY

# ENCODE EXISTING PNG FRAMES -> MP4 (no 3D re-render; via the VSE):
#   factory-startup Blender, add the frames as an image strip on
#   scene.sequence_editor.strips (5.0 name; an EMPTY strips collection is
#   FALSY so never write `se.strips or se.sequences`), media_type=VIDEO,
#   render animation. ~seconds for 120 frames.

# MAKE THE MP4 macOS-FRIENDLY (Blender's H.264 plays a FROZEN FRAME in
# QuickLook/Preview). Re-wrap with macOS's native AVFoundation transcoder:
avconvert --source <Name>_turntable.mp4 --output <Name>_turntable_qt.mp4 \
          --preset Preset1920x1080      # then mv the _qt file over the original

# VERIFY IT ACTUALLY ANIMATES (never trust file size -- a still and a spin can
# be the same bytes). Re-import the mp4 as a MOVIE strip and hash two frames:
#   s = scn.sequence_editor.strips.new_movie(filepath=mp4, channel=1, frame_start=1)
#   -> s.frame_duration == N, and render frame 1 vs frame N/2; the PNGs MUST differ.
# (Same check for WebP: PIL Image.open(webp).n_frames == N.)
```

## Hard-won lessons (Blender 5.0 + this machine) — recognise these fast

| Symptom | Cause | Fix |
|---|---|---|
| `enum "FFMPEG" not found` on `image_settings.file_format` | Blender 5.0 moved video behind **`media_type`** — `'FFMPEG'` only appears in `file_format` AFTER `image_settings.media_type='VIDEO'`. **FFmpeg IS present** (don't conclude it's missing from this error). | Set `ims.media_type='VIDEO'` **then** `ims.file_format='FFMPEG'`; `ffmpeg.format='MPEG4'`, `codec='H264'`. Renders mp4 directly. |
| `'SequenceEditor' object has no attribute 'sequences'` when encoding frames via the VSE | 5.0 renamed the strips collection to `scene.sequence_editor.**strips**`; an **empty** collection is *falsy*, so `getattr(se,'strips',None) or se.sequences` wrongly evaluates the missing `se.sequences` | Use `se.strips` directly (`.new_image(...)`). Never `or`-fallback on a possibly-empty bpy collection. |
| Want a transparent video (no black bg) | mp4/H.264 has no alpha | Render PNG frames; encode animated **WebP** with `/usr/bin/python3` Pillow (the FreeCAD venv has no PIL) or VP9/webm. |
| `AttributeError: 'Action' object has no attribute 'fcurves'` | Blender 5.0 **slotted actions** removed `Action.fcurves` | Set `bpy.context.preferences.edit.keyframe_new_interpolation_type='LINEAR'` **before** `keyframe_insert` — no fcurve access needed for a constant-speed spin. |
| `'Scene' object has no attribute 'node_tree'` (compositor / vignette) | 5.0 moved the compositor to a **node group** (`scene.compositing_node_group`); `scene.node_tree` is gone | Build nodes in a `bpy.data.node_groups.new(name,'CompositorNodeTree')` and assign it; some node types (`CompositorNodeComposite`) differ in the group context — treat compositor add-ons as best-effort. |
| mp4/H.264 turntable has a **black** background | mp4 has no alpha; a transparent film composites over black | Fine/premium for a turntable (the lit finish pops on black). For a transparent video use **animated WebP** (Pillow) or VP9/webm. |
| MP4 plays a **frozen frame** in macOS QuickLook/Preview (looks like a still, "no animation") even though the file IS animated | Blender's H.264 isn't always a macOS-native profile; QuickLook decodes only the first frame. The frames + the stream are fine. | Transcode with `avconvert --source x.mp4 --output x_qt.mp4 --preset Preset1920x1080` (AVFoundation → QuickLook-native), OR deliver the animated **WebP**. Don't re-render. |
| "The MP4 is only N MB / a still" — judging animation by file size | A static clip and a real spin can be nearly the same size (black bg compresses; motion is cheap) | **Verify, don't guess:** re-import the mp4 as a movie strip → `frame_duration == N` AND render frame 1 vs N/2 → PNGs must differ. For WebP: `PIL.Image.open(p).n_frames`. |
| Flat card looks like a thin sliver at 90°/270° | A flat card spun about its vertical axis shows its narrow end edge-on | Expected for a true 360° turntable; for a hero, consider a **partial arc** (e.g. ±35°) or a gentle camera rock instead — TODO to parameterize. |

## Other rules carried from the still pipeline (all still apply per frame)
- Reopen the **saved hero `.blend`** so camera/lights/material match the
  approved still exactly.
- Animation cost is **per-frame** — keep samples modest (48–64 + OIDN
  denoise) and render a low-res PNG draft first (a few angles) to confirm
  the object stays centered before the full run.
- Pivot at the card **bbox center** + `matrix_parent_inverse` keeps every
  part in place; keyframe 360° at **frame N+1** (one past the last rendered
  frame) so the loop is seamless with no duplicate frame.
- Verify like any output: N non-empty PNG frames of the right size, then a
  non-zero WebP/GIF.

## Not yet built (TODO — update this skill as we add them)
- Partial-arc / camera-rock hero motion (better than 360° for flat cards).
- Fly-through (keyframed camera path) and exploded-view (per-part offsets).
- A real `agent_tools.py animate` subcommand + a `blender_animate.py`
  driver (see `docs/BLENDER_ANIMATION_DESIGN.md`); for now the bundled
  `animate_turntable.py` + the Pillow encode step is the path.

## Reference
`docs/BLENDER_ANIMATION_DESIGN.md` (original design), the **blender-render**
skill (materials/lighting this inherits), AGENTS.md §8.9b (the `.blend`
reopen workflow).
