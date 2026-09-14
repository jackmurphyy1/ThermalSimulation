#!/usr/bin/env python3
"""Top-film convection-coefficient sweep for ThermalSimExpansion5.

Holds the geometry, materials, 300 W split-die load and the MESH fixed at the
converged plateau level (C6: h_xy = 1.7 mm, target_z = 0.24 mm) and sweeps ONLY
the heat-sink top-surface convection coefficient h_top [W/(m^2 K)] over 10
values:

    #1  below-normal (weak airflow)
    #2  normal (the model's baseline, forced air)
    #3..#7  progressively larger (still physical)
    #8..#10 ABNORMALLY large -> R_conv = 1/(h*A) -> 0, so the heat-sink top
            behaves as an ideal isothermal sink and Tj bottoms out on the
            INTERNAL die->heat-sink conduction floor.

The bottom PCB film (h = 15) is left untouched. Output: CSV/JSON summary and a
Tj-vs-h plot (log x, because the values deliberately span >4 decades).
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

POWER_W = 300.0

# fixed converged mesh (Expansion5 plateau level C6)
MESH_HXY_MM = 1.7
MESH_TZ_MM = 0.24

# heat-sink top footprint (84 x 84 mm) -> for the R_conv reference column
A_HS = 84e-3 * 84e-3

# 10-point ladder for the top-surface convection coefficient  [W/(m^2 K)]
#   below | normal | 3..7 rising | 8,9,10 abnormally large
H_LADDER = [
    ("T01_below", 50.0),
    ("T02_normal", 1200.0),
    ("T03", 2500.0),
    ("T04", 5000.0),
    ("T05", 10000.0),
    ("T06", 25000.0),
    ("T07", 50000.0),
    ("T08_huge", 150000.0),
    ("T09_huge", 400000.0),
    ("T10_huge", 1000000.0),
]

OUT_ROOT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs" / "hconv_sweep"


def case_with_htop(h_top):
    """Build the C6-mesh stiffener case, override the zmax film h_top."""
    case = ST.case_stiffener(POWER_W, MESH_TZ_MM)
    for film in case["films"]:
        if film["at"] == "zmax":
            film["h"] = h_top
    return case


def run_sweep(labels=None):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    S.MAX_CELL = MESH_HXY_MM * MM
    rows = []
    for lbl, h in H_LADDER:
        if labels and lbl not in labels:
            continue
        case = case_with_htop(h)
        case["name"] = "hsweep_%s" % lbl
        print("[%s] h_top=%.0f  solving..." % (lbl, h), flush=True)
        r = ST.run_one(case, OUT_ROOT)
        if r is None:
            print("[%s] SOLVE FAILED" % lbl)
            break
        res = r[0]
        per = res["per_film_W"]
        R_conv = 1.0 / (h * A_HS)
        rows.append(dict(
            label=lbl, h_top=h, n_nodes=res["n_nodes"], n_elem=res["n_elem"],
            Tj_abs_C=res["Tjunction_abs_C"], Tj_rise_K=res["Tjunction_rise_K"],
            Tmax_abs_C=res["Tmax_abs_C"],
            Q_top_W=per["zmax"], Q_bot_W=per["zmin"],
            top_frac=per["zmax"] / res["power_W"],
            R_conv_top_KW=R_conv,
            energy_imbalance_frac=res["energy_imbalance_frac"]))
        print("[%s] h=%-9.0f Tj=%.3f C  Q_top=%.1f W (%.1f%%)  imbalance=%.1e"
              % (lbl, h, res["Tjunction_abs_C"], per["zmax"],
                 100 * per["zmax"] / res["power_W"], res["energy_imbalance_frac"]),
              flush=True)
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "hconv_summary.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "hconv_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["label", "h_top_W_m2K", "Tj_abs_C", "Tj_rise_K", "Tmax_abs_C",
                    "Q_top_W", "Q_bot_W", "top_frac", "R_conv_top_KW",
                    "energy_imbalance_frac"])
        for r in rows:
            w.writerow([r["label"], r["h_top"], r["Tj_abs_C"], r["Tj_rise_K"],
                        r["Tmax_abs_C"], r["Q_top_W"], r["Q_bot_W"],
                        r["top_frac"], r["R_conv_top_KW"],
                        r["energy_imbalance_frac"]])


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = json.loads((OUT_ROOT / "hconv_summary.json").read_text())
    rows = sorted(rows, key=lambda r: r["h_top"])
    h = [r["h_top"] for r in rows]
    Tj = [r["Tj_abs_C"] for r in rows]
    floor = Tj[-1]
    normal = next(r for r in rows if "normal" in r["label"])

    fig, ax = plt.subplots(figsize=(9.2, 5.6))
    ax.semilogx(h, Tj, "o-", color="#c0392b", lw=2, ms=7, zorder=3)
    ax.axhline(floor, ls="--", color="gray", lw=1,
               label="conduction floor ~ %.2f C  (h->inf)" % floor)
    ax.axhline(25.0, ls=":", color="#7f8c8d", lw=1, label="ambient 25 C")
    ax.axvline(normal["h_top"], ls=":", color="#2980b9", lw=1.5,
               label="normal h = %.0f (Tj %.1f C)"
               % (normal["h_top"], normal["Tj_abs_C"]))
    # shade the "abnormally large" region
    huge = [r["h_top"] for r in rows if "huge" in r["label"]]
    if huge:
        ax.axvspan(min(huge), max(h), color="orange", alpha=0.10,
                   label="abnormally large h")

    ax.set_xlabel("top-surface convection coefficient  h_top  [W/(m^2 K)]  (log)")
    ax.set_ylabel("junction temperature  Tj  [degC]")
    ax.set_title("Expansion5: Tj vs heat-sink convection coefficient @ 300 W")
    for r in rows:
        ax.annotate("%.0f" % r["Tj_abs_C"], (r["h_top"], r["Tj_abs_C"]),
                    textcoords="offset points", xytext=(4, 7), fontsize=8)
    ax.grid(True, which="major", alpha=0.35)
    ax.grid(True, which="minor", alpha=0.12)
    ax.legend(fontsize=9, loc="upper right")
    fig.tight_layout()
    out = OUT_ROOT / "hconv_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== h-sweep table (mesh fixed at C6) ===")
    print("%-11s %12s %10s %10s %9s %9s" %
          ("label", "h_top", "Tj_abs_C", "Tj_rise_K", "Q_top_W", "top%"))
    for r in rows:
        print("%-11s %12.0f %10.3f %10.3f %9.1f %8.1f%%" %
              (r["label"], r["h_top"], r["Tj_abs_C"], r["Tj_rise_K"],
               r["Q_top_W"], 100 * r["top_frac"]))
    print("\nfloor (h=%.0f): Tj=%.3f C -> that residual %.1f K rise is the "
          "internal die->sink conduction, NOT convection."
          % (rows[-1]["h_top"], floor, floor - 25.0))


if __name__ == "__main__":
    if "--plot" in sys.argv:
        plot()
    else:
        rows = run_sweep()
        if rows:
            plot(rows)
