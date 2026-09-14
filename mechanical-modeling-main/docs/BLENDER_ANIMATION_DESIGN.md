# Design: Blender turntable animation pipeline

**Status:** proposal for review — NO code written yet.
**Scope of this doc:** the *turntable* (camera-orbit) animation only. Camera
fly-through and exploded-view reuse this machinery and are out of scope here.

## 1. Design principle: extend the static bridge, don't fork it

The static photoreal render already does 90% of the work (open `.FCStd` →
tessellate → materials → studio rig → camera → Cycles/GPU + denoise). The
turntable adds exactly three things:

1. orbit the **camera** around the model over a frame range,
2. render a **frame sequence** instead of one still,
3. **encode** the frames to a video.

So we keep the proven two-file split (AGENTS.md §8.9b) and the single
`job.json` contract. Everything material/lighting/camera-framing stays shared
code — a turntable frame is lit and framed identically to a hero still.

```
blender_animate.py        (FreeCAD venv)  NEW  — driver + encode + verify
        │   reuses blender_render._export_part_meshes / _find_blender / pick_export_sources
        │   writes job.json  (existing cfg + a new "animation" block)
        ▼
blender_render_job.py     (in Blender)    EXTEND — branch on cfg["animation"]
        │   existing: import PLY, materials, world, lights, floor, camera
        │   NEW: _setup_turntable() rig + render frame range
        ▼
ffmpeg                     (FreeCAD venv)  — frames → mp4 / webm  (best-effort)
        ▼
agent_tools.py animate     NEW subcommand  — lands video in projects/<part>/renders/
```

**Why orbit the camera, not the model:** the floor, contact shadow, world
gradient, and the brushed-metal tangent (`_set_axis_tangent`, world-X-aligned)
all stay fixed. Rotating the *mesh* would drag its contact shadow around the
floor and is the documented wrong choice in the `blender-animation` skill.

## 2. File-by-file changes

### 2.1 NEW `blender_animate.py` (FreeCAD venv side)

Mirrors `blender_render.render_blender` but drives a sequence. **Imports and
reuses** the existing helpers — no copy of tessellation or material logic.

```python
def render_turntable(
    fcstd_path: str,
    out_video: str,                 # …/<Name>_turntable.mp4
    *,
    seconds: float = 8.0,
    fps: int = 30,
    revolutions: float = 1.0,
    direction: str = "ccw",         # "ccw" | "cw"
    view: str = "hero",             # start direction → sets ELEVATION + azimuth0
    samples: int = 64,              # per-frame; LOWER than a still (cost ×N frames)
    width: int = 1920, height: int = 1080,   # 16:9 default for video
    material_map: dict | None = None,
    background: str | None = None,  # same presets as render_blender
    film_transparent: bool = False, floor: bool = True,
    lin_defl: float = 0.03, ang_defl: float = 0.25,
    encode: str = "mp4",            # "mp4" | "webm" | "none" (frames only)
    frames_dir: str | None = None,  # default: <out_video stem>_frames/
    force: bool = False,            # re-render frames that already exist?
    blender_bin: str | None = None,
    ffmpeg_bin: str | None = None,
    timeout: float = 3600.0,
    keep_temp: bool = False,
) -> bool:
    ...
```

Flow:
1. Resolve `frames = round(seconds * fps)`.
2. Open doc → `pick_export_sources(include_balls=True)` →
   `_export_part_meshes(...)` (reuse verbatim).
3. Build the same `cfg` as `render_blender` **plus**:
   ```python
   cfg["animation"] = {
       "mode": "turntable",
       "frames": frames,
       "start_frame": 1,
       "revolutions": revolutions,
       "direction": direction,          # ccw | cw
       "frame_dir": frames_dir,
       "frame_pattern": "frame_",       # → frame_0001.png …
   }
   cfg["out"] = None                    # animation path ignores single-still "out"
   ```
   `view` continues to flow through `cfg["view"]`; the job uses
   `_VIEW_DIRS[view]` for frame-0 direction (its **Z component fixes the
   turntable elevation**; the azimuth is what we sweep).
4. Launch the SAME `blender_render_job.py`. (Resumable: if `not force`, pass
   only the missing frame indices — see §5 resumability.)
5. After Blender returns, **encode** with ffmpeg (§4) unless `encode="none"`.
6. **Verify** (§6) and return True/False (best-effort, like `render_blender`).

`_find_ffmpeg()`: `$FFMPEG` → `/opt/homebrew/bin/ffmpeg` → `shutil.which`.
Missing ffmpeg ⇒ keep the PNG frames, warn, return True (frames are the
fallback deliverable).

### 2.2 EXTEND `blender_render_job.py` (in-Blender side)

Add one rig helper and one branch in `main()`. **Nothing else changes** —
materials, world, lights, floor, `_build_camera` are all reused as-is.

```python
def _setup_turntable(cam, center, anim):
    """Parent the (already framed) camera to a pivot Empty at `center` and
    keyframe a constant-speed Z spin. Camera elevation/distance are whatever
    _build_camera already set from the start `view`."""
    import math
    empty = bpy.data.objects.new("TurntablePivot", None)
    empty.location = center
    bpy.context.scene.collection.objects.link(empty)
    # keep the camera's world transform when parenting:
    cam.parent = empty
    cam.matrix_parent_inverse = empty.matrix_world.inverted()

    f0 = int(anim["start_frame"]); n = int(anim["frames"])
    revs = float(anim.get("revolutions", 1.0))
    sign = -1.0 if anim.get("direction") == "cw" else 1.0
    total = sign * revs * 2.0 * math.pi

    # Seamless loop: keyframe 0° at f0 and `total` at f0+n (ONE PAST the last
    # rendered frame f0+n-1). Frame f0+n would duplicate f0, so we never render
    # it → the loop is gapless. LINEAR interp = constant angular speed.
    empty.rotation_euler = (0.0, 0.0, 0.0)
    empty.keyframe_insert("rotation_euler", frame=f0)
    empty.rotation_euler = (0.0, 0.0, total)
    empty.keyframe_insert("rotation_euler", frame=f0 + n)
    for fcurve in empty.animation_data.action.fcurves:
        for kp in fcurve.keyframe_points:
            kp.interpolation = "LINEAR"
    return empty
```

In `main()`, replace the single-still tail (lines ~1098–1123) with a branch:

```python
anim = cfg.get("animation")
if anim:
    _setup_turntable(cam, center, anim)          # cam already built by _build_camera
    sc.frame_start = int(anim["start_frame"])
    sc.frame_end   = int(anim["start_frame"]) + int(anim["frames"]) - 1   # inclusive
    frame_dir = anim["frame_dir"]
    os.makedirs(frame_dir, exist_ok=True)
    # Blender appends the zero-padded frame number to this prefix:
    sc.render.filepath = os.path.join(frame_dir, anim["frame_pattern"])
    sc.render.image_settings.file_format = "PNG"
    # (blend save block stays — saves the RIGGED scene once, before render)
    bpy.ops.render.render(animation=True)         # writes frame_0001.png … frame_NNNN.png
    n = int(anim["frames"])
    got = len([f for f in os.listdir(frame_dir) if f.endswith(".png")])
    _log(f"rendered {got}/{n} frames -> {frame_dir}")
    sys.exit(0 if got >= n else 4)
else:
    sc.render.filepath = out
    ... existing single-still save + bpy.ops.render.render(write_still=True) ...
```

Note Blender's frame number padding is 4 digits by default →
`frame_0001.png`. We set `sc.render.filepath = ".../frame_"`; Blender produces
`frame_0001.png`. Encode pattern is therefore `frame_%04d.png`.

### 2.3 NEW `agent_tools.py animate` subcommand

Mirror the existing `render` subcommand exactly (resolves the part's built
`.FCStd` via `project_paths`, lands output in `projects/<part>/renders/`):

```
python agent_tools.py animate <part>
    [--seconds 8] [--fps 30] [--revolutions 1] [--direction ccw|cw]
    [--view hero] [--samples 64] [--width 1920] [--height 1080]
    [--encode mp4|webm|none] [--background white|black] [--transparent]
    [--no-floor] [--force]
```
→ `projects/<part>/renders/<Name>_turntable.mp4`
   (+ frames in `projects/<part>/renders/<Name>_turntable_frames/`)

Add `animate` to the constitution's tool table and to AGENTS.md §8.9b.

### 2.4 (Optional) `render_cli.py` `--animate` flag

`render_cli` already wires `--render` into every `run_<part>.py`. A parallel
`--animate [VIEW]` could fire a turntable after a build. **Recommend deferring**
this until `agent_tools.py animate` is proven — the subcommand covers the agent
workflow; the wrapper flag is sugar.

## 3. The `job.json` contract (additions only)

Everything in the current `cfg` is unchanged. New optional block:

```jsonc
{
  // … all existing keys (parts, width, height, samples, engine, view,
  //     lens_mm, film_transparent, floor, background, …) …
  "out": null,                       // ignored when "animation" is present
  "animation": {
    "mode": "turntable",
    "frames": 240,                   // = round(seconds * fps)
    "start_frame": 1,
    "revolutions": 1.0,
    "direction": "ccw",              // "ccw" | "cw"
    "frame_dir": "/abs/.../<Name>_turntable_frames",
    "frame_pattern": "frame_"        // → frame_0001.png
  }
}
```

Absence of `"animation"` ⇒ the job behaves exactly as today (single still).
This keeps `render_blender` and the job back-compatible with every existing
caller and saved `.blend`.

## 4. Encoding (FreeCAD-venv side, after Blender returns)

Encode is a **separate step** (resumable, deterministic, independent of
Blender's muxer). Default mp4 H.264:

```bash
ffmpeg -y -framerate <fps> -start_number 1 \
       -i "<frame_dir>/frame_%04d.png" \
       -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart \
       "<out_video>"
```

- **mp4/H.264 has no alpha** → `yuv420p` flattens it. So `--transparent`
  is only meaningful with `--encode webm` (VP9 + `yuva420p`) or
  `--encode none` (keep PNG frames with alpha). The driver should warn if
  `film_transparent and encode == "mp4"`.
- webm w/ alpha:
  `-c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 24`.
- For a seamless loop the frame count already excludes the duplicate 360°
  frame (§2.2), so the encoded clip loops cleanly with no extra flags.

## 5. Resumability

PNG frames are the durable artifact. On a re-run without `--force`:
- the driver scans `frame_dir`, finds existing `frame_####.png`, and (if any
  are missing) re-launches Blender with `sc.frame_start/end` narrowed to the
  missing contiguous range (Blender can't render an arbitrary set in one call;
  simplest correct approach: render the full range but skip frames whose file
  exists via `sc.render.use_overwrite = False` + `use_placeholder = True`).
- `--force` deletes `frame_dir` first.

Decision to confirm: use Blender's built-in `use_overwrite=False` (clean, no
range math) vs. explicit missing-range detection. **Recommend
`use_overwrite=False`** — one line, correct, and the encode step re-runs
regardless.

## 6. Verification (treat like the render's non-empty-PNG check)

The driver asserts and logs:
1. **frame count**: `len(frame_*.png) == frames`, every file `> 0` bytes.
2. **video**: `out_video` exists and is `> 0` bytes.
3. **best-effort `ffprobe`** (if present): stream `nb_read_frames == frames`
   and duration ≈ `frames / fps` (±1 frame).

Any failure → log it and return False (best-effort), exactly like
`render_blender`. The `agent_tools.py animate` exit code reflects this so the
agent/CI can gate.

## 7. Per-frame gotchas carried over (all still apply ×N frames)

- **Cost is per-frame.** 240 × 64 samples + OIDN is the sane default; 160
  samples × 240 frames is a long job. The driver should print an ETA-ish
  "rendering N frames at S samples on <GPU|CPU>" up front and recommend a
  low-sample draft (`--samples 24`) first.
- **Smooth-by-angle / pinned tangent** (`_auto_smooth`, `_set_axis_tangent`)
  are already in the job and apply unchanged. Because we orbit the *camera*,
  the world-X brushed tangent stays fixed in world space → the metal's
  highlight sweep moves naturally as the camera passes, which is the correct
  turntable look (not a pinwheel).
- **Determinism:** lights/world/floor are static; only the camera pivot is
  keyframed → clean temporal denoising, no flicker.

## 8. Documentation updates when this ships (flip placeholder → real)

- `.github/skills/blender-animation/SKILL.md`: remove the "NOT YET
  IMPLEMENTED" banner; replace the "intended design" with the real
  `agent_tools.py animate` usage + the brief.
- `AGENT_CONSTITUTION.md` §2 tool table: add the `animate` row.
- `AGENTS.md`: new subsection §8.9c "Turntable animation bridge".
- `.github/agents/freecad-builder.agent.md`: change the step-4 animation note
  from "not built yet / confirm scope" to the real workflow.
- `.github/AGENT_SETUP.md` + `docs/COPILOT_SETUP.md`: drop the placeholder
  caveat on the animation skill.

## 9. Open decisions for you

1. **Default resolution/aspect:** stills default to 1920×1200 (16:10). Video
   is usually 16:9 — proposed default **1920×1080**. OK, or match the stills?
2. **Default length/fps/samples:** proposed **8 s @ 30 fps (240 frames) @ 64
   samples**. Good balance, or shorter (e.g. 5 s) for faster first results?
3. **Default encode target:** **mp4 H.264** (universal) vs webm (alpha-capable
   for slide overlays). Proposed mp4 default, webm via `--encode webm`.
4. **Elevation source:** reuse the `view` direction's Z for elevation
   (proposed), or add a dedicated `--elevation-deg` for turntables?
5. **Test part for first real render:** MI350 (has BGA balls + die + logo —
   good material variety) or a smaller part for a faster first loop?
