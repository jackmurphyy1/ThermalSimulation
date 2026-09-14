#!/usr/bin/env python3
"""Top-surface convection (film-h) sweep for the Expansion6 DUAL-CHIP model.

Fixed at the C6 mesh (h_xy = 1.7 mm, target_z = 0.24 mm ~ 236 k nodes, the GPU
convergence plateau).  Only the TOP forced-air film coefficient on the heat-sink
lids is swept -- from below the baseline 1200 W/m^2K up to a very large value
(near-isothermal-lid limit).  The bottom PCB film (h = 15) and everything else
are held fixed.

Each level is a full coupled GPU(300 W)+FPGA(50 W) solve; we record GPU Tj and
FPGA Tj and plot both vs h (log x) plus the diminishing-returns curve.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_gpu_fpga_dualchip as D                # noqa: E402

# C6 mesh level (GPU convergence plateau)
H_XY_MM = 1.7
TARGET_Z_MM = 0.24

# convection ladder [W/m^2K]: start below baseline (1200), ramp to very large
H_LADDER = [300.0, 600.0, 1200.0, 2500.0, 5000.0, 10000.0,
            25000.0, 50000.0, 100000.0, 1000000.0]

OUT_ROOT = HERE.parent / "ThermalSimExpansion6" / "thermal_runs" / "convection_sweep"

SPREADER = True          # False -> no-graphite variant (Expansion7)
TITLE_SUFFIX = ""


def _tag(h):
    return "h%d" % int(round(h))


def harvest():
    rows = []
    for h in H_LADDER:
        rj = OUT_ROOT / ("conv_%s" % _tag(h)) / "result.json"
        if not rj.exists():
            continue
        d = json.loads(rj.read_text())
        rows.append(dict(h=h, GPU_Tj_C=d["GPU"]["Tj_abs_C"],
                         FPGA_Tj_C=d["FPGA"]["Tj_abs_C"],
                         GPU_rise=d["GPU"]["Tj_rise_K"],
                         FPGA_rise=d["FPGA"]["Tj_rise_K"],
                         Q_top=d["energy"]["Q_top_W"],
                         Q_bot=d["energy"]["Q_bottom_W"],
                         imbalance=d["energy"]["imbalance_frac"],
                         n_nodes=d["mesh"]["n_nodes"]))
    return rows


def run_ladder():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for h in H_LADDER:
        print("[%s] top-film h=%.0f  solving dual-chip (C6 mesh)..." % (_tag(h), h),
              flush=True)
        r = D.run(target_z_mm=TARGET_Z_MM, max_cell_mm=H_XY_MM, write_vtu=False,
                  name="conv_%s" % _tag(h), out_root=OUT_ROOT, top_h=h,
                  spreader=SPREADER)
        if r is None:
            print("[%s] SOLVE FAILED" % _tag(h))
            break
        res = r[0]
        print("[%s] h=%.0f  GPU_Tj=%.4f C  FPGA_Tj=%.4f C  imb=%.2e"
              % (_tag(h), h, res["GPU"]["Tj_abs_C"], res["FPGA"]["Tj_abs_C"],
                 res["energy"]["imbalance_frac"]), flush=True)
    rows = harvest()
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "convection_sweep.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "convection_sweep.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["h_Wm2K", "GPU_Tj_C", "FPGA_Tj_C", "GPU_rise_K", "FPGA_rise_K",
                    "Q_top_W", "Q_bottom_W", "imbalance"])
        for r in rows:
            w.writerow([r["h"], r["GPU_Tj_C"], r["FPGA_Tj_C"], r["GPU_rise"],
                        r["FPGA_rise"], r["Q_top"], r["Q_bot"], r["imbalance"]])


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = harvest()
    rows = sorted(rows, key=lambda r: r["h"])
    h = [r["h"] for r in rows]
    gpu = [r["GPU_Tj_C"] for r in rows]
    fpga = [r["FPGA_Tj_C"] for r in rows]

    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))

    ax.semilogx(h, gpu, "o-", color="#c0392b", lw=2, ms=7, label="GPU Tj")
    ax.semilogx(h, fpga, "s-", color="#2471a3", lw=2, ms=7, label="FPGA Tj")
    ax.axvline(1200, ls=":", color="gray", lw=1.3, label="baseline h=1200")
    for r in rows:
        ax.annotate("%.0f" % r["GPU_Tj_C"], (r["h"], r["GPU_Tj_C"]),
                    textcoords="offset points", xytext=(4, 6), fontsize=7,
                    color="#c0392b")
    ax.set_xlabel("top-surface convection coefficient  h  [W/m^2K]  (log)")
    ax.set_ylabel("junction temperature  Tj  [deg C]")
    ax.set_title("Dual-chip Tj vs heat-sink convection (C6 mesh)")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=9)

    # diminishing-returns view: Tj rise above ambient, normalised to baseline
    gpu_r = [r["GPU_rise"] for r in rows]
    fpga_r = [r["FPGA_rise"] for r in rows]
    ax2.semilogx(h, gpu_r, "o-", color="#c0392b", lw=2, ms=7, label="GPU rise")
    ax2.semilogx(h, fpga_r, "s-", color="#2471a3", lw=2, ms=7, label="FPGA rise")
    ax2.axvline(1200, ls=":", color="gray", lw=1.3, label="baseline h=1200")
    ax2.set_xlabel("top-surface convection coefficient  h  [W/m^2K]  (log)")
    ax2.set_ylabel("Tj rise above ambient  [K]")
    ax2.set_title("Diminishing returns (floor = internal conduction)")
    ax2.grid(True, which="both", alpha=0.3)
    ax2.legend(fontsize=9)

    fig.suptitle("Expansion6 dual-chip convection sweep - GPU 300 W + FPGA 50 W"
                 + TITLE_SUFFIX, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out = OUT_ROOT / "convection_sweep_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== convection sweep (C6 mesh, h_xy=%.1f, target_z=%.2f) ===" %
          (H_XY_MM, TARGET_Z_MM))
    print("%-12s %10s %10s %10s %10s" %
          ("h[W/m2K]", "GPU_Tj_C", "FPGA_Tj_C", "GPU_rise", "FPGA_rise"))
    for r in rows:
        print("%-12.0f %10.3f %10.3f %10.3f %10.3f" %
              (r["h"], r["GPU_Tj_C"], r["FPGA_Tj_C"], r["GPU_rise"], r["FPGA_rise"]))


if __name__ == "__main__":
    if "--nographite" in sys.argv:
        SPREADER = False
        TITLE_SUFFIX = "  [no graphite]"
        OUT_ROOT = HERE.parent / "ThermalSimExpansion7" / "thermal_runs" / "convection_sweep"
    if "--plot" in sys.argv or "--rebuild" in sys.argv:
        rows = harvest()
        _write(rows)
        plot(rows)
    else:
        rows = run_ladder()
        if rows:
            plot(rows)
