"""build_oriole_loaded.py -- Oriole GPU HyperCard, LOADED.

Composes ``models/oriole_gpu_hypercard/OrioleGPUHyperCard_loaded.FCStd``:

  * the Oriole enclosure from ``OrioleHypercard2.0.FCStd`` -- top cover,
    bottom cover, faceplate, 6 screws, the 4-port OSFP cage
    ("4CageWithDeterence") and the 4 OSFP SMT connectors -- but with the
    TWO heatsinks REMOVED, and
  * a FRESHLY-rebuilt, fully-populated GPU HyperCard board (PCB + the
    LATEST MI350 + VSVJ1760 packages + the SMT cloud) dropped in where
    the enclosure's bare PCB used to be.

Design decisions (locked with the user):
  B) the board is REBUILT via ``build_gpu_hypercard.build`` so it uses the
     LATEST MI350 (build_mi350.py) + VSVJ1760 (build_vsvj1760.py) chips --
     we regenerate the library packages from those builders first.
  A) the ENCLOSURE's cage + 4 SMT connectors stay; the board's top-side
     SMT instances that would interfere with them are DELETED.
  C) the output lands in the new dedicated MODELING area
     ``models/oriole_gpu_hypercard/`` (see models/README.md).

How the pieces are mounted (AGENTS.md sec 8.14b):
  * the enclosure parts are STATIC imported BReps -> COPIED into local
    Part::Features with their world placement baked in (NOT cross-doc
    linked).
  * the board is a REGENERATED full package -> mounted via cross-document
    App::Link (its source doc stays open for link resolution), so the
    file stays small and the chips remain editable in their own docs.

The board lands in the enclosure by a PURE TRANSLATION computed at build
time by matching the fresh board's bare-PCB bounding box to the Oriole
bare-PCB bounding box (both come from the same PCB STEP, so no rotation).
"""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part  # noqa: F401

import project_paths
from fcstd_visibility import apply_default_visibility
from materials import MATERIALS

MODEL = "oriole_gpu_hypercard"
HERE = Path(__file__).resolve().parent

# Source enclosure model.
ORIOLE_SRC = project_paths.input_path(MODEL, "OrioleHypercard2.0.FCStd")

# User-requested PCB swap: use the imported "GPUHypercard import test"
# board (and its sibling _parts/ folder) from the legacy output/ pile,
# instead of build_gpu_hypercard's default library PCB.
PCB_SRC = str((HERE / "output" / "GPUHypercard import test.FCStd").resolve())

# The two heatsinks to drop (matched by Label).
HEATSINK_LABELS = {"heat sink top 2.0", "heat sink long 2.0"}


# ----------------------------------------------------------------------
#  GUI-only artefact preservation across a headless board re-save
# ----------------------------------------------------------------------
# A headless ``doc.save()`` drops ``GuiDocument.xml`` (+ any per-face
# ``DiffuseColor_*`` blobs) because there are no ViewProviders in memory
# to re-serialise. We re-inject ONLY those true GUI artefacts.
#
# We deliberately DO NOT round-trip ``PlacementList*`` / ``ScaleList*``
# (which the generic ``refresh_pcb_only`` helper does): this board is
# built FRESH in memory, so ``save()`` already writes every App::Link's
# PlacementList correctly from its live property. Re-injecting a
# pre-save snapshot of those binary blobs over the freshly-saved ones
# corrupts the Document.xml<->blob mapping and collapses every SMT array
# to the identity placement (all instances stacked at the origin). That
# was the "every Board_SMT_Top component at 0,0,1" bug.
_GUI_ONLY_NAMES = ("GuiDocument.xml",)
_GUI_ONLY_PREFIXES = ("DiffuseColor_",)


def _is_gui_only_entry(name: str) -> bool:
    return (name in _GUI_ONLY_NAMES
            or any(name.startswith(p) for p in _GUI_ONLY_PREFIXES))


def _snapshot_board_gui(fcstd_path: str) -> Dict[str, bytes]:
    """Read GuiDocument.xml + DiffuseColor_* out of an existing .FCStd."""
    preserved: Dict[str, bytes] = {}
    if not fcstd_path or not os.path.exists(fcstd_path):
        return preserved
    try:
        with zipfile.ZipFile(fcstd_path, "r") as zin:
            for info in zin.infolist():
                if _is_gui_only_entry(info.filename):
                    preserved[info.filename] = zin.read(info.filename)
    except zipfile.BadZipFile:
        pass
    return preserved


def _restore_board_gui(fcstd_path: str, preserved: Dict[str, bytes]) -> None:
    """Re-inject the preserved GUI-only blobs after a headless save,
    leaving every other (core-saved) zip entry -- crucially the
    PlacementList*/ScaleList* arrays -- exactly as ``save()`` wrote it."""
    if not preserved:
        return
    tmp_path = fcstd_path + ".gui_restore.tmp"
    try:
        with zipfile.ZipFile(fcstd_path, "r") as zin, \
             zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.filename in preserved:
                    continue  # replaced below
                zout.writestr(info, zin.read(info.filename))
            for name, blob in preserved.items():
                zout.writestr(name, blob)
        shutil.move(tmp_path, fcstd_path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _verify_board_placements(fcstd_path: str) -> None:
    """Post-save guard against the collapse-to-origin regression, done by
    inspecting the .FCStd zip DIRECTLY (NOT via FreeCAD.openDocument --
    the board doc with this same FileName is still open in memory and
    re-opening it would invalidate it and break the later cross-doc
    links). An empty App::PropertyPlacementList serialises to a 4-byte
    blob (just an int32 count of 0); a populated array is much larger.
    If EVERY PlacementList* entry is <= 4 bytes the SMT arrays collapsed
    to the identity placement -- the exact "all caps stacked at 0,0,1"
    bug -- so we raise."""
    if not os.path.exists(fcstd_path):
        return
    try:
        with zipfile.ZipFile(fcstd_path, "r") as zin:
            pl = [i for i in zin.infolist()
                  if i.filename.startswith("PlacementList")]
            if not pl:
                return  # no instanced arrays in this board
            non_empty = [i for i in pl if i.file_size > 4]
            biggest = max((i.file_size for i in pl), default=0)
            if not non_empty:
                raise RuntimeError(
                    "[oriole_loaded] FATAL: every PlacementList* zip entry "
                    f"is <= 4 bytes ({len(pl)} entries, biggest "
                    f"{biggest} B) -- the board's App::Link arrays "
                    "collapsed to the origin (all instances stacked). The "
                    "GUI-artefact restore must have overwritten the "
                    "core-saved placements.")
            print(f"[oriole_loaded] placement guard OK: "
                  f"{len(non_empty)}/{len(pl)} PlacementList* blobs are "
                  f"populated (biggest {biggest} B)")
    except zipfile.BadZipFile:
        raise RuntimeError(
            f"[oriole_loaded] FATAL: board .FCStd is not a valid zip "
            f"after save+restore: {fcstd_path}")



# Board hierarchy containers we MOUNT.
# * Front_Panel_IO is SKIPPED -- the Oriole enclosure brings its own
#   4-port OSFP cage + 4 SMT connectors (faceplate-mounted), so we
#   don't re-link the board's OSFP cage on top.
# * Prototypes is SKIPPED -- it's the hidden helper container for
#   the SMT App::Link prototypes (already resolved via the SMT_Top /
#   SMT_Bottom links; mounting it would just litter the tree).
# * DDR_RAM IS mounted -- the 2 RDIMM sockets + 2 RDIMM modules are
#   library-grade parametric parts (library/parts/DDR5_RDIMM_Socket.FCStd,
#   library/parts/DDR5_RDIMM_32GB_2Rx8.FCStd: Sketch -> Pad -> Dressup
#   bodies, AGENTS sec 17). They were missing from the loaded card --
#   adding the container instances them in.
BOARD_MOUNT_CONTAINERS = ("Bare_PCB", "Big_Chips", "SMT_Top",
                          "SMT_Bottom", "DDR_RAM")

EPS = 1e-6


# ----------------------------------------------------------------------
#  Small helpers
# ----------------------------------------------------------------------
def _doc_by_path(path: str):
    """Return the open document whose FileName matches ``path`` (abs)."""
    target = str(Path(path).resolve())
    for d in FreeCAD.listDocuments().values():
        if d.FileName and str(Path(d.FileName).resolve()) == target:
            return d
    return None


def _world_bbox(obj):
    """World-frame BoundBox of an object's resolved Shape.

    Part::Feature shapes are in LOCAL coords (placement separate) so we
    bake the global placement; App::Link / App::LinkGroup objects don't
    expose getGlobalPlacement headlessly but their resolved ``Shape`` is
    already in world coords, so use it directly.
    """
    sh = obj.Shape
    if hasattr(obj, "getGlobalPlacement"):
        c = sh.copy()
        c.Placement = obj.getGlobalPlacement()
        return c.BoundBox
    return sh.BoundBox


def _container_children(doc, name: str):
    """Direct geometry-bearing children of a named App::Part container."""
    cont = doc.getObject(name)
    if cont is None:
        return []
    kids = list(getattr(cont, "Group", []) or [])
    out = []
    for k in kids:
        sh = getattr(k, "Shape", None)
        if sh is not None and len(getattr(sh, "Solids", []) or []):
            out.append(k)
    return out


def _rects_overlap(r1, r2) -> bool:
    ax0, ay0, ax1, ay1 = r1
    bx0, by0, bx1, by1 = r2
    return not (ax1 < bx0 or ax0 > bx1 or ay1 < by0 or ay0 > by1)


def _pt_in_rects(x, y, rects) -> bool:
    for x0, y0, x1, y1 in rects:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


# ----------------------------------------------------------------------
#  Step 4: latest chips -> regenerate library packages from the builders
# ----------------------------------------------------------------------
def _refresh_library_chips() -> None:
    """Rebuild library/parts/{MI350,VSVJ1760}.FCStd from the LATEST
    build_mi350.py / build_vsvj1760.py so the board links current chips."""
    from library import build_packages
    for name in ("VSVJ1760", "MI350"):
        print(f"[oriole_loaded] regenerating library package {name} "
              f"(latest from its builder) ...")
        build_packages.build_package(name)
        # build_package closes its doc; nothing left open here.


def _refresh_ddr5_rdimm() -> None:
    """Rebuild projects/ddr5_rdimm/output/DDR5_RDIMM_32GB_2Rx8.FCStd so
    the cross-doc App::Link timestamp the board records matches the
    on-disk RDIMM file. Without this the loaded assembly emits a red
    'Time stamp changed on link DDR5_RDIMM_32GB_2Rx8' warning every
    time it opens (the model still resolves, but the GUI noise tells
    the user something is stale)."""
    import build_ddr5_rdimm
    print("[oriole_loaded] regenerating DDR5_RDIMM_32GB_2Rx8 "
          "(latest from build_ddr5_rdimm.py) ...")
    build_ddr5_rdimm.build()


# ----------------------------------------------------------------------
#  Step B: fresh board (latest chips), leaving its doc open for linking
# ----------------------------------------------------------------------
def _build_fresh_board(board_path: str):
    """Build a fresh GPU HyperCard board and return its open document."""
    import build_gpu_hypercard
    build_gpu_hypercard.build(
        output_path=board_path,
        pcb_path=PCB_SRC,         # user-requested swap (output/GPUHypercard import test.FCStd)
        use_library_pcb=False,    # honour pcb_path instead of library PCB
        include_components=True,
        write_preview=False,
        close_doc=False,        # keep board + library source docs OPEN
    )
    board_doc = _doc_by_path(board_path)
    if board_doc is None:
        raise RuntimeError(f"fresh board doc not found for {board_path}")
    return board_doc


# ----------------------------------------------------------------------
#  Alignment: fresh board bare-PCB bbox -> Oriole bare-PCB bbox
# ----------------------------------------------------------------------
def _board_pcb_bbox(board_doc) -> FreeCAD.BoundBox:
    """World bbox of the fresh board's bare PCB (PCB + gold fingers)."""
    bare = board_doc.getObject("Bare_PCB")
    if bare is None:
        raise RuntimeError("fresh board has no Bare_PCB container")
    bb = None
    for k in getattr(bare, "Group", []) or []:
        sh = getattr(k, "Shape", None)
        if sh is None or not len(getattr(sh, "Solids", []) or []):
            continue
        kb = _world_bbox(k)
        bb = kb if bb is None else bb.united(kb)
    if bb is None:
        raise RuntimeError("could not measure fresh board PCB bbox")
    return bb


def _compute_translation(oriole_pcb_bb, board_pcb_bb
                         ) -> FreeCAD.Vector:
    """Pure-translation T that maps the board frame onto the Oriole frame
    so the two (congruent) bare PCBs coincide. Asserts no rotation."""
    def ext(bb):
        return (bb.XLength, bb.YLength, bb.ZLength)
    eo, eb = ext(oriole_pcb_bb), ext(board_pcb_bb)
    for a, b, ax in zip(eo, eb, "XYZ"):
        if abs(a - b) > 0.5:
            raise RuntimeError(
                f"bare-PCB extents disagree on {ax}: Oriole={a:.2f} "
                f"board={b:.2f} -> the boards are not congruent / a "
                f"rotation is needed (this builder assumes pure translation)")
    T = oriole_pcb_bb.Center.sub(board_pcb_bb.Center)
    return FreeCAD.Vector(T.x, T.y, T.z)


# ----------------------------------------------------------------------
#  Step 5: keep-out rectangles from the enclosure cage + connectors
# ----------------------------------------------------------------------
def _enclosure_keepouts(oriole_doc, T: FreeCAD.Vector, *, pad: float
                        ) -> Tuple[List, List]:
    """Return (cage_rects_board, conn_rects_board) -- XY keep-out
    rectangles in the BOARD frame (Oriole-world minus T), padded."""
    cage_rects = []
    conn_rects = []
    for o in oriole_doc.Objects:
        sh = getattr(o, "Shape", None)
        if sh is None or not len(getattr(sh, "Solids", []) or []):
            continue
        lab = o.Label.lower()
        bb = _world_bbox(o)
        # World -> board frame is a subtraction of T.
        rect = (bb.XMin - T.x - pad, bb.YMin - T.y - pad,
                bb.XMax - T.x + pad, bb.YMax - T.y + pad)
        if "cage" in lab:
            cage_rects.append(rect)
        elif "smt connection" in lab:
            conn_rects.append(rect)
    return cage_rects, conn_rects


def _trim_smt(board_doc, *, cage_rects, conn_rects) -> Dict[str, int]:
    """Delete board SMT instances under the enclosure cage/connectors.

    Top-side arrays (``*_top``) are trimmed against cage UNION connectors;
    bottom-side arrays (``*_bottom``) only against the cage footprint
    (its EMI legs pass through the PCB). For each App::Link array we test
    the per-instance FOOTPRINT (the prototype's XY half-extent, expanded
    to a square so rotation can't sneak a corner through) against the
    keep-out rectangles, not just the centre point. PlacementList is
    assigned first, then ElementCount (AGENTS sec 8.7).
    """
    removed: Dict[str, int] = {}
    top_rects = cage_rects + conn_rects
    for cname, rects in (("SMT_Top", top_rects), ("SMT_Bottom", cage_rects)):
        cont = board_doc.getObject(cname)
        if cont is None or not rects:
            continue
        for link in list(getattr(cont, "Group", []) or []):
            if link.TypeId != "App::Link":
                continue
            pls = list(getattr(link, "PlacementList", []) or [])
            if not pls:
                continue
            half = _proto_half(link)
            kept = []
            for p in pls:
                foot = (p.Base.x - half, p.Base.y - half,
                        p.Base.x + half, p.Base.y + half)
                if any(_rects_overlap(foot, r) for r in rects):
                    continue   # drop: footprint intrudes the keep-out
                kept.append(p)
            n_removed = len(pls) - len(kept)
            if n_removed == 0:
                continue
            removed[link.Name] = removed.get(link.Name, 0) + n_removed
            # Assign PlacementList FIRST, then ElementCount (AGENTS sec 8.7).
            link.PlacementList = kept
            link.ElementCount = len(kept)
    board_doc.recompute()
    return removed


def _proto_half(link) -> float:
    """Square half-extent of an SMT array's prototype footprint (mm)."""
    proto = getattr(link, "LinkedObject", None)
    sh = getattr(proto, "Shape", None) if proto is not None else None
    if sh is None:
        return 1.0
    bb = sh.BoundBox
    return max(bb.XLength, bb.YLength) / 2.0


def _smt_instances(board_doc, container_name: str):
    """Yield (array_name, cx, cy, half) for every instance of every
    App::Link array in a board SMT container."""
    cont = board_doc.getObject(container_name)
    for link in (getattr(cont, "Group", []) or []) if cont else []:
        if link.TypeId != "App::Link":
            continue
        half = _proto_half(link)
        for p in getattr(link, "PlacementList", []) or []:
            yield (link.Name, p.Base.x, p.Base.y, half)


def _report_cage_interference(board_doc, *, cage_rects, conn_rects) -> int:
    """Precise instance-level check: does any board SMT instance footprint
    still intrude the enclosure cage / connector keep-out (board frame)?
    Returns the number of intrusions (0 == clean)."""
    n = 0
    for cname, rects in (("SMT_Top", cage_rects + conn_rects),
                         ("SMT_Bottom", cage_rects)):
        for name, cx, cy, half in _smt_instances(board_doc, cname):
            foot = (cx - half, cy - half, cx + half, cy + half)
            if any(_rects_overlap(foot, r) for r in rects):
                n += 1
                if n <= 10:
                    print(f"[oriole_loaded]   RESIDUAL intrusion: {name} "
                          f"@({cx:.1f},{cy:.1f})")
    print(f"[oriole_loaded] cage/connector vs board-SMT check: "
          f"{n} residual intrusion(s) (0 == clean)")
    return n


# ----------------------------------------------------------------------
#  Enclosure copy (static BReps -> local baked Part::Features)
# ----------------------------------------------------------------------
def _copy_leaf(final_doc, src_obj, name: str):
    feat = final_doc.addObject("Part::Feature", name)
    sh = src_obj.Shape.copy()
    sh.Placement = src_obj.getGlobalPlacement()   # bake world placement
    feat.Shape = sh
    feat.Label = src_obj.Label                    # preserve Label (render prep)
    return feat


# ----------------------------------------------------------------------
#  Board mount (cross-doc App::Link, translated by T)
# ----------------------------------------------------------------------
def _link_board_container(final_doc, board_container, T: FreeCAD.Vector,
                          link_name: str):
    """App::Link a board App::Part container into the final doc, shifted
    by T. LinkTransform=True so the link applies T ON TOP of every child's
    own (board-frame) placement."""
    lk = final_doc.addObject("App::Link", link_name)
    lk.LinkedObject = board_container
    lk.LinkTransform = True
    lk.Placement = FreeCAD.Placement(T, FreeCAD.Rotation())
    return lk


# ----------------------------------------------------------------------
#  Build
# ----------------------------------------------------------------------
def build(*, output_path: Optional[str] = None,
          write_preview: bool = True,
          refresh_chips: bool = True,
          close_doc: bool = True) -> str:
    if output_path is None:
        output_path = project_paths.model_path(
            MODEL, "OrioleGPUHyperCard_loaded.FCStd")
    output_path = str(Path(output_path).expanduser().resolve())

    # --- Step 4: latest chips into the library --------------------------
    if refresh_chips:
        _refresh_library_chips()
        # The board cross-doc-links DDR5_RDIMM_32GB_2Rx8.FCStd; rebuild
        # that too so the link timestamp the board records matches the
        # on-disk file (otherwise FreeCAD pops a red bar on every open
        # complaining "Time stamp changed on link DDR5_RDIMM_...").
        _refresh_ddr5_rdimm()

    # --- Step B: fresh full board (latest MI350 + VSVJ) -----------------
    board_path = project_paths.model_path(MODEL, "_GPU_HyperCard_board.FCStd")
    board_doc = _build_fresh_board(board_path)

    # --- Open the enclosure source -------------------------------------
    oriole_doc = FreeCAD.openDocument(ORIOLE_SRC)

    # Oriole bare-PCB bbox = the alignment target.
    pcb_lbl = "pcb_1.step"
    oriole_pcb = next((o for o in oriole_doc.Objects
                       if o.Label.lower() == pcb_lbl), None)
    if oriole_pcb is None:
        raise RuntimeError("could not find the Oriole bare PCB (PCB_1.step)")
    oriole_pcb_bb = _world_bbox(oriole_pcb)

    board_pcb_bb = _board_pcb_bbox(board_doc)
    T = _compute_translation(oriole_pcb_bb, board_pcb_bb)
    print(f"[oriole_loaded] alignment T = ({T.x:.3f}, {T.y:.3f}, {T.z:.3f})")

    # --- Step 5: keep-out + trim board SMT ------------------------------
    cage_rects, conn_rects = _enclosure_keepouts(oriole_doc, T, pad=2.0)
    removed = _trim_smt(board_doc, cage_rects=cage_rects,
                        conn_rects=conn_rects)
    n_removed = sum(removed.values())
    print(f"[oriole_loaded] trimmed {n_removed} board SMT instances under "
          f"the cage/connector keep-out: {removed}")
    # Persist the trim (and the freshly-built board) so the cross-doc
    # App::Links from the loaded card resolve the current placements.
    #
    # CRITICAL: a headless ``doc.save()`` (GuiUp == False) drops the
    # ``GuiDocument.xml`` (no ViewProviders in memory) -- WITHOUT which
    # the model opens all-hidden. We must re-inject it. BUT we must NOT
    # touch the core ``PlacementList*`` / ``ScaleList*`` zip entries:
    # unlike the ``refresh_pcb_only`` open-edit-save case, this board is
    # built FRESH in memory, so ``save()`` writes every App::Link's
    # ``PlacementList`` correctly from its live property. Re-injecting a
    # PRE-save snapshot of those blobs (as the generic
    # ``refresh_pcb_only._restore_gui_artifacts`` does) overwrites the
    # correctly-saved binary placement files with stale ones whose
    # name<->object mapping no longer matches the freshly-saved
    # Document.xml -- which COLLAPSES every SMT array to the identity
    # placement (all 166 caps stacked at the origin). Verified: post-save
    # PlacementList len=166; post-(PlacementList-)restore len=0.
    # => snapshot/restore ONLY the true GUI artefacts (GuiDocument.xml +
    #    DiffuseColor_*), never PlacementList/ScaleList.
    _board_gui_preserved = _snapshot_board_gui(board_doc.FileName)
    board_doc.save()
    _restore_board_gui(board_doc.FileName, _board_gui_preserved)
    print(f"[oriole_loaded] board save: re-injected "
          f"{len(_board_gui_preserved)} GUI artefact(s) "
          f"({sum(1 for n in _board_gui_preserved if n=='GuiDocument.xml')} "
          f"GuiDocument.xml, "
          f"{sum(1 for n in _board_gui_preserved if n.startswith('DiffuseColor'))} "
          f"DiffuseColor_*); PlacementList left untouched (core-saved)")
    # Post-save sanity: a representative SMT link must still carry its
    # full PlacementList. Catch a regression of the collapse bug here
    # rather than letting the user discover 166 stacked caps.
    _verify_board_placements(board_doc.FileName)

    # --- Step 7: final assembly doc ------------------------------------
    doc = FreeCAD.newDocument("OrioleGPUHyperCard_loaded")
    doc.saveAs(output_path)   # save BEFORE adding cross-doc links

    try:
        root = doc.addObject("Assembly::AssemblyObject",
                             "OrioleGPUHyperCard_loaded")
    except Exception:
        root = doc.addObject("App::Part", "OrioleGPUHyperCard_loaded")

    enclosure = doc.addObject("App::Part", "Enclosure")
    front_io = doc.addObject("App::Part", "Front_Panel_IO")
    loaded_board = doc.addObject("App::Part", "Loaded_Board")
    for c in (enclosure, front_io, loaded_board):
        root.addObject(c)

    # --- Step 8: copy the enclosure leaves (skip heatsinks + bare PCB) --
    materials_map: Dict[str, object] = {}
    screw_i = [0]
    skip_names = set()
    # Discard the whole Oriole bare-PCB subtree (replaced by the board).
    for cont_name in ("GPU_Hypercard_2_0",):
        cont = oriole_doc.getObject(cont_name)
        if cont is not None:
            for sub in cont.OutListRecursive:
                skip_names.add(sub.Name)
            skip_names.add(cont.Name)

    for o in oriole_doc.Objects:
        if o.TypeId != "Part::Feature":
            continue   # only copy geometry LEAVES (skip App::Part roots, origins)
        if o.Name in skip_names:
            continue
        sh = getattr(o, "Shape", None)
        if sh is None or not len(getattr(sh, "Solids", []) or []):
            continue
        lab = o.Label.lower()
        if lab in HEATSINK_LABELS:
            print(f"[oriole_loaded] removing heatsink: {o.Label!r}")
            continue
        # Classify by Label -> container + material.
        if lab == "oriole box":
            feat = _copy_leaf(doc, o, "TopCover")
            enclosure.addObject(feat)
            materials_map[feat.Name] = MATERIALS["anodized_aluminum"]
        elif lab == "oriole box bottom":
            feat = _copy_leaf(doc, o, "BottomCover")
            enclosure.addObject(feat)
            materials_map[feat.Name] = MATERIALS["anodized_aluminum"]
        elif lab.startswith("oriole gate"):
            feat = _copy_leaf(doc, o, "Faceplate")
            enclosure.addObject(feat)
            materials_map[feat.Name] = MATERIALS["nickel_steel"]
        elif "screw" in lab:
            screw_i[0] += 1
            feat = _copy_leaf(doc, o, f"Screw_{screw_i[0]}")
            enclosure.addObject(feat)
            materials_map[feat.Name] = MATERIALS["nickel_steel"]
        elif "cage" in lab:
            feat = _copy_leaf(doc, o, "OSFP_Cage")
            front_io.addObject(feat)
            materials_map[feat.Name] = MATERIALS["cage_nickel"]
        elif "smt connection" in lab:
            feat = _copy_leaf(doc, o, f"OSFP_SMT_Connector_{o.Name[-1]}")
            front_io.addObject(feat)
            materials_map[feat.Name] = MATERIALS["ic_epoxy_black"]
        else:
            print(f"[oriole_loaded] WARN: ungrouped enclosure leaf "
                  f"{o.Label!r} -> kept under Enclosure")
            feat = _copy_leaf(doc, o, o.Name)
            enclosure.addObject(feat)

    # --- Step 9: mount the board (cross-doc links @ T) ------------------
    for cname in BOARD_MOUNT_CONTAINERS:
        cont = board_doc.getObject(cname)
        if cont is None:
            print(f"[oriole_loaded] WARN: board container {cname} missing")
            continue
        lk = _link_board_container(doc, cont, T, f"Board_{cname}")
        loaded_board.addObject(lk)

    doc.recompute()
    doc.save()

    # --- Materials + default visibility --------------------------------
    try:
        apply_default_visibility(doc, output_path, materials=materials_map)
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"[oriole_loaded] visibility injection failed: {e}\n")

    # --- Targeted interference check (step 5) --------------------------
    # The generic interference_audit is not meaningful on this composed
    # assembly: the board is mounted as a few opaque cross-doc CONTAINER
    # links, so a bbox auditor would flag the enclosure "overlapping" the
    # board it legitimately encloses. Instead we do the PRECISE check the
    # user asked for: confirm no board SMT instance footprint intrudes the
    # enclosure cage / 4-connector keep-out (this must be 0 after trim).
    residual = _report_cage_interference(
        board_doc, cage_rects=cage_rects, conn_rects=conn_rects)
    if residual:
        FreeCAD.Console.PrintWarning(
            f"[oriole_loaded] {residual} board-SMT instance(s) still under "
            f"the cage/connector keep-out -- increase the keep-out pad.\n")

    if write_preview:
        try:
            from render_preview import render_preview
            png = os.path.splitext(output_path)[0] + ".png"
            render_preview(output_path, png, width=2000, height=1100,
                           view="isometric")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"[oriole_loaded] preview render failed: {e}\n")

    print(f"[oriole_loaded] wrote {output_path}")

    if close_doc:
        for d in list(FreeCAD.listDocuments().values()):
            try:
                FreeCAD.closeDocument(d.Name)
            except Exception:
                pass
    return output_path


if __name__ == "__main__":
    build()

