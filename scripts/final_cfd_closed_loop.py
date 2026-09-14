#!/usr/bin/env python3
"""One consolidated FINAL result: optimal fin/vapor-chamber design solved in
CalculiX at full L3 fidelity (~353k elems) using the CFD-derived air-side film
coefficient (h_top = 1319 W/m2K, from the mesh-converged Elmer energy balance at
1000 ft/min). Writes result.json + a temperature-field PNG so there is a single
definitive artifact reflecting the closed CFD -> CalculiX loop.
"""
import json
from pathlib import Path

import solve_vaporchamber_1000fpm as VC

H_TOP_CFD = 1319.0     # W/m2K  (Elmer energy balance, mesh-converged)
OUT_NAME = "FINAL_cfd_closed_loop"


def main():
    fp = VC.base_footprint(210.0, VC.OPT["W_mm"])
    res, mesh, temps = VC.run_vc(
        target_z_mm=0.20, max_cell_mm=1.4, base_k=VC.OPT["base_k"],
        base_h_mm=VC.OPT["base_h_mm"], footprint=fp, top_h=H_TOP_CFD,
        base_target_z_mm=1.0, name=OUT_NAME, write_vtu=True,
        extra=dict(air_side_source="Elmer CFD energy balance @1000fpm",
                   h_top_equiv=H_TOP_CFD, G_eff_WperK=H_TOP_CFD * 0.210 * 0.115))
    g, f = res["GPU"], res["FPGA"]
    print("FINAL (CFD-closed loop): n_elem=%d" % res["mesh"]["n_elem"])
    print("  GPU  Tj = %.1f C  (rise %.1f K)" % (g["Tj_abs_C"], g["Tj_rise_K"]))
    print("  FPGA Tj = %.1f C  (rise %.1f K)" % (f["Tj_abs_C"], f["Tj_rise_K"]))
    print("  base-top spread = %.2f K   energy imbalance = %.1e"
          % (res["base_top"]["spread_K"], res["energy"]["imbalance_frac"]))

    # --- temperature field render (pyvista, best effort) ---
    run = VC.OUT_ROOT / OUT_NAME
    try:
        import pyvista as pv
        pv.OFF_SCREEN = True
        vtu = next(run.glob("*.vtu"))
        m = pv.read(str(vtu))
        if "Temperature_C" not in m.point_data and "Trise_K" in m.point_data:
            m["Temperature_C"] = m["Trise_K"] + 25.0
        pl = pv.Plotter(off_screen=True, window_size=(1400, 900))
        pl.add_mesh(m, scalars="Temperature_C", cmap="inferno",
                    scalar_bar_args=dict(title="T (deg C)"))
        pl.add_text("Optimal sink, CFD-closed loop (h_top=1319)\n"
                    "GPU Tj %.1f C / FPGA Tj %.1f C"
                    % (g["Tj_abs_C"], f["Tj_abs_C"]), font_size=10)
        pl.view_isometric()
        out_png = VC.OUT_ROOT / "temperature_field_cfd_closed_loop.png"
        pl.screenshot(str(out_png))
        print("wrote", out_png)
    except Exception as e:
        print("field render skipped (non-fatal):", e)


if __name__ == "__main__":
    main()
