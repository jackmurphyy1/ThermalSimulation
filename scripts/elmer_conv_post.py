#!/usr/bin/env python3
"""Post-process the Elmer forced-air convection run -> effective air-side h.

Reads scalars.dat (SaveScalars) from the fixed-wall-T transient run:
  col1 = diffusive heat flux Q integrated over the block wetted surface (W)
  col4 = wetted area A (m^2)
Time-averages the quasi-steady tail -> h = |Q| / (A * dT).

Also opens case.vtu to sanity-check the flow (max speed, air outlet heating)
and reports the comparison against the CalculiX assumed film h = 1200.
"""
import sys
import numpy as np

DT_WALL = 50.0          # T_wall - T_inlet used in the sif (348.15 - 298.15)
A_TOP_M2 = 0.210 * 0.080      # CalculiX film is applied on the block TOP only
H_ASSUMED = 1200.0            # CalculiX top-film coefficient
U_INLET = 5.0 * 0.44704


def load_scalars(path):
    rows = []
    with open(path) as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln.startswith("!"):
                continue
            parts = ln.split()
            try:
                rows.append([float(x) for x in parts])
            except ValueError:
                continue
    return np.array(rows)


def main(rundir="."):
    d = load_scalars(f"{rundir}/scalars.dat")
    Q = np.abs(d[:, 0])          # |diffusive flux| over interface, W
    A = d[:, 3]                  # wetted area, m^2
    n = len(Q)
    tail = max(1, n // 4)        # average the last quarter (quasi-steady)
    Qbar = Q[-tail:].mean()
    Qstd = Q[-tail:].std()
    Aw = A[-1]

    h_wet = Qbar / (Aw * DT_WALL)               # h over full wetted area
    hA = Qbar / DT_WALL                         # conductance to air, W/K
    hA_assumed = H_ASSUMED * A_TOP_M2           # CalculiX assumed conductance
    # h referenced to the TOP-only area (apples-to-apples with the CalculiX film)
    h_top_equiv = hA / A_TOP_M2

    print("=" * 66)
    print(" ELMER 5 mph FORCED-AIR CONVECTION  (fixed-wall-T, air-side h)")
    print("=" * 66)
    print(f" timesteps solved         : {n}   (tail-averaged last {tail})")
    print(f" inlet velocity           : {U_INLET:.3f} m/s (5.0 mph)")
    print(f" wetted area A            : {Aw*1e4:.1f} cm^2 ({Aw:.6f} m^2)")
    print(f" wall-air dT              : {DT_WALL:.1f} K")
    print(f" Q (interface, mean+/-sd) : {Qbar:.2f} +/- {Qstd:.2f} W")
    print("-" * 66)
    print(f" h over WETTED area       : {h_wet:6.2f} W/m^2K")
    print(f" conductance hA (to air)  : {hA:6.3f} W/K")
    print(f" h referenced to TOP area : {h_top_equiv:6.2f} W/m^2K"
          f"   (top = {A_TOP_M2*1e4:.0f} cm^2)")
    print("-" * 66)
    print(f" CalculiX ASSUMED film    : h={H_ASSUMED:.0f} W/m^2K on top"
          f" -> hA={hA_assumed:.2f} W/K")
    print(f" ratio  h_assumed / h_cfd : {H_ASSUMED / h_top_equiv:6.1f} x"
          f"   (assumed hA / cfd hA = {hA_assumed/hA:.1f} x)")
    print("=" * 66)

    # ---- flow sanity check from the final vtu ----
    try:
        import glob
        import meshio
        vtus = sorted(glob.glob(f"{rundir}/case*.vtu"))
        if vtus:
            m = meshio.read(vtus[-1])
            pd = m.point_data
            vkey = next((k for k in pd if "veloc" in k.lower()), None)
            tkey = next((k for k in pd if "temp" in k.lower()), None)
            if vkey is not None:
                V = pd[vkey]
                spd = np.linalg.norm(V, axis=1)
                print(f" FLOW CHECK  max|U|={spd.max():.2f} m/s  "
                      f"mean|U|={spd.mean():.2f} m/s "
                      f"(inlet {U_INLET:.2f}) [{vkey}]")
            if tkey is not None:
                T = pd[tkey]
                print(f" TEMP CHECK  Tmin={T.min()-273.15:.2f} C  "
                      f"Tmax={T.max()-273.15:.2f} C [{tkey}]")
    except Exception as e:
        print(f" (vtu flow check skipped: {e})")

    return dict(n=n, Q=Qbar, Qstd=Qstd, A=Aw, dT=DT_WALL,
                h_wetted=h_wet, hA=hA, h_top_equiv=h_top_equiv,
                h_assumed=H_ASSUMED, hA_assumed=hA_assumed)


if __name__ == "__main__":
    rundir = sys.argv[1] if len(sys.argv) > 1 else "."
    res = main(rundir)
    import json
    with open(f"{rundir}/h_result.json", "w") as f:
        json.dump({k: (float(v) if isinstance(v, (int, float, np.floating))
                       else v) for k, v in res.items()}, f, indent=2)
    print(" wrote", f"{rundir}/h_result.json")
