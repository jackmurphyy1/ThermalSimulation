"""DDR5 RDIMM socket sub-assembly for the GPU HyperCard.

Adds N DDR5 RDIMM sockets (default 2) on the top of the PCB,
typically above the FPGA (which acts as the memory controller).

The source ``.FCStd`` file lives in ``docs/DDR5_SOCKET.FCStd`` -- it
exposes a single ``Solid`` ``Part::Feature`` of an SMT-mount DDR5
socket. The socket has no through-PCB legs; it solders to surface
pads on the PCB top.

Source frame -> world frame
---------------------------
Source bbox (probed; the source models a VERTICAL DDR5 socket):

    src-X = vertical / height       (span [-2.60, +20.22] -> 22.82 mm tall)
                                    body bottom (PCB-mate pad pegs) at
                                    src-X = -2.60; socket housing top at
                                    src-X = +20.22.
    src-Y = DIMM long axis          (span [-71.72, +71.72] -> 143.44 mm)
    src-Z = housing width / pitch   (span [-3.15, +3.15]  -> 6.30 mm)

NOTE: the WIDEST face of the source (669 mm^2 at src-Z=-3.05) is NOT
the PCB-mate bottom -- it's the long flat BACK panel of the housing.
For a vertical DIMM socket the actual PCB-mate plane is at the
src-X = -2.60 end (where the small SMT solder-pad feet sit). A
"face-area-largest" heuristic gives the wrong answer here; the
height vs. footprint must be inferred from the dimensions
(143 x 6.30 mm footprint, 22.82 mm tall = vertical socket).

We want the DIMM card slot to open UP (world +Z) so a stick of DDR5
stands up out of the socket. So::

    src-X (height)         -> world +Z
    src-Y (DIMM long axis) -> world +X
    src-Z (pitch axis)     -> world +Y

This is the rotation ``R_z(-90 deg) * R_y(-90 deg)`` (det = +1, all
three basis vectors land on positive world axes -- no reflection,
no mirror).

The socket body bottom (src-X = -2.60) is placed at world-Z =
pcb_top_z, so the SMT pads on the bottom sit flush on the PCB top.
The socket housing then extends UP to world-Z = pcb_top_z + 22.82.

AGENTS.md compliance
--------------------
* Every dimension is driven by a spreadsheet alias (``DDR_Params``).
* Each socket instance is an ``App::Link`` to a single hidden
  ``Part::Feature`` prototype (the BRep lives ONCE in the doc).
* The sub-assembly nests under an ``App::Part`` container
  (``DDR_RAM``) under the top-level assembly.
"""

from __future__ import annotations

import os
from typing import Dict, List, Tuple

import FreeCAD
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")

# Per-part layout (projects/ddr5_rdimm/inputs/) with legacy docs/
# fallback -- see AGENTS.md section 19. The DDR5 socket is an input
# asset of the ddr5_rdimm part family.
import project_paths
DEFAULT_DDR_SRC = project_paths.input_path("ddr5_rdimm", "DDR5_SOCKET.FCStd")

# ---- Source-bbox constants (probed from docs/DDR5_SOCKET.FCStd) ----
# Vertical DDR5 socket: src-X is the HEIGHT axis (NOT src-Z).
DDR_SRC_HEIGHT_X   = 22.82   # src-X span (height above PCB)
DDR_SRC_LENGTH_Y   = 143.44  # src-Y span (DIMM long axis)
DDR_SRC_WIDTH_Z    = 6.30    # src-Z span (housing width / pitch axis)
DDR_BODY_BOTTOM_SRC_X = -2.60  # src-X where SMT body bottom sits on PCB top

# After rotation src-Z -> world +Y, the socket Y extent around its
# Placement.Base.y is symmetric: [base_y - 3.15, base_y + 3.15] = 6.30 mm.

# Default placement values (mirror in _add_spreadsheet)
DEFAULT_DDR_COUNT       = 2
DEFAULT_DDR_PITCH_Y     = 10.0   # legacy uniform pitch (only used when
                                 # ``placements`` is NOT given).
DEFAULT_DDR_FIRST_Y     = 32.0   # legacy first-Y (only used when
                                 # ``placements`` is NOT given).
DEFAULT_DDR_CX          = 126.0  # legacy uniform Cx (only used when
                                 # ``placements`` is NOT given).

# New layout (since the quad OSFP cage occupies the left short edge):
# one socket ABOVE the GPU near the +Y top edge, one socket BELOW the
# GPU near the -Y PCIe edge. Both sockets are 143.44 mm long on X.
#
# CRITICAL: the GPU HyperCard PCB is NOT a rectangle. Probed board
# Y-extent vs X (top face of docs/GPU HyperCard PCB.FCStd, re-oriented):
#     X in [54, 70]   ->  board Y in [-40 .. +66]   (PCIe bracket step)
#     X in [80, 170]  ->  board Y in [-26.5 .. +75]
#     X in [170, 227] ->  board Y in [-26.5 .. +77.5]
# A socket centered at X=126 spans X[54.3, 197.7]; its LEFT end lands in
# the X<70 step where the board only reaches +66 / -40, so the old
# (126, +-) placement left ~half the socket overhanging the cut-out.
#
# FIX: push the sockets BACK (+X) so the whole 143.44 mm body sits in
# the full-height X[82, 226] region, and pull them IN (toward the GPU
# in Y) so they clear the irregular board edges. Socket center X=154
# -> X[82.3, 225.7] (1.3 mm inside the right board edge at 227). Top
# socket Y=+71 -> Y[+67.85, +74.15] (0.85 mm under the +75 top edge).
# Bottom socket Y=-16.5 -> Y[-19.65, -13.35]: the board BOTTOM edge
# steps UP to only -20.5 around X=82 (a side notch), so the earlier
# Y=-25 / -22.5 left the socket's left end hanging over that notch.
# -16.5 keeps the bottom-left corner 0.85 mm inside the -20.5 step and
# still clears MI350's bottom (-9.02) by 4.3 mm. BOTH positions are
# corner-containment-verified against the real (non-rectangular) PCB
# outline -- see interference_audit's overhang check (AGENTS.md 11.6).
DEFAULT_DDR_PLACEMENTS  = [
    (154.0, +71.0),    # socket 1 (top, near +Y edge, in full-height X)
    (154.0, -16.5),    # socket 2 (bottom, clears the -20.5 side notch)
]

# ----------------------------------------------------------------------
#  DDR5 RDIMM module (the actual memory stick plugged into the socket)
# ----------------------------------------------------------------------
# Default source -- the regenerated RDIMM package from build_ddr5_rdimm.py.
# Resolved via the per-part output layout (projects/ddr5_rdimm/output/)
# with legacy output/ fallback -- section 19.
DEFAULT_DDR_RDIMM_SRC = project_paths.find_existing(
    "DDR5_RDIMM_32GB_2Rx8.FCStd", parts=("ddr5_rdimm",))

# Source bbox of the RDIMM Assembly (probed from output/DDR5_RDIMM_32GB_2Rx8.FCStd).
# Source frame: long axis = src-X (PCB length), height = src-Y (gold-finger
# edge at src-Y=0, top of card at src-Y=+31.25), thickness = src-Z
# (DRAMs sit on both sides, ~-1.73 .. +2.67).
DDR_RDIMM_LEN_X    = 133.35   # mm DIMM length (src-X)
DDR_RDIMM_HEIGHT_Y = 31.25    # mm DIMM card height (src-Y, from gold-finger bottom)
DDR_RDIMM_THICK_Z  = 4.40     # mm DIMM thickness (src-Z, components both sides)

# Typical insertion depth of a DDR5 RDIMM into a vertical SMT socket.
# The socket housing is 22.82 mm tall internally; a fully-seated DDR5
# RDIMM bottoms its PCB edge ~3 mm above the PCB top surface (the inner
# contact ramp stops it there). So insert_depth ~= 22.82 - 3 = ~20 mm.
# An older 8 mm value left the stick visibly half-inserted (the gold-
# finger bottom floated 14.8 mm above the PCB instead of ~3 mm).
DEFAULT_DDR_DIMM_INSERT_DEPTH = 20.0

# ----------------------------------------------------------------------
#  source -> world rotation (composed of axis rotations; det = +1)
# ----------------------------------------------------------------------
def _src_to_world_rotation() -> FreeCAD.Rotation:
    """Build the source->world rotation ``R_z(-90 deg) * R_y(-90 deg)``.

    Effect (verified by hand on basis vectors):
      * src-X -> world +Z   (socket HEIGHT axis -- stands up)
      * src-Y -> world +X   (DIMM long axis lies along world X)
      * src-Z -> world +Y   (pitch axis: 2 sockets stacked along Y)

    All three basis vectors land on positive world axes -- no mirror,
    no reflection. Determinant = +1 (proper rotation).
    """
    ry = FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), -90.0)
    rz = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), -90.0)
    return rz.multiply(ry)


# ----------------------------------------------------------------------
#  Reservation rectangle (SMT placer keep-out, call BEFORE _place_components)
# ----------------------------------------------------------------------
def ddr_reservation_rect(*, base_cx: float = DEFAULT_DDR_CX,
                         first_y: float = DEFAULT_DDR_FIRST_Y,
                         pitch_y: float = DEFAULT_DDR_PITCH_Y,
                         count: int = DEFAULT_DDR_COUNT,
                         pad: float = 2.0
                         ) -> Tuple[float, float, float, float]:
    """Legacy single combined reservation rectangle for uniformly
    pitched sockets. New callers should prefer
    :func:`ddr_reservation_rects` (returns one rect per socket) so
    the keep-out doesn't span the whole vertical span of the PCB
    when sockets are placed far apart (one above + one below GPU).
    """
    socket_x_half = DDR_SRC_LENGTH_Y / 2.0   # 71.72
    socket_y_half = DDR_SRC_WIDTH_Z / 2.0    # 3.15
    xmin = base_cx - socket_x_half - pad
    xmax = base_cx + socket_x_half + pad
    y_lo_first = first_y - socket_y_half
    y_hi_last  = first_y + (count - 1) * pitch_y + socket_y_half
    ymin = y_lo_first - pad
    ymax = y_hi_last + pad
    return (xmin, ymin, xmax, ymax)


def ddr_reservation_rects(placements: List[Tuple[float, float]] = None,
                          *, pad: float = 2.0
                          ) -> List[Tuple[float, float, float, float]]:
    """Return one ``(xmin, ymin, xmax, ymax)`` rect per socket so the
    SMT placer can reserve only the socket footprints (NOT the band
    between two widely-separated sockets). The DIMM long axis lies
    along world +X (143.44 mm), the housing pitch along world +Y
    (6.30 mm), so each socket's rect is wide-and-thin."""
    if placements is None:
        placements = DEFAULT_DDR_PLACEMENTS
    socket_x_half = DDR_SRC_LENGTH_Y / 2.0   # 71.72
    socket_y_half = DDR_SRC_WIDTH_Z / 2.0    # 3.15
    out: List[Tuple[float, float, float, float]] = []
    for (cx, cy) in placements:
        out.append((cx - socket_x_half - pad,
                    cy - socket_y_half - pad,
                    cx + socket_x_half + pad,
                    cy + socket_y_half + pad))
    return out


# ----------------------------------------------------------------------
#  Source-doc -> local prototype (copies the Shape, closes source)
# ----------------------------------------------------------------------
def _copy_source_to_prototype(asm_doc, src_path: str, *,
                              proto_name: str = "Proto_DDR5_Socket") -> object:
    src_doc = FreeCAD.openDocument(src_path)
    try:
        src_obj = None
        for o in src_doc.Objects:
            shp = getattr(o, "Shape", None)
            if shp is not None and len(getattr(shp, "Solids", [])) > 0:
                src_obj = o
                break
        if src_obj is None:
            raise RuntimeError(f"No usable solid in {src_path!r}")
        shape = src_obj.Shape.copy()
        shape.transformShape(src_obj.Placement.toMatrix())
    finally:
        FreeCAD.closeDocument(src_doc.Name)

    proto = asm_doc.addObject("Part::Feature", proto_name)
    proto.Shape = shape
    proto.Visibility = False
    return proto


# ----------------------------------------------------------------------
#  Spreadsheet (every DDR placement coord lives here)
# ----------------------------------------------------------------------
def _add_spreadsheet(asm_doc, *, board_top_z: float,
                     placements: List[Tuple[float, float]]) -> object:
    """Add a ``DDR_Params`` spreadsheet with one ``(cx_i, y_i)`` pair
    per socket. Per-socket aliases let the user nudge each socket
    independently in the GUI (a uniform ``first_y + i*pitch`` row
    cannot express "one top + one bottom")."""
    ss = asm_doc.addObject("Spreadsheet::Sheet", "DDR_Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias: str, val: str, desc: str) -> None:
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    P("pcb_top_z",   f"{board_top_z:.3f}",
      "World Z of the PCB top surface (constant from board)")
    P("body_bot_x",  f"{DDR_BODY_BOTTOM_SRC_X}",
      "src-X of socket SMT body bottom (this end mates with PCB top)")
    # After rotation src-X -> world +Z, world_z = src_x + Base.z.
    # Want src_x = body_bot_x -> world_z = pcb_top_z.
    # -> Base.z = pcb_top_z - body_bot_x
    P("socket_z_world",  "=pcb_top_z - body_bot_x",
      "Derived: Placement.Base.z so SMT body bottom sits on PCB top")

    P("ddr_count",   f"{len(placements)}",
      "Number of DDR5 sockets (instances of the App::Link)")

    # Per-instance X and Y (so users can move each socket independently
    # in the GUI -- e.g. one above + one below the GPU).
    for i, (cx, cy) in enumerate(placements, start=1):
        P(f"cx{i}", f"{cx:.3f}",
          f"World X of socket #{i} Placement.Base.x (DIMM long-axis center)")
        P(f"y{i}",  f"{cy:.3f}",
          f"World Y of socket #{i} Placement.Base.y")

    ss.recompute()
    return ss


# ----------------------------------------------------------------------
#  Per-instance App::Link with Placement bound to spreadsheet aliases
# ----------------------------------------------------------------------
def _make_socket_link(asm_doc, *, name: str, proto,
                      rot: FreeCAD.Rotation,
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


def add_ddr_sockets(asm_doc, *, board_top_z: float,
                    count: int = DEFAULT_DDR_COUNT,
                    base_cx: float = DEFAULT_DDR_CX,
                    first_y: float = DEFAULT_DDR_FIRST_Y,
                    pitch_y: float = DEFAULT_DDR_PITCH_Y,
                    placements: List[Tuple[float, float]] = None,
                    ddr_src: str = DEFAULT_DDR_SRC,
                    ) -> Dict[str, object]:
    """Build the DDR5 socket sub-assembly. Returns a dict with the
    spreadsheet, prototype, and list of per-socket App::Link objects.

    If ``placements`` is given (a list of ``(cx, cy)`` world tuples)
    it overrides ``count`` / ``base_cx`` / ``first_y`` / ``pitch_y``
    and the spreadsheet gets one ``(cx_i, y_i)`` row per socket
    (so the user can move each socket independently in the GUI).
    Otherwise the legacy uniform-pitch math is used.
    """
    if placements is None:
        placements = [(base_cx, first_y + i * pitch_y) for i in range(count)]
    ss = _add_spreadsheet(asm_doc, board_top_z=board_top_z,
                          placements=placements)
    proto = _copy_source_to_prototype(asm_doc, ddr_src)

    rot = _src_to_world_rotation()
    sockets: List[object] = []
    for i in range(len(placements)):
        link = _make_socket_link(
            asm_doc, name=f"DDR5_Socket_{i+1}",
            proto=proto, rot=rot,
            expr_x=f"DDR_Params.cx{i+1}",
            expr_y=f"DDR_Params.y{i+1}",
            expr_z="DDR_Params.socket_z_world",
        )
        sockets.append(link)

    asm_doc.recompute()
    return {
        "spreadsheet": ss,
        "proto":       proto,
        "sockets":     sockets,
        "placements":  list(placements),
    }


# ----------------------------------------------------------------------
#  DDR5 RDIMM modules -- one cross-doc App::Link per socket
# ----------------------------------------------------------------------
def _rdimm_src_to_world_rotation() -> FreeCAD.Rotation:
    """Rotation that stands the RDIMM upright into a vertical socket,
    with its KEY NOTCH ALIGNED to the socket's keyed indentation.

    Source frame (RDIMM):
        src-X = PCB long axis (133.35 mm), key slot at src-X=69.225
                (offset to the RIGHT of midpoint 66.675, so the key sits
                 ~2.55 mm to the +X side of the DIMM center).
        src-Y = card height; src-Y=0 is the gold-finger bottom edge
        src-Z = card thickness (DRAMs both sides)

    The socket source carries its mating indentation 2.55 mm to the
    -X side of the socket center, so a naive R_x(+90) rotation lands
    the RDIMM key on the opposite side of the socket key -- i.e.
    rotated 180 deg about the vertical axis. Compose R_z(180) on top
    of R_x(+90) so the RDIMM key ends up on the same side as the
    socket indentation (det = +1, composition of axis rotations
    only -- AGENTS.md section 8.14b rule 3).

    World frame after rotation R_z(180) * R_x(+90):
        src-X -> world -X   (DIMM long axis flipped along board's long
                             X so the key notch lands on the socket
                             key side)
        src-Y -> world +Z   (DIMM stands vertically; gold-finger at
                             Base.z, top of card +31.25 above)
        src-Z -> world +Y   (DIMM thickness across the socket pitch
                             axis; the sign is geometrically irrelevant
                             -- the DIMM is roughly symmetric in src-Z)

    Verified by hand on basis vectors:
        (1,0,0) -> R_x: (1,0,0) -> R_z(180): (-1,0,0)   src-X -> -X
        (0,1,0) -> R_x: (0,0,1) -> R_z(180): ( 0,0,1)   src-Y -> +Z
        (0,0,1) -> R_x: (0,-1,0) -> R_z(180): (0,1,0)   src-Z -> +Y
    """
    rx = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0)
    rz = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 180.0)
    return rz.multiply(rx)


def _add_rdimm_params(ss, *, insert_depth: float) -> None:
    """Extend the existing ``DDR_Params`` spreadsheet with RDIMM-only
    aliases. The socket aliases must already be present (call
    ``_add_spreadsheet`` first).
    """
    # Find the next free row (B-column rows already used by socket params).
    # Walk until we hit an empty cell.
    r = 2
    while True:
        try:
            v = ss.get(f"A{r}")
        except Exception:
            break
        if v in (None, ""):
            break
        r += 1
    row = [r - 1]

    def P(alias: str, val: str, desc: str) -> None:
        row[0] += 1
        rr = row[0]
        ss.set(f"A{rr}", alias)
        ss.set(f"B{rr}", str(val))
        ss.set(f"C{rr}", desc)
        ss.setAlias(f"B{rr}", alias)

    P("dimm_len_x",       f"{DDR_RDIMM_LEN_X:.3f}",
      "DDR5 RDIMM PCB length (src-X span, mm)")
    P("dimm_long_half",   "=dimm_len_x / 2",
      "Derived: half DIMM length -- offset from Base.x to DIMM long-axis center")
    P("dimm_height_y",    f"{DDR_RDIMM_HEIGHT_Y:.3f}",
      "DDR5 RDIMM card height above gold-finger bottom (src-Y span, mm)")
    P("socket_top_z",     f"{DDR_SRC_HEIGHT_X:.3f}",
      "Socket housing height above PCB top (src-X span of socket source, mm)")
    P("dimm_insert_depth", f"{insert_depth:.3f}",
      "DDR5 RDIMM gold-finger insertion depth into socket (mm)")
    # Per-instance dimm Base.x: each DIMM is centered on its socket's cx
    # (subtract half DIMM length because src-Y=-71.72 lands at Base.x).
    # NOTE: assumes _add_spreadsheet has written cx1, cx2, ... rows.
    n_socks = 0
    while True:
        try:
            v = ss.get(f"A{2 + n_socks + 4}")
        except Exception:
            break
        # iterate to find count from spreadsheet
        n_socks += 1
        if n_socks > 64:
            break
    # Simpler: derive count from how many `cx*` aliases exist by probing.
    sock_count = 0
    while True:
        try:
            _ = float(ss.get(f"cx{sock_count + 1}"))
        except Exception:
            break
        sock_count += 1
    for i in range(1, sock_count + 1):
        # NOTE: src-X -> world -X (rotation R_z(180)*R_x(+90)), so the
        # src-X=0 end (gold-finger LEFT edge in source) lands at world
        # X = Base.x and the src-X=133.35 end lands at Base.x - 133.35.
        # To center the DIMM on the socket cx we need
        # Base.x = cx + dimm_long_half (the previous "-" gave a flipped
        # 180-deg DIMM with the wrong end on the socket key side).
        P(f"dimm_x_base{i}", f"=cx{i} + dimm_long_half",
          f"Derived: Placement.Base.x of RDIMM #{i} (DIMM right edge in world X, "
          f"since src-X is mapped to world -X by the keying rotation)")
    # Base.z places the gold-finger bottom edge (src-Y=0 -> world +Z=Base.z)
    # at world-Z = pcb_top_z + socket_top_z - dimm_insert_depth.
    P("dimm_z_base",      "=pcb_top_z + socket_top_z - dimm_insert_depth",
      "Derived: Placement.Base.z of each RDIMM (gold-finger bottom world-Z)")

    ss.recompute()


def _open_rdimm_source(rdimm_src: str):
    """Open the RDIMM source doc (leave open -- cross-doc links need it
    loaded in the same process when the assembly opens later). Returns
    the top-level Assembly::AssemblyObject to link against.
    """
    src_doc = FreeCAD.openDocument(rdimm_src)
    target = None
    for o in src_doc.Objects:
        if o.InList:
            continue
        if o.TypeId == "Assembly::AssemblyObject":
            target = o
            break
        # Fallback: any top-level object with a non-trivial Shape.
        shp = getattr(o, "Shape", None)
        if shp is not None and len(getattr(shp, "Solids", [])) >= 10:
            target = o
            # don't break -- prefer an Assembly object if we find one later
    if target is None:
        raise RuntimeError(
            f"No usable Assembly/Part root in {rdimm_src!r}; "
            f"build_ddr5_rdimm.py needs to run first"
        )
    return src_doc, target


def _make_rdimm_link(asm_doc, *, name: str, target, rot: FreeCAD.Rotation,
                     expr_x: str, expr_y: str, expr_z: str) -> object:
    """Create one cross-doc App::Link to the RDIMM Assembly object,
    with Placement.Base.{x,y,z} bound by expression to spreadsheet
    aliases (per AGENTS.md section 8.14b rule 2). The Link inherits
    the source assembly's materials / face colors / hierarchy on render.
    """
    link = asm_doc.addObject("App::Link", name)
    link.LinkedObject = target
    # An App::Link to an Assembly already resolves to a single drawable;
    # ShowElement=False keeps it as one selectable entity in the tree
    # (vs. exposing each sub-link as a separate child).
    try:
        link.ShowElement = False
    except Exception:
        pass
    plc = FreeCAD.Placement()
    plc.Rotation = rot
    plc.Base = FreeCAD.Vector(0, 0, 0)
    link.Placement = plc
    link.setExpression("Placement.Base.x", expr_x)
    link.setExpression("Placement.Base.y", expr_y)
    link.setExpression("Placement.Base.z", expr_z)
    return link


def add_ddr_rdimms(asm_doc, *, ddr_data: Dict[str, object],
                   count: int = DEFAULT_DDR_COUNT,
                   insert_depth: float = DEFAULT_DDR_DIMM_INSERT_DEPTH,
                   rdimm_src: str = DEFAULT_DDR_RDIMM_SRC,
                   ) -> Dict[str, object]:
    """Drop N DDR5 RDIMM modules into the N sockets created by
    :func:`add_ddr_sockets`. MUST be called AFTER ``add_ddr_sockets``
    (it extends the same ``DDR_Params`` spreadsheet and reuses the
    socket per-instance ``y{i}`` aliases).

    Each RDIMM is a cross-doc ``App::Link`` to the
    ``DDR5_RDIMM_Assembly`` object in the RDIMM source file -- the
    BRep, materials, face colors, and component hierarchy all live in
    the source file and are referenced (not copied). The source doc
    is left open; close it only at the very end of the build via
    ``FreeCAD.closeDocument`` (see ``build_gpu_hypercard``).

    Returns a dict with the source doc, the link target, and the list
    of per-RDIMM ``App::Link`` objects.
    """
    if not os.path.exists(rdimm_src):
        raise RuntimeError(
            f"RDIMM source missing: {rdimm_src!r}; "
            f"run `python run_ddr5_rdimm.py` first"
        )
    ss = ddr_data["spreadsheet"]
    _add_rdimm_params(ss, insert_depth=insert_depth)

    src_doc, target = _open_rdimm_source(rdimm_src)
    rot = _rdimm_src_to_world_rotation()

    rdimms: List[object] = []
    for i in range(count):
        link = _make_rdimm_link(
            asm_doc, name=f"DDR5_RDIMM_{i+1}",
            target=target, rot=rot,
            expr_x=f"DDR_Params.dimm_x_base{i+1}",
            expr_y=f"DDR_Params.y{i+1}",
            expr_z="DDR_Params.dimm_z_base",
        )
        rdimms.append(link)

    asm_doc.recompute()
    return {
        "src_doc": src_doc,
        "target":  target,
        "rdimms":  rdimms,
    }

