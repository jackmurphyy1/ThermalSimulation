#!/usr/bin/env python3
"""M13 (hypercard_gpu, 300 W) graphene-thickness sweep at heatsink bases 3..15 mm.

Mirror of sweep_m12_heatsink_3to15.py for the M13 model. Same spreader-thickness
set and converged through-thickness meshing (~0.05 mm in the anisotropic
spreader, ~0.15 mm in the isotropic heatsink). Resumable: complete .frd files
are reused, only missing/incomplete points are solved. Every point is a real
CalculiX solve.

M13 meshes are large (up to ~1.5e5 elements), so this can take a while.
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

OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m13_sweep"
SRC_LAYER = "gpu"   # powered solid in M13


def find_layer(case, name):
    return next(L for L in case["layers"] if L["name"] == name)


def build_case(sp_t_mm, hs_t_mm, tag):
    case = copy.deepcopy(ssc.case_m13())
    find_layer(case, "spreader")["t"] = sp_t_mm * MM
    find_layer(case, "spreader")["nz"] = min(50, max(6, round(sp_t_mm / 0.05)))
    find_layer(case, "heatsink")["t"] = hs_t_mm * MM
    find_layer(case, "heatsink")["nz"] = min(30, max(4, round(hs_t_mm / 0.15)))
    case["name"] = "m13_%s" % tag
    return case


def src_nodes(mesh):
    s = set()
    for e in mesh["elems_by_layer"][SRC_LAYER]:
        s.update(e[1:])
    return s


def frd_complete(frd, snodes):
    if not frd.exists():
        return None
    temps = ssc.parse_frd_temps(frd)
    if not temps or not all(n in temps for n in snodes):
        return None
    return temps


def get_tj(sp_t, hs_t):
    tag = "sp%03d_hs%03d" % (round(sp_t * 100), round(hs_t * 100))
    case = build_case(sp_t, hs_t, tag)
    mesh = ssc.build_mesh(case)
    snodes = src_nodes(mesh)
    out = OUT_ROOT / case["name"]
    frd = out / (case["name"] + ".frd")

    temps = frd_complete(frd, snodes)
    if temps is None:
        out.mkdir(parents=True, exist_ok=True)
        (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        log = subprocess.run([ssc.CCX, case["name"]], capture_output=True,
                             text=True, cwd=str(out))
        (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
        temps = frd_complete(frd, snodes)
        if temps is None:
            raise RuntimeError("solve failed for %s" % tag)
        status = "SOLVED"
    else:
        status = "reused"
    tj = max(temps[n] for n in snodes)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("  hs=%4.1f  sp=%.2f  ->  Tj=%8.3f K   (%s, nel=%6d, imb=%.1e)"
          % (hs_t, sp_t, tj, status, nel, imb), flush=True)
    return tj


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    data = {}
    print("=== M13 GPU (300 W): heatsink 3..15 mm (converged mesh) ===", flush=True)
    for hs_t in HEATSINK_T_MM:
        data[hs_t] = [get_tj(sp_t, hs_t) for sp_t in SPREADER_T_MM]

    (OUT_ROOT / "m13_sweep_3to15_results.json").write_text(json.dumps(
        dict(spreader_t_mm=SPREADER_T_MM, heatsink_t_mm=HEATSINK_T_MM, m13=data), indent=2))

    cmap = plt.cm.plasma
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
    ax.set_title("M13 GPU (Si die, 300 W)  \u2014  thermal_hypercard_gpu.FCStd\n"
                 "chip \u0394T vs graphene thickness (converged mesh), heatsink base 3\u201315 mm",
                 fontsize=11)
    ax.set_xlabel("Graphene spreader thickness (mm)")
    ax.set_ylabel("Chip temperature rise  \u0394T  (K)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=7, ncol=2, loc="upper center")
    fig.tight_layout()
    (OUT_ROOT / "plots").mkdir(exist_ok=True)
    out_png = OUT_ROOT / "plots" / "m13_deltaT_vs_thickness_heatsink_3to15.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print("saved", out_png, flush=True)

    print("\noptimum spreader thickness per heatsink:", flush=True)
    for hs_t in HEATSINK_T_MM:
        ys = data[hs_t]
        oi = min(range(len(ys)), key=lambda i: ys[i])
        print("  hs=%4.1f mm -> %.2f mm = %.3f K" % (hs_t, SPREADER_T_MM[oi], ys[oi]), flush=True)


if __name__ == "__main__":
    main()
