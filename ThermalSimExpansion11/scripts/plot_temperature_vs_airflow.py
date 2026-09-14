#!/usr/bin/env python3
"""How the junction temperatures fall as airflow increases (three-source stack,
fixed 96-fin main sink + 47-fin cage sink, reversed flow).

Panel A: junction temperature vs approach airflow for GPU / FPGA / cage.
Panel B: the marginal cooling won per +200 LFM step (diminishing returns).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = ROOT / "ThermalSimExpansion11" / "thermal_runs" / "airflow_sweep_3source" / "airflow_sweep_3source.json"
OUT = DATA.parent / "temperature_vs_airflow.png"

SIM_BASE_C = 25.0        # inlet air the sweep was solved at
BASE_C = 40.5            # re-baseline the absolute temperatures to this inlet

rows = json.load(open(DATA))
lfm = [r["lfm"] for r in rows]
series = {
    "GPU (300 W)":  ("GPU_C",  "#c1121f", "o"),
    "FPGA (50 W)":  ("FPGA_C", "#f77f00", "s"),
    "Transceiver cage (80 W)": ("CAGE_C", "#6a4c93", "^"),
}


def Tabs(r, key):
    """Absolute junction temp re-referenced to BASE_C (rise is inlet-independent)."""
    return r[key] - SIM_BASE_C + BASE_C

fig, (axA, axB) = plt.subplots(1, 2, figsize=(13.5, 6.0),
                               gridspec_kw=dict(width_ratios=[1.35, 1.0]))

# ---- Panel A: Tj vs airflow -------------------------------------------------
for label, (key, col, mk) in series.items():
    T = [Tabs(r, key) for r in rows]
    drop = T[0] - T[-1]
    axA.plot(lfm, T, mk + "-", color=col, lw=2.2, ms=7,
             label="%s   (200\u21921200 LFM: \u2212%.0f \u00b0C)" % (label, drop))
axA.set_xlabel("Approach airflow  (LFM)", fontsize=11)
axA.set_ylabel("Junction temperature  (\u00b0C)", fontsize=11)
axA.set_title("Junction temperature vs airflow\n"
              "(96-fin main sink + 47-fin cage sink, reversed flow)", fontsize=11)
axA.axhline(BASE_C, color="#888", ls="--", lw=1)
axA.text(lfm[-1], BASE_C, " inlet %.1f \u00b0C" % BASE_C, va="center", ha="left",
         fontsize=8.5, color="#888")
axA.set_xticks(lfm)
axA.grid(alpha=0.3)
axA.legend(fontsize=9.5, loc="upper right", framealpha=0.95)

# ---- Panel B: marginal cooling per +200 LFM ---------------------------------
mids = [(lfm[i] + lfm[i + 1]) / 2 for i in range(len(lfm) - 1)]
width = 55
offs = {"GPU (300 W)": -width, "FPGA (50 W)": 0, "Transceiver cage (80 W)": width}
for label, (key, col, mk) in series.items():
    T = [Tabs(r, key) for r in rows]
    dmarg = [T[i] - T[i + 1] for i in range(len(T) - 1)]   # cooling per step
    axB.bar([m + offs[label] for m in mids], dmarg, width=width, color=col,
            edgecolor="white", linewidth=0.6, label=label)
axB.set_xlabel("Airflow step  (LFM)", fontsize=11)
axB.set_ylabel("Cooling gained per +200 LFM  (\u00b0C)", fontsize=11)
axB.set_title("Marginal benefit of more airflow\n(diminishing returns)", fontsize=11)
axB.set_xticks(mids)
axB.set_xticklabels(["%d\u2192%d" % (lfm[i], lfm[i + 1]) for i in range(len(lfm) - 1)],
                    fontsize=8.5)
axB.grid(axis="y", alpha=0.3)
axB.legend(fontsize=9, loc="upper right", framealpha=0.95)

fig.suptitle("Cooling vs airflow \u2014 GPU + FPGA + transceiver cage, "
             "reversed data-center air (inlet %.1f \u00b0C)" % BASE_C,
             fontsize=12.5, y=1.02)
fig.tight_layout()
fig.savefig(OUT, dpi=150, bbox_inches="tight")
print("wrote", OUT)

# console summary
print("\ninlet air = %.1f C" % BASE_C)
print("%5s %8s %8s %8s" % ("LFM", "GPU_C", "FPGA_C", "CAGE_C"))
for r in rows:
    print("%5d %8.1f %8.1f %8.1f" % (r["lfm"], Tabs(r, "GPU_C"),
                                     Tabs(r, "FPGA_C"), Tabs(r, "CAGE_C")))
