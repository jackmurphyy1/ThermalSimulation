#!/usr/bin/env python3
"""Convection coefficient vs approach velocity, from the airflow sweep CFD runs.

Re-posts each stored Elmer unit-cell CFD (main 96-fin sink + cage 47-fin sink)
at every swept speed and plots TWO coefficients vs velocity:

  * h_top  = G_eff / A_footprint   -- the EFFECTIVE areal coefficient the model
             uses (fin area gain baked in; this is what sizes the junction temps).
  * h_surf = Q / (A_wetted * LMTD) -- the TRUE convective film coefficient on the
             fin walls (log-mean air delta; the physical h in q=h*dT).

A power-law h = a*U^n is fit to each and annotated.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fin_density_sweep as F                     # noqa: E402
import sweep_cage_speed as SW                      # noqa: E402

CFD = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "airflow_sweep_3source" / "cfd"
OUT = CFD.parent / "convection_coefficient_vs_velocity.png"
LFM_MS = 0.00508
SPEEDS_LFM = [200, 400, 600, 800, 1000, 1200]
DTW = F.DT_WALL

MAIN96 = dict(W_BASE=0.115, FIN_L=0.210, BASE_H=0.008, FIN_H=0.020, TOP_CLR=0.003,
              FIN_T=0.0004, pitch=0.115 / 96.0, nf=96, a_top=0.210 * 0.115)


def wetted_area(g):
    Nf = g["nf"]
    A_fin = Nf * (2 * g["FIN_H"] * g["FIN_L"] + g["FIN_T"] * g["FIN_L"])
    A_base = max(0.0, g["W_BASE"] - Nf * g["FIN_T"]) * g["FIN_L"]
    return A_fin + A_base


def analyse(g, tag_prefix):
    U, htop, hsurf = [], [], []
    A_wet = wetted_area(g)
    for lfm in SPEEDS_LFM:
        u = lfm * LFM_MS
        SW._set_globals(g, u)                      # sets F.* geometry + U_INLET
        casedir = str(CFD / ("%s_%d" % (tag_prefix, lfm)))
        r = F.post(casedir, g["pitch"])
        G_eff = g["nf"] * r["Q_adv_pitch"] / DTW
        h_top = G_eff / g["a_top"]
        aw = r["air_warming_K"]
        dtin, dtout = DTW, DTW - aw
        lmtd = (dtin - dtout) / math.log(dtin / dtout)
        h_s = (G_eff * DTW) / (A_wet * lmtd)
        U.append(u); htop.append(h_top); hsurf.append(h_s)
        print("  %s %4d LFM  U=%.2f m/s  h_top=%7.1f  h_surf=%5.1f  (air+%.1fK)"
              % (tag_prefix, lfm, u, h_top, h_s, aw))
    return np.array(U), np.array(htop), np.array(hsurf)


def fit_pow(U, h):
    n, lna = np.polyfit(np.log(U), np.log(h), 1)
    return math.exp(lna), n


def main():
    print("MAIN 96-fin sink:")
    Um, htop_m, hsurf_m = analyse(MAIN96, "main")
    print("CAGE 47-fin sink:")
    Uc, htop_c, hsurf_c = analyse(SW.CAGE, "cage")

    fig, (axL, axR) = plt.subplots(1, 2, figsize=(13.5, 5.8))

    # left: effective footprint coefficient
    for U, h, col, lab in ((Um, htop_m, "#c1121f", "Main 96-fin sink"),
                           (Uc, htop_c, "#6a4c93", "Cage 47-fin sink")):
        a, n = fit_pow(U, h)
        axL.plot(U, h, "o-", color=col, lw=2.2, ms=7,
                 label="%s   (h \u221d U$^{%.2f}$)" % (lab, n))
    axL.set_title("Effective footprint coefficient\n"
                  "h$_{top}$ = G$_{eff}$ / A$_{base}$ (fin area gain baked in)",
                  fontsize=11)
    axL.set_ylabel("h$_{top}$  (W/m\u00b2K)", fontsize=11)

    # right: true surface film coefficient
    for U, h, col, lab in ((Um, hsurf_m, "#c1121f", "Main 96-fin sink"),
                           (Uc, hsurf_c, "#6a4c93", "Cage 47-fin sink")):
        a, n = fit_pow(U, h)
        axR.plot(U, h, "s-", color=col, lw=2.2, ms=7,
                 label="%s   (h \u221d U$^{%.2f}$)" % (lab, n))
    axR.set_title("True surface film coefficient\n"
                  "h$_{surf}$ = Q / (A$_{wetted}$ \u00b7 LMTD)", fontsize=11)
    axR.set_ylabel("h$_{surf}$  (W/m\u00b2K)", fontsize=11)

    for ax in (axL, axR):
        ax.set_xlabel("Approach velocity  (m/s)", fontsize=11)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=9.5, loc="upper left", framealpha=0.95)
        sec = ax.secondary_xaxis(
            "top", functions=(lambda u: u / LFM_MS, lambda l: l * LFM_MS))
        sec.set_xlabel("Approach airflow  (LFM)", fontsize=9.5)

    fig.suptitle("Convection coefficient vs velocity \u2014 laminar CFD unit cells "
                 "(fixed geometry)", fontsize=12.5, y=1.03)
    fig.tight_layout()
    fig.savefig(OUT, dpi=150, bbox_inches="tight")
    print("\nwrote", OUT)


if __name__ == "__main__":
    main()
