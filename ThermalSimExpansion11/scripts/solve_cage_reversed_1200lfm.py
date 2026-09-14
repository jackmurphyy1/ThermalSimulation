#!/usr/bin/env python3
"""GPU(300W)+FPGA(50W)+transceiver-cage(80W) at REVERSED 1200 LFM.

Extends the Expansion11 reversed 1200 LFM optimum (96-fin vapor-chamber main
sink) by re-introducing the Expansion10 four-transceiver cage (80 W, its own
47-fin bare-copper sink).  Both sink films are re-derived from fresh Elmer CFD
unit cells at 6.096 m/s (1200 LFM); the conjugate CalculiX stack is then solved
once.  Airflow direction (reversed = -X, GPU upstream) enters only through the
downstream AIR-PREHEAT bookkeeping:

  * FORWARD (+X): cage is UPSTREAM -> its 80 W pre-warms the air the GPU/FPGA
    sink then sees (GPU/FPGA penalty; cage sees fresh inlet air).
  * REVERSED (-X): GPU/FPGA sink is UPSTREAM -> it sees FRESH inlet air (no
    penalty), and the cage sits in the main sink's 350 W thermal wake (big cage
    penalty).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fin_density_sweep as F                    # noqa: E402
import solve_expansion10_cage as C               # noqa: E402
import sweep_cage_speed as SW                    # noqa: E402
from solve_stack_case import MM                  # noqa: E402

U_1200 = 6.096                                    # m/s = 1200 LFM
RHO, CP = 1.164, 1007.0
AMB = 25.0
MAIN_H_96 = 951.3                                 # W/m2K, 96-fin main sink @1200 LFM (Exp11 JSON)

OUT = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "cage_reversed_1200lfm"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("channel Re: main=%.0f  cage=%.0f"
          % (SW.channel_Re(SW.MAIN, U_1200), SW.channel_Re(SW.CAGE, U_1200)))

    # cage-fin CFD at 1200 LFM (real 47-fin, 16.05 mm geometry)
    c = SW.cfd(SW.CAGE, U_1200, str(OUT / "cfd_cage"))
    print("CAGE sink CFD @1200 LFM: h_top=%.1f W/m2K  G_eff=%.2f W/K  air+%.1fK"
          % (c["h_top"], c["G_eff"], c["air_warming_K"]))

    # three-source conjugate solve: 96-fin main film + cage film
    C.MAIN_H_TOP = MAIN_H_96
    C.CAGE_H_TOP, C.CAGE_G_EFF = c["h_top"], c["G_eff"]
    C.OUT_ROOT = OUT / "solve"
    res, mesh, temps, films = C.run(add_cage=True, target_z_mm=0.30,
                                    max_cell_mm=2.0, base_target_z_mm=1.0,
                                    name="cage_rev1200_96", write_vtu=False)

    gpu0 = res["GPU"]["Tj_abs_C"]
    fpga0 = res["FPGA"]["Tj_abs_C"]
    cage0 = res["CAGE"]["Tj_abs_C"]

    # --- reversed-flow air-preheat bookkeeping -------------------------------
    # main sink is UPSTREAM -> GPU/FPGA see fresh inlet air (no penalty).
    # cage is DOWNSTREAM -> sees the main sink's exhaust (350 W warming).
    A_main = 0.115 * 0.031                        # main-sink frontal capture column
    mdot = RHO * U_1200 * A_main
    dT_wake = (C.GPU_POWER_W + C.FPGA_POWER_W) / (mdot * CP)
    cage_rev = cage0 + dT_wake

    print("\n===== REVERSED 1200 LFM  (GPU upstream, cage in wake) =====")
    print("  GPU  Tj = %.1f C   (fresh inlet air, no cage penalty)" % gpu0)
    print("  FPGA Tj = %.1f C   (fresh inlet air)" % fpga0)
    print("  CAGE Tj = %.1f C   base + %.1f K main-sink wake preheat -> %.1f C"
          % (cage0, dT_wake, cage_rev))
    print("  energy imbalance = %.2e" % res["energy"]["imbalance_frac"])

    out = dict(
        u_ms=U_1200, LFM=1200, direction="reversed_-X_GPU_upstream",
        main_h_top=MAIN_H_96, cage_cfd=c,
        GPU_Tj_C=gpu0, FPGA_Tj_C=fpga0,
        CAGE_Tj_base_C=cage0, cage_wake_dT_K=dT_wake, CAGE_Tj_reversed_C=cage_rev,
        energy_imbalance_frac=res["energy"]["imbalance_frac"],
        power_W=res["power_W"])
    (OUT / "cage_reversed_1200lfm_result.json").write_text(json.dumps(out, indent=2))
    print("\nwrote", OUT / "cage_reversed_1200lfm_result.json")


if __name__ == "__main__":
    main()
