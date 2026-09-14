#!/usr/bin/env python3
"""Approach-speed sweep of the Expansion10 three-source model.

GPU 300 W + FPGA 50 W + 4x transceiver cage 80 W, on the shared PCB, both plate-
fin sinks (main 58-fin vapor-chamber + cage 47-fin) cooled by forced air.

For EACH approach speed the air-side film h_top of BOTH sinks is RE-DERIVED from
a fresh Elmer laminar-CFD unit cell (h_top is strongly velocity dependent and
the analytic fin model is ~2.4x off at these speeds), then the conjugate
CalculiX stack is solved and the upstream air-preheat penalty added.

Two correctness fixes vs the single 400-LFM cage run:
  * build_mesh's fin_h/base_h/fin_t/clr are DEF-TIME default args (only FIN_L is
    a module global), so the earlier inline cage CFD meshed 20 mm fins instead of
    the real 16.05 mm.  Here geometry is passed EXPLICITLY to build_mesh.
  * cage fin count forced to the real Nf=47 in the conductance re-post.

CAVEAT: the CFD is steady LAMINAR Navier-Stokes.  Channel Re crosses ~2300 above
~20 mph, so the 20/30 mph films (hence temperatures) are CONSERVATIVE: a laminar
solve under-predicts the real turbulent h -> over-predicts T.
"""
import glob
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fin_density_sweep as F                              # noqa: E402
import solve_expansion10_cage as C                         # noqa: E402
from solve_stack_case import MM                            # noqa: E402

MPH_MS = 0.44704
OUT = HERE.parent / "ThermalSimExpansion10" / "thermal_runs" / "cage_speed_sweep"

# sink geometries (SI m).  pitch/nf/a_top fix the conductance re-post.
MAIN = dict(W_BASE=0.115, FIN_L=0.210, BASE_H=0.008, FIN_H=0.020, TOP_CLR=0.003,
            FIN_T=0.0004, pitch=0.115 / 58.0, nf=58, a_top=0.210 * 0.115)
CAGE = dict(W_BASE=0.0925, FIN_L=0.080, BASE_H=0.008, FIN_H=0.01605, TOP_CLR=0.003,
            FIN_T=0.0005, pitch=0.002, nf=47, a_top=0.080 * 0.0925)

NU = F.MU / F.RHO           # kinematic viscosity for the Re report
SOLVE_LEVEL = (0.30, 2.0, 1.0)     # L1 grid (~216k elem; L1->L2 shifts GPU <0.02 K)


def _set_globals(g, U):
    F.W_BASE, F.FIN_L, F.BASE_H = g["W_BASE"], g["FIN_L"], g["BASE_H"]
    F.FIN_H, F.TOP_CLR, F.FIN_T = g["FIN_H"], g["TOP_CLR"], g["FIN_T"]
    F.U_INLET = U


def channel_Re(g, U):
    gap = g["pitch"] - g["FIN_T"]
    H = g["FIN_H"]
    Dh = 2.0 * gap * H / (gap + H)
    u_ch = U / (1.0 - g["FIN_T"] / g["pitch"])     # blockage speed-up
    return u_ch * Dh / NU


def cfd(g, U, casedir):
    """Fresh Elmer unit cell with geometry passed EXPLICITLY to build_mesh."""
    _set_globals(g, U)
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(casedir + "/*"):
        if os.path.isfile(f):
            os.remove(f)
    pitch = g["pitch"]
    gap = pitch - g["FIN_T"]
    lc_chan = min(1.5e-4, max(1.8e-5, gap / 8.0))
    dist_max = min(3.0e-3, max(1.0e-3, gap))
    F.build_mesh(pitch, casedir + "/m.msh", fin_t=g["FIN_T"], fin_h=g["FIN_H"],
                 base_h=g["BASE_H"], clr=g["TOP_CLR"], lc_chan=lc_chan,
                 lc_far=2.0e-3, dist_max=dist_max)
    F.run_elmer(casedir, ss_iters=80, flow_relax=0.5)
    r = F.post(casedir, pitch)
    G_eff = g["nf"] * r["Q_adv_pitch"] / F.DT_WALL          # force real Nf
    h_top = G_eff / g["a_top"]
    return dict(h_top=h_top, G_eff=G_eff, Q_adv_pitch=r["Q_adv_pitch"],
                air_warming_K=r["air_warming_K"], mass_err_pct=r["mass_err_pct"],
                ceiling_frac=r["ceiling_frac"], Umax=r["Umax"],
                finite=r["finite"])


def solve(U, h_main, h_cage, G_cage, name):
    C.MAIN_H_TOP, C.CAGE_H_TOP, C.CAGE_G_EFF = h_main, h_cage, G_cage
    C.OUT_ROOT = OUT / "solve"
    tz, mc, bz = SOLVE_LEVEL
    res, mesh, temps, films = C.run(add_cage=True, target_z_mm=tz, max_cell_mm=mc,
                                    base_target_z_mm=bz, name=name)
    return res


def preheat(U, res):
    RHO, CP = 1.164, 1007.0
    mdot = RHO * U * (0.115 * 0.031)          # main-sink frontal capture column
    dT = C.CAGE_POWER_W / (mdot * CP)
    return dict(mdot_kg_s=mdot, dT_mixed_K=dT,
                GPU_corr_C=res["GPU"]["Tj_abs_C"] + dT,
                FPGA_corr_C=res["FPGA"]["Tj_abs_C"] + dT)


def run_speed(mph):
    U = mph * MPH_MS
    tag = ("anchor400LFM" if abs(mph - 2.032 / MPH_MS) < 0.05 else "%dmph" % round(mph))
    print("\n===== %s :  %.2f mph = %.3f m/s (%.0f LFM) ====="
          % (tag, mph, U, U / 0.00508))
    print("  channel Re: main=%.0f  cage=%.0f"
          % (channel_Re(MAIN, U), channel_Re(CAGE, U)))
    m = cfd(MAIN, U, str(OUT / "cfd" / ("main_" + tag)))
    print("  MAIN sink CFD:  h_top=%6.1f W/m2K  G_eff=%6.2f W/K  air+%4.1fK "
          "ceil=%.2f mass%+.2f%%"
          % (m["h_top"], m["G_eff"], m["air_warming_K"], m["ceiling_frac"],
             m["mass_err_pct"]))
    c = cfd(CAGE, U, str(OUT / "cfd" / ("cage_" + tag)))
    print("  CAGE sink CFD:  h_top=%6.1f W/m2K  G_eff=%6.2f W/K  air+%4.1fK "
          "ceil=%.2f mass%+.2f%%"
          % (c["h_top"], c["G_eff"], c["air_warming_K"], c["ceiling_frac"],
             c["mass_err_pct"]))
    res = solve(U, m["h_top"], c["h_top"], c["G_eff"], "cage_" + tag)
    pre = preheat(U, res)
    row = dict(
        label=tag, mph=mph, m_per_s=U, LFM=U / 0.00508,
        Re_channel=dict(main=channel_Re(MAIN, U), cage=channel_Re(CAGE, U)),
        main_cfd=m, cage_cfd=c,
        GPU_Tj_C=res["GPU"]["Tj_abs_C"], FPGA_Tj_C=res["FPGA"]["Tj_abs_C"],
        CAGE_Tj_C=res["CAGE"]["Tj_abs_C"],
        energy_imbalance_frac=res["energy"]["imbalance_frac"],
        per_film_W=res["energy"]["per_film_W"],
        air_preheat=pre,
        GPU_Tj_with_preheat_C=pre["GPU_corr_C"],
        FPGA_Tj_with_preheat_C=pre["FPGA_corr_C"])
    print("  SOLVE: GPU=%.1f  FPGA=%.1f  CAGE=%.1f C  | +preheat %.1f K -> "
          "GPU=%.1f  FPGA=%.1f  | imbal=%.1e"
          % (res["GPU"]["Tj_abs_C"], res["FPGA"]["Tj_abs_C"],
             res["CAGE"]["Tj_abs_C"], pre["dT_mixed_K"], pre["GPU_corr_C"],
             pre["FPGA_corr_C"], res["energy"]["imbalance_frac"]))
    return row


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    args = sys.argv[1:]
    speeds = [float(a) for a in args] if args else [2.032 / MPH_MS, 10.0, 20.0, 30.0]
    rows = [run_speed(s) for s in speeds]
    outf = OUT / "speed_sweep_results.json"
    prev = json.loads(outf.read_text()) if outf.exists() else []
    by = {r["label"]: r for r in prev}
    for r in rows:
        by[r["label"]] = r
    allrows = sorted(by.values(), key=lambda r: r["m_per_s"])
    outf.write_text(json.dumps(allrows, indent=2))
    print("\nwrote", outf)


if __name__ == "__main__":
    main()
