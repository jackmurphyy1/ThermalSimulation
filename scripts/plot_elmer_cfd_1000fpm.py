#!/usr/bin/env python3
"""Aggregate the 1000 ft/min Elmer CFD mesh-convergence ladder + loop closure.

Reads the three steady CFD levels (near-wall spacing 130/60/30 um) for the
optimized fin unit cell, extracts BOTH heat-rate measures per level:
  * Q_wall  : Elmer SaveScalars diffusive wall flux  (FE boundary gradient;
              systematically under-resolved for this steep-BL convective case)
  * Q_enth  : global energy balance H_out - H_in from the field (conservation-
              consistent, overshoot-robust, mass-conserving)  <- PRIMARY
and the directly-integrated outlet bulk air temperature. Writes a JSON summary
and two PNGs: CFD convergence, and the CalculiX loop-closure Tj(h_top).
"""
import glob
import json
from pathlib import Path

import numpy as np
import meshio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RUN = Path("ThermalSimExpansion9/elmer_runs/finned_1000fpm")
N_FIN = 115
A_TOP = 0.210 * 0.115
DT = 50.0
RHO, CP = 1.164, 1007.0
QMAX_PITCH = RHO * 5.08 * (0.001 * 0.053) * CP * DT   # heat-capacity ceiling

LEVELS = [
    ("L1_130um", RUN, 130.0),
    ("L2_60um", RUN / "conv" / "L2_60um", 60.0),
    ("L3_30um", RUN / "conv" / "L3_30um", 30.0),
]


def q_wall(rundir):
    d = np.loadtxt(rundir / "scalars.dat")
    d = np.atleast_2d(d)
    return abs(d[-1, 0])


def enthalpy(rundir):
    vt = sorted(glob.glob(str(rundir / "mesh" / "case*.vtu")))[-1]
    m = meshio.read(vt)
    pts = m.points
    V = np.asarray(m.point_data["velocity"], float)
    T = np.asarray(m.point_data["temperature"], float).ravel()
    gid = m.cell_data.get("GeometryIds")
    tri, tag = [], []
    for i, c in enumerate(m.cells):
        if c.type == "triangle":
            tri.append(c.data)
            tag.append(gid[i])
    tri = np.vstack(tri)
    tag = np.concatenate(tag)

    def flux(tr):
        p0, p1, p2 = pts[tr[:, 0]], pts[tr[:, 1]], pts[tr[:, 2]]
        a = 0.5 * np.linalg.norm(np.cross(p1 - p0, p2 - p0), axis=1)
        ux = V[tr, 0].mean(1)
        Tf = T[tr].mean(1)
        return np.sum(RHO * ux * a), np.sum(RHO * CP * ux * Tf * a)

    mi, Hi = flux(tri[tag == 101])
    mo, Ho = flux(tri[tag == 102])
    Tb_out = Ho / (mo * CP) - 273.15
    return Ho - Hi, Tb_out, mo * 1e3, T.min() - 273.15, T.max() - 273.15


def main():
    levels = []
    for name, d, spacing in LEVELS:
        qw = q_wall(d)
        qe, tbo, mo, tmin, tmax = enthalpy(d)
        levels.append(dict(
            level=name, near_wall_um=spacing, Q_wall_pitch_W=qw,
            Q_enth_pitch_W=qe, outlet_Tbulk_C=tbo, mdot_pitch_gps=mo,
            T_min_C=tmin, T_max_C=tmax,
            Geff_wall_WperK=N_FIN * qw / DT, Geff_enth_WperK=N_FIN * qe / DT,
            htop_wall=N_FIN * qw / (A_TOP * DT),
            htop_enth=N_FIN * qe / (A_TOP * DT),
            effectiveness_enth=qe / QMAX_PITCH))
        print("%-10s  %3.0f um  Q_wall=%.3f  Q_enth=%.3f W  Tout=%.1fC  "
              "G_eff(enth)=%.1f W/K  eps=%.2f"
              % (name, spacing, qw, qe, tbo, N_FIN * qe / DT, qe / QMAX_PITCH))

    fin = levels[-1]
    summary = dict(
        geometry="0.5mm fins / 1.0mm pitch / 42mm tall / 210mm long / 115 fins, "
                 "copper, on 8mm vapor-chamber base",
        velocity_ms=5.08, velocity_ft_per_min=1000.0, dT_wall_K=DT,
        Qmax_pitch_W=QMAX_PITCH, A_top_m2=A_TOP, n_fin=N_FIN,
        primary_measure="Q_enth (global energy balance; conservation-consistent)",
        note="Q_wall (SaveScalars FE boundary gradient) under-resolves the steep "
             "near-wall thermal gradient and reads ~47% low; both measures are "
             "reported and the enthalpy balance is used for loop closure.",
        levels=levels,
        converged=dict(
            Q_enth_pitch_W=fin["Q_enth_pitch_W"],
            G_eff_WperK=fin["Geff_enth_WperK"],
            h_top_equiv=fin["htop_enth"],
            effectiveness=fin["effectiveness_enth"]),
        analytic_finned_h_model=dict(G_eff_WperK=25.42, h_top_equiv=1053.0,
                                     effectiveness=0.69),
    )
    (RUN / "cfd_convergence_1000fpm.json").write_text(json.dumps(summary, indent=2))
    print("wrote", RUN / "cfd_convergence_1000fpm.json")

    # ---- plot 1: CFD convergence ----
    sp = [L["near_wall_um"] for L in levels]
    qw = [L["Q_wall_pitch_W"] for L in levels]
    qe = [L["Q_enth_pitch_W"] for L in levels]
    fig, ax = plt.subplots(figsize=(7, 4.6))
    ax.plot(sp, qe, "o-", color="#1f77b4", lw=2, ms=8,
            label="Q (energy balance) — PRIMARY")
    ax.plot(sp, qw, "s--", color="#d62728", lw=2, ms=8,
            label="Q (FE wall flux, SaveScalars)")
    ax.axhline(QMAX_PITCH, color="gray", ls=":", label="air heat-capacity ceiling")
    ax.axhline(25.42 * DT / N_FIN, color="green", ls="-.",
               label="analytic finned_h_model")
    ax.set_xlabel("near-wall cell size (µm)")
    ax.set_ylabel("heat rate per fin pitch (W)")
    ax.set_title("Elmer CFD mesh convergence — optimized fin cell, 1000 ft/min")
    ax.invert_xaxis()
    ax.set_ylim(0, QMAX_PITCH * 1.08)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(RUN / "cfd_convergence_1000fpm.png", dpi=140)
    print("wrote", RUN / "cfd_convergence_1000fpm.png")

    # ---- plot 2: loop-closure Tj(h_top) ----
    lc = json.loads((RUN / "loop_closure.json").read_text())
    cs = sorted(lc["cases"], key=lambda r: r["h_top"])
    h = [c["h_top"] for c in cs]
    gpu = [c["GPU_Tj_C"] for c in cs]
    fpga = [c["FPGA_Tj_C"] for c in cs]
    fig, ax = plt.subplots(figsize=(7, 4.6))
    ax.plot(h, gpu, "o-", color="#d62728", lw=2, ms=8, label="GPU Tj")
    ax.plot(h, fpga, "o-", color="#1f77b4", lw=2, ms=8, label="FPGA Tj")
    labels = {703: "CFD wall-flux\n(under-resolved)", 1053: "analytic",
              1319: "CFD energy\nbalance (primary)"}
    for c in cs:
        ax.annotate(labels.get(int(c["h_top"]), ""),
                    (c["h_top"], c["GPU_Tj_C"]),
                    textcoords="offset points", xytext=(0, 10), fontsize=7,
                    ha="center")
    ax.set_xlabel("air-side film coefficient h_top (W/m²K)")
    ax.set_ylabel("junction temperature (°C)")
    ax.set_title("CalculiX loop closure — Tj vs CFD-derived air-side h")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(RUN / "loop_closure_1000fpm.png", dpi=140)
    print("wrote", RUN / "loop_closure_1000fpm.png")


if __name__ == "__main__":
    main()
