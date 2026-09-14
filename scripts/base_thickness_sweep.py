#!/usr/bin/env python3
"""Vapor-chamber (base) thickness sweep at the fixed 58-fin optimum.

The 28 mm sink height is a hard budget = vapor-chamber base + copper fins.
Splitting it is a real tradeoff:
  * thicker base  -> better lateral spreading of the concentrated die heat
                     into the full fin footprint, BUT shorter fins (less
                     wetted convection area -> lower air-side G_eff);
  * thinner base  -> taller fins (more area, higher G_eff), BUT eventually the
                     base can no longer spread the die heat to the fin edges.

So there is an optimum base thickness. This driver PROVES it instead of
assuming 8 mm. For each base thickness t (fin height = 28 - t) it:
  1. re-runs the Elmer CFD unit cell at the 58-fin pitch (2.0 mm) with the
     matching fin height -> footprint film coefficient h_top(t);
  2. feeds h_top(t) and base_h=t into the vapor-chamber CalculiX conduction
     model (die -> TIM -> base[k=8000] -> fin film -> air) -> GPU/FPGA Tj and
     the base-top spread.

Runs entirely in the .venv world (gmsh + Elmer + ccx). No FreeCAD.

Usage:
  .venv/bin/python scripts/base_thickness_sweep.py run    # CFD + CalculiX + plot
  .venv/bin/python scripts/base_thickness_sweep.py plot   # redraw from json
"""
from __future__ import annotations

import glob
import json
import os
import sys
import time

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
sys.path.insert(0, f"{ROOT}/scripts")

import fin_density_sweep as S            # CFD unit-cell primitives

OUT = (f"{ROOT}/ThermalSimExpansion9/thermal_runs/vc_1000fpm/"
       "base_thickness_sweep")
AGG = f"{OUT}/base_thickness_summary.json"

PITCH = 2.0e-3          # 58-fin optimum pitch (fixed for this sweep)
TOTAL_MM = 28.0         # hard height budget: base + fins
BASE_MM = [4.0, 6.0, 8.0, 10.0, 12.0]


def _cfd_one(base_h_mm):
    """Elmer CFD at PITCH with fin height = 28 - base; return footprint h_top."""
    fin_h_mm = TOTAL_MM - base_h_mm
    base_h = base_h_mm / 1e3
    fin_h = fin_h_mm / 1e3
    tag = "b%02d" % round(base_h_mm)
    casedir = f"{OUT}/cfd/{tag}"
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(f"{casedir}/*"):
        if os.path.isfile(f):
            os.remove(f)

    # module globals feed post()'s ceiling calc + n_fins; keep them consistent
    S.BASE_H, S.FIN_H = base_h, fin_h

    gap = PITCH - S.FIN_T
    lc_chan = min(1.5e-4, max(3.0e-5, gap / 8.0))
    dist_max = min(3.0e-3, max(1.0e-3, gap))
    t0 = time.time()
    mesh = S.build_mesh(PITCH, f"{casedir}/m.msh", fin_t=S.FIN_T, fin_h=fin_h,
                        base_h=base_h, clr=S.TOP_CLR, lc_chan=lc_chan,
                        lc_far=2.0e-3, dist_max=dist_max)
    S.run_elmer(casedir, ss_iters=40, flow_relax=0.5)
    r = S.post(casedir, PITCH)
    r.update(base_h_mm=base_h_mm, fin_h_mm=fin_h_mm, tag=tag,
             n_elem_3d=mesh["n_elem_3d"], wall_time_s=round(time.time() - t0, 1))
    json.dump(r, open(f"{casedir}/result.json", "w"), indent=2)
    print("  [CFD %s] base=%4.1f fin=%4.1f mm | G_eff=%6.2f W/K  h_top=%5.0f "
          "| air+%.1fK ceil=%.2f mass%+.2f%% | %.0fs"
          % (tag, base_h_mm, fin_h_mm, r["G_eff"], r["h_top_equiv"],
             r["air_warming_K"], r["ceiling_frac"], r["mass_err_pct"],
             r["wall_time_s"]))
    return r


def _calc_one(r):
    """Full-path CalculiX at this base thickness + its CFD h_top."""
    import solve_vaporchamber_1000fpm as VC
    import solve_gpu_fpga_dualchip as D
    D.GPU_POWER_W = 300.0
    D.FPGA_POWER_W = 50.0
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
    print("Base-thickness sweep @ 58 fins (pitch 2.0 mm), 28 mm budget, 400 LFM")
    rows = []
    for b in BASE_MM:
        r = _cfd_one(b)
        r = _calc_one(r)
        rows.append(r)
    rows.sort(key=lambda r: r["base_h_mm"])
    json.dump(rows, open(AGG, "w"), indent=2)
    return rows


def aggregate():
    rows = [json.load(open(j)) for j in glob.glob(f"{OUT}/cfd/*/result.json")]
    if os.path.exists(AGG):
        rows = json.load(open(AGG))
    rows.sort(key=lambda r: r["base_h_mm"])
    return rows


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = sorted(rows, key=lambda r: r["base_h_mm"])
    base = [r["base_h_mm"] for r in rows]
    has_cx = all("GPU_Tj_C" in r for r in rows)

    C_G, C_OPT, C_GPU, C_FPGA = "#c0392b", "#1e7d34", "#b9770e", "#1e8449"
    npan = 2 if has_cx else 1
    fig, axs = plt.subplots(npan, 1, figsize=(10, 5.1 * npan), sharex=True,
                            squeeze=False, layout="constrained")

    # Panel A: air-side G_eff / h_top vs base thickness
    ax = axs[0][0]
    Geff = [r["G_eff"] for r in rows]
    ax.plot(base, Geff, "-o", color=C_G, lw=2.2, ms=8, zorder=3)
    ax.set_ylabel("air-side sink conductance  G_eff  (W/K)", color=C_G)
    ax.tick_params(axis="y", labelcolor=C_G)
    ax.grid(alpha=0.25)
    ax.margins(x=0.08)
    A_top = rows[0]["G_eff"] / rows[0]["h_top_equiv"]
    secy = ax.secondary_yaxis("right",
                              functions=(lambda g: g / A_top, lambda h: h * A_top))
    secy.set_ylabel("footprint film coeff  h_top  (W/m2K)", color="#2471a3")
    secy.tick_params(colors="#2471a3")
    secy.yaxis.label.set_color("#2471a3")
    for r in rows:
        ax.annotate("%.0f mm fins" % r["fin_h_mm"],
                    (r["base_h_mm"], r["G_eff"]), textcoords="offset points",
                    xytext=(0, 10), ha="center", fontsize=8, color="#7b241c")
    ax.set_title("Taller fins (thinner base) give more wetted area -> higher "
                 "air-side conductance", fontsize=10)

    # Panel B: junction temps vs base thickness (the real objective)
    if has_cx:
        gpu = [r["GPU_Tj_C"] for r in rows]
        fpga = [r["FPGA_Tj_C"] for r in rows]
        spread = [r["base_spread_K"] for r in rows]
        bx = axs[1][0]
        bx.plot(base, gpu, "-o", color=C_GPU, lw=2.2, ms=8, label="GPU  Tj (300 W)")
        bx.plot(base, fpga, "-o", color=C_FPGA, lw=2.2, ms=7, label="FPGA Tj (50 W)")
        bx.set_ylabel("junction temperature  Tj  (deg C)")
        bx.set_xlabel("vapor-chamber base thickness  (mm)   "
                      "[fin height = 28 mm - base]")
        bx.grid(alpha=0.25)
        bx.margins(x=0.08)
        best = min(rows, key=lambda r: r["GPU_Tj_C"])
        bx.axvline(best["base_h_mm"], color=C_OPT, ls="--", lw=1.5, alpha=0.8)
        bx.annotate("best  —  %.0f mm base / %.0f mm fins\n"
                    "GPU Tj = %.2f C   FPGA Tj = %.2f C\n"
                    "base spread = %.2f K" %
                    (best["base_h_mm"], best["fin_h_mm"], best["GPU_Tj_C"],
                     best["FPGA_Tj_C"], best["base_spread_K"]),
                    xy=(best["base_h_mm"], best["GPU_Tj_C"]), xycoords="data",
                    xytext=(0.40, 0.60), textcoords="axes fraction", ha="left",
                    va="center", fontsize=9, color=C_OPT,
                    arrowprops=dict(arrowstyle="->", color=C_OPT, lw=1.5),
                    bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))
        # base-top spread as a light annotation on each GPU point
        for r in rows:
            bx.annotate("spread %.2f K" % r["base_spread_K"],
                        (r["base_h_mm"], r["GPU_Tj_C"]),
                        textcoords="offset points", xytext=(0, -15),
                        ha="center", fontsize=7, color="#7d6608")
        bx.legend(loc="upper right", fontsize=9)
        bx.set_title("Full-path junction T vs base thickness: taller fins win "
                     "until the thin base can't spread the die heat", fontsize=10)

    fig.suptitle("Vapor-chamber thickness optimization  —  28 mm budget "
                 "(base + Cu fins),  58 fins @ 2.0 mm pitch\n"
                 "400 LFM data-center air     •     300 W GPU + 50 W FPGA",
                 fontsize=11.5, fontweight="bold")
    out = f"{OUT}/base_thickness_optimization.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)
    if has_cx:
        best = min(rows, key=lambda r: r["GPU_Tj_C"])
        print("BEST base = %.0f mm (fins %.0f mm): GPU Tj=%.2f C, spread=%.2f K"
              % (best["base_h_mm"], best["fin_h_mm"], best["GPU_Tj_C"],
                 best["base_spread_K"]))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "run":
        rows = run()
        plot(rows)
    elif mode == "plot":
        plot(aggregate())
    else:
        raise SystemExit("modes: run | plot")
