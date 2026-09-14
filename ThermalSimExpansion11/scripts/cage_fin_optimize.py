#!/usr/bin/env python3
"""Ideal fin setup for the TRANSCEIVER-CAGE heatsink @ 1200 LFM.

Mirrors the main-sink methodology: first a fin-DENSITY sweep (fixed 0.40 mm
thickness) to locate the real-cooling peak, then a fin-THICKNESS sweep at that
best count.  Scoring metric is the efficiency-corrected REAL conductance
    G_real = h_surf * (A_base + eta * A_fin)
with h_surf recovered from the CFD via LMTD and eta = tanh(mL)/mL.

Cage envelope is FIXED: 92.5 mm wide x 80 mm deep x 16.05 mm tall, bare copper
(k=390).  Only the fin count (pitch) and thickness change.  Fault-tolerant:
a CFD point that fails to converge is skipped and JSON is still written.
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
W = 0.0925          # cage sink width (m)
FIN_L = 0.080       # flow-direction depth (m)
FIN_H = 0.01605     # fin height (m)
BASE_H = 0.008
TOP_CLR = 0.003
K_FIN = 390.0       # copper
DTW = F.DT_WALL

COUNTS = [37, 47, 57, 67, 77, 87]        # density sweep (fixed 0.40 mm)
T_DENS = 0.40e-3
THICKS_MM = [0.15, 0.20, 0.30, 0.40, 0.50, 0.65]   # thickness sweep at best count

OUT = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "cage_fin_optimize"


def metrics(nf, t, r):
    pitch = W / nf
    G_eff = nf * r["Q_adv_pitch"] / DTW
    aw = r["air_warming_K"]
    dtin, dtout = DTW, DTW - aw
    lmtd = (dtin - dtout) / math.log(dtin / dtout)
    A_fin = nf * (2 * FIN_H * FIN_L + t * FIN_L)
    A_base = max(0.0, W - nf * t) * FIN_L
    h_surf = (G_eff * DTW) / ((A_fin + A_base) * lmtd)
    m = math.sqrt(2 * h_surf / (K_FIN * t))
    Lc = FIN_H + t / 2
    eta = math.tanh(m * Lc) / (m * Lc)
    G_real = h_surf * (A_base + eta * A_fin)
    return dict(nf=nf, t_mm=t * 1e3, pitch_mm=pitch * 1e3, gap_mm=(pitch - t) * 1e3,
                h_surf=h_surf, mL=m * Lc, eta=eta, G_eff=G_eff, G_real=G_real,
                air_warming_K=aw, h_top=r["h_top"])


def run_point(nf, t, tag):
    pitch = W / nf
    g = dict(W_BASE=W, FIN_L=FIN_L, BASE_H=BASE_H, FIN_H=FIN_H, TOP_CLR=TOP_CLR,
             FIN_T=t, pitch=pitch, nf=nf, a_top=FIN_L * W)
    try:
        r = SW.cfd(g, U_1200, str(OUT / "cfd" / tag))
    except Exception as e:                          # noqa: BLE001
        print("  [skip] nf=%d t=%.2f mm : %s" % (nf, t * 1e3, e), flush=True)
        return None
    d = metrics(nf, t, r)
    print("  nf=%2d  pitch=%.3f  gap=%.3f mm  h_surf=%5.1f  eta=%.1f%%  "
          "G_eff=%.2f  G_real=%.2f  air+%.1fK"
          % (nf, d["pitch_mm"], d["gap_mm"], d["h_surf"], d["eta"] * 100,
             d["G_eff"], d["G_real"], d["air_warming_K"]), flush=True)
    return d


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("CAGE sink %gx%g mm, %.2f mm tall, bare Cu @1200 LFM" %
          (W * 1e3, FIN_L * 1e3, FIN_H * 1e3))

    print("\n--- DENSITY sweep (t=0.40 mm) ---")
    dens = [d for d in (run_point(n, T_DENS, "d%02d" % n) for n in COUNTS) if d]
    best = max(dens, key=lambda d: d["G_real"])
    nfb = best["nf"]
    print("  -> best density: %d fins (G_real=%.2f W/K, pitch %.3f mm)"
          % (nfb, best["G_real"], best["pitch_mm"]))

    print("\n--- THICKNESS sweep (nf=%d) ---" % nfb)
    thk = [d for d in (run_point(nfb, tm * 1e-3, "t%03d" % round(tm * 100))
                       for tm in THICKS_MM) if d]
    bestt = max(thk, key=lambda d: d["G_real"])
    print("  -> best thickness: %.2f mm (G_real=%.2f W/K, gap %.3f mm, eta %.1f%%)"
          % (bestt["t_mm"], bestt["G_real"], bestt["gap_mm"], bestt["eta"] * 100))

    out = dict(envelope=dict(width_mm=W * 1e3, depth_mm=FIN_L * 1e3,
                             height_mm=FIN_H * 1e3, material="copper"),
               density_sweep=dens, best_density=best,
               thickness_sweep=thk, best_thickness=bestt)
    (OUT / "cage_fin_optimize.json").write_text(json.dumps(out, indent=2))
    print("\nwrote", OUT / "cage_fin_optimize.json")


if __name__ == "__main__":
    main()
