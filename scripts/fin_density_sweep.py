#!/usr/bin/env python3
"""Fin-density optimization sweep for the 28 mm vapor-chamber + plate-fin sink.

Air-side CFD (Elmer) unit-cell sweep over FIN COUNT at a fixed data-center
approach velocity. The unit cell is ONE fin pitch (fin + gap) with symmetry
planes at the two Y edges, and it INCLUDES the tip-to-shroud clearance above
the fins -- so as the channel narrows the air bypasses over the tips and the
mass flow through the fins drops. That bypass is what makes the effective
heat-sink conductance rise, peak, then fall as fin density increases
(Bejan optimal-spacing behaviour) instead of monotonically saturating.

For each fin count we build a fresh gmsh mesh, convert with ElmerGrid, solve a
steady laminar Navier-Stokes + heat CFD (fixed wetted-wall T = 95 C, inlet
45 C), and extract the sink conductance by the ADVECTED-ENTHALPY balance
(Q_adv = m_dot*cp*(Tout-Tin)), which is conservative and correctly accounts
for bypass. Reported:
    G_eff  = N_fin * Q_adv_pitch / dT           (W/K, whole sink)
    h_top  = G_eff / (L*W)                        (W/m2K, footprint-referenced)

Geometry constraint: TOTAL sink height = 28 mm = 8 mm vapor-chamber base
+ 20 mm fins. Footprint 210 (flow, X) x 115 (span, Y) mm. Fin thickness fixed;
pitch (hence gap and fin count) is the swept variable.

Everything here runs in the .venv world (gmsh module + meshio + numpy;
ElmerGrid/ElmerSolver via subprocess). No FreeCAD needed for the air side.

Usage:
  .venv/bin/python scripts/fin_density_sweep.py bracket        # 3-4 pt feasibility
  .venv/bin/python scripts/fin_density_sweep.py sweep P1 P2..  # pitches in mm
  .venv/bin/python scripts/fin_density_sweep.py one 1.0        # single pitch (mm)
"""
from __future__ import annotations

import glob
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

ROOT = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation"
OUT_ROOT = f"{ROOT}/ThermalSimExpansion9/thermal_runs/vc_1000fpm/fin_density_sweep"
ELMERGRID = "/opt/local/bin/ElmerGrid"
ELMERSOLVER = "/opt/local/bin/ElmerSolver"

# ---- fixed design (SI metres) ------------------------------------------------
W_BASE = 0.115          # span across the fins (Y)
FIN_L = 0.210           # length along the flow (X) = base length
BASE_H = 0.008          # vapor-chamber base thickness
FIN_H = 0.020           # fin height  -> BASE_H + FIN_H = 0.028 m total sink
TOP_CLR = 0.003         # fin-tip -> shroud clearance (bypass path)
FIN_T = 0.0004          # fixed fin thickness (0.4 mm copper plate fin)
K_FIN = 390.0           # copper

# ---- flow / air (match Elmer material card) ---------------------------------
U_INLET = float(os.environ.get("U_INLET_MS", "2.032"))   # 400 LFM data-center
RHO = 1.164
CP = 1007.0
K_AIR = 0.0265
MU = 1.9e-5
DT_WALL = 50.0          # 95 C wall - 45 C inlet

# ---- unit-cell domain padding (match elmer_finned_mesh_1000fpm) -------------
X_UP = 0.030
X_DN = 0.090
EPS = 1e-7

sys.path.insert(0, f"{ROOT}/scripts")

# Air material + BC temperatures (match the repo's Elmer finned CFD cards).
_AIR = dict(rho=RHO, mu=MU, cp=CP, k=K_AIR)
_AMB_K = 318.15         # 45 C inlet
_TWALL_K = 368.15       # 95 C fixed wetted-wall  -> dT = 50 K


def _sif(meshdir, u_ms, ss_iters=40, flow_ss_tol=5.0e-4, flow_relax=0.5):
    """Steady laminar NS + heat, fixed wetted-wall T, symmetry-plane unit cell.

    Same physics as scripts/elmer_finned_sif_1000fpm.sif_steady, but the FLOW
    steady-state coupling tolerance is loosened to 5e-4: the heat pickup (hence
    G_eff) settles within ~8-12 outer iterations to <0.3%, while the far
    downstream wake keeps oscillating at the 1-2e-4 level and would otherwise
    burn iterations to the cap for no meaningful change in the conductance.
    ``flow_relax`` is lowered for very narrow channels (stiff, prone to
    diverge at 0.5).
    """
    u = u_ms
    return f"""! plate-fin unit cell, STEADY forced air {u:.4f} m/s, fixed-wall-T
Header
  Mesh DB "." "{meshdir}"
End
Simulation
  Coordinate System = Cartesian 3D
  Simulation Type = Steady State
  Steady State Max Iterations = {ss_iters}
  Steady State Min Iterations = 3
  Output Intervals(1) = 1
  Post File = "case.vtu"
End
Constants
End
Body 1
  Name = "air"
  Equation = 1
  Material = 1
  Initial Condition = 1
End
Initial Condition 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Pressure = 0.0
  Temperature = {_AMB_K}
End
Material 1
  Name = "air"
  Density = {_AIR['rho']}
  Viscosity = {_AIR['mu']}
  Heat Capacity = {_AIR['cp']}
  Heat Conductivity = {_AIR['k']}
End
Solver 1
  Equation = "Navier-Stokes"
  Procedure = "FlowSolve" "FlowSolver"
  Variable = Flow Solution[Velocity:3 Pressure:1]
  Stabilization Method = Stabilized
  Nonlinear System Max Iterations = 30
  Nonlinear System Convergence Tolerance = 1.0e-5
  Nonlinear System Newton After Iterations = 1000
  Nonlinear System Relaxation Factor = {flow_relax:.2f}
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStabl
  BiCGstabl polynomial degree = 2
  Linear System Preconditioning = ILU1
  Linear System ILUT Tolerance = 1.0e-3
  Linear System Max Iterations = 2000
  Linear System Convergence Tolerance = 1.0e-7
  Linear System Abort Not Converged = False
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = {flow_ss_tol:.1e}
End
Solver 2
  Equation = "Heat Equation"
  Procedure = "HeatSolve" "HeatSolver"
  Variable = Temperature
  Stabilize = True
  Bubbles = False
  Nonlinear System Max Iterations = 1
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStab
  Linear System Preconditioning = ILU1
  Linear System Max Iterations = 2000
  Linear System Convergence Tolerance = 1.0e-8
  Linear System Abort Not Converged = False
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 1.0e-4
End
Solver 3
  Equation = "SaveScalars"
  Procedure = "SaveData" "SaveScalars"
  Filename = "scalars.dat"
  Variable 1 = "Temperature"
  Operator 1 = "diffusive flux"
  Coefficient 1 = "Heat Conductivity"
  Operator 2 = "area"
End
Equation 1
  Name = "air flow + heat"
  Active Solvers(2) = 1 2
  Convection = "Computed"
End
Boundary Condition 1
  Name = "inlet"
  Target Boundaries(1) = 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Temperature = {_AMB_K}
End
Boundary Condition 2
  Name = "outlet"
  Target Boundaries(1) = 2
  Pressure = 0.0
End
Boundary Condition 3
  Name = "symmetry"
  Target Boundaries(1) = 3
  Velocity 2 = 0.0
End
Boundary Condition 4
  Name = "walls"
  Target Boundaries(1) = 4
  Noslip Wall BC = True
End
Boundary Condition 5
  Name = "interface"
  Target Boundaries(1) = 5
  Noslip Wall BC = True
  Temperature = {_TWALL_K}
  Save Scalars = True
End
"""


def n_fins(pitch):
    return max(1, int(round(W_BASE / pitch)))


# ---------------------------------------------------------------- mesh --------
def build_mesh(pitch, out_msh, fin_t=FIN_T, fin_h=FIN_H, base_h=BASE_H,
               clr=TOP_CLR, lc_chan=1.2e-4, lc_far=2.0e-3, dist_max=6.0e-3):
    import gmsh
    gap = pitch - fin_t
    if gap <= 0:
        raise ValueError("fin thicker than pitch")
    L = X_UP + FIN_L + X_DN
    duct_h = base_h + fin_h + clr
    x0 = X_UP
    fin_y0 = 0.5 * (pitch - fin_t)
    blk_top = base_h

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("fincell")
    occ = gmsh.model.occ
    slab = occ.addBox(0, 0, 0, L, pitch, duct_h)
    block = occ.addBox(x0, 0, 0, FIN_L, pitch, base_h)
    fin = occ.addBox(x0, fin_y0, blk_top, FIN_L, fin_t, fin_h)
    air, _ = occ.cut([(3, slab)], [(3, block), (3, fin)])
    occ.synchronize()
    vol_air = air[0][1]

    inlet, outlet, sym, walls, interface = [], [], [], [], []
    for dim, tag in gmsh.model.getEntities(2):
        bx0, by0, bz0, bx1, by1, bz1 = gmsh.model.getBoundingBox(dim, tag)
        if bx1 < EPS + 1e-4 and bx1 < x0 * 0.5:
            inlet.append(tag)
        elif bx0 > L - 1e-4:
            outlet.append(tag)
        elif by1 < 1e-5 or by0 > pitch - 1e-5:
            sym.append(tag)
        elif bz0 > duct_h - 1e-5:
            walls.append(tag)
        elif bz1 < 1e-5:
            walls.append(tag)
        else:
            interface.append(tag)

    gmsh.model.addPhysicalGroup(3, [vol_air], 1)
    gmsh.model.addPhysicalGroup(2, inlet, 1)
    gmsh.model.addPhysicalGroup(2, outlet, 2)
    gmsh.model.addPhysicalGroup(2, sym, 3)
    gmsh.model.addPhysicalGroup(2, walls, 4)
    gmsh.model.addPhysicalGroup(2, interface, 5)

    fld = gmsh.model.mesh.field
    fld.add("Distance", 1)
    fld.setNumbers(1, "SurfacesList", interface)
    fld.add("Threshold", 2)
    fld.setNumber(2, "InField", 1)
    fld.setNumber(2, "SizeMin", lc_chan)
    fld.setNumber(2, "SizeMax", lc_far)
    fld.setNumber(2, "DistMin", 0.0)
    fld.setNumber(2, "DistMax", dist_max)
    fld.setAsBackgroundMesh(2)
    gmsh.option.setNumber("Mesh.MeshSizeMin", lc_chan)
    gmsh.option.setNumber("Mesh.MeshSizeMax", lc_far)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.model.mesh.generate(3)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.write(out_msh)
    ne = sum(len(t) for t in gmsh.model.mesh.getElements(3)[1])
    gmsh.finalize()
    return dict(gap=gap, duct_h=duct_h, n_elem_3d=ne)


# ---------------------------------------------------------------- solve -------
def run_elmer(casedir, ss_iters=40, flow_relax=0.5):
    subprocess.run([ELMERGRID, "14", "2", "m.msh", "-out", "mesh"],
                   cwd=casedir, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(f"{casedir}/case.sif", "w") as f:
        f.write(_sif("mesh", U_INLET, ss_iters, flow_relax=flow_relax))
    with open(f"{casedir}/ELMERSOLVER_STARTINFO", "w") as f:
        f.write("case.sif\n")
    with open(f"{casedir}/elmer.log", "w") as log:
        subprocess.run([ELMERSOLVER, "case.sif"], cwd=casedir, check=True,
                       stdout=log, stderr=subprocess.STDOUT)


# ---------------------------------------------------------------- post --------
def _tri_area_cen(pts, tris):
    p0, p1, p2 = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    return 0.5 * np.linalg.norm(n, axis=1)


def _plane(pts, tris, V, T, area):
    ux = V[:, 0][tris].mean(axis=1)
    Tf = T[tris].mean(axis=1)
    mdot = np.sum(RHO * ux * area)
    denom = np.sum(RHO * np.abs(ux) * area)
    Tb = np.sum(RHO * np.abs(ux) * area * Tf) / denom if denom else np.nan
    return mdot, Tb, area.sum()


def post(casedir, pitch):
    import meshio
    Nf = n_fins(pitch)
    a_top = FIN_L * W_BASE
    res = dict(pitch_mm=pitch * 1e3, gap_mm=(pitch - FIN_T) * 1e3, n_fins=Nf,
               fin_density_per_cm=10.0 / (pitch * 1e3), u_ms=U_INLET)

    # wall diffusive flux (secondary; known to under-read)
    sc = f"{casedir}/scalars.dat"
    if os.path.exists(sc):
        rows = []
        for ln in open(sc):
            ln = ln.strip()
            if ln and not ln.startswith(("!", "%")):
                try:
                    rows.append([float(x) for x in ln.split()])
                except ValueError:
                    pass
        if rows:
            d = np.array(rows)
            tail = max(1, len(d) // 4)
            res["Q_wall_pitch"] = float(np.abs(d[:, 0])[-tail:].mean())

    vtus = sorted(glob.glob(f"{casedir}/case*.vtu")) or \
        sorted(glob.glob(f"{casedir}/mesh/case*.vtu"))
    if not vtus:
        raise SystemExit(f"no VTU in {casedir}")
    m = meshio.read(vtus[-1])
    pts = m.points
    pd = m.point_data
    vkey = next(k for k in pd if "veloc" in k.lower())
    tkey = next(k for k in pd if "temp" in k.lower())
    V = np.asarray(pd[vkey], float)
    if V.ndim == 1:
        V = V.reshape(-1, 3)
    T = np.asarray(pd[tkey], float).ravel()

    tri_b, tag_b = [], []
    gid = m.cell_data.get("GeometryIds")
    for i, c in enumerate(m.cells):
        if c.type == "triangle":
            tri_b.append(c.data)
            tag_b.append(gid[i] if gid is not None else
                         np.zeros(len(c.data), int))
    tris = np.vstack(tri_b)
    tag = np.concatenate(tag_b)
    area = _tri_area_cen(pts, tris)
    xin, xout = tag == 101, tag == 102
    md_in, Tb_in, a_in = _plane(pts, tris[xin], V, T, area[xin])
    md_out, Tb_out, a_out = _plane(pts, tris[xout], V, T, area[xout])
    mdot = 0.5 * (md_in + md_out)
    Q_adv = mdot * CP * (Tb_out - Tb_in)      # W per pitch (enthalpy, primary)
    mass_err = (md_out - md_in) / md_in * 100.0

    G_eff = Nf * Q_adv / DT_WALL
    h_top = G_eff / a_top
    # airflow ceiling: mass flow through the WHOLE unit-cell frontal area
    duct_h = BASE_H + FIN_H + TOP_CLR
    mdot_ceil = RHO * U_INLET * pitch * duct_h
    Qmax_pitch = mdot_ceil * CP * DT_WALL

    res.update(Q_adv_pitch=float(Q_adv), mdot_pitch=float(mdot),
               air_warming_K=float(Tb_out - Tb_in), mass_err_pct=float(mass_err),
               G_eff=float(G_eff), h_top_equiv=float(h_top),
               Q_total=float(Nf * Q_adv), ceiling_frac=float(Q_adv / Qmax_pitch),
               Tmax_air_C=float(T.max() - 273.15), Umax=float(
                   np.linalg.norm(V, axis=1).max()),
               finite=bool(np.isfinite(T).all()))
    return res


# ---------------------------------------------------------------- driver ------
def run_one(pitch, tag=None, lc_chan=None, lc_far=2.0e-3, dist_max=None,
            ss_iters=40, verbose=True):
    tag = tag or ("p%03d" % round(pitch * 1e4))   # e.g. 1.0mm -> p010
    # Consistent gap-proportional meshing across the whole sweep:
    #   near-wall cell = gap/8 (clip 30..150 um)  -> resolves the channel BL and
    #     keeps tight channels from under-resolving (which diverges the flow).
    #   fine band = gap (clip 1..3 mm)            -> covers the channel + a margin
    #     but does NOT over-refine the open duct on wide pitches.
    gap = pitch - FIN_T
    # very narrow channels are stiff: resolve finer (gap/12) and relax the flow
    # solver harder (0.3) so the nonlinear Picard iteration doesn't diverge.
    tight = gap < 5.0e-4
    flow_relax = 0.30 if tight else 0.5
    if tight and ss_iters < 60:
        ss_iters = 60
    if lc_chan is None:
        div = 12.0 if tight else 8.0
        lc_chan = min(1.5e-4, max(1.8e-5, gap / div))
    if dist_max is None:
        dist_max = min(3.0e-3, max(1.0e-3, gap))
    casedir = f"{OUT_ROOT}/cfd/{tag}"
    os.makedirs(casedir, exist_ok=True)
    for f in glob.glob(f"{casedir}/*"):
        if os.path.isfile(f):
            os.remove(f)
    t0 = time.time()
    meshinfo = build_mesh(pitch, f"{casedir}/m.msh", lc_chan=lc_chan,
                          lc_far=lc_far, dist_max=dist_max)
    run_elmer(casedir, ss_iters=ss_iters, flow_relax=flow_relax)
    r = post(casedir, pitch)
    r["n_elem_3d"] = meshinfo["n_elem_3d"]
    r["wall_time_s"] = round(time.time() - t0, 1)
    r["tag"] = tag
    with open(f"{casedir}/result.json", "w") as f:
        json.dump(r, f, indent=2)
    if verbose:
        print("  [%s] Nf=%3d pitch=%.2f gap=%.2f | Geff=%6.2f W/K  h_top=%5.0f "
              "| Qtot=%5.0f W air+%4.1fK ceil=%.2f mass%+.2f%% | %dk el %.0fs"
              % (tag, r["n_fins"], r["pitch_mm"], r["gap_mm"], r["G_eff"],
                 r["h_top_equiv"], r["Q_total"], r["air_warming_K"],
                 r["ceiling_frac"], r["mass_err_pct"], r["n_elem_3d"] / 1000,
                 r["wall_time_s"]))
    return r


def sweep(pitches, **kw):
    os.makedirs(f"{OUT_ROOT}/cfd", exist_ok=True)
    results = []
    for p in pitches:
        results.append(run_one(p, **kw))
    results.sort(key=lambda r: r["n_fins"])
    with open(f"{OUT_ROOT}/sweep_results.json", "w") as f:
        json.dump(results, f, indent=2)
    peak = max(results, key=lambda r: r["G_eff"])
    print("\n  PEAK so far: Nf=%d pitch=%.2fmm gap=%.2fmm Geff=%.2f W/K h_top=%.0f"
          % (peak["n_fins"], peak["pitch_mm"], peak["gap_mm"], peak["G_eff"],
             peak["h_top_equiv"]))
    return results


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "bracket"
    print("U_inlet = %.3f m/s (%.0f LFM) | sink 28mm = %dmm base + %dmm fins | "
          "fin_t=%.1fmm k_fin=%d" % (U_INLET, U_INLET / (0.3048 / 60), BASE_H * 1e3,
                                     FIN_H * 1e3, FIN_T * 1e3, K_FIN))
    if mode == "one":
        run_one(float(sys.argv[2]) / 1e3)
    elif mode == "bracket":
        sweep([0.0020, 0.0010, 0.0006])
    elif mode == "sweep":
        sweep([float(x) / 1e3 for x in sys.argv[2:]])
    else:
        raise SystemExit("modes: one <pitch_mm> | bracket | sweep <pitch_mm..>")
