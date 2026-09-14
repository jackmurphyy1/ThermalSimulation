#!/usr/bin/env python3
"""Plots for the vapor-chamber + finned 1000 ft/min optimisation.

Reads the run JSONs and writes PNGs into the run dir:
  * design_sweep.png       base technology + fin-design descent to the optimum
  * mesh_convergence.png   GPU/FPGA Tj rise vs element count
  * temperature_field.png  3D CalculiX temperature field (pyvista, best effort)

Run:  .venv/bin/python scripts/plot_vaporchamber_1000fpm.py
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
RUN = HERE.parent / "ThermalSimExpansion9" / "thermal_runs" / "vc_1000fpm"


def _load(name):
    return json.loads((RUN / name).read_text())


def plot_sweep():
    rows = _load("sweep_summary.json")
    A = [r for r in rows if r["group"] == "A_base_tech"]
    B = [r for r in rows if r["group"] == "B_fin_design"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    # Panel A: base technology (fixed fin design)
    labels = [r["tag"].replace("_", "\n") for r in A]
    gpu = [r["gpu"] for r in A]
    spread = [r["base_spread"] for r in A]
    x = range(len(A))
    b1 = ax1.bar([i - 0.2 for i in x], gpu, width=0.4, label="GPU Tj rise",
                 color="#c0392b")
    b2 = ax1.bar([i + 0.2 for i in x], spread, width=0.4,
                 label="base-top spread", color="#2980b9")
    ax1.set_xticks(list(x))
    ax1.set_xticklabels(labels)
    ax1.set_ylabel("K")
    ax1.set_title("Base technology (fin W110/H40/p1.2, 1000 ft/min)")
    ax1.legend()
    for b in list(b1) + list(b2):
        ax1.annotate("%.0f" % b.get_height(),
                     (b.get_x() + b.get_width() / 2, b.get_height()),
                     ha="center", va="bottom", fontsize=8)

    # Panel B: fin-design descent vs G_eff
    B = sorted(B, key=lambda r: r["G_eff"])
    geff = [r["G_eff"] for r in B]
    gpu_b = [r["gpu"] for r in B]
    fpga_b = [r["fpga"] for r in B]
    ax2.plot(geff, gpu_b, "o-", color="#c0392b", label="GPU Tj rise")
    ax2.plot(geff, fpga_b, "s-", color="#e67e22", label="FPGA Tj rise")
    for r in B:
        ax2.annotate(r["tag"], (r["G_eff"], r["gpu"]), fontsize=7,
                     xytext=(0, 6), textcoords="offset points", ha="center")
    ax2.set_xlabel("air-side conductance  G_eff  [W/K]")
    ax2.set_ylabel("junction rise above 25 C ambient  [K]")
    ax2.set_title("Fin design on vapor-chamber base (1000 ft/min)")
    ax2.grid(True, alpha=0.3)
    ax2.legend()

    fig.suptitle("Optimal heat sink: GPU 300 W + FPGA 50 W, air 1000 ft/min "
                 "(5.08 m/s)", fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out = RUN / "design_sweep.png"
    fig.savefig(out, dpi=130)
    print("wrote", out)


def plot_convergence():
    conv = _load("convergence_summary.json")
    rep = _load("validation_report.json")
    n = [r["n_elem"] for r in conv]
    gpu = [r["gpu"] for r in conv]
    fpga = [r["fpga"] for r in conv]

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot(n, gpu, "o-", color="#c0392b", label="GPU Tj rise")
    ax.plot(n, fpga, "s-", color="#e67e22", label="FPGA Tj rise")
    gf = gpu[-1]
    ax.axhspan(gf * 0.99, gf * 1.01, color="#c0392b", alpha=0.12,
               label="GPU +/-1%")
    ax.set_xlabel("number of C3D8 elements")
    ax.set_ylabel("junction rise above ambient  [K]")
    dg = rep["validation_gate"]["mesh_convergence_GPU_rel_change"]
    ax.set_title("Mesh convergence (optimal design)\n"
                 "GPU Tj change between two finest = %.2f%%" % (dg * 100))
    ax.grid(True, alpha=0.3)
    ax.legend()
    for r in conv:
        ax.annotate("%.2f" % r["gpu"], (r["n_elem"], r["gpu"]), fontsize=8,
                    xytext=(0, 6), textcoords="offset points", ha="center")
    fig.tight_layout()
    out = RUN / "mesh_convergence.png"
    fig.savefig(out, dpi=130)
    print("wrote", out)


def plot_field():
    try:
        import pyvista as pv
        pv.OFF_SCREEN = True
    except Exception as e:
        print("pyvista unavailable, skipping field render:", e)
        return
    vtus = list((RUN / "final_L3").glob("*.vtu"))
    if not vtus:
        print("no VTU found, skipping field render")
        return
    try:
        mesh = pv.read(str(vtus[0]))
        names = mesh.array_names
        if "Temperature_C" in names:
            scal = "Temperature_C"          # already absolute degC
        elif "Trise_K" in names:
            mesh["Temperature_C"] = mesh["Trise_K"] + 25.0
            scal = "Temperature_C"
        else:
            scal = names[0]
        p = pv.Plotter(off_screen=True, window_size=(1200, 800))
        p.add_mesh(mesh, scalars=scal, cmap="turbo",
                   scalar_bar_args=dict(title="T (C)"))
        p.add_text("Vapor-chamber + finned sink, 1000 ft/min\n"
                   "GPU 300 W + FPGA 50 W  ->  GPU Tj 58.6 C", font_size=10)
        p.view_isometric()
        out = RUN / "temperature_field.png"
        p.screenshot(str(out))
        print("wrote", out)
    except Exception as e:
        print("field render failed (non-fatal):", e)


if __name__ == "__main__":
    plot_sweep()
    plot_convergence()
    plot_field()
