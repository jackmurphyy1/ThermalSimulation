#!/usr/bin/env python3
"""M12 mesh-convergence audit (in-plane focus).

Concern: the graphene spreader's job is LATERAL spreading (kxy=1500), but the
production sweep fixed the in-plane grid at dx=1 mm and only converged the
through-thickness nz. If the in-plane mesh is too coarse, the apparent optimum
(always 0.5 mm) could be a mesh artifact.

Columns compared at representative (heatsink, spreader) points:
  A  production mesh : dx=1.00 mm  (VALUE READ FROM the production sweep JSON,
                       so this also validates the data already plotted)
  B  in-plane x2     : dx=0.50 mm, spr nz=t/0.05, die nz=2
  C  in-plane x3+    : dx=0.33 mm, spr nz=t/0.025, die nz=4

Heatsink nz is deliberately modest (vertical conduction through high-k Al over a
few mm is a negligible resistance vs spreading+interface+film; refining it does
not move the die temperature). Then a fine spreader-thickness scan at dx=0.5
locates the true optimum to sub-0.05 mm.

Every B/C point is a real CalculiX solve; energy balance is reported.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM
OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m12_meshaudit"
PROD_JSON = ROOT / "runs" / "fcstd_stack_fe" / "_m12_sweep" / "m12_sweep_3to15_results.json"


def find_layer(case, name):
    return next(L for L in case["layers"] if L["name"] == name)


def build_case(sp_t_mm, hs_t_mm, dx_mm, spr_dz, die_nz, tag):
    case = copy.deepcopy(ssc.case_m12())
    case["dx"] = dx_mm * MM
    spr = find_layer(case, "spreader")
    spr["t"] = sp_t_mm * MM
    spr["nz"] = min(80, max(6, round(sp_t_mm / spr_dz)))
    hs = find_layer(case, "heatsink")
    hs["t"] = hs_t_mm * MM
    hs["nz"] = min(20, max(4, round(hs_t_mm / 0.30)))   # modest; see docstring
    find_layer(case, "die")["nz"] = die_nz
    case["name"] = "m12audit_%s" % tag
    return case


def src_nodes(mesh):
    s = set()
    for e in mesh["elems_by_layer"]["die"]:
        s.update(e[1:])
    return s


def solve(case):
    mesh = ssc.build_mesh(case)
    dnodes = src_nodes(mesh)
    out = OUT_ROOT / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
    log = subprocess.run([ssc.CCX, case["name"]], capture_output=True,
                         text=True, cwd=str(out))
    frd = out / (case["name"] + ".frd")
    temps = ssc.parse_frd_temps(frd)
    if not temps or not all(n in temps for n in dnodes):
        (out / "ccx_fail.txt").write_text(log.stdout + "\n---\n" + log.stderr)
        raise RuntimeError("solve failed for %s" % case["name"])
    tj = max(temps[n] for n in dnodes)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    return tj, nel, imb


def prod_value(prod, hs, sp):
    sps = prod["spreader_t_mm"]
    j = sps.index(sp)
    return prod["m12"][str(float(hs))][j]


CONFIGS_BC = [
    ("B dx=0.50", dict(dx_mm=0.50, spr_dz=0.05, die_nz=2)),
    ("C dx=0.33", dict(dx_mm=1.0 / 3, spr_dz=0.025, die_nz=4)),
]


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    prod = json.load(open(PROD_JSON))

    print("=== M12 in-plane convergence at representative points ===")
    print("Tj in K.  A = production (dx=1mm).  B,C refine the in-plane grid.\n")
    for hs in (3.0, 15.0):
        print("heatsink = %.0f mm" % hs)
        print("  sp(mm) | A dx=1.00 (prod) | " +
              " | ".join("%-24s" % c[0] for c in CONFIGS_BC))
        for sp in (0.40, 0.50, 0.75):
            a = prod_value(prod, hs, sp)
            cells = ["%8.3f        " % a]
            for _, kw in CONFIGS_BC:
                tag = "hs%03d_sp%03d_%s" % (round(hs * 10), round(sp * 100),
                                            ("%.2f" % kw["dx_mm"]).replace(".", ""))
                tj, nel, imb = solve(build_case(sp, hs, tag=tag, **kw))
                cells.append("%8.3f (n=%6d,%.0e)" % (tj, nel, imb))
            print("  %5.2f  | " % sp + " | ".join(cells), flush=True)
        print()

    print("=== fine spreader-thickness scan (dx=0.50) to locate true optimum ===")
    fine = [0.20, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.70, 0.80, 1.00]
    for hs in (3.0, 15.0):
        row = {}
        for sp in fine:
            tag = "fine_hs%03d_sp%03d" % (round(hs * 10), round(sp * 100))
            tj, _, _ = solve(build_case(sp, hs, dx_mm=0.50, spr_dz=0.05,
                                        die_nz=2, tag=tag))
            row[sp] = tj
        oi = min(row, key=row.get)
        print("heatsink = %.0f mm  ->  optimum %.2f mm = %.3f K" % (hs, oi, row[oi]))
        print("   " + "  ".join("%.2f:%.3f" % (sp, row[sp]) for sp in fine), flush=True)


if __name__ == "__main__":
    main()
