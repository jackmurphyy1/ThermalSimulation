#!/usr/bin/env python3
"""FINAL result at NORMAL DATA-CENTER airflow (400 LFM = 2.032 m/s).

Same optimal fin/vapor-chamber design as the 1000 ft/min study, but solved with
the air-side film coefficient from a FRESH mesh-converged Elmer CFD at the
standard component-level data-center approach velocity (400 LFM). The air-side
conductance from that CFD (enthalpy energy balance, PRIMARY) is:

  Q = 5.389 W/pitch  ->  G_eff = 12.39 W/K  ->  h_top = 513 W/m2K
  (air warms 43.7 K, 85% of the m*cp*dT ceiling; mass balance 0.11%)

CalculiX is then solved at full L3 fidelity (~353k elems) with that film, and a
temperature-field PNG + result.json are written as the single definitive
data-center artifact.
"""
import json
from pathlib import Path

import solve_vaporchamber_1000fpm as VC

H_TOP_CFD = 513.0      # W/m2K  (Elmer energy balance @400 LFM, mesh-converged)
U_MS = 2.032           # 400 LFM
OUT_NAME = "FINAL_datacenter_400lfm"


def main():
    fp = VC.base_footprint(210.0, VC.OPT["W_mm"])
    res, mesh, temps = VC.run_vc(
        target_z_mm=0.20, max_cell_mm=1.4, base_k=VC.OPT["base_k"],
        base_h_mm=VC.OPT["base_h_mm"], footprint=fp, top_h=H_TOP_CFD,
        base_target_z_mm=1.0, name=OUT_NAME, write_vtu=True,
        extra=dict(air_side_source="Elmer CFD energy balance @400 LFM (2.032 m/s)",
                   velocity_ms=U_MS, velocity_LFM=400.0,
                   h_top_equiv=H_TOP_CFD, G_eff_WperK=H_TOP_CFD * 0.210 * 0.115))
    g, f = res["GPU"], res["FPGA"]
    print("FINAL (data-center 400 LFM): n_elem=%d" % res["mesh"]["n_elem"])
    print("  GPU  Tj = %.1f C  (rise %.1f K)" % (g["Tj_abs_C"], g["Tj_rise_K"]))
    print("  FPGA Tj = %.1f C  (rise %.1f K)" % (f["Tj_abs_C"], f["Tj_rise_K"]))
    print("  base-top spread = %.2f K   energy imbalance = %.1e"
          % (res["base_top"]["spread_K"], res["energy"]["imbalance_frac"]))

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
        pl.add_text("Optimal sink, data-center airflow 400 LFM (2.03 m/s), "
                    "h_top=513\nGPU Tj %.1f C / FPGA Tj %.1f C"
                    % (g["Tj_abs_C"], f["Tj_abs_C"]), font_size=10)
        pl.view_isometric()
        out_png = VC.OUT_ROOT / "temperature_field_datacenter_400lfm.png"
        pl.screenshot(str(out_png))
        print("wrote", out_png)
    except Exception as e:
        print("field render skipped (non-fatal):", e)


if __name__ == "__main__":
    main()
