"""DDR5 ECC Registered DIMM (RDIMM) visual builder.

Produces a parametric ``output/DDR5_RDIMM_32GB_2Rx8.FCStd`` visual
model of a Samsung-style DDR5 server RDIMM, populated per
``DDR5_RDIMM_placement_instructions.md`` and styled per
``DDR5_AGENTS.md``.

Architecture (AGENTS.md sections 2.5 + 17 -- proper parts, proper
assemblies)
-----------------------------------------------------------------
EVERY physical part in this model is a library-grade ``.FCStd`` under
``library/parts/`` authored from a Sketch + PartDesign features
(Pad / Pocket / Chamfer / LinearPattern) with its own ``Params``
spreadsheet. This builder is an ASSEMBLY ONLY: it mounts cross-document
``App::Link`` / ``App::LinkGroup`` instances of those library parts and
wraps them in an ``Assembly::AssemblyObject`` hierarchy. There is NO
baked ``Part.makeBox`` / ``Part::Compound`` geometry and NO local
``Part::Feature`` prototype -- the library file is the single source of
truth for every body, so editing e.g. ``library/parts/C0402.FCStd``
(or ``DDR5_RDIMM_PCB.FCStd``) in the GUI propagates to this module and
any other board that links it.

Parts used (all library-grade, sketch-authored):
    DDR5_RDIMM_PCB   board outline (DXF spline -> Sketch -> Pad) plus
                     4 gold-finger banks (Sketch -> Pad -> LinearPattern).
                     NO mounting through-holes / gold annular rings --
                     those are not present on a real DDR5 RDIMM and the
                     rings used to overlap the adjacent gold fingers.
    DRAM_DDR5_FBGA   x4 FBGA DRAM body + marking plate.
    DDR5_RCD / DDR5_PMIC / DDR5_SPD / DDR5_TS   centre-logic ICs.
    IND_3630         PMIC buck inductor (body + wire dome).
    C0201/C0402/C0603/C0805/R0402/BULK_POLY_3216   passives.

The PCB sits in the world XY plane with Z=0 at the bottom face and
Z = ``Params.pcb_top_z`` at the top face. Front-side parts stand on
Z=top; back-side parts hang down from Z=0 (rotated 180 deg about X).

CLI: see ``run_ddr5_rdimm.py``.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Dict, List, Optional, Tuple

import FreeCAD
import Part
import ezdxf

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")
# Per-part layout (projects/ddr5_rdimm/) with legacy docs/+output/
# fallback -- see AGENTS.md section 19.
import project_paths
DEFAULT_DXF = project_paths.input_path("ddr5_rdimm", "DDR5_RDIMM_32GB_2Rx8_1.dxf")
DEFAULT_OUTPUT = project_paths.output_path("ddr5_rdimm", "DDR5_RDIMM_32GB_2Rx8.FCStd")

# DXF unit -> mm conversion. The supplied DXF is in PostScript points
# (1 pt = 25.4 / 72 mm). Probed: DXF outline X span 378 -> 133.35 mm.
DXF_TO_MM = 25.4 / 72.0

# Nominal mechanical envelope (placement_instructions.md sec 2.5).
PCB_WIDTH_MM     = 133.35
PCB_HEIGHT_MM    = 31.25
PCB_THICKNESS_MM = 1.27

# ----------------------------------------------------------------------
#  Library-grade parts (AGENTS.md section 17).
# ----------------------------------------------------------------------
from library.loader import (  # noqa: E402
    has_part as _lib_has_part,
    link_part_into as _lib_link_part_into,
    link_part_array as _lib_link_part_array,
    open_library_part as _lib_open_library_part,
    close_all_library_docs as _lib_close_all,
)

# Logical role -> library part name. Every body in this assembly is a
# cross-document App::Link into one of these sketch-authored files.
LIBRARY_PARTS = {
    "PCB":      "DDR5_RDIMM_PCB",
    "DRAM":     "DRAM_DDR5_FBGA",
    "RCD":      "DDR5_RCD",
    "PMIC":     "DDR5_PMIC",
    "SPD":      "DDR5_SPD",
    "TS":       "DDR5_TS",
    "IND":      "IND_3630",
    "C0201":    "C0201",
    "C0402":    "C0402",
    "C0603":    "C0603",
    "C0805":    "C0805",
    "R0402":    "R0402",
    "BulkPoly": "BULK_POLY_3216",
}


# ----------------------------------------------------------------------
#  DXF outline import (the audit needs the REAL board outline face; the
#  PCB SOLID itself now comes from the DDR5_RDIMM_PCB library part)
# ----------------------------------------------------------------------
def _convert_spline(entity) -> Optional[Part.Edge]:
    """Convert an ezdxf SPLINE -> Part.Edge using a clamped-NURBS basis
    (AGENTS.md section 6: always ``periodic=False`` for DXF splines)."""
    try:
        cp = [FreeCAD.Vector(p[0], p[1], 0) for p in entity.control_points]
        knots = list(entity.knots)
        degree = entity.dxf.degree
        weights = list(entity.weights) if entity.weights else [1.0] * len(cp)
        distinct: List[float] = []
        mults: List[int] = []
        for k in knots:
            if distinct and abs(k - distinct[-1]) < 1e-9:
                mults[-1] += 1
            else:
                distinct.append(k); mults.append(1)
        bs = Part.BSplineCurve()
        bs.buildFromPolesMultsKnots(
            poles=cp, mults=mults, knots=distinct,
            periodic=False, degree=degree, weights=weights,
        )
        return bs.toShape()
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[ddr5] spline skipped: {e}\n")
        return None


def load_pcb_outline_face(dxf_path: str) -> Part.Face:
    """Load the PCB outline from the DXF and return it as a Part.Face in
    world mm with the lower-left corner at (0, 0). Used ONLY for the
    interference / overhang audit (the real outline is non-rectangular
    so the audit needs the actual face, not a bbox -- AGENTS.md 11.6).
    The board SOLID is built by the DDR5_RDIMM_PCB library part."""
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    edges: List[Part.Edge] = []
    for e in msp:
        if e.dxf.layer == "OUTLINE" and e.dxftype() == "SPLINE":
            edge = _convert_spline(e)
            if edge is not None:
                edges.append(edge)
    if not edges:
        raise RuntimeError("DXF OUTLINE layer produced no spline edge")
    wires = [Part.Wire(g) for g in Part.sortEdges(edges)]
    wires = [w for w in wires if w.isClosed()]
    if not wires:
        raise RuntimeError("DXF OUTLINE produced no closed wire")
    wires.sort(key=lambda w: -Part.Face(w).Area)
    face = Part.Face(wires[0])
    m = FreeCAD.Matrix()
    m.scale(DXF_TO_MM, DXF_TO_MM, DXF_TO_MM)
    face = face.transformGeometry(m)
    nb = face.BoundBox
    face.translate(FreeCAD.Vector(-nb.XMin, -nb.YMin, 0))  # lower-left -> origin
    return face


# ----------------------------------------------------------------------
#  Spreadsheet (every placement coordinate + keep-out footprint lives here)
# ----------------------------------------------------------------------
def _add_spreadsheet(doc) -> object:
    """Create the ``Params`` spreadsheet. This builder is an assembly,
    so Params holds PLACEMENT coordinates (every Link's world position)
    and the keep-out FOOTPRINT sizes used to filter the passive
    clusters -- the BODY dimensions themselves live in each library
    part's own Params spreadsheet."""
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias: str, val, desc: str = "") -> None:
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias); ss.set(f"B{r}", str(val)); ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    # --- PCB stack-up ---
    P("pcb_thickness", PCB_THICKNESS_MM, "PCB FR-4 thickness (mm)")
    P("pcb_top_z",     "=pcb_thickness", "Derived: world Z of PCB top face")

    # --- DRAM row (10/side, portrait, uniform 11.0 mm pitch) ---
    P("dram_y",        "22.0", "DRAM row Y centre (mm, from PCB origin)")
    P("dram_h",        "12.0", "DRAM FBGA body height Y (mm) -- for decap strip")
    P("dram_pitch",    "11.0", "DRAM X pitch (mm)")
    P("dram_left_x1",  "8.7",  "Left bank first DRAM (U1) X centre (mm)")
    P("dram_right_x1", "80.7", "Right bank first DRAM (U6) X centre (mm)")

    # --- Centre logic (RCD front, PMIC behind it on the back) ---
    P("rcd_x",  "66.5", "RCD X centre (mm)")
    P("rcd_y",  "19.5", "RCD Y centre (mm)")
    P("pmic_x", "=rcd_x", "PMIC X centre = RCD X (back-centre)")
    P("pmic_y", "=rcd_y", "PMIC Y centre = RCD Y (back-centre)")
    P("spd_x",  "76.5", "SPD hub X centre (mm)")
    P("spd_y",  "7.0",  "SPD hub Y centre (mm)")
    P("ts0_x",  "40.0", "TS0 X centre (left thermal zone)")
    P("ts0_y",  "6.0",  "TS0 Y centre")
    P("ts1_x",  "93.0", "TS1 X centre (right thermal zone)")
    P("ts1_y",  "6.0",  "TS1 Y centre")

    # --- PMIC power inductors (back, 3 across, 6.0 mm pitch) ---
    P("ind_x_center", "=rcd_x", "Inductor row X centre (mm)")
    P("ind_pitch",    "6.0",    "Inductor X pitch (mm)")
    P("ind_y",        "10.5",   "Inductor row Y centre (mm)")

    # --- Passive keep-out FOOTPRINTS (mm). Body geometry lives in the
    #     library files; these drive _filter_on_pcb only. ---
    P("cap_0201_l", "0.6", "0201 footprint length (keep-out, mm)")
    P("cap_0201_w", "0.3", "0201 footprint width (keep-out, mm)")
    P("cap_0402_l", "1.0", "0402 footprint length (keep-out, mm)")
    P("cap_0402_w", "0.5", "0402 footprint width (keep-out, mm)")
    P("cap_0603_l", "1.6", "0603 footprint length (keep-out, mm)")
    P("cap_0603_w", "0.8", "0603 footprint width (keep-out, mm)")
    P("res_0402_l", "1.0", "0402 resistor footprint length (keep-out, mm)")
    P("res_0402_w", "0.5", "0402 resistor footprint width (keep-out, mm)")
    P("bulk_poly_l", "3.2", "Polymer bulk footprint length (keep-out, mm)")
    P("bulk_poly_w", "1.6", "Polymer bulk footprint width (keep-out, mm)")

    # --- Edge keep-out + derived per-DRAM decoupling strip ---
    P("edge_keepout", "1.0",
      "Minimum clearance from PCB outline / notches (mm)")
    P("dram_decap_y", "=dram_y - dram_h/2 - 1.5",
      "Derived: Y centre of the per-DRAM decoupling strip")

    ss.recompute()
    return ss


# ----------------------------------------------------------------------
#  Library-grade link helpers (AGENTS.md section 17)
# ----------------------------------------------------------------------
def _add_libpart_link(doc, *, name: str, role: str,
                      expr_x: str, expr_y: str, expr_z: str,
                      rotation_deg_z: float = 0.0,
                      flipped: bool = False) -> object:
    """Mount ONE instance of the library part for ``role`` at a
    Params-bound placement. Returns the App::LinkGroup wrapping the
    library part's bodies. ``flipped=True`` rotates 180 deg about X so
    the part hangs below the placement plane (back-side components on
    the PCB bottom face)."""
    plc = FreeCAD.Placement()
    r = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rotation_deg_z)
    if flipped:
        r = r.multiply(FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180.0))
    plc.Rotation = r
    plc.Base = FreeCAD.Vector(0, 0, 0)
    grp = _lib_link_part_into(
        doc, LIBRARY_PARTS[role], instance_name=name, placement=plc)
    grp.setExpression("Placement.Base.x", expr_x)
    grp.setExpression("Placement.Base.y", expr_y)
    grp.setExpression("Placement.Base.z", expr_z)
    return grp


def _add_libpart_array(doc, *, name: str, role: str,
                       placements: List[FreeCAD.Placement]) -> object:
    """Mount N instances of the library part for ``role`` -- one
    App::LinkGroup per placement, grouped under one container. Used for
    the dense passive clusters (per-instance placements are literal
    coords, the documented exception in AGENTS.md Rule 1 for the many
    small decoupling caps)."""
    parent, _instances = _lib_link_part_array(
        doc, LIBRARY_PARTS[role], instance_name=name, placements=placements)
    return parent


# ----------------------------------------------------------------------
#  Master placement layout (per DDR5_RDIMM_placement_instructions.md)
# ----------------------------------------------------------------------
# DRAM X centres: uniform 11.0 mm pitch on both halves. Left U1..U5
# start at 8.7 mm; right U6..U10 start at 80.7 mm. Centre gap (U5 right
# edge -> U6 left edge) = 80.7 - 52.7 - 10.7 = 17.3 mm, clearing the
# 13 mm-wide RCD with ~2.15 mm on each side.
DRAM_X_CENTERS = (8.7, 19.7, 30.7, 41.7, 52.7,
                  80.7, 91.7, 102.7, 113.7, 124.7)

# Inductor offsets from the centre (multiples of ind_pitch).
INDUCTOR_OFFSETS = (-1, 0, 1)   # -> 60.5, 66.5, 72.5 with pitch 6.0


# ----------------------------------------------------------------------
#  PCB (library link)
# ----------------------------------------------------------------------
def _build_pcb(doc) -> object:
    """Mount the DDR5_RDIMM_PCB library part (board outline + 4 gold-
    finger banks) at world identity. The library part is authored Z-up
    with its lower-left corner at the origin, so the assembly mounts it
    at identity (AGENTS.md section 2.6)."""
    return _lib_link_part_into(
        doc, LIBRARY_PARTS["PCB"],
        instance_name="DDR5_RDIMM_PCB",
        placement=FreeCAD.Placement(),
    )


# ----------------------------------------------------------------------
#  Main ICs + DRAM array (library links)
# ----------------------------------------------------------------------
def _build_main_ics(doc):
    """Mount the DRAM array (10 front + 10 back) and the centre logic
    (RCD front, PMIC back, SPD + 2 temp sensors front), each as an
    App::LinkGroup to its library part with a Params-bound placement."""
    front_drams: List[object] = []
    back_drams:  List[object] = []

    # Left bank U1..U5 (k=0..4) and right bank U6..U10 (k=0..4). Front
    # sits on top (Z=pcb_top_z); back mirror hangs below (Z=0, flipped).
    banks = (("dram_left_x1", 0), ("dram_right_x1", 5))
    for x1_alias, base_idx in banks:
        for k in range(5):
            u = base_idx + k + 1                          # U1..U10
            x_expr = f"Params.{x1_alias} + {k} * Params.dram_pitch"
            front_drams.append(_add_libpart_link(
                doc, name=f"U{u}_DRAM_F", role="DRAM",
                expr_x=x_expr, expr_y="Params.dram_y",
                expr_z="Params.pcb_top_z"))
            back_drams.append(_add_libpart_link(
                doc, name=f"U{u + 10}_DRAM_B", role="DRAM",
                expr_x=x_expr, expr_y="Params.dram_y",
                expr_z="0", flipped=True))

    rcd = _add_libpart_link(
        doc, name="U_RCD", role="RCD",
        expr_x="Params.rcd_x", expr_y="Params.rcd_y",
        expr_z="Params.pcb_top_z")
    pmic = _add_libpart_link(
        doc, name="U_PMIC", role="PMIC",
        expr_x="Params.pmic_x", expr_y="Params.pmic_y",
        expr_z="0", flipped=True)
    spd = _add_libpart_link(
        doc, name="U_SPD", role="SPD",
        expr_x="Params.spd_x", expr_y="Params.spd_y",
        expr_z="Params.pcb_top_z")
    ts0 = _add_libpart_link(
        doc, name="TS0_TempSensor", role="TS",
        expr_x="Params.ts0_x", expr_y="Params.ts0_y",
        expr_z="Params.pcb_top_z")
    ts1 = _add_libpart_link(
        doc, name="TS1_TempSensor", role="TS",
        expr_x="Params.ts1_x", expr_y="Params.ts1_y",
        expr_z="Params.pcb_top_z")

    return {
        "U_RCD": rcd, "U_PMIC": pmic, "U_SPD": spd,
        "TS0_TempSensor": ts0, "TS1_TempSensor": ts1,
        "front_drams": front_drams, "back_drams": back_drams,
    }


def _build_power_block(doc):
    """Mount the back-side power inductors + bulk MLCC cluster."""
    inductors: List[object] = []
    for i, off in enumerate(INDUCTOR_OFFSETS, start=1):
        inductors.append(_add_libpart_link(
            doc, name=f"L{i}_Inductor", role="IND",
            expr_x=f"Params.ind_x_center + ({off}) * Params.ind_pitch",
            expr_y="Params.ind_y", expr_z="0", flipped=True))

    # Bulk caps (0805) in 2 rows of 4 ABOVE the PMIC body. The strip
    # Y[24.5, 26.0] above the PMIC (top Y=22.75) is open and clears the
    # BulkPoly side caps (top Y=24.1) and the C0603 around-PMIC ring.
    bulk_placements: List[FreeCAD.Placement] = []
    rot180_x = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180.0)
    for ix in range(4):
        for iy in range(2):
            cx = 61.5 + ix * 3.0         # X = 61.5, 64.5, 67.5, 70.5
            cy = 24.5 + iy * 1.5         # Y = 24.5, 26.0
            bulk_placements.append(
                FreeCAD.Placement(FreeCAD.Vector(cx, cy, 0), rot180_x))
    bulk = _add_libpart_array(
        doc, name="BulkCaps_Back", role="C0805", placements=bulk_placements)

    return {"inductors": inductors, "BulkCaps_Back": bulk}


# ----------------------------------------------------------------------
#  Placement keep-out (PCB outline + notches + key slot + finger band)
# ----------------------------------------------------------------------
def _on_pcb(cx: float, cy: float, *, length: float, width: float,
            pad: float = 1.0) -> bool:
    """The full body footprint ``length x width`` (centered at cx, cy)
    must lie at least ``pad`` mm inside the rectangular PCB envelope AND
    clear the side retention notches (Y ~6.7-17.6 on both vertical
    edges) AND the central key slot (X ~66.7-71.7, Y < 5)."""
    half_l = length / 2.0 + pad
    half_w = width / 2.0 + pad
    if cx - half_l < 0.0 or cx + half_l > PCB_WIDTH_MM:
        return False
    if cy - half_w < 0.0 or cy + half_w > PCB_HEIGHT_MM:
        return False
    # Lower band (Y < 4) is reserved for the gold-finger insertion edge.
    if cy - half_w < 4.0:
        return False
    # Side retention notches: ~1.2 mm-deep pockets in Y[6.7, 17.6].
    if cy - half_w < 17.6 and cy + half_w > 6.7:
        if cx - half_l < 1.5:
            return False
        if cx + half_l > PCB_WIDTH_MM - 1.5:
            return False
    # Key slot at X=69.225, ~3.85 mm wide, Y < ~5.
    if cy - half_w < 5.0 and 66.7 <= cx <= 71.7:
        return False
    return True


def _filter_on_pcb(positions, length, width):
    """Drop any (cx, cy, rot) whose body would overhang the PCB or sit
    on a notch / key / gold-finger band."""
    out = []
    for cx, cy, rot_deg in positions:
        # A 90 deg rotation swaps the footprint length and width.
        if abs((rot_deg % 180.0) - 90.0) < 1e-3:
            l, w = width, length
        else:
            l, w = length, width
        if _on_pcb(cx, cy, length=l, width=w, pad=1.0):
            out.append((cx, cy, rot_deg))
    return out


def _make_placements(positions, *, z: float, flipped: bool
                     ) -> List[FreeCAD.Placement]:
    """Convert (x, y, rot_deg_z) triples into Placement objects.
    ``flipped=True`` rotates 180 deg about X first so the part hangs
    below the placement plane (back-side instances)."""
    rot_x_180 = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180.0)
    out: List[FreeCAD.Placement] = []
    for cx, cy, rot_deg in positions:
        r = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rot_deg)
        if flipped:
            r = rot_x_180.multiply(r)
        out.append(FreeCAD.Placement(FreeCAD.Vector(cx, cy, z), r))
    return out


# ----------------------------------------------------------------------
#  Passive clusters (front + back) -- library-linked arrays
# ----------------------------------------------------------------------
def _build_decoupling(doc, ss):
    """Build a targeted, realistic passive population (per DDR5_AGENTS
    review notes): per-DRAM decoupling strips, a dense ring around the
    RCD, series resistors in the routing channels, SPD/TS support caps,
    PMIC mid MLCCs + polymer bulk on the back. Every position is
    filtered through ``_on_pcb`` so nothing crosses the PCB outline, the
    side notches, the key slot, or the gold-finger band."""
    pcb_top = PCB_THICKNESS_MM

    rcd_x  = float(ss.get("rcd_x"));  rcd_y  = float(ss.get("rcd_y"))
    spd_x  = float(ss.get("spd_x"));  spd_y  = float(ss.get("spd_y"))
    pmic_x = float(ss.get("pmic_x")); pmic_y = float(ss.get("pmic_y"))
    decap_y = float(ss.get("dram_decap_y"))   # strip below DRAM (Y ~14.5)

    # ------------------------------------------------------------------
    #  FRONT-side passive positions, grouped by part role
    # ------------------------------------------------------------------
    front_c0402: List[Tuple[float, float, float]] = []
    front_c0201: List[Tuple[float, float, float]] = []
    front_r0402: List[Tuple[float, float, float]] = []

    # 3 C0402 decoupling caps in the strip directly below each DRAM.
    for x in DRAM_X_CENTERS:
        for dx in (-2.4, 0.0, 2.4):
            front_c0402.append((x + dx, decap_y, 0.0))

    # Dense C0201 ring around the RCD (top + left + right; the strip
    # directly below the RCD is reserved for series resistors).
    rcd_outer = 6.5 + 1.2     # RCD half-extent (6.5) + 1.2 mm clearance
    for dx in (-4.5, -2.25, 0.0, 2.25, 4.5):
        front_c0201.append((rcd_x + dx, rcd_y + rcd_outer, 0.0))
    for dy in (-3.0, -1.0, 1.0, 3.0):
        front_c0201.append((rcd_x - rcd_outer, rcd_y + dy, 90.0))
        front_c0201.append((rcd_x + rcd_outer, rcd_y + dy, 90.0))

    # Small caps flanking the SPD hub (dx >= +/-2.5 to clear the 3x3 mm
    # SPD body centred at (76.5, 7.0)).
    for dx in (-4.0, -2.5, 2.5, 4.0):
        front_c0402.append((spd_x + dx, spd_y, 0.0))
    # 2 caps either side of each TS.
    for ts_x in (40.0, 93.0):
        for dx in (-2.0, 2.0):
            front_c0402.append((ts_x + dx, 6.0, 0.0))

    # Series / termination resistors in the OPEN strip just below the
    # RCD between U5 and U6 (X[58.25, 75.35], Y < 13, above the gold-
    # finger band Y > 4).
    for y in (10.5, 12.0):
        for x in (59.5, 62.0, 64.5, 67.0, 69.5, 72.0, 74.5):
            front_r0402.append((x, y, 0.0))

    # ------------------------------------------------------------------
    #  BACK-side passive positions, grouped by part role
    # ------------------------------------------------------------------
    back_c0402: List[Tuple[float, float, float]] = []
    back_c0603: List[Tuple[float, float, float]] = []
    back_r0402: List[Tuple[float, float, float]] = []
    back_bulk:  List[Tuple[float, float, float]] = []

    # Mirror the per-DRAM strip on the back.
    for x in DRAM_X_CENTERS:
        for dx in (-2.4, 0.0, 2.4):
            back_c0402.append((x + dx, decap_y, 0.0))

    # PMIC support: mid MLCCs (0603) in a row WELL above the PMIC,
    # clearing the BulkCaps_Back rows (Y=24.5/26.0) and the BulkPoly
    # side caps (top Y=24.1).
    for dx in (-5.0, -2.5, 0.0, 2.5, 5.0):
        back_c0603.append((pmic_x + dx, pmic_y + 8.0, 0.0))

    # Polymer bulk caps: 4 large 3.2x1.6 caps left + right of the PMIC
    # (vertical orientation so length runs along Y).
    for dx in (-7.5, 7.5):
        for dy in (-3.0, 3.0):
            back_bulk.append((pmic_x + dx, pmic_y + dy, 90.0))

    # Series / termination resistors on the back, in the clear zone
    # BELOW the inductor row (Y in [7, 9], X[58, 75]).
    for x in (58.5, 62.0, 65.5, 69.0, 72.5):
        back_r0402.append((x, 8.0, 0.0))

    # ------------------------------------------------------------------
    #  Apply hard PCB / notch / key keep-out
    # ------------------------------------------------------------------
    c0201_l = float(ss.get("cap_0201_l")); c0201_w = float(ss.get("cap_0201_w"))
    c0402_l = float(ss.get("cap_0402_l")); c0402_w = float(ss.get("cap_0402_w"))
    c0603_l = float(ss.get("cap_0603_l")); c0603_w = float(ss.get("cap_0603_w"))
    r0402_l = float(ss.get("res_0402_l")); r0402_w = float(ss.get("res_0402_w"))
    bulk_l  = float(ss.get("bulk_poly_l")); bulk_w  = float(ss.get("bulk_poly_w"))

    front_c0201 = _filter_on_pcb(front_c0201, c0201_l, c0201_w)
    front_c0402 = _filter_on_pcb(front_c0402, c0402_l, c0402_w)
    front_r0402 = _filter_on_pcb(front_r0402, r0402_l, r0402_w)
    back_c0402  = _filter_on_pcb(back_c0402,  c0402_l, c0402_w)
    back_c0603  = _filter_on_pcb(back_c0603,  c0603_l, c0603_w)
    back_r0402  = _filter_on_pcb(back_r0402,  r0402_l, r0402_w)
    back_bulk   = _filter_on_pcb(back_bulk,   bulk_l,  bulk_w)

    # ------------------------------------------------------------------
    #  One library-linked array per (part role, side). Materials come
    #  from each library file's bodies -- App::Link instances inherit
    #  the source ShapeMaterial / DiffuseColor on render (AGENTS.md
    #  section 8.12), so no materials map is needed here.
    # ------------------------------------------------------------------
    arrays: Dict[str, object] = {}

    def _arr(name, role, positions, side):
        z = pcb_top if side == "top" else 0.0
        plcs = _make_placements(positions, z=z, flipped=(side == "bottom"))
        if not plcs:
            return None
        return _add_libpart_array(doc, name=name, role=role, placements=plcs)

    arrays["C0201_Front"] = _arr("C0201_Front", "C0201", front_c0201, "top")
    arrays["C0402_Front"] = _arr("C0402_Front", "C0402", front_c0402, "top")
    arrays["R0402_Front"] = _arr("R0402_Front", "R0402", front_r0402, "top")
    arrays["C0402_Back"]  = _arr("C0402_Back",  "C0402", back_c0402,  "bottom")
    arrays["C0603_Back"]  = _arr("C0603_Back",  "C0603", back_c0603,  "bottom")
    arrays["R0402_Back"]  = _arr("R0402_Back",  "R0402", back_r0402,  "bottom")
    arrays["BulkPoly_Back"] = _arr(
        "BulkPoly_Back", "BulkPoly", back_bulk, "bottom")

    return arrays


# ----------------------------------------------------------------------
#  Assembly hierarchy
# ----------------------------------------------------------------------
def _new_part_container(doc, name: str):
    return doc.addObject("App::Part", name)


def _add_to_container(container, child):
    try:
        container.addObject(child)
        return
    except Exception:
        pass
    grp = list(getattr(container, "Group", []) or [])
    if child not in grp:
        grp.append(child); container.Group = grp


def _build_hierarchy(doc, *, pcb, ics, power, decap):
    """Wrap every linked part in an Assembly::AssemblyObject tree::

        DDR5_RDIMM_Assembly        (Assembly::AssemblyObject)
        +-- Bare_PCB               (App::Part)
        |   +-- DDR5_RDIMM_PCB     (App::LinkGroup: board + gold fingers)
        +-- Front_Side             (App::Part)
        |   +-- DRAMs_Front        (App::Part: U1..U10)
        |   +-- U_RCD / U_SPD / TS0 / TS1
        |   +-- C0201_Front / C0402_Front / R0402_Front
        +-- Back_Side              (App::Part)
            +-- DRAMs_Back         (App::Part: U11..U20)
            +-- U_PMIC
            +-- Power_Inductors    (App::Part: L1..L3)
            +-- BulkCaps_Back / BulkPoly_Back
            +-- C0402_Back / C0603_Back / R0402_Back
    """
    try:
        asm = doc.addObject("Assembly::AssemblyObject", "DDR5_RDIMM_Assembly")
    except Exception:
        asm = _new_part_container(doc, "DDR5_RDIMM_Assembly")

    bare_pcb = _new_part_container(doc, "Bare_PCB")
    front    = _new_part_container(doc, "Front_Side")
    back     = _new_part_container(doc, "Back_Side")
    drams_f  = _new_part_container(doc, "DRAMs_Front")
    drams_b  = _new_part_container(doc, "DRAMs_Back")
    inds_grp = _new_part_container(doc, "Power_Inductors")

    for c in (bare_pcb, front, back):
        _add_to_container(asm, c)

    _add_to_container(bare_pcb, pcb)

    # Front-side sub-containers
    _add_to_container(front, drams_f)
    for d in ics["front_drams"]:
        _add_to_container(drams_f, d)
    for n in ("U_RCD", "U_SPD", "TS0_TempSensor", "TS1_TempSensor"):
        _add_to_container(front, ics[n])
    for n in ("C0201_Front", "C0402_Front", "R0402_Front"):
        obj = decap.get(n)
        if obj is not None:
            _add_to_container(front, obj)

    # Back-side sub-containers
    _add_to_container(back, drams_b)
    for d in ics["back_drams"]:
        _add_to_container(drams_b, d)
    _add_to_container(back, ics["U_PMIC"])
    _add_to_container(back, inds_grp)
    for l in power["inductors"]:
        _add_to_container(inds_grp, l)
    _add_to_container(back, power["BulkCaps_Back"])
    for n in ("BulkPoly_Back", "C0402_Back", "C0603_Back", "R0402_Back"):
        obj = decap.get(n)
        if obj is not None:
            _add_to_container(back, obj)

    return asm


# ----------------------------------------------------------------------
#  Top-level build()
# ----------------------------------------------------------------------
def build(*, output_path: Optional[str] = None,
          dxf_path: str = DEFAULT_DXF,
          variant_label: str = "32GB 2Rx8",
          write_preview: bool = True,
          close_doc: bool = True) -> str:
    """Build the DDR5 RDIMM assembly and write the .FCStd. Returns path."""
    if output_path is None:
        output_path = DEFAULT_OUTPUT
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    t0 = time.time()

    # Fail fast if any required library part is missing -- otherwise the
    # cross-doc App::Link references resolve to nothing at user-open time
    # (AGENTS.md section 17).
    missing = [name for name in set(LIBRARY_PARTS.values())
               if not _lib_has_part(name)]
    if missing:
        raise RuntimeError(
            "Library parts missing: " + ", ".join(sorted(missing))
            + ". Run library/build_all.py AND "
              "library/build_ddr5_rdimm_pcb.py first.")

    # Open every library document FIRST -- cross-doc App::Link requires
    # the source to remain loaded in the same process (AGENTS.md 8.11/17).
    for name in set(LIBRARY_PARTS.values()):
        _lib_open_library_part(name)

    doc = FreeCAD.newDocument("DDR5_RDIMM")
    doc.saveAs(output_path)          # save FIRST (cross-doc-expr safe)

    # 1) Spreadsheet (placement coords + keep-out footprints)
    ss = _add_spreadsheet(doc)

    # 2) PCB (library link) + outline face for the audit
    pcb = _build_pcb(doc)
    outline_face = load_pcb_outline_face(dxf_path)

    # 3) Main ICs + DRAM array (library links)
    ics = _build_main_ics(doc)

    # 4) Power block (back)
    power = _build_power_block(doc)

    # 5) Passive clusters (front + back)
    decap = _build_decoupling(doc, ss)

    # 6) Hierarchy
    _build_hierarchy(doc, pcb=pcb, ics=ics, power=power, decap=decap)

    doc.recompute()
    doc.save()

    # 7) Visibility + materials. Every body's material lives in its
    # library file and the App::Link instances inherit it on render
    # (AGENTS.md 8.12), so no per-object materials map is needed --
    # apply_default_visibility still writes GuiDocument.xml so the
    # assembly opens with everything visible.
    from fcstd_visibility import apply_default_visibility
    apply_default_visibility(doc, output_path)

    # 7b) Interference / overhang audit (AGENTS.md section 11.6). MUST
    # run before declaring the build done. The PCB library part (board +
    # gold fingers) is skipped: it DEFINES the outline so it can't
    # overhang, and every front/back component legitimately sits on its
    # surface.
    from interference_audit import assert_clean
    assert_clean(
        doc,
        pcb_outline_face=outline_face,
        edge_pad=1.0,
        skip_arrays=(LIBRARY_PARTS["PCB"],),
        ignore_pairs=(),
        label="DDR5_RDIMM",
        raise_on_issue=True,
    )

    # Build log
    n_drams = len(ics["front_drams"]) + len(ics["back_drams"])
    front_classes = ("C0201_Front", "C0402_Front", "R0402_Front")
    back_classes  = ("C0402_Back", "C0603_Back", "R0402_Back", "BulkPoly_Back")

    def _count(obj):
        return len(getattr(obj, "Group", []) or []) if obj is not None else 0
    n_front = sum(_count(decap.get(n)) for n in front_classes)
    n_back  = sum(_count(decap.get(n)) for n in back_classes)
    n_bulk  = _count(power["BulkCaps_Back"])
    print(f"[DDR5_RDIMM] built {variant_label} module: "
          f"PCB {PCB_WIDTH_MM} x {PCB_HEIGHT_MM} x {PCB_THICKNESS_MM} mm, "
          f"{n_drams} DRAMs, {n_front + n_back + n_bulk} passives "
          f"({n_front} front, {n_back + n_bulk} back), all library-linked")

    # 8) Preview
    if write_preview:
        try:
            from render_preview import render_preview
            png = os.path.splitext(output_path)[0] + ".png"
            render_preview(output_path, png,
                           width=1800, height=900, view="isometric")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"[DDR5_RDIMM] preview render failed: {e}\n")

    if close_doc:
        # Close library docs first so the cache doesn't leak into
        # subsequent test runs.
        _lib_close_all()
        for d in list(FreeCAD.listDocuments().values()):
            try:
                FreeCAD.closeDocument(d.Name)
            except Exception:
                pass

    print(f"[DDR5_RDIMM] wrote {output_path} in {time.time()-t0:.1f}s")
    return output_path


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    build()

