#!/usr/bin/env python3
"""Aggregate the fin-density CFD sweep, run the full-thermal-path CalculiX solve
at each fin count, and plot effective heat-sink conductivity vs fin density.

Air side (already run by fin_density_sweep.py) gives, per fin count, the
footprint-referenced film coefficient h_top and the sink conductance G_eff.
Here we (1) collect all cfd/*/result.json, (2) for each fin count feed h_top
into the vapor-chamber CalculiX conduction model -- the COMPLETE thermal path
FPGA/GPU die -> TIM -> vapor-chamber base -> fin film -> convection to air --
to get the GPU and FPGA junction temperatures and the DoD energy balance, and
(3) draw G_eff / h_top vs fin density (the peak) and GPU Tj vs fin density
(the matching dip), with labelled fin-count markers.

Runs in the .venv world (CalculiX ccx via the existing pipeline; matplotlib).

Usage:
  .venv/bin/python scripts/fin_density_finish.py calculix   # CFD + run CalculiX
  .venv/bin/python scripts/fin_density_finish.py plot       # (re)draw from json
"""
from __future__ import annotations

import glob
import json
import os
import sys

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
SWEEP = f"{ROOT}/ThermalSimExpansion9/thermal_runs/vc_1000fpm/fin_density_sweep"
CFD = f"{SWEEP}/cfd"
AGG = f"{SWEEP}/fin_density_summary.json"

sys.path.insert(0, f"{ROOT}/scripts")


def aggregate():
    rows = []
    for j in glob.glob(f"{CFD}/*/result.json"):
        rows.append(json.load(open(j)))
    rows.sort(key=lambda r: r["n_fins"])
    return rows


def run_calculix(rows, target_z_mm=0.30, max_cell_mm=2.0, base_target_z_mm=1.0):
    """Full conduction solve per fin count, h_top from the CFD as the top film."""
    import solve_vaporchamber_1000fpm as VC
    import solve_gpu_fpga_dualchip as D
    D.GPU_POWER_W = 300.0
    D.FPGA_POWER_W = 50.0
    fp = VC.base_footprint(210.0, 115.0)          # 28mm sink footprint (Y=115)
    outroot = f"{SWEEP}/calculix"
    os.makedirs(outroot, exist_ok=True)
    for r in rows:
        h = r["h_top_equiv"]
        name = "cx_%s" % r["tag"]
        got = VC.run_vc(target_z_mm=target_z_mm, max_cell_mm=max_cell_mm,
                        base_k=8000.0, base_h_mm=8.0, footprint=fp, top_h=h,
                        base_target_z_mm=base_target_z_mm, name=name,
                        out_root=outroot, write_vtu=False)
        if not got:
            print("  [%s] CCX FAILED" % name)
            continue
        res = got[0]
        r["GPU_Tj_C"] = res["GPU"]["Tj_abs_C"]
        r["FPGA_Tj_C"] = res["FPGA"]["Tj_abs_C"]
        r["base_spread_K"] = res["base_top"]["spread_K"]
        r["energy_imbalance"] = res["energy"]["imbalance_frac"]
        r["n_elem_solid"] = res["mesh"]["n_elem"]
        print("  [%s] Nf=%3d h_top=%5.0f -> GPU Tj=%.1f C  FPGA Tj=%.1f C  "
              "spread=%.2fK  imbal=%.1e" % (name, r["n_fins"], h, r["GPU_Tj_C"],
              r["FPGA_Tj_C"], r["base_spread_K"], r["energy_imbalance"]))
    rows.sort(key=lambda r: r["n_fins"])
    json.dump(rows, open(AGG, "w"), indent=2)
    return rows


def _peak(rows, key):
    return max(rows, key=lambda r: r[key])


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = sorted(rows, key=lambda r: r["n_fins"])
    Nf = [r["n_fins"] for r in rows]
    Geff = [r["G_eff"] for r in rows]
    pk = _peak(rows, "G_eff")
    lfm = rows[0]["u_ms"] / (0.3048 / 60)
    per_cm = rows[0]["fin_density_per_cm"] / rows[0]["n_fins"]   # fins -> /cm
    A_top = rows[0]["G_eff"] / rows[0]["h_top_equiv"]            # G_eff -> h_top

    C_G, C_H, C_OPT = "#c0392b", "#2471a3", "#1e7d34"
    C_GPU, C_FPGA = "#b9770e", "#1e8449"

    has_cx = all("GPU_Tj_C" in r for r in rows)
    npan = 2 if has_cx else 1
    fig, axs = plt.subplots(npan, 1, figsize=(11, 5.3 * npan), sharex=True,
                            squeeze=False, layout="constrained")

    # ---------- Panel A: sink conductance / film coefficient vs fin density ---
    ax = axs[0][0]
    ax.plot(Nf, Geff, "-o", color=C_G, lw=2.2, ms=7, zorder=3)
    ax.set_ylabel("effective sink conductance  G_eff  (W/K)", color=C_G)
    ax.tick_params(axis="y", labelcolor=C_G)
    ax.grid(alpha=0.25)
    ax.margins(x=0.06)
    ax.set_ylim(min(Geff) - 0.5, max(Geff) + 0.7)

    # right y-axis: h_top is exactly G_eff / A_top -> a clean rescale, no 2nd line
    secy = ax.secondary_yaxis(
        "right", functions=(lambda g: g / A_top, lambda h: h * A_top))
    secy.set_ylabel("footprint film coeff  h_top  (W/m2K)", color=C_H)
    secy.tick_params(axis="y", colors=C_H)
    secy.yaxis.label.set_color(C_H)

    # top x-axis: fin density (fins/cm) -- the labelled-density requirement
    secx = ax.secondary_xaxis(
        "top", functions=(lambda n: n * per_cm, lambda d: d / per_cm))
    secx.set_xlabel("fin density  (fins per cm)")

    # compact single-number fin-count labels above each marker
    for r in rows:
        ax.annotate("%d" % r["n_fins"], (r["n_fins"], r["G_eff"]),
                    textcoords="offset points", xytext=(0, 9), ha="center",
                    fontsize=7.5, color="#7b241c")

    ax.axvline(pk["n_fins"], color=C_OPT, ls="--", lw=1.5, alpha=0.8)
    ax.annotate("OPTIMUM  —  %d fins  (%.1f fins/cm)\n"
                "pitch %.2f mm,  gap %.2f mm,  0.4 mm Cu\n"
                "G_eff = %.2f W/K    h_top = %.0f W/m2K" %
                (pk["n_fins"], pk["fin_density_per_cm"], pk["pitch_mm"],
                 pk["gap_mm"], pk["G_eff"], pk["h_top_equiv"]),
                xy=(pk["n_fins"], pk["G_eff"]), xycoords="data",
                xytext=(0.62, 0.22), textcoords="axes fraction",
                ha="left", va="center", fontsize=9, color=C_OPT,
                arrowprops=dict(arrowstyle="->", color=C_OPT, lw=1.5),
                bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))
    ax.text(0.015, 0.05,
            "G_eff rises with fin area, then falls as narrow channels force "
            "airflow to bypass over the fin tips (Bejan optimal spacing)",
            transform=ax.transAxes, fontsize=8.5, style="italic",
            color="#555555", va="bottom")

    # ---------- Panel B: full-path junction temperature vs fin density --------
    if has_cx:
        gpu = [r["GPU_Tj_C"] for r in rows]
        fpga = [r["FPGA_Tj_C"] for r in rows]
        bx = axs[1][0]
        bx.plot(Nf, gpu, "-o", color=C_GPU, lw=2.2, ms=7, label="GPU  Tj  (300 W)")
        bx.plot(Nf, fpga, "-o", color=C_FPGA, lw=2.2, ms=6, label="FPGA Tj  (50 W)")
        bx.set_ylabel("junction temperature  Tj  (deg C)")
        bx.set_xlabel("number of fins across the 115 mm base")
        bx.grid(alpha=0.25)
        bx.margins(x=0.06)
        bx.set_ylim(min(fpga) - 4, max(gpu) + 8)

        best = min(rows, key=lambda r: r["GPU_Tj_C"])
        bx.axvline(best["n_fins"], color=C_OPT, ls="--", lw=1.5, alpha=0.8)
        bx.annotate("min GPU Tj = %.1f deg C  @ %d fins\n"
                    "(FPGA Tj = %.1f deg C)" %
                    (best["GPU_Tj_C"], best["n_fins"], best["FPGA_Tj_C"]),
                    xy=(best["n_fins"], best["GPU_Tj_C"]), xycoords="data",
                    xytext=(0.60, 0.80), textcoords="axes fraction",
                    ha="left", va="center", fontsize=9, color=C_OPT,
                    arrowprops=dict(arrowstyle="->", color=C_OPT, lw=1.5),
                    bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))
        bx.legend(loc="upper left", fontsize=9, framealpha=0.9)
        bx.set_title("Full conduction path  die -> TIM -> vapor chamber -> fin "
                     "film -> air:   junction T dips where G_eff peaks",
                     fontsize=10)

    fig.suptitle("Heat-sink fin-density optimization  —  28 mm sink "
                 "(8 mm vapor chamber + 20 mm Cu fins)\n"
                 "%.0f LFM data-center air     •     300 W GPU + 50 W FPGA" % lfm,
                 fontsize=11.5, fontweight="bold")
    out = f"{SWEEP}/fin_density_optimization.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)
    print("PEAK G_eff: %d fins (%.1f/cm), pitch %.2f mm, G_eff=%.2f W/K, h_top=%.0f"
          % (pk["n_fins"], pk["fin_density_per_cm"], pk["pitch_mm"], pk["G_eff"],
             pk["h_top_equiv"]))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plot"
    rows = aggregate()
    print("aggregated %d CFD points: Nf = %s" %
          (len(rows), [r["n_fins"] for r in rows]))
    if mode == "calculix":
        rows = run_calculix(rows)
        plot(rows)
    elif mode == "plot":
        if os.path.exists(AGG):
            rows = json.load(open(AGG))
        plot(rows)
    else:
        raise SystemExit("modes: calculix | plot")
