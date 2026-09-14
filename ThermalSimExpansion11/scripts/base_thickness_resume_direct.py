#!/usr/bin/env python3
"""Resume the 1200 LFM base-thickness sweep for the remaining base thicknesses
using the DIRECT (UMFPACK) linear solver -- far faster/robuster on the tall-fin
meshes than the default iterative BiCGStabl.  Merges with the already-solved
points [3,4,5 mm] and re-plots.  Converged G_eff is solver-independent, so the
mix is consistent.
"""
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
sys.path.insert(0, f"{ROOT}/scripts")
sys.path.insert(0, f"{ROOT}/ThermalSimExpansion11/scripts")

import fin_density_sweep as S
import base_thickness_sweep_1200lfm as BT

REMAINING = [6.0, 7.0, 8.0, 10.0, 12.0]


def cfd_direct(base_h_mm):
    fin_h_mm = BT.TOTAL_MM - base_h_mm
    base_h, fin_h = base_h_mm / 1e3, fin_h_mm / 1e3
    tag = "b%02d" % round(base_h_mm)
    casedir = f"{BT.OUT}/cfd/{tag}"
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(casedir + "/*"):
        if os.path.isfile(f):
            os.remove(f)
    S.BASE_H, S.FIN_H = base_h, fin_h
    gap = BT.PITCH - S.FIN_T
    lc_chan = min(1.5e-4, max(3.0e-5, gap / 8.0))
    dist_max = min(3.0e-3, max(1.0e-3, gap))
    t0 = time.time()
    mesh = S.build_mesh(BT.PITCH, f"{casedir}/m.msh", fin_t=S.FIN_T, fin_h=fin_h,
                        base_h=base_h, clr=S.TOP_CLR, lc_chan=lc_chan,
                        lc_far=2.0e-3, dist_max=dist_max)
    subprocess.run([S.ELMERGRID, "14", "2", "m.msh", "-out", "mesh"], cwd=casedir,
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sif = S._sif("mesh", S.U_INLET, ss_iters=60, flow_relax=0.4)
    sif = sif.replace("Linear System Solver = Iterative",
                      "Linear System Solver = Direct\n"
                      "  Linear System Direct Method = UMFPACK")
    open(f"{casedir}/case.sif", "w").write(sif)
    open(f"{casedir}/ELMERSOLVER_STARTINFO", "w").write("case.sif\n")
    with open(f"{casedir}/elmer.log", "w") as log:
        subprocess.run([S.ELMERSOLVER, "case.sif"], cwd=casedir, check=True,
                       stdout=log, stderr=subprocess.STDOUT)
    r = S.post(casedir, BT.PITCH)
    r.update(base_h_mm=base_h_mm, fin_h_mm=fin_h_mm, tag=tag,
             n_elem_3d=mesh["n_elem_3d"], wall_time_s=round(time.time() - t0, 1))
    print("  [CFD-direct %s] base=%4.1f fin=%4.1f | G_eff=%6.2f W/K h_top=%5.0f "
          "| air+%.1fK ceil=%.2f mass%+.2f%% | %.0fs"
          % (tag, base_h_mm, fin_h_mm, r["G_eff"], r["h_top_equiv"],
             r["air_warming_K"], r["ceiling_frac"], r["mass_err_pct"],
             r["wall_time_s"]), flush=True)
    return r


def main():
    existing = json.load(open(BT.AGG))
    done = {round(r["base_h_mm"]) for r in existing}
    print("already solved:", sorted(done), flush=True)
    rows = list(existing)
    for b in REMAINING:
        if round(b) in done:
            continue
        r = cfd_direct(b)
        r = BT._calc_one(r)
        rows.append(r)
        rows.sort(key=lambda x: x["base_h_mm"])
        json.dump(rows, open(BT.AGG, "w"), indent=2)
    BT.plot(rows)


if __name__ == "__main__":
    main()
