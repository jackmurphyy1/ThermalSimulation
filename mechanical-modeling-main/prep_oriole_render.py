"""prep_oriole_render.py -- build a render-ready copy of the Oriole GPU
HyperCard from the NEW model ``inputs/OrioleHypercard2.0.FCStd``.

The new model already contains, in the correct place:
  * the AMD-Instinct, Oriole, and PRISM-6.4Tbps logos ETCHED into the cover,
  * the PRISM silver SHELF (a perimeter step-down) etched into the cover,
  * the OSFP-cage EMI fingers, the PCIe-faceplate screws, and the bottom-cover
    screws.
So we no longer BUILD any of those (the old SVG-import + engrave code is gone).

What this prep still has to do, because the Blender bridge is ONE MATERIAL PER
OBJECT and the cover is a single solid with a single material:

  1. Group the leaf solids by material role (from each leaf's Label), placed in
     WORLD coords via ``getGlobalPlacement`` (robust to the nested containers).
  2. Split the screws into FACEPLATE vs BOTTOM-COVER by height (Z): the faceplate
     screws sit high (near the bracket), the bottom-cover screws sit deep.
  3. COLOUR the etched marks. The cover carries the logo/shelf geometry as
     recessed FACES, not separate solids -- so we extract those recess FLOOR
     faces (by their depth below the measured lid top + their X region) and cap
     them with thin coloured inlay solids: silver AMD, orange Oriole, black
     PRISM, silver shelf. The cover keeps its recesses; the caps fill them with
     colour, framed by the black recess walls -> reads as engraved-and-filled.
  4. Stand the card up (PCIe gold-finger edge down) and save a flattened,
     descriptively-named render doc + per-object materials.

It does NOT modify the canonical model. Output:
``projects/oriole_gpu_hypercard/output/Oriole_GPU_Hypercard_render.FCStd``.
"""

from __future__ import annotations

import os
from pathlib import Path

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part

import project_paths
from fcstd_visibility import apply_default_visibility
from materials import MATERIALS


def _resolve_src() -> Path:
    """Source model for the render.

    Modeling -> rendering HANDOFF (see models/README.md): prefer the
    generated LOADED model from the modeling area
    ``models/oriole_gpu_hypercard/OrioleGPUHyperCard_loaded.FCStd`` (the
    enclosure + populated board, built by build_oriole_loaded.py); fall
    back to the legacy bare-enclosure input if it hasn't been built yet so
    nothing breaks mid-migration. Override with $ORIOLE_RENDER_SRC.
    """
    env = os.environ.get("ORIOLE_RENDER_SRC")
    if env:
        return Path(env).expanduser().resolve()
    loaded = Path(project_paths.model_path(
        "oriole_gpu_hypercard", "OrioleGPUHyperCard_loaded.FCStd",
        create=False))
    if loaded.exists():
        return loaded.resolve()
    return Path(
        "projects/oriole_gpu_hypercard/inputs/OrioleHypercard2.0.FCStd"
    ).resolve()


SRC = _resolve_src()

_CONTAINER_TYPES = ("App::Part", "App::LinkGroup",
                    "Assembly::AssemblyObject", "App::DocumentObjectGroup")

# Each render group -> the materials.MATERIALS key it carries. Used both for the
# FreeCAD-GUI material (apply_default_visibility) and as the BASE for the Blender
# material map (run_oriole_render builds MATERIAL_MAP from this; the clear/blue
# hero overrides the cover + silver accents to the brighter hero materials).
GROUP_MATERIAL = {
    "TopCover":        "brushed_black_aluminum",
    "BottomCover":     "brushed_black_aluminum",
    "Faceplate":       "nickel_steel",
    "Cage":            "nickel_steel",      # incl. the new EMI fingers
    "HeatSink":        "matte_black",
    "PCB":             "pcb_black",
    "GoldFingers":     "gold_plating",
    "Chips":           "ic_epoxy_black",   # loaded-board MI350 + VSVJ1760
    "Internals":       "ic_epoxy_black",
    "FaceplateScrews": "nickel_matte",      # faceplate hue, less shiny
    "BottomScrews":    "matte_black",       # black like the cover, no brush
}
# The etched marks (capped as their own objects so they can be materialled).
LOGO_SILVER_KEY = "polished_silver"   # AMD Instinct wordmark (hero: chrome_bright)
STEP_SILVER_KEY = "polished_silver"   # back-compat alias
SHELF_KEY = "polished_silver"         # the PRISM perimeter shelf (hero: chrome_bright)
ORIOLE_LOGO_KEY = "engraved_orange"   # "Oriole" on the black top
PRISM_LOGO_KEY = "matte_black"        # "PRISM 6.4Tbps" on the silver shelf
PRISM_PANEL_KEY = SHELF_KEY           # back-compat alias

# Stand the card UP (PCIe gold-finger edge -> floor): +90 deg about X. Maps the
# broad logo face (+Z) -> -Y (toward the hero camera) and the card-height (Y) ->
# Z (vertical), leaving the card-length (X) axis fixed so the brushed grain
# tangent stays aligned to world X.
STAND_UP_ROT = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0)

# --- Etched-mark extraction (depths measured below the lid top plane) ---------
# The marks are recessed into the cover; the SHELF is a ~1 mm perimeter step.
ETCH_LOGO = 0.10      # AMD + Oriole glyph floors recessed ~0.10 below the top
SHELF_DROP = 1.00     # the silver perimeter shelf is a ~1.0 mm step-down
ETCH_PRISM = 1.10     # PRISM glyph floors ~0.10 into the shelf (=1.10 below top)
ETCH_TOL = 0.07       # Z tolerance when matching a recess level
SCREW_Z_SPLIT = -20.0  # leaf center Z below this = bottom-cover screw, else faceplate
ORIOLE_EDGE_BAND = 30.0  # Oriole/PRISM live within this many mm of the +X edge


def _world_shape(o):
    """``o.Shape`` placed in WORLD coordinates (handles the nested containers).

    Part::Feature shapes are local (placement separate) -> bake the global
    placement. App::Link / App::LinkGroup objects (the loaded board is
    mounted as cross-doc container links) don't expose getGlobalPlacement
    headlessly, but their resolved ``Shape`` is already in world coords.
    """
    ws = o.Shape.copy()
    if hasattr(o, "getGlobalPlacement"):
        ws.Placement = o.getGlobalPlacement()
    return ws


def _stand_up(shape):
    return shape.transformed(STAND_UP_ROT.toMatrix())


def _group_for(label: str):
    """Map a leaf Label to a material group (screws handled separately)."""
    l = label.strip().lower()
    if l == "oriole box":
        return "TopCover"
    if l == "oriole box bottom":
        return "BottomCover"
    if l.startswith("oriole gate"):
        return "Faceplate"
    if "cage" in l:
        return "Cage"
    if "heat sink" in l or "heatsink" in l:
        return "HeatSink"
    if l.startswith("pcb") or l.startswith("bare_pcb"):
        return "PCB"
    if "goldfinger" in l or "gold finger" in l:
        return "GoldFingers"
    if "smt connection" in l or "connector" in l:
        return "Internals"
    # --- loaded-board container links (build_oriole_loaded mounts the
    #     populated board as a few cross-doc App::Link containers) --------
    if l.startswith("board_bare_pcb"):
        return "PCB"          # PCB body + gold fingers (lumped; refine later)
    if "big_chips" in l:
        return "Chips"        # MI350 + VSVJ1760 packages
    if "smt_top" in l or "smt_bottom" in l:
        return "Internals"    # the SMT cloud (lumped; refine later)
    return None


def _is_up(face, thresh=0.7):
    try:
        return face.normalAt(0, 0).z > thresh
    except Exception:
        return False


def _up_faces_in(shape, z_lo, z_hi, *, x_lo=-1e9, x_hi=1e9):
    """Up-facing faces whose center Z is in [z_lo, z_hi] and X in [x_lo, x_hi]."""
    out = []
    for f in shape.Faces:
        if not _is_up(f):
            continue
        c = f.CenterOfMass
        if z_lo <= c.z <= z_hi and x_lo <= c.x <= x_hi:
            out.append(f)
    return out


def _caps_from_faces(faces, thickness):
    """Extrude each recess FLOOR face UP by ``thickness`` into a thin solid cap;
    return a compound of the caps (or None). The cap fills the recess with a
    colourable solid while the cover keeps the (black) recess walls around it."""
    solids = []
    for f in faces:
        try:
            s = f.extrude(FreeCAD.Vector(0, 0, thickness))
            if getattr(s, "Solids", None):
                solids.append(s)
        except Exception as e:
            print(f"[prep] cap extrude skipped: {e}")
    return Part.makeCompound(solids) if solids else None


def build(output_path: str | None = None) -> str:
    if output_path is None:
        output_path = project_paths.output_path(
            "oriole_gpu_hypercard", "Oriole_GPU_Hypercard_render.FCStd")
    output_path = str(Path(output_path).expanduser().resolve())

    src = FreeCAD.openDocument(str(SRC))
    src_name = src.Name

    # 1) bucket every leaf solid by material group (world coords).
    buckets: dict[str, list] = {}
    cover_world = None
    for o in src.Objects:
        s = getattr(o, "Shape", None)
        if s is None or not getattr(s, "Solids", None):
            continue
        if o.TypeId in _CONTAINER_TYPES:
            continue
        ws = _world_shape(o)
        lab = o.Label
        if "screw" in lab.lower():
            grp = ("BottomScrews" if ws.BoundBox.Center.z < SCREW_Z_SPLIT
                   else "FaceplateScrews")
            buckets.setdefault(grp, []).append(ws)
            continue
        grp = _group_for(lab)
        if grp is None:
            print(f"[prep] WARN: ungrouped solid {lab!r} -> Internals")
            grp = "Internals"
        buckets.setdefault(grp, []).append(ws)
        if grp == "TopCover":
            cover_world = ws

    # 2) extract the etched marks from the cover as coloured caps.
    amd = oriole = prism = shelf = None
    if cover_world is not None:
        bb = cover_world.BoundBox
        ztop = max((f.CenterOfMass.z for f in cover_world.Faces if _is_up(f)),
                   default=0.0)
        x_split = bb.XMax - ORIOLE_EDGE_BAND   # Oriole/PRISM hug the +X edge
        print(f"[prep] cover lid top z={ztop:.3f}, X[{bb.XMin:.1f},{bb.XMax:.1f}]"
              f", Oriole/PRISM x>= {x_split:.1f}")

        amd_f = _up_faces_in(cover_world, ztop - ETCH_LOGO - ETCH_TOL,
                             ztop - ETCH_LOGO + ETCH_TOL, x_hi=x_split)
        ori_f = _up_faces_in(cover_world, ztop - ETCH_LOGO - ETCH_TOL,
                             ztop - ETCH_LOGO + ETCH_TOL, x_lo=x_split)
        prism_f = _up_faces_in(cover_world, ztop - ETCH_PRISM - ETCH_TOL,
                               ztop - ETCH_PRISM + ETCH_TOL, x_lo=x_split)
        shelf_f = _up_faces_in(cover_world, ztop - SHELF_DROP - ETCH_TOL,
                               ztop - SHELF_DROP + ETCH_TOL)

        amd = _caps_from_faces(amd_f, ETCH_LOGO - 0.02)            # ~0.08 cap
        oriole = _caps_from_faces(ori_f, ETCH_LOGO - 0.02)
        prism = _caps_from_faces(prism_f, ETCH_PRISM - SHELF_DROP - 0.02)  # ~0.08
        shelf = _caps_from_faces(shelf_f, 0.05)                    # thin shelf cap
        print(f"[prep] etch faces -> AMD={len(amd_f)} Oriole={len(ori_f)} "
              f"PRISM={len(prism_f)} shelf={len(shelf_f)}")

    # 3) fresh render doc with flattened, descriptively-named top-level
    #    Part::Features (so blender_render.pick_export_sources finds them).
    doc = FreeCAD.newDocument("Oriole_Render")
    materials_map = {}

    def _add(name, shape, matkey):
        feat = doc.addObject("Part::Feature", name)
        feat.Shape = _stand_up(shape)
        materials_map[name] = MATERIALS[matkey]
        return feat

    for grp_name, shapes in buckets.items():
        if not shapes:
            continue
        _add(grp_name, Part.makeCompound(shapes), GROUP_MATERIAL[grp_name])

    if amd is not None:
        _add("AMD_Logo", amd, LOGO_SILVER_KEY)
        print(f"[prep] AMD_Logo cap = {len(amd.Solids)} solids ({LOGO_SILVER_KEY}).")
    else:
        print("[prep] WARNING: AMD logo etch not found to cap.")
    if oriole is not None:
        _add("Oriole_Logo", oriole, ORIOLE_LOGO_KEY)
        print(f"[prep] Oriole_Logo cap = {len(oriole.Solids)} solids ({ORIOLE_LOGO_KEY}).")
    else:
        print("[prep] WARNING: Oriole logo etch not found to cap.")
    if prism is not None:
        _add("PRISM_Logo", prism, PRISM_LOGO_KEY)
        print(f"[prep] PRISM_Logo cap = {len(prism.Solids)} solids ({PRISM_LOGO_KEY}).")
    else:
        print("[prep] WARNING: PRISM logo etch not found to cap.")
    if shelf is not None:
        _add("Shelf", shelf, SHELF_KEY)
        print(f"[prep] Shelf cap = {len(shelf.Solids)} solids ({SHELF_KEY}).")
    else:
        print("[prep] WARNING: PRISM shelf not found to cap.")

    doc.recompute()
    doc.saveAs(output_path)
    apply_default_visibility(doc, output_path, materials=materials_map)

    print("[prep] groups: " + ", ".join(
        f"{n}={len(s)}" for n, s in buckets.items()))
    print(f"[prep] wrote {output_path}")

    FreeCAD.closeDocument(doc.Name)
    FreeCAD.closeDocument(src_name)
    return output_path


if __name__ == "__main__":
    build()
