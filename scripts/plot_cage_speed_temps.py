#!/usr/bin/env python3
"""Junction temps vs air speed (Expansion10 sweep), cage-already-warm case.

GPU/FPGA lines INCLUDE the upstream cage pre-heating the incoming air (the real
in-system condition); the cage sees ambient inlet so it is unchanged.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt      # noqa: E402

ROOT = Path("ThermalSimExpansion10/thermal_runs/cage_speed_sweep")
rows = sorted(json.loads((ROOT / "speed_sweep_results.json").read_text()),
              key=lambda r: r["mph"])

mph = [r["mph"] for r in rows]
lfm = [r["LFM"] for r in rows]
gpu = [r["GPU_Tj_with_preheat_C"] for r in rows]     # cage-already-warm
fpga = [r["FPGA_Tj_with_preheat_C"] for r in rows]
cage = [r["CAGE_Tj_C"] for r in rows]

fig, ax = plt.subplots(figsize=(10.5, 6.6))

ax.plot(mph, gpu, "o-", color="tab:red", lw=2.4, ms=8,
        label="GPU (300 W)")
ax.plot(mph, fpga, "s-", color="tab:orange", lw=2.4, ms=8,
        label="FPGA (50 W)")
ax.plot(mph, cage, "^-", color="tab:blue", lw=2.4, ms=9,
        label="transceiver cage (80 W)")

for x, y in zip(mph, gpu):
    ax.annotate("%.0f C" % y, (x, y), xytext=(0, 8),
                textcoords="offset points", ha="center", fontsize=9,
                color="tab:red", weight="bold")
for x, y in zip(mph, fpga):
    ax.annotate("%.0f C" % y, (x, y), xytext=(0, -15),
                textcoords="offset points", ha="center", fontsize=9,
                color="tab:orange", weight="bold")
for x, y in zip(mph, cage):
    ax.annotate("%.0f C" % y, (x, y), xytext=(0, -15),
                textcoords="offset points", ha="center", fontsize=9,
                color="tab:blue", weight="bold")

ax.axhline(25, color="gray", ls=":", lw=1.2)
ax.text(mph[-1], 26, "ambient inlet 25 C", ha="right", va="bottom",
        fontsize=8.5, color="gray")

ax.axvspan(18, 31, color="red", alpha=0.05, zorder=0)
ax.text(14.5, 95, "faster than ~18 mph: airflow goes turbulent,\n"
        "but our CFD is laminar -> these temps are a bit HIGH\n"
        "(real chips would run a few C cooler)",
        fontsize=8, color="darkred", ha="center", va="top",
        bbox=dict(boxstyle="round", fc="white", ec="darkred", alpha=0.7))

ax.set_xlabel("cooling air speed", fontsize=11)
ax.set_ylabel("junction temperature (deg C)", fontsize=11)
ax.set_title("How hot each chip runs vs. how fast the air moves\n"
             "GPU 300 W + FPGA 50 W + 4-transceiver cage 80 W  "
             "(GPU/FPGA incl. warm cage upstream)", fontsize=11.5)
ax.set_xticks(mph)
ax.set_xticklabels(["%g mph\n%.0f LFM" % (round(m, 1), l) for m, l in zip(mph, lfm)],
                   fontsize=8.5)
ax.set_ylim(22, 100)
ax.grid(alpha=0.25)
ax.legend(fontsize=9.5, loc="upper right", framealpha=0.95)
fig.tight_layout()
out = ROOT / "junction_temps_vs_speed.png"
fig.savefig(out, dpi=140)
print("wrote", out)
