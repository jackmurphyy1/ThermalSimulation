#!/usr/bin/env python3
"""Post-process the OPTIMIZED finned-heatsink unit-cell Elmer run at 1000 ft/min.

Reads scalars.dat (SaveScalars, fixed-wall-T transient):
  col1 = diffusive heat flux Q integrated over the fin/base wetted surface (W)
  col4 = wetted area A of ONE pitch (m^2)
The unit cell is ONE fin pitch (1.0 mm). The 115 mm-wide base = exactly N_FIN=115
pitches, so total sink Q = 115 * Q_pitch and G_eff = Q_total / dT.

Then opens the final case*.vtu for the VALIDATION GATE: inlet/outlet mass balance
and an advected-enthalpy energy balance Q_adv = m_dot*cp*(Tout-Tin) vs Q_wall, plus
channel velocity and air warming down the 210 mm channel. Compares the CFD G_eff /
h_top_equiv against the analytical finned_h_model prediction that fed CalculiX.
"""
import sys
import glob
import json
import numpy as np

# --- geometry / flow constants (match elmer_finned_mesh_1000fpm.py + sif) ---
N_FIN = 115                   # 115 mm base width / 1.0 mm pitch
PITCH = 0.0010
FIN_T = 0.0005
GAP = 0.0005
DUCT_H = 0.053                # base 8 + fin 42 + clr 3
BLK_H = 0.008
FIN_H = 0.042
FIN_TOP = BLK_H + FIN_H       # 0.050
X_UP = 0.030
FIN_L = 0.210
L = X_UP + FIN_L + 0.090      # 0.330
DT_WALL = 50.0                # 348.15 - 298.15
A_TOP_M2 = 0.210 * 0.115      # base footprint (CalculiX top film area) = 0.02415

# air props (match sif Material 1)
RHO = 1.164
CP = 1007.0
K_AIR = 0.0265
MU = 1.9e-5
import os as _os
U_INLET = float(_os.environ.get("U_INLET_MS", "5.08"))  # m/s (set via env)

# analytic parallel-plate reference
NU_FD = 7.54                  # fully developed, constant-Tw parallel plates

# analytical finned_h_model prediction for W115H42p10 (fed CalculiX)
ANALYTIC_GEFF = 25.42         # W/K
ANALYTIC_HTOP = 1053.0        # W/m^2K


def load_scalars(path):
    rows = []
    with open(path) as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln.startswith("!") or ln.startswith("%"):
                continue
            try:
                rows.append([float(x) for x in ln.split()])
            except ValueError:
                continue
    return np.array(rows)


def tri_areas_centroids(pts, tris):
    p0 = pts[tris[:, 0]]
    p1 = pts[tris[:, 1]]
    p2 = pts[tris[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    area = 0.5 * np.linalg.norm(n, axis=1)
    cen = (p0 + p1 + p2) / 3.0
    return area, cen


def plane_flux(pts, tris, V, T, area):
    ux = V[:, 0]
    ux_f = ux[tris].mean(axis=1)
    T_f = T[tris].mean(axis=1)
    mdot = np.sum(RHO * ux_f * area)                 # kg/s (signed, +x)
    enth = np.sum(RHO * CP * ux_f * T_f * area)      # W    (signed, +x)
    denom = np.sum(RHO * np.abs(ux_f) * area)
    Tbulk = np.sum(RHO * np.abs(ux_f) * area * T_f) / denom if denom else np.nan
    return mdot, enth, Tbulk, ux_f, area


def main(rundir="."):
    # ---------- 1) converged Q from SaveScalars ----------
    d = load_scalars(f"{rundir}/scalars.dat")
    if d.size == 0:
        raise SystemExit("no scalars file found")
    Q = np.abs(d[:, 0])
    A = d[:, 3]
    n = len(Q)
    tail = max(1, n // 4)
    Q_pitch = Q[-tail:].mean()
    Q_pitch_sd = Q[-tail:].std()
    A_pitch = A[-1]

    Q_total = N_FIN * Q_pitch
    A_wet_total = N_FIN * A_pitch
    h_wet = Q_total / (A_wet_total * DT_WALL)
    h_top = Q_total / (A_TOP_M2 * DT_WALL)
    hA_total = Q_total / DT_WALL

    # ---------- 2) air heat-capacity ceiling ----------
    A_inlet_pitch = PITCH * DUCT_H
    mdot_pitch = RHO * U_INLET * A_inlet_pitch
    Qmax_pitch = mdot_pitch * CP * DT_WALL
    Qmax_total = N_FIN * Qmax_pitch
    ceil_frac = Q_pitch / Qmax_pitch

    # ---------- 3) analytic local h (parallel-plate) ----------
    s = GAP
    Dh = 2.0 * s * FIN_H / (s + FIN_H)      # rectangular duct Dh (~2s)
    h_local_fd = NU_FD * K_AIR / Dh
    Re_Dh = RHO * (U_INLET * PITCH / s) * Dh / MU   # V_ch = U*pitch/gap

    print("=" * 74)
    print(" OPTIMIZED FINNED HEAT-SINK UNIT CELL  1000 ft/min (5.08 m/s)")
    print("   fixed-wall-T, real 0.5mm/1.0mm/42mm copper fin geometry")
    print("=" * 74)
    print(f" scalars                 : {n} steps, tail {tail}")
    print(f" Q per pitch  (mean+-sd) : {Q_pitch:.4f} +/- {Q_pitch_sd:.4f} W")
    print(f" wetted area / pitch     : {A_pitch*1e4:.3f} cm^2")
    print(f" N_fin                   : {N_FIN}")
    print("-" * 74)
    print(f" TOTAL sink Q            : {Q_total:.1f} W   (= 115 x {Q_pitch:.3f})")
    print(f" total wetted area       : {A_wet_total:.4f} m^2 "
          f"({A_wet_total/A_TOP_M2:.1f}x the {A_TOP_M2*1e4:.0f} cm^2 footprint)")
    print(f" h over WETTED area      : {h_wet:7.2f} W/m^2K")
    print(f" h referenced to TOP     : {h_top:7.1f} W/m^2K   (footprint-equiv)")
    print(f" conductance G_eff = hA  : {hA_total:7.3f} W/K")
    print("-" * 74)
    print(" AIR HEAT-CAPACITY CEILING (m_dot*cp*dT):")
    print(f"   per pitch  Qmax       : {Qmax_pitch:.3f} W   -> using "
          f"{ceil_frac*100:.1f}% of ceiling")
    print(f"   total      Qmax       : {Qmax_total:.1f} W")
    ok_ceil = "OK (<=100%)" if ceil_frac <= 1.0 else "VIOLATION (>100%!)"
    print(f"   ceiling check         : {ok_ceil}")
    print("-" * 74)
    print(" COMPARE vs analytical finned_h_model (fed CalculiX):")
    dgeff = (hA_total - ANALYTIC_GEFF) / ANALYTIC_GEFF * 100.0
    dhtop = (h_top - ANALYTIC_HTOP) / ANALYTIC_HTOP * 100.0
    print(f"   G_eff  CFD {hA_total:6.2f} vs analytic {ANALYTIC_GEFF:6.2f} W/K"
          f"  -> {dgeff:+.1f} %")
    print(f"   h_top  CFD {h_top:6.0f} vs analytic {ANALYTIC_HTOP:6.0f} W/m2K"
          f"  -> {dhtop:+.1f} %")
    print("-" * 74)
    print(" ANALYTIC parallel-plate reference:")
    print(f"   Dh~2s                 : {Dh*1e3:.3f} mm")
    print(f"   Re_Dh (V_ch=U*p/s)    : {Re_Dh:.0f}  "
          f"({'laminar' if Re_Dh < 2300 else 'turbulent'})")
    print(f"   h_local (Nu=7.54)     : {h_local_fd:.1f} W/m^2K  (local)")
    print("=" * 74)

    out = dict(velocity_ms=U_INLET, n_steps=n, Q_pitch=Q_pitch,
               Q_pitch_sd=Q_pitch_sd, A_pitch=A_pitch, N_fin=N_FIN,
               Q_total=Q_total, A_wet_total=A_wet_total, h_wetted=h_wet,
               h_top_equiv=h_top, G_eff=hA_total, Qmax_pitch=Qmax_pitch,
               Qmax_total=Qmax_total, ceiling_fraction=ceil_frac, Dh=Dh,
               Re_Dh=Re_Dh, h_local_paraplate=h_local_fd, dT=DT_WALL,
               A_top=A_TOP_M2, analytic_Geff=ANALYTIC_GEFF,
               analytic_htop=ANALYTIC_HTOP, Geff_err_pct=dgeff,
               htop_err_pct=dhtop)

    # ---------- 4) VTU validation gate ----------
    vtus = sorted(glob.glob(f"{rundir}/case*.vtu")) or \
        sorted(glob.glob(f"{rundir}/mesh/case*.vtu"))
    if not vtus:
        print(" (no VTU found -> skipping mass/energy-balance gate)")
        return out
    try:
        import meshio
    except Exception as e:
        print(f" (meshio missing -> skip gate: {e})")
        return out

    m = meshio.read(vtus[-1])
    pts = m.points
    pd = m.point_data
    vkey = next((k for k in pd if "veloc" in k.lower()), None)
    tkey = next((k for k in pd if "temp" in k.lower()), None)
    V = np.asarray(pd[vkey], float)
    if V.ndim == 1:
        V = V.reshape(-1, 3)
    T = np.asarray(pd[tkey], float).ravel()
    spd = np.linalg.norm(V, axis=1)

    tri_blocks, tag_blocks = [], []
    gid = m.cell_data.get("GeometryIds")
    for i, c in enumerate(m.cells):
        if c.type == "triangle":
            tri_blocks.append(c.data)
            tag_blocks.append(gid[i] if gid is not None else
                              np.zeros(len(c.data), int))
    tris = np.vstack(tri_blocks) if tri_blocks else None
    tritag = np.concatenate(tag_blocks) if tri_blocks else None

    print()
    print(" VALIDATION GATE (from %s):" % vtus[-1].split("/")[-1])
    print(f"   flow: max|U|={spd.max():.2f} m/s  (inlet {U_INLET:.2f}, "
          f"accel {spd.max()/U_INLET:.1f}x)  [{vkey}]")
    print(f"   temp: {T.min()-273.15:.2f}..{T.max()-273.15:.2f} C  "
          f"finite={np.isfinite(T).all()}")

    if tris is not None:
        area, cen = tri_areas_centroids(pts, tris)
        xin = tritag == 101           # inlet plane (tag)
        xout = tritag == 102          # outlet plane (tag)
        if xin.any() and xout.any():
            md_in, H_in, Tb_in, _, a_in = plane_flux(pts, tris[xin], V, T, area[xin])
            md_out, H_out, Tb_out, _, a_out = plane_flux(pts, tris[xout], V, T, area[xout])
            mdot = 0.5 * (md_in + md_out)
            Q_adv = mdot * CP * (Tb_out - Tb_in)
            mass_err = (md_out - md_in) / md_in * 100.0
            eb_err = (Q_adv - Q_pitch) / Q_pitch * 100.0
            print("   ---- inlet / outlet planes (per pitch) ----")
            print(f"   inlet  area={a_in.sum()*1e4:.3f} cm^2  m_dot={md_in*1e3:.4f} g/s"
                  f"  Tbulk={Tb_in-273.15:.2f} C")
            print(f"   outlet area={a_out.sum()*1e4:.3f} cm^2  m_dot={md_out*1e3:.4f} g/s"
                  f"  Tbulk={Tb_out-273.15:.2f} C")
            print(f"   air warming  Tout-Tin = {Tb_out-Tb_in:.2f} K")
            print(f"   MASS  balance: (out-in)/in = {mass_err:+.2f} %")
            print(f"   ENERGY balance: Q_adv={Q_adv:.3f} W vs Q_wall={Q_pitch:.3f} W"
                  f"  -> {eb_err:+.1f} %")
            out.update(mdot_in=md_in, mdot_out=md_out, Tbulk_in=Tb_in,
                       Tbulk_out=Tb_out, air_warming=Tb_out - Tb_in,
                       Q_adv=Q_adv, mass_err_pct=mass_err, energy_err_pct=eb_err)
        else:
            print("   (could not isolate inlet/outlet triangles by geometry)")

    return out


if __name__ == "__main__":
    rundir = sys.argv[1] if len(sys.argv) > 1 else "."
    res = main(rundir)
    with open(f"{rundir}/finned_h_result_1000fpm.json", "w") as f:
        json.dump({k: (float(v) if isinstance(v, (int, float, np.floating)) else v)
                   for k, v in res.items()}, f, indent=2)
    print("\n wrote", f"{rundir}/finned_h_result_1000fpm.json")
