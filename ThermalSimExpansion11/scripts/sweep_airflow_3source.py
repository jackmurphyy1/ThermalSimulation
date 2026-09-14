#!/usr/bin/env python3
"""Airflow sweep of the three-source stack (GPU 300 W + FPGA 50 W + cage 80 W).

FIXED hardware = the Expansion11 optimum: 96-fin vapor-chamber main sink + the
47-fin bare-copper transceiver-cage sink.  For each approach speed BOTH sink
films are re-derived from a fresh Elmer CFD unit cell, the three-source
conjugate CalculiX stack is solved, and the reversed-flow cage wake preheat
(the downstream cage sees the 350 W main-sink exhaust) is added.  Shows how the
junction temperatures fall as airflow increases.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import solve_expansion10_cage as C               # noqa: E402
import sweep_cage_speed as SW                     # noqa: E402
from solve_stack_case import MM                   # noqa: E402

LFM_MS = 0.00508
RHO, CP = 1.164, 1007.0
AMB = 25.0
SPEEDS_LFM = [200, 400, 600, 800, 1000, 1200]

# 96-fin vapor-chamber main sink (Expansion11 optimum)
MAIN96 = dict(W_BASE=0.115, FIN_L=0.210, BASE_H=0.008, FIN_H=0.020, TOP_CLR=0.003,
              FIN_T=0.0004, pitch=0.115 / 96.0, nf=96, a_top=0.210 * 0.115)

OUT = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "airflow_sweep_3source"


def run_one(lfm):
    U = lfm * LFM_MS
    print("\n===== %d LFM = %.3f m/s ====="
          % (lfm, U), flush=True)
    m = SW.cfd(MAIN96, U, str(OUT / "cfd" / ("main_%d" % lfm)))
    c = SW.cfd(SW.CAGE, U, str(OUT / "cfd" / ("cage_%d" % lfm)))
    print("  main h_top=%.1f  cage h_top=%.1f" % (m["h_top"], c["h_top"]), flush=True)
    C.MAIN_H_TOP = m["h_top"]
    C.CAGE_H_TOP, C.CAGE_G_EFF = c["h_top"], c["G_eff"]
    C.OUT_ROOT = OUT / "solve"
    res, *_ = C.run(add_cage=True, target_z_mm=0.30, max_cell_mm=2.0,
                    base_target_z_mm=1.0, name="cage_%d" % lfm)
    mdot = RHO * U * (0.115 * 0.031)
    dT_wake = (C.GPU_POWER_W + C.FPGA_POWER_W) / (mdot * CP)
    gpu, fpga = res["GPU"]["Tj_abs_C"], res["FPGA"]["Tj_abs_C"]
    cage = res["CAGE"]["Tj_abs_C"] + dT_wake
    print("  GPU=%.1f  FPGA=%.1f  CAGE=%.1f (+%.1f wake)  imb=%.1e"
          % (gpu, fpga, cage, dT_wake, res["energy"]["imbalance_frac"]), flush=True)
    return dict(lfm=lfm, m_per_s=U, h_main=m["h_top"], h_cage=c["h_top"],
                GPU_C=gpu, FPGA_C=fpga, CAGE_C=cage,
                CAGE_base_C=res["CAGE"]["Tj_abs_C"], cage_wake_dT=dT_wake,
                GPU_rise_K=gpu - AMB, FPGA_rise_K=fpga - AMB, CAGE_rise_K=cage - AMB,
                imbalance=res["energy"]["imbalance_frac"])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [run_one(l) for l in SPEEDS_LFM]
    (OUT / "airflow_sweep_3source.json").write_text(json.dumps(rows, indent=2))
    print("\nwrote", OUT / "airflow_sweep_3source.json")


if __name__ == "__main__":
    main()
