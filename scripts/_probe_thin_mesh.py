#!/usr/bin/env python3
"""In-plane mesh convergence at THIN graphene (t <= 0.1 mm).

For M12 and M13, hold the through-thickness meshing at the production rule and
refine only the in-plane dx, at the thinnest swept thickness (0.1 mm) and one
below it (0.05 mm). Reports Tj so we can see how far the fixed dx (1.0/2.0 mm)
is from a converged in-plane answer for thin sheets.
"""
from __future__ import annotations
import copy, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc
MM = ssc.MM


def find(case, name):
    return next(L for L in case["layers"] if L["name"] == name)


def run(case):
    mesh = ssc.build_mesh(case)
    src = next(l["name"] for l in case["layers"] if l.get("power"))
    snodes = set()
    for e in mesh["elems_by_layer"][src]:
        snodes.update(e[1:])
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        subprocess.run([ssc.CCX, case["name"]], capture_output=True, text=True, cwd=str(d))
        temps = ssc.parse_frd_temps(d / (case["name"] + ".frd"))
    tj = max(temps[n] for n in snodes)
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    q, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q - case["source_W"]) / case["source_W"]
    return tj, nel, imb


def probe(builder, label, hs_mm, dxs, thicks):
    print("\n=== %s  (heatsink=%.0f mm) ===" % (label, hs_mm))
    for t in thicks:
        print(" graphene t = %.3f mm" % t)
        base = None
        for dx in dxs:
            case = builder(t, hs_mm, dx)
            tj, nel, imb = run(case)
            d = "" if base is None else "  (%+.3f K vs coarsest)" % (tj - base)
            if base is None:
                base = tj
            print("   dx=%.3f mm -> Tj=%8.4f K   nel=%7d  imb=%.1e%s"
                  % (dx, tj, nel, imb, d))


def m12(t_mm, hs_mm, dx_mm):
    c = copy.deepcopy(ssc.case_m12())
    find(c, "spreader")["t"] = t_mm * MM
    find(c, "spreader")["nz"] = min(50, max(6, round(t_mm / 0.05)))
    find(c, "heatsink")["t"] = hs_mm * MM
    find(c, "heatsink")["nz"] = min(30, max(4, round(hs_mm / 0.15)))
    c["dx"] = dx_mm * MM
    c["name"] = "probe12"
    return c


def m13(t_mm, hs_mm, dx_mm):
    c = copy.deepcopy(ssc.case_m13())
    find(c, "spreader")["t"] = t_mm * MM
    find(c, "spreader")["nz"] = min(50, max(6, round(t_mm / 0.05)))
    find(c, "heatsink")["t"] = hs_mm * MM
    find(c, "heatsink")["nz"] = min(30, max(4, round(hs_mm / 0.15)))
    c["dx"] = dx_mm * MM
    c["name"] = "probe13"
    return c


if __name__ == "__main__":
    # M12 die half-width 5 mm, plate 20 mm: dx must divide 5 and 20 -> 1.0,0.5,0.25
    probe(m12, "M12 (20 W)", 3.0, [1.0, 0.5, 0.25], [0.10, 0.05])
    # M13 die half-width 20 mm, plate 40/42/50: dx 2.0,1.0,0.5 all divide
    probe(m13, "M13 (300 W)", 3.0, [2.0, 1.0, 0.5], [0.10, 0.05])
