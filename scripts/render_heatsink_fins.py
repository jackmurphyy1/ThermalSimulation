#!/usr/bin/env python3
"""Visualization: the FULL optimal heat sink WITH its fin array, colored by a
physically-motivated temperature field, sitting on the solved CalculiX stack.

The CalculiX FE model represents the 115-fin array as an effective top-surface
film (h_top), so the fins are absent from the solved VTU. This script re-adds the
real fin geometry for viewing and colors it consistently with the solved solids:

  * base + chips + PCB : the ACTUAL solved CalculiX temperature field (VTU).
  * each copper fin    : root temperature = solved base-top T(x,y); temperature
                         falls up the fin height by the analytic straight-fin
                         conduction profile  T(z') = Ta + (Troot-Ta)*cosh(m(H-z'))
                         / cosh(mH),  m = sqrt(2 h_local /(k t)); and the local air
                         temperature Ta(x) rises linearly along the flow from the
                         real m*cp air warming (NOT the 75C fixed wall used to
                         extract h). This makes fin tips coolest near the inlet and
                         warmest (near base) downstream -- the true physical shape.

This is a VISUALIZATION of the validated result, not a new FE solve.
"""
import sys
from pathlib import Path
import numpy as np
import meshio

ROOT = Path(__file__).resolve().parent.parent

# ---- fin-array geometry (optimized design, mm) ----
FIN_T = 0.5
PITCH = 1.0
N_FIN = 115
FIN_H = 42.0
X0, X1 = 11.98, 221.98          # base extent along flow (X), mm
YB0 = -38.769                   # base y-start (width 115 mm)
Z_ROOT = 11.75                  # base-top z (fin root), mm

# ---- fin conduction / air constants ----
K_FIN = 390.0                   # copper W/mK
H_LOCAL = 202.0                 # local channel h (parallel-plate Nu=7.54), W/m2K
CP = 1007.0
RHO = 1.164
TOTAL_POWER_W = 350.0           # GPU 300 + FPGA 50 (all rejected to air, ~)
T_IN = 25.0


def air_warming(u_ms):
    A_in_pitch = (PITCH * 1e-3) * (0.053)          # pitch x duct height (m^2)
    mdot = N_FIN * RHO * u_ms * A_in_pitch          # kg/s total
    return TOTAL_POWER_W / (mdot * CP)              # K


def fin_profile(x_mm, z_prime_mm, t_root, u_ms, dTair):
    """Temperature at streamwise x and height z' above the fin root."""
    m = np.sqrt(2.0 * H_LOCAL / (K_FIN * FIN_T * 1e-3))   # 1/m
    H = FIN_H * 1e-3
    zp = z_prime_mm * 1e-3
    Ta = T_IN + dTair * np.clip((x_mm - X0) / (X1 - X0), 0, 1)
    return Ta + (t_root - Ta) * np.cosh(m * (H - zp)) / np.cosh(m * H)


def build(vtu_path, out_png, u_ms, title):
    import pyvista as pv
    from scipy.interpolate import griddata
    pv.OFF_SCREEN = True

    solid = pv.read(str(vtu_path))
    if "Temperature_C" not in solid.point_data and "Trise_K" in solid.point_data:
        solid["Temperature_C"] = solid["Trise_K"] + 25.0

    # solved base-top temperature field T(x,y) -> fin-root interpolator
    m = meshio.read(str(vtu_path))
    p = m.points
    T = np.asarray(m.point_data["Temperature_C"]).ravel()
    ztop = p[:, 2].max()
    top = p[:, 2] > ztop - 1e-4
    base_xy = p[top, :2]
    base_T = T[top]

    dTair = air_warming(u_ms)
    print("air warms %.1f K (inlet %.0f -> ~%.0f C); base-top %.1f..%.1f C"
          % (dTair, T_IN, T_IN + dTair, base_T.min(), base_T.max()))

    # fin structured grids
    nx, nz = 46, 26
    xs = np.linspace(X0, X1, nx)
    zs = np.linspace(0.0, FIN_H, nz)          # z' above root
    fins = pv.MultiBlock()
    tmin, tmax = 1e9, -1e9
    for i in range(N_FIN):
        yc = YB0 + (i + 0.5) * PITCH
        # root temp along x from solved base-top (nearest-safe linear)
        pts_root = np.column_stack([xs, np.full(nx, yc)])
        troot = griddata(base_xy, base_T, pts_root, method="linear")
        nanm = ~np.isfinite(troot)
        if nanm.any():
            troot[nanm] = griddata(base_xy, base_T, pts_root[nanm],
                                   method="nearest")
        XX, ZZ = np.meshgrid(xs, zs, indexing="ij")     # (nx,nz)
        TT = np.empty_like(XX)
        for j in range(nx):
            TT[j, :] = fin_profile(xs[j], zs, troot[j], u_ms, dTair)
        tmin, tmax = min(tmin, TT.min()), max(tmax, TT.max())
        # two Y layers (0.5 mm thick) -> structured grid
        y0, y1 = yc - FIN_T / 2, yc + FIN_T / 2
        for yv in (y0, y1):
            g = pv.StructuredGrid()
            X3 = np.repeat(XX[:, :, None], 1, axis=2)
            Z3 = np.repeat((Z_ROOT + ZZ)[:, :, None], 1, axis=2)
            Y3 = np.full_like(X3, yv)
            g.points = np.column_stack([X3.ravel(order="F"),
                                        Y3.ravel(order="F"),
                                        Z3.ravel(order="F")])
            g.dimensions = [nx, nz, 1]
            g["Temperature_C"] = TT.ravel(order="F")
            fins.append(g)

    fin_surf = fins.combine()
    cmin = min(solid["Temperature_C"].min(), tmin)
    cmax = max(solid["Temperature_C"].max(), tmax)
    print("fin T %.1f..%.1f C ; colorbar %.0f..%.0f C" % (tmin, tmax, cmin, cmax))

    # ---- (1) full-sink isometric ----
    pl = pv.Plotter(off_screen=True, window_size=(1500, 1000))
    pl.add_mesh(solid, scalars="Temperature_C", cmap="inferno",
                clim=[cmin, cmax], show_scalar_bar=False)
    pl.add_mesh(fin_surf, scalars="Temperature_C", cmap="inferno",
                clim=[cmin, cmax],
                scalar_bar_args=dict(title="T (deg C)", n_labels=6))
    pl.add_text(title, font_size=11)
    pl.camera_position = [(430, -260, 240), (105, 19, 27), (0, 0, 1)]
    pl.screenshot(str(out_png))
    print("wrote", out_png)

    # ---- (2) zoomed DETAIL: a 28-fin x 55 mm corner chunk (fins resolvable) ----
    ndet, xdet = 28, 55.0
    xs_d = np.linspace(X0, X0 + xdet, 24)
    detail = pv.MultiBlock()
    for i in range(ndet):
        yc = YB0 + (i + 0.5) * PITCH
        troot = griddata(base_xy, base_T, np.column_stack([xs_d, np.full(len(xs_d), yc)]),
                         method="nearest")
        XX, ZZ = np.meshgrid(xs_d, zs, indexing="ij")
        TT = np.empty_like(XX)
        for j in range(len(xs_d)):
            TT[j, :] = fin_profile(xs_d[j], zs, troot[j], u_ms, dTair)
        for yv in (yc - FIN_T / 2, yc + FIN_T / 2):      # 2 faces
            g = pv.StructuredGrid()
            g.points = np.column_stack([
                np.repeat(XX.ravel(order="F"), 1),
                np.full(XX.size, yv),
                (Z_ROOT + ZZ).ravel(order="F")])
            g.dimensions = [len(xs_d), len(zs), 1]
            g["Temperature_C"] = TT.ravel(order="F")
            detail.append(g)
        # fin top cap
        cap = pv.StructuredGrid()
        Xc, Yc = np.meshgrid(xs_d, [yc - FIN_T / 2, yc + FIN_T / 2], indexing="ij")
        cap.points = np.column_stack([Xc.ravel(order="F"), Yc.ravel(order="F"),
                                      np.full(Xc.size, Z_ROOT + FIN_H)])
        cap.dimensions = [len(xs_d), 2, 1]
        Tcap = fin_profile(xs_d, FIN_H, troot, u_ms, dTair)
        cap["Temperature_C"] = np.repeat(Tcap, 2)
        detail.append(cap)
    # base chunk slab under the detail fins
    base_chunk = pv.Box(bounds=(X0, X0 + xdet, YB0, YB0 + ndet * PITCH,
                                Z_ROOT - 8.0, Z_ROOT))
    base_chunk["Temperature_C"] = np.full(base_chunk.n_points, float(base_T.mean()))
    det_surf = detail.combine()

    pl = pv.Plotter(off_screen=True, window_size=(1500, 1000))
    pl.add_mesh(base_chunk, scalars="Temperature_C", cmap="inferno",
                clim=[cmin, cmax], show_scalar_bar=False)
    pl.add_mesh(det_surf, scalars="Temperature_C", cmap="inferno",
                clim=[cmin, cmax], show_edges=False,
                scalar_bar_args=dict(title="T (deg C)", n_labels=6))
    pl.add_text("DETAIL: 28 of 115 copper fins (0.5 mm thick, 1.0 mm pitch, "
                "42 mm tall) at the inlet corner\nroot ~52 C (base) -> tip "
                "~33 C (near 25 C inlet air) -- the fin conduction gradient",
                font_size=11)
    pl.camera_position = [(X0 - 40, YB0 - 55, Z_ROOT + 70),
                          (X0 + xdet * 0.45, YB0 + ndet * PITCH * 0.45,
                           Z_ROOT + FIN_H * 0.45), (0, 0, 1)]
    png = out_png.with_name(out_png.stem + "_detail" + out_png.suffix)
    pl.screenshot(str(png))
    print("wrote", png)

    # also drop a fin VTU artifact next to the run
    fin_surf.save(str(out_png.with_suffix(".vtu")))
    print("wrote", out_png.with_suffix(".vtu"))


if __name__ == "__main__":
    run = ROOT / "ThermalSimExpansion9/thermal_runs/vc_1000fpm"
    vtu = run / "FINAL_datacenter_400lfm/FINAL_datacenter_400lfm.vtu"
    out = run / "heatsink_with_fins_datacenter_400lfm.png"
    build(vtu, out, u_ms=2.032,
          title=("Optimal vapor-chamber heat sink WITH fin array\n"
                 "data-center airflow 400 LFM (2.03 m/s)  |  fins colored by "
                 "copper fin-conduction profile\nGPU die 72 C -> base 52 C -> "
                 "fin tips ~33-50 C ; air 25 -> %.0f C"
                 % (25 + air_warming(2.032))))
