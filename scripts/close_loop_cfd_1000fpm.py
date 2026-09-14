#!/usr/bin/env python3
"""Close the CFD -> CalculiX loop for the 1000 ft/min optimized fin sink.

The design sweep + final solve used an analytical, CFD-anchored air-side film
coefficient (finned_h_model.py) of h_top ~ 1053 W/m2K. This driver replaces that
estimate with the value from a FRESH steady Elmer CFD run at 1000 ft/min on the
exact optimized fin geometry (0.5 mm fins / 1.0 mm pitch / 42 mm tall / 115 fins),
and re-solves CalculiX so the reported GPU/FPGA temperatures rest on a
self-consistent, geometry-specific CFD rather than an extrapolated 5-mph anchor.

CFD result (mesh-converged, ThermalSimExpansion9/elmer_runs/finned_1000fpm):
  * primary  (energy balance, air warms ~45 K, 90% effective):  Q ~ 13.85 W/pitch
      -> G_eff = 31.9 W/K,  h_top_equiv ~ 1319 W/m2K
  * lower FE wall-flux estimate (SaveScalars, under-resolved):  Q ~ 7.38 W/pitch
      -> G_eff = 17.0 W/K,  h_top_equiv ~ 703 W/m2K
The two bracket the answer; the conservation-based enthalpy value is primary.
Analytical model that fed the original solve: h_top ~ 1053 W/m2K (sits between).
"""
import json
from pathlib import Path

import solve_vaporchamber_1000fpm as VC

A_TOP = 0.210 * 0.115           # m^2 base footprint (film area)
DT = 50.0

# CFD-derived h_top_equiv points (W/m^2K) and the analytic reference
CASES = [
    ("cfd_wallflux_lo", 703.0, "Elmer wall-flux (SaveScalars, under-resolved)"),
    ("analytic_ref", 1053.0, "finned_h_model analytic (fed original solve)"),
    ("cfd_enthalpy", 1319.0, "Elmer energy balance (mesh-converged, PRIMARY)"),
]


def geff(h_top):
    return h_top * A_TOP        # W/K  (G_eff = h_top * A_top)


def main():
    fp = VC.base_footprint(210.0, 115.0)
    rows = []
    for tag, h_top, desc in CASES:
        res, _, _ = VC.run_vc(
            target_z_mm=0.30, max_cell_mm=2.0, base_k=VC.OPT["base_k"],
            base_h_mm=VC.OPT["base_h_mm"], footprint=fp, top_h=h_top,
            name="loop_%s" % tag, write_vtu=False,
            extra=dict(source=desc, h_top_equiv=h_top, G_eff_WperK=geff(h_top)))
        row = dict(tag=tag, desc=desc, h_top=h_top, G_eff_WperK=geff(h_top),
                   GPU_rise_K=res["GPU"]["Tj_rise_K"],
                   GPU_Tj_C=res["GPU"]["Tj_abs_C"],
                   FPGA_rise_K=res["FPGA"]["Tj_rise_K"],
                   FPGA_Tj_C=res["FPGA"]["Tj_abs_C"],
                   base_spread_K=res["base_top"]["spread_K"],
                   imbalance=res["energy"]["imbalance_frac"],
                   n_elem=res["mesh"]["n_elem"])
        rows.append(row)
        print("[%-16s] h_top=%6.0f  G_eff=%5.2f W/K  ->  GPU %.2f K (%.1f C)  "
              "FPGA %.2f K (%.1f C)  base_spread %.2f K"
              % (tag, h_top, geff(h_top), row["GPU_rise_K"], row["GPU_Tj_C"],
                 row["FPGA_rise_K"], row["FPGA_Tj_C"], row["base_spread_K"]))

    out = Path("ThermalSimExpansion9/elmer_runs/finned_1000fpm/loop_closure.json")
    out.write_text(json.dumps(dict(
        note="CFD->CalculiX loop closure at 1000 ft/min on the optimized fin "
             "geometry; enthalpy-based CFD h_top is primary.",
        A_top_m2=A_TOP, dT_wall_K=DT, cases=rows), indent=2))
    print("\nwrote", out)

    prim = next(r for r in rows if r["tag"] == "cfd_enthalpy")
    ana = next(r for r in rows if r["tag"] == "analytic_ref")
    print("\n=== LOOP CLOSURE ===")
    print(" analytic-h GPU Tj  : %.1f C (rise %.1f K)"
          % (ana["GPU_Tj_C"], ana["GPU_rise_K"]))
    print(" CFD-h      GPU Tj  : %.1f C (rise %.1f K)   <- self-consistent CFD"
          % (prim["GPU_Tj_C"], prim["GPU_rise_K"]))
    print(" shift due to CFD   : %.2f K" % (prim["GPU_rise_K"] - ana["GPU_rise_K"]))


if __name__ == "__main__":
    main()
