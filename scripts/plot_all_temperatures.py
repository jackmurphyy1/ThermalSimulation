#!/usr/bin/env python3
"""Campaign-wide temperature overview: every thermal result to date on one figure.

The runs span four independent variables, so a single scatter would be
meaningless; instead each is plotted against its natural axis in a 2x2 panel:

  A  power scaling      Tj vs total power           (Expansion_ceramic, splitdies)
  B  mesh convergence   Tj vs node count (log x)    (PCB, stiffener, dual GPU/FPGA)
  C  top-film sweep     Tj vs convection h (log-log)(Expansion5 GPU, Expansion6)
  D  headline cases     Tj bar chart at 300 W / dual

Data are loaded straight from the saved result.json / *.csv artifacts so the
figure regenerates from the run archive.
"""
from __future__ import annotations

import csv
import glob
import json
import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
AMB = 25.0


def load(pattern):
    out = {}
    for f in glob.glob(str(ROOT / pattern), recursive=True):
        try:
            out[f] = json.load(open(f))
        except Exception:
            pass
    return out


def single_tj(r):
    for k in ("Tjunction_abs_C", "Tj_abs_C", "Tmax_abs_C"):
        if r.get(k) is not None:
            return r[k]
    return None


def nodes(r):
    return r.get("n_nodes") or (r.get("mesh") or {}).get("n_nodes")


results = load("**/thermal_runs/**/result.json")


def by_dir(substr):
    """(case_or_dirname, result) for every result whose path contains substr."""
    rows = []
    for f, r in results.items():
        if substr in f:
            name = r.get("case") or os.path.basename(os.path.dirname(f))
            rows.append((name, r, f))
    return rows


fig, axes = plt.subplots(2, 2, figsize=(16, 11))
fig.suptitle("HyperCard GPU + FPGA thermal campaign — all junction-temperature results",
             fontsize=15, fontweight="bold")

# --------------------------------------------------------------- Panel A: power
axA = axes[0][0]
POW = [250, 275, 300, 325, 350]
def power_series(substr, tag):
    d = {}
    for name, r, f in by_dir(substr):
        t = single_tj(r)
        p = (r.get("power_W") if not isinstance(r.get("power_W"), dict)
             else r["power_W"].get("total"))
        if t is not None and p is not None:
            d[p] = t
    return d
cer = power_series("ThermSimExpansion_ceramic", "ceramic")
spl = power_series("ThermSimExpansion3_splitDies", "splitdies")
axA.plot(sorted(cer), [cer[p] for p in sorted(cer)], "o-", label="Ceramic substrate")
sx = sorted(p for p in spl if p >= 250)
axA.plot(sx, [spl[p] for p in sx], "s-", label="Split-die (bare)")
if 600 in spl:
    axA.plot([600], [spl[600]], "s", color="C1")
    axA.annotate("600 W\n(2x) %.0f\u00b0C" % spl[600], (600, spl[600]),
                 textcoords="offset points", xytext=(-46, -6), fontsize=8)
if 1 in spl:
    axA.annotate("1 W \u2192 %.1f\u00b0C (\u2248ambient)" % spl[1], (250, 40),
                 fontsize=8, color="gray")
axA.set_title("A · Power scaling (junction Tj vs total power)")
axA.set_xlabel("Total die power (W)")
axA.set_ylabel("Junction T (\u00b0C)")
axA.axhline(AMB, ls=":", color="gray", lw=1)
axA.grid(alpha=0.3); axA.legend()

# --------------------------------------------------- Panel B: mesh convergence
axB = axes[0][1]
def conv_series(substr, key=None):
    pts = []
    for name, r, f in by_dir(substr):
        n = nodes(r)
        if n is None:
            continue
        if key == "gpu":
            t = (r.get("GPU") or {}).get("Tj_abs_C")
        elif key == "fpga":
            t = (r.get("FPGA") or {}).get("Tj_abs_C")
        else:
            t = single_tj(r)
        if t is not None:
            pts.append((n, t))
    return sorted(pts)
for substr, lbl, mk in [
    ("ThermalSimExpansion4_PCB/thermal_runs/convergence", "PCB (GPU only)", "o-"),
    ("ThermalSimExpansion5/thermal_runs/convergence", "Stiffener (GPU only)", "s-"),
]:
    p = conv_series(substr)
    if p:
        axB.semilogx([a for a, _ in p], [b for _, b in p], mk, label=lbl, ms=4)
gp = conv_series("ThermalSimExpansion6/thermal_runs/convergence", "gpu")
fp = conv_series("ThermalSimExpansion6/thermal_runs/convergence", "fpga")
axB.semilogx([a for a, _ in gp], [b for _, b in gp], "^-", label="Dual GPU (+BGA)", ms=4)
axB.semilogx([a for a, _ in fp], [b for _, b in fp], "v-", label="Dual FPGA (+BGA)", ms=4)
axB.set_title("B · Mesh convergence (Tj vs node count)")
axB.set_xlabel("Mesh nodes"); axB.set_ylabel("Junction T (\u00b0C)")
axB.grid(alpha=0.3, which="both"); axB.legend(fontsize=8)

# ----------------------------------------------- Panel C: convection top-film
axC = axes[1][0]
# Expansion5 GPU-only sweep (from CSV)
h5, t5 = [], []
csv5 = ROOT / "ThermalSimExpansion5/thermal_runs/hconv_sweep/hconv_summary.csv"
if csv5.exists():
    for row in csv.DictReader(open(csv5)):
        h5.append(float(row["h_top_W_m2K"])); t5.append(float(row["Tj_abs_C"]))
# Expansion6 dual sweep (from CSV)
h6, g6, f6 = [], [], []
csv6 = ROOT / "ThermalSimExpansion6/thermal_runs/convection_sweep/convection_sweep.csv"
if csv6.exists():
    for row in csv.DictReader(open(csv6)):
        h6.append(float(row["h_Wm2K"])); g6.append(float(row["GPU_Tj_C"]))
        f6.append(float(row["FPGA_Tj_C"]))
axC.loglog(h5, t5, "s-", label="Expansion5 GPU (single-chip)", ms=4)
axC.loglog(h6, g6, "^-", label="Expansion6 dual GPU", ms=4)
axC.loglog(h6, f6, "v-", label="Expansion6 dual FPGA", ms=4)
axC.axvline(1200, ls=":", color="gray", lw=1)
axC.annotate("baseline\nh=1200", (1200, 40), fontsize=8, color="gray")
axC.set_title("C · Top-film convection sweep (Tj vs h)")
axC.set_xlabel("Top-film coefficient h (W/m\u00b2K)")
axC.set_ylabel("Junction T (\u00b0C)")
axC.grid(alpha=0.3, which="both"); axC.legend(fontsize=8)

# -------------------------------------------------- Panel D: headline bar chart
axD = axes[1][1]
def find(substr, name=None, key=None):
    for cn, r, f in by_dir(substr):
        if name and name not in cn:
            continue
        if key == "gpu":
            return (r.get("GPU") or {}).get("Tj_abs_C")
        if key == "fpga":
            return (r.get("FPGA") or {}).get("Tj_abs_C")
        return single_tj(r)
    return None
bars = [
    ("Ceramic\n300 W", find("ThermSimExpansion_ceramic", "300W"), "C0"),
    ("Split-die\n300 W", find("ThermSimExpansion3_splitDies/thermal_runs/hypercard_gpu_splitdies_300W", "300W"), "C1"),
    ("PCB\n300 W (L8)", find("ThermalSimExpansion4_PCB/thermal_runs/convergence/pcb1_conv_L8"), "C2"),
    ("Stiffener\n300 W (C6)", find("ThermalSimExpansion5/thermal_runs/convergence/stiff_conv_C6"), "C3"),
    ("Dual GPU\n+BGA (C6)", find("gpu300_fpga50_dualchip_bga_C6", key="gpu"), "C4"),
    ("Dual FPGA\n+BGA (C6)", find("gpu300_fpga50_dualchip_bga_C6", key="fpga"), "C5"),
]
labels = [b[0] for b in bars]; vals = [b[1] for b in bars]; cols = [b[2] for b in bars]
xb = range(len(bars))
axD.bar(xb, vals, color=cols)
for x, v in zip(xb, vals):
    axD.text(x, v + 1.5, "%.1f" % v, ha="center", fontsize=9, fontweight="bold")
axD.axhline(AMB, ls=":", color="gray", lw=1)
axD.annotate("ambient 25\u00b0C", (0, AMB + 1), fontsize=8, color="gray")
axD.set_xticks(list(xb)); axD.set_xticklabels(labels, fontsize=8)
axD.set_title("D · Headline junction temperatures (300 W GPU / dual)")
axD.set_ylabel("Junction T (\u00b0C)")
axD.set_ylim(0, max(v for v in vals if v) * 1.15)
axD.grid(alpha=0.3, axis="y")

fig.tight_layout(rect=[0, 0, 1, 0.97])
outdir = ROOT / "ThermalSimExpansion6" / "thermal_runs" / "summary"
outdir.mkdir(parents=True, exist_ok=True)
out = outdir / "all_temperature_results.png"
fig.savefig(out, dpi=130)
print("wrote", out)
