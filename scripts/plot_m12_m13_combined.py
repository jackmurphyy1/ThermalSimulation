#!/usr/bin/env python3
"""Combined M12 + M13 figure: chip dT vs graphene spreader thickness for every
heatsink base thickness 3..15 mm (converged mesh).

One PNG, two side-by-side panels (M12 left, M13 right) so each model keeps its
own y-axis scale. Each curve's optimum thickness is marked with a star.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
M12_JSON = ROOT / "runs/fcstd_stack_fe/_m12_sweep/m12_sweep_3to15_results.json"
M13_JSON = ROOT / "runs/fcstd_stack_fe/_m13_sweep/m13_sweep_3to15_results.json"
M12_ZERO_JSON = ROOT / "runs/fcstd_stack_fe/_m12_nospreader/m12_nospreader_results.json"
M13_ZERO_JSON = ROOT / "runs/fcstd_stack_fe/_m13_nospreader/m13_nospreader_results.json"
OUT_PNG = ROOT / "runs/fcstd_stack_fe/_m12_sweep/plots/m12_m13_combined_heatsink_3to15.png"


def load(path, key):
    d = json.load(open(path))
    sp = d["spreader_t_mm"]
    hs = d["heatsink_t_mm"]
    data = {float(k): v for k, v in d[key].items()}
    return sp, hs, data


def main():
    sp12, hs12, d12 = load(M12_JSON, "m12")
    sp13, hs13, d13 = load(M13_JSON, "m13")
    assert sp12 == sp13 and hs12 == hs13

    z = json.load(open(M12_ZERO_JSON))
    zero12 = {float(k): v for k, v in z["m12_die_on_al"].items()}
    z3 = json.load(open(M13_ZERO_JSON))
    zero13 = {float(k): v for k, v in z3["m13_die_on_al"].items()}

    fig, (axL, axR) = plt.subplots(1, 2, figsize=(15, 7))

    n = len(hs12)

    def draw(ax, sp, data, cmap, marker, title, zero=None):
        for idx, hs in enumerate(hs12):
            xs = list(sp)
            y = list(data[hs])
            c = cmap(0.62 * idx / (n - 1))
            ax.plot(xs, y, marker + "-", color=c, lw=1.6, ms=4,
                    label="hs %2.0f mm (opt %.2f=%.1f K)" % (hs, xs[min(range(len(y)), key=lambda i: y[i])], min(y)))
            oi = min(range(len(y)), key=lambda i: y[i])
            ax.plot(xs[oi], y[oi], "*", color=c, ms=12, zorder=6,
                    markeredgecolor="k", markeredgewidth=0.3)
            if zero is not None:                 # no-graphene point (different stack: 1 bond)
                ax.plot([0.0, xs[0]], [zero[hs], y[0]], ":", color=c, lw=1.0, zorder=2)
                ax.plot(0.0, zero[hs], "D", color=c, ms=4, zorder=6,
                        markeredgecolor="k", markeredgewidth=0.3)
            ax.annotate("%.0f" % hs, xy=(xs[-1], y[-1]),
                        xytext=(2.5, 0), textcoords="offset points",
                        fontsize=4.5, color=c, va="center", ha="left",
                        clip_on=False)
        ax.set_xlabel("Graphene spreader thickness (mm)", fontsize=11)
        ax.set_ylabel("Chip temperature rise  \u0394T  (K)", fontsize=11)
        ax.set_xlim(left=-0.15, right=sp[-1] + 0.22)
        ax.set_title(title, fontsize=11)
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=6.5, ncol=2, loc="upper center")

    draw(axL, sp12, d12, plt.cm.viridis, "o",
         "M12 low-power (Si die, 20 W)  \u2014  thermal_graphene_spreader.FCStd\n"
         "(\u25c6 x=0 = NO graphene: die\u2192TIM R=0.1\u2192Al, one bond \u2014 different stack; dotted = the jump)",
         zero=zero12)
    draw(axR, sp13, d13, plt.cm.plasma, "s",
         "M13 GPU (300 W)  \u2014  thermal_hypercard_gpu.FCStd\n"
         "(\u25c6 x=0 = NO graphene: gpu\u2192TIM R=0.02\u2192Al, one bond \u2014 different stack; dotted = the jump)",
         zero=zero13)

    fig.suptitle(
        "Chip \u0394T vs graphene spreader thickness \u2014 heatsink base 3\u201328 mm "
        "(converged mesh)   \u2605 = each curve's optimum",
        fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=150, bbox_inches="tight")
    print("saved", OUT_PNG)

    # Console summary of optima (both models now include the 0 mm point).
    print("\n heatsink |  M12 opt (mm=K)      |  M13 opt (mm=K)")
    for hs in hs12:
        x12 = [0.0] + sp12
        y12 = [zero12[hs]] + d12[hs]
        i12 = min(range(len(y12)), key=lambda i: y12[i])
        x13 = [0.0] + sp13
        y13 = [zero13[hs]] + d13[hs]
        i13 = min(range(len(y13)), key=lambda i: y13[i])
        print("  %5.1f   |  %.2f = %6.2f K     |  %.2f = %6.2f K"
              % (hs, x12[i12], y12[i12], x13[i13], y13[i13]))


if __name__ == "__main__":
    main()
