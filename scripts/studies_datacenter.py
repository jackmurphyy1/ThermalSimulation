#!/usr/bin/env python3
"""Three validation studies on the DATA-CENTER (400 LFM) closed-loop design:

  1. POWER SWEEP   - scale GPU/FPGA dissipation (fixed 6:1 ratio) at h_top=513;
                     steady linear conduction => Tj_rise must be LINEAR in power.
  2. MESH CONVERGENCE - refine the CalculiX grid (target_z & max_cell) at the
                     300/50 W, h_top=513 operating point; GPU Tj must asymptote.
  3. ABNORMALLY-LARGE-h - push the top film h_top from the CFD value (513) up to
                     ~1e7 W/m2K. As R_air -> 0 the junction settles on the
                     conduction-limited FLOOR; the drop from 513 quantifies the
                     air-side vs internal-conduction share and checks the model
                     stays finite/physical in the limit (a DoD limiting case).

Outputs JSON + PNG per study under thermal_runs/vc_1000fpm/studies_400lfm/.
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import solve_vaporchamber_1000fpm as VC
import solve_gpu_fpga_dualchip as D

H_CFD = 513.0          # W/m2K  (Elmer energy balance @400 LFM)
BASE_GPU, BASE_FPGA = 300.0, 50.0
STUD = VC.OUT_ROOT / "studies_400lfm"
STUD.mkdir(parents=True, exist_ok=True)


def _run(gpu_W, fpga_W, top_h, target_z, max_cell, name, base_tz=1.0):
    """Solve one CalculiX case with patched power; return the result dict."""
    g0, f0 = D.GPU_POWER_W, D.FPGA_POWER_W
    D.GPU_POWER_W, D.FPGA_POWER_W = float(gpu_W), float(fpga_W)
    try:
        fp = VC.base_footprint(210.0, VC.OPT["W_mm"])
        res, _, _ = VC.run_vc(
            target_z_mm=target_z, max_cell_mm=max_cell, base_k=VC.OPT["base_k"],
            base_h_mm=VC.OPT["base_h_mm"], footprint=fp, top_h=top_h,
            base_target_z_mm=base_tz, name=name, out_root=STUD, write_vtu=False)
    finally:
        D.GPU_POWER_W, D.FPGA_POWER_W = g0, f0
    return res


# ----------------------------------------------------------------------------
def power_sweep():
    print("\n===== 1) POWER SWEEP (h_top=513, GPU:FPGA = 6:1) =====")
    scales = [0.5, 0.75, 1.0, 1.25, 1.5]
    rows = []
    for s in scales:
        gpu, fpga = BASE_GPU * s, BASE_FPGA * s
        res = _run(gpu, fpga, H_CFD, 0.30, 2.0, "pow_%03d" % round(s * 100))
        r = dict(scale=s, gpu_W=gpu, fpga_W=fpga, total_W=gpu + fpga,
                 GPU_rise_K=res["GPU"]["Tj_rise_K"], GPU_Tj_C=res["GPU"]["Tj_abs_C"],
                 FPGA_rise_K=res["FPGA"]["Tj_rise_K"], FPGA_Tj_C=res["FPGA"]["Tj_abs_C"],
                 imbalance=res["energy"]["imbalance_frac"], n_elem=res["mesh"]["n_elem"])
        rows.append(r)
        print("  P=%6.1f W (GPU %5.1f/FPGA %4.1f) -> GPU %5.1f C (rise %5.2f K)  "
              "FPGA %5.1f C (rise %5.2f K)" % (r["total_W"], gpu, fpga,
              r["GPU_Tj_C"], r["GPU_rise_K"], r["FPGA_Tj_C"], r["FPGA_rise_K"]))
    # linearity check: fit GPU_rise vs total power through origin
    base = next(r for r in rows if r["scale"] == 1.0)
    slope = base["GPU_rise_K"] / base["total_W"]
    max_dev = max(abs(r["GPU_rise_K"] - slope * r["total_W"]) for r in rows)
    print("  linearity: GPU rise = %.4f K/W * P ; max deviation %.3f K (%.2f%%)"
          % (slope, max_dev, 100 * max_dev / base["GPU_rise_K"]))
    out = dict(study="power_sweep", h_top=H_CFD, ratio="GPU:FPGA=6:1",
               K_per_W_GPU=slope, max_linearity_dev_K=max_dev, rows=rows)
    (STUD / "power_sweep.json").write_text(json.dumps(out, indent=2))

    P = [r["total_W"] for r in rows]
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot(P, [r["GPU_Tj_C"] for r in rows], "o-", color="crimson", label="GPU Tj")
    ax.plot(P, [r["FPGA_Tj_C"] for r in rows], "s-", color="steelblue", label="FPGA Tj")
    ax.plot(P, [25 + slope * p for p in P], "k--", lw=1, label="linear fit (GPU)")
    ax.axvline(350, color="gray", ls=":", lw=1)
    ax.set_xlabel("total dissipation (W)"); ax.set_ylabel("junction T (deg C)")
    ax.set_title("Power sweep @400 LFM (h_top=513) - linear conduction")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(STUD / "power_sweep.png", dpi=130)
    print("  wrote", STUD / "power_sweep.png")
    return out


# ----------------------------------------------------------------------------
def mesh_convergence():
    print("\n===== 2) MESH CONVERGENCE (300/50 W, h_top=513) =====")
    # (target_z_mm, max_cell_mm) coarse -> fine
    levels = [("M0", 0.40, 2.6), ("M1", 0.30, 2.0), ("M2", 0.25, 1.7),
              ("M3", 0.20, 1.4), ("M4", 0.15, 1.1)]
    rows = []
    for tag, tz, mc in levels:
        res = _run(BASE_GPU, BASE_FPGA, H_CFD, tz, mc, "mesh_%s" % tag)
        r = dict(tag=tag, target_z_mm=tz, max_cell_mm=mc,
                 n_elem=res["mesh"]["n_elem"], n_nodes=res["mesh"]["n_nodes"],
                 GPU_rise_K=res["GPU"]["Tj_rise_K"], GPU_Tj_C=res["GPU"]["Tj_abs_C"],
                 FPGA_Tj_C=res["FPGA"]["Tj_abs_C"],
                 base_spread_K=res["base_top"]["spread_K"],
                 imbalance=res["energy"]["imbalance_frac"])
        rows.append(r)
        print("  %s  n_elem=%7d  GPU Tj=%6.3f C (rise %6.3f K)  FPGA %5.2f C"
              % (tag, r["n_elem"], r["GPU_Tj_C"], r["GPU_rise_K"], r["FPGA_Tj_C"]))
    fine = rows[-1]["GPU_Tj_C"]
    band = max(r["GPU_Tj_C"] for r in rows[-3:]) - min(r["GPU_Tj_C"] for r in rows[-3:])
    # Richardson-style extrapolation on 1/n_elem for the 3 finest
    import numpy as np
    x = np.array([1.0 / r["n_elem"] for r in rows[-3:]])
    y = np.array([r["GPU_Tj_C"] for r in rows[-3:]])
    a, b = np.polyfit(x, y, 1)         # y = a*(1/n) + b ; b = n->inf estimate
    print("  finest GPU Tj=%.3f C ; top-3 band=%.3f K ; extrapolated (n->inf)=%.3f C"
          % (fine, band, b))
    out = dict(study="mesh_convergence", h_top=H_CFD, gpu_W=BASE_GPU, fpga_W=BASE_FPGA,
               finest_GPU_Tj_C=fine, top3_band_K=band, extrapolated_GPU_Tj_C=float(b),
               rows=rows)
    (STUD / "mesh_convergence.json").write_text(json.dumps(out, indent=2))

    n = [r["n_elem"] for r in rows]
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot([ni / 1e3 for ni in n], [r["GPU_Tj_C"] for r in rows], "o-",
            color="crimson", label="GPU Tj")
    ax.axhline(b, color="k", ls="--", lw=1, label="extrapolated (n->inf)=%.2f C" % b)
    ax.set_xlabel("elements (x1000)"); ax.set_ylabel("GPU junction T (deg C)")
    ax.set_title("CalculiX mesh convergence @400 LFM")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(STUD / "mesh_convergence.png", dpi=130)
    print("  wrote", STUD / "mesh_convergence.png")
    return out


# ----------------------------------------------------------------------------
def large_h():
    print("\n===== 3) ABNORMALLY-LARGE-h (limiting case) =====")
    hs = [513.0, 1053.0, 2000.0, 5000.0, 20000.0, 100000.0, 1.0e7]
    A_top = 0.210 * 0.115
    rows = []
    for h in hs:
        res = _run(BASE_GPU, BASE_FPGA, h, 0.30, 2.0, "hstudy_%d" % int(h))
        r = dict(h_top=h, G_eff_WperK=h * A_top,
                 GPU_rise_K=res["GPU"]["Tj_rise_K"], GPU_Tj_C=res["GPU"]["Tj_abs_C"],
                 FPGA_rise_K=res["FPGA"]["Tj_rise_K"], FPGA_Tj_C=res["FPGA"]["Tj_abs_C"],
                 base_spread_K=res["base_top"]["spread_K"],
                 base_mean_rise_K=res["base_top"]["mean_rise_K"],
                 finite=res["finite_temperatures"], imbalance=res["energy"]["imbalance_frac"])
        rows.append(r)
        print("  h=%10.0f (G=%7.1f W/K) -> GPU %6.2f C (rise %5.2f K)  base_rise "
              "%5.2f K  finite=%s" % (h, r["G_eff_WperK"], r["GPU_Tj_C"],
              r["GPU_rise_K"], r["base_mean_rise_K"], r["finite"]))
    floor = rows[-1]["GPU_rise_K"]                       # conduction-limited floor
    cfd = next(r for r in rows if r["h_top"] == H_CFD)["GPU_rise_K"]
    air_share = cfd - floor
    print("  conduction floor (h->inf) GPU rise = %.2f K" % floor)
    print("  at CFD h=513: GPU rise %.2f K = %.2f K internal + %.2f K air-side "
          "(%.0f%% air-side)" % (cfd, floor, air_share, 100 * air_share / cfd))
    out = dict(study="large_h", gpu_W=BASE_GPU, fpga_W=BASE_FPGA, A_top_m2=A_top,
               conduction_floor_GPU_rise_K=floor, cfd_GPU_rise_K=cfd,
               air_side_share_K=air_share, air_side_fraction=air_share / cfd,
               rows=rows)
    (STUD / "large_h.json").write_text(json.dumps(out, indent=2))

    fig, ax = plt.subplots(figsize=(7, 5))
    ax.semilogx([r["h_top"] for r in rows], [r["GPU_Tj_C"] for r in rows], "o-",
                color="crimson", label="GPU Tj")
    ax.semilogx([r["h_top"] for r in rows], [r["FPGA_Tj_C"] for r in rows], "s-",
                color="steelblue", label="FPGA Tj")
    ax.axhline(25 + floor, color="k", ls="--", lw=1,
               label="conduction floor GPU=%.1f C" % (25 + floor))
    ax.axvline(H_CFD, color="green", ls=":", lw=1, label="CFD h=513")
    ax.set_xlabel("top-film h (W/m2K)  [air-side conductance]")
    ax.set_ylabel("junction T (deg C)")
    ax.set_title("Large-h limiting study @400 LFM (300/50 W)")
    ax.grid(alpha=0.3, which="both"); ax.legend()
    fig.tight_layout(); fig.savefig(STUD / "large_h.png", dpi=130)
    print("  wrote", STUD / "large_h.png")
    return out


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("all", "power"):
        power_sweep()
    if mode in ("all", "mesh"):
        mesh_convergence()
    if mode in ("all", "largeh"):
        large_h()
    print("\nAll requested studies complete ->", STUD)
