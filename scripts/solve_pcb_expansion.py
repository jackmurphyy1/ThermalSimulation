#!/usr/bin/env python3
"""ThermalSimExpansion4_PCB: split-die stack on a realistic low-loss NIC PCIe board.

Identical physics to solve_splitdies_powersweep.py EXCEPT the bottom PCB layer:
  * geometry -> one 300.5 x 86.869 mm rectangle, offset so the GPU right edge is
    79.500 mm inboard of the PCB right edge and the GPU top edge is 12.725 mm
    inboard of the PCB top edge (the die/substrate/spreader/heatsink stack stays
    centered on the origin, matching the FCStd).
  * material -> ORTHOTROPIC low-loss NIC laminate, k_xy = 65, k_z = 0.5 W/mK
    (was isotropic FR4 k = 0.3), representing a ~14-layer 100G-PAM4 / PCIe-Gen6
    stackup (Megtron/Tachyon-class dielectric + ~15-20% copper).

Run: 300 W total, equal split (150 W/die).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S  # noqa: E402
from solve_stack_case import MM         # noqa: E402

# --- realistic NIC PCB (orthotropic) ---
K_PCB_XY = 65.0   # in-plane  (copper-plane dominated)
K_PCB_Z = 0.5     # through-plane (dielectric dominated)

# --- new PCB geometry (mm), derived exactly like the FCStd Params ---
GPU_X, GPU_Y = 43.6, 44.6        # die pad outer extents -> +/-21.8, +/-22.3
PCB_X, PCB_Y = 300.5, 86.869
EDGE_X, EDGE_Y = 79.5, 12.725    # GPU edge -> PCB edge clearances
OFF_X = GPU_X / 2 + EDGE_X - PCB_X / 2   # -48.95
OFF_Y = GPU_Y / 2 + EDGE_Y - PCB_Y / 2   # -8.4095

PCB_REGION = ((OFF_X - PCB_X / 2) * MM, (OFF_X + PCB_X / 2) * MM,
              (OFF_Y - PCB_Y / 2) * MM, (OFF_Y + PCB_Y / 2) * MM)

POWER_W = 300.0


def case_pcb_expansion(power_W):
    c = S.case_splitdies(power_W)
    c["name"] = "hypercard_gpu_pcb_expansion_%dW" % round(power_W)
    c["fcstd"] = ("ThermalSimExpansion4_PCB/"
                  "thermal_hypercard_gpu_ceramic_pcb_expansion.FCStd")
    for L in c["layers"]:
        if L["name"] == "pcb":
            L["regions"] = [PCB_REGION]
            L["mat"] = ("ortho", K_PCB_XY, K_PCB_Z)
    return c


def main():
    out_root = HERE.parent / "ThermalSimExpansion4_PCB" / "thermal_runs"
    out_root.mkdir(parents=True, exist_ok=True)
    case = case_pcb_expansion(POWER_W)
    r = S.run_one(case, out_root)
    if r is None:
        print("SOLVE FAILED")
        return 1
    r["pcb_k_xy_WmK"] = K_PCB_XY
    r["pcb_k_z_WmK"] = K_PCB_Z
    r["pcb_dims_mm"] = [PCB_X, PCB_Y, 1.6]
    r["pcb_region_mm"] = [x / MM for x in PCB_REGION]
    (out_root / case["name"] / "result.json").write_text(json.dumps(r, indent=2))
    (out_root / "result.json").write_text(json.dumps(r, indent=2))
    print(json.dumps(r, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
