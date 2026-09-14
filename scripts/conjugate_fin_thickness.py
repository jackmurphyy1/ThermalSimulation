#!/usr/bin/env python3
"""Fin-THICKNESS study via CONJUGATE heat transfer (solid fin + air).

The fin-density and base-thickness sweeps held the wetted fin surface at a fixed
temperature -- i.e. they assumed a PERFECT fin (efficiency = 1) and only saw the
flow-side effect of geometry. Fin THICKNESS, though, mostly acts through FIN
EFFICIENCY: a thin fin has little conduction cross-section, so its tip runs cold
and stops pulling heat; a thick fin conducts to the tip (higher efficiency) but
narrows the air channel (more bypass) and wastes metal.

To capture that correctly we solve CONDUCTION INSIDE THE COPPER FIN coupled to
the forced-air convection (conjugate CHT):
  * one-pitch unit cell, symmetry planes at both Y edges, tip-to-shroud
    clearance included (bypass);
  * the fin is a MESHED copper solid (k=390) standing on the floor; the floor
    under the fin is held at the vapor-chamber interface temperature (75 C);
  * air enters at 25 C; Navier-Stokes + heat in the air, conduction in the fin,
    coupled at the (internal, conformal) fin/air interface.
The heat actually carried away = enthalpy rise of the air (m_dot*cp*dT) now
reflects the REAL fin efficiency.

For each thickness we ALSO run the isothermal-fin case (fin held at 75 C, the
old assumption) to get the ideal conductance, so the measured fin efficiency
  eta_cfd = G_conjugate / G_isothermal
can be compared to the analytical plate-fin value
  eta = tanh(m*Lc)/(m*Lc),  m = sqrt(2*h_c/(k*t)),  Lc = fin_h + t/2.
Then h_top(conjugate) feeds the CalculiX stack for GPU/FPGA junction temps.

Fixed pitch = 2.0 mm (the 58-fin optimum); everything runs in the .venv world.

Usage:
  .venv/bin/python scripts/conjugate_fin_thickness.py one 0.4   # single t (mm)
  .venv/bin/python scripts/conjugate_fin_thickness.py sweep 0.2 0.4 0.8 1.2
  .venv/bin/python scripts/conjugate_fin_thickness.py plot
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
sys.path.insert(0, f"{ROOT}/scripts")
import fin_density_sweep as S              # constants + helpers + ElmerGrid/Solver

# Airflow is configurable via SWEEP_LFM (default 400 LFM data-center). It drives
# BOTH the conjugate and the isothermal CFD sides (S.run_elmer / S.post read the
# module global S.U_INLET). 400 LFM keeps the ORIGINAL folder for back-compat;
# other speeds route to a suffixed folder so nothing is overwritten.
LFM = float(os.environ.get("SWEEP_LFM", "400"))
LFM_TO_MS = 0.00508
S.U_INLET = LFM * LFM_TO_MS
_LFM_SUFFIX = "" if abs(LFM - 400.0) < 1e-6 else "_%dlfm" % round(LFM)

OUT = (f"{ROOT}/ThermalSimExpansion9/thermal_runs/vc_1000fpm/"
       f"fin_thickness_sweep{_LFM_SUFFIX}")
AGG = f"{OUT}/fin_thickness_summary.json"

PITCH = 2.0e-3          # 58-fin optimum pitch (fixed)
FIN_H = S.FIN_H         # 20 mm fins (8 mm base optimum)
BASE_H = S.BASE_H       # 8 mm vapor-chamber base (kept -> matches validated geom)
K_CU = S.K_FIN          # 390 W/mK
L = S.X_UP + S.FIN_L + S.X_DN
DUCT_H = BASE_H + FIN_H + S.TOP_CLR
A_TOP = S.FIN_L * S.W_BASE     # footprint for h_top reference


# ----------------------------------------------------------------- mesh -------
def build_conjugate_mesh(t, out_msh):
    """Unit cell matching the validated fin-density geometry (8 mm base block +
    20 mm fin + 3 mm tip clearance), but the FIN is a MESHED copper solid so
    conduction inside it is solved (conjugate). The base block is cut out and
    its exposed surfaces are held at the vapor-chamber temperature (the base is
    ~isothermal, spread ~1.4 K); the fin root is held at that temperature too,
    and heat conducts up the fin and convects into the air. The fin side/top
    faces are INTERNAL conjugate boundaries -- tagged so we can impose no-slip
    for the flow while leaving the temperature continuous."""
    import gmsh
    gap = PITCH - t
    if gap <= 1e-4:
        raise ValueError("fin too thick for this pitch")
    x0 = S.X_UP
    y0 = 0.5 * (PITCH - t)
    blk_top = BASE_H
    lc_fin = t / 4.0
    lc_chan = min(1.5e-4, max(2.0e-5, min(gap / 8.0, lc_fin)))
    dist_max = min(3.0e-3, max(1.0e-3, gap))

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("finT")
    occ = gmsh.model.occ
    slab = occ.addBox(0, 0, 0, L, PITCH, DUCT_H)
    block = occ.addBox(x0, 0, 0, S.FIN_L, PITCH, BASE_H)      # base (cut out)
    fin = occ.addBox(x0, y0, blk_top, S.FIN_L, t, FIN_H)      # fin (meshed)
    air0, _ = occ.cut([(3, slab)], [(3, block)], removeTool=True)
    frag, _ = occ.fragment(air0, [(3, fin)])
    occ.synchronize()

    vol_air = vol_fin = None
    for dim, tag in frag:
        if dim != 3:
            continue
        bb = gmsh.model.getBoundingBox(3, tag)
        if bb[5] > DUCT_H - 1e-6:          # reaches the shroud -> air
            vol_air = tag
        else:                               # tops out at base_h+fin_h -> fin
            vol_fin = tag
    if vol_air is None or vol_fin is None:
        raise RuntimeError("could not identify air/fin volumes")

    inlet, outlet, sym, walls, heated, iface = [], [], [], [], [], []
    for dim, tag in gmsh.model.getEntities(2):
        bx0, by0, bz0, bx1, by1, bz1 = gmsh.model.getBoundingBox(dim, tag)
        if bx1 < S.EPS + 1e-4 and bx1 < x0 * 0.5:
            inlet.append(tag)
        elif bx0 > L - 1e-4:
            outlet.append(tag)
        elif by1 < 1e-5 or by0 > PITCH - 1e-5:
            sym.append(tag)
        elif bz0 > DUCT_H - 1e-5:
            walls.append(tag)                       # top shroud
        elif bz1 < 1e-5:
            walls.append(tag)                       # duct floor (up/downstream)
        elif bz0 > blk_top - 1e-5 and bz1 > blk_top + 1e-5:
            iface.append(tag)                       # fin sides + top (conjugate)
        else:
            heated.append(tag)      # base top + base sides + fin root -> T_wall

    gmsh.model.addPhysicalGroup(3, [vol_air], 1)
    gmsh.model.addPhysicalGroup(3, [vol_fin], 2)
    gmsh.model.addPhysicalGroup(2, inlet, 1)
    gmsh.model.addPhysicalGroup(2, outlet, 2)
    gmsh.model.addPhysicalGroup(2, sym, 3)
    gmsh.model.addPhysicalGroup(2, walls, 4)
    gmsh.model.addPhysicalGroup(2, heated, 5)
    gmsh.model.addPhysicalGroup(2, iface, 6)

    fld = gmsh.model.mesh.field
    fld.add("Distance", 1)
    fld.setNumbers(1, "SurfacesList", iface + heated)
    fld.add("Threshold", 2)
    fld.setNumber(2, "InField", 1)
    fld.setNumber(2, "SizeMin", lc_chan)
    fld.setNumber(2, "SizeMax", 2.0e-3)
    fld.setNumber(2, "DistMin", 0.0)
    fld.setNumber(2, "DistMax", dist_max)
    fld.setAsBackgroundMesh(2)
    gmsh.option.setNumber("Mesh.MeshSizeMin", lc_chan)
    gmsh.option.setNumber("Mesh.MeshSizeMax", 2.0e-3)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.model.mesh.generate(3)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.write(out_msh)
    ne = sum(len(x) for x in gmsh.model.mesh.getElements(3)[1])
    gmsh.finalize()
    return dict(gap=gap, n_elem_3d=ne, lc_chan=lc_chan)


# ----------------------------------------------------------------- SIF --------
def sif_conjugate(u):
    return f"""! conjugate plate-fin unit cell: copper fin + forced air
Header
  Mesh DB "." "mesh"
End
Simulation
  Coordinate System = Cartesian 3D
  Simulation Type = Steady State
  Steady State Max Iterations = 40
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
Body 2
  Name = "fin"
  Equation = 2
  Material = 2
End
Initial Condition 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Pressure = 0.0
  Temperature = {S._AMB_K}
End
Material 1
  Name = "air"
  Density = {S.RHO}
  Viscosity = {S.MU}
  Heat Capacity = {S.CP}
  Heat Conductivity = {S.K_AIR}
End
Material 2
  Name = "copper"
  Density = 8960.0
  Heat Capacity = 385.0
  Heat Conductivity = {K_CU}
End
Solver 1
  Equation = "Navier-Stokes"
  Procedure = "FlowSolve" "FlowSolver"
  Variable = Flow Solution[Velocity:3 Pressure:1]
  Stabilization Method = Stabilized
  Nonlinear System Max Iterations = 30
  Nonlinear System Convergence Tolerance = 1.0e-5
  Nonlinear System Newton After Iterations = 1000
  Nonlinear System Relaxation Factor = 0.5
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStabl
  BiCGstabl polynomial degree = 2
  Linear System Preconditioning = ILU1
  Linear System ILUT Tolerance = 1.0e-3
  Linear System Max Iterations = 2000
  Linear System Convergence Tolerance = 1.0e-7
  Linear System Abort Not Converged = False
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 5.0e-4
End
Solver 2
  Equation = "Heat Equation"
  Procedure = "HeatSolve" "HeatSolver"
  Variable = Temperature
  Stabilize = True
  Bubbles = False
  Nonlinear System Max Iterations = 1
  Linear System Solver = Direct
  Linear System Direct Method = UMFPACK
  Steady State Convergence Tolerance = 1.0e-4
End
Equation 1
  Name = "air flow + heat"
  Active Solvers(2) = 1 2
  Convection = "Computed"
End
Equation 2
  Name = "fin conduction"
  Active Solvers(1) = 2
  Convection = "None"
End
Boundary Condition 1
  Name = "inlet"
  Target Boundaries(1) = 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Temperature = {S._AMB_K}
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
  Name = "heated"
  Target Boundaries(1) = 5
  Noslip Wall BC = True
  Temperature = {S._TWALL_K}
End
Boundary Condition 6
  Name = "fin_interface"
  Target Boundaries(1) = 6
  Noslip Wall BC = True
End
"""


def run_case(casedir, sif_text):
    subprocess.run([S.ELMERGRID, "14", "2", "m.msh", "-out", "mesh"],
                   cwd=casedir, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    open(f"{casedir}/case.sif", "w").write(sif_text)
    open(f"{casedir}/ELMERSOLVER_STARTINFO", "w").write("case.sif\n")
    with open(f"{casedir}/elmer.log", "w") as log:
        subprocess.run([S.ELMERSOLVER, "case.sif"], cwd=casedir, check=True,
                       stdout=log, stderr=subprocess.STDOUT)


# ----------------------------------------------------------------- post -------
def post_air(casedir):
    """Enthalpy balance across inlet/outlet planes -> heat carried by the air."""
    import meshio
    vtus = sorted(glob.glob(f"{casedir}/case*.vtu")) or \
        sorted(glob.glob(f"{casedir}/mesh/case*.vtu"))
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
            tag_b.append(gid[i] if gid is not None else np.zeros(len(c.data), int))
    tris = np.vstack(tri_b)
    tag = np.concatenate(tag_b)
    area = S._tri_area_cen(pts, tris)
    md_in, Tb_in, _ = S._plane(pts, tris[tag == 101], V, T, area[tag == 101])
    md_out, Tb_out, _ = S._plane(pts, tris[tag == 102], V, T, area[tag == 102])
    mdot = 0.5 * (md_in + md_out)
    Q = mdot * S.CP * (Tb_out - Tb_in)
    mass_err = (md_out - md_in) / md_in * 100.0
    return dict(Q_pitch=float(Q), mdot=float(mdot),
                air_warming_K=float(Tb_out - Tb_in),
                mass_err_pct=float(mass_err), Tmax_C=float(T.max() - 273.15))


def eta_analytic(t, h_c):
    m = math.sqrt(2.0 * h_c / (K_CU * t))
    Lc = FIN_H + t / 2.0
    return math.tanh(m * Lc) / (m * Lc), m, Lc


# ----------------------------------------------------------------- driver -----
def run_one(t_mm, do_calc=True):
    t = t_mm / 1e3
    tag = "t%03d" % round(t_mm * 100)      # 0.40mm -> t040
    Nf = max(1, int(round(S.W_BASE / PITCH)))
    r = dict(tag=tag, fin_t_mm=t_mm, pitch_mm=PITCH * 1e3,
             gap_mm=(PITCH - t) * 1e3, n_fins=Nf, fin_h_mm=FIN_H * 1e3)

    # ---- conjugate (real fin) ----
    cdir = f"{OUT}/cfd/{tag}_conj"
    os.makedirs(cdir, exist_ok=True)
    for f in glob.glob(f"{cdir}/*") + glob.glob(f"{cdir}/mesh/case*.vtu"):
        if os.path.isfile(f):
            os.remove(f)
    t0 = time.time()
    mc = build_conjugate_mesh(t, f"{cdir}/m.msh")
    run_case(cdir, sif_conjugate(S.U_INLET))
    pc = post_air(cdir)
    # DoD gate: reject a non-physical conjugate solve (e.g. a diverged linear
    # system) instead of silently writing garbage. Air cannot cool below inlet
    # nor warm past the wall; temperatures must be sane.
    if not (0.0 < pc["Q_pitch"] < 1.0e4) or abs(pc["Tmax_C"]) > 1000.0 \
            or not (-1.0 <= pc["air_warming_K"] <= 1.05 * S.DT_WALL):
        raise RuntimeError(
            "conjugate solve non-physical (linear solver likely diverged): "
            "t=%.2fmm Q_pitch=%.4g W  Tmax=%.4g C  warming=%.4g K  (check %s)"
            % (t_mm, pc["Q_pitch"], pc["Tmax_C"], pc["air_warming_K"], cdir))
    r["G_conj"] = Nf * pc["Q_pitch"] / S.DT_WALL
    r["h_top_conj"] = r["G_conj"] / A_TOP
    r["conj"] = pc
    r["n_elem_conj"] = mc["n_elem_3d"]

    # ---- isothermal (ideal fin, eta=1) via the VALIDATED fin-density model ----
    idir = f"{OUT}/cfd/{tag}_iso"
    os.makedirs(idir, exist_ok=True)
    for f in glob.glob(f"{idir}/*") + glob.glob(f"{idir}/mesh/case*.vtu"):
        if os.path.isfile(f):
            os.remove(f)
    gap = PITCH - t
    lc = min(1.5e-4, max(3.0e-5, gap / 8.0))
    dm = min(3.0e-3, max(1.0e-3, gap))
    S.build_mesh(PITCH, f"{idir}/m.msh", fin_t=t, fin_h=FIN_H, base_h=BASE_H,
                 clr=S.TOP_CLR, lc_chan=lc, lc_far=2.0e-3, dist_max=dm)
    S.run_elmer(idir)
    ri = S.post(idir, PITCH)          # all-isothermal: base+fin surface at T_wall
    r["G_iso"] = ri["G_eff"]
    r["h_top_iso"] = ri["h_top_equiv"]
    r["iso"] = dict(Q_pitch=ri["Q_adv_pitch"], air_warming_K=ri["air_warming_K"],
                    mass_err_pct=ri["mass_err_pct"])
    pi_Q = ri["Q_adv_pitch"]

    # ---- efficiency: measured vs analytical ----
    r["eta_cfd"] = r["G_conj"] / r["G_iso"]
    A_fin = 2.0 * S.FIN_L * FIN_H + S.FIN_L * t          # 2 faces + tip
    A_base_top = (PITCH - t) * S.FIN_L                    # exposed base per cell
    h_c = pi_Q / ((A_fin + A_base_top) * S.DT_WALL)       # convective coeff
    eta_a, m, Lc = eta_analytic(t, h_c)
    r["h_c"] = float(h_c)
    r["eta_analytic"] = float(eta_a)
    r["mL"] = float(m * Lc)
    r["wall_time_s"] = round(time.time() - t0, 1)
    print("  [%s] t=%.2fmm gap=%.2f | G_iso=%.2f G_conj=%.2f -> eta_cfd=%.3f "
          "eta_analytic=%.3f (mL=%.2f) | h_top=%.0f | %+.2f%% | %.0fs"
          % (tag, t_mm, r["gap_mm"], r["G_iso"], r["G_conj"], r["eta_cfd"],
             r["eta_analytic"], r["mL"], r["h_top_conj"], pc["mass_err_pct"],
             r["wall_time_s"]))

    if do_calc:
        import solve_vaporchamber_1000fpm as VC
        import solve_gpu_fpga_dualchip as D
        D.GPU_POWER_W = 300.0
        D.FPGA_POWER_W = 50.0
        fp = VC.base_footprint(210.0, 115.0)
        got = VC.run_vc(target_z_mm=0.30, max_cell_mm=2.0, base_k=8000.0,
                        base_h_mm=8.0, footprint=fp, top_h=r["h_top_conj"],
                        base_target_z_mm=1.0, name="cx_%s" % tag,
                        out_root=f"{OUT}/calculix", write_vtu=False)
        if got:
            res = got[0]
            r["GPU_Tj_C"] = res["GPU"]["Tj_abs_C"]
            r["FPGA_Tj_C"] = res["FPGA"]["Tj_abs_C"]
            r["energy_imbalance"] = res["energy"]["imbalance_frac"]
            print("        -> GPU Tj=%.2f C  FPGA Tj=%.2f C  imbal=%.1e"
                  % (r["GPU_Tj_C"], r["FPGA_Tj_C"], r["energy_imbalance"]))
    json.dump(r, open(f"{cdir}/result.json", "w"), indent=2)
    return r


def sweep(t_list, do_calc=True):
    os.makedirs(f"{OUT}/cfd", exist_ok=True)
    rows = [run_one(t, do_calc=do_calc) for t in t_list]
    rows.sort(key=lambda r: r["fin_t_mm"])
    json.dump(rows, open(AGG, "w"), indent=2)
    return rows


def aggregate():
    rows = [json.load(open(j)) for j in glob.glob(f"{OUT}/cfd/*_conj/result.json")]
    if os.path.exists(AGG):
        rows = json.load(open(AGG))
    rows.sort(key=lambda r: r["fin_t_mm"])
    return rows


def plot(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = sorted(rows, key=lambda r: r["fin_t_mm"])
    t = [r["fin_t_mm"] for r in rows]
    has_cx = all("GPU_Tj_C" in r for r in rows)
    C_ISO, C_CONJ, C_ETA, C_OPT = "#7f8c8d", "#c0392b", "#2471a3", "#1e7d34"
    C_GPU, C_FPGA = "#b9770e", "#1e8449"
    npan = 3 if has_cx else 2
    fig, axs = plt.subplots(npan, 1, figsize=(10, 4.3 * npan), sharex=True,
                            squeeze=False, layout="constrained")

    # Panel A: conductance -- ideal (isothermal) vs real (conjugate)
    ax = axs[0][0]
    ax.plot(t, [r["G_iso"] for r in rows], "--o", color=C_ISO, lw=1.8, ms=6,
            label="ideal fin  (isothermal wall, eta=1)")
    ax.plot(t, [r["G_conj"] for r in rows], "-o", color=C_CONJ, lw=2.3, ms=7,
            label="real fin  (conjugate: conduction solved in the copper)")
    ax.set_ylabel("sink conductance  G_eff  (W/K)")
    ax.grid(alpha=0.25)
    ax.margins(x=0.08)
    ax.legend(loc="lower right", fontsize=8.5)
    ax.set_title("Thicker fins conduct heat to the tip (real curve climbs toward "
                 "the ideal); the gap between the curves IS the fin inefficiency",
                 fontsize=9.5)

    # Panel B: fin efficiency, CFD-measured vs analytical
    bx = axs[1][0]
    bx.plot(t, [r["eta_cfd"] * 100 for r in rows], "-o", color=C_ETA, lw=2.3,
            ms=7, label="eta measured  (G_conj / G_iso)")
    bx.plot(t, [r["eta_analytic"] * 100 for r in rows], ":s", color="#154360",
            lw=1.6, ms=6, label="eta analytical  tanh(mL)/mL")
    bx.set_ylabel("fin efficiency  eta  (%)")
    bx.grid(alpha=0.25)
    bx.margins(x=0.08)
    bx.legend(loc="lower right", fontsize=8.5)
    for r in rows:
        bx.annotate("%.0f%%" % (r["eta_cfd"] * 100), (r["fin_t_mm"],
                    r["eta_cfd"] * 100), textcoords="offset points",
                    xytext=(0, 8), ha="center", fontsize=7.5, color="#154360")
    bx.set_title("Fin efficiency rises with thickness; CFD confirms the "
                 "classic tanh(mL)/mL fin equation", fontsize=9.5)

    # Panel C: junction temp
    if has_cx:
        cx = axs[2][0]
        gpu = [r["GPU_Tj_C"] for r in rows]
        cx.plot(t, gpu, "-o", color=C_GPU, lw=2.3, ms=7, label="GPU  Tj (300 W)")
        cx.plot(t, [r["FPGA_Tj_C"] for r in rows], "-o", color=C_FPGA, lw=2.3,
                ms=6, label="FPGA Tj (50 W)")
        best = min(rows, key=lambda r: r["GPU_Tj_C"])
        cx.axvline(best["fin_t_mm"], color=C_OPT, ls="--", lw=1.5, alpha=0.8)
        cx.annotate("min GPU Tj = %.2f C\n@ %.2f mm fins" %
                    (best["GPU_Tj_C"], best["fin_t_mm"]),
                    xy=(best["fin_t_mm"], best["GPU_Tj_C"]), xycoords="data",
                    xytext=(0.55, 0.6), textcoords="axes fraction", ha="left",
                    fontsize=9, color=C_OPT,
                    arrowprops=dict(arrowstyle="->", color=C_OPT, lw=1.5),
                    bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))
        cx.set_ylabel("junction temperature  Tj  (deg C)")
        cx.grid(alpha=0.25)
        cx.margins(x=0.08)
        cx.legend(loc="upper right", fontsize=8.5)
        cx.set_title("Full-path junction T vs fin thickness "
                     "(die -> TIM -> vapor chamber -> real fin -> air)",
                     fontsize=9.5)
    axs[-1][0].set_xlabel("fin thickness  (mm)   [pitch fixed at 2.0 mm; "
                          "gap = 2.0 - thickness]")

    fig.suptitle("Fin-thickness role via conjugate heat transfer  —  58 fins, "
                 "2.0 mm pitch, 20 mm Cu fins\n"
                 f"{LFM:.0f} LFM data-center air     •     "
                 "300 W GPU + 50 W FPGA",
                 fontsize=11.5, fontweight="bold")
    out = f"{OUT}/fin_thickness_optimization.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plot"
    if mode == "one":
        run_one(float(sys.argv[2]))
    elif mode == "sweep":
        rows = sweep([float(x) for x in sys.argv[2:]])
        plot(rows)
    elif mode == "plot":
        plot(aggregate())
    else:
        raise SystemExit("modes: one <t_mm> | sweep <t..> | plot")
