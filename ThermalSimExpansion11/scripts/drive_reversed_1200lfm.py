#!/usr/bin/env python3
"""Stage 3 driver: reversed-airflow ONLY, at 1200 LFM.

Reuses the streamwise air-preheat solver (airflow_direction_preheat) but runs
ONLY the reversed (-X, GPU upstream / FPGA downstream) direction, across every
fin count in the 1200 LFM CFD summary.  Per fin count the local film
coefficient is recovered from the CFD conductance via the NTU relation
(exactly as the accepted 400 LFM deliverable).
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path("/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation")
sys.path.insert(0, str(ROOT / "scripts"))
import airflow_direction_preheat as AD  # noqa: E402

CP = 1007.0
TREE = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "fin_density_sweep_1200lfm"
SUMMARY = TREE / "fin_density_summary.json"

# write all 1200 LFM reversed outputs into their own tree
AD.OUT = TREE / "airflow_direction_reversed"
OUTJSON = AD.OUT / "airflow_direction_reversed_1200lfm.json"

# convergence (direction effect is sub-degree; match accepted deliverable)
AD.MAX_ITER = 9
AD.TOL_K = 0.05


def local_h(G_eff, mdot_cp):
    eps = min(0.999999, G_eff / mdot_cp)
    ntu = -math.log(max(1e-9, 1.0 - eps))
    return ntu * mdot_cp / AD.A_FOOT, eps, ntu


def run():
    rows = sorted(json.load(open(SUMMARY)), key=lambda r: r["n_fins"])
    case, mesh = AD.build_case_mesh()
    geom = AD.face_geometry(mesh)

    out_rows = []
    for r in rows:
        nf = r["n_fins"]
        mdot_cp = r["mdot_pitch"] * nf * CP
        h_loc, eps, ntu = local_h(r["G_eff"], mdot_cp)
        AD.MDOT_CP = mdot_cp
        AD.H_LOCAL = h_loc
        print("\nNf=%d  h_inlet=%.0f  h_local=%.0f  mdotcp=%.2f  eps=%.3f"
              % (nf, r["h_top_equiv"], h_loc, mdot_cp, eps))
        rev = AD.run_direction(case, mesh, geom, False, "rev1200_%d" % nf)
        out_rows.append(dict(
            n_fins=nf, pitch_mm=r["pitch_mm"], gap_mm=r["gap_mm"],
            fin_density_per_cm=r["fin_density_per_cm"], G_eff=r["G_eff"],
            h_top_equiv=r["h_top_equiv"], mdot_cp=mdot_cp, eps=eps,
            air_outlet_rise_K=rev["air_outlet_rise_K"],
            GPU_rev_C=rev["GPU_Tj_C"], FPGA_rev_C=rev["FPGA_Tj_C"],
            GPU_uniform_C=r.get("GPU_Tj_C"), FPGA_uniform_C=r.get("FPGA_Tj_C")))

    AD.OUT.mkdir(parents=True, exist_ok=True)
    OUTJSON.write_text(json.dumps(dict(u_ms=6.096, rows=out_rows), indent=2))
    print("\nwrote", OUTJSON)


if __name__ == "__main__":
    run()
