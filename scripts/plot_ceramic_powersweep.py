"""Plot the ceramic-substrate GPU power sweep results.

Reads power_sweep_summary.csv and writes power_sweep_plot.png into the same
ThermSimExpansion_ceramic/thermal_runs/ folder.
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RUNS_DIR = Path(__file__).resolve().parent.parent / "ThermSimExpansion_ceramic" / "thermal_runs"
CSV_PATH = RUNS_DIR / "power_sweep_summary.csv"
OUT_PATH = RUNS_DIR / "power_sweep_plot.png"


def load():
    powers, rise, absC = [], [], []
    with open(CSV_PATH) as f:
        for row in csv.DictReader(f):
            powers.append(float(row["power_W"]))
            rise.append(float(row["Tjunction_rise_K"]))
            absC.append(float(row["Tjunction_abs_C"]))
    return powers, rise, absC


def main():
    powers, rise, absC = load()

    # linear fit of rise vs power (through the data)
    n = len(powers)
    sx = sum(powers)
    sy = sum(rise)
    sxx = sum(p * p for p in powers)
    sxy = sum(p * r for p, r in zip(powers, rise))
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    intercept = (sy - slope * sx) / n

    fig, ax1 = plt.subplots(figsize=(8, 5.5))

    ax1.plot(powers, absC, "o-", color="#c0392b", lw=2, ms=8,
             label="Junction temperature (\u00b0C)")
    for p, t in zip(powers, absC):
        ax1.annotate(f"{t:.1f} \u00b0C", (p, t), textcoords="offset points",
                     xytext=(0, 10), ha="center", fontsize=9, color="#c0392b")

    ax1.plot(powers, rise, "s--", color="#2c3e50", lw=1.5, ms=6, alpha=0.8,
             label="Rise above 25 \u00b0C ambient (K)")
    for p, r in zip(powers, rise):
        ax1.annotate(f"{r:.1f} K", (p, r), textcoords="offset points",
                     xytext=(0, -14), ha="center", fontsize=9, color="#2c3e50")

    ax1.set_xlabel("GPU power dissipation (W)")
    ax1.set_ylabel("Temperature (\u00b0C)  /  rise above ambient (K)")
    ax1.grid(True, ls=":", alpha=0.6)

    title = ("Ceramic-substrate GPU stack: junction temperature vs power\n"
             f"Linear response \u2248 {slope:.4f} K/W  "
             "(h$_{top}$=1200, h$_{bot}$=15 W/m\u00b2K, T$_{amb}$=25 \u00b0C)")
    ax1.set_title(title, fontsize=11)

    ax1.legend(loc="upper left", fontsize=9)

    fig.tight_layout()
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")
    print(f"fit: rise = {slope:.5f} * P + {intercept:.5f}  (K, W)")


if __name__ == "__main__":
    main()
