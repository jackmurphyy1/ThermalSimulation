#!/usr/bin/env python3
"""Aluminium-conductivity sensitivity for the no-graphite dual-chip model.

Runs the coupled GPU(300 W) + FPGA(50 W) no-graphite stack at the C6 mesh
(h_xy = 1.7 mm, target_z = 0.24 mm) TWICE:

    * "before": aluminium heat-sink k = 201 W/mK  (AL6063 baseline)
    * "after" : aluminium heat-sink k = 402 W/mK  (doubled)

and reports, per chip, the junction temperature rise above ambient
(delta_T = Tj_abs - T_ambient) and the requested ratio

        delta_T_after / delta_T_before .

K_AL6063 is a single module global in solve_pcb1_stiffener; setting it there
updates the GPU heat sink (case_stiffener), the FPGA heat sink (dual solver)
AND heatsink_top_faces' aluminium-identification test simultaneously, so the
model stays self-consistent.  Only aluminium changes between the two runs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_gpu_fpga_dualchip as D                # noqa: E402
import solve_pcb1_stiffener as P                   # noqa: E402

H_XY_MM = 1.7
TARGET_Z_MM = 0.24
OUT_ROOT = HERE.parent / "ThermalSimExpansion7" / "thermal_runs" / "al_sensitivity"

T_AMB_C = 25.0    # ambient reference for the temperature rise (delta_T)


def run_one(k_al, name):
    P.K_AL6063 = float(k_al)
    r = D.run(target_z_mm=TARGET_Z_MM, max_cell_mm=H_XY_MM, write_vtu=False,
              name=name, out_root=OUT_ROOT, spreader=False)
    if r is None:
        raise SystemExit("solve failed for %s (k_Al=%.1f)" % (name, k_al))
    res = r[0] if isinstance(r, tuple) else r
    return res


def _rise(res, chip):
    return res[chip]["Tj_abs_C"] - T_AMB_C


def main():
    k0 = P.K_AL6063
    try:
        before = run_one(201.0, "nographite_C6_al_x1")
        after = run_one(402.0, "nographite_C6_al_x2")
    finally:
        P.K_AL6063 = k0    # restore baseline for any later import users

    print("\n=== Aluminium k-doubling sensitivity (no-graphite, C6 mesh) ===")
    print("ambient reference T = %.1f C   delta_T = Tj_abs - T_amb\n" % T_AMB_C)
    hdr = "%-6s %12s %12s %14s %14s %10s"
    print(hdr % ("chip", "Tj_before_C", "Tj_after_C",
                 "dT_before_K", "dT_after_K", "ratio"))
    ratios = {}
    for chip in ("GPU", "FPGA"):
        db = _rise(before, chip)
        da = _rise(after, chip)
        ratios[chip] = da / db
        print(hdr %
              (chip, "%.3f" % before[chip]["Tj_abs_C"],
               "%.3f" % after[chip]["Tj_abs_C"],
               "%.3f" % db, "%.3f" % da, "%.4f" % ratios[chip]))

    print("\ndelta_T_after / delta_T_before:")
    print("  GPU  = %.4f" % ratios["GPU"])
    print("  FPGA = %.4f" % ratios["FPGA"])

    summary = {
        "mesh": {"h_xy_mm": H_XY_MM, "target_z_mm": TARGET_Z_MM},
        "T_ambient_C": T_AMB_C,
        "k_Al_before": 201.0, "k_Al_after": 402.0,
        "before": {c: before[c]["Tj_abs_C"] for c in ("GPU", "FPGA")},
        "after": {c: after[c]["Tj_abs_C"] for c in ("GPU", "FPGA")},
        "dT_before": {c: _rise(before, c) for c in ("GPU", "FPGA")},
        "dT_after": {c: _rise(after, c) for c in ("GPU", "FPGA")},
        "ratio_after_over_before": ratios,
    }
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / "al_sensitivity_summary.json").write_text(json.dumps(summary, indent=2))
    print("\nWROTE", OUT_ROOT / "al_sensitivity_summary.json")


if __name__ == "__main__":
    main()
