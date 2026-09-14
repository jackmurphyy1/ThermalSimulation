#!/usr/bin/env python3
"""Aluminium-conductivity sensitivity for Expansion5 (converged C6 mesh, 300 W).

Runs the identical stack through the same code path at two heat-sink
conductivities -- baseline k_Al = 201 W/(m K) and DOUBLED k_Al = 402 -- holding
mesh (C6: h_xy = 1.7 mm, target_z = 0.24 mm), load and every other material
fixed, then reports the junction-temperature change.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S          # noqa: E402
from solve_stack_case import MM                 # noqa: E402
import solve_pcb1_stiffener as ST               # noqa: E402

AMB = 25.0
OUT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs" / "al_sensitivity"


def run_k(k_al):
    ST.K_AL6063 = k_al                    # module global read inside case_stiffener
    S.MAX_CELL = 1.7 * MM                 # C6 in-plane
    case = ST.case_stiffener(ST.POWER_W, 0.24)   # C6 through-thickness
    case["name"] = "al_k%d_C6" % round(k_al)
    r = ST.run_one(case, OUT)
    if r is None:
        raise SystemExit("solve failed for k_Al=%s" % k_al)
    res = r[0]
    return res


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base = run_k(201.0)
    dbl = run_k(402.0)

    Tb, Td = base["Tjunction_abs_C"], dbl["Tjunction_abs_C"]
    riseB, riseD = base["Tjunction_rise_K"], dbl["Tjunction_rise_K"]

    print("\n================= Aluminium k sensitivity (C6, 300 W) =================")
    print("%-22s %12s %12s" % ("quantity", "k_Al=201", "k_Al=402"))
    print("%-22s %12d %12d" % ("n_elem", base["n_elem"], dbl["n_elem"]))
    print("%-22s %12.4f %12.4f" % ("Tj  [C]", Tb, Td))
    print("%-22s %12.4f %12.4f" % ("Tj rise [K]", riseB, riseD))
    print("%-22s %12.2e %12.2e" % ("energy imbalance", base["energy_imbalance_frac"],
                                    dbl["energy_imbalance_frac"]))
    print("-" * 70)
    print("OLD change in temperature (rise above ambient)  = %.4f K" % riseB)
    print("NEW change in temperature (rise above ambient)  = %.4f K" % riseD)
    print("Delta Tj (new - old)                            = %+.4f K" % (Td - Tb))
    print("Junction cooled by                              = %.4f K (%.2f%% of old rise)"
          % (riseB - riseD, 100 * (riseB - riseD) / riseB))

    (OUT / "al_sensitivity_summary.json").write_text(json.dumps(dict(
        mesh="C6 (h_xy=1.7mm, target_z=0.24mm)", power_W=ST.POWER_W,
        k_Al_baseline=201.0, k_Al_doubled=402.0,
        Tj_C_baseline=Tb, Tj_C_doubled=Td,
        Tj_rise_K_baseline=riseB, Tj_rise_K_doubled=riseD,
        dTj_K=Td - Tb, junction_cooling_K=riseB - riseD,
    ), indent=2))
    print("\nWROTE", OUT / "al_sensitivity_summary.json")


if __name__ == "__main__":
    main()
