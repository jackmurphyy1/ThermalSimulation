#!/usr/bin/env python3
"""Per-node temperature visualisation of the coupled GPU+FPGA dual-chip solve.

Rebuilds the C6 mesh (h_xy=1.7 mm, target_z=0.24 mm), loads the solved nodal
temperatures from the C6 baseline run (conv_h1200, top-film h=1200), and renders:

  * GPU  stack side view (X-Z), every node coloured by temperature
  * FPGA stack side view (X-Z), every node coloured by temperature
  * PCB-top (z~1.5 mm) plan view showing the conduction bridge between the two
    packages through the shared board

All three share one temperature colour scale so GPU vs FPGA is directly readable.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_gpu_fpga_dualchip as D            # noqa: E402
import solve_splitdies_powersweep as S          # noqa: E402
from solve_stack_case import MM, parse_frd_temps  # noqa: E402

AMB = 25.0
FRD = (HERE.parent / "ThermalSimExpansion6" / "thermal_runs" /
       "convection_sweep" / "conv_h1200" / "conv_h1200.frd")
OUT = (HERE.parent / "ThermalSimExpansion6" / "thermal_runs" /
       "gpu300_fpga50_dualchip" / "node_temperature_field.png")


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    S.MAX_CELL = 1.7 * MM
    case = D.dual_case(0.24)
    mesh = D.P.build_mesh(case)
    temps = parse_frd_temps(FRD)

    xs, ys, zs, tt, region = [], [], [], [], []
    for nn, x, y, z in mesh["nodes"]:
        if nn not in temps:
            continue
        xmm = x / MM
        xs.append(xmm); ys.append(y / MM); zs.append(z / MM)
        tt.append(temps[nn] + AMB)
        region.append("fpga" if xmm < 70.0 else "gpu")

    tmin, tmax = min(tt), max(tt)
    fig = plt.figure(figsize=(15, 8.5))
    cmap = "inferno"

    def side(ax, reg, title, xlo, xhi):
        idx = [i for i in range(len(xs))
               if region[i] == reg and zs[i] >= 1.45 and xlo <= xs[i] <= xhi]
        X = [xs[i] for i in idx]; Z = [zs[i] for i in idx]; T = [tt[i] for i in idx]
        sc = ax.scatter(X, Z, c=T, cmap=cmap, s=14, vmin=tmin, vmax=tmax,
                        edgecolors="none")
        ax.set_xlabel("x [mm]"); ax.set_ylabel("z [mm]  (height through stack)")
        ax.set_title("%s\n%d nodes, Tmax=%.1f C" % (title, len(T), max(T)))
        ax.set_xlim(xlo, xhi)
        ax.grid(True, alpha=0.2)
        return sc

    ax1 = fig.add_subplot(2, 2, 1)
    side(ax1, "gpu", "GPU stack side view (X-Z)", 68.0, 156.0)
    ax2 = fig.add_subplot(2, 2, 2)
    side(ax2, "fpga", "FPGA stack side view (X-Z)", 15.0, 58.0)

    # PCB-top plan view: nodes near z = 1.5 mm (top of the board)
    ax3 = fig.add_subplot(2, 1, 2)
    zt = 1.5
    Xp, Yp, Tp = [], [], []
    for i in range(len(xs)):
        if abs(zs[i] - zt) < 0.05:
            Xp.append(xs[i]); Yp.append(ys[i]); Tp.append(tt[i])
    sc = ax3.scatter(Xp, Yp, c=Tp, cmap=cmap, s=8, vmin=tmin, vmax=tmax,
                     edgecolors="none")
    ax3.set_xlabel("x [mm]"); ax3.set_ylabel("y [mm]")
    ax3.set_title("PCB-top temperature (z=1.5 mm)\nconduction bridge FPGA<->GPU")
    ax3.set_aspect("equal", adjustable="box")

    cbar = fig.colorbar(sc, ax=[ax1, ax2, ax3], shrink=0.85, pad=0.02)
    cbar.set_label("temperature [deg C]")
    fig.suptitle("Dual-chip nodal temperature field - GPU 300 W + FPGA 50 W "
                 "(C6 mesh, top-film h=1200)", fontsize=12)
    fig.savefig(OUT, dpi=140, bbox_inches="tight")
    print("WROTE", OUT)
    print("GPU region Tmax=%.2f C  FPGA region Tmax=%.2f C  board Tmin=%.2f C"
          % (max(t for t, r in zip(tt, region) if r == "gpu"),
             max(t for t, r in zip(tt, region) if r == "fpga"), tmin))


if __name__ == "__main__":
    main()
