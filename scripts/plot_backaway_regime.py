No #!/usr/bin/env python3
"""Master 'back-away' figure for the graphite optimal-thickness question.

Starting in the regime where graphite clearly helps (thin heatsink -> a real
optimal graphite thickness), continuously thicken the heatsink and watch the
best-case benefit shrink through zero (break-even ~0.65 mm) into harmful.
This is the continuous path from 'graphite helps + has an optimum' to
'graphite never helps' that the real GPU board (28 mm block) sits far beyond.

Reads runs/graphite_spreader_study/data/backaway_heatsink.csv.
"""
import csv
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STUDY = os.path.join(ROOT, "runs", "graphite_spreader_study")


def main():
    ths, ben, optg = [], [], []
    with open(os.path.join(STUDY, "data", "backaway_heatsink.csv")) as fh:
        for r in csv.DictReader(fh):
            ths.append(float(r["t_hs_mm"]))
            ben.append(float(r["benefit_C"]))
            optg.append(float(r["opt_t_g_mm"]))

    fig, ax = plt.subplots(figsize=(9.5, 5.8))
    ax.plot(ths, ben, "o-", color="#c0392b", lw=2, ms=6, zorder=4)
    ax.axhline(0, color="0.3", lw=1)
    ax.fill_between(ths, ben, 0, where=[b > 0 for b in ben], color="#2ecc71",
                    alpha=0.22, label="graphite USEFUL (optimal thickness exists)")
    ax.fill_between(ths, ben, 0, where=[b <= 0 for b in ben], color="#e74c3c",
                    alpha=0.22, label="graphite HARMFUL (best = no graphite)")

    ax.axvline(0.65, ls=":", color="k", lw=1.4)
    ax.annotate("BREAK-EVEN\nt_hs \u2248 0.65 mm", xy=(0.65, 0), xytext=(0.9, 18),
                fontsize=10, ha="left", arrowprops=dict(arrowstyle="->"))

    # annotate the optimal graphite thickness along the helps side
    for x, b, g in zip(ths, ben, optg):
        if b > 1:
            ax.annotate(f"t*={g:.2f}", (x, b), textcoords="offset points",
                        xytext=(0, 9), fontsize=8, color="#555", ha="center")

    ax.annotate("start here: thin sink,\ngraphite dominates spreading\n(clear optimal thickness)",
                xy=(0.25, 51.3), xytext=(0.28, 40), fontsize=9, color="#1e7a1e",
                arrowprops=dict(arrowstyle="->", color="#1e7a1e"))
    ax.annotate("back away \u2192 thicken heatsink \u2192 benefit \u2193 through zero \u2192 harmful",
                xy=(2.0, -12), xytext=(0.55, -9), fontsize=9, color="#a03030")
    ax.annotate("real GPU board: 28 mm Al block\n(~43\u00d7 past break-even) \u2192 graphite hopeless\n"
                "(measured +3.95 \u00b0C penalty at 100 \u00b5m)",
                xy=(8.0, -13.5), xytext=(1.1, -19), fontsize=9, color="#7f1d1d",
                arrowprops=dict(arrowstyle="->", color="#7f1d1d"))

    ax.set_xscale("log")
    ax.set_xlabel("Heatsink thickness  t_hs  (mm, log scale)")
    ax.set_ylabel("Best-case graphite benefit  (\u00b0C reduction in peak T)")
    ax.set_title("The continuous 'back-away': graphite goes from USEFUL (with an\n"
                 "optimal thickness) to HARMFUL as the heatsink out-spreads it\n"
                 "idealized: L=20 mm plate, 4 mm source, K_xy=1500/K_z=5, h=2000, Q=30 W")
    ax.set_xticks([0.25, 0.5, 1, 2, 4, 8])
    ax.set_xticklabels(["0.25", "0.5", "1", "2", "4", "8"])
    ax.grid(alpha=0.3, which="both")
    ax.legend(loc="upper right", fontsize=9)
    fig.tight_layout()
    out = os.path.join(STUDY, "backaway_regime.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    print("wrote", os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()
