#!/usr/bin/env python3
"""Mesh (node-density) convergence study for the Expansion6 DUAL-CHIP model.

One COUPLED model per refinement level: the split-die HyperCard GPU (300 W,
150 W/chiplet) AND the FPGA (50 W uniform) solved TOGETHER on the shared PCB,
exactly as built in scripts/solve_gpu_fpga_dualchip.py.

Because both chips live on the same structured C3D8 grid, a single refinement
ladder drives both, and every level yields BOTH junction temperatures from the
same node count.  The plot therefore has TWO convergence lines that share the
same x-axis (number of nodes):

    * GPU  Tj (deg C)  -- red
    * FPGA Tj (deg C)  -- blue

so you can read the GPU and FPGA node-density convergence off one figure.

A refinement level = (h_xy in-plane target cell, target_z through-thickness
target); nz per band = ceil(t_band / target_z).  Coarse -> fine.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S            # noqa: E402
from solve_stack_case import MM                    # noqa: E402
import solve_gpu_fpga_dualchip as D                # noqa: E402

# refinement ladder: (label, h_xy_mm, target_z_mm) -- coarse -> fine
# (same ladder as the Expansion5 GPU-only study, for direct comparability)
LADDER = [
    ("C0", 8.0, 2.00),
    ("C1", 6.0, 1.20),
    ("C2", 4.0, 0.80),
    ("C3", 3.0, 0.55),
    ("C4", 2.5, 0.40),
    ("C5", 2.0, 0.30),
    ("C6", 1.7, 0.24),
    ("C7", 1.5, 0.20),
]

OUT_ROOT = HERE.parent / "ThermalSimExpansion6" / "thermal_runs" / "convergence"

SPREADER = True          # False -> no-graphite variant (Expansion7)
COMBINED = False         # True -> single combined-block variant (Expansion8)
TITLE_SUFFIX = ""


def dry_counts():
    print("%-4s %6s %8s | %10s %10s" %
          ("lvl", "h_xy", "tgt_z", "n_nodes", "n_elem"))
    for lbl, h, tz in LADDER:
        S.MAX_CELL = h * MM
        if COMBINED:
            c = D.combined_case(tz)
        else:
            c = D.dual_case(tz, spreader=SPREADER)
        m = D.P.build_mesh(c)
        ne = sum(len(v) for v in m["elems_by_part"].values())
        print("%-4s %6.1f %8.2f | %10d %10d" % (lbl, h, tz, len(m["nodes"]), ne))


def harvest():
    rows = []
    for lbl, h, tz in LADDER:
        rj = OUT_ROOT / ("dual_conv_%s" % lbl) / "result.json"
        if not rj.exists():
            continue
        d = json.loads(rj.read_text())
        rows.append(dict(level=lbl, h_xy_mm=h, target_z_mm=tz,
                         n_nodes=d["mesh"]["n_nodes"], n_elem=d["mesh"]["n_elem"],
                         GPU_Tj_C=d["GPU"]["Tj_abs_C"],
                         FPGA_Tj_C=d["FPGA"]["Tj_abs_C"],
                         imbalance=d["energy"]["imbalance_frac"]))
    return rows


def run_ladder(labels):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for lbl, h, tz in LADDER:
        if labels and lbl not in labels:
            continue
        print("[%s] h_xy=%.2f target_z=%.2f  solving dual-chip..." % (lbl, h, tz),
              flush=True)
        r = D.run(target_z_mm=tz, max_cell_mm=h, write_vtu=False,
                  name="dual_conv_%s" % lbl, out_root=OUT_ROOT, spreader=SPREADER,
                  combined=COMBINED)
        if r is None:
            print("[%s] SOLVE FAILED" % lbl)
            break
        res = r[0]
        print("[%s] n_nodes=%d n_elem=%d  GPU_Tj=%.4f C  FPGA_Tj=%.4f C  imb=%.2e"
              % (lbl, res["mesh"]["n_nodes"], res["mesh"]["n_elem"],
                 res["GPU"]["Tj_abs_C"], res["FPGA"]["Tj_abs_C"],
                 res["energy"]["imbalance_frac"]), flush=True)
    rows = harvest()
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "convergence_summary.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "convergence_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["level", "h_xy_mm", "target_z_mm", "n_nodes", "n_elem",
                    "GPU_Tj_C", "FPGA_Tj_C", "imbalance"])
        for r in rows:
            w.writerow([r["level"], r["h_xy_mm"], r["target_z_mm"], r["n_nodes"],
                        r["n_elem"], r["GPU_Tj_C"], r["FPGA_Tj_C"], r["imbalance"]])


def _plateau(rows, key, tol=0.15):
    Tfine = rows[-1][key]
    for i, r in enumerate(rows):
        if all(abs(rr[key] - Tfine) <= tol for rr in rows[i:]):
            return r
    return rows[-1]


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = harvest()
    rows = sorted(rows, key=lambda r: r["n_nodes"])
    nn = [r["n_nodes"] for r in rows]
    gpu = [r["GPU_Tj_C"] for r in rows]
    fpga = [r["FPGA_Tj_C"] for r in rows]
    gpu_knee = _plateau(rows, "GPU_Tj_C")
    fpga_knee = _plateau(rows, "FPGA_Tj_C")

    fig, ax = plt.subplots(figsize=(9.5, 5.8))
    ax.plot(nn, gpu, "o-", color="#c0392b", lw=2, ms=7, zorder=3,
            label="GPU  Tj  (finest %.3f C)" % gpu[-1])
    ax.plot(nn, fpga, "s-", color="#2471a3", lw=2, ms=7, zorder=3,
            label="FPGA Tj  (finest %.3f C)" % fpga[-1])
    ax.axhline(gpu[-1], ls="--", color="#c0392b", lw=0.9, alpha=0.6)
    ax.axhline(fpga[-1], ls="--", color="#2471a3", lw=0.9, alpha=0.6)
    ax.fill_between([min(nn), max(nn)], gpu[-1] - 0.15, gpu[-1] + 0.15,
                    color="#c0392b", alpha=0.10)
    ax.fill_between([min(nn), max(nn)], fpga[-1] - 0.15, fpga[-1] + 0.15,
                    color="#2471a3", alpha=0.10)
    ax.axvline(gpu_knee["n_nodes"], ls=":", color="#c0392b", lw=1.3,
               label="GPU plateau @ %s (%d nodes)" % (gpu_knee["level"],
                                                      gpu_knee["n_nodes"]))
    ax.axvline(fpga_knee["n_nodes"], ls=":", color="#2471a3", lw=1.3,
               label="FPGA plateau @ %s (%d nodes)" % (fpga_knee["level"],
                                                       fpga_knee["n_nodes"]))
    for r in rows:
        ax.annotate(r["level"], (r["n_nodes"], r["GPU_Tj_C"]),
                    textcoords="offset points", xytext=(5, 6), fontsize=8,
                    color="#c0392b")
        ax.annotate(r["level"], (r["n_nodes"], r["FPGA_Tj_C"]),
                    textcoords="offset points", xytext=(5, -12), fontsize=8,
                    color="#2471a3")
    ax.set_xlabel("number of nodes (coupled GPU+FPGA mesh)")
    ax.set_ylabel("junction temperature  Tj  [deg C]")
    ax.set_title("Mesh convergence - Expansion6 dual-chip (GPU 300 W + FPGA 50 W)"
                 + TITLE_SUFFIX)
    ax.grid(True, which="major", alpha=0.35)
    ax.legend(fontsize=9, loc="center right")
    fig.tight_layout()
    out = OUT_ROOT / "convergence_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== dual-chip convergence table (x = node count) ===")
    print("%-4s %7s %7s %10s %10s | %10s %8s | %10s %8s" %
          ("lvl", "h_xy", "tgt_z", "n_nodes", "n_elem",
           "GPU_Tj_C", "dGPU", "FPGA_Tj_C", "dFPGA"))
    pg = pf = None
    for r in rows:
        dg = "" if pg is None else "%+.3f" % (r["GPU_Tj_C"] - pg)
        df = "" if pf is None else "%+.3f" % (r["FPGA_Tj_C"] - pf)
        print("%-4s %7.2f %7.2f %10d %10d | %10.4f %8s | %10.4f %8s" %
              (r["level"], r["h_xy_mm"], r["target_z_mm"], r["n_nodes"],
               r["n_elem"], r["GPU_Tj_C"], dg, r["FPGA_Tj_C"], df))
        pg, pf = r["GPU_Tj_C"], r["FPGA_Tj_C"]
    print("\nGPU  plateau: %s  n_nodes=%d  Tj=%.3f C  (within %.3f K of finest)"
          % (gpu_knee["level"], gpu_knee["n_nodes"], gpu_knee["GPU_Tj_C"],
             abs(gpu_knee["GPU_Tj_C"] - gpu[-1])))
    print("FPGA plateau: %s  n_nodes=%d  Tj=%.3f C  (within %.3f K of finest)"
          % (fpga_knee["level"], fpga_knee["n_nodes"], fpga_knee["FPGA_Tj_C"],
             abs(fpga_knee["FPGA_Tj_C"] - fpga[-1])))


def plot_separate(rows=None):
    """Same data, but GPU and FPGA on two SEPARATE panels (independent y-axes)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = harvest()
    rows = sorted(rows, key=lambda r: r["n_nodes"])
    nn = [r["n_nodes"] for r in rows]

    specs = [("GPU_Tj_C", "GPU  (300 W, 150 W/chiplet)", "#c0392b", "o"),
             ("FPGA_Tj_C", "FPGA  (50 W uniform)", "#2471a3", "s")]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.4))
    for ax, (key, title, color, mk) in zip(axes, specs):
        T = [r[key] for r in rows]
        Tfine = T[-1]
        knee = _plateau(rows, key)
        ax.plot(nn, T, mk + "-", color=color, lw=2, ms=7, zorder=3)
        ax.axhline(Tfine, ls="--", color="gray", lw=1,
                   label="finest = %.3f C" % Tfine)
        ax.fill_between([min(nn), max(nn)], Tfine - 0.15, Tfine + 0.15,
                        color=color, alpha=0.12, label="+/- 0.15 K band")
        ax.axvline(knee["n_nodes"], ls=":", color=color, lw=1.5,
                   label="plateau @ %s (%d nodes)" % (knee["level"],
                                                      knee["n_nodes"]))
        for r in rows:
            ax.annotate(r["level"], (r["n_nodes"], r[key]),
                        textcoords="offset points", xytext=(5, 6), fontsize=8)
        ax.set_xlabel("number of nodes (coupled GPU+FPGA mesh)")
        ax.set_ylabel("junction temperature  Tj  [deg C]")
        ax.set_title(title)
        ax.grid(True, which="major", alpha=0.35)
        ax.legend(fontsize=9, loc="lower right")
    fig.suptitle("Mesh convergence - Expansion6 dual-chip (GPU 300 W + FPGA 50 W)"
                 + TITLE_SUFFIX, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out = OUT_ROOT / "convergence_plot_split.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)


if __name__ == "__main__":
    if "--nographite" in sys.argv:
        SPREADER = False
        TITLE_SUFFIX = "  [no graphite]"
        OUT_ROOT = HERE.parent / "ThermalSimExpansion7" / "thermal_runs" / "convergence"
    if "--combined" in sys.argv:
        SPREADER = False
        COMBINED = True
        TITLE_SUFFIX = "  [combined single block]"
        OUT_ROOT = HERE.parent / "ThermalSimExpansion8" / "thermal_runs" / "convergence"
    if "--dry" in sys.argv:
        dry_counts()
    elif "--split" in sys.argv:
        plot_separate(harvest())
    elif "--plot" in sys.argv or "--rebuild" in sys.argv:
        rows = harvest()
        _write(rows)
        plot(rows)
    else:
        labels = [a for a in sys.argv[1:] if a.startswith("C")]
        rows = run_ladder(labels)
        if rows:
            plot(rows)
