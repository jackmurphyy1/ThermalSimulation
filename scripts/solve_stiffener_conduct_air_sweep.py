#!/usr/bin/env python3
"""Conduction-to-air final-pathway sweep for ThermalSimExpansion5.

Companion to `solve_stiffener_hconv_sweep.py`. Instead of the heat CONVECTING
off the heat-sink top (a Robin film, q'' = h*(Ts - Tinf)), the final pathway is
replaced by heat CONDUCTING through a stagnant-air slab to a far-field ambient:
an explicit air layer (k_air) is stacked on the heat sink and its OUTER face is
pinned at 25 C (Dirichlet).  Fourier's law then governs the last leg:

        q'' = (k_air / t_air) * (Ts - Tinf)  =  h_eff * (Ts - Tinf)

so the air-gap thickness t_air is the exact analogue of the convection
coefficient h (h_eff = k_air / t_air).  We hold the geometry, materials and the
300 W split-die load fixed at the converged C6 mesh and sweep t_air over 10
values (thin -> thick):

    thin gap  -> low resistance, strong "conduction cooling" (Tj -> internal floor)
    thick gap -> stagnant air insulates, Tj climbs steeply (air is a poor conductor)

The bottom PCB film (h = 15) is untouched.  Output: CSV/JSON + a Tj-vs-gap plot.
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

# stagnant dry-air conductivity at ~300 K  [W/(m K)]
K_AIR = 0.0263

# heat-sink top footprint (84 x 84 mm)
A_HS = 84e-3 * 84e-3

# convection baseline (from the h-sweep) for cross-referencing on the plot
CONV_BASELINE_H = 1200.0
CONV_BASELINE_TJ_C = 109.46

# 10-point air-gap ladder  [mm]  (thin -> thick)
GAP_LADDER = [
    ("G01_thin", 0.02),
    ("G02", 0.05),
    ("G03", 0.10),
    ("G04", 0.20),
    ("G05", 0.50),
    ("G06", 1.00),
    ("G07", 2.00),
    ("G08", 5.00),
    ("G09_thick", 10.00),
    ("G10_thick", 20.00),
]

OUT_ROOT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs" / "conduct_air_sweep"


def case_conduct_air(gap_mm):
    """C6-mesh stiffener case with the top convection film REPLACED by an
    explicit stagnant-air conduction layer (outer face pinned at ambient)."""
    case = ST.case_stiffener(POWER_W, MESH_TZ_MM)
    # drop the top convection film; keep the bottom PCB film
    case["films"] = [f for f in case["films"] if f["at"] != "zmax"]
    # stack a single-element air slab on the heat sink (1 hex is exact for the
    # 1-D linear conduction drop; lateral air conduction is negligible)
    case["layers"].append(dict(
        kind="solid", name="air", t=gap_mm * MM, nz=1,
        parts=[dict(name="air", regions=[ST.HEATSINK], mat=("iso", K_AIR))]))
    case["fixed_top_ambient"] = True
    case["air_k"] = K_AIR
    return case


def run_sweep(labels=None):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    S.MAX_CELL = MESH_HXY_MM * MM
    rows = []
    for lbl, gap in GAP_LADDER:
        if labels and lbl not in labels:
            continue
        h_eff = K_AIR / (gap * MM)
        case = case_conduct_air(gap)
        case["name"] = "condair_%s" % lbl
        print("[%s] gap=%.3f mm  h_eff=%.1f  solving..." % (lbl, gap, h_eff),
              flush=True)
        r = ST.run_one(case, OUT_ROOT)
        if r is None:
            print("[%s] SOLVE FAILED" % lbl)
            break
        res = r[0]
        per = res["per_film_W"]
        Q_top = per.get("ztop_cond", 0.0)
        R_cond = (gap * MM) / (K_AIR * A_HS)
        rows.append(dict(
            label=lbl, gap_mm=gap, h_eff=h_eff, n_nodes=res["n_nodes"],
            n_elem=res["n_elem"], Tj_abs_C=res["Tjunction_abs_C"],
            Tj_rise_K=res["Tjunction_rise_K"], Tmax_abs_C=res["Tmax_abs_C"],
            Q_top_W=Q_top, Q_bot_W=per.get("zmin", 0.0),
            top_frac=Q_top / res["power_W"], R_cond_top_KW=R_cond,
            energy_imbalance_frac=res["energy_imbalance_frac"]))
        print("[%s] gap=%-7.3f mm h_eff=%-8.1f Tj=%.3f C  Q_top=%.1f W (%.1f%%)"
              "  imbalance=%.1e"
              % (lbl, gap, h_eff, res["Tjunction_abs_C"], Q_top,
                 100 * Q_top / res["power_W"], res["energy_imbalance_frac"]),
              flush=True)
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "conduct_air_summary.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "conduct_air_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["label", "gap_mm", "h_eff_W_m2K", "Tj_abs_C", "Tj_rise_K",
                    "Tmax_abs_C", "Q_top_W", "Q_bot_W", "top_frac",
                    "R_cond_top_KW", "energy_imbalance_frac"])
        for r in rows:
            w.writerow([r["label"], r["gap_mm"], r["h_eff"], r["Tj_abs_C"],
                        r["Tj_rise_K"], r["Tmax_abs_C"], r["Q_top_W"],
                        r["Q_bot_W"], r["top_frac"], r["R_cond_top_KW"],
                        r["energy_imbalance_frac"]])


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = json.loads((OUT_ROOT / "conduct_air_summary.json").read_text())
    rows = sorted(rows, key=lambda r: r["gap_mm"])
    gap = [r["gap_mm"] for r in rows]
    Tj = [r["Tj_abs_C"] for r in rows]

    # air-gap thickness that reproduces the convection baseline h = 1200
    gap_equiv_mm = (K_AIR / CONV_BASELINE_H) / MM

    fig, ax = plt.subplots(figsize=(9.6, 5.8))
    ax.semilogx(gap, Tj, "o-", color="#8e44ad", lw=2, ms=7, zorder=3)
    ax.axhline(25.0, ls=":", color="#7f8c8d", lw=1, label="ambient 25 C")
    ax.axhline(CONV_BASELINE_TJ_C, ls="--", color="#c0392b", lw=1.3,
               label="convection baseline  Tj=%.1f C (h=%.0f)"
               % (CONV_BASELINE_TJ_C, CONV_BASELINE_H))
    ax.axvline(gap_equiv_mm, ls=":", color="#c0392b", lw=1.5,
               label="gap = %.3f mm  (h_eff = h_conv = %.0f)"
               % (gap_equiv_mm, CONV_BASELINE_H))
    thick = [r["gap_mm"] for r in rows if "thick" in r["label"]]
    if thick:
        ax.axvspan(min(thick), max(gap), color="#8e44ad", alpha=0.08,
                   label="thick / insulating gap")

    ax.set_xlabel("stagnant-air gap thickness  t_air  [mm]  (log)")
    ax.set_ylabel("junction temperature  Tj  [degC]")
    ax.set_title("Expansion5: conduction-to-air final pathway -- "
                 "Tj vs air-gap thickness @ 300 W")
    for r in rows:
        ax.annotate("%.0f" % r["Tj_abs_C"], (r["gap_mm"], r["Tj_abs_C"]),
                    textcoords="offset points", xytext=(4, 7), fontsize=8)
    # secondary axis: effective h = k_air / t_air
    def g2h(g):
        import numpy as np
        g = np.asarray(g, dtype=float)
        return K_AIR / (np.clip(g, 1e-9, None) * MM)
    secax = ax.secondary_xaxis("top", functions=(g2h, g2h))
    secax.set_xlabel("effective film coefficient  h_eff = k_air / t_air  "
                     "[W/(m^2 K)]")
    ax.grid(True, which="major", alpha=0.35)
    ax.grid(True, which="minor", alpha=0.12)
    ax.legend(fontsize=8.5, loc="upper left")
    fig.tight_layout()
    out = OUT_ROOT / "conduct_air_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== conduction-to-air sweep (mesh fixed at C6, k_air=%.4f) ==="
          % K_AIR)
    print("%-11s %9s %10s %10s %10s %9s %9s" %
          ("label", "gap[mm]", "h_eff", "Tj_abs_C", "Tj_rise_K", "Q_top_W",
           "top%"))
    for r in rows:
        print("%-11s %9.3f %10.1f %10.3f %10.3f %9.1f %8.1f%%" %
              (r["label"], r["gap_mm"], r["h_eff"], r["Tj_abs_C"],
               r["Tj_rise_K"], r["Q_top_W"], 100 * r["top_frac"]))
    print("\nThin gap (%.2f mm, h_eff=%.0f) ~ matches the convection baseline "
          "(Tj~%.1f C)." % (rows[0]["gap_mm"], rows[0]["h_eff"],
                            CONV_BASELINE_TJ_C))
    print("Thick gap (%.1f mm) insulates the top: only %.1f%% of the heat "
          "escapes upward, Tj = %.1f C." %
          (rows[-1]["gap_mm"], 100 * rows[-1]["top_frac"], rows[-1]["Tj_abs_C"]))


if __name__ == "__main__":
    if "--plot" in sys.argv:
        plot()
    else:
        rows = run_sweep()
        if rows:
            plot(rows)
