#!/usr/bin/env python3
"""Plot the graphite-spreader thickness-optimization study.

Reads the CSV sweeps produced by scripts/spreader_opt.py (under
runs/graphite_spreader_study/data/) and renders the trade-study figures:

  1. optimum_thickness.png   baseline U-curve (spreading- vs through-plane-limited)
  2. power_independence.png  Tmax vs t_g for several powers + normalized collapse
  3. heatsink_thickness.png  optimum sharpens/vanishes with heatsink thickness
  4. area.png                optimum shifts with plate size

Run with the project venv (matplotlib):  .venv/bin/python scripts/plot_spreader_study.py
"""
import csv
import os
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STUDY = os.path.join(ROOT, "runs", "graphite_spreader_study")
DATA = os.path.join(STUDY, "data")

# CSV columns: tag,L_mm,Ls_mm,t_hs_mm,t_g_mm,kxy,kz,k_hs,h,Q,Tmax,Tmin,Qin,Qout
COL = dict(tag=0, L=1, Ls=2, t_hs=3, t_g=4, kxy=5, kz=6, k_hs=7, h=8, Q=9,
           Tmax=10, Tmin=11, Qin=12, Qout=13)


def load(name):
    rows = []
    with open(os.path.join(DATA, name)) as fh:
        for r in csv.reader(fh):
            if not r or r[0] == "tag":
                continue
            rows.append(r)
    return rows


def f(r, key):
    return float(r[COL[key]])


def curve(rows, keyfun):
    """Group rows by keyfun -> sorted list of (t_g_mm, Tmax)."""
    g = defaultdict(list)
    for r in rows:
        g[keyfun(r)].append((f(r, "t_g"), f(r, "Tmax")))
    return {k: sorted(v) for k, v in g.items()}


def dedup(pts):
    d = {}
    for tg, t in pts:
        d[round(tg, 4)] = t
    return sorted(d.items())


# ---------------------------------------------------------------- baseline curve
def fig_optimum():
    # baseline = Q=30, L=20, t_hs=0.5, kz=5, h=2000; merge coarse power run + fine refine
    pts = []
    for r in load("sweep_power.csv"):
        if abs(f(r, "Q") - 30) < 1e-6:
            pts.append((f(r, "t_g"), f(r, "Tmax")))
    for r in load("sweep_thickness_fine.csv"):
        pts.append((f(r, "t_g"), f(r, "Tmax")))
    pts = dedup(pts)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    bare = [t for tg, t in pts if tg == 0][0]
    opt_t, opt_v = min(((tg, t) for tg, t in pts if tg > 0), key=lambda z: z[1])

    fig, ax = plt.subplots(figsize=(8, 5.5))
    ax.plot(xs, ys, "o-", color="#c0392b", lw=2, ms=5, label="graphite spreader")
    ax.axhline(bare, ls="--", color="0.4", lw=1.3,
               label=f"bare (no graphite) = {bare:.1f} \u00b0C")
    ax.plot([opt_t], [opt_v], "*", color="#16a085", ms=20, zorder=5,
            label=f"optimum t*={opt_t:.2f} mm  ({opt_v:.1f} \u00b0C)")
    ax.axvline(opt_t, ls=":", color="#16a085", lw=1)

    ymin, ymax = min(ys) - 1, bare + 1.5
    ax.annotate("spreading-limited\n(too thin: heat can't\nspread laterally)",
                xy=(0.05, 82.5), xytext=(0.05, 86.5), ha="center", fontsize=9,
                color="#7f8c8d")
    ax.annotate("through-plane-limited\n(too thick: k_z adds\nvertical resistance)",
                xy=(0.9, 83.0), xytext=(0.9, 86.5), ha="center", fontsize=9,
                color="#7f8c8d")
    ax.set_xlabel("Graphite thickness  t_g  (mm)")
    ax.set_ylabel("Peak chip temperature rise  (\u00b0C over ambient)")
    ax.set_title("Optimal graphite thickness\n"
                 "20\u00d720 mm plate, 4\u00d74 mm chip, 0.5 mm Al heatsink, "
                 "k_xy=1500/k_z=5, h=2000, Q=30 W")
    ax.set_ylim(ymin, ymax)
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    out = os.path.join(STUDY, "optimum_thickness.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out, (opt_t, opt_v, bare)


# ---------------------------------------------------------------- power sweep
def fig_power():
    rows = load("sweep_power.csv")
    byQ = curve(rows, lambda r: f(r, "Q"))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 5))
    colors = {10: "#2980b9", 30: "#c0392b", 100: "#8e44ad"}
    for Q in sorted(byQ):
        d = byQ[Q]
        xs = [tg for tg, t in d]
        ys = [t for tg, t in d]
        a1.plot(xs, ys, "o-", color=colors.get(Q), label=f"Q = {Q:.0f} W")
        a2.plot(xs, [t / Q for t in ys], "o-", color=colors.get(Q),
                label=f"Q = {Q:.0f} W")
    a1.set_title("Absolute peak temperature scales with power")
    a1.set_xlabel("Graphite thickness  t_g  (mm)")
    a1.set_ylabel("Peak chip rise  (\u00b0C)")
    a1.grid(alpha=0.3)
    a1.legend()
    a2.set_title("Normalized: curves collapse \u2192 optimum is power-INDEPENDENT")
    a2.set_xlabel("Graphite thickness  t_g  (mm)")
    a2.set_ylabel("Thermal resistance  T_rise / Q  (\u00b0C/W)")
    a2.grid(alpha=0.3)
    a2.legend()
    fig.suptitle("Power sweep \u2014 linear model: optimal thickness (0.20 mm) "
                 "and %-benefit (11.2%) do not change with power",
                 fontsize=11)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    out = os.path.join(STUDY, "power_independence.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


# ---------------------------------------------------------------- heatsink sweep
def fig_heatsink():
    rows = load("sweep_heatsink.csv")
    byH = curve(rows, lambda r: f(r, "t_hs"))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 5))
    cmap = plt.cm.viridis
    hs = sorted(byH)
    for i, H in enumerate(hs):
        d = byH[H]
        xs = [tg for tg, t in d]
        ys = [t for tg, t in d]
        a1.plot(xs, ys, "o-", color=cmap(i / max(1, len(hs) - 1)),
                label=f"t_hs = {H:.1f} mm")
    a1.set_title("Thick heatsink out-spreads graphite \u2192 optimum vanishes")
    a1.set_xlabel("Graphite thickness  t_g  (mm)")
    a1.set_ylabel("Peak chip rise  (\u00b0C)")
    a1.grid(alpha=0.3)
    a1.legend(title="heatsink")

    # benefit vs heatsink thickness (heatsink + break-even runs)
    ben = []
    for src in ("sweep_heatsink.csv", "sweep_breakeven.csv"):
        b = curve(load(src), lambda r: f(r, "t_hs"))
        for H, d in b.items():
            bare = [t for tg, t in d if tg == 0]
            gs = [t for tg, t in d if tg > 0]
            if bare and gs:
                ben.append((H, bare[0] - min(gs)))
    ben = sorted(set(ben))
    xs = [h for h, _ in ben]
    ys = [b for _, b in ben]
    a2.plot(xs, ys, "s-", color="#c0392b")
    a2.axhline(0, color="0.3", lw=1)
    a2.fill_between(xs, ys, 0, where=[y > 0 for y in ys], color="#2ecc71",
                    alpha=0.25, label="graphite useful")
    a2.fill_between(xs, ys, 0, where=[y <= 0 for y in ys], color="#e74c3c",
                    alpha=0.25, label="graphite harmful")
    a2.axvline(0.65, ls=":", color="k", lw=1)
    a2.annotate("break-even\nt_hs \u2248 0.65 mm", xy=(0.65, 0), xytext=(1.6, 3),
                fontsize=9, arrowprops=dict(arrowstyle="->"))
    a2.set_xscale("log")
    a2.set_title("Best-case graphite benefit vs heatsink thickness")
    a2.set_xlabel("Heatsink thickness  t_hs  (mm, log)")
    a2.set_ylabel("Peak-temp reduction from graphite  (\u00b0C)")
    a2.grid(alpha=0.3, which="both")
    a2.legend()
    fig.suptitle("Heatsink-thickness sweep \u2014 graphite only helps for a THIN "
                 "sink (\u2264 ~0.65 mm)", fontsize=11)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    out = os.path.join(STUDY, "heatsink_thickness.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


# ---------------------------------------------------------------- area sweep
def fig_area():
    rows = load("sweep_area.csv")
    byL = curve(rows, lambda r: f(r, "L"))
    fig, ax = plt.subplots(figsize=(8, 5.5))
    cmap = plt.cm.plasma
    ls = sorted(byL)
    for i, L in enumerate(ls):
        d = byL[L]
        xs = [tg for tg, t in d]
        ys = [t for tg, t in d]
        col = cmap(i / max(1, len(ls) - 1))
        ax.plot(xs, ys, "o-", color=col, label=f"L = {L:.0f} mm")
        gs = [(t, tg) for tg, t in d if tg > 0]
        v, tg = min(gs)
        ax.plot([tg], [v], "*", color=col, ms=16, zorder=5)
    ax.set_title("Plate-size sweep \u2014 optimal thickness shifts thicker\n"
                 "(small plate: t*\u22480.1 mm; large plate: optimum beyond 1.5 mm)")
    ax.set_xlabel("Graphite thickness  t_g  (mm)")
    ax.set_ylabel("Peak chip rise  (\u00b0C)")
    ax.grid(alpha=0.3)
    ax.legend(title="plate size (\u2605 = optimum)")
    fig.tight_layout()
    out = os.path.join(STUDY, "area.png")
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


if __name__ == "__main__":
    o1, (t, v, bare) = fig_optimum()
    o2 = fig_power()
    o3 = fig_heatsink()
    o4 = fig_area()
    print("baseline optimum: t*=%.2f mm  Tmax=%.2f C  (bare %.2f C, benefit %.2f C)"
          % (t, v, bare, bare - v))
    for o in (o1, o2, o3, o4):
        print("wrote", os.path.relpath(o, ROOT))
