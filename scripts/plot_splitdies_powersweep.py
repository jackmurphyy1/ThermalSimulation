"""Plot the split-die (ceramic k=230) GPU power sweep, overlaid on the prior
single-die (ceramic k=0.25) sweep for comparison.

Writes power_sweep_plot.png into ThermSimExpansion3_splitDies/thermal_runs/.
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
SPLIT_CSV = ROOT / "ThermSimExpansion3_splitDies" / "thermal_runs" / "power_sweep_summary.csv"
SINGLE_CSV = ROOT / "ThermSimExpansion_ceramic" / "thermal_runs" / "power_sweep_summary.csv"
OUT_PATH = SPLIT_CSV.parent / "power_sweep_plot.png"


def load(path):
    p, absC, rise = [], [], []
    with open(path) as f:
        for row in csv.DictReader(f):
            p.append(float(row["power_W"]))
            absC.append(float(row["Tjunction_abs_C"]))
            rise.append(float(row["Tjunction_rise_K"]))
    return p, absC, rise


def fit(p, y):
    n = len(p)
    sx, sy = sum(p), sum(y)
    sxx = sum(a * a for a in p)
    sxy = sum(a * b for a, b in zip(p, y))
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    return slope


def main():
    ps, sabs, srise = load(SPLIT_CSV)
    slope_split = fit(ps, srise)

    fig, ax = plt.subplots(figsize=(8.5, 5.8))

    ax.plot(ps, sabs, "o-", color="#c0392b", lw=2, ms=8,
            label="Split dies, ceramic k=230 (\u00b0C)")
    for p, t in zip(ps, sabs):
        ax.annotate(f"{t:.1f}", (p, t), textcoords="offset points",
                    xytext=(0, 9), ha="center", fontsize=9, color="#c0392b")

    if SINGLE_CSV.exists():
        po, oabs, orise = load(SINGLE_CSV)
        ax.plot(po, oabs, "s--", color="#2c3e50", lw=1.6, ms=7, alpha=0.85,
                label="Single die, ceramic k=0.25 (\u00b0C)")
        for p, t in zip(po, oabs):
            ax.annotate(f"{t:.1f}", (p, t), textcoords="offset points",
                        xytext=(0, -15), ha="center", fontsize=9, color="#2c3e50")

    ax.set_xlabel("GPU power dissipation (W)")
    ax.set_ylabel("Junction temperature (\u00b0C)")
    ax.grid(True, ls=":", alpha=0.6)
    ax.set_title(
        "Split-die GPU stack: junction temperature vs power\n"
        f"Two 43.6\u00d710 mm dies (872 mm\u00b2), ceramic k=230 W/mK  \u2248 "
        f"{slope_split:.4f} K/W  (h$_{{top}}$=1200, h$_{{bot}}$=15, T$_{{amb}}$=25 \u00b0C)",
        fontsize=11)
    ax.legend(loc="upper left", fontsize=9)

    fig.tight_layout()
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")
    print(f"split-die fit slope = {slope_split:.5f} K/W")


if __name__ == "__main__":
    main()
