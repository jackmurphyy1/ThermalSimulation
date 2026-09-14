#!/usr/bin/env python3
"""Comparison figure: fin-density optimisation, REVERSED airflow,
400 LFM vs 1200 LFM data-center air.  Clean version -- no text boxes over data.

Panel A: effective sink conductance G_eff vs fin count, both speeds.
Panel B: GPU / FPGA junction temperature (reversed airflow) vs fin count.

Optima are marked with thin vertical lines only; all numbers live in the
legends and the sub-titles, so nothing sits on top of the curves.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path("/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation")
VC = ROOT / "ThermalSimExpansion9" / "thermal_runs" / "vc_1000fpm"
TREE11 = (ROOT / "ThermalSimExpansion11" / "thermal_runs"
          / "fin_density_sweep_1200lfm")
J400 = VC / "airflow_direction" / "airflow_direction_fin_sweep.json"
J1200 = TREE11 / "airflow_direction_reversed" / "airflow_direction_reversed_1200lfm.json"
OUT = TREE11 / "fin_density_optimization_1200_vs_400_reversed.png"

C400, C1200 = "#2471a3", "#c0392b"
C_GPU, C_FPGA = "#b9770e", "#1e8449"


def load(p):
    d = json.load(open(p))
    return d, sorted(d["rows"], key=lambda r: r["n_fins"])


def main():
    d4, r4 = load(J400)
    d12, r12 = load(J1200)

    Nf4 = [r["n_fins"] for r in r4]
    Nf12 = [r["n_fins"] for r in r12]
    G4 = [r["G_eff"] for r in r4]
    G12 = [r["G_eff"] for r in r12]
    pk4 = max(r4, key=lambda r: r["G_eff"])
    pk12 = max(r12, key=lambda r: r["G_eff"])
    best4 = min(r4, key=lambda r: r["GPU_rev_C"])
    best12 = min(r12, key=lambda r: r["GPU_rev_C"])
    A_top = r4[0]["G_eff"] / r4[0]["h_top_equiv"]

    fig, axs = plt.subplots(2, 1, figsize=(11, 10), sharex=True,
                            layout="constrained")

    # ---------- Panel A: G_eff vs fins, both speeds --------------------------
    ax = axs[0]
    ax.plot(Nf12, G12, "-o", color=C1200, lw=2.4, ms=7, zorder=3,
            label="1200 LFM (6.10 m/s)   peak %.1f W/K @ %d fins"
                  % (pk12["G_eff"], pk12["n_fins"]))
    ax.plot(Nf4, G4, "-o", color=C400, lw=2.2, ms=6, zorder=3,
            label="400 LFM (2.03 m/s)   peak %.1f W/K @ %d fins"
                  % (pk4["G_eff"], pk4["n_fins"]))
    ax.axvline(pk12["n_fins"], color=C1200, ls="--", lw=1.2, alpha=0.6)
    ax.axvline(pk4["n_fins"], color=C400, ls="--", lw=1.2, alpha=0.6)

    ax.set_ylabel("effective sink conductance  G_eff  (W/K)")
    ax.grid(alpha=0.25)
    ax.margins(x=0.06)
    ax.set_ylim(0, max(G12) + 3)
    secy = ax.secondary_yaxis(
        "right", functions=(lambda g: g / A_top, lambda h: h * A_top))
    secy.set_ylabel("footprint film coeff  h_top  (W/m2K)")
    ax.legend(loc="center right", fontsize=10, framealpha=0.95)
    ax.set_title("Effective sink conductance vs fin count "
                 "(air side, direction-symmetric)", fontsize=10.5)

    # ---------- Panel B: reversed-airflow junction temps, both speeds --------
    bx = axs[1]
    bx.plot(Nf12, [r["GPU_rev_C"] for r in r12], "-o", color=C_GPU, lw=2.4,
            ms=7, label="GPU  Tj  —  1200 LFM   (min %.1f C @ %d fins)"
                        % (best12["GPU_rev_C"], best12["n_fins"]))
    bx.plot(Nf4, [r["GPU_rev_C"] for r in r4], "--o", color=C_GPU, lw=1.8,
            ms=5, mfc="white", alpha=0.9,
            label="GPU  Tj  —  400 LFM    (min %.1f C @ %d fins)"
                  % (best4["GPU_rev_C"], best4["n_fins"]))
    bx.plot(Nf12, [r["FPGA_rev_C"] for r in r12], "-s", color=C_FPGA, lw=2.4,
            ms=6, label="FPGA Tj  —  1200 LFM")
    bx.plot(Nf4, [r["FPGA_rev_C"] for r in r4], "--s", color=C_FPGA, lw=1.8,
            ms=5, mfc="white", alpha=0.9, label="FPGA Tj  —  400 LFM")
    bx.axvline(best12["n_fins"], color=C1200, ls="--", lw=1.2, alpha=0.6)

    bx.set_ylabel("junction temperature  Tj  (deg C)")
    bx.set_xlabel("number of fins across the 115 mm base")
    bx.grid(alpha=0.25)
    bx.margins(x=0.06)
    bx.legend(loc="center right", fontsize=9.5, framealpha=0.95)
    bx.set_title("Junction temperature, reversed airflow (GPU upstream):  "
                 "solid = 1200 LFM, dashed = 400 LFM", fontsize=10.5)

    fig.suptitle("Heat-sink fin-density optimization  —  28 mm vapor-chamber "
                 "sink,  REVERSED airflow\n"
                 "400 LFM vs 1200 LFM data-center air     •     "
                 "300 W GPU + 50 W FPGA", fontsize=12, fontweight="bold")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=150)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
