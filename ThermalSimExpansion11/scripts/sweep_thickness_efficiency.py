#!/usr/bin/env python3
"""Fin THICKNESS vs efficiency sweep for the 105-fin main heatsink @1200 LFM.

Fixed hardware: 105 copper fins across the 115 mm width, 20 mm tall, vapor-
chamber base, reversed 1200 LFM (6.096 m/s) air.  Only the fin THICKNESS is
swept.  For each thickness a fresh Elmer CFD unit cell is solved, the true
surface film coefficient h_surf is recovered (LMTD), and the fin efficiency
eta = tanh(mL)/mL (m = sqrt(2 h_surf/(k t))) is computed.  Also reports the
CFD conductance G_eff (isothermal-fin) and the efficiency-corrected REAL
conductance G_real = h_surf*(A_base + eta*A_fin) -- the metric that actually
sets cooling -- so the eta-vs-cooling tradeoff is visible.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import sweep_cage_speed as SW                      # noqa: E402
import fin_density_sweep as F                      # noqa: E402

U_1200 = 6.096
NF = 105
W = 0.115
FIN_H = 0.020
FIN_L = 0.210
K_FIN = 390.0
DTW = F.DT_WALL
PITCH = W / NF                                      # 1.0952 mm, fixed (105 fins)

THICK_MM = [0.15, 0.20, 0.30, 0.40, 0.50, 0.65, 0.80]

OUT = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "thickness_sweep_105fin"


def run_one(t_mm):
    t = t_mm * 1e-3
    g = dict(W_BASE=W, FIN_L=FIN_L, BASE_H=0.008, FIN_H=FIN_H, TOP_CLR=0.003,
             FIN_T=t, pitch=PITCH, nf=NF, a_top=FIN_L * W)
    r = SW.cfd(g, U_1200, str(OUT / "cfd" / ("t%03d" % round(t_mm * 100))))
    G_eff = r["G_eff"]
    aw = r["air_warming_K"]
    dtin, dtout = DTW, DTW - aw
    lmtd = (dtin - dtout) / math.log(dtin / dtout)
    A_fin = NF * (2 * FIN_H * FIN_L + t * FIN_L)
    A_base = max(0.0, W - NF * t) * FIN_L
    A_wet = A_fin + A_base
    h_surf = (G_eff * DTW) / (A_wet * lmtd)
    m = math.sqrt(2 * h_surf / (K_FIN * t))
    Lc = FIN_H + t / 2
    eta = math.tanh(m * Lc) / (m * Lc)
    G_real = h_surf * (A_base + eta * A_fin)        # finite-conductivity fins
    gap = (PITCH - t) * 1e3
    print("  t=%.2f mm  gap=%.3f mm  h_surf=%5.1f  mL=%.3f  eta=%.1f%%  "
          "G_eff=%.2f  G_real=%.2f  air+%.1fK"
          % (t_mm, gap, h_surf, m * Lc, eta * 100, G_eff, G_real, aw), flush=True)
    return dict(t_mm=t_mm, gap_mm=gap, h_surf=h_surf, mL=m * Lc, eta=eta,
                G_eff=G_eff, G_real=G_real, air_warming_K=aw,
                h_top=r["h_top"], A_fin_m2=A_fin)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("105-fin main sink @1200 LFM, pitch=%.4f mm; sweeping fin thickness"
          % (PITCH * 1e3))
    rows = [run_one(t) for t in THICK_MM]
    (OUT / "thickness_sweep_105fin.json").write_text(json.dumps(rows, indent=2))
    print("\nwrote", OUT / "thickness_sweep_105fin.json")


if __name__ == "__main__":
    main()
