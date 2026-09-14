#!/usr/bin/env python3
"""Build the CFD-SWEEP-OPTIMAL vapor-chamber + finned heat-sink FCStd for the
Expansion8 GPU(300 W)+FPGA(50 W) stack, forced air 400 LFM (data-center).

This supersedes build_vaporchamber_fcstd.py, whose 115-fin / 1.0 mm-pitch /
42 mm-tall array came from the earlier ANALYTICAL optimum and stood 50 mm tall
(violating the 28 mm total-height constraint). The geometry here matches the
final Elmer-CFD -> CalculiX sweep conclusions run under the 28 mm cap:

  * fin-density sweep   -> 58 fins @ 2.0 mm pitch (G_eff peak)
  * fin-thickness sweep -> 0.5 mm fin thickness (Tj minimum)
  * base-thickness sweep-> 8 mm vapor-chamber base (Tj minimum)
  => fin height = 28 - 8 = 20 mm ; total heatsink stack = 28 mm.

Run under FreeCADCmd:
  /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
      scripts/build_vaporchamber_fcstd_sweep_optimal.py

It starts from the validated Expansion8 assembly (PCB + GPU/FPGA packages +
stiffener rings + TIM + BGA), REMOVES the old CombinedHeatsink box, and adds:

  * VaporChamber : 210 x 115 x 8 mm copper vapor-chamber base, seated on the
                   package tops at Z = 3.8 mm (near-isothermal spreader).
  * FinArray     : 58 copper plate fins, 0.5 mm thick, 2.0 mm pitch, 20 mm tall,
                   210 mm long, standing on the vapor chamber (Z 11.8 -> 31.8 mm).

Saved via the mandatory visibility wrapper so it opens with all parts shown,
origins hidden.
"""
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
    "Heatsink2_Optimal.FCStd")

# --- design point (final CFD-sweep optimum, 28 mm total-height constraint) -----
SEAT_Z = 3.8          # mm, package/stiffener top = old CombinedHeatsink bottom
BASE_X0 = 11.98       # mm, leading edge over the packages
BASE_L = 210.0        # mm, along flow (X)   = fin length (flow depth)
BASE_W = 115.0        # mm, span across fins (Y)
BASE_T = 8.0          # mm, vapor-chamber thickness (base-thickness-sweep optimum)
PCB_YC = 0.5 * (-40.306 + 77.768)     # 18.731 mm, PCB y-centre
BASE_Y0 = PCB_YC - 0.5 * BASE_W       # -38.769 mm

FIN_T = 0.5           # mm  (fin-thickness-sweep optimum)
FIN_PITCH = 2.0       # mm  (fin-density-sweep optimum) -> 1.5 mm gap
FIN_H = 20.0          # mm  = 28 - BASE_T (fits the 28 mm total-height cap)
N_FIN = int(round(BASE_W / FIN_PITCH))   # 58
TOTAL_H = BASE_T + FIN_H                  # mm, heatsink+VC stack height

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
    assert abs(TOTAL_H - 28.0) < 1e-9, "stack height must be 28 mm, got %g" % TOTAL_H
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    shutil.copyfile(DONOR, TARGET)       # keep donor GuiDocument for the wrapper
    doc = App.openDocument(TARGET)

    old = doc.getObject("CombinedHeatsink")
    if old is not None:
        doc.removeObject(old.Name)

    base = doc.addObject("Part::Feature", "VaporChamber")
    base.Label = "VaporChamber_Cu_base_8mm"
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
    farr.Label = "FinArray_Cu_%dfins_20mm" % N_FIN
    farr.Shape = Part.makeCompound(fins)
    _set_color(farr, CU_FIN)

    doc.recompute()

    # sanity: fins seated on base, within the PCB span, stack = 28 mm
    bb = farr.Shape.BoundBox
    assert bb.ZMin >= fin_top_z - 1e-6, "fins not seated on base"
    assert bb.ZMax <= SEAT_Z + TOTAL_H + 1e-6, "fins exceed 28 mm cap"
    assert bb.YMin >= -40.306 - 1e-6 and bb.YMax <= 77.768 + 1e-6, "fins off PCB"

    save_fcstd(doc, TARGET)
    print("OK wrote", TARGET)
    print("  VaporChamber: %gx%gx%g mm at Z=%g" % (BASE_L, BASE_W, BASE_T, SEAT_Z))
    print("  FinArray: %d Cu fins %gmm thick, %gmm pitch, %gmm tall (Z %g->%g)"
          % (N_FIN, FIN_T, FIN_PITCH, FIN_H, fin_top_z, fin_top_z + FIN_H))
    print("  total heatsink+VC stack height = %g mm (cap 28 mm)" % TOTAL_H)


if __name__ in ("__main__", "build_vaporchamber_fcstd_sweep_optimal"):
    main()
