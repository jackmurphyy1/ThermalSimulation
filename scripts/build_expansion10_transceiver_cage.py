#!/usr/bin/env python3
"""Expansion10: duplicate the final vapor-chamber heat-sink model and add the
4x transceiver cage as a solid block (heat source for the next thermal study).

Starts from ThermalSimExpansion9/Heatsink2_Optimal.FCStd (58 fins / 2.0 mm pitch
/ 0.5 mm / 8 mm vapor chamber, the final CFD-sweep optimum) and adds ONE solid
block, Label "4 Cage 2.0", representing the four 20 W optical transceivers that
sit at the FRONT EDGE of the PCB, just ahead of the heat-sink leading edge.

Placement is taken from the part "4 Cage 2.0" (obj Part__Feature13611) in
"Oriole GPU Hypercard copy.FCStd", using its position RELATIVE TO ITS OWN PCB.

CRITICAL FRAME NOTE
-------------------
In the Oriole file the PCB is nested under container "GPU Hypercard 2.0"
(translated by (-76.727, -25.771, -36.8)), while "4 Cage 2.0" hangs directly off
the identity-placed "Oriole Box Assembly". So the two objects live in DIFFERENT
effective frames -- comparing their raw Shape.BoundBoxes is meaningless. Using
getGlobalPlacement-composed TRUE global bounding boxes:

  4 Cage 2.0 (true global):  X[-158.250,-66.790] Y[-53.104,41.104] Z[-38.100,-21.050]
  Oriole PCB (true global):  X[-150.250, 150.250] Y[-66.077,51.996] Z[-36.800,-35.300]

=> cage RELATIVE to its PCB:
     front overhang  = cageXmin - pcbXmin = -8.000 mm   (8 mm past the front edge)
     span offset     = cageYmin - pcbYmin = 12.973 mm
     cage bottom     = cageZmin - pcbZtop = -2.800 mm   (2.8 mm below the board top)
     cage top        = cageZmax - pcbZtop = 14.250 mm   (14.25 mm above the board top)
     footprint       = 91.460 (X) x 94.208 (Y) mm       (the cage perimeter)

Block built here (per user spec):
  * perimeter (X-Y) = the cage footprint, placed at the cage's exact position
    relative to the PCB (reproduced on the thermal file's PCB);
  * height = distance from the PCB TOP to the cage TOP = 14.250 mm; the block is
    seated on the PCB top surface and rises to the cage top.

Run under FreeCADCmd:
  /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
      scripts/build_expansion10_transceiver_cage.py
"""
import math
import os
import shutil
import sys

import FreeCAD as App
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fcstd_save import save_and_verify  # noqa: E402

ROOT = os.path.dirname(HERE)
DONOR = os.path.join(ROOT, "ThermalSimExpansion9", "Heatsink2_Optimal.FCStd")
TARGET = os.path.join(ROOT, "ThermalSimExpansion10", "Heatsink2_Optimal_4Cage.FCStd")

# --- "4 Cage 2.0" placement RELATIVE TO ITS PCB (from Oriole true-global bbox) --
CAGE_LX = 91.460          # mm, footprint length along flow (X)   = cage perimeter
CAGE_LY = 94.208          # mm, footprint span (Y)                = cage perimeter
REL_XMIN = -8.000         # mm, cage front edge vs PCB front edge (front overhang)
REL_YMIN = 12.973         # mm, cage Ymin vs PCB Ymin
REL_ZTOP = 14.250         # mm, cage TOP above PCB TOP  == height (PCB top -> cage top)

CAGE_RGB = (0.55, 0.57, 0.60)   # brushed-metal grey for the cage

# --- cage heat-sink: a BARE copper fin stack (NO vapor chamber) on the block ---
HS_LEN_X = 80.0          # mm, heat-sink length along flow (X)
HS_FIN_PITCH = 2.0       # mm, SAME pitch as the main optimized array
HS_FIN_T = 0.5           # mm, SAME fin thickness as the main array (identical channels)
MAIN_FIN_Y0 = -38.769    # mm, main FinArray first-fin Ymin (PCB_YC - 0.5*115 mm);
#                          the cage fins use this same grid so channels LINE UP.
MAIN_TOP_Z = 31.80       # mm, main FinArray top; cage heat-sink top lines up here.
FIN_RGB = (0.85, 0.55, 0.25)   # copper


def _set_color(obj, rgb):
    vo = getattr(obj, "ViewObject", None)
    if vo is not None:
        try:
            vo.ShapeColor = rgb
        except Exception:
            pass


def _pcb_top_frame(doc):
    """Return (Xmin, Ymin, Ztop) of the thermal PCB in true global coords."""
    for o in doc.Objects:
        if o.Label == "PCB_1.step":
            gp = o.getGlobalPlacement()
            sh = o.Shape.copy()
            sh.transformShape(gp.multiply(o.Placement.inverse()).toMatrix(), False, False)
            bb = sh.BoundBox
            return bb.XMin, bb.YMin, bb.ZMax
    raise RuntimeError("PCB_1.step not found in donor")


def main():
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    shutil.copyfile(DONOR, TARGET)       # keep donor GuiDocument for the wrapper
    doc = App.openDocument(TARGET)

    pcb_x0, pcb_y0, pcb_ztop = _pcb_top_frame(doc)

    # cage placed at its exact position relative to THIS PCB; seated on PCB top.
    x0 = pcb_x0 + REL_XMIN
    y0 = pcb_y0 + REL_YMIN
    z0 = pcb_ztop                    # seated on the PCB top surface
    height = REL_ZTOP                # PCB top -> cage top

    if doc.getObject("Cage4Transceivers") is not None:
        doc.removeObject("Cage4Transceivers")

    cage = doc.addObject("Part::Feature", "Cage4Transceivers")
    cage.Label = "4 Cage 2.0"
    cage.Shape = Part.makeBox(CAGE_LX, CAGE_LY, height, App.Vector(x0, y0, z0))
    _set_color(cage, CAGE_RGB)

    doc.recompute()

    bb = cage.Shape.BoundBox
    assert abs(bb.XLength - CAGE_LX) < 1e-6 and abs(bb.YLength - CAGE_LY) < 1e-6
    assert abs(bb.ZMin - pcb_ztop) < 1e-6 and abs(bb.ZLength - height) < 1e-6

    # --- cage heat-sink: bare fin stack on the block top, NO vapor chamber ------
    block_top_z = z0 + height                 # 15.75  (fins sit here)
    block_back_x = x0 + CAGE_LX               # 9.937  (downstream edge = block "back")
    block_ymax = y0 + CAGE_LY                 # 66.875
    hs_x0 = block_back_x - HS_LEN_X           # front of the 80 mm sink (back aligned)
    hs_h = MAIN_TOP_Z - block_top_z           # 16.05  (tops line up with main sink)
    assert hs_h > 0, "block top already at/above the main heat-sink top"

    # fins on the MAIN grid (same pitch AND phase) that fit within the block Y-span
    i_lo = int(math.ceil((y0 - MAIN_FIN_Y0) / HS_FIN_PITCH - 1e-9))
    i_hi = int(math.floor((block_ymax - HS_FIN_T - MAIN_FIN_Y0) / HS_FIN_PITCH + 1e-9))
    fins = []
    for i in range(i_lo, i_hi + 1):
        yi = MAIN_FIN_Y0 + i * HS_FIN_PITCH
        fins.append(Part.makeBox(HS_LEN_X, HS_FIN_T, hs_h,
                                 App.Vector(hs_x0, yi, block_top_z)))
    n_hs = len(fins)

    if doc.getObject("CageHeatsink") is not None:
        doc.removeObject("CageHeatsink")
    hs = doc.addObject("Part::Feature", "CageHeatsink")
    hs.Label = "CageHeatsink_Cu_%dfins_%.1fmm" % (n_hs, hs_h)
    hs.Shape = Part.makeCompound(fins)
    _set_color(hs, FIN_RGB)
    doc.recompute()

    hbb = hs.Shape.BoundBox
    assert abs(hbb.ZMax - MAIN_TOP_Z) < 1e-6, "cage-sink top must line up with main top"
    assert abs(hbb.ZMin - block_top_z) < 1e-6, "cage-sink must sit on the block top"
    assert abs(hbb.XMax - block_back_x) < 1e-6, "cage-sink back must line up with block back"
    assert abs(hbb.XLength - HS_LEN_X) < 1e-6, "cage-sink length must be 80 mm"

    save_and_verify(doc, TARGET)
    print("OK wrote", TARGET)
    print("  PCB top frame: Xmin=%.3f Ymin=%.3f Ztop=%.3f" % (pcb_x0, pcb_y0, pcb_ztop))
    print("  4 Cage 2.0 block: %.3f x %.3f x %.3f mm" % (CAGE_LX, CAGE_LY, height))
    print("    X:[%.3f,%.3f]  Y:[%.3f,%.3f]  Z:[%.3f,%.3f]"
          % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    print("    front overhang past PCB edge = %.3f mm | height PCB-top->cage-top = %.3f mm"
          % (-REL_XMIN, height))
    print("  CageHeatsink: %d Cu fins, %.1f mm pitch, %.1f mm thick, %.1f mm tall, %.0f mm long"
          % (n_hs, HS_FIN_PITCH, HS_FIN_T, hs_h, HS_LEN_X))
    print("    X:[%.3f,%.3f]  Y:[%.3f,%.3f]  Z:[%.3f,%.3f]  (top lines up with main sink @ %.2f)"
          % (hbb.XMin, hbb.XMax, hbb.YMin, hbb.YMax, hbb.ZMin, hbb.ZMax, MAIN_TOP_Z))


if __name__ in ("__main__", "build_expansion10_transceiver_cage"):
    main()
