#!/usr/bin/env python3
"""Plot the graphite thickness sweep on the REAL GPU model.

Same GPU stack and same 28 mm aluminium block as every other case this
session (Calculix/gpu_h3500_no_graphite); only the graphite layer thickness
is varied, with the block rigidly lifted by that thickness (mesh surgery,
scripts/graphite_prism_surgery.py). 300 W across 8 dies, block-top convection
h = 3500 W/m2K to 0 C.

Reads runs/graphite_gpu_thickness_sweep/data/thickness_sweep.csv and renders
gpu_thickness_sweep.png:
  - junction Tmax vs graphite thickness for kz = 5 (nominal PGS) and kz = 15
    (realistic through-plane), both MONOTONIC UP -> no optimum,
  - the isotropic k = 1500 limit (no through-plane penalty) -> pure spreading,
    monotonic DOWN but weak,
  - decomposition: weak spreading benefit vs strong through-plane penalty.
"""
import csv
import os
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STUDY = os.path.join(ROOT, "runs", "graphite_gpu_thickness_sweep")
BARE = 37.914


def load():
    d = defaultdict(list)
    with open(os.path.join(STUDY, "data", "thickness_sweep.csv")) as fh:
        for r in csv.DictReader(fh):
            d[int(r["kz"])].append((float(r["t_g_mm"]), float(r["Tj_C"])))
    return {k: sorted(v) for k, v in d.items()}


def main():
    d = load()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 5.4))

    # ---- left: junction Tmax vs thickness ----
    styles = {5: ("#c0392b", "kz = 5 (nominal PGS)"),
              15: ("#e67e22", "kz = 15 (realistic PGS)"),
              1500: ("#2980b9", "k = 1500 isotropic (no z-penalty, spreading-only limit)")}
    for kz in (5, 15, 1500):
        xs = [t for t, _ in d[kz]]
        ys = [T for _, T in d[kz]]
        c, lab = styles[kz]
        a1.plot(xs, ys, "o-", color=c, lw=2, ms=5, label=lab)
    a1.axhline(BARE, ls="--", color="0.35", lw=1.3,
               label=f"bare, no graphite = {BARE:.1f} C")
    a1.annotate("best = bare (t = 0)\nno interior optimum",
                xy=(0.0, BARE), xytext=(0.45, 46.5), fontsize=10, color="#111",
                arrowprops=dict(arrowstyle="->", color="0.4"))
    a1.set_xlabel("Graphite thickness  t_g  (mm)")
    a1.set_ylabel("Junction peak temperature  (C)")
    a1.set_title("Real GPU model: junction T vs graphite thickness\n"
                 "same GPU + same 28 mm Al block, block lifted by t_g")
    a1.grid(alpha=0.3)
    a1.legend(fontsize=8.5, loc="upper left")

    # ---- right: benefit / penalty decomposition (nominal kz = 5) ----
    ts = [t for t, _ in d[5]]
    net = [T - BARE for _, T in d[5]]                     # real kz=5 net effect
    iso = dict(d[1500])
    spread = [iso.get(t, float("nan")) - BARE for t in ts]  # spreading benefit (<=0)
    penalty = [n - s for n, s in zip(net, spread)]          # through-plane penalty (>=0)

    a2.axhline(0, color="0.3", lw=1)
    a2.plot(ts, spread, "s-", color="#2980b9", label="spreading benefit (isotropic limit)")
    a2.plot(ts, penalty, "^-", color="#8e44ad", label="through-plane penalty (kz = 5)")
    a2.plot(ts, net, "o-", color="#c0392b", lw=2, label="NET effect (nominal graphite)")
    a2.fill_between(ts, net, 0, where=[n > 0 for n in net], color="#e74c3c", alpha=0.15)
    a2.set_xlabel("Graphite thickness  t_g  (mm)")
    a2.set_ylabel("Change in junction T vs bare  (C)")
    a2.set_title("Why no optimum: penalty always beats spreading\n"
                 "net > 0 at every thickness -> graphite only hurts")
    a2.grid(alpha=0.3)
    a2.legend(fontsize=9, loc="upper left")

    fig.suptitle("Graphite spreader on the ACTUAL GPU board (block-dominated stack)",
                 fontsize=12, y=1.00)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    out = os.path.join(STUDY, "gpu_thickness_sweep.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    print("wrote", os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()
