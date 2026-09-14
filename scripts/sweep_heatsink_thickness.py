#!/usr/bin/env python3
"""Sweep graphene spreader thickness at several heatsink base thicknesses.

For each model (M12 = graphene_spreader, M13 = hypercard_gpu) we re-run the
graphene-thickness sweep (same 8 thicknesses as before) at three heatsink base
thicknesses: the as-built 3.0 mm, then +0.5 mm (3.5 mm), then +0.5 mm again
(4.0 mm). Every point is a real CalculiX solve via solve_stack_case.

Output: one figure with two subplots (M12, M13); each subplot has 3 curves
(one per heatsink thickness) => 6 lines total. Also dumps the raw numbers to
JSON so the run is reproducible.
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

SPREADER_T_MM = [0.10, 0.25, 0.50, 0.75, 1.00, 1.50, 2.00, 3.00]
HEATSINK_T_MM = [3.0, 4.0, 5.0, 6.0]

OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_hs_sweep"


def find_layer(case, name):
    for L in case["layers"]:
        if L["name"] == name:
            return L
    raise KeyError(name)


def solve_variant(case_fn, spreader_t_mm, heatsink_t_mm, tag):
    """Build a case with modified spreader + heatsink thickness, solve, return Tj rise.

    Through-thickness mesh is refined so element height is roughly constant across
    the sweep (target ~0.05 mm in the anisotropic spreader, ~0.15 mm in the
    isotropic heatsink). Without this, a fixed nz makes thin spreaders finely
    meshed and thick ones coarsely meshed, which under-predicts T and shifts the
    apparent optimum (a pure discretization artifact).
    """
    case = case_fn()
    case = copy.deepcopy(case)
    spr = find_layer(case, "spreader")
    hs = find_layer(case, "heatsink")
    spr["t"] = spreader_t_mm * MM
    hs["t"] = heatsink_t_mm * MM
    spr["nz"] = max(4, round(spreader_t_mm / 0.05))   # ~0.05 mm elements (sensitive layer)
    hs["nz"] = max(4, round(heatsink_t_mm / 0.15))    # ~0.15 mm elements (high-k Al)
    case["name"] = "%s_%s" % (case["name"], tag)

    out = OUT_ROOT / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = ssc.build_mesh(case)
    deck = ssc.write_deck(case, mesh)
    job = out / case["name"]
    job.with_suffix(".inp").write_text(deck)

    log = subprocess.run([ssc.CCX, case["name"]], capture_output=True,
                         text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = job.with_suffix(".frd")
    if not frd.exists():
        print("  FAILED sp=%.2f hs=%.2f -- see %s" % (spreader_t_mm, heatsink_t_mm, out))
        print(log.stdout[-800:])
        return None

    temps = ssc.parse_frd_temps(frd)
    if not temps:
        print("  no temps sp=%.2f hs=%.2f" % (spreader_t_mm, heatsink_t_mm))
        return None
    src_name = next(l["name"] for l in case["layers"] if l.get("power"))
    src_nodes = set()
    for e in mesh["elems_by_layer"][src_name]:
        src_nodes.update(e[1:])
    tj = max(temps[n] for n in src_nodes)

    q_out, _ = ssc.energy_out(case, mesh, temps)
    imbalance = abs(q_out - case["source_W"]) / case["source_W"]
    return dict(Tj=tj, imbalance=imbalance)


def run_model(key, label):
    case_fn = ssc.CASES[key]
    data = {}  # heatsink_t -> list of Tj (aligned with SPREADER_T_MM)
    print("=== %s (%s) ===" % (label, key))
    for hs_t in HEATSINK_T_MM:
        row = []
        for sp_t in SPREADER_T_MM:
            tag = "sp%03d_hs%03d" % (round(sp_t * 100), round(hs_t * 100))
            r = solve_variant(case_fn, sp_t, hs_t, tag)
            tj = r["Tj"] if r else float("nan")
            row.append(tj)
            imb = r["imbalance"] if r else float("nan")
            print("  hs=%.1f mm  sp=%.2f mm  ->  Tj rise = %7.3f K   (imbalance %.1e)"
                  % (hs_t, sp_t, tj, imb))
        data[hs_t] = row
    return data


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    m12 = run_model("m12", "M12 low-power (20 W)")
    m13 = run_model("m13", "M13 GPU (300 W)")

    payload = dict(
        spreader_t_mm=SPREADER_T_MM,
        heatsink_t_mm=HEATSINK_T_MM,
        m12=m12, m13=m13,
    )
    (OUT_ROOT / "hs_sweep_results.json").write_text(json.dumps(payload, indent=2))

    # ---- plot: 2 subplots, 3 lines each (6 lines total) ----
    colors = {3.0: "#1f77b4", 4.0: "#ff7f0e", 5.0: "#2ca02c", 6.0: "#d62728"}
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.5))

    for ax, data, title in (
        (axes[0], m12, "M12  low-power  (Si die, 20 W)\nthermal_graphene_spreader.FCStd"),
        (axes[1], m13, "M13  GPU  (Si die, 300 W)\nthermal_hypercard_gpu.FCStd"),
    ):
        for hs_t in HEATSINK_T_MM:
            ys = data[hs_t]
            opt_i = min(range(len(ys)), key=lambda i: ys[i])
            ax.plot(SPREADER_T_MM, ys, "o-", color=colors[hs_t], lw=2, ms=5,
                    label="heatsink %.1f mm  (opt %.2f mm = %.2f K)"
                          % (hs_t, SPREADER_T_MM[opt_i], ys[opt_i]))
            ax.plot(SPREADER_T_MM[opt_i], ys[opt_i], "*", color=colors[hs_t],
                    ms=15, zorder=5, markeredgecolor="k", markeredgewidth=0.4)
        ax.set_title(title, fontsize=11)
        ax.set_xlabel("Graphene spreader thickness (mm)")
        ax.set_ylabel("Chip temperature rise  \u0394T  (K)")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8, loc="upper center")

    fig.suptitle("Chip \u0394T vs graphene thickness at 4 heatsink base thicknesses "
                 "(3 / 4 / 5 / 6 mm)  \u2014  8 curves",
                 fontsize=12, y=1.01)
    fig.tight_layout()
    plots = OUT_ROOT / "plots"
    plots.mkdir(exist_ok=True)
    out_png = plots / "deltaT_vs_thickness_4heatsinks.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print("saved", out_png)


if __name__ == "__main__":
    main()
