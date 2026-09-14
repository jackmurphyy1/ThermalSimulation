"""GPU HyperCard assembly builder.

Loads `docs/GPU HyperCard PCB.FCStd`, re-orients it so its top
surface lies on the world XY plane (Z = 0), then dresses it with:

  * The MI350 GPU package (large central die).
  * The VSVJ1760 (Versal Premium FPGA) on the left.
  * Procedurally placed SMT components (capacitors, QFN/QFP/LFPAK)
    in realistic clusters: a power-delivery decap ring around each
    big chip, a row of bulk caps near the PCIe-side power input,
    a row of LFPAK33 power MOSFETs feeding VRMs, scattered LQFPs
    and VQFNs along the upper edge for clock buffers and PMICs.

The result is saved as `output/GPU_HyperCard.FCStd`. Component
placement is reproducible -- pass ``seed=...`` to vary the layout.

Run via the CLI wrapper::

    ~/.venvs/freecad-parametric-3.11/bin/python run_gpu_hypercard.py
"""

from __future__ import annotations

import os
import random
import sys
import time
from typing import Dict, List, Optional, Tuple

import FreeCAD
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")
DEFAULT_PCB = os.path.join(DOCS, "GPU HyperCard PCB.FCStd")

import pcb_components as pc
from materials import MATERIALS


# ----------------------------------------------------------------------
#  PCB import + re-orient
# ----------------------------------------------------------------------
def _pick_pcb_source(src_doc):
    """Pick the PCB-like object from the source doc.

    A source `.FCStd` can be either a bare PCB STEP wrapper (one
    Part::Feature) or a FULL prior assembly (Bare_PCB / Big_Chips /
    SMT_* App::Links). In the assembly case the FIRST solid is the
    wrong choice -- pick by Label/Name match, then fall back to the
    biggest flat-board-shaped solid.
    """
    candidates = []
    for o in src_doc.Objects:
        shp = getattr(o, "Shape", None)
        if shp is None or not len(getattr(shp, "Solids", []) or []):
            continue
        # Resolve world-frame shape so the bbox is meaningful.
        try:
            c = shp.copy()
            c.Placement = o.getGlobalPlacement()
        except Exception:
            c = shp
        candidates.append((o, c))
    if not candidates:
        return None, None
    # Preferred: Label/Name explicitly says "Bare_PCB" / "PCB".
    for o, c in candidates:
        lab = (o.Label or "").lower()
        nm = (o.Name or "").lower()
        if "bare_pcb" in lab or lab == "pcb" or "pcb" == nm or nm.startswith("pcb"):
            return o, c
    # Fallback: the largest "flat board"-shaped solid (one axis must
    # be much thinner than the other two).
    def score(c):
        bb = c.BoundBox
        e = sorted([bb.XLength, bb.YLength, bb.ZLength])
        # flatness ratio: how much thinner is the thinnest axis
        return (e[1] * e[2]) / max(e[0], 1e-6)
    o, c = max(candidates, key=lambda oc: score(oc[1]))
    return o, c


def _reorient_pcb_to_z_thickness(shape):
    """Re-orient an imported PCB so Z = thickness/height (AGENTS §2.6).

    Picks the axis rotation by inspecting the source's thinnest axis,
    then ASSERTS Z=thickness afterward. Never blindly rotates -- the
    legacy "always -90deg about X" assumption silently breaks any PCB
    that was already exported Z-up (e.g. a re-saved prior assembly).
    """
    bb = shape.BoundBox
    ext = [("X", bb.XLength), ("Y", bb.YLength), ("Z", bb.ZLength)]
    thinnest = min(ext, key=lambda t: t[1])[0]
    if thinnest == "Z":
        # Already correct: thickness is on Z. Leave as-is.
        rot = None
    elif thinnest == "Y":
        # Legacy native: Y = thickness. Rotate -90deg about world X:
        #     (x, y, z) -> (x, z, -y), so Y_old -> Z_new.
        rot = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90.0)
    else:  # thinnest == "X"
        # Rotate +90deg about world Y: (x, y, z) -> (z, y, -x),
        # so X_old -> Z_new.
        rot = FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90.0)
    if rot is not None:
        shape = shape.transformed(FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0), rot).toMatrix())
    # MANDATORY post-condition (AGENTS §2.6): Z must be thinnest now.
    bb2 = shape.BoundBox
    ext2 = sorted([("X", bb2.XLength), ("Y", bb2.YLength),
                   ("Z", bb2.ZLength)], key=lambda t: t[1])
    if ext2[0][0] != "Z":
        raise RuntimeError(
            f"PCB axis check FAILED after re-orient: thinnest axis is "
            f"{ext2[0][0]} (extents X={bb2.XLength:.2f} Y={bb2.YLength:.2f} "
            f"Z={bb2.ZLength:.2f}). Expected Z = thickness. Source "
            f"orientation was {thinnest}=thinnest; fix the rotation in "
            f"_reorient_pcb_to_z_thickness.")
    print(f"[GPU_HyperCard] PCB axis check OK: Z is thickness "
          f"({bb2.ZLength:.2f} mm); plane = X({bb2.XLength:.1f}) x "
          f"Y({bb2.YLength:.1f})  [src thinnest was {thinnest}]")
    return shape


def _import_pcb(asm_doc, src_path: str):
    """Open the source PCB doc, copy its shape into the assembly doc,
    rotate it so the top surface lies at Z = 0 (XY plane). Returns
    (pcb_feature, board_top_z, board_bottom_z,
     (xmin, xmax, ymin, ymax), top_face).

    AGENTS §2.6: the source may arrive with thickness on Y (legacy raw
    STEP) OR already Z-up (a re-saved prior assembly). We DETECT the
    thinnest axis and assert Z=thickness afterward -- the old code
    blindly rotated -90deg about X and silently broke any source that
    was already correctly oriented (which made the chips end up
    perpendicular to the bottom cover in OrioleGPUHyperCard_loaded).
    """
    src = FreeCAD.openDocument(src_path)
    try:
        src_obj, src_world_shape = _pick_pcb_source(src)
        if src_obj is None:
            raise RuntimeError(f"No solid found in {src_path}")
        print(f"[GPU_HyperCard] PCB source pick: {src_obj.Label!r} "
              f"({src_obj.Name}, {src_obj.TypeId})")
        # Use the WORLD-resolved shape (already has the source doc's
        # placement baked in) so a Link's own rotation isn't lost.
        shape = src_world_shape.copy()
    finally:
        FreeCAD.closeDocument(src.Name)

    shape = _reorient_pcb_to_z_thickness(shape)

    # --- PCISIG PCIe edge: cut card-edge chamfer + add gold fingers ---
    # Use the pre-chamfer bbox to identify the PCIe edge geometry.
    bb_pre = shape.BoundBox
    pcie_y_edge = bb_pre.YMin           # most negative Y after re-orient
    pcie_top_z = bb_pre.ZMax            # top of board
    pcie_bot_z = bb_pre.ZMin            # bottom of board
    # X-extent of the chamfer cutter: cover both lobes (x1 + x16)
    pcie_x_min = -28.52 - 1.0
    pcie_x_max =  54.78 + 1.0
    try:
        shape = _chamfer_pcie_edge(
            shape,
            y_edge=pcie_y_edge,
            x_min=pcie_x_min, x_max=pcie_x_max,
            board_top_z=pcie_top_z,
            board_bottom_z=pcie_bot_z,
        )
        print(f"[GPU_HyperCard] PCISIG PCIe card-edge chamfered "
              f"({PCIE_CHAMFER_ANGLE} deg, {PCIE_CHAMFER_INLAND} mm inland)")
    except Exception as e:
        print(f"[GPU_HyperCard] WARNING: PCIe chamfer failed: {e}")

    pcb = asm_doc.addObject("Part::Feature", "PCB")
    pcb.Shape = shape
    asm_doc.recompute()
    bb = pcb.Shape.BoundBox
    board_top_z = bb.ZMax
    board_bottom_z = bb.ZMin
    work_xmin, work_xmax = bb.XMin, bb.XMax
    work_ymin, work_ymax = bb.YMin, bb.YMax

    # Add the gold fingers as a separate feature so they can carry
    # their own (gold) material and visibility.
    try:
        gold_shape = _build_pcie_fingers(
            y_edge=pcie_y_edge,
            board_top_z=pcie_top_z,
            board_bottom_z=pcie_bot_z,
        )
        gold = asm_doc.addObject("Part::Feature", "PCIe_GoldFingers")
        gold.Shape = gold_shape
        # Total contact count (164 + 22 = 186 fingers per pair of sides;
        # we render both top and bottom, so 372 total pads).
        n_total = len(gold_shape.Solids)
        print(f"[GPU_HyperCard] PCIe gold fingers: {n_total} pads "
              f"(x1 + x16, both sides, plated {PCIE_FINGER_PLATE_T} mm)")
    except Exception as e:
        print(f"[GPU_HyperCard] WARNING: PCIe gold fingers failed: {e}")

    # Extract the TOP face of the PCB (Z=ZMax, normal=+Z). This is the
    # actual board outline polygon -- used by _Placer for "is this
    # candidate inside the PCB?" tests, so components don't hang off
    # cutouts / notches / curved edges.
    top_face = None
    biggest_area = 0.0
    for f in shape.Faces:
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if n.z > 0.9 and abs(f.CenterOfMass.z - board_top_z) < 0.05:
            if f.Area > biggest_area:
                biggest_area = f.Area
                top_face = f
    if top_face is None:
        print("[GPU_HyperCard] WARNING: could not extract PCB top face; "
              "will fall back to bbox-only placement.")
    else:
        print(f"[GPU_HyperCard] PCB top face: area={top_face.Area:.0f} mm^2 "
              f"({len(top_face.OuterWire.Edges)} outline edges)")

    print(f"[GPU_HyperCard] PCB after re-orient: "
          f"X[{bb.XMin:.2f},{bb.XMax:.2f}] "
          f"Y[{bb.YMin:.2f},{bb.YMax:.2f}] "
          f"Z[{bb.ZMin:.2f},{bb.ZMax:.2f}]   top_z={board_top_z:.2f}")
    return (pcb, board_top_z, board_bottom_z,
            (work_xmin, work_xmax, work_ymin, work_ymax), top_face)


# ----------------------------------------------------------------------
#  PCIe gold-fingers + card-edge chamfer (PCISIG CEM 5.0 compliant)
# ----------------------------------------------------------------------
# PCISIG CEM 5.0 dimensions used here:
#   * Card-edge thickness:        1.57 mm nominal (our PCB is 1.50 mm).
#   * Finger width:               0.635 mm (CEM 5.0 Table 2-5 nominal,
#                                  range 0.55 - 0.70 mm)
#   * Finger pitch:               1.00 mm (Table 2-5)
#   * Finger near-end offset:     1.40 mm from card edge (Fig 2-4 dim A)
#                                  -- this is exactly where the
#                                  card-edge chamfer ends, so the
#                                  pad starts on the flat (non-bevelled)
#                                  surface.
#   * Finger length (pad length): 7.10 mm (Fig 2-4 dim B, signal contacts)
#                                  Total reach from edge = 1.40+7.10 = 8.50 mm
#   * Finger plating thickness:   ~30 um Au flash over Ni (we render 0.04 mm)
#   * Card-edge chamfer:          20 deg, 1.40 mm INLAND from card edge
#                                  on BOTH faces (per CEM 5.0 Fig 2-3).
#                                  At 20 deg the vertical depth is
#                                  1.40 * tan(20) = 0.51 mm -- well
#                                  inside half the 1.5 mm board.
#   * x16 finger groups:          82 fingers per side on the long lobe
#                                  (164 fingers per side incl. power/ground)
#   * x1 finger groups:           11 fingers per side on the short lobe
#
# Reference: PCI Express Card Electromechanical Specification 5.0 r1.0
# Sections 2.2 ("Add-in Card Connector Interface"), Table 2-5, Fig 2-3/2-4.

PCIE_CHAMFER_INLAND  = 1.40   # mm, distance the chamfer cuts inland from the card edge
PCIE_CHAMFER_ANGLE   = 20.0   # deg, measured from the card face (not the edge)
PCIE_FINGER_NEAR_OFF = 1.40   # mm, near end of pad from card edge (== chamfer inland)
PCIE_FINGER_LEN      = 7.10   # mm, pad length (signal-contact length per CEM 5.0)
PCIE_FINGER_W        = 0.635  # mm, contact width (CEM 5.0 Table 2-5 nominal)
PCIE_FINGER_PITCH    = 1.00   # mm, contact-to-contact pitch
PCIE_FINGER_PLATE_T  = 0.04   # mm, plating thickness (Au flash over Ni)


def _chamfer_pcie_edge(pcb_shape: Part.Shape, *,
                       y_edge: float, x_min: float, x_max: float,
                       board_top_z: float, board_bottom_z: float) -> Part.Shape:
    """Cut the PCISIG 20 deg, 1.40 mm-inland chamfers along both the
    top and bottom of the card edge at ``y_edge``. This is the
    "lead-in" chamfer that lets the card slide into the socket
    without scoring the contacts.

    The chamfer extends ``PCIE_CHAMFER_INLAND`` mm inland from the
    card edge along each face, and ``PCIE_CHAMFER_INLAND * tan(angle)``
    mm into the board thickness. For the spec 20 deg / 1.40 mm-inland
    this works out to a 0.51 mm vertical bite -- well within half the
    1.5 mm board thickness, so the two chamfers cannot overlap.
    """
    import math
    run = PCIE_CHAMFER_INLAND
    depth = run * math.tan(math.radians(PCIE_CHAMFER_ANGLE))
    # Cutter X-extent: a bit wider than the finger area span on each
    # end so the chamfer runs cleanly past the last finger corners.
    pad = 0.50
    cx_min = x_min - pad
    cx_max = x_max + pad

    # Each chamfer is a triangular wedge in the YZ plane, extruded in X.
    # For the TOP chamfer:
    #   v_corner = (y_edge, board_top_z)         <- top-front corner (apex)
    #   v_inland = (y_edge + run, board_top_z)   <- inland-along-top
    #   v_down   = (y_edge, board_top_z - depth) <- down the front face
    # When this is cut from the PCB, the chamfered face is the
    # hypotenuse: from v_inland down to v_down. That is exactly the
    # PCISIG lead-in bevel.
    #
    # The BOTTOM chamfer mirrors this in Z (sign=-1).
    def _make_chamfer_cutter(z_face, sign):
        """sign=+1 -> chamfer on TOP face (cuts downward from z_face);
        sign=-1 -> chamfer on BOTTOM face (cuts upward from z_face)."""
        v_corner = FreeCAD.Vector(cx_min, y_edge,       z_face)
        v_inland = FreeCAD.Vector(cx_min, y_edge + run, z_face)
        v_down   = FreeCAD.Vector(cx_min, y_edge,       z_face - sign * depth)
        w = Part.makePolygon([v_corner, v_inland, v_down, v_corner])
        f = Part.Face(w)
        return f.extrude(FreeCAD.Vector(cx_max - cx_min, 0, 0))

    top_cutter = _make_chamfer_cutter(board_top_z,    +1)
    bot_cutter = _make_chamfer_cutter(board_bottom_z, -1)

    out = pcb_shape.cut(top_cutter).cut(bot_cutter)
    return out


def _build_pcie_fingers(*, y_edge: float, board_top_z: float,
                        board_bottom_z: float) -> Part.Shape:
    """Build the gold finger pads for a CEM 5.0 x16 PCIe edge connector.

    The card edge has TWO contact lobes (from the probed PCB outline):
      * x1  segment:  X in [-28.52, -18.32]   (10.20 mm long)
      * x16 segment:  X in [-15.42,  54.78]   (70.20 mm long)
    separated by the PCIe spec 2.50 mm wide key notch.

    Per PCI CEM 5.0 Table 2-2 / Figure 2-3, with 1.00 mm pitch and
    0.635 mm finger width:
      * x1 lobe carries B1..B11 / A1..A11  (11 fingers per side)
      * x16 lobe carries B12..B82 / A12..A82 (71 fingers per side)
    The lobes are slightly narrower than the spec maximum on this
    particular PCB, so the helper auto-clamps the finger count to
    whatever physically fits at 1.00 mm pitch with a 0.20 mm margin
    on each end.

    Each finger is a thin (PCIE_FINGER_PLATE_T mm) gold-plated pad
    sitting ON the FLAT (non-chamfered) PCB face on BOTH the top
    (B side) and bottom (A side). Per CEM 5.0 Figure 2-4 dim A, the
    near end of the pad sits exactly at the chamfer fold
    (y = y_edge + PCIE_FINGER_NEAR_OFF, == y_edge + 1.40 mm) so the
    pad does NOT overhang the lead-in bevel. The pad then extends
    PCIE_FINGER_LEN = 7.10 mm further inward (CEM 5.0 dim B), so the
    far end is at y_edge + 8.50 mm.
    """
    import math
    # Spec contact counts per CEM 5.0; we clamp these to the
    # geometry-allowed maximum below.
    lobes = [
        # (x_start, x_end, spec_n_per_side, label)
        (-28.52, -18.32, 11, "x1"),
        (-15.42,  54.78, 71, "x16"),
    ]
    pads_top: List[Part.Shape] = []
    pads_bot: List[Part.Shape] = []
    t = PCIE_FINGER_PLATE_T
    L = PCIE_FINGER_LEN
    w = PCIE_FINGER_W
    end_margin = 0.20  # mm minimum clearance from each lobe end
    # Pads START at the chamfer fold (y = y_edge + chamfer inland) so
    # they sit on the flat top surface, not the bevelled lead-in.
    y_pad_start = y_edge + PCIE_FINGER_NEAR_OFF

    for (x0, x1, spec_n, label) in lobes:
        span = x1 - x0
        # Max fingers that fit at 1.00 mm pitch with end_margin on each
        # side and the first/last finger's half-width clear of the end:
        #   span >= 2*end_margin + w + (n-1)*pitch
        # =>  n  <= 1 + (span - 2*end_margin - w) / pitch
        max_fit = int(math.floor(
            1 + (span - 2 * end_margin - w) / PCIE_FINGER_PITCH
        ))
        n = min(spec_n, max(0, max_fit))
        if n < spec_n:
            print(f"[GPU_HyperCard]   PCIe {label} lobe: clamped fingers/side "
                  f"to {n} (spec {spec_n}) -- lobe is {span:.2f} mm wide")
        used = (n - 1) * PCIE_FINGER_PITCH + w
        margin = (span - used) / 2.0
        x_first_center = x0 + margin + w / 2.0
        for i in range(n):
            cx = x_first_center + i * PCIE_FINGER_PITCH
            # Top pad: thin slab on flat top face, just past the chamfer fold
            pads_top.append(Part.makeBox(
                w, L, t,
                FreeCAD.Vector(cx - w / 2.0, y_pad_start, board_top_z),
            ))
            # Bottom pad: same geometry under the flat bottom face
            pads_bot.append(Part.makeBox(
                w, L, t,
                FreeCAD.Vector(cx - w / 2.0, y_pad_start, board_bottom_z - t),
            ))

    return Part.makeCompound(pads_top + pads_bot)



# ----------------------------------------------------------------------
#  Place an existing package .FCStd onto the board
# ----------------------------------------------------------------------
def _place_package(asm_doc, pkg_path: str, group_name: str,
                   *, x: float, y: float, z_base: float,
                   rotation_deg: float = 0.0) -> object:
    """Open a package FCStd, link every top-level solid into the
    assembly under one App::LinkGroup placed at (x, y, z_base) with
    optional rotation about Z."""
    src = FreeCAD.openDocument(pkg_path)
    try:
        grp = asm_doc.addObject("App::LinkGroup", group_name)
        grp.LinkMode = "Auto Delete"
        plc = FreeCAD.Placement()
        plc.Base = FreeCAD.Vector(x, y, z_base)
        if abs(rotation_deg) > 1e-9:
            plc.Rotation = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1),
                                            rotation_deg)
        grp.Placement = plc
        children = []
        for o in src.Objects:
            if o.InList:
                continue
            tid = o.TypeId
            if tid not in ("Part::Feature", "Part::Cut", "Part::Compound",
                           "Part::Fuse", "PartDesign::Body", "App::Link"):
                continue
            shp = getattr(o, "Shape", None)
            if shp is None or len(getattr(shp, "Solids", [])) == 0:
                continue
            if getattr(o, "Visibility", True) is False:
                continue
            link = asm_doc.addObject(
                "App::Link", f"{group_name}__{o.Name}",
            )
            link.LinkedObject = o
            children.append(link)
        grp.ElementList = children
        # Leave src doc open so the links resolve when the assembly
        # opens later (cross-doc links need the source doc loaded).
    finally:
        pass  # NOTE: do NOT close src; assembly links need it.
    return grp


# ----------------------------------------------------------------------
#  Procedural placement engine
# ----------------------------------------------------------------------
class _Placer:
    """Helper that places SMT components without overlapping the
    forbidden zones (big packages, board edges, PCIe area).

    Each placement is tagged with a ``side`` (``"top"`` or
    ``"bottom"``); forbidden rectangles + overlap tests are tracked
    per-side, so back-side components can sit directly under top-side
    parts (which is exactly what real boards do).

    When ``top_face`` is supplied (a ``Part.Face`` of the PCB top
    surface), :meth:`try_place` additionally tests that all four
    corners + the center of the candidate footprint lie inside the
    polygon. This catches placements that fall into board cutouts,
    notches, or curved edges that the bbox-only test would miss.
    """

    def __init__(self, work_bbox, board_top_z, board_bottom_z=None, *,
                 edge_margin=4.0, pcie_margin=12.0,
                 top_face=None):
        xmin, xmax, ymin, ymax = work_bbox
        self.x0 = xmin + edge_margin
        self.x1 = xmax - edge_margin
        # The PCIe edge (most-negative Y after re-orient) gets a fat keep-
        # out so the assembly looks plausible.
        self.y0 = ymin + pcie_margin
        self.y1 = ymax - edge_margin
        self.z_top = board_top_z
        self.z_bot = board_bottom_z if board_bottom_z is not None else (board_top_z - 1.5)
        self.top_face = top_face
        # Per-side forbidden rectangles and placements.
        self.forbidden: Dict[str, List[Tuple[float, float, float, float]]] = {
            "top": [], "bottom": [],
        }
        # (name, cx, cy, rot, side)
        self.placements: List[Tuple[str, float, float, float, str]] = []

    # ------------------------------------------------------------------
    #  Reserves (forbid future placements in this rectangle)
    # ------------------------------------------------------------------
    def reserve(self, xmin: float, ymin: float, xmax: float, ymax: float,
                pad: float = 1.0, side: str = "both") -> None:
        """Mark a rectangle as forbidden for future placements on the
        given side (``"top"``, ``"bottom"``, or ``"both"``)."""
        rect = (xmin - pad, ymin - pad, xmax + pad, ymax + pad)
        if side in ("top", "both"):
            self.forbidden["top"].append(rect)
        if side in ("bottom", "both"):
            self.forbidden["bottom"].append(rect)

    def _overlaps(self, side, xmin, ymin, xmax, ymax) -> bool:
        for fx0, fy0, fx1, fy1 in self.forbidden[side]:
            if not (xmax < fx0 or xmin > fx1
                    or ymax < fy0 or ymin > fy1):
                return True
        return False

    def _inside_pcb(self, xmin, ymin, xmax, ymax) -> bool:
        """Return True if every corner + center lies inside the PCB
        top-face polygon. Cheap bbox check first, then point-in-face."""
        if self.top_face is None:
            return True
        face = self.top_face
        zf = face.CenterOfMass.z
        pts = [
            (xmin, ymin), (xmax, ymin),
            (xmin, ymax), (xmax, ymax),
            ((xmin + xmax) / 2, (ymin + ymax) / 2),
            # Mid-edges, to reject parts hanging over narrow notches.
            ((xmin + xmax) / 2, ymin),
            ((xmin + xmax) / 2, ymax),
            (xmin, (ymin + ymax) / 2),
            (xmax, (ymin + ymax) / 2),
        ]
        for (px, py) in pts:
            v = FreeCAD.Vector(px, py, zf)
            try:
                if not face.isInside(v, 1e-3, True):
                    return False
            except Exception:
                # Older OCCT API: fall through and trust bbox only.
                return True
        return True

    def try_place(self, name: str, cx: float, cy: float,
                  rot: float = 0.0, *, side: str = "top") -> bool:
        """Place one component at (cx, cy) with rotation. Returns True
        if it fit (no overlap, inside PCB outline) and was added."""
        if not (self.x0 <= cx <= self.x1 and self.y0 <= cy <= self.y1):
            return False
        lx, ly = pc.COMPONENTS[name].bbox_xy
        if rot in (90, 270, -90):
            lx, ly = ly, lx
        clearance = 0.6
        xmin = cx - lx / 2 - clearance / 2
        xmax = cx + lx / 2 + clearance / 2
        ymin = cy - ly / 2 - clearance / 2
        ymax = cy + ly / 2 + clearance / 2
        if not (self.x0 <= xmin and xmax <= self.x1
                and self.y0 <= ymin and ymax <= self.y1):
            return False
        if not self._inside_pcb(xmin, ymin, xmax, ymax):
            return False
        if self._overlaps(side, xmin, ymin, xmax, ymax):
            return False
        self.forbidden[side].append((xmin, ymin, xmax, ymax))
        self.placements.append((name, cx, cy, rot, side))
        return True

    def place_row(self, name: str, cx: float, cy: float, n: int,
                  *, pitch: float, axis: str = "x",
                  rot: float = 0.0, side: str = "top") -> int:
        """Place a row of N identical components centered on (cx, cy).
        Returns the count actually placed (some may collide and skip)."""
        placed = 0
        start = -((n - 1) / 2.0) * pitch
        for i in range(n):
            off = start + i * pitch
            if axis == "x":
                ok = self.try_place(name, cx + off, cy, rot, side=side)
            else:
                ok = self.try_place(name, cx, cy + off, rot, side=side)
            if ok:
                placed += 1
        return placed

    def place_ring(self, name: str, cx: float, cy: float,
                   half_w: float, half_h: float, *,
                   pitch: float, offset: float = 1.0,
                   rot_short=90.0, rot_long=0.0,
                   side: str = "top") -> int:
        """Place a ring of components surrounding a rectangular region
        centered on (cx, cy) with half-extents (half_w, half_h).
        Components on the top/bottom edges use ``rot_long``; left/right
        edges use ``rot_short``.
        """
        placed = 0
        # Top edge (y = cy + half_h + offset)
        n_top = max(1, int((2 * half_w) // pitch))
        for i in range(n_top):
            x = cx - half_w + (i + 0.5) * (2 * half_w / n_top)
            if self.try_place(name, x, cy + half_h + offset, rot_long, side=side):
                placed += 1
            if self.try_place(name, x, cy - half_h - offset, rot_long, side=side):
                placed += 1
        n_side = max(1, int((2 * half_h) // pitch))
        for i in range(n_side):
            y = cy - half_h + (i + 0.5) * (2 * half_h / n_side)
            if self.try_place(name, cx - half_w - offset, y, rot_short, side=side):
                placed += 1
            if self.try_place(name, cx + half_w + offset, y, rot_short, side=side):
                placed += 1
        return placed

    def sprinkle(self, name: str, n_target: int, *,
                 region: Optional[Tuple[float, float, float, float]] = None,
                 rng: Optional[random.Random] = None,
                 side: str = "top",
                 max_attempts_per_part: int = 40) -> int:
        """Try to randomly place N components in the given region (or
        the full work area). Returns count actually placed."""
        rng = rng or random.Random()
        if region is None:
            rx0, rx1, ry0, ry1 = self.x0, self.x1, self.y0, self.y1
        else:
            rx0, ry0, rx1, ry1 = region
        placed = 0
        for _ in range(n_target):
            for _attempt in range(max_attempts_per_part):
                x = rng.uniform(rx0, rx1)
                y = rng.uniform(ry0, ry1)
                rot = rng.choice([0.0, 90.0])
                if self.try_place(name, x, y, rot, side=side):
                    placed += 1
                    break
        return placed


# ----------------------------------------------------------------------
#  Materialise placed components into App::Link instance arrays
# ----------------------------------------------------------------------
def _library_prototype_shape(name: str):
    """Return a fused world-frame ``Part.Shape`` built from the library
    part ``library/parts/<name>.FCStd`` (if it exists), so the GPU
    HyperCard's SMT prototypes get the SAME body authoring as the
    DDR5 RDIMM's (Sketch -> Pad -> Dressup; AGENTS section 17).

    A library part may carry multiple top-level ``PartDesign::Body``
    roots (an MLCC = ceramic body + 2 metallised end caps); we bake
    every body's local Placement into its Shape and ``makeCompound``
    them so the proto has one combined shape ready to drop into the
    existing App::Link + PlacementList pipeline. Returns ``None`` if
    no library file exists for ``name`` (falls back to pcb_components).
    Both contracts coincide: shape centered on (X=0, Y=0), bottom at
    Z=0, long axis on +X.
    """
    try:
        from library import loader as lib_loader
    except Exception:
        return None
    if not lib_loader.has_part(name):
        return None
    try:
        bodies = lib_loader.part_top_level_bodies(name)
    except Exception:
        return None
    if not bodies:
        return None
    pieces = []
    for b in bodies:
        try:
            shp = b.Shape.copy()
            shp.transformShape(b.Placement.toMatrix())
            pieces.append(shp)
        except Exception:
            continue
    if not pieces:
        return None
    return Part.makeCompound(pieces) if len(pieces) > 1 else pieces[0]


def _materialise(asm_doc, placer: _Placer) -> Tuple[Dict[str, object],
                                                    Dict[str, object],
                                                    Dict[str, str]]:
    """Build one **hidden prototype** ``Part::Feature`` per footprint
    (``Proto_<NAME>``) and one **App::Link instance array** per
    (footprint, side) (``<NAME>_top`` / ``<NAME>_bottom``). The link
    array stores placements in a ``PlacementList``; the underlying BRep
    lives ONCE in the document.

    Why not bake one giant ``Part::Compound`` per material family
    (the old approach)?
      * Geometry was duplicated N times in the BRep stream (huge
        .FCStd, slow STEP export, no instancing).
      * Hundreds of disjoint solids hid inside a single feature -- you
        couldn't pick a single capacitor in the GUI.

    The App::Link approach mirrors what ``ball_array.build_ball_field``
    does for BGA balls (AGENTS.md section 8.7): ``ShowElement=False``,
    ``ElementCount=N``, ``PlacementList=[Placement, ...]``. One BRep
    per footprint + a compact placement table. Each link reports as a
    single selectable object in the tree (one per footprint per side),
    grouped logically.

    Returns (links_by_name, protos_by_name, material_family_by_link_name).
    """
    by_key: Dict[Tuple[str, str], List[FreeCAD.Placement]] = {}
    for name, cx, cy, rot, side in placer.placements:
        # Compose the per-instance placement. Bottom-side parts are
        # rotated 180 deg around the X axis so the body hangs BELOW
        # z_base (the PCB bottom face). This is geometrically
        # equivalent to the old `flip=True` mirror for the kinds of
        # shapes we're building (flat, near-symmetric SMT bodies),
        # while keeping a SINGLE prototype per footprint.
        r = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rot)
        if side == "bottom":
            r = r.multiply(FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180.0))
        z_anchor = placer.z_top if side == "top" else placer.z_bot
        plc = FreeCAD.Placement(FreeCAD.Vector(cx, cy, z_anchor), r)
        by_key.setdefault((name, side), []).append(plc)

    # 1) One hidden prototype per UNIQUE footprint name (used by either side).
    #    Prefer the LIBRARY-grade part (library/parts/<n>.FCStd, authored
    #    Sketch -> Pad -> Dressup per AGENTS section 17) when available --
    #    same EIA cap/resistor body as the DDR5 RDIMM uses, so a "0402"
    #    looks identical on both boards. Falls back to the legacy
    #    pcb_components factory for footprints without a library file
    #    (QFNs, SOTs, inductors, etc.).
    used_names = sorted({n for (n, _s) in by_key.keys()})
    protos: Dict[str, object] = {}
    lib_body_key: Dict[str, str] = {}   # footprint -> library part's Body material KEY
    n_lib = 0
    for n in used_names:
        proto_name = f"Proto_{n}"
        proto = asm_doc.addObject("Part::Feature", proto_name)
        lib_shape = _library_prototype_shape(n)
        if lib_shape is not None:
            proto.Shape = lib_shape
            n_lib += 1
            # PULL the part's authored appearance from the library (single
            # source of truth) instead of the legacy pcb_components family, so
            # a footprint looks identical on the board and as a standalone part.
            try:
                from library import loader as _ll
                lib_body_key[n] = _ll.material_map_for(n).get("Body")
            except Exception:
                pass
        else:
            proto.Shape = pc.COMPONENTS[n].factory()
        proto.Visibility = False    # prototypes are template geometry, hidden
        protos[proto_name] = proto
    if n_lib:
        # Library docs were left open by part_top_level_bodies (cross-doc
        # caching). We baked the Shape into proto, so we can close them
        # to keep the build's open-doc footprint clean.
        try:
            from library import loader as _lib_loader
            _lib_loader.close_all_library_docs()
        except Exception:
            pass
        print(f"[GPU_HyperCard] used library/parts/ for {n_lib}/{len(used_names)} "
              f"SMT footprints (the rest fall back to pcb_components)")

    # 2) One App::Link instance array per (footprint, side).
    links: Dict[str, object] = {}
    mat_family: Dict[str, str] = {}
    for (n, side), placements in by_key.items():
        link_name = f"{n}_{side}"
        link = asm_doc.addObject("App::Link", link_name)
        link.LinkedObject = protos[f"Proto_{n}"]
        link.ShowElement = False                    # render as one solid (per side)
        link.ElementCount = len(placements)         # set count BEFORE PlacementList
        link.PlacementList = placements
        links[link_name] = link
        # Library-sourced footprints carry their own material key (pulled from
        # the part's RenderMat); others fall back to the pcb_components family.
        mat_family[link_name] = lib_body_key.get(n) or pc.COMPONENTS[n].material

    return links, protos, mat_family


# ----------------------------------------------------------------------
#  Build the proper FreeCAD Assembly hierarchy
# ----------------------------------------------------------------------
def _new_part_container(asm_doc, name: str) -> object:
    """Create an ``App::Part`` group named ``name``. We use App::Part
    (not a bare App::DocumentObjectGroup) because:
      * the Assembly workbench treats App::Part as a GeoFeatureGroup,
      * children's placements remain WORLD-coordinate when the part's
        placement is identity (which is what we keep here),
      * the user can grab the part in the tree and translate the whole
        group at once if they want to re-locate a sub-assembly.
    """
    return asm_doc.addObject("App::Part", name)


def _add_to_container(container, child) -> None:
    """Add ``child`` to an App::Part / Assembly / LinkGroup, regardless
    of which API the container exposes (addObject vs Group list)."""
    if hasattr(container, "addObject") and container.TypeId != "App::DocumentObjectGroup":
        try:
            container.addObject(child)
            return
        except Exception:
            pass
    grp = list(getattr(container, "Group", []) or [])
    if child not in grp:
        grp.append(child)
        container.Group = grp


def _build_hierarchy(asm_doc, *, pcb_obj, gold_obj, package_groups,
                     smt_links, protos, osfp=None, ddr=None) -> object:
    """Wrap every top-level object in a proper Assembly tree::

        GPU_HyperCard_Assembly  (Assembly::AssemblyObject if available,
                                 else App::Part)
        +-- Bare_PCB                  (App::Part)
        |   +-- PCB
        |   +-- PCIe_GoldFingers
        +-- Big_Chips                 (App::Part)
        |   +-- MI350_pkg             (App::LinkGroup)
        |   +-- VSVJ1760_pkg          (App::LinkGroup)
        +-- SMT_Top                   (App::Part)
        |   +-- C0402_top             (App::Link, EC=N)
        |   +-- C0201_top             (App::Link, EC=N)
        |   +-- ...
        +-- SMT_Bottom                (App::Part)
        |   +-- ...
        +-- Front_Panel_IO            (App::Part, optional)
        |   +-- OSFP_Lane_A           (App::Part)
        |   |   +-- OSFP_SMT_Connector_A
        |   |   +-- OSFP_Cage_A
        |   |   +-- OSFP_Transceiver_A
        |   +-- OSFP_Lane_B           (App::Part)
        |   |   +-- ...
        +-- Prototypes                (App::Part, hidden helper)
            +-- Proto_C0402           (Part::Feature, Visibility=False)
            +-- ...
            +-- Proto_OSFP_Cage       (Part::Feature, Visibility=False)
            +-- ...

    This is the structure the Assembly workbench expects: real
    hierarchical grouping, not a flat list. Selecting "Big_Chips" in
    the tree highlights both packages; selecting "SMT_Top" hides all
    top-side discretes in one click.

    Returns the top-level assembly container.
    """
    # Prefer a real Assembly::AssemblyObject so the user can add joints
    # later in the GUI Assembly workbench. Fall back to App::Part if
    # that TypeId isn't registered (older FreeCAD without Assembly).
    try:
        asm = asm_doc.addObject("Assembly::AssemblyObject",
                                "GPU_HyperCard_Assembly")
        print("[GPU_HyperCard] hierarchy: Assembly::AssemblyObject root")
    except Exception as e:
        print(f"[GPU_HyperCard] Assembly workbench unavailable ({e}); "
              f"falling back to App::Part root")
        asm = _new_part_container(asm_doc, "GPU_HyperCard_Assembly")

    bare_pcb   = _new_part_container(asm_doc, "Bare_PCB")
    big_chips  = _new_part_container(asm_doc, "Big_Chips")
    smt_top    = _new_part_container(asm_doc, "SMT_Top")
    smt_bottom = _new_part_container(asm_doc, "SMT_Bottom")
    proto_grp  = _new_part_container(asm_doc, "Prototypes")

    containers = [bare_pcb, big_chips, smt_top, smt_bottom]
    front_panel = None
    if osfp is not None:
        front_panel = _new_part_container(asm_doc, "Front_Panel_IO")
        containers.append(front_panel)
    ddr_grp = None
    if ddr is not None:
        ddr_grp = _new_part_container(asm_doc, "DDR_RAM")
        containers.append(ddr_grp)
    containers.append(proto_grp)

    # Nest containers under the assembly
    for c in containers:
        _add_to_container(asm, c)

    # Populate Bare_PCB
    if pcb_obj is not None:
        _add_to_container(bare_pcb, pcb_obj)
    if gold_obj is not None:
        _add_to_container(bare_pcb, gold_obj)

    # Populate Big_Chips with the per-package LinkGroups
    for grp in package_groups:
        _add_to_container(big_chips, grp)

    # Populate SMT_Top / SMT_Bottom
    for name, link in smt_links.items():
        if name.endswith("_top"):
            _add_to_container(smt_top, link)
        elif name.endswith("_bottom"):
            _add_to_container(smt_bottom, link)

    # Populate Front_Panel_IO with per-lane App::Part sub-containers.
    # Each lane groups its 3 parts (SMT connector + cage + transceiver)
    # so the user can grab "OSFP_Lane_A" and re-locate the whole stack.
    if front_panel is not None:
        for lane_id, lane_links in osfp.get("lanes", {}).items():
            lane_part = _new_part_container(asm_doc, f"OSFP_Lane_{lane_id}")
            _add_to_container(front_panel, lane_part)
            for ln in lane_links:
                _add_to_container(lane_part, ln)

    # Populate Prototypes (hidden helpers)
    for _name, proto in protos.items():
        _add_to_container(proto_grp, proto)
    if osfp is not None:
        for _name, proto in osfp.get("protos", {}).items():
            _add_to_container(proto_grp, proto)
    if ddr is not None:
        _add_to_container(proto_grp, ddr["proto"])
        for sock in ddr["sockets"]:
            _add_to_container(ddr_grp, sock)
        # The plugged-in RDIMM modules live in the same DDR_RAM
        # container next to their sockets. The RDIMM target is a
        # cross-doc reference (no local prototype), so nothing extra
        # goes under Prototypes for them.
        for rdimm in ddr.get("rdimms", []):
            _add_to_container(ddr_grp, rdimm)

    return asm


# ----------------------------------------------------------------------
#  Top-level build
# ----------------------------------------------------------------------
def _ensure_dependency(filename: str, builder_module: str) -> str:
    """Path to output/<filename>, rebuilding via the given builder if missing."""
    target = os.path.join(HERE, "output", filename)
    if os.path.exists(target):
        return target
    import importlib
    mod = importlib.import_module(builder_module)
    try:
        mod.build(output_path=target, close_doc=True)
    except TypeError:
        mod.build(output_path=target)
    return target


def _ensure_library_package(name: str) -> str:
    """Path to library/parts/<name>.FCStd, (re)building it via
    ``library/build_packages.py`` if missing.

    The FPGA (VSVJ1760) and GPU (MI350) are mounted from the LIBRARY
    copy -- not output/ -- so the board links the canonical, reusable
    part (AGENTS.md section 17). The board assembly is then identical
    in mechanism to how it links a capacitor: cross-document App::Link
    into ``library/parts/``.
    """
    from library import loader as _lib_loader
    if _lib_loader.has_part(name):
        return _lib_loader.part_path(name)
    from library import build_packages as _bp
    _bp.build_package(name)
    return _lib_loader.part_path(name)


def _mount_library_package(asm_doc, name: str, instance_name: str, *,
                           x: float, y: float, z_base: float,
                           rotation_deg: float = 0.0) -> object:
    """Mount a multi-root library package (FPGA / GPU) into the
    assembly as an App::LinkGroup placed at (x, y, z_base). Wraps
    ``library.loader.link_package_into`` with a world Placement."""
    from library import loader as _lib_loader
    _ensure_library_package(name)
    plc = FreeCAD.Placement()
    plc.Base = FreeCAD.Vector(x, y, z_base)
    if abs(rotation_deg) > 1e-9:
        plc.Rotation = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rotation_deg)
    return _lib_loader.link_package_into(
        asm_doc, name, instance_name=instance_name, placement=plc)


def _mount_library_pcb(asm_doc):
    """Mount the GPU HyperCard PCB as a LIBRARY part link (AGENTS.md
    sec 17). The PCB + PCIe gold fingers are ONE sketch-authored
    library part (``library/parts/GPU_HyperCard_PCB.FCStd``) -- the
    board links it the same way it links a packaged die.

    Returns (pcb_linkgroup, board_top_z, board_bottom_z,
             (xmin, xmax, ymin, ymax), top_face).

    The placement queries (bbox / top face) are resolved from the
    library source document's ``PCB`` body shape (top stays at Z=0).
    """
    from library import loader as _lib_loader
    name = "GPU_HyperCard_PCB"
    if not _lib_loader.has_part(name):
        import importlib
        bp = importlib.import_module("library.build_gpu_hypercard_pcb")
        bp.build()
    # Mount as a LinkGroup (one App::Link per top-level body: the PCB
    # body + the 4 gold-finger bodies).
    grp = _lib_loader.link_package_into(
        asm_doc, name, instance_name="GPU_HyperCard_PCB")
    asm_doc.recompute()

    # Resolve the PCB body shape from the open library source doc so we
    # can compute the board top-Z / bbox / top face for component
    # placement. The loader leaves the source doc open.
    src_doc = _lib_loader.open_library_part(name)
    pcb_body = src_doc.getObject("PCB")
    pcb_shape = pcb_body.Shape
    bb = pcb_shape.BoundBox
    board_top_z = bb.ZMax            # PCB top stays at Z=0 by design
    board_bottom_z = bb.ZMin         # -pcb_thickness
    work_bbox = (bb.XMin, bb.XMax, bb.YMin, bb.YMax)

    # Extract the top face (normal +Z at Z=board_top_z) for the placer's
    # "is this candidate inside the PCB outline?" test.
    top_face = None
    biggest = 0.0
    for f in pcb_shape.Faces:
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if n.z > 0.9 and abs(f.CenterOfMass.z - board_top_z) < 0.05:
            if f.Area > biggest:
                biggest = f.Area
                top_face = f
    if top_face is not None:
        print(f"[GPU_HyperCard] PCB (library link) top face: "
              f"area={top_face.Area:.0f} mm^2")
    print(f"[GPU_HyperCard] PCB (library link) bbox: "
          f"X[{bb.XMin:.2f},{bb.XMax:.2f}] Y[{bb.YMin:.2f},{bb.YMax:.2f}] "
          f"Z[{bb.ZMin:.2f},{bb.ZMax:.2f}]   top_z={board_top_z:.2f}")
    return (grp, board_top_z, board_bottom_z, work_bbox, top_face)


def build(*, output_path: Optional[str] = None,
          pcb_path: str = DEFAULT_PCB,
          include_components: bool = True,
          seed: int = 7,
          use_library_pcb: bool = True,
          write_preview: bool = True,
          close_doc: bool = True) -> str:
    """Build the GPU HyperCard assembly. Returns the saved path."""
    if output_path is None:
        import project_paths
        output_path = project_paths.output_path("gpu_hypercard", "GPU_HyperCard.FCStd")

    # Make sure the two packaged dies exist on disk as LIBRARY parts
    # (their files are referenced via cross-document App::Link; the
    # library source docs are opened by the loader and stay open so the
    # links resolve). The FPGA + GPU are now canonical library parts
    # (AGENTS.md section 17) -- the board links library/parts/*.FCStd
    # exactly the way it links a capacitor.
    _ensure_library_package("VSVJ1760")
    _ensure_library_package("MI350")

    asm_doc = FreeCAD.newDocument("GPU_HyperCard")
    # Save FIRST so any future cross-doc expressions resolve and so
    # App::Link relative paths are anchored.
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    asm_doc.saveAs(output_path)

    # 1) PCB. Preferred: link the sketch-authored LIBRARY PCB part
    # (PCB body + PCIe gold fingers as ONE part, chamfer included).
    # Fallback (use_library_pcb=False): import + re-orient the raw
    # docs/ PCB BRep and bolt on the procedural chamfer + fingers.
    if use_library_pcb:
        pcb, board_top_z, board_bottom_z, work_bbox, top_face = \
            _mount_library_pcb(asm_doc)
        gold_obj = None   # gold fingers are inside the PCB LinkGroup now
        pcb_is_link = True
    else:
        pcb, board_top_z, board_bottom_z, work_bbox, top_face = _import_pcb(
            asm_doc, pcb_path,
        )
        gold_obj = asm_doc.getObject("PCIe_GoldFingers")   # may be None
        pcb_is_link = False
    xmin, xmax, ymin, ymax = work_bbox
    bx = (xmin + xmax) / 2.0
    # The OSFP lanes and FPGA are PUSHED DOWN toward the PCIe edge
    # (world Y=ymin) to free the top of the card for DDR5 sockets.
    # MI350 (GPU) keeps its original Y because its cold-plate footprint
    # is the GPU's own; its routing to DDR is via the FPGA.
    #
    # Y-budget constraint: nothing may extend past PCB YMin = -40.31.
    # The OSFP TRANSCEIVER is the widest part (35.16 mm wide along Y
    # because the pull-tab / EMI shroud / MPO collars span +/- 17.58
    # from the lane center). With osfp_center_y = -3 and lane pitch
    # 30, Lane A lives at Y=-18, so trans A spans Y[-35.58, -0.42] --
    # fully inside the PCB (~4.7 mm clearance from the edge).
    #
    # Vertical budget (board Y span [-40.31, +77.77], height 118 mm):
    #   * PCIe gold fingers:   Y in [-38.91, -31.81]
    #   * OSFP cages:          Y in [-30.54, +24.54]
    #                          (center_y=-3, lane pitch 30, half cage 12.54)
    #   * OSFP trans (wide):   Y in [-35.58, +29.58]  (only at far -X)
    #   * FPGA (VSVJ1760):     Y in [-1.27, +38.73] (fpga_cy=board_ymid_for_osfp=18.73, half=20)
    #   * MI350:               Y in [-9, +62.48] (mi350_cy=26.73, half=35.75)
    #   * DDR5 sockets:        Y in [28.85, 45.15] (first_y=32, pitch=10)
    #   * Top edge margin:     Y in [+72.77, +77.77]
    board_ymid_for_osfp = (ymin + ymax) / 2.0   # quad cage centered on faceplate
    mi350_cy            = (ymin + ymax) / 2.0 + 8.0  # GPU keeps its slot
    # FPGA Y center: CENTER on the OSFP cage centerline (board mid-line,
    # ``board_ymid_for_osfp`` = 18.73). USER-LOCKED -- the user moved
    # this manually back to 18.73 after two failed alternatives:
    #   * mi350_cy = 26.73          (center-aligned with GPU)  -- wrong
    #   * mi350_cy + 17.0 = 43.73   (top-aligned with GPU)     -- wrong
    # The correct position is the SerDes-trunk centerline (the OSFP
    # cage spans Y[-31.4,+68.8] centered at 18.73), since the FPGA is
    # the SerDes endpoint. Do NOT change this without first verifying
    # against the user's hand-placed file -- changing fpga_cy moves
    # the FPGA away from where the user wants it.
    #
    # Layout with fpga_cy = 18.73:
    #   * FPGA: Y[-1.27, +38.73]   (40 mm body)
    #   * GPU : Y[-9.02, +62.48]   (mi350_cy = 26.73, +8 from board mid)
    #   * OSFP cage : Y[-31.4, +68.8]  (centered on FPGA centerline)
    #   * DDR1: Y[+67.85, +74.15]  (29 mm clearance above FPGA top)
    #   * DDR2: Y[-19.65, -13.35]  (12 mm clearance below FPGA bottom)
    fpga_cy             = board_ymid_for_osfp   # = 18.73 -- USER LOCKED

    # 1b) Drill OSFP through-holes in the PCB. The OSFP cages have 24
    # EMI ground legs each that pass through the PCB; the SMT connectors
    # have 2 alignment pegs each. Drill BEFORE adding any components so
    # the PCB shape is final before _Placer queries its top face.
    #
    # NOTE: when the PCB is a LIBRARY LINK (use_library_pcb=True) we
    # CANNOT mutate its Shape (it lives in the library source doc).
    # The EMI-leg holes are board-specific and the legs are short
    # (~0.8 mm), so we skip drilling in link mode -- the cage sits on
    # the PCB top surface. To restore drilled holes either build with
    # use_library_pcb=False or add the pockets to the library PCB part.
    # Always import osfp_assembly -- it's needed below for the OSFP
    # keep-out math regardless of whether we drill PCB holes.
    import osfp_assembly
    if not pcb_is_link:
        try:
            osfp_holes = osfp_assembly.quad_cage_pcb_drill_positions(
                board_xmin=xmin, center_y=board_ymid_for_osfp,
            )
            if osfp_holes:
                pcb.Shape = osfp_assembly.drill_pcb_holes(
                    pcb.Shape, osfp_holes,
                    top_z=board_top_z, bottom_z=board_bottom_z,
                )
                asm_doc.recompute()
                print(f"[GPU_HyperCard] Drilled {len(osfp_holes)} quad-OSFP "
                      f"cage EMI-leg through-holes in PCB")
        except Exception as e:
            print(f"[GPU_HyperCard] WARNING: OSFP PCB drilling failed: {e}")
    else:
        print("[GPU_HyperCard] PCB is a library link; skipping in-place "
              "OSFP hole drilling (holes belong to the library PCB part)")

    # 2) Place the two big packages. With OSFPs on the LEFT short edge
    # (X = xmin, the PCISIG bracket end), the OSFP keep-out extends
    # INWARD to roughly X = xmin + cage_depth (~ -73 + 92 = +19). The
    # FPGA must sit closest to the OSFP for short high-speed lanes
    # (SerDes routing); the GPU sits further right. The FPGA Y is
    # pushed DOWN (toward the PCIe edge) to free the top of the card
    # for DDR5 RDIMM sockets above the FPGA -- see step 2c.
    placer = _Placer(work_bbox, board_top_z, board_bottom_z,
                     edge_margin=5.0, pcie_margin=14.0,
                     top_face=top_face)

    # Compute chip X positions from the OSFP keep-out right edge so the
    # geometry stays consistent if any OSFP parameter changes. Use a
    # generous gap so dense decap rings around the chips don't poke
    # into the OSFP cage/SMT area.
    osfp_keepout_x_right = xmin + osfp_assembly._CAGE_DEPTH_X + 2.0  # ~ +20
    vsvj_half = 20.0
    mi350_half = 35.75
    vsvj_chip_gap = 14.0           # clearance from OSFP keep-out
    chip_chip_gap = 16.0
    vsvj_cx = osfp_keepout_x_right + vsvj_chip_gap + vsvj_half       # ~ +54, FPGA near OSFP
    mi350_cx = vsvj_cx + vsvj_half + chip_chip_gap + mi350_half      # ~ +126, GPU further right

    # MI350 footprint = 71.5 mm square; substrate sits at z=0 inside
    # its own doc, so placing the link at z=board_top_z drops it onto
    # the board. Use a fat (4 mm) keep-out pad so dense decap rings
    # stay well clear of the chip outline.
    chip_pad = 4.0
    mi350_grp = _mount_library_package(asm_doc, "MI350", "MI350_pkg",
                                       x=mi350_cx, y=mi350_cy, z_base=board_top_z)
    placer.reserve(mi350_cx - mi350_half, mi350_cy - mi350_half,
                   mi350_cx + mi350_half, mi350_cy + mi350_half, pad=chip_pad,
                   side="top")
    # Big chips on top => no back-side components directly under them
    # (real boards keep this clear for the backplate / cold plate).
    placer.reserve(mi350_cx - mi350_half, mi350_cy - mi350_half,
                   mi350_cx + mi350_half, mi350_cy + mi350_half, pad=chip_pad,
                   side="bottom")

    # VSVJ1760 footprint = 40 mm square; place between OSFP and MI350,
    # pushed DOWN in Y to make room for DDR5 sockets above it.
    vsvj_grp = _mount_library_package(asm_doc, "VSVJ1760", "VSVJ1760_pkg",
                                      x=vsvj_cx, y=fpga_cy, z_base=board_top_z)
    placer.reserve(vsvj_cx - vsvj_half, fpga_cy - vsvj_half,
                   vsvj_cx + vsvj_half, fpga_cy + vsvj_half, pad=chip_pad,
                   side="top")
    placer.reserve(vsvj_cx - vsvj_half, fpga_cy - vsvj_half,
                   vsvj_cx + vsvj_half, fpga_cy + vsvj_half, pad=chip_pad,
                   side="bottom")

    # Reserve the OSFP front-panel footprint on BOTH sides so SMT
    # components don't land under the cage / SMT connector / pull-tab
    # zone. Must run BEFORE _place_components. Use a generous pad so
    # the EMI fingers and rear of the SMT connector don't clip any
    # neighbouring discrete.
    try:
        ox0, oy0, ox1, oy1 = osfp_assembly.quad_cage_reservation_rect(
            board_xmin=xmin, center_y=board_ymid_for_osfp,
            pad=3.0,
        )
        placer.reserve(ox0, oy0, ox1, oy1, pad=0.5, side="top")
        placer.reserve(ox0, oy0, ox1, oy1, pad=0.5, side="bottom")
        print(f"[GPU_HyperCard] Quad-OSFP keep-out reserved: "
              f"X[{ox0:.1f},{ox1:.1f}] Y[{oy0:.1f},{oy1:.1f}]")
    except Exception as e:
        print(f"[GPU_HyperCard] WARNING: could not reserve OSFP area: {e}")

    # Reserve the DDR5 socket footprints on BOTH sides BEFORE
    # _place_components so no procedurally-placed discrete lands
    # under the sockets. With the new layout (one socket ABOVE the
    # GPU near +Y top edge, one BELOW near the -Y PCIe edge) the
    # keep-out is TWO separate rectangles -- a single bounding rect
    # would reserve the whole vertical span of the board.
    import ddr_assembly
    ddr_placements = ddr_assembly.DEFAULT_DDR_PLACEMENTS
    ddr_keepout_rects = ddr_assembly.ddr_reservation_rects(
        ddr_placements, pad=2.0,
    )
    for (dx0, dy0, dx1, dy1) in ddr_keepout_rects:
        placer.reserve(dx0, dy0, dx1, dy1, pad=0.5, side="top")
        placer.reserve(dx0, dy0, dx1, dy1, pad=0.5, side="bottom")
    print(f"[GPU_HyperCard] DDR5 keep-out reserved: "
          f"{len(ddr_keepout_rects)} sockets at "
          f"{['(%.0f,%.0f)' % p for p in ddr_placements]}")

    smt_links: Dict[str, object] = {}
    protos: Dict[str, object] = {}
    mat_family: Dict[str, str] = {}
    if include_components:
        _place_components(placer, seed=seed,
                          mi350_cx=mi350_cx, vsvj_cx=vsvj_cx,
                          mi350_cy=mi350_cy, fpga_cy=fpga_cy)
        smt_links, protos, mat_family = _materialise(asm_doc, placer)
        # Quick summary by side
        top_n = sum(1 for p in placer.placements if p[4] == "top")
        bot_n = sum(1 for p in placer.placements if p[4] == "bottom")
        print(f"[GPU_HyperCard] placed {len(placer.placements)} discrete components "
              f"({top_n} top + {bot_n} bottom) via {len(smt_links)} App::Link arrays "
              f"({len(protos)} unique footprint prototypes)")

    # 2b) Front-panel I/O: a single QUAD (1x4) OSFP cage -- cage only,
    # no SMT connectors or transceivers. All placements live in an
    # ``OSFP_Params`` spreadsheet so the user can dial in the exact
    # faceplate-relative position.
    osfp_data: Optional[Dict[str, object]] = None
    try:
        # The faceplate is the LEFT short edge (world X=xmin) of this
        # 300x118 mm card -- the PCISIG bracket end that bolts to the
        # chassis rear panel. The quad cage exits in -X (a technician
        # plugs optics from OUTSIDE the chassis). It stacks its 4 ports
        # along world Y, centered on the faceplate's vertical midline so
        # the 94.2 mm-wide cage fits inside the 118 mm board height.
        # Through-holes already drilled in the PCB (step 1b).
        osfp_data = osfp_assembly.add_osfp_quad_cage(
            asm_doc,
            board_xmin=xmin,
            board_top_z=board_top_z,
            center_y=board_ymid_for_osfp,
        )
        print(f"[GPU_HyperCard] OSFP front-panel I/O: 1 quad (1x4) cage "
              f"(cage only), placement bound to OSFP_Params spreadsheet")
    except Exception as e:
        print(f"[GPU_HyperCard] WARNING: OSFP sub-assembly skipped: {e}")

    # 2c) DDR5 RDIMM sockets above the FPGA. Long-axis along world X
    # (DIMM lies along the board's long dimension), stacked along
    # world Y above the FPGA which serves as the memory controller.
    # The keep-out has already been reserved (above) so no SMT parts
    # landed under the sockets.
    ddr_data: Optional[Dict[str, object]] = None
    try:
        ddr_data = ddr_assembly.add_ddr_sockets(
            asm_doc, board_top_z=board_top_z,
            placements=ddr_placements,
        )
        print(f"[GPU_HyperCard] DDR5 RDIMM sockets: "
              f"{len(ddr_data['sockets'])} sockets at "
              f"{ddr_placements}, placements bound to DDR_Params spreadsheet")
    except Exception as e:
        print(f"[GPU_HyperCard] WARNING: DDR sub-assembly skipped: {e}")

    # 2c.2) DDR5 RDIMM modules plugged into the sockets above. Cross-doc
    # App::Link to output/DDR5_RDIMM_32GB_2Rx8.FCStd preserves the full
    # source assembly (PCB + DRAMs + RCD + PMIC + SPD + thermal sensors
    # + power inductor + gold fingers) and its materials/face colors --
    # only the per-instance Placement.Base.{x,y,z} is rebound here to
    # DDR_Params aliases (per AGENTS.md section 8.14b rule 2).
    if ddr_data is not None:
        try:
            rdimm_data = ddr_assembly.add_ddr_rdimms(
                asm_doc, ddr_data=ddr_data,
                count=len(ddr_placements),
                insert_depth=ddr_assembly.DEFAULT_DDR_DIMM_INSERT_DEPTH,
            )
            ddr_data["rdimms"] = rdimm_data["rdimms"]
            ddr_data["rdimm_src_doc"] = rdimm_data["src_doc"]
            print(f"[GPU_HyperCard] DDR5 RDIMM modules: "
                  f"{len(rdimm_data['rdimms'])} sticks (cross-doc Link to "
                  f"{os.path.basename(ddr_assembly.DEFAULT_DDR_RDIMM_SRC)}), "
                  f"placements bound to DDR_Params spreadsheet")
        except Exception as e:
            print(f"[GPU_HyperCard] WARNING: DDR RDIMM modules skipped: {e}")

    # 3) Restructure as a proper FreeCAD Assembly hierarchy.
    _build_hierarchy(
        asm_doc,
        pcb_obj=pcb, gold_obj=gold_obj,
        package_groups=[g for g in (mi350_grp, vsvj_grp) if g is not None],
        smt_links=smt_links, protos=protos,
        osfp=osfp_data, ddr=ddr_data,
    )

    asm_doc.recompute()
    asm_doc.save()

    # 4) Visibility + materials
    from fcstd_visibility import apply_default_visibility
    materials_map = {
        "PCB":              MATERIALS["pcb_solder_mask"],
        "PCIe_GoldFingers": MATERIALS["gold_plating"],
    }
    family_to_material = {
        "mlcc":     MATERIALS["mlcc_ceramic"],
        "tantalum": MATERIALS["tantalum_polymer"],
        "ic_black": MATERIALS["ic_epoxy_black"],
        "metal":    MATERIALS["tin_lead"],
        "ind_dark": MATERIALS["inductor_ferrite"],
    }
    # Assign a material to each per-footprint, per-side App::Link AND
    # to its hidden prototype (so even if someone toggles the proto
    # visible for debugging, it still looks right).
    for link_name, family in mat_family.items():
        # `family` is either a legacy pcb_components family string OR a real
        # materials.MATERIALS key pulled from a library part's RenderMat.
        mat = family_to_material.get(family) or MATERIALS.get(family)
        if mat is not None:
            materials_map[link_name] = mat
            proto_name = f"Proto_{link_name.rsplit('_', 1)[0]}"
            materials_map[proto_name] = mat

    # OSFP front-panel I/O materials (proto + both lane App::Links).
    # SMT connector body = black plastic (ic_epoxy_black);
    # cage = brushed nickel-plated steel;
    # transceiver housing = anodized aluminum.
    if osfp_data is not None:
        osfp_mat = {
            "Proto_OSFP_SMT_Connector": MATERIALS["ic_epoxy_black"],
            "OSFP_SMT_Connector_A":     MATERIALS["ic_epoxy_black"],
            "OSFP_SMT_Connector_B":     MATERIALS["ic_epoxy_black"],
            "Proto_OSFP_Cage":          MATERIALS["cage_nickel"],
            "OSFP_Cage_A":              MATERIALS["cage_nickel"],
            "OSFP_Cage_B":              MATERIALS["cage_nickel"],
            "Proto_OSFP_Transceiver":   MATERIALS["anodized_aluminum"],
            "OSFP_Transceiver_A":       MATERIALS["anodized_aluminum"],
            "OSFP_Transceiver_B":       MATERIALS["anodized_aluminum"],
        }
        materials_map.update(osfp_mat)

    # DDR5 RDIMM socket materials (prototype + every per-socket Link).
    # The socket body is glass-filled black plastic (LCP/PA) -- visually
    # identical to other IC/connector black plastic.
    if ddr_data is not None:
        materials_map["Proto_DDR5_Socket"] = MATERIALS["ic_epoxy_black"]
        for sock in ddr_data["sockets"]:
            materials_map[sock.Name] = MATERIALS["ic_epoxy_black"]

    # Render-material sidecar (objName -> materials KEY) so a PHOTOREAL Blender
    # render of the board pulls each component's material the SAME way single
    # parts do (the bridge reads <board>.rendermat.json). Library footprints
    # already carry the key pulled from their part's RenderMat; the rest are
    # reverse-looked-up from the registry.
    try:
        import json as _json
        from library.build_helpers import _render_mat_key as _rmk
        _rm = {nm: _rmk(m) for nm, m in materials_map.items()}
        _rm = {k: v for k, v in _rm.items() if v}
        with open(os.path.splitext(output_path)[0] + ".rendermat.json", "w") as _f:
            _json.dump(_rm, _f, indent=0)
        print(f"[GPU_HyperCard] wrote rendermat sidecar ({len(_rm)} objects)")
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[GPU_HyperCard] rendermat sidecar failed: {e}\n")

    try:
        apply_default_visibility(asm_doc, output_path,
                                 materials=materials_map)
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"[GPU_HyperCard] visibility injection failed: {e}\n"
        )

    # MANDATORY interference + PCB-overhang audit (AGENTS.md sec 11.6).
    # `top_face` is the PCB top-face outline resolved by the PCB mount;
    # the auditor flags any component / socket / DIMM whose XY footprint
    # extends past the (non-rectangular!) board outline -- this is the
    # check that catches the DDR-socket-floating-off-the-edge bug. We
    # report (raise_on_issue=False) rather than abort because the
    # procedural sprinkle can leave a few sub-mm cap tangencies and the
    # socket<->its-own-DIMM plug-in fit is an intended overlap; a human
    # reads the list. Tighten to raise_on_issue=True for CI.
    try:
        from interference_audit import assert_clean
        assert_clean(
            asm_doc,
            pcb_outline_face=top_face,
            edge_pad=0.5,
            skip_arrays=("GPU_HyperCard_PCB", "PCB", "PCIe", "GoldFingers",
                         "OSFP_Quad_Cage"),
            ignore_pairs=(("DDR5_Socket_1", "DDR5_RDIMM_1"),
                          ("DDR5_Socket_2", "DDR5_RDIMM_2")),
            label="GPU_HyperCard",
            raise_on_issue=False,
        )
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"[GPU_HyperCard] interference audit skipped: {e}\n"
        )

    if write_preview:
        try:
            from render_preview import render_preview
            png = os.path.splitext(output_path)[0] + ".png"
            render_preview(output_path, png,
                           width=2000, height=1100, view="isometric")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"[GPU_HyperCard] preview render failed: {e}\n"
            )

    if close_doc:
        # Close ALL still-open documents (asm + the package sources we
        # left open for App::Link resolution).
        for d in list(FreeCAD.listDocuments().values()):
            try:
                FreeCAD.closeDocument(d.Name)
            except Exception:
                pass

    return output_path


# ----------------------------------------------------------------------
#  The procedural placement recipe (what makes the board look realistic)
# ----------------------------------------------------------------------
def _place_components(placer: _Placer, *, seed: int,
                      mi350_cx: float, vsvj_cx: float,
                      mi350_cy: float, fpga_cy: float) -> None:
    """Drop the component cloud. This is where "looks like a real
    board" lives. Modelled on a real GPU/accelerator card layout:

      * Tight 0402/0201 decap rings around each big chip.
      * Multi-phase VRMs (LFPAK33 power MOSFETs + 10x10 inductors +
        big bulk caps) feeding GPU + FPGA rails.
      * A "support IC band" along the top edge with PMICs, gate
        drivers, current sensors, EEPROMs, clock generators, voltage
        supervisors, level shifters, USB hubs, BMC management chips,
        ADC/DAC converters, etc. -- a realistic mix of SOIC, SOT-23,
        TSSOP, VQFN, LQFP, and small BGA packages.
      * Bulk tantalums + 1206 bypass caps near PCIe power input.
      * A modest sprinkle of generic decoupling caps elsewhere.
      * Back-side population (the underside of the PCB) mirroring
        the top mix but at lower density -- real boards always
        have caps + small ICs on the back for routing density.

    Note: the FPGA is pushed DOWN in Y (``fpga_cy``) relative to the
    GPU (``mi350_cy``) to make room for DDR5 RDIMM sockets along the
    top of the card above the FPGA. Per-chip clusters (decap rings,
    cap rows, VRMs) use the chip's own cy so they follow the chip.

    The placer skips parts that won't fit (overlap, off-PCB, off
    the edge), so over-asking is safe.
    """
    rng = random.Random(seed)

    # --- Effective-bbox sync (prevent placer/audit mismatch) ----------
    # The placer collides on ``pc.COMPONENTS[n].bbox_xy`` (the PARAMETRIC
    # stub), but ``_materialise`` later instantiates the LIBRARY-grade
    # shape (``library/parts/<n>.FCStd``) when one exists. Library MLCCs
    # carry metallised end caps that extend ~0.1-0.2 mm past the
    # parametric stub on each side, so two placements that look clear to
    # the parametric placer end up actually overlapping in the final
    # geometry -- which is exactly what ``interference_audit`` then
    # flags (see AGENTS sec 11.6). Fix: BEFORE any try_place call,
    # replace each footprint's bbox_xy with the larger of (parametric,
    # library) so the placer collides on the real footprint.
    try:
        from component_library import ComponentSpec as _CS
        for n, spec in list(pc.COMPONENTS.items()):
            lib_shape = _library_prototype_shape(n)
            if lib_shape is None:
                continue
            bb = lib_shape.BoundBox
            lib_xy = (bb.XMax - bb.XMin, bb.YMax - bb.YMin)
            eff = (max(spec.bbox_xy[0], lib_xy[0]),
                   max(spec.bbox_xy[1], lib_xy[1]))
            if eff != spec.bbox_xy:
                pc.COMPONENTS[n] = _CS(spec.name, spec.factory,
                                       spec.material, eff)
    except Exception as _e:
        print(f"[GPU_HyperCard] WARNING: bbox sync skipped: {_e}")

    # ====================== TOP SIDE ======================
    # --- Decap rings: tight 0402 + 0201 ring hugging each big chip ---
    placer.place_ring("C0402", mi350_cx, mi350_cy,
                      half_w=39.0, half_h=39.0,
                      pitch=2.4, offset=2.5, side="top")
    placer.place_ring("C0201", mi350_cx, mi350_cy,
                      half_w=41.5, half_h=41.5,
                      pitch=1.6, offset=2.0, side="top")
    # 0805 bulk caps further out, top + bottom of MI350
    for dy in (+44.0, -44.0):
        placer.place_row("C0805", mi350_cx, mi350_cy + dy,
                         n=14, pitch=2.6, axis="x", rot=0.0, side="top")
    # Tantalum bulk array on the +X side of MI350
    for off in (-12.0, 0.0, 12.0):
        placer.try_place("TANT_D", mi350_cx + 44.5,
                         mi350_cy + off, rot=90.0, side="top")

    # VSVJ1760: 40 mm square -> ring at ~22 mm half-extent.
    # FPGA is at fpga_cy (pushed DOWN to free top of card for DDRs).
    placer.place_ring("C0402", vsvj_cx, fpga_cy,
                      half_w=22.5, half_h=22.5,
                      pitch=2.2, offset=2.0, side="top")
    placer.place_ring("C0201", vsvj_cx, fpga_cy,
                      half_w=24.5, half_h=24.5,
                      pitch=1.5, offset=1.5, side="top")
    # FPGA tantalum bulk rows -- only below the FPGA (the row ABOVE
    # would land in the DDR socket keep-out and silently fail). The
    # placer rejects anyway, so this is just a clarity comment.
    for dy in (-26.5,):
        placer.place_row("TANT_C", vsvj_cx, fpga_cy + dy,
                         n=4, pitch=7.5, axis="x", rot=0.0, side="top")

    # --- GPU multi-phase VRM cluster: LFPAK33 MOSFETs + shielded
    # inductors + bulk caps, just below the MI350 on the PCIe side. ---
    vrm_cy = placer.y0 + 6.0
    # Two rows of LFPAK33 (high-side + low-side, 14 phases)
    placer.place_row("LFPAK33", mi350_cx - 26.0, vrm_cy,
                     n=14, pitch=4.0, axis="x", rot=0.0, side="top")
    placer.place_row("LFPAK33", mi350_cx - 26.0, vrm_cy + 4.0,
                     n=14, pitch=4.0, axis="x", rot=0.0, side="top")
    # Phase inductors above the FETs (one per phase, 12x12 mm bulky)
    placer.place_row("IND_1212", mi350_cx - 26.0, vrm_cy + 11.5,
                     n=7, pitch=8.5, axis="x", rot=0.0, side="top")
    # PWM controllers + gate drivers between FETs and inductors
    for off in (-25.0, 0.0, 25.0):
        placer.try_place("VQFN48", mi350_cx + off, vrm_cy + 17.0,
                         rot=0.0, side="top")  # multi-phase controller
    # Current sense resistors / shunts (look like big 1206 caps -- close
    # enough visually)
    placer.place_row("C1206", mi350_cx - 26.0, vrm_cy - 3.5,
                     n=14, pitch=4.0, axis="x", rot=0.0, side="top")
    # Bulk caps under the VRM area
    placer.place_row("TANT_D", mi350_cx - 26.0, vrm_cy + 7.5,
                     n=4, pitch=14.0, axis="x", rot=0.0, side="top")

    # --- FPGA VRM cluster (smaller, fewer phases) ---
    placer.place_row("LFPAK33", vsvj_cx, vrm_cy,
                     n=8, pitch=4.0, axis="x", rot=0.0, side="top")
    placer.place_row("LFPAK33", vsvj_cx, vrm_cy + 4.0,
                     n=8, pitch=4.0, axis="x", rot=0.0, side="top")
    placer.place_row("IND_1010", vsvj_cx, vrm_cy + 10.5,
                     n=4, pitch=11.0, axis="x", rot=0.0, side="top")
    placer.try_place("VQFN32", vsvj_cx, vrm_cy + 16.0, side="top")  # PWM ctlr

    # --- "Support IC band" along the upper edge: a realistic zoo of
    # converter, sensor, glue-logic and management chips. ---
    ic_band_cy = placer.y1 - 7.0

    # Above VSVJ: clock generators + level shifters + EEPROMs
    placer.try_place("LQFP64", vsvj_cx - 14.0, ic_band_cy,
                     rot=0.0, side="top")     # clock generator
    placer.try_place("LQFP48", vsvj_cx + 14.0, ic_band_cy,
                     rot=0.0, side="top")     # support FPGA / CPLD
    placer.try_place("TSSOP28", vsvj_cx,        ic_band_cy,
                     rot=0.0, side="top")     # 12-channel level shifter
    placer.try_place("VQFN48",  vsvj_cx - 28.0, ic_band_cy,
                     rot=0.0, side="top")     # USB hub
    placer.try_place("SOIC8",   vsvj_cx + 28.0, ic_band_cy,
                     rot=0.0, side="top")     # SPI EEPROM (boot config)

    # Above MI350: DDR PHY companions / power-monitoring band
    for off in (-30.0, -10.0, 10.0, 30.0):
        placer.try_place("VQFN64", mi350_cx + off, ic_band_cy,
                         rot=rng.choice([0.0, 90.0]), side="top")
    # PMICs and gate drivers sprinkled along the very top edge
    for off in (-50, -25, 0, 25, 50):
        placer.try_place("VQFN32", mi350_cx + off, ic_band_cy - 13.0,
                         rot=0.0, side="top")
    # Small DC-DC converter modules (SOT-223 + nearby inductor)
    for off in (-50.0, -30.0, -10.0, 10.0, 30.0, 50.0):
        if placer.try_place("SOT223", mi350_cx + off, ic_band_cy - 22.0,
                            rot=0.0, side="top"):
            placer.try_place("IND_5050", mi350_cx + off + 6.0,
                             ic_band_cy - 22.0, rot=0.0, side="top")

    # Smaller QFNs (PMICs / supervisors) near VSVJ
    for off in (-15, 0, 15):
        placer.try_place("VQFN20", vsvj_cx + off, ic_band_cy - 13.0,
                         rot=0.0, side="top")

    # --- ADC / DAC + analog frontend cluster in the gap BETWEEN the
    # FPGA (left, near OSFP) and the GPU (right), away from switching
    # power for noise isolation. ---
    adc_cx = (mi350_cx + vsvj_cx) / 2.0
    adc_cy = ic_band_cy - 5.0
    placer.try_place("LQFP48", adc_cx, adc_cy, side="top")             # 16-bit ADC
    placer.try_place("VQFN32", adc_cx + 13.0, adc_cy, side="top")      # voltage ref
    placer.try_place("SOIC14", adc_cx, adc_cy - 7.0, side="top")       # op-amp array
    placer.try_place("MSOP10", adc_cx + 11.0, adc_cy - 7.0, side="top")  # mux
    placer.try_place("TSSOP20", adc_cx, adc_cy - 12.5, side="top")     # multi-channel DAC

    # --- Management / BMC + system controller cluster on the upper-RIGHT
    # (the right side of the card is the free end, opposite the OSFP). ---
    bmc_cx = placer.x1 - 22.0
    bmc_cy = ic_band_cy - 5.0
    placer.try_place("LQFP100", bmc_cx, bmc_cy, side="top")            # BMC SoC
    placer.try_place("BGA_8x8", bmc_cx + 13.0, bmc_cy, side="top")     # RAM
    placer.try_place("SOIC8",   bmc_cx + 13.0, bmc_cy - 7.0, side="top")  # SPI flash
    placer.try_place("XTAL_5032", bmc_cx,      bmc_cy - 7.0, side="top")  # MCU XTAL
    placer.try_place("OSC_7050",  bmc_cx - 10.0, bmc_cy - 7.0, side="top")  # 25 MHz clk

    # --- Bulk caps near PCIe power input (right end of the card, near
    # the PCIe slot's high-current rails). ---
    pcie_caps_cy = placer.y0 + 10.0
    placer.place_row("TANT_D", placer.x1 - 12.0, pcie_caps_cy,
                     n=4, pitch=9.0, axis="y", rot=90.0, side="top")
    for r in range(4):
        placer.place_row("C1206", placer.x1 - 35.0, pcie_caps_cy + r * 4.0,
                         n=6, pitch=4.0, axis="x", rot=0.0, side="top")
    # Hot-swap controller + isolators near the PCIe input
    placer.try_place("VQFN32", placer.x1 - 50.0, pcie_caps_cy + 2.0,
                     side="top")
    placer.try_place("SOIC16", placer.x1 - 50.0, pcie_caps_cy + 8.0,
                     side="top")

    # --- Misc scatter: a sprinkle of diodes, transistors, single-gate
    # logic and small caps over the still-free area. Reduced cap
    # counts compared to the old "endless capacitor field" look. ---
    placer.sprinkle("SOT23",   25, rng=rng, side="top")
    placer.sprinkle("SOT23_5", 12, rng=rng, side="top")
    placer.sprinkle("SOT23_6",  8, rng=rng, side="top")
    placer.sprinkle("SOD123",  20, rng=rng, side="top")   # diodes
    placer.sprinkle("DFN8",    14, rng=rng, side="top")
    placer.sprinkle("MSOP10",   8, rng=rng, side="top")
    placer.sprinkle("SOIC8",    8, rng=rng, side="top")
    placer.sprinkle("VQFN20",   6, rng=rng, side="top")
    placer.sprinkle("IND_4040", 10, rng=rng, side="top")  # small inductors
    placer.sprinkle("C0402", 110, rng=rng, side="top")    # was 200
    placer.sprinkle("C0201",  90, rng=rng, side="top")    # was 150
    placer.sprinkle("C0603",  35, rng=rng, side="top")
    placer.sprinkle("C0805",  20, rng=rng, side="top")
    placer.sprinkle("C1206",   8, rng=rng, side="top")

    # ====================== BOTTOM SIDE ======================
    # Real boards use the back-side for routing-density relief: lots
    # of small bypass caps + smaller support ICs. Big packages, bulk
    # caps and inductors stay on top (under the cold plate).
    #
    # The MI350 + VSVJ areas are already reserved on both sides, so
    # back-side parts will naturally avoid sitting straight under the
    # main chips.

    # Dense back-side bypass: 0402/0201 fields filling the available
    # area (under DDR/HBM trace fanouts, under analog rails, etc.)
    placer.sprinkle("C0402", 240, rng=rng, side="bottom")
    placer.sprinkle("C0201", 180, rng=rng, side="bottom")
    placer.sprinkle("C0603",  60, rng=rng, side="bottom")
    # A few smaller bulk caps on the back near the VRM area
    placer.sprinkle("C0805",  25, rng=rng, side="bottom")
    placer.sprinkle("C1206",   8, rng=rng, side="bottom")
    # Test points / diodes / single-gate logic on the back
    placer.sprinkle("SOT23",   18, rng=rng, side="bottom")
    placer.sprinkle("SOT23_5", 10, rng=rng, side="bottom")
    placer.sprinkle("SOD123",  18, rng=rng, side="bottom")
    placer.sprinkle("DFN8",    10, rng=rng, side="bottom")
    # A few back-side VQFN PMICs / supervisors (small footprint)
    placer.sprinkle("VQFN20",   8, rng=rng, side="bottom")
    placer.sprinkle("VQFN32",   4, rng=rng, side="bottom")
    placer.sprinkle("SOIC8",    8, rng=rng, side="bottom")
    placer.sprinkle("MSOP10",   6, rng=rng, side="bottom")


# ----------------------------------------------------------------------
#  __main__: build with default output path
# ----------------------------------------------------------------------
if __name__ == "__main__":
    sys.path.insert(0, HERE)
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    t0 = time.time()
    out = build()
    print(f"[build_gpu_hypercard] wrote {out} in {time.time()-t0:.1f}s")

