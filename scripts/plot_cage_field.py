#!/usr/bin/env python3
"""Temperature-field post-processing for the Expansion10 cage solve @400 LFM.

Reads the validated L2 CalculiX VTU (GPU 300 W + FPGA 50 W + 4x transceiver
cage 80 W, films to ambient inlet) and writes a single 2-panel PNG:

  (left)  isometric pyvista render of the solved conjugate stack colored by T,
  (right) top-down (plan-view) temperature map of the uppermost element in each
          (x,y) column -- shows the three hot spots (GPU, FPGA, cage) and the
          cool finned footprints where the sink films pull heat to air.

The fins themselves are NOT meshed (reduced-order CFD-calibrated top film), so
the stack tops out at z=15.75 mm; the map is the base-top / block-top surface.
"""
import json
from pathlib import Path

import numpy as np

RUN = Path("ThermalSimExpansion10/thermal_runs/cage_400lfm")
VTU = RUN / "cage_L2" / "cage_L2.vtu"
REPORT = RUN / "validation_report.json"
OUT = RUN / "temperature_field_cage_400lfm.png"


def load_report():
    with open(REPORT) as fh:
        return json.load(fh)


def top_surface_field(m):
    """Topmost point temperature per (x,y) column on a rounded grid."""
    pts = m.points
    T = np.asarray(m["Temperature_C"])
    key = np.round(pts[:, :2] / 0.5).astype(np.int64)
    order = np.lexsort((pts[:, 2], key[:, 1], key[:, 0]))
    ks = key[order]
    z = pts[order, 2]
    Ts = T[order]
    xy = pts[order, :2]
    # last row of each unique (x,y) group == highest z
    same = np.ones(len(ks), bool)
    same[1:] = (ks[1:] != ks[:-1]).any(axis=1)
    grp_start = np.flatnonzero(same)
    grp_end = np.append(grp_start[1:], len(ks)) - 1
    return xy[grp_end], Ts[grp_end], z[grp_end]


def main():
    rep = load_report()
    r = rep["result"]
    g, f, c = r["GPU_Tj_C"], r["FPGA_Tj_C"], r["CAGE_Tj_C"]
    corr = rep["air_preheat_correction"]

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(15, 6.2))

    # -- left: isometric pyvista render --
    ax0 = fig.add_subplot(1, 2, 1)
    try:
        import pyvista as pv
        pv.OFF_SCREEN = True
        m = pv.read(str(VTU))
        pl = pv.Plotter(off_screen=True, window_size=(1200, 1000))
        pl.add_mesh(m, scalars="Temperature_C", cmap="inferno",
                    clim=[25, float(np.ceil(g))],
                    scalar_bar_args=dict(title="T (deg C)", n_labels=6))
        pl.view_vector((1.2, -1.0, 0.9))
        pl.camera.zoom(1.3)
        img = RUN / "_iso_tmp.png"
        pl.screenshot(str(img))
        ax0.imshow(plt.imread(str(img)))
        img.unlink(missing_ok=True)
    except Exception as e:  # pragma: no cover
        ax0.text(0.5, 0.5, "iso render skipped:\n%s" % e, ha="center")
    ax0.axis("off")
    ax0.set_title("Conjugate FE stack (fins = CFD top film), isometric",
                  fontsize=11)

    # -- right: top-down plan-view field --
    ax1 = fig.add_subplot(1, 2, 2)
    try:
        import pyvista as pv
        m = pv.read(str(VTU))
    except Exception:
        m = None
    if m is not None:
        xy, Ts, _ = top_surface_field(m)
        sc = ax1.scatter(xy[:, 0], xy[:, 1], c=Ts, cmap="inferno",
                         s=6, marker="s", vmin=25, vmax=float(np.ceil(g)))
        cb = fig.colorbar(sc, ax=ax1, shrink=0.85)
        cb.set_label("top-surface T (deg C)")
        # annotate the three sources (approx footprints)
        ax1.annotate("GPU %.0f C" % g, (117, 12), color="w", fontsize=9,
                     ha="center", weight="bold")
        ax1.annotate("FPGA %.0f C" % f, (117, 60), color="w", fontsize=9,
                     ha="center", weight="bold")
        ax1.annotate("cage %.0f C" % c, (-36, 20), color="cyan", fontsize=9,
                     ha="center", weight="bold")
        ax1.axvline(11.98, color="c", ls="--", lw=0.8)
        ax1.text(11.98, 74, "airflow +X ->", color="c", fontsize=8)
    ax1.set_aspect("equal")
    ax1.set_xlabel("x (mm)")
    ax1.set_ylabel("y (mm)")
    ax1.set_title("Top-surface temperature (plan view)", fontsize=11)

    fig.suptitle(
        "Expansion10 -- GPU 300 W + FPGA 50 W + 4x transceiver cage 80 W @400 LFM\n"
        "conduction-coupled FE (films to ambient inlet):  GPU %.1f C   "
        "FPGA %.1f C   CAGE %.1f C     |     with upstream air-preheat: "
        "GPU %.1f C  FPGA %.1f C"
        % (g, f, c, corr["GPU_Tj_corrected_C"], corr["FPGA_Tj_corrected_C"]),
        fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(OUT, dpi=130)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
