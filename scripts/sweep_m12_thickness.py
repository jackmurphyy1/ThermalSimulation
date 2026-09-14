#!/usr/bin/env python3
"""M12 (graphene_spreader, 20 W) graphene-thickness sweep at 4 heatsink bases.

Re-run of the M12 model only, with extra thin graphene points (0.2, 0.3, 0.4 mm)
added to the previous set, at heatsink base thicknesses 3 / 4 / 5 / 6 mm.

Every point is a real CalculiX solve. The through-thickness mesh is refined so
element height stays ~constant across the sweep (~0.05 mm in the anisotropic
spreader, ~0.15 mm in the isotropic heatsink); a fixed nz was shown to move the
apparent optimum by a fraction of a K (a pure discretization artifact).
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM

SPREADER_T_MM = [0.10, 0.20, 0.30, 0.40, 0.50, 0.75, 1.00, 1.50, 2.00, 3.00]
HEATSINK_T_MM = [3.0, 4.0, 5.0, 6.0]

OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m12_sweep"


def find_layer(case, name):
    for L in case["layers"]:
        if L["name"] == name:
            return L
    raise KeyError(name)


def solve_variant(spreader_t_mm, heatsink_t_mm, tag):
    case = copy.deepcopy(ssc.case_m12())
    spr = find_layer(case, "spreader")
    hs = find_layer(case, "heatsink")
    spr["t"] = spreader_t_mm * MM
    hs["t"] = heatsink_t_mm * MM
    spr["nz"] = min(50, max(6, round(spreader_t_mm / 0.05)))   # ~0.05 mm, sensitive layer
    hs["nz"] = min(30, max(4, round(heatsink_t_mm / 0.15)))    # ~0.15 mm, high-k Al
    case["name"] = "m12_%s" % tag

    out = OUT_ROOT / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = ssc.build_mesh(case)
    (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
    log = subprocess.run([ssc.CCX, case["name"]], capture_output=True,
                         text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = out / (case["name"] + ".frd")
    if not frd.exists():
        print("  FAILED sp=%.2f hs=%.2f" % (spreader_t_mm, heatsink_t_mm))
        return None
    temps = ssc.parse_frd_temps(frd)
    src = set()
    for e in mesh["elems_by_layer"]["die"]:
        src.update(e[1:])
    tj = max(temps[n] for n in src)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("  hs=%.1f  sp=%.2f  ->  Tj=%7.3f K   (nel=%6d, imb=%.1e)"
          % (heatsink_t_mm, spreader_t_mm, tj, nel, imb))
    return tj


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    data = {}
    print("=== M12 low-power (20 W): converged sweep ===")
    for hs_t in HEATSINK_T_MM:
        row = []
        for sp_t in SPREADER_T_MM:
            tag = "sp%03d_hs%03d" % (round(sp_t * 100), round(hs_t * 100))
            row.append(solve_variant(sp_t, hs_t, tag))
        data[hs_t] = row

    (OUT_ROOT / "m12_sweep_results.json").write_text(json.dumps(
        dict(spreader_t_mm=SPREADER_T_MM, heatsink_t_mm=HEATSINK_T_MM, m12=data), indent=2))

    colors = {3.0: "#1f77b4", 4.0: "#ff7f0e", 5.0: "#2ca02c", 6.0: "#d62728"}
    fig, ax = plt.subplots(figsize=(9, 6))
    for hs_t in HEATSINK_T_MM:
        ys = data[hs_t]
        oi = min(range(len(ys)), key=lambda i: ys[i])
        ax.plot(SPREADER_T_MM, ys, "o-", color=colors[hs_t], lw=2, ms=5,
                label="heatsink %.0f mm  (opt %.2f mm = %.2f K)" % (hs_t, SPREADER_T_MM[oi], ys[oi]))
        ax.plot(SPREADER_T_MM[oi], ys[oi], "*", color=colors[hs_t], ms=16,
                zorder=5, markeredgecolor="k", markeredgewidth=0.4)
    ax.set_title("M12 low-power (Si die, 20 W)  \u2014  thermal_graphene_spreader.FCStd\n"
                 "chip \u0394T vs graphene thickness, converged mesh, 4 heatsink bases",
                 fontsize=11)
    ax.set_xlabel("Graphene spreader thickness (mm)")
    ax.set_ylabel("Chip temperature rise  \u0394T  (K)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=9)
    fig.tight_layout()
    plots = OUT_ROOT / "plots"
    plots.mkdir(exist_ok=True)
    out_png = plots / "m12_deltaT_vs_thickness_4heatsinks.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print("saved", out_png)


if __name__ == "__main__":
    main()
