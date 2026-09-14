"""Build the library-grade GPU HyperCard PCB part (AGENTS.md sec 17).

Authors ``library/parts/GPU_HyperCard_PCB.FCStd`` as a proper
``PartDesign::Body``-based parametric part:

    PCB                            (PartDesign::Body)
        Sk_Outline                 (Sketcher::SketchObject)  -- outline imported
                                    edge-by-edge from docs/GPU HyperCard PCB.FCStd
                                    top face (33 segments / arcs); user-editable
                                    geometry but unconstrained (the topo is
                                    fixed by the source). Pure Sketcher
                                    primitives -- NO `Part.makeBox`.
        Pad_PCB                    (PartDesign::Pad)         Length=Params.pcb_thickness, Reversed=True
        <TIP> Cham_PCIe            (PartDesign::Chamfer)     PCIe lead-in bevel,
                                    Size=Params.pcie_chamfer_inland,
                                    Size2=Params.pcie_chamfer_depth
                                    -- on the bottom-front edges only

    PCIe_x16_TopFingers            (PartDesign::Body)
        Sk_FingerProto             (one rect at origin)
        Pad_Finger                 (Length=Params.plate_t)
        <TIP> LP_x16_Top           (PartDesign::LinearPattern  N=70, pitch=1.0)
    PCIe_x16_BotFingers ...
    PCIe_x1_TopFingers  ...
    PCIe_x1_BotFingers  ...

Each gold-finger body's Placement.Base.{x,y,z} is expression-bound to
Params aliases so all 4 lobe-side combinations stay in world coords
when the user drags the chamfer inland / finger width in the GUI.

The assembly mounts this whole part via
``library.loader.link_package_into`` -- the board treats the PCB
exactly like a packaged die (one App::LinkGroup wrapping one
App::Link per top-level body).

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_gpu_hypercard_pcb.py
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()

import FreeCAD  # noqa: E402
import Part     # noqa: E402
import Sketcher  # noqa: E402

from materials import MATERIALS                            # noqa: E402
from fcstd_visibility import apply_default_visibility      # noqa: E402

PART_NAME = "GPU_HyperCard_PCB"
PARTS_DIR = HERE / "parts"
PARTS_DIR.mkdir(exist_ok=True)

import project_paths  # noqa: E402
# Per-part layout (projects/gpu_hypercard/inputs/) with legacy docs/
# fallback -- section 19.
SRC_PCB = Path(project_paths.input_path("gpu_hypercard", "GPU HyperCard PCB.FCStd"))

# Parameters (every numeric literal in the file traces back here).
# Field per row: (alias, value, description). Use ``=expr`` for derived.
PARAMS: List[Tuple[str, str, str]] = [
    ("pcb_thickness",       "1.50",  "PCB total thickness (mm); top stays at Z=0, bottom at Z=-pcb_thickness"),
    ("pcb_top_z",           "0.00",  "World Z of PCB top surface (constant)"),

    # PCISIG CEM 5.0 card-edge chamfer (lead-in bevel)
    ("pcie_chamfer_inland", "1.40",  "Chamfer run along PCB face (CEM 5.0 Fig 2-3 dim, mm)"),
    ("pcie_chamfer_angle",  "20.0",  "Chamfer angle from PCB face (deg, CEM 5.0)"),
    ("pcie_chamfer_depth",  "=pcie_chamfer_inland * tan(pcie_chamfer_angle * 1deg)",
                                     "Derived vertical bite of chamfer into board thickness (mm)"),

    # PCIe gold-finger pad dimensions (CEM 5.0 Table 2-5 + Fig 2-4)
    ("finger_w",            "0.635", "Gold-finger contact width (mm, CEM 5.0 nominal)"),
    ("finger_l",            "7.10",  "Gold-finger pad length (mm, Fig 2-4 dim B)"),
    ("finger_pitch",        "1.00",  "Finger pitch (mm, CEM 5.0)"),
    ("finger_near_off",     "1.40",  "Near-end offset from card edge (== chamfer inland, mm)"),
    ("plate_t",             "0.04",  "Gold-plating thickness (mm; ~30 um Au flash over Ni)"),

    # Per-lobe finger groups -- counts auto-clamped to fit lobe widths.
    # x1 lobe: PCB outline X = [-28.52, -18.32] (10.20 mm)
    # x16 lobe: PCB outline X = [-15.42, +54.78] (70.20 mm)
    ("x1_x_start",          "-28.52", "World X of x1 lobe start (left edge)"),
    ("x1_n",                "10",     "Number of fingers per side on x1 lobe"),
    ("x16_x_start",         "-15.42", "World X of x16 lobe start (left edge)"),
    ("x16_n",               "70",     "Number of fingers per side on x16 lobe"),

    # Derived: world Y of pad NEAR edge (top of finger sits flat on
    # the non-chamfered PCB surface, just past the chamfer fold).
    # The PCIe edge sits at world Y = pcie_y_edge (set after probing
    # the imported PCB outline; populated by the builder).
    # NOTE: pcie_y_edge is populated at build time from the source.
]


def _add_params(doc, extras: List[Tuple[str, str, str]] = None) -> object:
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    rows = list(PARAMS) + list(extras or [])
    for i, (alias, val, desc) in enumerate(rows, start=2):
        ss.set(f"A{i}", alias)
        ss.set(f"B{i}", str(val))
        ss.set(f"C{i}", desc)
        ss.setAlias(f"B{i}", alias)
    ss.recompute()
    return ss


def _origin_xy_plane(body):
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith("XY_Plane"):
            return f
    raise RuntimeError("Body has no XY_Plane in OriginFeatures")


def _origin_axis(body, axis: str):
    """Match by name PREFIX -- duplicate bodies get X_Axis001 etc."""
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith(axis):
            return f
    raise RuntimeError(f"Body has no {axis} in OriginFeatures")


# ----------------------------------------------------------------------
#  Outline extraction from the source PCB
# ----------------------------------------------------------------------
def _load_source_outline() -> Tuple[Part.Wire, float, float, float, float]:
    """Open the source PCB doc, re-orient (X-rot -90 deg) so the top
    face lies at Z=0, extract the outer wire of the top face, and
    return (wire, xmin, xmax, ymin, ymax) of that outline."""
    src = FreeCAD.openDocument(str(SRC_PCB))
    try:
        src_obj = None
        for o in src.Objects:
            shp = getattr(o, "Shape", None)
            if shp is not None and len(getattr(shp, "Solids", [])) > 0:
                src_obj = o
                break
        if src_obj is None:
            raise RuntimeError(f"No solid in {SRC_PCB!r}")
        shape = src_obj.Shape.copy()
    finally:
        FreeCAD.closeDocument(src.Name)

    # Re-orient: native PCB has thickness on Y; want XY=plane, top at Z=0.
    rot = FreeCAD.Placement(
        FreeCAD.Vector(0, 0, 0),
        FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90.0),
    )
    shape = shape.transformed(rot.toMatrix())

    bb = shape.BoundBox
    # --- MANDATORY AXIS-ORIENTATION VERIFICATION (AGENTS.md sec 2.6) ---
    # After re-orient, Z MUST be the THICKNESS (the smallest extent) and
    # X/Y must be the in-plane axes. If a future edit changes the source
    # or the rotation and this assertion fires, the PCB outline will be
    # authored in the wrong plane (the bug that rotated the PCIe-notch
    # half-circles 90 deg). Catch it here, not in the GUI.
    ext = sorted([("X", bb.XLength), ("Y", bb.YLength), ("Z", bb.ZLength)],
                 key=lambda t: t[1])
    if ext[0][0] != "Z":
        raise RuntimeError(
            f"PCB axis check FAILED: thinnest axis is {ext[0][0]} "
            f"(len {ext[0][1]:.2f}), expected Z. Fix the re-orient "
            f"rotation so Z = board thickness. Extents: {ext}")
    print(f"[GPU_HyperCard_PCB] axis check OK: Z is thickness "
          f"({bb.ZLength:.2f} mm); plane = X({bb.XLength:.1f}) x "
          f"Y({bb.YLength:.1f})")
    top_z = bb.ZMax

    # Find the top face (normal +Z, CoM at top_z).
    top_face = None
    biggest = 0.0
    for f in shape.Faces:
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if n.z > 0.9 and abs(f.CenterOfMass.z - top_z) < 0.05:
            if f.Area > biggest:
                biggest = f.Area
                top_face = f
    if top_face is None:
        raise RuntimeError("No PCB top face found")
    wire = top_face.OuterWire
    fb = wire.BoundBox
    return wire, fb.XMin, fb.XMax, fb.YMin, fb.YMax


def _project_to_xy(p: FreeCAD.Vector) -> FreeCAD.Vector:
    """Drop Z so Sketcher (which is planar) gets 2D coordinates."""
    return FreeCAD.Vector(p.x, p.y, 0.0)


def _add_outline_to_sketch(sk, wire: Part.Wire) -> int:
    """Add each edge of ``wire`` as a Sketcher primitive (LineSegment
    or ArcOfCircle), then stitch consecutive edges with Coincident
    constraints so Sketcher recognises the outline as a closed loop
    (otherwise Pad refuses to produce a solid).

    AGENTS.md sec 8 hard cap is ~50 EXPRESSION-bound geometries; raw
    primitives + simple Coincident constraints scale much further.
    Topology is preserved; the user can drag any vertex in the GUI.
    """
    # Use wire.OrderedEdges if available so the stitching pairs are
    # actually adjacent; fall back to wire.Edges otherwise.
    try:
        edges = list(wire.OrderedEdges)
    except Exception:
        edges = list(wire.Edges)

    EPS = 1e-4

    # geo_records: list of (geo_idx, start_pt, end_pt)
    geo_records: List[Tuple[int, FreeCAD.Vector, FreeCAD.Vector]] = []
    for e in edges:
        crv = e.Curve
        try:
            p_start = _project_to_xy(e.firstVertex().Point)
            p_end   = _project_to_xy(e.lastVertex().Point)
            if p_start.distanceToPoint(p_end) < EPS and not hasattr(crv, "Radius"):
                continue  # degenerate line
            if hasattr(crv, "Radius") and not hasattr(crv, "MajorRadius"):
                # ARC. Reconstruct it from THREE POINTS sampled on the
                # real edge (start, mid, end), NOT from
                # (Circle, FirstParameter, LastParameter).
                #
                # WHY: the edge's First/LastParameter are measured against
                # the ORIGINAL circle's XAxis reference. Building a fresh
                # Part.Circle(center, +Z, radius) gives it the DEFAULT
                # XAxis (1,0,0), so reusing the original parameters sweeps
                # a DIFFERENT angular segment -> the arc appears rotated
                # (this produced the "jagged 90deg-rotated half-circle" in
                # the PCIe key notch). A 3-point arc is parameter- and
                # axis-independent, so it always reproduces the true arc.
                mid_param = 0.5 * (e.FirstParameter + e.LastParameter)
                p_mid = _project_to_xy(e.valueAt(mid_param))
                # If start/end coincide (full circle) fall back to Circle.
                if p_start.distanceToPoint(p_end) < EPS:
                    center  = _project_to_xy(crv.Center)
                    g = Part.Circle(center, FreeCAD.Vector(0, 0, 1),
                                    float(crv.Radius))
                    idx = sk.addGeometry(g, False)
                else:
                    arc = Part.ArcOfCircle(p_start, p_mid, p_end)
                    idx = sk.addGeometry(arc, False)
                geo_records.append((idx, p_start, p_end))
                continue
            idx = sk.addGeometry(Part.LineSegment(p_start, p_end), False)
            geo_records.append((idx, p_start, p_end))
        except Exception as ex:
            print(f"  WARN: skipped outline edge ({type(crv).__name__}): {ex}")

    n = len(geo_records)
    if n < 3:
        return n

    # Stitch endpoints: for each consecutive pair (i, i+1) wrap-around,
    # find which endpoints are coincident in world coords and add the
    # matching Sketcher Coincident constraint. Endpoint position codes:
    #   1 = start vertex, 2 = end vertex.
    for i in range(n):
        idx_a, sa, ea = geo_records[i]
        idx_b, sb, eb = geo_records[(i + 1) % n]
        # Try all 4 endpoint pairings; use the closest pair.
        candidates = [
            (sa.distanceToPoint(sb), 1, 1),
            (sa.distanceToPoint(eb), 1, 2),
            (ea.distanceToPoint(sb), 2, 1),
            (ea.distanceToPoint(eb), 2, 2),
        ]
        candidates.sort(key=lambda t: t[0])
        d, pos_a, pos_b = candidates[0]
        if d > 0.05:
            print(f"  WARN: outline edges {idx_a}<->{idx_b} not coincident (d={d:.4f})")
            continue
        try:
            sk.addConstraint(Sketcher.Constraint(
                "Coincident", idx_a, pos_a, idx_b, pos_b))
        except Exception as ex:
            print(f"  WARN: failed to stitch {idx_a}<->{idx_b}: {ex}")

    return n



# ----------------------------------------------------------------------
#  PCB body: outline -> Pad -> Chamfer (PCIe lead-in bevel)
# ----------------------------------------------------------------------
def _build_pcb_body(doc, wire: Part.Wire, ymin: float, xmin_pcie: float,
                    xmax_pcie: float) -> object:
    """Build the PCB body: outline Sketch + Pad + PCIe Chamfer.
    Returns the body. The chamfer is the Tip."""
    body = doc.addObject("PartDesign::Body", "PCB")

    # 1) Sketch on the body's XY plane
    sk = body.newObject("Sketcher::SketchObject", "Sk_Outline")
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    n_geo = _add_outline_to_sketch(sk, wire)
    print(f"  outline: {n_geo} sketch primitives")
    doc.recompute()

    # 2) Pad downward (Reversed=True) so the PCB top stays at Z=0 and
    #    bottom lands at -pcb_thickness.
    pad = body.newObject("PartDesign::Pad", "Pad_PCB")
    pad.Profile = sk
    pad.Reversed = True
    pad.setExpression("Length", "Params.pcb_thickness")
    doc.recompute()

    if not pad.Shape.Solids:
        raise RuntimeError("Pad_PCB produced no solid (outline may not be closed)")

    # 3) Chamfer the PCIe edges (Y=ymin AND Z = 0 or Z = -pcb_thickness)
    #    inside the X-range [xmin_pcie, xmax_pcie]. Classify edges by
    #    geometry (sec 7) so feature reordering can't break the
    #    selection.
    EPS = 1e-3
    pad_shape = pad.Shape
    target_edges: List[str] = []
    for i, e in enumerate(pad_shape.Edges, start=1):
        if not e.Vertexes or len(e.Vertexes) < 2:
            continue
        v0, v1 = e.Vertexes[0], e.Vertexes[-1]
        # Both endpoints on Y=ymin?
        if abs(v0.Y - ymin) > EPS or abs(v1.Y - ymin) > EPS:
            continue
        # Both endpoints at the same Z (i.e. a horizontal edge along
        # the PCB front)? AND that Z must be either the top face (Z=0)
        # or the bottom face (Z=-pcb_thickness).
        if abs(v0.Z - v1.Z) > EPS:
            continue
        z_edge = (v0.Z + v1.Z) / 2.0
        # PCB top is at Z=0; bottom at Z = -pcb_thickness (~ -1.50).
        on_top = abs(z_edge - 0.0) < EPS
        on_bot = abs(z_edge - (-1.5)) < 0.05
        if not (on_top or on_bot):
            continue
        # Edge X-span must overlap PCIe lobe region
        xs = [v.X for v in e.Vertexes]
        x_lo, x_hi = min(xs), max(xs)
        if x_hi < xmin_pcie - 0.5 or x_lo > xmax_pcie + 0.5:
            continue
        target_edges.append(f"Edge{i}")

    if not target_edges:
        raise RuntimeError("No PCIe chamfer edges found")
    print(f"  PCIe chamfer: {len(target_edges)} edges")

    cham = body.newObject("PartDesign::Chamfer", "Cham_PCIe")
    cham.Base = (pad, target_edges)
    # PartDesign::Chamfer ChamferType enum values (FreeCAD 1.1):
    #   "Equal distance", "Two distances", "Distance and Angle"
    # The PCISIG lead-in bevel is 1.40 mm inland on the PCB face at a
    # 20 deg angle (-> 0.51 mm vertical bite). "Distance and Angle" is
    # the correct mode. OCCT needs FlipDirection=True so the angle is
    # measured into the board (verified via /tmp probe) -- without it
    # the chamfer points out of solid and returns 0 solids.
    cham.ChamferType = "Distance and Angle"
    cham.setExpression("Size",  "Params.pcie_chamfer_inland")
    cham.setExpression("Angle", "Params.pcie_chamfer_angle")
    doc.recompute()
    if not cham.Shape.Solids:
        try:
            cham.FlipDirection = True
            doc.recompute()
        except Exception as ex:
            print(f"  WARN: chamfer FlipDirection failed: {ex}")
    if not cham.Shape.Solids:
        raise RuntimeError("PCIe chamfer failed to produce any solid")

    # Promote chamfer as Tip (auto-promoted by PartDesign on add,
    # but be explicit per sec 8.10).
    body.Tip = cham
    return body


# ----------------------------------------------------------------------
#  Gold-finger bodies: one per (lobe x side)
# ----------------------------------------------------------------------
def _build_finger_body(doc, *, name: str, lobe_prefix: str,
                       face_z_expr: str, lp_z_dir: int) -> object:
    """Build one PCB gold-finger body for one lobe+side combination.

    Sketch on XY plane (rect centered on origin, expression-bound to
    Params.finger_w x Params.finger_l), Pad to Params.plate_t (signed
    by ``lp_z_dir`` so top-side pads sit ON top face, bottom-side
    pads under bottom face), then LinearPattern along the body's
    X axis with N = Params.<lobe_prefix>_n at pitch Params.finger_pitch.

    Body Placement is expression-bound to put the first pad center at
    world (lobe_x_start + finger_w/2, finger_y_center, face_z_expr).
    """
    body = doc.addObject("PartDesign::Body", name)

    # 1) Sketch: rect centered on origin with width=finger_w, height=finger_l.
    sk = body.newObject("Sketcher::SketchObject", "Sk_FingerProto")
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    # Build the 4 line segments of the rect (centered)
    hw = 0.318   # half finger_w default (will be re-bound)
    hl = 3.55    # half finger_l default
    p1 = FreeCAD.Vector(-hw, -hl, 0)
    p2 = FreeCAD.Vector(+hw, -hl, 0)
    p3 = FreeCAD.Vector(+hw, +hl, 0)
    p4 = FreeCAD.Vector(-hw, +hl, 0)
    g0 = sk.addGeometry(Part.LineSegment(p1, p2), False)   # bottom (along X)
    g1 = sk.addGeometry(Part.LineSegment(p2, p3), False)   # right  (along Y)
    g2 = sk.addGeometry(Part.LineSegment(p3, p4), False)   # top    (along X)
    g3 = sk.addGeometry(Part.LineSegment(p4, p1), False)   # left   (along Y)
    # Coincidence to close rect
    sk.addConstraint(Sketcher.Constraint("Coincident", g0, 2, g1, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", g1, 2, g2, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", g2, 2, g3, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", g3, 2, g0, 1))
    # Horizontal/vertical
    sk.addConstraint(Sketcher.Constraint("Horizontal", g0))
    sk.addConstraint(Sketcher.Constraint("Horizontal", g2))
    sk.addConstraint(Sketcher.Constraint("Vertical",   g1))
    sk.addConstraint(Sketcher.Constraint("Vertical",   g3))
    # Pin the bottom-left corner (g0 start) to (-finger_w/2, -finger_l/2)
    # via DistanceX/DistanceY from the sketch root point (geo idx -1, pos 1).
    ROOT, RPOS = -1, 1
    cpx = sk.addConstraint(Sketcher.Constraint("DistanceX", g0, 1, ROOT, RPOS, hw))
    cpy = sk.addConstraint(Sketcher.Constraint("DistanceY", g0, 1, ROOT, RPOS, hl))
    sk.setExpression(f"Constraints[{cpx}]", "Params.finger_w / 2")
    sk.setExpression(f"Constraints[{cpy}]", "Params.finger_l / 2")
    # Width (finger_w) -- distance between left and right edges
    cw = sk.addConstraint(Sketcher.Constraint("DistanceX", g3, 1, g1, 1, 2 * hw))
    cl = sk.addConstraint(Sketcher.Constraint("DistanceY", g0, 1, g2, 1, 2 * hl))
    sk.setExpression(f"Constraints[{cw}]", "Params.finger_w")
    sk.setExpression(f"Constraints[{cl}]", "Params.finger_l")
    doc.recompute()

    # 2) Pad. Reversed for bottom-side pads (lp_z_dir==-1) so they
    #    extrude downward off the body XY plane.
    pad = body.newObject("PartDesign::Pad", "Pad_Finger")
    pad.Profile = sk
    pad.Reversed = (lp_z_dir < 0)
    pad.setExpression("Length", "Params.plate_t")
    doc.recompute()

    # 3) LinearPattern along body X axis.
    lp = body.newObject("PartDesign::LinearPattern", "LP_Fingers")
    lp.Originals = [pad]
    # IMPORTANT: App::Line reference + [""] sub-element token (sec 8.10).
    lp.Direction = (_origin_axis(body, "X_Axis"), [""])
    lp.setExpression("Length",      f"Params.{lobe_prefix}_n * Params.finger_pitch - Params.finger_pitch")
    lp.setExpression("Occurrences", f"Params.{lobe_prefix}_n")
    doc.recompute()
    body.Tip = lp

    # 4) Body Placement: first pad center at world
    #    ( <lobe_prefix>_x_start + finger_w/2, finger_y_center, face_z_expr ).
    #    finger_y_center is at world Y = pcie_y_edge + finger_near_off + finger_l/2.
    body.setExpression(
        "Placement.Base.x",
        f"Params.{lobe_prefix}_x_start + Params.finger_w / 2",
    )
    body.setExpression(
        "Placement.Base.y",
        "Params.pcie_y_edge + Params.finger_near_off + Params.finger_l / 2",
    )
    body.setExpression("Placement.Base.z", face_z_expr)
    doc.recompute()
    return body


# ----------------------------------------------------------------------
#  Top-level build
# ----------------------------------------------------------------------
def build(*, output_path: str = None, close_doc: bool = True,
          write_preview: bool = False) -> str:
    if output_path is None:
        output_path = str(PARTS_DIR / f"{PART_NAME}.FCStd")

    # Probe source outline FIRST so we know the actual PCIe edge Y
    # and lobe X positions (those go into Params).
    wire, ow_xmin, ow_xmax, ow_ymin, ow_ymax = _load_source_outline()
    pcie_y_edge_val = ow_ymin   # most-negative Y after re-orient
    print(f"[GPU_HyperCard_PCB] source outline bbox: "
          f"X[{ow_xmin:.2f},{ow_xmax:.2f}] Y[{ow_ymin:.2f},{ow_ymax:.2f}]  "
          f"PCIe edge at Y={pcie_y_edge_val:.2f}")

    # x1 + x16 lobe widths constrain finger counts -- mirror the
    # build_gpu_hypercard auto-clamp logic (CEM 5.0 spec is 11 / 71;
    # this PCB clamps to 10 / 70 by lobe width with a 0.20 mm margin).
    end_margin = 0.20
    x1_span = (-18.32) - (-28.52)       # 10.20
    x16_span = 54.78 - (-15.42)         # 70.20
    n_pitch = 1.0
    n_w = 0.635
    x1_n = int(math.floor(1 + (x1_span  - 2 * end_margin - n_w) / n_pitch))
    x16_n = int(math.floor(1 + (x16_span - 2 * end_margin - n_w) / n_pitch))
    print(f"[GPU_HyperCard_PCB] auto-clamped fingers: x1={x1_n}, x16={x16_n}")

    doc = FreeCAD.newDocument(PART_NAME)
    # Save FIRST so any future cross-doc expression resolves cleanly.
    doc.saveAs(output_path)

    # Extras (only known after probing source).
    extras = [
        ("pcie_y_edge", f"{pcie_y_edge_val:.4f}",
         "World Y of the PCIe card-edge (most-negative Y of the outline)"),
    ]
    # If the auto-clamped finger counts differ from the PARAMS defaults,
    # override them via the alias (NOT a raw cell address -- the row
    # numbering shifts if PARAMS is reordered).
    ss = _add_params(doc, extras=extras)
    if x1_n != 10 or x16_n != 70:
        ss.set("x1_n",  str(x1_n))
        ss.set("x16_n", str(x16_n))
        ss.recompute()

    # 1) PCB body
    pcb_body = _build_pcb_body(doc, wire,
                               ymin=pcie_y_edge_val,
                               xmin_pcie=-28.52 - 0.5,
                               xmax_pcie=+54.78 + 0.5)

    # 2) Four finger bodies (x1/x16 x top/bot)
    # face_z_expr:
    #   top face = pcb_top_z (so pads sit at Z in [0, +plate_t])
    #   bot face = -pcb_thickness - plate_t (so pads sit at
    #              Z in [-pcb_thickness - plate_t, -pcb_thickness])
    finger_bodies = []
    finger_bodies.append(_build_finger_body(
        doc, name="PCIe_x1_TopFingers",  lobe_prefix="x1",
        face_z_expr="Params.pcb_top_z",  lp_z_dir=+1,
    ))
    finger_bodies.append(_build_finger_body(
        doc, name="PCIe_x1_BotFingers",  lobe_prefix="x1",
        face_z_expr="Params.pcb_top_z - Params.pcb_thickness",
        lp_z_dir=-1,
    ))
    finger_bodies.append(_build_finger_body(
        doc, name="PCIe_x16_TopFingers", lobe_prefix="x16",
        face_z_expr="Params.pcb_top_z", lp_z_dir=+1,
    ))
    finger_bodies.append(_build_finger_body(
        doc, name="PCIe_x16_BotFingers", lobe_prefix="x16",
        face_z_expr="Params.pcb_top_z - Params.pcb_thickness",
        lp_z_dir=-1,
    ))
    doc.recompute()

    # 3) Visibility + materials
    materials = {
        "PCB":                MATERIALS["solder_mask_green"],
        "PCIe_x1_TopFingers":  MATERIALS["gold_plating"],
        "PCIe_x1_BotFingers":  MATERIALS["gold_plating"],
        "PCIe_x16_TopFingers": MATERIALS["gold_plating"],
        "PCIe_x16_BotFingers": MATERIALS["gold_plating"],
    }
    doc.save()
    apply_default_visibility(doc, output_path, materials=materials)

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    print(f"[GPU_HyperCard_PCB] wrote {output_path}")
    return output_path


if __name__ == "__main__":
    build()

