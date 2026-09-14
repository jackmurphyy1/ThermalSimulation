#!/usr/bin/env python3
"""Build the OPTIMAL vapor-chamber + finned heat-sink FCStd for the Expansion8
GPU(300 W)+FPGA(50 W) stack (forced air 1000 ft/min).

Run under FreeCADCmd:
  /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
      scripts/build_vaporchamber_fcstd.py

It starts from the validated Expansion8 assembly (PCB + GPU/FPGA packages +
stiffener rings + TIM + BGA), REMOVES the old 27 mm CombinedHeatsink box, and
adds the redesigned top side:

  * VaporChamber : 210 x 115 x 8 mm copper vapor-chamber base, seated on the
                   package tops at Z = 3.8 mm (near-isothermal spreader).
  * FinArray     : 115 copper plate fins, 0.5 mm thick, 1.0 mm pitch, 42 mm tall,
                   210 mm long, standing on the vapor chamber (Z 11.8 -> 53.8 mm).

Geometry matches the CalculiX/finned-model design point exactly (footprint from
base_footprint(210,115); fins from finned_h_model W115/H42/p1.0).  Saved via the
mandatory visibility wrapper so it opens with all parts shown, origins hidden.
"""
import math
import os
import shutil
import sys

import FreeCAD as App
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fcstd_save import save_fcstd  # noqa: E402

ROOT = os.path.dirname(HERE)
DONOR = os.path.join(
    ROOT, "ThermalSimExpansion8",
    "thermal_hypercard_gpu_ceramic_pcb_stiffener_fpga_nographite_combined_heatsink.FCStd")
TARGET = os.path.join(
    ROOT, "ThermalSimExpansion9",
    "Heatsink1.FCStd")

# --- design point (matches solve_vaporchamber_1000fpm.py OPT + base_footprint) --
SEAT_Z = 3.8          # mm, package/stiffener top = old CombinedHeatsink bottom
BASE_X0 = 11.98       # mm, leading edge over the packages
BASE_L = 210.0        # mm, along flow (X)
BASE_W = 115.0        # mm, span across fins (Y)
BASE_T = 8.0          # mm, vapor-chamber thickness
PCB_YC = 0.5 * (-40.306 + 77.768)     # 18.731 mm, PCB y-centre
BASE_Y0 = PCB_YC - 0.5 * BASE_W       # -38.769 mm

FIN_T = 0.5           # mm
FIN_PITCH = 1.0       # mm  -> 0.5 mm gap
FIN_H = 42.0          # mm
N_FIN = int(round(BASE_W / FIN_PITCH))   # 115

CU_BASE = (0.72, 0.45, 0.20)
CU_FIN = (0.85, 0.55, 0.25)


def _set_color(obj, rgb):
    vo = getattr(obj, "ViewObject", None)
    if vo is not None:
        try:
            vo.ShapeColor = rgb
        except Exception:
            pass


def main():
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    shutil.copyfile(DONOR, TARGET)       # keep donor GuiDocument for the wrapper
    doc = App.openDocument(TARGET)

    old = doc.getObject("CombinedHeatsink")
    if old is not None:
        doc.removeObject(old.Name)

    base = doc.addObject("Part::Feature", "VaporChamber")
    base.Label = "VaporChamber_Cu_base"
    base.Shape = Part.makeBox(BASE_L, BASE_W, BASE_T,
                              App.Vector(BASE_X0, BASE_Y0, SEAT_Z))
    _set_color(base, CU_BASE)

    fin_top_z = SEAT_Z + BASE_T
    fins = []
    for i in range(N_FIN):
        y = BASE_Y0 + i * FIN_PITCH
        fins.append(Part.makeBox(BASE_L, FIN_T, FIN_H,
                                 App.Vector(BASE_X0, y, fin_top_z)))
    farr = doc.addObject("Part::Feature", "FinArray")
    farr.Label = "FinArray_Cu_%dfins" % N_FIN
    farr.Shape = Part.makeCompound(fins)
    _set_color(farr, CU_FIN)

    doc.recompute()

    # sanity: fin field within the PCB and above the base
    bb = farr.Shape.BoundBox
    assert bb.ZMin >= fin_top_z - 1e-6, "fins not seated on base"
    assert bb.YMin >= -40.306 - 1e-6 and bb.YMax <= 77.768 + 1e-6, "fins off PCB"

    save_fcstd(doc, TARGET)
    print("OK wrote", TARGET)
    print("  VaporChamber: %gx%gx%g mm at Z=%g" % (BASE_L, BASE_W, BASE_T, SEAT_Z))
    print("  FinArray: %d Cu fins %gmm thick, %gmm pitch, %gmm tall (Z %g->%g)"
          % (N_FIN, FIN_T, FIN_PITCH, FIN_H, fin_top_z, fin_top_z + FIN_H))


if __name__ in ("__main__", "build_vaporchamber_fcstd"):
    main()
