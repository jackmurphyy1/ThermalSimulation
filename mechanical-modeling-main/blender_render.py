"""
blender_render.py -- photoreal renders of the parametric models via Blender.
============================================================================
Bridges the FreeCAD venv to a headless Blender (``bpy``) the same way
``render_preview.py`` bridges to ``freecadcmd``: it subprocess-launches
``blender --background --python blender_render_job.py -- <config.json>``.

Pipeline:

  1. Open the ``.FCStd`` and pick the visible top-level solids (reuses
     ``export_step.pick_export_sources`` so hidden prototypes / superseded
     bodies are excluded).
  2. Tessellate + export them to a single ``.glb`` (glTF binary) -- this
     preserves per-object NAMES, which is how Blender knows which material
     to apply to which part.
  3. Resolve each object to a PBR material from ``materials.MATERIALS``
     (a name-substring rule table, overridable per call) and serialise the
     whole job to a JSON config.
  4. Launch Blender to import, light, frame, and render with Cycles on the
     GPU (Metal on Apple silicon).

Best-effort, exactly like ``render_preview``: returns ``False`` (and logs)
if Blender or the glb export is unavailable, so a build never crashes on a
missing renderer.

Public entry point::

    from blender_render import render_blender
    render_blender("output/MI350.FCStd", "output/MI350_hero.png",
                   view="hero", samples=200)

CLI::

    ~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
        output/MI350.FCStd -o output/MI350_hero.png --view hero --samples 256
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, Optional

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD          # noqa: E402
from materials import MATERIALS  # noqa: E402

# Reuse the exact source-selection rule the STEP exporter uses, so the
# render shows the same parts the user ships.
from export_step import pick_export_sources, _CONTAINER_TYPES  # noqa: E402


# Standard Blender.app layout on macOS; override with $BLENDER.
_BLENDER_CANDIDATES = (
    "/Applications/Blender.app/Contents/MacOS/Blender",
    "/Applications/Blender/Blender.app/Contents/MacOS/Blender",
)

# Ordered (substring, material-key) rules. First match (case-insensitive)
# on the object Name wins. Tuned for the IC packages + PCB assemblies in
# this repo; pass ``material_map=`` to override any object explicitly.
DEFAULT_MATERIAL_RULES = [
    ("substrate",   "solder_mask_green"),
    ("stiffener",   "nickel_steel"),
    ("ring",        "nickel_steel"),
    ("goldfinger",  "gold_plating"),
    ("gold",        "gold_plating"),
    ("finger",      "gold_plating"),
    ("bgaballs",    "sac305_solder"),
    ("ball",        "sac305_solder"),
    ("bga",         "sac305_solder"),
    ("logo",        "silicon_die"),
    ("iod",         "silicon_die"),
    ("xcd",         "silicon_die"),
    ("die",         "silicon_die"),
    ("dram",        "dram_black"),
    ("polymer",     "tantalum_polymer"),
    ("tant",        "tantalum_polymer"),
    ("bulk",        "tantalum_polymer"),
    ("cap",         "mlcc_ceramic"),
    ("res",         "ic_epoxy_black"),
    ("ind",         "inductor_ferrite"),
    ("inductor",    "inductor_ferrite"),
    ("vqfn",        "ic_epoxy_black"),
    ("qfn",         "ic_epoxy_black"),
    ("qfp",         "ic_epoxy_black"),
    ("lqfp",        "ic_epoxy_black"),
    ("soic",        "ic_epoxy_black"),
    ("lfpak",       "ic_epoxy_black"),
    ("mosfet",      "ic_epoxy_black"),
    ("spd",         "ic_epoxy_black"),
    ("rcd",         "ic_epoxy_black"),
    ("cage",        "cage_nickel"),
    ("transceiver", "anodized_aluminum"),
    ("connector",   "ic_epoxy_black"),
    ("label",       "white_label"),
    ("pcb",         "pcb_solder_mask"),
]


def _find_blender() -> Optional[str]:
    env = os.environ.get("BLENDER")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        return env
    for c in _BLENDER_CANDIDATES:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return shutil.which("blender") or shutil.which("Blender")


_TEX_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "projects", "_textures")
# PBR map filename token -> job-side key
_TEX_MAPS = {"BaseColor": "base", "Roughness": "rough",
             "Normal": "normal", "Displacement": "disp", "Metallic": "metal"}


def _doc_render_mat(doc) -> Dict[str, str]:
    """Read a ``RenderMat`` spreadsheet (objectName -> materials key) from an
    open document if present (library parts author one via build_helpers). The
    part thus self-describes its appearance; {} if absent."""
    ss = next((o for o in doc.Objects
               if getattr(o, "TypeId", "") == "Spreadsheet::Sheet"
               and o.Name == "RenderMat"), None)
    out: Dict[str, str] = {}
    if ss is None:
        return out
    i = 2
    while True:
        try:
            a = ss.get("A%d" % i)
        except Exception:
            break
        if not a:
            break
        try:
            out[str(a)] = str(ss.get("B%d" % i))
        except Exception:
            pass
        i += 1
    return out


def _resolve_texture_maps(name: str) -> Dict[str, str]:
    """Find the PBR map files for texture set ``projects/_textures/<name>/``
    (any subfolder, e.g. ``4K/``). Returns {base,rough,normal,disp,metal:
    abspath} for the maps that exist. Run FreeCAD-venv-side so the abs paths
    can be handed to the (no-filesystem-context) Blender job."""
    import glob
    out: Dict[str, str] = {}
    root = os.path.join(_TEX_ROOT, name)
    for token, key in _TEX_MAPS.items():
        hits = [h for h in glob.glob(os.path.join(root, "**", "*%s*" % token),
                                     recursive=True) if "Preview" not in h]
        if hits:
            out[key] = os.path.abspath(sorted(hits, key=len)[0])
    return out


def _material_key_for(name: str, overrides: Dict[str, str]) -> Optional[str]:
    low = name.lower()
    # EXACT override first, so a longer name wins over a shorter substring key
    # (e.g. "FaceplateScrews" must NOT be captured by the "Faceplate" rule).
    for k, v in overrides.items():
        if k.lower() == low:
            return v
    # then substring overrides
    for k, v in overrides.items():
        if k.lower() in low:
            return v
    for sub, key in DEFAULT_MATERIAL_RULES:
        if sub in low:
            return key
    return None


def _world_shape(o):
    """Return ``o.Shape`` transformed into WORLD coordinates.

    A child inside an ``App::LinkGroup`` / ``App::Part`` / Group reports
    ``o.Shape`` in its PARENT (container) frame -- it does NOT include the
    container's Placement. A package mounted via a LinkGroup with a non-
    identity placement (``MI350_pkg`` / ``VSVJ1760_pkg`` at the board mount
    offset) therefore exports at the container origin, so packages collapse
    and STACK on each other. FreeCAD's ``getGlobalPlacement()`` is not exposed
    on these ``App::Link`` objects, so we compose the container-ancestor
    Placements by hand. ALWAYS export world coords -- never raw ``o.Shape``
    for a hierarchical assembly (AGENTS.md sec 8.9b / 8.14)."""
    anc = FreeCAD.Placement()                       # identity
    chain = []
    cur = o
    while True:
        parents = [p for p in (getattr(cur, "InList", None) or [])
                   if getattr(p, "TypeId", "") in _CONTAINER_TYPES]
        if not parents:
            break
        chain.append(parents[0])
        cur = parents[0]
    for c in reversed(chain):                        # outermost container first
        anc = anc.multiply(c.Placement)
    ws = o.Shape.copy()
    ws.Placement = anc.multiply(ws.Placement)
    return ws


def _export_part_meshes(sources, parts_dir: str, overrides, *,
                        lin_defl: float, ang_defl: float):
    """Tessellate each source Shape to a real mesh and write it as a named
    ``.ply`` into ``parts_dir``. Returns a list of part dicts
    ``{"file", "name", "pbr"}``.

    Why explicit tessellation (not glb): FreeCAD's headless glTF export
    (``ImportGui.export``) writes only node transforms -- the geometry is
    tessellated by the *GUI* ViewObject, which doesn't exist headlessly,
    so the glb imports into Blender as empty nodes. ``MeshPart`` always
    produces real triangles regardless of GUI state.
    """
    import MeshPart  # noqa: E402  (FreeCAD module, runtime-injected)
    parts = []
    for idx, o in enumerate(sources):
        mesh = MeshPart.meshFromShape(
            Shape=_world_shape(o),          # WORLD coords (see _world_shape)
            LinearDeflection=lin_defl,
            AngularDeflection=ang_defl,
            Relative=False,
        )
        fpath = os.path.join(parts_dir, f"{idx:03d}__{o.Name}.ply")
        mesh.write(fpath)
        key = _material_key_for(o.Name, overrides)
        pbr = MATERIALS[key].as_pbr() if key else None
        if pbr and pbr.get("texture_set"):
            pbr["texture_maps"] = _resolve_texture_maps(pbr["texture_set"])
        parts.append({"file": fpath, "name": o.Name, "pbr": pbr})
    return parts


def render_blender(
    fcstd_path: str,
    png_path: str,
    *,
    material_map: Optional[Dict[str, str]] = None,
    width: int = 1920,
    height: int = 1200,
    samples: int = 160,
    engine: str = "CYCLES",
    view: str = "hero",
    lens_mm: float = 80.0,
    film_transparent: bool = False,
    floor: bool = True,
    background: Optional[str] = None,
    light_mult: float = 1.0,
    key_offset: Optional[list] = None,
    key_world_z: Optional[float] = None,
    key_size_r: Optional[float] = None,
    sun_energy: Optional[float] = None,
    key_energy_mult: Optional[float] = None,
    fill_energy_mult: Optional[float] = None,
    spot_energy_mult: Optional[float] = None,
    spot_deg: Optional[float] = None,
    spot_blend: Optional[float] = None,
    reflector_strength: Optional[float] = None,
    view_yaw_deg: Optional[float] = None,
    lighting: Optional[str] = None,
    backdrop_color: Optional[list] = None,
    lin_defl: float = 0.03,
    ang_defl: float = 0.25,
    blender_bin: Optional[str] = None,
    timeout: float = 600.0,
    keep_temp: bool = False,
    save_blend: bool = True,
    blend_path: Optional[str] = None,
) -> bool:
    """Render ``fcstd_path`` to ``png_path`` via Blender. Returns True on
    success, False (best-effort) if Blender is unavailable.

    ``view`` is one of: ``hero`` (default), ``iso``, ``iso_left``,
    ``front``, ``right``, ``top``.
    ``material_map`` maps an object Name (or substring) to a key in
    ``materials.MATERIALS``; unmapped objects fall back to the rule table.
    ``lin_defl`` / ``ang_defl`` are the tessellation tolerances (smaller =
    smoother curves = bigger mesh).
    ``background`` (optional) selects a studio preset in the Blender job:
    ``"white"`` (a PURE TRANSPARENT PNG -- alpha background, never grey, drop
    it on any slide) or ``"black"`` (the part composited over a FLAT CONSTANT
    pure-black backdrop that is unaffected by illumination and reflects
    nothing). When ``None`` the legacy gradient-world + grey-floor behaviour
    is preserved.
    ``backdrop_color`` ([r,g,b], 0..1) explicitly overrides the preset's flat
    composite backdrop -- pass ``None`` to keep the preset default.
    ``light_mult`` scales all light energies; ``key_offset`` ([x,y,z] in
    units of the model bounding-sphere radius) repositions the key light.
    ``key_world_z`` pins the key light to an ABSOLUTE world Z (mm) -- e.g. 75
    to drop it low so it lights the broad face of a standing card instead of
    its top edge (also dims/forwards the overhead fill).
    ``key_size_r`` (only when ``key_world_z`` is set) is the KEY area-light
    size in units of the bounding-sphere radius: SMALL (~0.2) gives a crisp
    specular glint on polished metal, large (~2) a dull soft blob.
    ``sun_energy`` (standing-card rig) is the crisp front SUN's irradiance --
    the sparkle on the metals + the hard, realistic shadow.
    ``key_energy_mult`` multiplies the KEY energy only.
    ``fill_energy_mult`` scales the dim shadow-lift Fill (turn DOWN to stop a
    too-bright top edge / a flat-flooded cover).
    ``spot_energy_mult`` scales the main KeySpot -- the close cone light that
    makes a bright pool fading into shadow ACROSS the flat lid (the thing a
    sun/distant light cannot do). ``spot_deg`` is its cone full-angle and
    ``spot_blend`` (0..1) its soft-edge.
    ``reflector_strength`` (standing-card rig) is the emission radiance of the
    camera-invisible graded "softbox" CARD the metal cover reflects -- the main
    lever for how bright the cover's studio sweep reads (turn DOWN for a
    moodier cover, UP for a brighter one). Paired with a black flag card so the
    cover shows a real bright->dark gradient on white OR black backgrounds.
    ``view_yaw_deg`` rotates the camera azimuth about world Z (the card-height
    axis) so the part can be turned left/right of head-on (positive = the part
    appears to rotate to the LEFT); done on the camera so the brushed-grain
    tangent stays aligned to world X.
    ``save_blend`` (default True) writes a SELF-CONTAINED ``.blend`` next to
    the PNG (or to ``blend_path``) so the scene can be reopened / re-rendered
    in Blender without rebuilding the model from FreeCAD.
    """
    fcstd_path = str(Path(fcstd_path).expanduser().resolve())
    png_path = str(Path(png_path).expanduser().resolve())
    os.makedirs(os.path.dirname(png_path) or ".", exist_ok=True)
    overrides = material_map or {}

    blend_out = None
    if save_blend:
        blend_out = str(Path(blend_path or (os.path.splitext(png_path)[0]
                        + ".blend")).expanduser().resolve())
        os.makedirs(os.path.dirname(blend_out) or ".", exist_ok=True)

    blender = blender_bin or _find_blender()
    if blender is None:
        print("[blender_render] Blender not found; set $BLENDER or install "
              "Blender.app. Skipping.", file=sys.stderr)
        return False

    tmpdir = tempfile.mkdtemp(prefix="blendrender_")
    parts_dir = os.path.join(tmpdir, "parts")
    os.makedirs(parts_dir, exist_ok=True)
    cfg_path = os.path.join(tmpdir, "job.json")

    doc = FreeCAD.openDocument(fcstd_path)
    try:
        # The part/assembly may carry a `RenderMat` map (object -> materials
        # key) authored WITH it (library parts do). Use it as the base material
        # assignment so a part renders with its library-authored appearance and
        # needs no hand-written map; an explicit `material_map=` still wins.
        _rm = _doc_render_mat(doc)
        # Assemblies (boards) carry the map as a sidecar JSON next to the
        # .FCStd instead of an in-doc spreadsheet; merge it too.
        try:
            import json
            _side = os.path.splitext(fcstd_path)[0] + ".rendermat.json"
            if os.path.exists(_side):
                with open(_side) as _f:
                    _rm = {**json.load(_f), **_rm}
        except Exception:
            pass
        if _rm:
            overrides = {**_rm, **overrides}
        sources = pick_export_sources(doc, include_balls=True)
        if not sources:
            print("[blender_render] no visible solids to render.",
                  file=sys.stderr)
            return False
        parts = _export_part_meshes(sources, parts_dir, overrides,
                                    lin_defl=lin_defl, ang_defl=ang_defl)
    finally:
        FreeCAD.closeDocument(doc.Name)

    cfg = {
        "parts": parts,
        "out": png_path,
        "width": width, "height": height, "samples": samples,
        "engine": engine, "view": view, "lens_mm": lens_mm,
        "film_transparent": film_transparent, "floor": floor,
        "background": background, "light_mult": light_mult,
        "key_offset": key_offset,
    }
    # Only inject these when explicitly set, so the Blender job's preset
    # defaults (``backdrop_color`` derived from ``background``) are not
    # clobbered by a None.
    if key_world_z is not None:
        cfg["key_world_z"] = key_world_z
    if key_size_r is not None:
        cfg["key_size_r"] = key_size_r
    if sun_energy is not None:
        cfg["sun_energy"] = sun_energy
    if key_energy_mult is not None:
        cfg["key_energy_mult"] = key_energy_mult
    if fill_energy_mult is not None:
        cfg["fill_energy_mult"] = fill_energy_mult
    if spot_energy_mult is not None:
        cfg["spot_energy_mult"] = spot_energy_mult
    if spot_deg is not None:
        cfg["spot_deg"] = spot_deg
    if spot_blend is not None:
        cfg["spot_blend"] = spot_blend
    if reflector_strength is not None:
        cfg["reflector_strength"] = reflector_strength
    if view_yaw_deg is not None:
        cfg["view_yaw_deg"] = view_yaw_deg
    if lighting is not None:
        cfg["lighting"] = lighting
    if backdrop_color is not None:
        cfg["backdrop_color"] = backdrop_color
    if blend_out:
        cfg["blend_out"] = blend_out
    json.dump(cfg, open(cfg_path, "w"))

    job = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "blender_render_job.py")
    cmd = [blender, "--background", "--factory-startup",
           "--python", job, "--", cfg_path]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
        ok = proc.returncode == 0 and os.path.exists(png_path) \
            and os.path.getsize(png_path) > 0
        if not ok:
            sys.stderr.write(
                f"[blender_render] Blender rc={proc.returncode}\n"
                f"--- stdout (tail) ---\n{proc.stdout[-3000:]}\n"
                f"--- stderr (tail) ---\n{proc.stderr[-2000:]}\n")
        else:
            print(f"[blender_render] wrote {png_path} "
                  f"({os.path.getsize(png_path)/1e6:.2f} MB)")
            if blend_out and os.path.exists(blend_out):
                print(f"[blender_render] saved blend {blend_out} "
                      f"({os.path.getsize(blend_out)/1e6:.2f} MB)")
        return ok
    except subprocess.TimeoutExpired:
        print(f"[blender_render] timed out after {timeout}s", file=sys.stderr)
        return False
    finally:
        if not keep_temp:
            shutil.rmtree(tmpdir, ignore_errors=True)
        else:
            print(f"[blender_render] kept temp: {tmpdir}", file=sys.stderr)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Render a FreeCAD .FCStd photorealistically via Blender.")
    p.add_argument("fcstd", help="input .FCStd path")
    p.add_argument("-o", "--output", default=None,
                   help="output PNG (default <fcstd>_render.png)")
    p.add_argument("--view", default="hero",
                   choices=("hero", "iso", "iso_left", "front", "right", "top"))
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1200)
    p.add_argument("--samples", type=int, default=160)
    p.add_argument("--engine", default="CYCLES",
                   choices=("CYCLES", "BLENDER_EEVEE"))
    p.add_argument("--lens", type=float, default=80.0, dest="lens_mm")
    p.add_argument("--lin-defl", type=float, default=0.03, dest="lin_defl",
                   help="linear tessellation tolerance mm (smaller=smoother)")
    p.add_argument("--ang-defl", type=float, default=0.25, dest="ang_defl",
                   help="angular tessellation tolerance rad")
    p.add_argument("--background", default=None,
                   choices=("white", "black"),
                   help="studio preset: white = transparent PNG (never grey); "
                        "black = flat absorbent black backdrop (composited)")
    p.add_argument("--transparent", action="store_true",
                   help="transparent background (no floor)")
    p.add_argument("--no-floor", action="store_true")
    p.add_argument("--no-blend", action="store_true",
                   help="do NOT save the reusable .blend next to the PNG")
    p.add_argument("--blend", default=None,
                   help="explicit .blend output path (default <png>.blend)")
    p.add_argument("--keep-temp", action="store_true")
    args = p.parse_args(argv)

    out = args.output or (os.path.splitext(args.fcstd)[0] + "_render.png")
    ok = render_blender(
        args.fcstd, out,
        width=args.width, height=args.height, samples=args.samples,
        engine=args.engine, view=args.view, lens_mm=args.lens_mm,
        background=args.background,
        film_transparent=args.transparent,
        floor=not (args.no_floor or args.transparent),
        lin_defl=args.lin_defl, ang_defl=args.ang_defl,
        keep_temp=args.keep_temp,
        save_blend=not args.no_blend, blend_path=args.blend,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

