#!/usr/bin/env python3
"""Driver: re-run the fin-density CFD sweep at 1200 LFM (6.096 m/s).

Overrides fin_density_sweep's inlet velocity and output root so the 400 LFM
baseline tree is untouched.  Extends to finer pitches because the optimal
spacing shrinks (~U^-1/2) at higher velocity.
"""
import sys

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
sys.path.insert(0, f"{ROOT}/scripts")
import fin_density_sweep as FD  # noqa: E402

FD.U_INLET = 6.096  # 1200 LFM approach velocity (3x the 400 LFM baseline)
FD.OUT_ROOT = (f"{ROOT}/ThermalSimExpansion11/thermal_runs/"
               "fin_density_sweep_1200lfm")

PITCHES = [0.0025, 0.0020, 0.0016, 0.0014, 0.0012, 0.0011,
           0.0010, 0.0009, 0.0008, 0.0007, 0.0006]

if __name__ == "__main__":
    print("U_inlet = %.3f m/s (%.0f LFM)  OUT=%s"
          % (FD.U_INLET, FD.U_INLET / (0.3048 / 60), FD.OUT_ROOT))
    FD.sweep(PITCHES)
