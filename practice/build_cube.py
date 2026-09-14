#!/usr/bin/env python3
"""Build a parametric 20 x 20 x 20 mm cube (Sketch -> Pad, PartDesign).

Every dimension is driven by a `Params` spreadsheet and bound with
setExpression, so perturbing Params.size rebuilds the whole solid. The
sketch is a fully-constrained 20 x 20 square; the Pad extrudes it by the
same `size` to make the cube.

Run headless (NOT plain python):
  /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd \
      practice/build_cube.py
"""
import os
import sys

import FreeCAD as App
import Part
import Sketcher

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "cube_20mm.FCStd")
# The mandatory save chokepoint: saves AND runs the make_visible gate, raising
# unless it prints [verify] PASS. Never call doc.saveAs directly.
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
from fcstd_save import save_and_verify


def log(*a):
    os.write(1, ((" ".join(str(x) for x in a)) + "\n").encode("utf-8", "replace"))


def build():
    doc = App.newDocument("cube_20mm")

    # --- Params: single source of truth for every dimension ---------------
    sheet = doc.addObject("Spreadsheet::Sheet", "Params")
    sheet.set("A1", "size")
    sheet.set("B1", "20 mm")
    sheet.setAlias("B1", "size")
    doc.recompute()

    # --- PartDesign Body + Sketch on XY plane -----------------------------
    body = doc.addObject("PartDesign::Body", "Body_Cube")
    sk = doc.addObject("Sketcher::SketchObject", "Sk_square")
    sk.AttachmentSupport = [(doc.getObject("XY_Plane"), "")] if doc.getObject("XY_Plane") else []
    sk.MapMode = "FlatFace" if sk.AttachmentSupport else "Deactivated"
    body.addObject(sk)

    # Rectangle: bottom-left corner at the sketch origin -------------------
    import FreeCAD as _App
    V = _App.Vector
    sk.addGeometry(Part.LineSegment(V(0, 0, 0), V(20, 0, 0)), False)   # 0 bottom
    sk.addGeometry(Part.LineSegment(V(20, 0, 0), V(20, 20, 0)), False)  # 1 right
    sk.addGeometry(Part.LineSegment(V(20, 20, 0), V(0, 20, 0)), False)  # 2 top
    sk.addGeometry(Part.LineSegment(V(0, 20, 0), V(0, 0, 0)), False)    # 3 left

    # Close the loop (coincident consecutive endpoints)
    sk.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
    sk.addConstraint(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
    # Orientation
    sk.addConstraint(Sketcher.Constraint("Horizontal", 0))
    sk.addConstraint(Sketcher.Constraint("Horizontal", 2))
    sk.addConstraint(Sketcher.Constraint("Vertical", 1))
    sk.addConstraint(Sketcher.Constraint("Vertical", 3))
    # Pin bottom-left corner to the sketch origin (RootPoint == geo -1, pt 1)
    sk.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))

    # Size constraints, named so we can bind them to Params ----------------
    cw = sk.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 20.0))
    sk.renameConstraint(cw, "width")
    ch = sk.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, 20.0))
    sk.renameConstraint(ch, "height")
    sk.setExpression("Constraints.width", "Params.size")
    sk.setExpression("Constraints.height", "Params.size")
    doc.recompute()

    dof = sk.solve()
    log("[build] sketch solve rc=%d (0=OK) FullyConstrained=%s"
        % (dof, sk.FullyConstrained))

    # --- Pad the square by `size` to make the cube ------------------------
    pad = doc.addObject("PartDesign::Pad", "Pad_Cube")
    pad.Profile = sk
    pad.setExpression("Length", "Params.size")
    pad.Length = 20.0
    body.Tip = pad
    sk.Visibility = False
    doc.recompute()

    # --- Report actual geometry -------------------------------------------
    shp = pad.Shape
    bb = shp.BoundBox
    log("[build] Pad valid=%s vol=%.3f mm^3 bbox=%.3f x %.3f x %.3f mm"
        % (shp.isValid(), shp.Volume, bb.XLength, bb.YLength, bb.ZLength))

    doc.recompute()
    # HARD GATE: the ONLY save path. save_and_verify() does doc.saveAs, restores
    # GUI visibility, then runs make_visible.py and RAISES unless it prints
    # [verify] PASS. If this line returns, the file is guaranteed visible.
    save_and_verify(doc, OUT)
    log("[build] saved + visibility gate PASSED -> %s" % OUT)
    return doc


def main():
    build()
    return 0


rc = 3
try:
    rc = main()
except Exception:
    import traceback
    traceback.print_exc()
    rc = 3
os.write(2, b"")
os._exit(rc if isinstance(rc, int) else 0)
