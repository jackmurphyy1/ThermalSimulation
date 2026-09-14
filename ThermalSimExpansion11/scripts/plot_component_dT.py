#!/usr/bin/env python3
"""Per-component temperature RISE for the optimal reversed 1200 LFM case.

Rebuilds the deterministic combined vapor-chamber case + mesh (identical geometry
to the reversed-airflow preheat run), reads the converged 96-fin .frd nodal
temperature-rise field (rise above the 25 C data-center inlet), and follows the
HOTTEST vertical column under each die to report the conduction jump across every
layer of the stack plus the convective fin->air rise.  Renders a stacked
temperature-budget bar (junction -> ambient) for the GPU and the FPGA.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                       # repo root
sys.path.insert(0, str(ROOT / "scripts"))

import airflow_direction_preheat as AD          # noqa: E402
import solve_gpu_fpga_dualchip as D             # noqa: E402
from solve_stack_case import MM                 # noqa: E402

FRD = (ROOT / "ThermalSimExpansion11" / "thermal_runs" / "fin_density_sweep_1200lfm"
       / "airflow_direction_reversed" / "airdir_rev1200_96.frd")
OUT = FRD.parent.parent / "component_temperature_rise_1200lfm_reversed.png"
AMB = 25.0

# primary-path components (bottom face z0 -> top face z1, mm) and colours
GPU_BANDS = [
    ("Silicon die",              2.37, 3.22, "#c1121f"),
    ("Die\u2192spreader TIM (0.53 mm)", 3.22, 3.75, "#f77f00"),
    ("Vapor chamber (Cu k=8000)", 3.75, 11.75, "#8ecae6"),
]
FPGA_BANDS = [
    ("Silicon die",              2.40, 3.18, "#c1121f"),
    ("Die\u2192spreader TIM (0.57 mm)", 3.18, 3.75, "#f77f00"),
    ("Vapor chamber (Cu k=8000)", 3.75, 11.75, "#8ecae6"),
]
TOP_Z = 11.75


def build():
    case, mesh = AD.build_case_mesh()
    temps = D.parse_frd_temps(str(FRD))
    coord = {n[0]: (n[1] / MM, n[2] / MM, n[3] / MM) for n in mesh["nodes"]}
    return mesh, temps, coord


def hot_profile(mesh, temps, coord, want_fpga):
    src = D._src_nodes(mesh, want_fpga)
    xs = [coord[n][0] for n in src]
    ys = [coord[n][1] for n in src]
    win = (min(xs), max(xs), min(ys), max(ys))
    buckets = defaultdict(list)
    for n, (x, y, z) in coord.items():
        if win[0] <= x <= win[1] and win[2] <= y <= win[3]:
            buckets[round(z, 4)].append(temps[n])
    prof = {z: max(v) for z, v in buckets.items()}          # hottest vertical path
    Tj = max(temps[n] for n in src)
    return prof, Tj, win


def Tat(prof, z):
    zk = min(prof, key=lambda zz: abs(zz - z))
    return prof[zk]


def budget(prof, Tj, bands):
    surf = Tat(prof, TOP_Z)                                  # spreader-top rise
    segs = []
    for name, z0, z1, col in bands:
        segs.append((name, Tat(prof, z0) - Tat(prof, z1), col))
    segs.append(("Fins \u2192 air (convection + preheat)", surf, "#2a9d8f"))
    return segs, surf


def main():
    mesh, temps, coord = build()
    fig, ax = plt.subplots(figsize=(9.5, 7.0))
    cols = {"GPU (300 W)": (False, GPU_BANDS), "FPGA (50 W)": (True, FPGA_BANDS)}
    xpos = {"GPU (300 W)": 0, "FPGA (50 W)": 1}

    print("Optimal reversed 1200 LFM case: 96 fins  (air inlet = %.0f C)\n" % AMB)
    for label, (want_fpga, bands) in cols.items():
        prof, Tj, win = hot_profile(mesh, temps, coord, want_fpga)
        segs, surf = budget(prof, Tj, bands)
        print("=== %s ===  Tj = %.1f C  (rise %.1f K)" % (label, Tj + AMB, Tj))
        base = 0.0
        # stack from ambient (bottom) up to junction (top)
        for name, dT, col in reversed(segs):
            ax.bar(xpos[label], dT, bottom=base + AMB, width=0.55, color=col,
                   edgecolor="white", linewidth=0.8,
                   label=name if label.startswith("GPU") else None, zorder=3)
            if dT > 0.6:
                ax.text(xpos[label], base + AMB + dT / 2, "%.1f K" % dT,
                        ha="center", va="center", fontsize=8.5, color="black")
            base += dT
        for name, dT, _ in segs:
            print("   %-34s %6.2f K" % (name, dT))
        print("   %-34s %6.2f C  (surface rise %.2f K)\n" % ("spreader-top surface", surf + AMB, surf))
        ax.text(xpos[label], base + AMB + 0.8, "Tj = %.1f \u00b0C" % (Tj + AMB),
                ha="center", va="bottom", fontsize=11, fontweight="bold")

    ax.axhline(AMB, color="#555", lw=1.2, ls="--", zorder=2)
    ax.text(1.42, AMB, "inlet air 25 \u00b0C", va="center", ha="left",
            fontsize=9, color="#555")
    ax.set_xticks([0, 1])
    ax.set_xticklabels(list(cols.keys()), fontsize=11)
    ax.set_ylabel("Temperature  (\u00b0C)", fontsize=11)
    ax.set_ylim(AMB - 1, 63)
    ax.set_title("Component temperature rise \u2014 optimal heatsink, reversed 1200 LFM "
                 "data-center air\n(96 fins, GPU upstream; 350 W total)", fontsize=11.5)
    ax.legend(loc="upper center", fontsize=8.6, framealpha=0.95, ncol=1,
              title="stack layer (junction \u2192 ambient)")
    ax.grid(axis="y", alpha=0.3, zorder=0)
    fig.tight_layout()
    fig.savefig(OUT, dpi=150)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
