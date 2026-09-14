"""prep_oriole_nocover_render.py -- build a render-ready copy of the Oriole GPU
HyperCard from the NEW **no-cover** model
``models/oriole_gpu_hypercard/OrioleGPUHyperCard_nocover.FCStd``.

With the top cover removed, the populated board is fully EXPOSED, so unlike
``prep_oriole_render.py`` (which materials a closed enclosure + etched-cover
logos) this prep has to give proper, distinct materials to every newly-visible
board part: the black PCB + ENIG gold fingers, the two big GPU packages
(MI350 + VSVJ1760: green substrate, nickel stiffener ring, silicon dies,
decoupling caps), the whole top-side SMT cloud (MLCC caps, black-epoxy ICs,
power FETs, inductors, crystals, tantalum), and the standing DDR5 DIMMs.

Why a board-doc traversal:
  The no-cover model mounts the populated board as four cross-document
  ``App::Link`` wrappers (``Board_Bare_PCB`` / ``Board_Big_Chips`` /
  ``Board_SMT_Top`` / ``Board_DDR_RAM``) pointing at the sibling
  ``_GPU_HyperCard_board.FCStd``. Each wrapper resolves to ONE lumped shape,
  which would force ONE material for "all big chips" etc. To material the
  exposed parts correctly we instead read the board doc's own named functional
  groups (whose resolved ``.Shape`` already aggregates their subtree) and
  translate them into the enclosure world frame by the wrapper's mount offset
  (a pure translation, verified against the lumped wrapper bbox).

The Blender bridge is ONE MATERIAL PER OBJECT, so each material group is baked
into one descriptively-named ``Part::Feature`` compound. The card is kept in its
NATIVE orientation -- lying FLAT on its bottom cover (Oriole box bottom), board
face up -- so a top-down 3/4 studio camera looks down into the open chassis
(which is also what makes the flat, board-seated MI350/VSVJ1760 packages clearly
visible). Set ``$ORIOLE_NOCOVER_STAND=1`` to restore the standing-card pose.

It does NOT modify the canonical model. Output:
``projects/oriole_gpu_hypercard/output/Oriole_GPU_Hypercard_nocover_render.FCStd``.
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


# --- Source: the no-cover model in the MODELING area, where its board sibling
#     (`_GPU_HyperCard_board.FCStd`) lives next to it so the cross-doc links
#     resolve. Override with $ORIOLE_NOCOVER_SRC. ----------------------------
def _resolve_src() -> Path:
    env = os.environ.get("ORIOLE_NOCOVER_SRC")
    if env:
        return Path(env).expanduser().resolve()
    import project_paths
    return Path(project_paths.model_path(
        "oriole_gpu_hypercard", "OrioleGPUHyperCard_nocover.FCStd")).resolve()


SRC = _resolve_src()
BOARD_DOC_NAME = "_GPU_HyperCard_board"
import project_paths as _pp
BOARD_SIBLING = _pp.model_path(
    "oriole_gpu_hypercard", "_GPU_HyperCard_board.FCStd")

_CONTAINER_TYPES = ("App::Part", "App::LinkGroup",
                    "Assembly::AssemblyObject", "App::DocumentObjectGroup")

# The card lies FLAT on its bottom cover (Oriole box bottom) for this render --
# i.e. the model's NATIVE orientation (bottom cover at the lowest Z, the
# populated board face up +Z, faceplate at the -X end). So the orientation
# transform is IDENTITY: we do NOT stand the card up. A top-down 3/4 camera
# (run_oriole_nocover_render uses `iso`) then looks down onto the open chassis,
# which is also what finally makes the flat, board-seated MI350 / VSVJ1760
# packages clearly visible (a low side view saw them edge-on behind the tall
# DDR DIMMs). Set $ORIOLE_NOCOVER_STAND=1 to restore the standing-card pose.
if os.environ.get("ORIOLE_NOCOVER_STAND", "0") != "0":
    ORIENT_ROT = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0)
else:
    ORIENT_ROT = FreeCAD.Rotation()   # identity -> flat on the bottom cover

SCREW_Z_SPLIT = -20.0  # leaf center Z below this = bottom-cover screw, else faceplate

# (Seating note: the MI350/VSVJ1760 LinkGroup placements already carry Z=1.54,
# which seats the packages on the PCB top -- so once the group placement is
# applied (see step 3) NO extra seating lift is needed. The earlier manual lift
# was a workaround for the missing group placement and is gone.)

# --- Object Name -> materials.MATERIALS key (the render groups this prep emits).
#     The runner (run_oriole_nocover_render.py) imports this for the Blender
#     material_map so FreeCAD-GUI and Blender stay in sync.
GROUP_MATERIAL = {
    # enclosure / mechanical (still present with the cover off)
    "Faceplate":        "nickel_steel",
    "BottomCover":      "brushed_black_hero",   # the tray the board sits in
    "OSFP_Cage":        "nickel_steel",         # incl. the EMI fingers
    "OSFP_Connectors":  "ic_epoxy_black",       # black SMT connector housings
    "FaceplateScrews":  "nickel_matte",
    "BottomScrews":     "matte_black",
    # newly-exposed bare board
    "PCB":              "pcb_black",            # black server soldermask (MI350P)
    "GoldFingers":      "gold_plating",         # ENIG PCIe card edge
    # newly-exposed big GPU packages (MI350 + VSVJ1760)
    "Pkg_Substrate":    "gpu_substrate_dark",   # big-GPU substrate is dark, NOT green
    "Pkg_Ring":         "nickel_steel",         # nickel stiffener rings
    "Pkg_Dies":         "gpu_silicon_dark",     # bare silicon -> very dark grey
    "Pkg_Caps":         "mlcc_ceramic",         # package decoupling caps
    # newly-exposed top-side SMT cloud
    "SMT_Caps":         "mlcc_ceramic",         # MLCC ceramic chip caps
    "SMT_ICs":          "ic_epoxy_black",       # QFN/SOT/SOIC/DFN/BGA epoxy
    "SMT_Power":        "ic_epoxy_black",       # LFPAK/SOT223 power packages
    "SMT_Inductors":    "inductor_ferrite",     # molded power inductors
    "SMT_Metal":        "tin_lead",             # crystal/oscillator metal cans
    "SMT_Tant":         "tantalum_polymer",     # tantalum bulk caps
    # newly-exposed DDR5 memory -- split so a real RDIMM reads (black PCB, rows
    # of dark DRAM, tan caps, an RCD, and GOLD edge fingers), not one flat blob:
    "DDR_Sockets":      "socket_black_plastic", # reflective textured black plastic
    "DDR_PCB":          "pcb_green_dark",       # dark green RDIMM solder mask
    "DDR_GoldFingers":  "gold_plating",         # gold edge contacts (the signature)
    "DDR_DRAM":         "dram_black",           # DRAM FBGA epoxy (dark, distinct from PCB)
    "DDR_ICs":          "ic_epoxy_black",       # RCD / SPD / temp sensors
    "DDR_Caps":         "mlcc_ceramic",         # MLCC decoupling caps (tan)
}


def _world_shape(o, offset=None):
    """``o.Shape`` in WORLD coords. Part::Features carry a separate Placement
    (bake the global placement); App::Link / App::LinkGroup resolve their
    ``.Shape`` already placed in their document's global frame. ``offset`` (the
    board-mount translation) shifts a board-doc shape into the enclosure
    world frame."""
    ws = o.Shape.copy()
    if hasattr(o, "getGlobalPlacement"):
        ws.Placement = o.getGlobalPlacement()
    if offset is not None:
        ws.translate(offset)
    return ws


def _stand_up(shape):
    return shape.transformed(ORIENT_ROT.toMatrix())


# --- board-doc functional-group classification -------------------------------
def _classify_smt(name: str):
    """SMT_Top child link Name -> material group."""
    n = name.upper()
    if n.startswith(("C0201", "C0402", "C0603", "C0805", "C1206")):
        return "SMT_Caps"
    if n.startswith("IND"):
        return "SMT_Inductors"
    if n.startswith("TANT"):
        return "SMT_Tant"
    if n.startswith(("XTAL", "OSC")):
        return "SMT_Metal"
    if n.startswith(("LFPAK", "SOT223")):
        return "SMT_Power"
    # VQFN / SOT23 / SOIC / MSOP / DFN / BGA / SOD123 ...
    return "SMT_ICs"


def _pkg_group(name: str):
    """MI350/VSVJ1760 package child App::Link Name -> material group.
    Returns None for BgaBalls (occluded between substrate and PCB -> skip)."""
    if "BgaBalls" in name:
        return None
    if name.endswith("Substrate"):
        return "Pkg_Substrate"
    if name.endswith("StiffenerRing"):
        return "Pkg_Ring"
    if "DecouplingCaps" in name:
        return "Pkg_Caps"
    # IOD_Logo / SiliconDie_Logo / XCDs -> dies
    return "Pkg_Dies"


# --- placement-aware extraction ---------------------------------------------
# CRITICAL: ``obj.Shape`` bakes obj's OWN placement + all its descendants, but
# NOT its ancestors'. So a child read out of a container that has a non-identity
# placement (e.g. the MI350_pkg / VSVJ1760_pkg LinkGroups at (125.9,26.7,1.54) /
# (54.1,18.7,1.54), or a DDR5_RDIMM App::Link rotated upright) lands at the
# CONTAINER-LOCAL origin unless we re-apply the container's world placement. The
# v2 render hit exactly this: both packages collapsed onto the board origin
# (-76.7,-25.8) and overlapped. ``_place`` applies the parent's accumulated
# world placement (board-doc frame) on top of the child shape, then the board
# mount offset, so every sub-part lands at its TRUE world position.

def _kids(o):
    """Authoritative child list for a container (App::Part / LinkGroup /
    Assembly / DocumentObjectGroup)."""
    return list(getattr(o, "Group", None) or getattr(o, "ElementList", None) or [])


def _resolve_linked(o):
    lo = getattr(o, "LinkedObject", None)
    if isinstance(lo, (list, tuple)):
        lo = lo[0] if lo else None
    return lo


def _place(shape, parent_world_plc, offset):
    """Shape in WORLD coords: apply the parent's accumulated world placement
    (board-doc frame) on top of the shape's own placement, then the mount
    offset."""
    ws = shape.copy()
    ws.Placement = parent_world_plc.multiply(ws.Placement)
    ws.translate(offset)
    return ws


def _ddr_group(name: str):
    """A DDR5 RDIMM sub-part Name -> material group."""
    if "Finger" in name:
        return "DDR_GoldFingers"
    if "PCB" in name:
        return "DDR_PCB"
    if "DRAM" in name:
        return "DDR_DRAM"
    if any(k in name for k in ("RCD", "SPD", "TempSensor", "TS0", "TS1")):
        return "DDR_ICs"
    if name.startswith(("C0201", "C0402", "C0603", "C0805", "C1206")) \
            or "Ceramic" in name or "EndCap" in name:
        return "DDR_Caps"
    return "DDR_ICs"


def _collect_rdimm(link, base_plc, offset, add):
    """Split ONE DDR5 RDIMM (an App::Link to a full RDIMM assembly) into its
    realistic material groups (PCB / gold fingers / DRAM / ICs / caps),
    re-applying the RDIMM link's world placement so it doesn't collapse to the
    board origin. ``base_plc`` is DDR_RAM's accumulated world placement."""
    asm = _resolve_linked(link)
    if asm is None:
        return
    asm_frame = base_plc.multiply(link.Placement).multiply(asm.Placement)
    for part in _kids(asm):                      # Bare_PCB / Front_Side / Back_Side
        if part.TypeId not in _CONTAINER_TYPES:
            continue
        part_frame = asm_frame.multiply(part.Placement)
        for c in _kids(part):
            # Skip pure aggregator groups: their members are ALSO direct part
            # members, so taking both would double-count (e.g. C0201_Front).
            if c.TypeId == "App::DocumentObjectGroup":
                continue
            s = getattr(c, "Shape", None)
            if not (s and getattr(s, "Solids", None)):
                continue
            # The RDIMM PCB LinkGroup bundles the black PCB + 4 GOLD finger banks
            # -- descend it so the fingers get gold and the board gets black.
            if c.TypeId == "App::LinkGroup" and "PCB" in c.Name:
                c_frame = part_frame.multiply(c.Placement)
                for sub in _kids(c):
                    ss = getattr(sub, "Shape", None)
                    if ss and getattr(ss, "Solids", None):
                        add(_ddr_group(sub.Name), _place(ss, c_frame, offset))
            else:
                add(_ddr_group(c.Name), _place(s, part_frame, offset))


def _enclosure_group(o):
    """nocover-doc leaf Part::Feature -> material group (screws by Z)."""
    nm = o.Name
    if nm.startswith("Screw"):
        cz = o.Shape.BoundBox.Center.z
        return "BottomScrews" if cz < SCREW_Z_SPLIT else "FaceplateScrews"
    if nm == "Faceplate":
        return "Faceplate"
    if nm == "BottomCover":
        return "BottomCover"
    if nm == "OSFP_Cage":
        return "OSFP_Cage"
    if nm.startswith("OSFP_SMT_Connector"):
        return "OSFP_Connectors"
    return None


def build(output_path: str | None = None) -> str:
    if output_path is None:
        output_path = project_paths.output_path(
            "oriole_gpu_hypercard", "Oriole_GPU_Hypercard_nocover_render.FCStd")
    output_path = str(Path(output_path).expanduser().resolve())

    nocov = FreeCAD.openDocument(str(SRC))
    nocov_name = nocov.Name

    # board doc auto-loads as a sibling; open explicitly as a fallback.
    try:
        bd = FreeCAD.getDocument(BOARD_DOC_NAME)
    except Exception:
        bd = FreeCAD.openDocument(str(Path(BOARD_SIBLING).resolve()))
    bd.recompute()

    # mount offset that maps board-doc global coords -> enclosure world coords
    bl = nocov.getObject("Board_Bare_PCB")
    offset = FreeCAD.Vector(bl.Placement.Base) if bl else FreeCAD.Vector(0, 0, 0)
    print(f"[prep-nocover] board mount offset = {tuple(round(c,3) for c in offset)}")

    buckets: dict[str, list] = {}

    def add(grp, shape):
        buckets.setdefault(grp, []).append(shape)

    # 1) enclosure / mechanical leaves (from the nocover doc, world coords)
    for o in nocov.Objects:
        s = getattr(o, "Shape", None)
        if s is None or not getattr(s, "Solids", None):
            continue
        if o.TypeId in _CONTAINER_TYPES or o.TypeId == "App::Link":
            continue  # skip containers + the lumped Board_* wrapper links
        grp = _enclosure_group(o)
        if grp is None:
            print(f"[prep-nocover] WARN ungrouped enclosure leaf {o.Name!r} -> skip")
            continue
        add(grp, _world_shape(o))

    # 2) bare board: PCB + gold fingers (board doc, offset to world)
    for nm, grp in (("PCB", "PCB"), ("PCIe_GoldFingers", "GoldFingers")):
        o = bd.getObject(nm)
        if o is not None and getattr(o.Shape, "Solids", None):
            add(grp, _world_shape(o, offset))

    # 3) big GPU packages (MI350 + VSVJ1760) -> substrate / ring / dies / caps.
    #    The package geometry lives in non-identity-placement LinkGroups
    #    (MI350_pkg @(125.9,26.7,1.54), VSVJ1760_pkg @(54.1,18.7,1.54)); the
    #    child links' .Shape is in the GROUP-LOCAL frame, so we MUST re-apply the
    #    group placement or both packages collapse onto the board origin and
    #    overlap (the v2 bug). The group's Z=1.54 already seats them on the PCB.
    for pkg in ("MI350_pkg", "VSVJ1760_pkg"):
        g = bd.getObject(pkg)
        if g is None:
            continue
        for link in g.ElementList:
            grp = _pkg_group(link.Name)
            if grp is None:
                continue  # BgaBalls (occluded)
            if getattr(link.Shape, "Solids", None):
                add(grp, _place(link.Shape, g.Placement, offset))

    # 4) top-side SMT cloud -> caps / ICs / power / inductors / metal / tant.
    #    These live directly under SMT_Top (identity placement), so their
    #    array .Shape is already board-global -> no parent placement to re-apply.
    smt = bd.getObject("SMT_Top")
    if smt is not None:
        for link in smt.Group:
            s = getattr(link, "Shape", None)
            if not (s and getattr(s, "Solids", None)):
                continue
            add(_classify_smt(link.Name), _world_shape(link, offset))

    # 5) DDR5 memory: black sockets + the RDIMMs split into PCB / gold fingers /
    #    DRAM / ICs / caps so they read as real modules (see _collect_rdimm).
    ddr = bd.getObject("DDR_RAM")
    if ddr is not None:
        ident = FreeCAD.Placement()   # DDR_RAM + its parents are identity
        for c in _kids(ddr):
            if "Socket" in c.Name:
                s = getattr(c, "Shape", None)
                if s and getattr(s, "Solids", None):
                    add("DDR_Sockets", _world_shape(c, offset))
            elif "RDIMM" in c.Name:
                _collect_rdimm(c, ident, offset, add)

    # --- fresh render doc: one flattened, descriptively-named Part::Feature per
    #     material group, stood up so the studio camera/lighting line up. -------
    doc = FreeCAD.newDocument("Oriole_NoCover_Render")
    materials_map = {}
    for grp, shapes in buckets.items():
        if not shapes:
            continue
        feat = doc.addObject("Part::Feature", grp)
        feat.Shape = _stand_up(Part.makeCompound(shapes))
        materials_map[grp] = MATERIALS[GROUP_MATERIAL[grp]]
        bb = feat.Shape.BoundBox
        print(f"[prep-nocover] {grp:16s} solids={len(feat.Shape.Solids):>5} "
              f"-> {GROUP_MATERIAL[grp]:20s} "
              f"X[{bb.XMin:7.1f},{bb.XMax:7.1f}] "
              f"Y[{bb.YMin:7.1f},{bb.YMax:7.1f}] Z[{bb.ZMin:7.1f},{bb.ZMax:7.1f}]")

    doc.recompute()
    doc.saveAs(output_path)
    apply_default_visibility(doc, output_path, materials=materials_map)
    print(f"[prep-nocover] groups: " +
          ", ".join(f"{n}={len(s)}" for n, s in buckets.items()))
    print(f"[prep-nocover] wrote {output_path}")

    FreeCAD.closeDocument(doc.Name)
    return output_path


if __name__ == "__main__":
    build()

