#!/usr/bin/env python3
"""Fin-density optimisation graph, RE-RUN with the airflow reversed.

Reproduces the EXACT two-panel figure from fin_density_finish.py --
  Panel A: effective sink conductance G_eff (+ h_top, fins/cm) vs fin density
  Panel B: GPU / FPGA junction temperature vs fin count
-- but the bottom panel is solved with the streamwise air-preheat model for
BOTH flow directions:

  +X (forward) : FPGA upstream  -> GPU downstream   (original orientation)
  -X (reversed): GPU  upstream  -> FPGA downstream   (the requested reverse)

The air side (Panel A) is direction-symmetric -- a straight plate-fin stack has
the same G_eff / h_top either way -- so Panel A is IDENTICAL to the original and
is drawn from the existing fin_density_summary.json.  Only the junction
temperatures change with direction, via which chip breathes pre-heated air.

Per fin count the local (un-de-rated) film coefficient is recovered from the
CFD conductance through the NTU relation, exactly as in airflow_direction_preheat
(so the uniform-ambient limit reproduces the original graph).

Usage:
  .venv/bin/python scripts/airflow_direction_fin_sweep.py run
  .venv/bin/python scripts/airflow_direction_fin_sweep.py plot
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import airflow_direction_preheat as AD       # noqa: E402  (reuse the solver)

SUMMARY = (HERE.parent / "ThermalSimExpansion9" / "thermal_runs" / "vc_1000fpm"
           / "fin_density_sweep" / "fin_density_summary.json")
OUT = AD.OUT
JSON = OUT / "airflow_direction_fin_sweep.json"
CP = 1007.0

# faster convergence settings (the direction effect is sub-degree)
AD.MAX_ITER = 9
AD.TOL_K = 0.05


def local_h(G_eff, mdot_cp):
    eps = min(0.999999, G_eff / mdot_cp)
    ntu = -math.log(max(1e-9, 1.0 - eps))
    return ntu * mdot_cp / AD.A_FOOT, eps, ntu


def run():
    rows = sorted(json.load(open(SUMMARY)), key=lambda r: r["n_fins"])
    case, mesh = AD.build_case_mesh()
    geom = AD.face_geometry(mesh)

    out_rows = []
    for r in rows:
        nf = r["n_fins"]
        mdot_cp = r["mdot_pitch"] * nf * CP
        h_loc, eps, ntu = local_h(r["G_eff"], mdot_cp)
        AD.MDOT_CP = mdot_cp
        AD.H_LOCAL = h_loc
        print("\nNf=%d  h_inlet=%.0f  h_local=%.0f  mdotcp=%.2f  eps=%.3f"
              % (nf, r["h_top_equiv"], h_loc, mdot_cp, eps))
        fwd = AD.run_direction(case, mesh, geom, True, "fs_fwd_%d" % nf)
        rev = AD.run_direction(case, mesh, geom, False, "fs_rev_%d" % nf)
        out_rows.append(dict(
            n_fins=nf, pitch_mm=r["pitch_mm"], gap_mm=r["gap_mm"],
            fin_density_per_cm=r["fin_density_per_cm"], G_eff=r["G_eff"],
            h_top_equiv=r["h_top_equiv"], mdot_cp=mdot_cp, eps=eps,
            air_outlet_rise_K=fwd["air_outlet_rise_K"],
            GPU_fwd_C=fwd["GPU_Tj_C"], FPGA_fwd_C=fwd["FPGA_Tj_C"],
            GPU_rev_C=rev["GPU_Tj_C"], FPGA_rev_C=rev["FPGA_Tj_C"],
            GPU_uniform_C=r["GPU_Tj_C"], FPGA_uniform_C=r["FPGA_Tj_C"]))

    OUT.mkdir(parents=True, exist_ok=True)
    JSON.write_text(json.dumps(dict(u_ms=2.032, rows=out_rows), indent=2))
    print("\nwrote", JSON)
    plot()


def plot():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    data = json.load(open(JSON))
    rows = sorted(data["rows"], key=lambda r: r["n_fins"])
    Nf = [r["n_fins"] for r in rows]
    Geff = [r["G_eff"] for r in rows]
    pk = max(rows, key=lambda r: r["G_eff"])
    lfm = data["u_ms"] / (0.3048 / 60)
    per_cm = rows[0]["fin_density_per_cm"] / rows[0]["n_fins"]
    A_top = rows[0]["G_eff"] / rows[0]["h_top_equiv"]

    C_G, C_H, C_OPT = "#c0392b", "#2471a3", "#1e7d34"
    C_GPU, C_FPGA = "#b9770e", "#1e8449"

    fig, axs = plt.subplots(2, 1, figsize=(11, 10.6), sharex=True,
                            layout="constrained")

    # ---------- Panel A: sink conductance / film coefficient (unchanged) ------
    ax = axs[0]
    ax.plot(Nf, Geff, "-o", color=C_G, lw=2.2, ms=7, zorder=3)
    ax.set_ylabel("effective sink conductance  G_eff  (W/K)", color=C_G)
    ax.tick_params(axis="y", labelcolor=C_G)
    ax.grid(alpha=0.25)
    ax.margins(x=0.06)
    ax.set_ylim(min(Geff) - 0.5, max(Geff) + 0.7)

    secy = ax.secondary_yaxis(
        "right", functions=(lambda g: g / A_top, lambda h: h * A_top))
    secy.set_ylabel("footprint film coeff  h_top  (W/m2K)", color=C_H)
    secy.tick_params(axis="y", colors=C_H)
    secy.yaxis.label.set_color(C_H)

    secx = ax.secondary_xaxis(
        "top", functions=(lambda n: n * per_cm, lambda d: d / per_cm))
    secx.set_xlabel("fin density  (fins per cm)")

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
            "air side is direction-symmetric: G_eff rises with fin area, then "
            "falls as narrow channels force airflow to bypass over the fin tips "
            "(Bejan optimal spacing)", transform=ax.transAxes, fontsize=8.5,
            style="italic", color="#555555", va="bottom")

    # ---------- Panel B: junction temperature vs fin density, BOTH directions -
    bx = axs[1]
    gpu_f = [r["GPU_fwd_C"] for r in rows]
    gpu_r = [r["GPU_rev_C"] for r in rows]
    fpga_f = [r["FPGA_fwd_C"] for r in rows]
    fpga_r = [r["FPGA_rev_C"] for r in rows]

    bx.plot(Nf, gpu_r, "-o", color=C_GPU, lw=2.4, ms=7,
            label="GPU  Tj  —  REVERSED (-X, GPU upstream)")
    bx.plot(Nf, gpu_f, "--o", color=C_GPU, lw=1.8, ms=5, mfc="white", alpha=0.9,
            label="GPU  Tj  —  original (+X, GPU downstream)")
    bx.plot(Nf, fpga_r, "-s", color=C_FPGA, lw=2.4, ms=6,
            label="FPGA Tj  —  REVERSED (-X, FPGA downstream)")
    bx.plot(Nf, fpga_f, "--s", color=C_FPGA, lw=1.8, ms=5, mfc="white", alpha=0.9,
            label="FPGA Tj  —  original (+X, FPGA upstream)")

    bx.set_ylabel("junction temperature  Tj  (deg C)")
    bx.set_xlabel("number of fins across the 115 mm base")
    bx.grid(alpha=0.25)
    bx.margins(x=0.06)
    bx.set_ylim(min(fpga_r + fpga_f) - 4, max(gpu_r + gpu_f) + 9)

    best = min(rows, key=lambda r: r["GPU_rev_C"])
    bx.axvline(best["n_fins"], color=C_OPT, ls="--", lw=1.5, alpha=0.8)
    dg = best["GPU_fwd_C"] - best["GPU_rev_C"]
    bx.annotate("min GPU Tj = %.1f C  @ %d fins (reversed)\n"
                "reversing airflow moves GPU Tj by only %.1f C\n"
                "(the k=8000 vapor chamber ties the two chips together)" %
                (best["GPU_rev_C"], best["n_fins"], abs(dg)),
                xy=(best["n_fins"], best["GPU_rev_C"]), xycoords="data",
                xytext=(0.58, 0.80), textcoords="axes fraction",
                ha="left", va="center", fontsize=9, color=C_OPT,
                arrowprops=dict(arrowstyle="->", color=C_OPT, lw=1.5),
                bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))
    bx.legend(loc="upper left", fontsize=8.6, framealpha=0.9)
    bx.set_title("Full conduction path  die -> TIM -> vapor chamber -> fin film "
                 "-> air:   solid = REVERSED airflow, dashed = original",
                 fontsize=10)

    fig.suptitle("Heat-sink fin-density optimization  —  28 mm sink "
                 "(8 mm vapor chamber + 20 mm Cu fins),  AIRFLOW REVERSED\n"
                 "%.0f LFM data-center air     •     300 W GPU + 50 W FPGA"
                 % lfm, fontsize=11.5, fontweight="bold")
    out = OUT / "fin_density_optimization_reversed.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "run":
        run()
    elif mode == "plot":
        plot()
    else:
        raise SystemExit("modes: run | plot")
