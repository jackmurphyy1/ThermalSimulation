#!/usr/bin/env python3
"""Ideal fin setup for the transceiver-cage heatsink @ 1200 LFM (two panels).

Top    : fin-DENSITY sweep (t=0.40 mm) -- CFD ceiling G_eff saturates ~77-87
         fins while efficiency-corrected real cooling G_real keeps climbing;
         the cage was UNDER-finned at its 47-fin baseline.
Bottom : fin-THICKNESS sweep at the chosen 87-fin count -- real cooling peaks
         at 0.50 mm, then the channel chokes.
Clean styling: numbers live in the legend, nothing written over the curves.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "thermal_runs" / "cage_fin_optimize"
d = json.loads((OUT / "cage_fin_optimize.json").read_text())

dens = d["density_sweep"]
thk = d["thickness_sweep"]
nfb = d["best_density"]["nf"]

nf = [r["nf"] for r in dens]
g_eff_d = [r["G_eff"] for r in dens]
g_real_d = [r["G_real"] for r in dens]

t = [r["t_mm"] for r in thk]
g_real_t = [r["G_real"] for r in thk]
g_eff_t = [r["G_eff"] for r in thk]
ipk = max(range(len(g_real_t)), key=lambda i: g_real_t[i])
t_pk, g_pk = t[ipk], g_real_t[ipk]

cE, cR, cB = "#7f7f7f", "#d62728", "#1f77b4"

fig, (axD, axT) = plt.subplots(2, 1, figsize=(8.6, 7.6),
                               gridspec_kw=dict(hspace=0.28))

# --- top: density ---
axD.plot(nf, g_eff_d, "o--", color=cE, lw=2.0, ms=6,
         label="G_eff  (CFD ceiling \u2013 heat actually advected)")
axD.plot(nf, g_real_d, "s-", color=cR, lw=2.4, ms=7,
         label="G_real  (efficiency-corrected real cooling)")
axD.axvline(47, color="k", ls=":", lw=1.2, alpha=0.5)
axD.axvline(nfb, color=cB, ls=":", lw=1.3, alpha=0.7)
axD.plot([47], [g_real_d[nf.index(47)]], "kv", ms=10,
         label="47-fin baseline (current cage sink)")
axD.plot([nfb], [g_real_d[nf.index(nfb)]], "*", color=cB, ms=20, zorder=5,
         label="chosen density  %d fins (pitch %.2f mm)" % (nfb, 92.5 / nfb))
axD.set_xlabel("Fin count across 92.5 mm width      (t = 0.40 mm)")
axD.set_ylabel("Conductance  (W/K)")
axD.set_title("Cage sink DENSITY sweep:  under-finned at 47 \u2013 G_eff saturates "
              "by ~77\u201387 fins", fontsize=11)
axD.grid(True, alpha=0.25)
axD.legend(loc="upper left", framealpha=0.95, fontsize=9)

# --- bottom: thickness ---
axT.plot(t, g_eff_t, "o--", color=cE, lw=2.0, ms=6, label="G_eff  (CFD ceiling)")
axT.plot(t, g_real_t, "s-", color=cR, lw=2.4, ms=7,
         label="G_real  (efficiency-corrected real cooling)")
axT.plot([t_pk], [g_pk], "*", color=cR, ms=20, zorder=5,
         label="cooling optimum  t=%.2f mm  (G_real=%.1f W/K)" % (t_pk, g_pk))
axT.axvline(t_pk, color=cR, ls=":", lw=1.3, alpha=0.6)
axT.set_xlabel("Fin thickness  (mm)      [%d fins, pitch %.2f mm]" % (nfb, 92.5 / nfb))
axT.set_ylabel("Conductance  (W/K)")
axT.set_title("Cage sink THICKNESS sweep (%d fins):  real cooling peaks at "
              "0.50 mm, then chokes" % nfb, fontsize=11)
axT.grid(True, alpha=0.25)
axT.legend(loc="lower center", framealpha=0.95, fontsize=9)

fig.tight_layout()
p = OUT / "cage_fin_optimize.png"
fig.savefig(p, dpi=150)
print("wrote", p)
