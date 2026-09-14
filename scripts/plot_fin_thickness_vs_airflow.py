#!/usr/bin/env python3
"""Overlay the fin-thickness conjugate sweeps at 200 / 400 / 600 LFM.

Reads the three summary JSONs produced by conjugate_fin_thickness.py
(fin_thickness_sweep{,_200lfm,_600lfm}/fin_thickness_summary.json) and draws a
single 3-panel comparison so the shift of the optimum with airflow is visible:

  A  sink conductance   G_conj  vs fin thickness   (one line per speed)
  B  fin efficiency     eta     vs fin thickness
  C  GPU junction temp  Tj      vs fin thickness   (optimum marked per speed)

Run:  .venv/bin/python scripts/plot_fin_thickness_vs_airflow.py
"""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.join(os.path.dirname(__file__), "..",
                    "ThermalSimExpansion9", "thermal_runs", "vc_1000fpm")

# (LFM, sub-folder, colour)
CASES = [
    (200, "fin_thickness_sweep_200lfm", "#2471a3"),
    (400, "fin_thickness_sweep",        "#1e7d34"),
    (600, "fin_thickness_sweep_600lfm", "#c0392b"),
]


def load(sub):
    p = os.path.join(ROOT, sub, "fin_thickness_summary.json")
    rows = json.load(open(p))
    rows.sort(key=lambda r: r["fin_t_mm"])
    return rows


def main():
    data = [(lfm, load(sub), col) for lfm, sub, col in CASES]

    fig, axs = plt.subplots(3, 1, figsize=(10, 12.5), sharex=True,
                            layout="constrained")

    for lfm, rows, col in data:
        t = [r["fin_t_mm"] for r in rows]
        axs[0].plot(t, [r["G_conj"] for r in rows], "-o", color=col, lw=2.2,
                    ms=6, label=f"{lfm} LFM")
        axs[1].plot(t, [r["eta_cfd"] * 100 for r in rows], "-o", color=col,
                    lw=2.2, ms=6, label=f"{lfm} LFM (measured)")
        axs[1].plot(t, [r["eta_analytic"] * 100 for r in rows], ":", color=col,
                    lw=1.4, alpha=0.7)
        gpu = [r["GPU_Tj_C"] for r in rows]
        axs[2].plot(t, gpu, "-o", color=col, lw=2.2, ms=6, label=f"{lfm} LFM")
        best = min(rows, key=lambda r: r["GPU_Tj_C"])
        axs[2].scatter([best["fin_t_mm"]], [best["GPU_Tj_C"]], s=160,
                       facecolors="none", edgecolors=col, linewidths=2.2,
                       zorder=5)
        axs[2].annotate("opt %.2f mm\n%.1f C" % (best["fin_t_mm"],
                        best["GPU_Tj_C"]),
                        xy=(best["fin_t_mm"], best["GPU_Tj_C"]),
                        textcoords="offset points", xytext=(8, 10),
                        fontsize=8, color=col, fontweight="bold")

    axs[0].set_ylabel("sink conductance  G_conj  (W/K)")
    axs[0].set_title("Higher airflow raises sink conductance "
                     "(more mass flow removes more heat)", fontsize=9.5)
    axs[1].set_ylabel("fin efficiency  eta  (%)")
    axs[1].set_title("Fin efficiency is HIGHER at low airflow (weaker h → the "
                     "fin keeps its tip warm more easily);\n"
                     "solid = CFD measured,  dotted = analytical tanh(mL)/mL",
                     fontsize=9.5)
    axs[2].set_ylabel("GPU junction temperature  Tj  (deg C)")
    axs[2].set_title("The optimum fin thickness shifts THINNER as airflow drops "
                     "(circled = min Tj per speed)", fontsize=9.5)
    axs[2].set_xlabel("fin thickness  (mm)   [58 fins, pitch fixed at 2.0 mm; "
                      "gap = 2.0 − thickness]")
    for ax in axs:
        ax.grid(alpha=0.25)
        ax.margins(x=0.08)
        ax.legend(loc="best", fontsize=8.5)

    fig.suptitle("Fin-thickness optimum vs data-center airflow  —  200 / 400 / "
                 "600 LFM\n58 fins • 2.0 mm pitch • 20 mm Cu fins • 8 mm vapor "
                 "chamber • 300 W GPU + 50 W FPGA",
                 fontsize=12, fontweight="bold")

    out = os.path.join(ROOT, "fin_thickness_vs_airflow.png")
    fig.savefig(out, dpi=150)
    print("wrote", out)

    # also print a compact comparison table
    print("\n  LFM   opt_t(mm)  GPU_Tj(C)   G_conj@opt   eta@opt")
    for lfm, rows, _ in data:
        b = min(rows, key=lambda r: r["GPU_Tj_C"])
        print("  %3d     %.2f      %6.2f      %6.2f       %.3f"
              % (lfm, b["fin_t_mm"], b["GPU_Tj_C"], b["G_conj"], b["eta_cfd"]))


if __name__ == "__main__":
    main()
