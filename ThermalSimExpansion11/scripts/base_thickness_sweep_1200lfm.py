#!/usr/bin/env python3
"""Vapor-chamber (base) thickness sweep at the CURRENT 1200 LFM / 105-fin design.

Re-runs the base-thickness optimization of the ORIGINAL base_thickness_sweep.py,
but at the current operating point:
    * 1200 LFM approach air (6.096 m/s), REVERSED-direction data-center air
    * 105-fin optimum  (pitch = 115 mm / 105 = 1.0952 mm), 0.30 mm Cu fins
    * 45 C inlet air  (AMBIENT_C = 45)  -> junctions referenced to 45 C

The 28 mm sink height is a fixed budget = vapor-chamber base + copper fins:
  * thinner base -> taller fins -> more wetted area -> higher air-side G_eff;
  * thicker base -> better lateral spreading of the concentrated die heat.
For each base thickness t (fin height = 28 - t) we:
  1. run the Elmer CFD unit cell at the 105-fin pitch with fin height = 28 - t
     -> footprint film coefficient h_top(t);
  2. feed h_top(t) + base_h=t into the vapor-chamber CalculiX conduction model
     (die -> TIM -> base[k=8000] -> fin film -> air) -> GPU/FPGA Tj + base spread.

Usage:
  .venv/bin/python .../base_thickness_sweep_1200lfm.py run
  .venv/bin/python .../base_thickness_sweep_1200lfm.py plot
"""
from __future__ import annotations

import glob
import json
import os
import sys
import time
from pathlib import Path

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
sys.path.insert(0, f"{ROOT}/scripts")

import fin_density_sweep as S                     # CFD unit-cell primitives
import solve_vaporchamber_1000fpm as VC           # CalculiX vapor-chamber solve
import solve_gpu_fpga_dualchip as D               # chip powers

# ---- operating point --------------------------------------------------------
S.U_INLET = 6.096                 # 1200 LFM
S.FIN_T = 0.30e-3                 # 0.30 mm Cu fins (optimized design)
VC.AMBIENT_C = 45.0              # 45 C inlet air
D.GPU_POWER_W = 300.0
D.FPGA_POWER_W = 50.0

N_FINS = 105
PITCH = 0.115 / N_FINS           # 1.0952 mm  (105-fin optimum)
TOTAL_MM = 28.0                  # base + fins height budget
BASE_MM = [3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0, 12.0]

OUT = f"{ROOT}/ThermalSimExpansion11/thermal_runs/base_thickness_sweep_1200lfm"
AGG = f"{OUT}/base_thickness_summary_1200lfm.json"


def _cfd_one(base_h_mm):
    fin_h_mm = TOTAL_MM - base_h_mm
    base_h, fin_h = base_h_mm / 1e3, fin_h_mm / 1e3
    tag = "b%02d" % round(base_h_mm)
    casedir = f"{OUT}/cfd/{tag}"
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(f"{casedir}/*"):
        if os.path.isfile(f):
            os.remove(f)
    S.BASE_H, S.FIN_H = base_h, fin_h
    gap = PITCH - S.FIN_T
    lc_chan = min(1.5e-4, max(3.0e-5, gap / 8.0))
    dist_max = min(3.0e-3, max(1.0e-3, gap))
    t0 = time.time()
    mesh = S.build_mesh(PITCH, f"{casedir}/m.msh", fin_t=S.FIN_T, fin_h=fin_h,
                        base_h=base_h, clr=S.TOP_CLR, lc_chan=lc_chan,
                        lc_far=2.0e-3, dist_max=dist_max)
    S.run_elmer(casedir, ss_iters=60, flow_relax=0.4)
    r = S.post(casedir, PITCH)
    r.update(base_h_mm=base_h_mm, fin_h_mm=fin_h_mm, tag=tag,
             n_elem_3d=mesh["n_elem_3d"], wall_time_s=round(time.time() - t0, 1))
    json.dump(r, open(f"{casedir}/result.json", "w"), indent=2)
    print("  [CFD %s] base=%4.1f fin=%4.1f | G_eff=%6.2f W/K  h_top=%5.0f "
          "| air+%.1fK ceil=%.2f mass%+.2f%% | %.0fs"
          % (tag, base_h_mm, fin_h_mm, r["G_eff"], r["h_top_equiv"],
             r["air_warming_K"], r["ceiling_frac"], r["mass_err_pct"],
             r["wall_time_s"]))
    return r


def _calc_one(r):
    fp = VC.base_footprint(210.0, 115.0)
    got = VC.run_vc(target_z_mm=0.30, max_cell_mm=2.0, base_k=8000.0,
                    base_h_mm=r["base_h_mm"], footprint=fp,
                    top_h=r["h_top_equiv"], base_target_z_mm=1.0,
                    name="cx_%s" % r["tag"], out_root=f"{OUT}/calculix",
                    write_vtu=False)
    if not got:
        print("  [CCX %s] FAILED" % r["tag"])
        return r
    res = got[0]
    r["GPU_Tj_C"] = res["GPU"]["Tj_abs_C"]
    r["FPGA_Tj_C"] = res["FPGA"]["Tj_abs_C"]
    r["GPU_rise_K"] = res["GPU"]["Tj_rise_K"]
    r["base_spread_K"] = res["base_top"]["spread_K"]
    r["energy_imbalance"] = res["energy"]["imbalance_frac"]
    r["n_elem_solid"] = res["mesh"]["n_elem"]
    print("  [CCX %s] base=%4.1f h_top=%5.0f -> GPU Tj=%.2f C  FPGA Tj=%.2f C  "
          "spread=%.2fK  imbal=%.1e" % (r["tag"], r["base_h_mm"],
          r["h_top_equiv"], r["GPU_Tj_C"], r["FPGA_Tj_C"], r["base_spread_K"],
          r["energy_imbalance"]))
    return r


def run():
    os.makedirs(f"{OUT}/cfd", exist_ok=True)
    print("Base-thickness sweep @ %d fins (pitch %.4f mm), 28 mm budget, "
          "1200 LFM, 45 C air" % (N_FINS, PITCH * 1e3))
    rows = []
    for b in BASE_MM:
        r = _cfd_one(b)
        r = _calc_one(r)
        rows.append(r)
        json.dump(sorted(rows, key=lambda x: x["base_h_mm"]),
                  open(AGG, "w"), indent=2)          # incremental save
    return sorted(rows, key=lambda r: r["base_h_mm"])


def aggregate():
    rows = json.load(open(AGG))
    return sorted(rows, key=lambda r: r["base_h_mm"])


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = sorted(rows, key=lambda r: r["base_h_mm"])
    base = [r["base_h_mm"] for r in rows]
    best = min(rows, key=lambda r: r["GPU_Tj_C"])

    C_G, C_OPT, C_GPU, C_FPGA, C_SPR = ("#c0392b", "#1e7d34", "#b9770e",
                                        "#1e8449", "#7d6608")
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(10.5, 9.4), sharex=True,
                                 layout="constrained")

    # ---- Panel A: air-side conductance ----
    Geff = [r["G_eff"] for r in rows]
    ax.plot(base, Geff, "-o", color=C_G, lw=2.3, ms=7.5, zorder=3,
            label="air-side G_eff")
    ax.set_ylabel("air-side sink conductance  $G_{eff}$  (W/K)", color=C_G)
    ax.tick_params(axis="y", labelcolor=C_G)
    ax.grid(alpha=0.25)
    ax.margins(x=0.06)
    A_top = rows[0]["G_eff"] / rows[0]["h_top_equiv"]
    secy = ax.secondary_yaxis("right",
                              functions=(lambda g: g / A_top, lambda h: h * A_top))
    secy.set_ylabel("footprint film coeff  $h_{top}$  (W/m$^2$K)", color="#2471a3")
    secy.tick_params(colors="#2471a3")
    secy.yaxis.label.set_color("#2471a3")
    ax.set_title("Thinner base -> taller fins -> more wetted area -> higher "
                 "air-side conductance", fontsize=10)

    # ---- Panel B: junction temps + base spreading ----
    gpu = [r["GPU_Tj_C"] for r in rows]
    fpga = [r["FPGA_Tj_C"] for r in rows]
    spread = [r["base_spread_K"] for r in rows]
    bx.plot(base, gpu, "-o", color=C_GPU, lw=2.3, ms=7.5,
            label="GPU  $T_j$  (300 W)")
    bx.plot(base, fpga, "-o", color=C_FPGA, lw=2.3, ms=6.5,
            label="FPGA $T_j$  (50 W)")
    bx.axvline(best["base_h_mm"], color=C_OPT, ls="--", lw=1.4, alpha=0.8,
               label="optimum  %.0f mm base / %.0f mm fins" %
                     (best["base_h_mm"], best["fin_h_mm"]))
    bx.set_ylabel("junction temperature  $T_j$  ($^\\circ$C)")
    bx.set_xlabel("vapor-chamber base thickness  (mm)     "
                  "[fin height = 28 mm \u2212 base]")
    bx.grid(alpha=0.25)
    bx.margins(x=0.06)
    bx.legend(loc="center right", fontsize=9, framealpha=0.92)

    # base spreading uniformity on a second y-axis (dashed, no text over data)
    bx2 = bx.twinx()
    bx2.plot(base, spread, "--s", color=C_SPR, lw=1.6, ms=5, alpha=0.85,
             label="base-top spread")
    bx2.set_ylabel("base-top temperature spread  (K)", color=C_SPR)
    bx2.tick_params(axis="y", labelcolor=C_SPR)
    bx2.legend(loc="upper center", fontsize=9, framealpha=0.92)

    fig.suptitle("Vapor-chamber thickness optimization  \u2014  28 mm budget "
                 "(base + Cu fins),  %d fins @ %.2f mm pitch, 0.30 mm\n"
                 "1200 LFM (6.10 m/s) reversed data-center air, 45 \u00b0C inlet "
                 "  \u2022   300 W GPU + 50 W FPGA   \u2022   "
                 "optimum: %.0f mm base, GPU $T_j$=%.1f \u00b0C"
                 % (N_FINS, PITCH * 1e3, best["base_h_mm"], best["GPU_Tj_C"]),
                 fontsize=11.5, fontweight="bold")
    out = f"{OUT}/base_thickness_optimization_1200lfm.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)
    print("BEST base = %.0f mm (fins %.0f mm): GPU Tj=%.2f C  FPGA Tj=%.2f C  "
          "spread=%.2f K" % (best["base_h_mm"], best["fin_h_mm"],
          best["GPU_Tj_C"], best["FPGA_Tj_C"], best["base_spread_K"]))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "run":
        plot(run())
    elif mode == "plot":
        plot(aggregate())
    else:
        raise SystemExit("modes: run | plot")
