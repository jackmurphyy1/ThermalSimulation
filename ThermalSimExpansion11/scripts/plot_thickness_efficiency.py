#!/usr/bin/env python3
"""Fin thickness vs efficiency (and real cooling) for the 105-fin main sink.

Left axis  : fin efficiency eta = tanh(mL)/mL  -- rises monotonically with t
Right axis : G_real = h_surf*(A_base+eta*A_fin) -- the efficiency-corrected
             cooling conductance, which PEAKS then falls (thick fins choke air).

The whole point: max EFFICIENCY is NOT max COOLING.  Kept deliberately clean --
all numbers live in the legend/axis labels, nothing is written over the curves.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "thermal_runs" / "thickness_sweep_105fin"
rows = json.loads((OUT / "thickness_sweep_105fin.json").read_text())

t = [r["t_mm"] for r in rows]
eta = [r["eta"] * 100 for r in rows]
greal = [r["G_real"] for r in rows]

# cooling optimum
ipk = max(range(len(greal)), key=lambda i: greal[i])
t_pk, g_pk = t[ipk], greal[ipk]

cE, cG = "#1f77b4", "#d62728"

fig, (axE, axG) = plt.subplots(2, 1, figsize=(8.6, 7.2), sharex=True,
                               gridspec_kw=dict(hspace=0.12))

# --- top panel: fin efficiency ---
axE.plot(t, eta, "o-", color=cE, lw=2.4, ms=7,
         label="Fin efficiency  \u03b7 = tanh(mL)/mL")
axE.set_ylabel("Fin efficiency  \u03b7  (%)", color=cE)
axE.tick_params(axis="y", labelcolor=cE)
axE.set_ylim(70, 100)
axE.grid(True, alpha=0.25)
axE.legend(loc="lower right", framealpha=0.95, fontsize=9)
axE.set_title("105-fin main heatsink @ 1200 LFM:  thicker fins are MORE efficient "
              "but cool LESS", fontsize=11)

# --- bottom panel: real cooling conductance ---
axG.plot(t, greal, "s-", color=cG, lw=2.4, ms=7,
         label="Real cooling conductance  G_real = h\u00b7(A_base+\u03b7\u00b7A_fin)")
axG.plot([t_pk], [g_pk], "*", color=cG, ms=20, zorder=5,
         label="Cooling optimum  t=%.2f mm  (G_real=%.1f W/K)" % (t_pk, g_pk))
axG.axvline(t_pk, color=cG, ls=":", lw=1.3, alpha=0.6)
axE.axvline(t_pk, color=cG, ls=":", lw=1.3, alpha=0.6)
axG.set_ylabel("Real cooling conductance  G_real  (W/K)", color=cG)
axG.tick_params(axis="y", labelcolor=cG)
axG.set_ylim(30, 70)
axG.grid(True, alpha=0.25)
axG.legend(loc="lower center", framealpha=0.95, fontsize=9)

axG.set_xlabel("Fin thickness  (mm)      [105 fins, pitch 1.095 mm, gap = pitch \u2212 t]")
axG.set_xlim(0.10, 0.70)

fig.tight_layout()
p = OUT / "thickness_vs_efficiency.png"
fig.savefig(p, dpi=150)
print("wrote", p)
