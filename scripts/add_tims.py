"""Add 8 parametric TIM (thermal interface material) pads on top of the XCD dies.

Run headless:
    /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd scripts/add_tims.py \
        [--thickness 0.35] [--input GPU_PCB_Heatsink.FCStd] [--output GPU_PCB_Heatsink.FCStd]

What it builds (fully parametric, sketch-based):
  * A spreadsheet ``TIM_Params`` holding the adjustable thickness + footprint.
      - tim_thickness  (default 0.35 mm  == 350 um)   <-- change this one cell to rescale all 8 TIMs
      - tim_size_x / tim_size_y (10 mm, the die footprint)
  * 8 solids named TIM001..TIM008, one per XCD die, each a Sketcher rectangle
    (fully constrained, dims bound to the spreadsheet) extruded upward by
    ``tim_thickness``. Each TIM seats exactly on its die top face and spans the
    full 10x10 mm die top.

The TIM represents a ceramic-filled, non-silicone thermoplastic interface layer
between each die and the heat sink. Actual thermal conductivity is applied in the
thermal-sim step (typical ceramic-filled non-silicone TIM k ~= 1-5 W/m.K).

Mechanical pressure / compression is NOT baked into the geometry here: change
``tim_thickness`` to represent a compressed bond-line (e.g. set it equal to the
die-to-heatsink gap so both faces touch), or apply a contact-pressure BC / clamp
load in the thermo-mechanical step.
"""

import os
import sys
import shutil
import datetime

import FreeCAD
import Part
import Sketcher
from FreeCAD import Vector, Placement, Rotation


# XCD die labels in the user's requested order -> TIM001..TIM008
DIE_LABELS = [
    "XCDs_1.step",
    "XCDs_1.step001",
    "XCDs_1.step002",
    "XCDs_1.step003",
    "XCDs_1.step004",
    "XCDs_1.step005",
    "XCDs_1.step006",
    "XCDs_1.step007",
]


def parse_args(argv):
    thickness = float(os.environ.get("TIM_THICKNESS", "0.35"))  # mm (350 um)
    inp = os.environ.get("TIM_INPUT", "GPU_PCB_Heatsink.FCStd")
    out = os.environ.get("TIM_OUTPUT") or None
    it = iter(argv)
    for a in it:
        if a == "--thickness":
            thickness = float(next(it))
        elif a == "--input":
            inp = next(it)
        elif a == "--output":
            out = next(it)
    if out is None:
        out = inp
    return thickness, inp, out


def die_top_footprint(obj):
    """Global-frame bbox of a die; returns (xmin, ymin, top_z, size_x, size_y)."""
    sh = obj.Shape.copy()
    sh.transformShape(obj.getGlobalPlacement().toMatrix())
    bb = sh.BoundBox
    return bb.XMin, bb.YMin, bb.ZMax, (bb.XMax - bb.XMin), (bb.YMax - bb.YMin)


def make_params_sheet(doc, thickness):
    sheet = doc.getObject("TIM_Params")
    if sheet is None:
        sheet = doc.addObject("Spreadsheet::Sheet", "TIM_Params")
    sheet.set("A1", "tim_thickness")
    sheet.set("B1", "%.6g mm" % thickness)
    sheet.setAlias("B1", "tim_thickness")
    sheet.set("A2", "tim_size_x")
    sheet.set("B2", "10 mm")
    sheet.setAlias("B2", "tim_size_x")
    sheet.set("A3", "tim_size_y")
    sheet.set("B3", "10 mm")
    sheet.setAlias("B3", "tim_size_y")
    sheet.set("A4", "material")
    sheet.set("B4", "ceramic-filled non-silicone thermoplastic")
    return sheet


def make_tim_sketch(doc, name, xmin, ymin, top_z):
    """Fully-constrained 10x10 rectangle placed on a die top; dims bound to sheet."""
    sk = doc.addObject("Sketcher::SketchObject", name)
    sk.Placement = Placement(Vector(xmin, ymin, top_z), Rotation())

    geo = [
        Part.LineSegment(Vector(0, 0, 0), Vector(10, 0, 0)),   # 0 bottom
        Part.LineSegment(Vector(10, 0, 0), Vector(10, 10, 0)),  # 1 right
        Part.LineSegment(Vector(10, 10, 0), Vector(0, 10, 0)),  # 2 top
        Part.LineSegment(Vector(0, 10, 0), Vector(0, 0, 0)),    # 3 left
    ]
    sk.addGeometry(geo, False)
    sk.addConstraint([
        Sketcher.Constraint("Coincident", 0, 2, 1, 1),
        Sketcher.Constraint("Coincident", 1, 2, 2, 1),
        Sketcher.Constraint("Coincident", 2, 2, 3, 1),
        Sketcher.Constraint("Coincident", 3, 2, 0, 1),
        Sketcher.Constraint("Horizontal", 0),
        Sketcher.Constraint("Horizontal", 2),
        Sketcher.Constraint("Vertical", 1),
        Sketcher.Constraint("Vertical", 3),
        Sketcher.Constraint("Coincident", 0, 1, -1, 1),  # lock start corner to origin
    ])
    di = sk.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 10.0))
    dj = sk.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, 10.0))
    sk.setExpression("Constraints[%d]" % di, "TIM_Params.tim_size_x")
    sk.setExpression("Constraints[%d]" % dj, "TIM_Params.tim_size_y")
    sk.Visibility = False
    return sk


def make_tim(doc, tim_name, sketch):
    ext = doc.addObject("Part::Extrusion", tim_name)
    ext.Base = sketch
    ext.DirMode = "Normal"
    ext.LengthFwd = 0.35
    ext.Solid = True
    ext.Reversed = False
    ext.Symmetric = False
    ext.setExpression("LengthFwd", "TIM_Params.tim_thickness")
    return ext


def main():
    thickness, inp, out = parse_args(sys.argv[1:])
    print("=== add_tims: thickness=%.4g mm  input=%s  output=%s ===" % (thickness, inp, out))

    donor = os.path.abspath(inp)  # original file (has GuiDocument.xml) -> GUI donor
    if os.path.abspath(inp) == os.path.abspath(out) and os.path.exists(inp):
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = "%s.pre-TIM-%s.FCStd" % (os.path.splitext(inp)[0], ts)
        shutil.copy2(inp, bak)
        print("backup written:", bak)
        donor = os.path.abspath(bak)  # inp will be overwritten by saveAs, use the backup

    doc = FreeCAD.open(inp)
    by_label = {}
    for o in doc.Objects:
        by_label.setdefault(o.Label, []).append(o)

    make_params_sheet(doc, thickness)

    grp = doc.getObject("TIMs")
    if grp is None:
        grp = doc.addObject("App::DocumentObjectGroup", "TIMs")
    grp.addObject(doc.getObject("TIM_Params"))

    results = []
    for i, lbl in enumerate(DIE_LABELS, start=1):
        objs = by_label.get(lbl)
        if not objs:
            raise RuntimeError("die not found: %s" % lbl)
        die = objs[0]
        xmin, ymin, top_z, sx, sy = die_top_footprint(die)
        if abs(sx - 10.0) > 0.05 or abs(sy - 10.0) > 0.05:
            print("  WARN %s footprint %.3f x %.3f (expected 10x10)" % (lbl, sx, sy))
        tim_name = "TIM%03d" % i
        sk = make_tim_sketch(doc, "Sketch_%s" % tim_name, xmin, ymin, top_z)
        tim = make_tim(doc, tim_name, sk)
        grp.addObject(sk)
        grp.addObject(tim)
        results.append((tim_name, lbl, xmin, ymin, top_z))

    doc.recompute()

    print("\n=== verification ===")
    all_ok = True
    for tim_name, lbl, xmin, ymin, top_z in results:
        tim = doc.getObject(tim_name)
        sk = doc.getObject("Sketch_%s" % tim_name)
        bb = tim.Shape.BoundBox
        fc = sk.FullyConstrained
        nsol = len(tim.Shape.Solids)
        th = bb.ZMax - bb.ZMin
        ok = (nsol == 1 and fc and abs(th - thickness) < 1e-6)
        all_ok = all_ok and ok
        print("  %s <- %-16s solids=%d fully_constrained=%s  "
              "X[%.3f,%.3f] Y[%.3f,%.3f] Z[%.3f,%.3f] thick=%.4f  %s"
              % (tim_name, lbl, nsol, fc, bb.XMin, bb.XMax, bb.YMin, bb.YMax,
                 bb.ZMin, bb.ZMax, th, "OK" if ok else "FAIL"))

    if not all_ok:
        raise RuntimeError("one or more TIMs failed verification")

    doc.saveAs(out)
    print("\nsaved:", out)

    # freecadcmd strips GuiDocument.xml -> the file would open black in the GUI.
    # Re-inject correct GUI visibility (all parts shown, origins hidden) from the donor.
    print("\n=== repairing GUI visibility (mandatory) ===")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fix_fcstd_visibility
    rc = fix_fcstd_visibility.main([out, "--donor", donor, "--inplace"])
    if rc != 0:
        raise RuntimeError("GUI visibility repair failed (rc=%d)" % rc)

    print("ALL 8 TIMS OK")


main()
