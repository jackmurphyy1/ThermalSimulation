#!/usr/bin/env python3
"""Extend the MAIN-sink fin-DENSITY sweep to high FILL FACTOR (toward 99%).

Fill factor phi = N * fin_t / W_base  (fraction of the 115 mm base width that is
copper).  The stored sweep (fin_density_summary.json) covers N=46..128
(phi 16..44%).  Here we push N higher at the SAME 0.40 mm fin thickness so the
channels progressively choke (gap = W/N - t -> 0).

Only the CFD effective conductance G_eff is needed, so we run the Elmer unit
cell WITHOUT the CalculiX conjugate solve.  The tight, high-blockage channels
make the iterative BiCGStab+ILU solver diverge, so we swap in a DIRECT (UMFPACK)
linear solver and strong flow under-relaxation (0.2) -- this converges cleanly.

Fault tolerant + incremental JSON.  Sub-cell gaps below ~40 um cannot be meshed
(continuum-cell floor), so the sweep naturally stops in the ~90% fill region;
the 90->99% tail is handled analytically in the plot script.
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fin_density_sweep as F                       # noqa: E402

U_1200 = 6.096
W = 0.115
FIN_T = 0.0004
F.U_INLET = U_1200
F.FIN_T = FIN_T
F.W_BASE = W
F.FIN_L = 0.210
F.FIN_H = 0.020
F.BASE_H = 0.008
F.TOP_CLR = 0.003

OUT = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "fin_density_highfill_1200lfm"
F.OUT_ROOT = str(OUT)

RELAX = 0.2
SS_ITERS = 120
COUNTS = [144, 160, 176, 192, 208, 224, 240, 252, 260, 268]


def run_direct(nf):
    pitch = W / nf
    gap = pitch - FIN_T
    fill = nf * FIN_T / W
    lc = min(1.2e-4, max(2.0e-5, gap / 8))
    dmax = min(3.0e-3, max(4.0e-4, 2.5 * gap))
    cd = str(OUT / "cfd" / ("n%03d" % nf))
    os.makedirs(cd, exist_ok=True)
    for f in glob.glob(cd + "/*"):
        if os.path.isfile(f):
            os.remove(f)
    try:
        F.build_mesh(pitch, cd + "/m.msh", lc_chan=lc, lc_far=2.0e-3, dist_max=dmax)
        subprocess.run([F.ELMERGRID, "14", "2", "m.msh", "-out", "mesh"], cwd=cd,
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sif = F._sif("mesh", U_1200, ss_iters=SS_ITERS, flow_relax=RELAX)
        sif = sif.replace(
            "Linear System Solver = Iterative",
            "Linear System Solver = Direct\n  Linear System Direct Method = UMFPACK")
        open(cd + "/case.sif", "w").write(sif)
        open(cd + "/ELMERSOLVER_STARTINFO", "w").write("case.sif\n")
        t0 = time.time()
        with open(cd + "/elmer.log", "w") as log:
            subprocess.run([F.ELMERSOLVER, "case.sif"], cwd=cd, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        r = F.post(cd, pitch)
        dt = time.time() - t0
    except Exception as e:                           # noqa: BLE001
        print("  [skip] N=%3d gap=%.3f mm fill=%.1f%% : %s"
              % (nf, gap * 1e3, fill * 100, str(e)[:70]), flush=True)
        return None
    if not (r["finite"] and abs(r["mass_err_pct"]) < 8.0):
        print("  [reject] N=%3d fill=%.1f%% G_eff=%.2f massErr=%.2f%% (non-converged)"
              % (nf, fill * 100, r["G_eff"], r["mass_err_pct"]), flush=True)
        return None
    print("  N=%3d  pitch=%.3f  gap=%.3f mm  fill=%4.1f%%  G_eff=%6.2f  "
          "air+%.1fK  ceil=%.2f  mass%+.2f%%  %.0fs"
          % (nf, pitch * 1e3, gap * 1e3, fill * 100, r["G_eff"],
             r["air_warming_K"], r["ceiling_frac"], r["mass_err_pct"], dt), flush=True)
    return dict(n_fins=nf, pitch_mm=pitch * 1e3, gap_mm=gap * 1e3,
                fill_factor=fill, G_eff=r["G_eff"], h_top=r["h_top_equiv"],
                air_warming_K=r["air_warming_K"], ceiling_frac=r["ceiling_frac"],
                mass_err_pct=r["mass_err_pct"])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("MAIN high-fill density sweep @1200 LFM (direct solver, relax %.1f), "
          "t=0.40 mm" % RELAX)
    rows = []
    for nf in COUNTS:
        d = run_direct(nf)
        if d:
            rows.append(d)
            (OUT / "fin_density_highfill.json").write_text(json.dumps(rows, indent=2))
    print("\nwrote", OUT / "fin_density_highfill.json", "(%d pts)" % len(rows))


if __name__ == "__main__":
    main()
