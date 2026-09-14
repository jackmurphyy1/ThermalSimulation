#!/usr/bin/env python3
"""Bake the CFD-optimized fin geometry for BOTH heat-sinks of the
GPU + FPGA + transceiver-cage thermal card, at the REVERSED 1200 LFM
(6.096 m/s) operating point.

This is the PARAMETRIC DEFINITION of the optimized card. It starts from the
Expansion10 donor (PCB + GPU/FPGA packages + stiffeners + TIM + BGA +
VaporChamber base + "4 Cage 2.0" block), REPLACES the two OLD fin arrays with
the two just-completed CFD-optimization results, and adds an
`OptimizationParameters` spreadsheet capturing the design point.

Two CFD fin-optimization studies drive the new geometry:

  MAIN vapor-chamber sink  (fin-thickness sweep at 1200 LFM reversed)
    * fin-density study    -> ~105 fins  (58 was the 400 LFM optimum; the
                              denser Bejan spacing at 3x approach velocity)
    * fin-thickness sweep  -> 0.30 mm    (real-cooling optimum, G_real peak
                              63.3 W/K; the old 0.5 mm was suboptimal)
    * fin height 20 mm unchanged -> 8 mm base + 20 mm fin = 28 mm cap.

  CAGE (transceiver) bare-Cu sink  (fin-density + fin-thickness sweeps)
    * fin-density study    -> 87 fins    (cage was UNDER-finned at 47;
                              G_eff saturates ~77-87 fins)
    * fin-thickness sweep  -> 0.50 mm    (real-cooling optimum; chokes by
                              0.65 mm)
    * fin height 16.05 mm  -> block top -> main-sink top, so the cage-sink
                              top lines up with the main FinArray top at 31.80.

Everything ELSE (PCB, packages, TIM, BGA, VaporChamber, Cage4Transceivers
block) is kept untouched.

Run under FreeCADCmd:
  /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
      scripts/build_optimized_heatsinks_1200lfm.py

Saved via the mandatory visibility wrapper (`save_and_verify`) so it opens
with all parts shown and origins/sketches/spreadsheets hidden.
"""
import os
import shutil
import sys

import FreeCAD as App
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fcstd_save import save_and_verify  # noqa: E402

ROOT = os.path.dirname(HERE)
DONOR = os.path.join(ROOT, "ThermalSimExpansion10", "Heatsink2_Optimal_4Cage.FCStd")
TARGET = os.path.join(ROOT, "ThermalSimExpansion11", "Heatsinks_Optimized_1200LFM.FCStd")

# ============================ DESIGN POINT ===================================
# Operating point ------------------------------------------------------------
OP_POINT = "reversed 1200 LFM"
OP_SPEED = 6.096          # m/s  (1200 LFM data-center air, reversed -X flow)

# --- MAIN vapor-chamber sink : rebuild FinArray (keep VaporChamber base) -----
MAIN_N_FIN = 105          # fin-density study optimum at 1200 LFM (was 58)
MAIN_BASE_W = 115.0       # mm, base span across the fins (Y)
MAIN_FIN_PITCH = MAIN_BASE_W / MAIN_N_FIN   # 1.09524 mm
MAIN_FIN_T = 0.30         # mm, fin-thickness sweep real-cooling optimum (G_real=63.3 W/K)
MAIN_FIN_H = 20.0         # mm, unchanged (8 mm base + 20 mm fin = 28 mm total-height cap)
MAIN_FIN_L = 210.0        # mm, along X (flow direction) = base length
MAIN_BASE_T = 8.0         # mm, vapor-chamber base thickness (context/parameters)
MAIN_TOTAL_STACK = MAIN_BASE_T + MAIN_FIN_H   # 28 mm

# --- CAGE (transceiver) bare-Cu sink : rebuild CageHeatsink (keep the block) -
CAGE_N_FIN = 87           # fin-density study optimum (cage under-finned at 47)
CAGE_ARR_W = 92.5         # mm, nominal fin-array width (87 * pitch)
CAGE_FIN_PITCH = CAGE_ARR_W / CAGE_N_FIN     # 1.06322 mm
CAGE_FIN_T = 0.50         # mm, cage fin-thickness sweep real-cooling optimum
CAGE_FIN_L = 80.0         # mm, along X (flow depth), back-aligned to block downstream edge

# Colours --------------------------------------------------------------------
CU_FIN = (0.85, 0.55, 0.25)   # copper (both optimized fin arrays)

EPS = 1e-6


def _set_color(obj, rgb):
    vo = getattr(obj, "ViewObject", None)
    if vo is not None:
        try:
            vo.ShapeColor = rgb
        except Exception:
            pass


def _bbox(doc, name):
    """Return the BoundBox of an existing donor object, or raise if missing."""
    o = doc.getObject(name)
    if o is None:
        raise RuntimeError("donor object %r not found" % name)
    return o.Shape.BoundBox


def _add_optimization_sheet(doc):
    """Add the OptimizationParameters spreadsheet capturing the design point."""
    if doc.getObject("OptimizationParameters") is not None:
        doc.removeObject("OptimizationParameters")
    sheet = doc.addObject("Spreadsheet::Sheet", "OptimizationParameters")
    sheet.Label = "OptimizationParameters"

    rows = [
        ("Parameter", "Value", "Unit"),
        ("main_N_FIN", "%d" % MAIN_N_FIN, "count"),
        ("main_pitch", "%.4f" % MAIN_FIN_PITCH, "mm"),
        ("main_fin_t", "%.2f" % MAIN_FIN_T, "mm"),
        ("main_fin_h", "%.2f" % MAIN_FIN_H, "mm"),
        ("main_fin_L", "%.1f" % MAIN_FIN_L, "mm"),
        ("base_t", "%.1f" % MAIN_BASE_T, "mm"),
        ("total_stack", "%.1f" % MAIN_TOTAL_STACK, "mm"),
        ("cage_N_FIN", "%d" % CAGE_N_FIN, "count"),
        ("cage_pitch", "%.4f" % CAGE_FIN_PITCH, "mm"),
        ("cage_fin_t", "%.2f" % CAGE_FIN_T, "mm"),
        ("cage_fin_h", "16.05", "mm"),
        ("cage_fin_L", "%.1f" % CAGE_FIN_L, "mm"),
        ("operating_point", OP_POINT, "%.3f m/s" % OP_SPEED),
    ]
    for r, (a, b, c) in enumerate(rows, start=1):
        sheet.set("A%d" % r, a)
        sheet.set("B%d" % r, b)
        # Force text so a unit expression like "6.096 m/s" is not auto-parsed
        # by FreeCAD into a Quantity (which would normalize it to mm/s).
        sheet.set("C%d" % r, ("'" + c) if ("/" in c or " " in c) else c)
    return sheet


def main():
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    shutil.copyfile(DONOR, TARGET)       # keep donor GuiDocument for the wrapper
    doc = App.openDocument(TARGET)

    # ---- read the frames of the parts we KEEP (never hard-coded) ------------
    vc = _bbox(doc, "VaporChamber")
    base_x0 = vc.XMin                    # 11.980
    base_y0 = vc.YMin                    # -38.769
    base_top_z = vc.ZMax                 # 11.800  (fins stand here)
    main_top_z = base_top_z + MAIN_FIN_H  # 31.800  (the height alignment datum)

    cage = _bbox(doc, "Cage4Transceivers")
    block_x0 = cage.XMin                 # -81.523
    block_y0 = cage.YMin                 # -27.333
    block_top_z = cage.ZMax              # 15.750  (cage fins stand here)
    block_back_x = cage.XMax             # 9.937   (downstream edge)
    block_ylen = cage.YLength            # 94.208

    # ======================= MAIN sink : new FinArray ========================
    old = doc.getObject("FinArray")
    if old is not None:
        doc.removeObject(old.Name)

    main_fins = []
    for i in range(MAIN_N_FIN):
        y = base_y0 + i * MAIN_FIN_PITCH
        main_fins.append(Part.makeBox(MAIN_FIN_L, MAIN_FIN_T, MAIN_FIN_H,
                                      App.Vector(base_x0, y, base_top_z)))
    farr = doc.addObject("Part::Feature", "FinArray")
    farr.Label = "FinArray_Cu_%dfins_0p%02dmm" % (MAIN_N_FIN, round(MAIN_FIN_T * 100))
    farr.Shape = Part.makeCompound(main_fins)
    _set_color(farr, CU_FIN)

    # ======================= CAGE sink : new CageHeatsink ====================
    old = doc.getObject("CageHeatsink")
    if old is not None:
        doc.removeObject(old.Name)

    hs_x0 = block_back_x - CAGE_FIN_L            # back-aligned to block downstream edge
    hs_h = main_top_z - block_top_z              # 16.05  (top lines up with main sink)
    array_y0 = block_y0 + (block_ylen - CAGE_ARR_W) / 2.0   # 92.5 mm array centered in block
    assert hs_h > 0, "block top already at/above the main sink top"

    cage_fins = []
    for i in range(CAGE_N_FIN):
        y = array_y0 + i * CAGE_FIN_PITCH
        cage_fins.append(Part.makeBox(CAGE_FIN_L, CAGE_FIN_T, hs_h,
                                      App.Vector(hs_x0, y, block_top_z)))
    hs = doc.addObject("Part::Feature", "CageHeatsink")
    hs.Label = "CageHeatsink_Cu_%dfins_0p%02dmm" % (CAGE_N_FIN, round(CAGE_FIN_T * 100))
    hs.Shape = Part.makeCompound(cage_fins)
    _set_color(hs, CU_FIN)

    # ======================= OptimizationParameters sheet ====================
    sheet = _add_optimization_sheet(doc)

    doc.recompute()

    # ============================ VERIFICATION ===============================
    mbb = farr.Shape.BoundBox
    # main fins seated on the base, within the 115 mm base width, top = 31.80
    assert abs(mbb.ZMin - base_top_z) < EPS, "main fins not seated on base top"
    assert abs(mbb.ZMax - main_top_z) < EPS, "main sink top must be %.3f" % main_top_z
    assert len(farr.Shape.Solids) == MAIN_N_FIN, "expected %d main fins" % MAIN_N_FIN
    last_main_ymax = base_y0 + (MAIN_N_FIN - 1) * MAIN_FIN_PITCH + MAIN_FIN_T
    assert mbb.YMax <= base_y0 + MAIN_BASE_W + EPS, "main fins exceed 115 mm base width"
    assert abs(mbb.YMax - last_main_ymax) < 1e-4
    assert abs(mbb.XLength - MAIN_FIN_L) < EPS, "main fin length must be 210 mm"

    cbb = hs.Shape.BoundBox
    # cage fins: top lines up with main (31.80), on block top, back-aligned, 80 mm, all fit
    assert abs(cbb.ZMax - main_top_z) < EPS, "cage-sink top must line up with main (%.3f)" % main_top_z
    assert abs(cbb.ZMin - block_top_z) < EPS, "cage-sink must sit on the block top"
    assert abs(cbb.XMax - block_back_x) < EPS, "cage-sink back must line up with block back"
    assert abs(cbb.XLength - CAGE_FIN_L) < EPS, "cage-sink length must be 80 mm"
    assert len(hs.Shape.Solids) == CAGE_N_FIN, "expected %d cage fins" % CAGE_N_FIN
    assert cbb.YMin >= block_y0 - EPS, "cage fins spill past block Ymin"
    assert cbb.YMax <= block_y0 + block_ylen + EPS, "cage fins spill past block Ymax"
    assert abs(hs_h - 16.05) < 1e-4, "cage fin height must be 16.05 mm, got %.4f" % hs_h

    save_and_verify(doc, TARGET)

    # ============================== SUMMARY ==================================
    print("OK wrote", TARGET)
    print("  [frames read from donor, parts KEPT]")
    print("    VaporChamber      base_x0=%.3f base_y0=%.3f base_top_z=%.3f"
          % (base_x0, base_y0, base_top_z))
    print("    Cage4Transceivers block_x0=%.3f block_y0=%.3f block_top_z=%.3f block_back_x=%.3f block_Ylen=%.3f"
          % (block_x0, block_y0, block_top_z, block_back_x, block_ylen))
    print("  [MAIN sink] FinArray  '%s'" % farr.Label)
    print("    %d Cu fins, pitch=%.5f mm, thick=%.2f mm, tall=%.1f mm, long=%.1f mm"
          % (MAIN_N_FIN, MAIN_FIN_PITCH, MAIN_FIN_T, MAIN_FIN_H, MAIN_FIN_L))
    print("    X:[%.3f,%.3f]  Y:[%.3f,%.3f]  Z:[%.3f,%.3f]  solids=%d"
          % (mbb.XMin, mbb.XMax, mbb.YMin, mbb.YMax, mbb.ZMin, mbb.ZMax, len(farr.Shape.Solids)))
    print("    last-fin Ymax=%.3f <= base Ymax=%.3f (fits 115 mm width)"
          % (mbb.YMax, base_y0 + MAIN_BASE_W))
    print("  [CAGE sink] CageHeatsink  '%s'" % hs.Label)
    print("    %d Cu fins, pitch=%.5f mm, thick=%.2f mm, tall=%.2f mm, long=%.1f mm"
          % (CAGE_N_FIN, CAGE_FIN_PITCH, CAGE_FIN_T, hs_h, CAGE_FIN_L))
    print("    array centered in block: array_y0=%.3f (block_y0=%.3f, +%.3f)"
          % (array_y0, block_y0, (block_ylen - CAGE_ARR_W) / 2.0))
    print("    X:[%.3f,%.3f]  Y:[%.3f,%.3f]  Z:[%.3f,%.3f]  solids=%d"
          % (cbb.XMin, cbb.XMax, cbb.YMin, cbb.YMax, cbb.ZMin, cbb.ZMax, len(hs.Shape.Solids)))
    print("  [ALIGNMENT] main sink top Z = %.3f ; cage sink top Z = %.3f  (lined up)"
          % (mbb.ZMax, cbb.ZMax))
    print("  [OptimizationParameters] %d rows, operating point = %s (%.3f m/s)"
          % (14, OP_POINT, OP_SPEED))
    for r in range(1, 15):
        a = sheet.get("A%d" % r)
        b = sheet.get("B%d" % r)
        c = sheet.get("C%d" % r)
        print("      %-16s %-18s %s" % (a, b, c))


if __name__ in ("__main__", "build_optimized_heatsinks_1200lfm"):
    main()
