"""OSFP front-panel I/O sub-assembly for the GPU HyperCard.

Adds 2x OSFP lanes to a GPU board:

  * 2x OSFP SMT connectors  (soldered to PCB, 2 alignment legs through-PCB)
  * 2x OSFP cages           (24 EMI ground legs through-PCB, EMI fingers
                             protrude slightly past the faceplate)
  * 2x OSFP transceivers    (pluggable, slide into the cages)

The source ``.FCStd`` files live in ``docs/``:

  * ``docs/OSFP_SMT_CONNECTOR.FCStd``  -- one ``Solid`` Part::Feature
  * ``docs/OSFP_CAGE.FCStd``           -- one ``Solid`` Part::Feature
  * ``docs/OSFP_TRANSCEIVER.FCStd``    -- an Assembly with a ``LinkGroup``
                                          combining 17 solids (housing,
                                          pull tab, MPO collars, ...)

This module follows AGENTS.md section 2.5:

  * Every dimension is driven by a spreadsheet alias (``OSFP_Params``)
    -- the user can drag-tweak the lane pitch / faceplate offset / EMI
    protrusion / per-part Z baseline in the GUI and ``Ctrl+Shift+R``.
  * Each repeated part is instanced as a separate ``App::Link`` to a
    single hidden ``Part::Feature`` prototype (the BRep lives ONCE in
    the document).
  * The sub-assembly is wrapped in an ``App::Part`` container hierarchy
    under the top-level ``Assembly::AssemblyObject``.

Source frame -> world frame
---------------------------
The three OSFP source models share a common orientation::

    src-X = lateral (across the cage width)
    src-Y = vertical (PCB normal; body fills src-Y in [body_bottom, top])
    src-Z = long axis (transceiver insertion axis; +Z = out the front)

The GPU HyperCard board is 300 mm wide x 118 mm tall after re-orient,
with the PCIe gold-finger edge on the LONG bottom edge (world Y=ymin)
and the PCB normal along world +Z. The I/O faceplate (the PCISIG
bracket that bolts to the chassis rear panel) is the LEFT SHORT edge
(world X=xmin) -- on a PCIe card, the bracket end is co-located with
the start of the PCIe contacts (B1/A1, the x1 lobe in our gold-finger
layout sits at X=[-28.52,-18.32], i.e. the LEFT side). A technician
plugging in an optical cable reaches the cages by approaching the
LEFT short edge from OUTSIDE the chassis, so cages MUST exit in the
world -X direction.

The source -> world basis transformation is the right-handed rotation
``R_z(-90 deg) * R_x(+90 deg)``::

    src-X (lateral)  -> world -Y
    src-Y (up)       -> world +Z
    src-Z (out front)-> world -X

The src-X -> world-(-Y) mapping is a lateral mirror of the source
geometry. For bilaterally-symmetric features (the cage's left/right
EMI fingers, the SMT connector's two symmetric alignment pegs) this
is invisible. We accept it as the unique proper-orthogonal way to
land src-Z on world-(-X) without flipping the part upside-down.

Per-part Z baselines (mating heights)
-------------------------------------
The cage and SMT connector both seat on the PCB top (their body
bottoms at world-Z = pcb_top_z). The TRANSCEIVER, however, is NOT
seated on either the PCB or the cage cavity floor -- it is supported
by its **PCB card edge plugged INTO the SMT socket slot**. So the
transceiver's Z translation is computed by:

    1. Find the SMT socket slot center in source coords (src-Y = 0
       for this part; see ``SMT_SLOT_SRC_Y``).
    2. Find the transceiver's PCB card edge mid-Y in source coords
       (src-Y = +0.425 = (0 + 0.85) / 2; see ``XCV_CARD_SRC_Y``).
    3. Set transceiver_z_world so that those two land at the same
       world Z:

           transceiver_z_world = smt_z_world + smt_slot_src_y
                                - xcv_card_src_y + xcv_cavity_lift

This guarantees the transceiver's card edge mates inside the SMT
socket. The source bbox values were probed with /tmp/probe_osfp_z.py
(slicing each .FCStd along the long axis at multiple depths).

Per-part Z baselines (PCB-mate plane)
-------------------------------------
Each source model uses a different src-Y datum for its "PCB top mate
plane" -- the flat surface that sits ON the PCB. We probed each:

  * **Cage**:        body bottom at src-Y = -7.0  (legs from -7.0 to -9.85)
  * **SMT conn**:    body bottom at src-Y = -4.5  (legs from -4.5 to -6.10)
  * **Transceiver**: body bottom at src-Y = +0.5  (sits on cage cavity floor)

The per-part Z translation is computed as::

    <part>_z_world = pcb_top_z - <part>_body_bottom_src_y

So the part's body flat-bottom lands AT pcb_top_z; everything below
src-Y = body_bottom is a leg / peg that goes through the PCB drill
holes.
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import FreeCAD
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")

# Per-part layout (projects/osfp/inputs/) with legacy docs/ fallback --
# see AGENTS.md section 19.
import project_paths
DEFAULT_CAGE_SRC        = project_paths.input_path("osfp", "OSFP_CAGE.FCStd")
DEFAULT_SMT_CONN_SRC    = project_paths.input_path("osfp", "OSFP_SMT_CONNECTOR.FCStd")
DEFAULT_TRANSCEIVER_SRC = project_paths.input_path("osfp", "OSFP_TRANSCEIVER.FCStd")

# Quad (1x4) OSFP cage. Probed source frame is IDENTICAL to the single
# OSFP_CAGE.FCStd (src-X = lateral width, src-Y = vertical with body
# flat-bottom at src-Y = -7.0 and EMI legs from -7.0 down to -9.85,
# src-Z = transceiver insertion axis). The only differences vs the
# single cage are the width (94.20 mm vs 25.08 mm: 4 ports stacked
# along src-X) and that there is exactly ONE cage centered on the
# faceplate (no lane pitch). So it reuses the SAME source->world
# rotation and the SAME body-bottom-on-PCB Z math.
DEFAULT_QUAD_CAGE_SRC   = project_paths.input_path(
    "osfp", "QUAD_OSFP_CAGE_c-2315853-4-b.stp.FCStd")
_QUAD_CAGE_WIDTH_Y      = 94.20   # src-X span -> world Y span (4 ports)
_QUAD_CAGE_DEPTH_X      = 91.46   # src-Z span -> world X span (insertion depth)
QUAD_CAGE_FRONT_LOCAL_Z = 0.0     # src-Z of quad cage foremost vertex (EMI tip)
DEFAULT_QUAD_CAGE_LEG_PROBE_Y = -8.5  # deep in leg-only region (-7.0..-9.85)

# ---- Source-bbox / body-bottom constants (probed from docs/*.FCStd) ----
_CAGE_WIDTH_Y  = 25.08    # src-X span of OSFP_CAGE.FCStd  -> world Y span
_CAGE_DEPTH_X  = 91.66    # src-Z span of OSFP_CAGE.FCStd  -> world X span

CAGE_BODY_BOTTOM_SRC_Y = -7.0   # cage body flat bottom (sits on PCB top)
SMT_BODY_BOTTOM_SRC_Y  = -4.5   # SMT connector body bottom

# Source-frame mating reference points (probed with /tmp/probe_osfp_z.py):
SMT_SLOT_SRC_Y         = 0.0    # SMT card-edge socket slot center (src-Y)
XCV_CARD_SRC_Y         = 0.425  # transceiver PCB card-edge mid-Y (src-Y)
                                # card thickness = 0.85 mm in src-Y [0, 0.85]

# Source-bbox geometric reference points used in placement expressions.
CAGE_FRONT_LOCAL_Z = +0.20      # src-Z of cage's foremost vertex (EMI tip)
XCV_BACK_LOCAL_Z   = -11.19     # src-Z of transceiver's rear contact tip

# Default values mirrored in _add_spreadsheet (also used by
# cage_reservation_rect and osfp_pcb_drill_positions).
DEFAULT_LANE_PITCH_Y          = 30.0
DEFAULT_EMI_PROTRUSION        = 1.0
DEFAULT_SMT_BACK_OFFSET       = 76.0
DEFAULT_TRANSCEIVER_BEYOND_FACE = 75.0

# Through-hole drill parameters
DEFAULT_HOLE_CLEARANCE     = 0.15
DEFAULT_CAGE_LEG_PROBE_Y   = -8.0   # deep in leg-only region (between -7 and -9.85)
DEFAULT_SMT_LEG_PROBE_Y    = -5.5   # deep in alignment-leg region


# ----------------------------------------------------------------------
#  source -> world rotation (composed of axis rotations; det = +1)
# ----------------------------------------------------------------------
def _src_to_world_rotation() -> FreeCAD.Rotation:
    """Build the source->world rotation as a composition of two simple
    axis rotations: ``R_z(-90 deg) * R_x(+90 deg)``.

    Effect (verified):
      * src-X -> world -Y    (lateral mirror -- proper rotation requires this)
      * src-Y -> world +Z    (PCB normal up, cage body upright)
      * src-Z -> world -X    (long axis points OUT through the LEFT
                              faceplate, which is the PCISIG bracket end
                              that bolts to the chassis rear panel)

    Determinant = +1 (proper rotation, no reflection). NEVER build the
    src->world rotation as a raw 3x3 matrix -- if its det is -1 the
    Placement silently drops the reflection part and you get a
    different rotation than intended.
    """
    rx = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0)
    rz = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), -90.0)
    return rz.multiply(rx)


# ----------------------------------------------------------------------
#  Reservation rectangle (SMT placer keep-out, called BEFORE _place_components)
# ----------------------------------------------------------------------
def cage_reservation_rect(*, board_xmin: float, board_ymid: float,
                          lane_pitch_y: float = DEFAULT_LANE_PITCH_Y,
                          pad: float = 2.0,
                          include_transceiver_extent: bool = False
                          ) -> Tuple[float, float, float, float]:
    """Return ``(xmin, ymin, xmax, ymax)`` world-frame rectangle to
    reserve in the SMT placer so no procedurally-placed discrete
    components land where the OSFP cages / SMT connectors will sit.

    OSFP cages exit out the LEFT short edge (world -X), so the keep-out
    is anchored at ``board_xmin`` and extends INWARD by the cage depth.
    """
    half_cage = _CAGE_WIDTH_Y / 2.0
    lane_a_y = board_ymid - lane_pitch_y / 2.0
    lane_b_y = board_ymid + lane_pitch_y / 2.0
    ymin = lane_a_y - half_cage - pad
    ymax = lane_b_y + half_cage + pad
    xmin = board_xmin - DEFAULT_EMI_PROTRUSION - pad
    xmax = board_xmin + _CAGE_DEPTH_X + pad
    if include_transceiver_extent:
        xmin = board_xmin - DEFAULT_TRANSCEIVER_BEYOND_FACE
    return (xmin, ymin, xmax, ymax)


# ----------------------------------------------------------------------
#  Extract through-hole positions from a source .FCStd
# ----------------------------------------------------------------------
def extract_through_holes(src_path: str, src_obj_name: str,
                          *, cut_y: float,
                          max_size_mm: float = 5.0,
                          clearance: float = DEFAULT_HOLE_CLEARANCE
                          ) -> List[Tuple[float, float, float]]:
    """Open ``src_path``, slice the named object at ``src-Y = cut_y``
    (well below the body's PCB-mate plane, in the leg-only region),
    and return ``[(src_x, src_z, hole_diameter_mm), ...]``.

    Small = ``bbox.XLength < max_size_mm AND bbox.ZLength < max_size_mm``.
    This filters OUT the body outline and keeps only individual legs.
    """
    d = FreeCAD.openDocument(src_path)
    try:
        obj = d.getObject(src_obj_name)
        if obj is None:
            for o in d.Objects:
                shp = getattr(o, "Shape", None)
                if shp is not None and len(getattr(shp, "Solids", [])) > 0:
                    obj = o
                    break
        if obj is None:
            raise RuntimeError(f"No usable solid in {src_path}")
        shape = obj.Shape.copy()
        shape.transformShape(obj.Placement.toMatrix())
        slices = shape.slice(FreeCAD.Vector(0, 1, 0), cut_y)
        legs: List[Tuple[float, float, float]] = []
        for s in slices:
            for w in s.Wires:
                wb = w.BoundBox
                if wb.XLength < max_size_mm and wb.ZLength < max_size_mm:
                    cx = (wb.XMin + wb.XMax) / 2.0
                    cz = (wb.ZMin + wb.ZMax) / 2.0
                    diam = max(wb.XLength, wb.ZLength) + clearance * 2.0
                    legs.append((cx, cz, diam))
        return legs
    finally:
        FreeCAD.closeDocument(d.Name)


def osfp_pcb_drill_positions(*, board_xmin: float, board_ymid: float,
                              lane_pitch_y: float = DEFAULT_LANE_PITCH_Y,
                              emi_protrusion: float = DEFAULT_EMI_PROTRUSION,
                              smt_back_offset: float = DEFAULT_SMT_BACK_OFFSET,
                              cage_src: str = DEFAULT_CAGE_SRC,
                              smt_conn_src: str = DEFAULT_SMT_CONN_SRC,
                              ) -> List[Tuple[float, float, float]]:
    """Return all PCB through-hole world positions ``(x, y, diameter)``
    for both OSFP lanes (cage legs + SMT connector alignment pegs).

    With the -X-out faceplate convention (src-Z -> world-X, src-X ->
    world-Y), the per-leg transformation from source coords to world
    coords is::

        world_x = -src_z + <part>_x_world
        world_y = -src_x + lane_y
    """

    cage_legs = extract_through_holes(cage_src, "Solid",
                                      cut_y=DEFAULT_CAGE_LEG_PROBE_Y)
    smt_pegs  = extract_through_holes(smt_conn_src, "Solid",
                                      cut_y=DEFAULT_SMT_LEG_PROBE_Y)

    # X origin of each part type's local frame in world coords
    # (mirrors the derived cage_x_world / smt_x_world expressions).
    cage_x_world = board_xmin - emi_protrusion + CAGE_FRONT_LOCAL_Z
    smt_x_world  = board_xmin + smt_back_offset

    lane_a_y = board_ymid - lane_pitch_y / 2.0
    lane_b_y = board_ymid + lane_pitch_y / 2.0

    holes: List[Tuple[float, float, float]] = []
    for lane_y in (lane_a_y, lane_b_y):
        for sx, sz, diam in cage_legs:
            wx = -sz + cage_x_world
            wy = -sx + lane_y
            holes.append((wx, wy, diam))
        for sx, sz, diam in smt_pegs:
            wx = -sz + smt_x_world
            wy = -sx + lane_y
            holes.append((wx, wy, diam))
    return holes


def drill_pcb_holes(pcb_shape: Part.Shape,
                    holes: List[Tuple[float, float, float]],
                    *, top_z: float, bottom_z: float,
                    extra_margin: float = 0.5) -> Part.Shape:
    """Cut cylindrical through-holes from ``pcb_shape``. Each hole is
    ``(world_x, world_y, diameter_mm)``. Returns the modified shape."""
    if not holes:
        return pcb_shape
    cutters = []
    z_lo = bottom_z - extra_margin
    height = (top_z - bottom_z) + 2.0 * extra_margin
    for x, y, d in holes:
        c = Part.makeCylinder(d / 2.0,
                              height,
                              FreeCAD.Vector(x, y, z_lo),
                              FreeCAD.Vector(0, 0, 1))
        cutters.append(c)
    cut_compound = Part.makeCompound(cutters)
    return pcb_shape.cut(cut_compound)


# ----------------------------------------------------------------------
#  Spreadsheet (every OSFP dimension lives here -- AGENTS.md Rule 1)
# ----------------------------------------------------------------------
def _add_spreadsheet(asm_doc, *, board_xmin: float, board_top_z: float,
                     board_ymid: float) -> object:
    """Add an ``OSFP_Params`` spreadsheet with every dimension that
    drives the 2-lane front-panel I/O placement."""
    ss = asm_doc.addObject("Spreadsheet::Sheet", "OSFP_Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias: str, val: str, desc: str) -> None:
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    # --- Faceplate (default = LEFT short edge of PCB, the PCISIG bracket) ---
    P("face_x",          f"{board_xmin:.3f}",
      "World X of the faceplate plane (cages exit in -X direction)")
    P("emi_protrusion",  f"{DEFAULT_EMI_PROTRUSION}",
      "mm the cage EMI fingers extend BEYOND the faceplate")
    P("pcb_top_z",       f"{board_top_z:.3f}",
      "World Z of the PCB top surface (constant from board)")

    # --- Lane geometry ---
    P("center_y",        f"{board_ymid:.3f}",
      "World Y centerline of the OSFP pair")
    P("lane_pitch_y",    f"{DEFAULT_LANE_PITCH_Y}",
      "Y distance (mm) between the two OSFP lane centers")
    P("lane_a_y",        "=center_y - lane_pitch_y/2",
      "Derived: world Y of lane A center")
    P("lane_b_y",        "=center_y + lane_pitch_y/2",
      "Derived: world Y of lane B center")

    # --- SMT connector position + transceiver insertion ---
    P("smt_back_offset", f"{DEFAULT_SMT_BACK_OFFSET}",
      "X distance INBOARD from face where SMT connector front sits")
    P("withdraw_offset", "0.0",
      "mm the transceiver is pulled OUT from fully-mated (0 = mated)")

    # --- Source-frame constants (NOT design dims; from .FCStd bboxes) ---
    P("cage_front_local_z", f"{CAGE_FRONT_LOCAL_Z}",
      "src-Z of cage front face vertex (from OSFP_CAGE.FCStd bbox)")
    P("xcv_back_local_z",   f"{XCV_BACK_LOCAL_Z}",
      "src-Z of transceiver back tip (from OSFP_TRANSCEIVER.FCStd)")

    # --- Per-part PCB-mate plane (src-Y where body bottom sits on PCB) ---
    P("cage_body_bottom_src_y", f"{CAGE_BODY_BOTTOM_SRC_Y}",
      "src-Y where cage body bottom sits on PCB top")
    P("smt_body_bottom_src_y",  f"{SMT_BODY_BOTTOM_SRC_Y}",
      "src-Y where SMT connector body bottom sits on PCB top")

    # --- Transceiver-to-SMT mating (card edge in source frames) ---
    P("smt_slot_src_y",  f"{SMT_SLOT_SRC_Y}",
      "src-Y center of SMT card-edge socket slot (probed)")
    P("xcv_card_src_y",  f"{XCV_CARD_SRC_Y}",
      "src-Y mid-thickness of transceiver PCB card edge (probed)")
    P("xcv_cavity_lift",     "0.0",
      "Extra mm to nudge transceiver Z (mate tune; +up)")

    # --- Derived placement targets X (where each Link's origin sits) ---
    P("cage_x_world",       "=face_x - emi_protrusion + cage_front_local_z",
      "Derived: world X of cage origin (src-Z=0 maps here)")
    P("smt_x_world",        "=face_x + smt_back_offset",
      "Derived: world X of SMT connector origin (src-Z=0 maps here)")
    P("transceiver_x_world",
      "=smt_x_world + xcv_back_local_z - withdraw_offset",
      "Derived: world X of transceiver origin (back tip mates at SMT)")

    # --- Derived placement targets Z (per-part Z translation) ---
    P("cage_z_world",       "=pcb_top_z - cage_body_bottom_src_y",
      "Derived: world Z translation of cage origin (body on PCB top)")
    P("smt_z_world",        "=pcb_top_z - smt_body_bottom_src_y",
      "Derived: world Z translation of SMT origin (body on PCB top)")
    # Transceiver Z is NOT computed from cage cavity floor (the source
    # models are inconsistent there). It is computed so that the
    # transceiver's PCB card edge lands exactly inside the SMT card-
    # edge socket slot. This is the explicit mating constraint:
    #     card_edge_world_z = smt_slot_world_z
    #     xcv_card_src_y + xcv_z_world = smt_slot_src_y + smt_z_world
    # -> xcv_z_world = smt_z_world + smt_slot_src_y - xcv_card_src_y
    P("transceiver_z_world",
      "=smt_z_world + smt_slot_src_y - xcv_card_src_y + xcv_cavity_lift",
      "Derived: world Z translation s.t. transceiver card edge mates "
      "inside the SMT socket slot")

    ss.recompute()
    return ss


# ----------------------------------------------------------------------
#  Source-doc -> local prototype (copies the Shape, closes source)
# ----------------------------------------------------------------------
def _copy_source_to_prototype(asm_doc, src_path: str, *, src_obj_name: str,
                              proto_name: str) -> object:
    src_doc = FreeCAD.openDocument(src_path)
    try:
        src_obj = src_doc.getObject(src_obj_name)
        if src_obj is None:
            for o in src_doc.Objects:
                shp = getattr(o, "Shape", None)
                if shp is not None and len(getattr(shp, "Solids", [])) > 0:
                    src_obj = o
                    break
        if src_obj is None:
            raise RuntimeError(
                f"No usable source object in {src_path!r} "
                f"(looked for {src_obj_name!r})"
            )
        shape = src_obj.Shape.copy()
        shape.transformShape(src_obj.Placement.toMatrix())
    finally:
        FreeCAD.closeDocument(src_doc.Name)

    proto = asm_doc.addObject("Part::Feature", proto_name)
    proto.Shape = shape
    proto.Visibility = False
    return proto


# ----------------------------------------------------------------------
#  One App::Link per lane, with Placement bound to OSFP_Params aliases
# ----------------------------------------------------------------------
def _make_lane_link(asm_doc, *, name: str, proto, rot: FreeCAD.Rotation,
                    expr_x: str, expr_y: str, expr_z: str) -> object:
    link = asm_doc.addObject("App::Link", name)
    link.LinkedObject = proto
    link.ShowElement = False
    plc = FreeCAD.Placement()
    plc.Rotation = rot
    plc.Base = FreeCAD.Vector(0, 0, 0)
    link.Placement = plc
    link.setExpression("Placement.Base.x", expr_x)
    link.setExpression("Placement.Base.y", expr_y)
    link.setExpression("Placement.Base.z", expr_z)
    return link


def add_osfp_pair(asm_doc, *, board_xmin: float, board_top_z: float,
                  board_ymid: float,
                  cage_src: str = DEFAULT_CAGE_SRC,
                  smt_conn_src: str = DEFAULT_SMT_CONN_SRC,
                  transceiver_src: str = DEFAULT_TRANSCEIVER_SRC,
                  ) -> Dict[str, object]:
    """Build the 2-lane OSFP front-panel I/O sub-assembly."""
    ss = _add_spreadsheet(asm_doc,
                          board_xmin=board_xmin,
                          board_top_z=board_top_z,
                          board_ymid=board_ymid)

    proto_conn = _copy_source_to_prototype(
        asm_doc, smt_conn_src,
        src_obj_name="Solid",
        proto_name="Proto_OSFP_SMT_Connector",
    )
    proto_cage = _copy_source_to_prototype(
        asm_doc, cage_src,
        src_obj_name="Solid",
        proto_name="Proto_OSFP_Cage",
    )
    proto_xcv  = _copy_source_to_prototype(
        asm_doc, transceiver_src,
        src_obj_name="LinkGroup",
        proto_name="Proto_OSFP_Transceiver",
    )

    rot = _src_to_world_rotation()

    lanes: Dict[str, list] = {}
    for lane_id, y_expr in (("A", "OSFP_Params.lane_a_y"),
                            ("B", "OSFP_Params.lane_b_y")):

        link_conn = _make_lane_link(
            asm_doc, name=f"OSFP_SMT_Connector_{lane_id}",
            proto=proto_conn, rot=rot,
            expr_x="OSFP_Params.smt_x_world",
            expr_y=y_expr,
            expr_z="OSFP_Params.smt_z_world",
        )
        link_cage = _make_lane_link(
            asm_doc, name=f"OSFP_Cage_{lane_id}",
            proto=proto_cage, rot=rot,
            expr_x="OSFP_Params.cage_x_world",
            expr_y=y_expr,
            expr_z="OSFP_Params.cage_z_world",
        )
        link_xcv  = _make_lane_link(
            asm_doc, name=f"OSFP_Transceiver_{lane_id}",
            proto=proto_xcv, rot=rot,
            expr_x="OSFP_Params.transceiver_x_world",
            expr_y=y_expr,
            expr_z="OSFP_Params.transceiver_z_world",
        )
        lanes[lane_id] = [link_conn, link_cage, link_xcv]

    asm_doc.recompute()
    return {
        "spreadsheet": ss,
        "protos": {
            "Proto_OSFP_SMT_Connector": proto_conn,
            "Proto_OSFP_Cage":          proto_cage,
            "Proto_OSFP_Transceiver":   proto_xcv,
        },
        "lanes": lanes,
    }


# ======================================================================
#  QUAD (1x4) OSFP cage -- cage only (no SMT connectors / transceivers)
# ======================================================================
def quad_cage_reservation_rect(*, board_xmin: float, center_y: float,
                               pad: float = 2.0
                               ) -> Tuple[float, float, float, float]:
    """World-frame keep-out rectangle for the single quad OSFP cage.

    The quad cage exits the LEFT short edge (world -X) and stacks its 4
    ports along world Y (94.2 mm tall), centered on ``center_y``. It
    extends inboard by the cage depth from the faceplate. Reserve this
    on BOTH PCB sides BEFORE _place_components so no discrete lands
    under the cage."""
    half = _QUAD_CAGE_WIDTH_Y / 2.0
    ymin = center_y - half - pad
    ymax = center_y + half + pad
    xmin = board_xmin - DEFAULT_EMI_PROTRUSION - pad
    xmax = board_xmin + _QUAD_CAGE_DEPTH_X + pad
    return (xmin, ymin, xmax, ymax)


def quad_cage_pcb_drill_positions(*, board_xmin: float, center_y: float,
                                  emi_protrusion: float = DEFAULT_EMI_PROTRUSION,
                                  quad_cage_src: str = DEFAULT_QUAD_CAGE_SRC,
                                  ) -> List[Tuple[float, float, float]]:
    """Through-hole world positions ``(x, y, diameter)`` for the quad
    cage's EMI ground legs. Same per-leg transform as the single cage::

        world_x = -src_z + cage_x_world
        world_y = -src_x + center_y
    """
    cage_legs = extract_through_holes(
        quad_cage_src, "Solid", cut_y=DEFAULT_QUAD_CAGE_LEG_PROBE_Y)
    cage_x_world = board_xmin - emi_protrusion + QUAD_CAGE_FRONT_LOCAL_Z
    holes: List[Tuple[float, float, float]] = []
    for sx, sz, diam in cage_legs:
        holes.append((-sz + cage_x_world, -sx + center_y, diam))
    return holes


def _add_quad_spreadsheet(asm_doc, *, board_xmin: float, board_top_z: float,
                          center_y: float) -> object:
    """``OSFP_Params`` spreadsheet for the single quad cage. Every
    placement coordinate is an aliased row (AGENTS.md Rule 1)."""
    ss = asm_doc.addObject("Spreadsheet::Sheet", "OSFP_Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias: str, val: str, desc: str) -> None:
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    P("face_x",         f"{board_xmin:.3f}",
      "World X of the faceplate plane (cage exits in -X direction)")
    P("emi_protrusion", f"{DEFAULT_EMI_PROTRUSION}",
      "mm the cage EMI fingers extend BEYOND the faceplate")
    P("pcb_top_z",      f"{board_top_z:.3f}",
      "World Z of the PCB top surface")
    P("center_y",       f"{center_y:.3f}",
      "World Y centerline of the quad cage (4 ports stacked along Y)")
    # Source-frame constants (NOT design dims; from the .FCStd bbox)
    P("cage_front_local_z",     f"{QUAD_CAGE_FRONT_LOCAL_Z}",
      "src-Z of quad cage front face vertex")
    P("cage_body_bottom_src_y", f"{CAGE_BODY_BOTTOM_SRC_Y}",
      "src-Y where cage body flat bottom sits on PCB top")
    # Derived placement targets (the Link origin lands here)
    P("cage_x_world", "=face_x - emi_protrusion + cage_front_local_z",
      "Derived: world X of cage origin (src-Z=0 maps here)")
    P("cage_z_world", "=pcb_top_z - cage_body_bottom_src_y",
      "Derived: world Z translation of cage origin (body on PCB top)")
    ss.recompute()
    return ss


def add_osfp_quad_cage(asm_doc, *, board_xmin: float, board_top_z: float,
                       center_y: float,
                       quad_cage_src: str = DEFAULT_QUAD_CAGE_SRC,
                       ) -> Dict[str, object]:
    """Mount a SINGLE quad (1x4) OSFP cage on the faceplate -- cage
    only, no SMT connectors or transceivers.

    Returns a dict shaped like ``add_osfp_pair`` (``spreadsheet`` /
    ``protos`` / ``lanes``) so ``build_gpu_hypercard._build_hierarchy``
    can consume it unchanged. The single cage is exposed as one "lane"
    keyed ``"QuadCage"``.
    """
    ss = _add_quad_spreadsheet(asm_doc,
                               board_xmin=board_xmin,
                               board_top_z=board_top_z,
                               center_y=center_y)

    proto_cage = _copy_source_to_prototype(
        asm_doc, quad_cage_src,
        src_obj_name="Solid",
        proto_name="Proto_OSFP_Quad_Cage",
    )
    rot = _src_to_world_rotation()
    link_cage = _make_lane_link(
        asm_doc, name="OSFP_Quad_Cage",
        proto=proto_cage, rot=rot,
        expr_x="OSFP_Params.cage_x_world",
        expr_y="OSFP_Params.center_y",
        expr_z="OSFP_Params.cage_z_world",
    )

    asm_doc.recompute()
    return {
        "spreadsheet": ss,
        "protos": {"Proto_OSFP_Quad_Cage": proto_cage},
        "lanes": {"QuadCage": [link_cage]},
    }



