#!/usr/bin/env python3
"""Extra cage-fin CFD unit-cell solves at higher approach speeds.

Reuses the validated laminar Navier-Stokes + heat unit cell (fin_density_sweep)
with the REAL cage geometry (47 fins, 0.5 mm thick, 2.0 mm pitch, 16.05 mm tall,
80 mm long, copper) to extend the speed sweep into the turbulent GPU-fan regime
(Re ~ 4000-5000).  Writes result.json per case and appends to a combined file.

The solve is steady LAMINAR NS, so above the ~2300 duct transition these h are a
CONSERVATIVE lower bound (real turbulent mixing raises h, which lowers efficiency
even further).  They are still ACTUAL CFD (NS solved at every mesh node), not a
correlation.
"""
import glob
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fin_density_sweep as F  # noqa: E402

MPH_MS = 0.44704
OUT = HERE.parent / "ThermalSimExpansion10" / "thermal_runs" / "cage_speed_sweep"

CAGE = dict(W_BASE=0.0925, FIN_L=0.080, BASE_H=0.008, FIN_H=0.01605,
            TOP_CLR=0.003, FIN_T=0.0005, pitch=0.002, nf=47,
            a_top=0.080 * 0.0925)
NU = F.MU / F.RHO


def channel_Re(g, U):
    gap = g["pitch"] - g["FIN_T"]
    H = g["FIN_H"]
    Dh = 2.0 * gap * H / (gap + H)
    u_ch = U / (1.0 - g["FIN_T"] / g["pitch"])
    return u_ch * Dh / NU


def run_cage(mph):
    g = CAGE
    U = mph * MPH_MS
    tag = "%dmph" % round(mph)
    casedir = str(OUT / "cfd" / ("cage_" + tag))
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(casedir + "/*"):
        if os.path.isfile(f):
            os.remove(f)
    # set the module geometry globals + inlet speed
    F.W_BASE, F.FIN_L, F.BASE_H = g["W_BASE"], g["FIN_L"], g["BASE_H"]
    F.FIN_H, F.TOP_CLR, F.FIN_T = g["FIN_H"], g["TOP_CLR"], g["FIN_T"]
    F.U_INLET = U
    pitch = g["pitch"]
    gap = pitch - g["FIN_T"]
    lc_chan = min(1.5e-4, max(1.8e-5, gap / 8.0))
    dist_max = min(3.0e-3, max(1.0e-3, gap))
    F.build_mesh(pitch, casedir + "/m.msh", fin_t=g["FIN_T"], fin_h=g["FIN_H"],
                 base_h=g["BASE_H"], clr=g["TOP_CLR"], lc_chan=lc_chan,
                 lc_far=2.0e-3, dist_max=dist_max)
    # higher Re is stiffer: more outer iterations, gentle relaxation
    F.run_elmer(casedir, ss_iters=120, flow_relax=0.4)
    r = F.post(casedir, pitch)
    G_eff = g["nf"] * r["Q_adv_pitch"] / F.DT_WALL
    h_top = G_eff / g["a_top"]
    Re = channel_Re(g, U)
    out = dict(label=tag, mph=mph, m_per_s=U, Re_cage=Re,
               h_top=h_top, G_eff=G_eff, Q_adv_pitch=r["Q_adv_pitch"],
               air_warming_K=r["air_warming_K"], mass_err_pct=r["mass_err_pct"],
               ceiling_frac=r["ceiling_frac"], Umax=r["Umax"],
               finite=r["finite"])
    Path(casedir, "result.json").write_text(json.dumps(out, indent=2))
    print("  cage %-6s  Re=%6.0f  h_top=%7.1f  G_eff=%6.2f  air+%4.1fK  "
          "ceil=%.2f  mass%+.2f%%  finite=%s"
          % (tag, Re, h_top, G_eff, out["air_warming_K"], out["ceiling_frac"],
             out["mass_err_pct"], out["finite"]))
    return out


def main():
    speeds = [float(a) for a in sys.argv[1:]] or [40.0, 50.0]
    rows = [run_cage(s) for s in speeds]
    outf = OUT / "cage_cfd_extra_speeds.json"
    prev = json.loads(outf.read_text()) if outf.exists() else []
    by = {r["label"]: r for r in prev}
    for r in rows:
        by[r["label"]] = r
    allrows = sorted(by.values(), key=lambda r: r["m_per_s"])
    outf.write_text(json.dumps(allrows, indent=2))
    print("wrote", outf)


if __name__ == "__main__":
    main()
