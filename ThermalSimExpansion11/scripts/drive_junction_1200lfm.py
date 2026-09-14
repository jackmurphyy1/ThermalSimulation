#!/usr/bin/env python3
"""Stage 2 driver: aggregate the 1200 LFM CFD sweep and run the CalculiX
junction-temperature solve per fin count, writing a 1200 LFM summary.

Overrides fin_density_finish's paths so the 400 LFM baseline is untouched.
"""
import sys

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
sys.path.insert(0, f"{ROOT}/scripts")
import fin_density_finish as FF  # noqa: E402

TREE = f"{ROOT}/ThermalSimExpansion11/thermal_runs/fin_density_sweep_1200lfm"
FF.SWEEP = TREE
FF.CFD = f"{TREE}/cfd"
FF.AGG = f"{TREE}/fin_density_summary.json"

if __name__ == "__main__":
    rows = FF.aggregate()
    print("aggregated %d CFD points from %s" % (len(rows), FF.CFD))
    rows = FF.run_calculix(rows)
    print("wrote", FF.AGG)
