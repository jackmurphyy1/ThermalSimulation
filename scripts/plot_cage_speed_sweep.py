#!/usr/bin/env python3
"""Plot the Expansion10 approach-speed sweep (GPU/FPGA/cage vs air speed)."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt      # noqa: E402

ROOT = Path("ThermalSimExpansion10/thermal_runs/cage_speed_sweep")
rows = json.loads((ROOT / "speed_sweep_results.json").read_text())
rows = sorted(rows, key=lambda r: r["mph"])

mph = [r["mph"] for r in rows]
gpu = [r["GPU_Tj_C"] for r in rows]
fpga = [r["FPGA_Tj_C"] for r in rows]
cage = [r["CAGE_Tj_C"] for r in rows]
gpu_p = [r["GPU_Tj_with_preheat_C"] for r in rows]
fpga_p = [r["FPGA_Tj_with_preheat_C"] for r in rows]

fig, (ax, ax2) = plt.subplots(1, 2, figsize=(14, 5.6))

ax.plot(mph, gpu, "o-", color="tab:red", label="GPU 300 W")
ax.plot(mph, gpu_p, "o--", color="tab:red", alpha=0.55,
        label="GPU + air-preheat")
ax.plot(mph, fpga, "s-", color="tab:orange", label="FPGA 50 W")
ax.plot(mph, fpga_p, "s--", color="tab:orange", alpha=0.55,
        label="FPGA + air-preheat")
ax.plot(mph, cage, "^-", color="tab:blue", label="cage 80 W (transceivers)")
ax.axhline(25, color="gray", ls=":", lw=0.8, label="ambient 25 C")
ax.axvspan(17.5, 31, color="red", alpha=0.06)
ax.text(23.5, ax.get_ylim()[1] * 0.96, "Re>2300\nlaminar CFD\n= conservative",
        fontsize=8, color="darkred", ha="center", va="top")
ax.set_xlabel("approach air speed (mph)")
ax.set_ylabel("junction temperature (deg C)")
ax.set_title("Junction temps vs airflow\nGPU 300 W + FPGA 50 W + cage 80 W")
ax.grid(alpha=0.3)
ax.legend(fontsize=8, loc="upper right")

hmain = [r["main_cfd"]["h_top"] for r in rows]
hcage = [r["cage_cfd"]["h_top"] for r in rows]
pre = [r["air_preheat"]["dT_mixed_K"] for r in rows]
ax2.plot(mph, hmain, "o-", color="tab:green", label="main-sink h_top")
ax2.plot(mph, hcage, "^-", color="tab:purple", label="cage-sink h_top")
ax2.set_xlabel("approach air speed (mph)")
ax2.set_ylabel("CFD film coefficient h_top (W/m2K)")
ax2.set_title("CFD-derived air-side film & air-preheat penalty")
ax2.grid(alpha=0.3)
ax2.legend(fontsize=8, loc="upper left")
axb = ax2.twinx()
axb.plot(mph, pre, "d:", color="tab:gray", label="air-preheat dT")
axb.set_ylabel("upstream air-preheat dT on main sink (K)", color="gray")
axb.tick_params(axis="y", colors="gray")

fig.suptitle("Expansion10 approach-speed sweep @ conduction-coupled FE "
             "(fins = fresh Elmer-CFD top film per speed)", fontsize=11)
fig.tight_layout(rect=(0, 0, 1, 0.94))
out = ROOT / "speed_sweep.png"
fig.savefig(out, dpi=130)
print("wrote", out)
