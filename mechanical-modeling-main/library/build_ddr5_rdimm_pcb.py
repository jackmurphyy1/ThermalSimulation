"""Build the library-grade DDR5 RDIMM PCB part (AGENTS.md section 17).

Authors ``library/parts/DDR5_RDIMM_PCB.FCStd`` as a proper
``PartDesign::Body``-based parametric part -- the SAME sketch ->
feature recipe every other library part uses, so the DDR5 board links
this one definition instead of baking a DXF extrusion inline:

    PCB                          (PartDesign::Body)
        Sk_Outline               (Sketcher::SketchObject)  -- the board
                                  outline as ONE closed B-spline imported
                                  from docs/DDR5_RDIMM_32GB_2Rx8_1.dxf
                                  (rounded corners + key notch + side
                                  retention notches). Pure Sketcher
                                  geometry, NO Part.makeBox.
        <TIP> Pad_PCB            (PartDesign::Pad)  Length=Params.pcb_thickness

    LeftBank_TopFingers          (PartDesign::Body)
        Sk_Finger                (one centered rect = finger_w x finger_l)
        Pad_Finger               (Length=Params.plate_t)
        <TIP> LP_Fingers         (PartDesign::LinearPattern  N=left_n, pitch)
    LeftBank_BotFingers ...
    RightBank_TopFingers ...
    RightBank_BotFingers ...

Each gold-finger body's Placement.Base.{x,y,z} is expression-bound to
Params aliases so every finger bank stays in world coordinates when the
user drags finger width / pitch / count in the GUI.

The DDR5 module carries 144 finger contacts per face split by the
central key notch: a 75-finger left bank (X = 3.35 .. 66.25) and a
69-finger right bank (X = 72.20 .. 130.00), all 0.60 mm wide on a
0.85 mm pitch, 2.60 mm tall, centred at Y = 1.80 mm. Fingers exist on
BOTH faces of the card (288 pins total). These numbers were probed
from the source DXF CONTACTS layer.

IMPORTANT -- NO mounting through-holes / annular gold rings. The DXF
FIDUCIAL layer holds two pick-and-place reference marks at the bottom
corners, NOT plated mounting holes; modelling them as 1.5 mm through-
holes with 2.6 mm gold annular rings (a) is not present on a real DDR5
RDIMM and (b) made the rings overlap the adjacent gold fingers. The
clean board therefore has no holes and no rings.

The assembly mounts this whole part via ``library.loader.link_part_into``
(one App::LinkGroup wrapping one App::Link per top-level body), exactly
like a packaged die.

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_ddr5_rdimm_pcb.py
"""
from __future__ import annotations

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
import ezdxf    # noqa: E402

from materials import MATERIALS                            # noqa: E402
from fcstd_visibility import apply_default_visibility      # noqa: E402
from freecad_sketch_helpers import add_rect_centered_sketch  # noqa: E402

PART_NAME = "DDR5_RDIMM_PCB"
PARTS_DIR = HERE / "parts"
PARTS_DIR.mkdir(exist_ok=True)

import project_paths  # noqa: E402
# Per-part layout (projects/ddr5_rdimm/inputs/) with legacy docs/
# fallback -- section 19.
SRC_DXF = Path(project_paths.input_path("ddr5_rdimm", "DDR5_RDIMM_32GB_2Rx8_1.dxf"))

# DXF is in PostScript points (1 pt = 25.4/72 mm).
DXF_TO_MM = 25.4 / 72.0

# Parameter table. Finger geometry probed from the DXF CONTACTS layer:
#   144 pads / face, all 0.60 x 2.60 mm, 0.85 mm pitch, Y centre 1.80.
#   left bank  : 75 fingers, first centre X = 3.35  (last 66.25)
#   right bank : 69 fingers, first centre X = 72.20 (last 130.00)
PARAMS: List[Tuple[str, str, str]] = [
    ("pcb_thickness",   "1.27",  "PCB FR-4 thickness (mm); bottom at Z=0, top at Z=pcb_thickness"),
    ("pcb_top_z",       "=pcb_thickness", "Derived: world Z of the PCB top face"),

    # Gold-finger contacts (one parametric bank per side x face)
    ("finger_w",        "0.60",  "Gold-finger contact width along X (mm)"),
    ("finger_l",        "2.60",  "Gold-finger contact length along Y (mm)"),
    ("finger_pitch",    "0.85",  "Finger pitch (mm)"),
    ("finger_y",        "1.80",  "Finger Y centre above the card edge (mm)"),
    ("plate_t",         "0.04",  "Gold-plating thickness proud of the PCB face (mm)"),

    ("left_n",          "75",    "Left bank finger count"),
    ("left_x_start",    "3.35",  "Left bank first-finger centre X (mm)"),
    ("right_n",         "69",    "Right bank finger count"),
    ("right_x_start",   "72.20", "Right bank first-finger centre X (mm)"),

    ("left_span",       "=(left_n - 1) * finger_pitch",
                                 "Derived: left bank LinearPattern length (mm)"),
    ("right_span",      "=(right_n - 1) * finger_pitch",
                                 "Derived: right bank LinearPattern length (mm)"),
]


def _add_params(doc) -> object:
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    for i, (alias, val, desc) in enumerate(PARAMS, start=2):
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


def _origin_axis(body, prefix: str):
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith(prefix):
            return f
    raise RuntimeError(f"Body has no {prefix} in OriginFeatures")


# ----------------------------------------------------------------------
#  Outline B-spline from the DXF (scaled to mm, lower-left at origin)
# ----------------------------------------------------------------------
def _load_outline_bspline() -> Part.BSplineCurve:
    """Return the board-outline B-spline in WORLD mm with the PCB
    lower-left corner at (0, 0).

    A NURBS is affine-invariant: transforming the control points
    (poles) by the scale+translate and keeping the weights/knots
    reproduces the scaled/translated curve exactly. So we bake the
    DXF-pt -> mm-and-origin transform straight into the poles."""
    dxf = ezdxf.readfile(str(SRC_DXF))
    msp = dxf.modelspace()
    sp = None
    for e in msp:
        if e.dxf.layer == "OUTLINE" and e.dxftype() == "SPLINE":
            sp = e
            break
    if sp is None:
        raise RuntimeError("DXF has no OUTLINE SPLINE")

    raw = [(p[0], p[1]) for p in sp.control_points]
    xmin = min(p[0] for p in raw) * DXF_TO_MM
    ymin = min(p[1] for p in raw) * DXF_TO_MM
    poles = [FreeCAD.Vector(p[0] * DXF_TO_MM - xmin,
                            p[1] * DXF_TO_MM - ymin, 0.0) for p in raw]

    knots = list(sp.knots)
    degree = sp.dxf.degree
    weights = list(sp.weights) if sp.weights else [1.0] * len(poles)
    distinct: List[float] = []
    mults: List[int] = []
    for k in knots:
        if distinct and abs(k - distinct[-1]) < 1e-9:
            mults[-1] += 1
        else:
            distinct.append(k); mults.append(1)

    bs = Part.BSplineCurve()
    # periodic=False: DXF closes by coincident endpoints, NOT a periodic
    # basis (AGENTS.md section 6 "Always pass periodic=False for DXF").
    bs.buildFromPolesMultsKnots(
        poles=poles, mults=mults, knots=distinct,
        periodic=False, degree=degree, weights=weights)
    return bs


# ----------------------------------------------------------------------
#  PCB body: outline sketch -> Pad
# ----------------------------------------------------------------------
def _build_pcb_body(doc, bspline: Part.BSplineCurve) -> object:
    body = doc.addObject("PartDesign::Body", "PCB")
    sk = body.newObject("Sketcher::SketchObject", "Sk_Outline")
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    sk.addGeometry(bspline, False)
    doc.recompute()

    pad = body.newObject("PartDesign::Pad", "Pad_PCB")
    pad.Profile = sk
    pad.Reversed = False                       # bottom at Z=0, top at +thickness
    pad.setExpression("Length", "Params.pcb_thickness")
    doc.recompute()
    if not pad.Shape.Solids:
        raise RuntimeError("Pad_PCB produced no solid (outline not closed?)")
    body.Tip = pad
    return body


# ----------------------------------------------------------------------
#  Gold-finger body: one per (bank x face)
# ----------------------------------------------------------------------
def _build_finger_body(doc, *, name: str, n_alias: str, span_alias: str,
                       x_start_alias: str, face_z_expr: str,
                       reversed_pad: bool) -> object:
    """One bank of gold fingers as Sketch(rect) -> Pad -> LinearPattern.

    The first finger's CENTRE sits at world (``Params.<x_start_alias>``,
    ``Params.finger_y``, ``face_z_expr``); the pattern marches +X by
    ``Params.finger_pitch`` for ``Params.<n_alias>`` occurrences.
    ``reversed_pad`` extrudes the plating downward for bottom-face banks."""
    body = doc.addObject("PartDesign::Body", name)
    sk = body.newObject("Sketcher::SketchObject", "Sk_Finger")
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    add_rect_centered_sketch(sk, 0.6, 2.6, "Params.finger_w", "Params.finger_l")
    doc.recompute()

    pad = body.newObject("PartDesign::Pad", "Pad_Finger")
    pad.Profile = sk
    pad.Reversed = reversed_pad
    pad.setExpression("Length", "Params.plate_t")
    doc.recompute()

    lp = body.newObject("PartDesign::LinearPattern", "LP_Fingers")
    lp.Originals = [pad]
    # App::Line reference + [""] sub-element token (AGENTS.md section 8.10).
    lp.Direction = (_origin_axis(body, "X_Axis"), [""])
    lp.setExpression("Length", f"Params.{span_alias}")
    lp.setExpression("Occurrences", f"Params.{n_alias}")
    doc.recompute()
    body.Tip = lp

    body.setExpression("Placement.Base.x", f"Params.{x_start_alias}")
    body.setExpression("Placement.Base.y", "Params.finger_y")
    body.setExpression("Placement.Base.z", face_z_expr)
    doc.recompute()
    if not body.Shape.Solids:
        raise RuntimeError(f"{name} produced no solid")
    return body


# ----------------------------------------------------------------------
#  Top-level build
# ----------------------------------------------------------------------
def build(*, output_path: str = None, close_doc: bool = True) -> str:
    if output_path is None:
        output_path = str(PARTS_DIR / f"{PART_NAME}.FCStd")

    bspline = _load_outline_bspline()
    edge = bspline.toShape()
    print(f"[{PART_NAME}] outline closed={edge.isClosed()} "
          f"perimeter={edge.Length:.2f} mm")

    doc = FreeCAD.newDocument(PART_NAME)
    doc.saveAs(output_path)            # save FIRST (cross-doc-expr safe)

    _add_params(doc)

    pcb = _build_pcb_body(doc, bspline)
    bb = pcb.Shape.BoundBox
    print(f"[{PART_NAME}] PCB bbox X[{bb.XMin:.2f},{bb.XMax:.2f}] "
          f"Y[{bb.YMin:.2f},{bb.YMax:.2f}] Z[{bb.ZMin:.2f},{bb.ZMax:.2f}]")

    # Four finger banks: left/right x top/bottom face.
    fingers = []
    fingers.append(_build_finger_body(
        doc, name="LeftBank_TopFingers", n_alias="left_n",
        span_alias="left_span", x_start_alias="left_x_start",
        face_z_expr="Params.pcb_top_z", reversed_pad=False))
    fingers.append(_build_finger_body(
        doc, name="LeftBank_BotFingers", n_alias="left_n",
        span_alias="left_span", x_start_alias="left_x_start",
        face_z_expr="0", reversed_pad=True))
    fingers.append(_build_finger_body(
        doc, name="RightBank_TopFingers", n_alias="right_n",
        span_alias="right_span", x_start_alias="right_x_start",
        face_z_expr="Params.pcb_top_z", reversed_pad=False))
    fingers.append(_build_finger_body(
        doc, name="RightBank_BotFingers", n_alias="right_n",
        span_alias="right_span", x_start_alias="right_x_start",
        face_z_expr="0", reversed_pad=True))
    doc.recompute()

    materials = {
        "PCB":                  MATERIALS["pcb_solder_mask"],
        "LeftBank_TopFingers":  MATERIALS["gold_plating"],
        "LeftBank_BotFingers":  MATERIALS["gold_plating"],
        "RightBank_TopFingers": MATERIALS["gold_plating"],
        "RightBank_BotFingers": MATERIALS["gold_plating"],
    }
    doc.save()
    apply_default_visibility(doc, output_path, materials=materials)

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    print(f"[{PART_NAME}] wrote {output_path}")
    return output_path


if __name__ == "__main__":
    build()

