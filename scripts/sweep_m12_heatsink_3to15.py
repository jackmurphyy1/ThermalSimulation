#!/usr/bin/env python3
"""M12 graphene-thickness sweep at heatsink base thicknesses 3..15 mm (1 mm step).

Same spreader-thickness set and converged through-thickness meshing as
sweep_m12_thickness.py, extended to heatsink bases 3,4,...,15 mm (13 curves).

Resumable: a point whose .frd already exists and contains all die nodes is
reused; only missing/incomplete points are solved. Every point is a real
CalculiX solve.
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
HEATSINK_T_MM = [float(h) for h in range(3, 16)] + [16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0]  # 3..15 step1, then 16..28 step2

OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m12_sweep"


def find_layer(case, name):
    return next(L for L in case["layers"] if L["name"] == name)


def build_case(sp_t_mm, hs_t_mm, tag):
    case = copy.deepcopy(ssc.case_m12())
    find_layer(case, "spreader")["t"] = sp_t_mm * MM
    find_layer(case, "spreader")["nz"] = min(50, max(6, round(sp_t_mm / 0.05)))
    find_layer(case, "heatsink")["t"] = hs_t_mm * MM
    find_layer(case, "heatsink")["nz"] = min(30, max(4, round(hs_t_mm / 0.15)))
    case["name"] = "m12_%s" % tag
    return case


def die_nodes(mesh):
    s = set()
    for e in mesh["elems_by_layer"]["die"]:
        s.update(e[1:])
    return s


def frd_complete(frd, dnodes):
    if not frd.exists():
        return None
    temps = ssc.parse_frd_temps(frd)
    if not temps or not all(n in temps for n in dnodes):
        return None
    return temps


def get_tj(sp_t, hs_t):
    tag = "sp%03d_hs%03d" % (round(sp_t * 100), round(hs_t * 100))
    case = build_case(sp_t, hs_t, tag)
    mesh = ssc.build_mesh(case)
    dnodes = die_nodes(mesh)
    out = OUT_ROOT / case["name"]
    frd = out / (case["name"] + ".frd")

    temps = frd_complete(frd, dnodes)
    if temps is None:
        out.mkdir(parents=True, exist_ok=True)
        (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        log = subprocess.run([ssc.CCX, case["name"]], capture_output=True,
                             text=True, cwd=str(out))
        (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
        temps = frd_complete(frd, dnodes)
        if temps is None:
            raise RuntimeError("solve failed for %s" % tag)
        status = "SOLVED"
    else:
        status = "reused"
    tj = max(temps[n] for n in dnodes)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("  hs=%4.1f  sp=%.2f  ->  Tj=%7.3f K   (%s, nel=%6d, imb=%.1e)"
          % (hs_t, sp_t, tj, status, nel, imb))
    return tj


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    data = {}
    print("=== M12 low-power (20 W): heatsink 3..15 mm ===")
    for hs_t in HEATSINK_T_MM:
        data[hs_t] = [get_tj(sp_t, hs_t) for sp_t in SPREADER_T_MM]

    (OUT_ROOT / "m12_sweep_3to15_results.json").write_text(json.dumps(
        dict(spreader_t_mm=SPREADER_T_MM, heatsink_t_mm=HEATSINK_T_MM, m12=data), indent=2))

    cmap = plt.cm.viridis
    fig, ax = plt.subplots(figsize=(11, 7))
    n = len(HEATSINK_T_MM)
    for idx, hs_t in enumerate(HEATSINK_T_MM):
        ys = data[hs_t]
        oi = min(range(len(ys)), key=lambda i: ys[i])
        c = cmap(idx / (n - 1))
        ax.plot(SPREADER_T_MM, ys, "o-", color=c, lw=1.8, ms=4,
                label="hs %2.0f mm (opt %.2f=%.2f K)" % (hs_t, SPREADER_T_MM[oi], ys[oi]))
        ax.plot(SPREADER_T_MM[oi], ys[oi], "*", color=c, ms=12, zorder=5,
                markeredgecolor="k", markeredgewidth=0.3)
    ax.set_title("M12 low-power (Si die, 20 W)  \u2014  thermal_graphene_spreader.FCStd\n"
                 "chip \u0394T vs graphene thickness (converged mesh), heatsink base 3\u201315 mm",
                 fontsize=11)
    ax.set_xlabel("Graphene spreader thickness (mm)")
    ax.set_ylabel("Chip temperature rise  \u0394T  (K)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=7, ncol=2, loc="upper center")
    fig.tight_layout()
    (OUT_ROOT / "plots").mkdir(exist_ok=True)
    out_png = OUT_ROOT / "plots" / "m12_deltaT_vs_thickness_heatsink_3to15.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print("saved", out_png)

    print("\nsp(mm) | " + "  ".join("hs%02.0f" % h for h in HEATSINK_T_MM))
    for i, sp in enumerate(SPREADER_T_MM):
        print("%5.2f  | " % sp + "  ".join("%5.2f" % data[h][i] for h in HEATSINK_T_MM))
    print("\noptimum spreader thickness per heatsink:")
    for hs_t in HEATSINK_T_MM:
        ys = data[hs_t]
        oi = min(range(len(ys)), key=lambda i: ys[i])
        print("  hs=%4.1f mm -> %.2f mm = %.3f K" % (hs_t, SPREADER_T_MM[oi], ys[oi]))


if __name__ == "__main__":
    main()
