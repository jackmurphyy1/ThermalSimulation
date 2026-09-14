#!/usr/bin/env python3
"""Per-component temperature RISE for GPU + FPGA + transceiver cage,
optimal heatsink, REVERSED 1200 LFM data-center air.

Rebuilds the deterministic three-source case+mesh (Expansion10 cage injected into
the Expansion11 96-fin vapor-chamber stack), reads the converged three-source
.frd field, follows the hottest vertical column under each heat source, and
reports the conduction jump across every layer plus the convective fin->air rise.
The cage sits in the main sink's downstream wake (reversed flow), so its local
air is pre-warmed by the 350 W main sink -- added as the cage's bottom segment.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import solve_expansion10_cage as C               # noqa: E402
import solve_pcb1_stiffener as P                 # noqa: E402
import solve_splitdies_powersweep as S           # noqa: E402
from solve_stack_case import MM, parse_frd_temps # noqa: E402

FRD = (ROOT / "ThermalSimExpansion11" / "thermal_runs" / "cage_reversed_1200lfm"
       / "solve" / "cage_rev1200_96" / "cage_rev1200_96.frd")
OUT = FRD.parents[2] / "component_temperature_rise_3source_reversed_1200lfm.png"
AMB = 25.0
CAGE_WAKE_DT = 13.7          # K, main-sink (350 W) exhaust the downstream cage sees

GPU_BANDS = [
    ("Silicon die",                 2.37, 3.22, "#c1121f"),
    ("Die\u2192spreader TIM",       3.22, 3.75, "#f77f00"),
    ("Vapor chamber (Cu)",          3.75, 11.75, "#8ecae6"),
]
FPGA_BANDS = [
    ("Silicon die",                 2.40, 3.18, "#c1121f"),
    ("Die\u2192spreader TIM",       3.18, 3.75, "#f77f00"),
    ("Vapor chamber (Cu)",          3.75, 11.75, "#8ecae6"),
]
CAGE_BANDS = [
    ("Cage block (Al 6063)",        1.50, 15.75, "#9d4edd"),
]
GPU_TOP, CAGE_TOP = 11.75, 15.75


def hot_profile(mesh, temps, coord, want):
    src = C._src_nodes(mesh, want)
    xs = [coord[n][0] for n in src]; ys = [coord[n][1] for n in src]
    win = (min(xs), max(xs), min(ys), max(ys))
    buckets = defaultdict(list)
    for n, (x, y, z) in coord.items():
        if win[0] <= x <= win[1] and win[2] <= y <= win[3]:
            buckets[round(z, 4)].append(temps[n])
    prof = {z: max(v) for z, v in buckets.items()}
    return prof, max(temps[n] for n in src)


def Tat(prof, z):
    return prof[min(prof, key=lambda zz: abs(zz - z))]


def main():
    S.MAX_CELL = 2.0 * MM
    case = C.build_case(add_cage=True, target_z_mm=0.30, base_target_z_mm=1.0,
                        cage_power=80.0, name="cage_rev1200_96")
    mesh = P.build_mesh(case)
    temps = parse_frd_temps(FRD)
    coord = {n[0]: (n[1] / MM, n[2] / MM, n[3] / MM) for n in mesh["nodes"]}

    fig, ax = plt.subplots(figsize=(10.5, 7.2))
    xpos = {"GPU (300 W)": 0, "FPGA (50 W)": 1, "Transceiver cage (80 W)": 2}
    specs = {
        "GPU (300 W)":  ("gpu",  GPU_BANDS, GPU_TOP, 0.0),
        "FPGA (50 W)":  ("fpga", FPGA_BANDS, GPU_TOP, 0.0),
        "Transceiver cage (80 W)": ("cage", CAGE_BANDS, CAGE_TOP, CAGE_WAKE_DT),
    }
    print("Three-source reversed 1200 LFM (96-fin main sink); air inlet %.0f C\n" % AMB)
    for label, (want, bands, ztop, wake) in specs.items():
        prof, Tj = hot_profile(mesh, temps, coord, want)
        surf = Tat(prof, ztop)
        segs = [(nm, Tat(prof, z0) - Tat(prof, z1), col) for nm, z0, z1, col in bands]
        segs.append(("Fins \u2192 air (convection)", surf, "#2a9d8f"))
        if wake:
            segs.append(("Main-sink wake preheat", wake, "#adb5bd"))
        Tj_final = Tj + AMB + wake
        print("=== %s ===  Tj = %.1f C" % (label, Tj_final))
        base = AMB
        for nm, dT, col in reversed(segs):
            ax.bar(xpos[label], dT, bottom=base, width=0.6, color=col,
                   edgecolor="white", linewidth=0.8, zorder=3,
                   label=nm if label.startswith("GPU") or nm in
                   ("Cage block (Al 6063)", "Main-sink wake preheat") else None)
            if dT > 0.9:
                ax.text(xpos[label], base + dT / 2, "%.1f K" % dT, ha="center",
                        va="center", fontsize=8.5, color="black")
            base += dT
        for nm, dT, _ in segs:
            print("   %-30s %6.2f K" % (nm, dT))
        print("   -> Tj = %.1f C\n" % Tj_final)
        ax.text(xpos[label], base + 0.6, "Tj = %.1f \u00b0C" % Tj_final,
                ha="center", va="bottom", fontsize=11.5, fontweight="bold")

    ax.axhline(AMB, color="#555", lw=1.2, ls="--", zorder=2)
    ax.text(2.45, AMB, "inlet air 25 \u00b0C", va="center", ha="left",
            fontsize=9, color="#555")
    ax.set_xticks(list(xpos.values()))
    ax.set_xticklabels(list(xpos.keys()), fontsize=10.5)
    ax.set_ylabel("Temperature  (\u00b0C)", fontsize=11)
    ax.set_ylim(AMB - 1, 63)
    ax.set_title("Component temperature rise \u2014 GPU + FPGA + transceiver cage\n"
                 "optimal heatsink, reversed 1200 LFM data-center air "
                 "(430 W total; GPU/FPGA upstream, cage in wake)", fontsize=11.5)
    ax.legend(loc="upper right", fontsize=8.5, framealpha=0.95,
              title="stack layer (junction \u2192 ambient)")
    ax.grid(axis="y", alpha=0.3, zorder=0)
    fig.tight_layout()
    fig.savefig(OUT, dpi=150)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
