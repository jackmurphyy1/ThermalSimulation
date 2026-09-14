#!/usr/bin/env python3
"""Mesh (node-density) convergence study for ThermalSimExpansion5.

Model = the split-die HyperCard GPU package on PCB_1 WITH the steel stiffener
ring and the gap-filling bulk TIM (k=9), exactly as built in
scripts/solve_pcb1_stiffener.py and the Expansion5 FCStd. Heat = 300 W total,
split evenly across the two silicon dies (150 W/die, applied as a uniform
volumetric flux over the combined die volume).

A single refinement level drives BOTH knobs:
  * in-plane target cell size   h_xy       (solve_splitdies_powersweep.MAX_CELL)
  * per-material through-thickness target   target_z
        -> every solid band gets nz = ceil(t_band / target_z), so the mesh
           density through each material scales with that material's own
           thickness (thin bands stay resolved, thick bands get more layers).

We start VERY coarse and refine until the junction temperature flattens. The
convergence graph is plotted against the NUMBER OF NODES (node density), per
request, with a plateau band and the recommended level marked.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S          # noqa: E402
from solve_stack_case import MM                 # noqa: E402
import solve_pcb1_stiffener as ST               # noqa: E402
import frd_hex_to_vtu as V                       # noqa: E402

POWER_W = 300.0

# refinement ladder: (label, h_xy_mm, target_z_mm) -- coarse -> fine
LADDER = [
    ("C0", 8.0, 2.00),
    ("C1", 6.0, 1.20),
    ("C2", 4.0, 0.80),
    ("C3", 3.0, 0.55),
    ("C4", 2.5, 0.40),
    ("C5", 2.0, 0.30),
    ("C6", 1.7, 0.24),
    ("C7", 1.5, 0.20),
]

_LADDER_MAP = {lbl: (h, tz) for lbl, h, tz in LADDER}

OUT_ROOT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs" / "convergence"


def nz_map(target_z_mm):
    c = ST.case_stiffener(POWER_W, target_z_mm)
    return {L["name"]: L.get("nz") for L in c["layers"] if L["kind"] == "solid"}


def dry_counts():
    print("%-4s %6s %8s | %10s %10s | %s" %
          ("lvl", "h_xy", "tgt_z", "n_nodes", "n_elem", "nz per band"))
    for lbl, h, tz in LADDER:
        S.MAX_CELL = h * MM
        c = ST.case_stiffener(POWER_W, tz)
        m = ST.build_mesh(c)
        ne = sum(len(v) for v in m["elems_by_part"].values())
        nn = len(m["nodes"])
        print("%-4s %6.1f %8.2f | %10d %10d | %s" %
              (lbl, h, tz, nn, ne, nz_map(tz)))


def harvest():
    rows = []
    for lbl, h, tz in LADDER:
        rj = OUT_ROOT / ("stiff_conv_%s" % lbl) / "result.json"
        if not rj.exists():
            continue
        d = json.loads(rj.read_text())
        rows.append(dict(level=lbl, h_xy_mm=h, target_z_mm=tz, nz=nz_map(tz),
                         n_nodes=d["n_nodes"], n_elem=d["n_elem"],
                         Tj_rise_K=d["Tjunction_rise_K"],
                         Tj_abs_C=d["Tjunction_abs_C"],
                         Tmax_abs_C=d["Tmax_abs_C"],
                         energy_imbalance_frac=d["energy_imbalance_frac"]))
    return rows


def run_ladder(labels):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for lbl, h, tz in LADDER:
        if labels and lbl not in labels:
            continue
        S.MAX_CELL = h * MM
        case = ST.case_stiffener(POWER_W, tz)
        case["name"] = "stiff_conv_%s" % lbl
        print("[%s] h_xy=%.2f target_z=%.2f  solving..." % (lbl, h, tz),
              flush=True)
        r = ST.run_one(case, OUT_ROOT)
        if r is None:
            print("[%s] SOLVE FAILED" % lbl)
            break
        result = r[0]
        print("[%s] n_nodes=%d n_elem=%d Tj_abs=%.4f C imbalance=%.2e"
              % (lbl, result["n_nodes"], result["n_elem"],
                 result["Tjunction_abs_C"], result["energy_imbalance_frac"]),
              flush=True)
    rows = harvest()
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "convergence_summary.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "convergence_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["level", "h_xy_mm", "target_z_mm", "n_nodes", "n_elem",
                    "Tj_rise_K", "Tj_abs_C", "Tmax_abs_C",
                    "energy_imbalance_frac"])
        for r in rows:
            w.writerow([r["level"], r["h_xy_mm"], r["target_z_mm"],
                        r["n_nodes"], r["n_elem"], r["Tj_rise_K"],
                        r["Tj_abs_C"], r["Tmax_abs_C"],
                        r["energy_imbalance_frac"]])


def _plateau(rows, tol=0.15):
    Tfine = rows[-1]["Tj_abs_C"]
    for i, r in enumerate(rows):
        if all(abs(rr["Tj_abs_C"] - Tfine) <= tol for rr in rows[i:]):
            return r
    return rows[-1]


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = harvest()
    rows = sorted(rows, key=lambda r: r["n_nodes"])
    nn = [r["n_nodes"] for r in rows]
    Tj = [r["Tj_abs_C"] for r in rows]
    Tfine = Tj[-1]
    knee = _plateau(rows)

    fig, ax = plt.subplots(figsize=(9, 5.6))
    ax.plot(nn, Tj, "o-", color="#c0392b", lw=2, ms=7, zorder=3)
    ax.axhline(Tfine, ls="--", color="gray", lw=1,
               label="finest = %.3f C" % Tfine)
    ax.fill_between([min(nn), max(nn)], Tfine - 0.15, Tfine + 0.15,
                    color="green", alpha=0.12, label="+/- 0.15 K band")
    ax.axvline(knee["n_nodes"], ls=":", color="#2980b9", lw=1.5,
               label="plateau @ %s (%d nodes)" % (knee["level"], knee["n_nodes"]))
    ax.set_xlabel("number of nodes")
    ax.set_ylabel("junction temperature  Tj  [degC]")
    ax.set_title("Mesh convergence - Expansion5 (stiffener ring + TIM) @ 300 W")
    for r in rows:
        ax.annotate(r["level"], (r["n_nodes"], r["Tj_abs_C"]),
                    textcoords="offset points", xytext=(5, 6), fontsize=8)
    ax.grid(True, which="major", alpha=0.35)
    ax.grid(True, which="minor", alpha=0.12)
    ax.legend(fontsize=9, loc="lower right")
    fig.tight_layout()
    out = OUT_ROOT / "convergence_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== convergence table (x = node count) ===")
    print("%-4s %8s %8s %10s %10s %10s %10s" %
          ("lvl", "h_xy", "tgt_z", "n_nodes", "n_elem", "Tj_abs_C", "dTj_K"))
    prev = None
    for r in rows:
        d = "" if prev is None else "%+.3f" % (r["Tj_abs_C"] - prev)
        print("%-4s %8.2f %8.2f %10d %10d %10.4f %10s" %
              (r["level"], r["h_xy_mm"], r["target_z_mm"], r["n_nodes"],
               r["n_elem"], r["Tj_abs_C"], d))
        prev = r["Tj_abs_C"]
    print("\nRecommended (plateau) mesh: %s  h_xy=%.2f mm  target_z=%.2f mm  "
          "n_nodes=%d  n_elem=%d  Tj=%.3f C  (within %.3f K of finest)"
          % (knee["level"], knee["h_xy_mm"], knee["target_z_mm"],
             knee["n_nodes"], knee["n_elem"], knee["Tj_abs_C"],
             abs(knee["Tj_abs_C"] - Tfine)))
    print("Per-band nz at plateau: %s" % knee["nz"])


if __name__ == "__main__":
    if "--dry" in sys.argv:
        dry_counts()
    elif "--plot" in sys.argv or "--rebuild" in sys.argv:
        rows = harvest()
        _write(rows)
        plot(rows)
    else:
        labels = [a for a in sys.argv[1:] if a.startswith("C")]
        rows = run_ladder(labels)
        if rows:
            plot(rows)
