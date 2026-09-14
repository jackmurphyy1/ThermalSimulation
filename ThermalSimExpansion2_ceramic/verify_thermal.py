#!/usr/bin/env python3
"""Automated thermal-verification suite for the multilayer GPU stack.

The whole suite is built on ONE idea that makes the finite-element answer
comparable to a closed-form result to machine precision: an *equal-area,
side-insulated, one-dimensional* stack.

  * Every layer shares the same square footprint A = a x a, so heat can only
    flow straight up (the four side walls carry no boundary load, hence they
    are adiabatic and the field is purely 1-D).
  * Heat enters as a uniform surface flux q'' = Q / A on the bottom face
    (a Neumann load, CalculiX `*DFLUX ... S1`) and leaves through a convection
    film (a Robin load, `*FILM`) or a prescribed temperature on the top face.
  * With piecewise-constant conductivity the exact temperature profile is
    piecewise LINEAR through the thickness, and linear C3D8 hex elements
    reproduce a linear field exactly -- so the FE result must equal the
    resistance-network solution

        R = sum_i t_i / (k_i A) + 1 / (h A)          [K/W]
        dT(bottom) = Q * R                            [K above ambient]

    to within round-off.  Any deviation is a real modelling bug, which is
    exactly what a verification suite must catch.

Convection sink temperature is 0, so every nodal temperature is a RISE above
the 25 degC ambient (absolute = rise + 25), matching the repo convention.

Run with the project venv (NOT FreeCAD):
    .venv/bin/python ThermalSimExpansion_ceramic2/verify_thermal.py

Exit code is 0 only if every check passes; any failed tolerance -> exit 1.
All decks/logs/results are preserved under ThermalSimExpansion_ceramic2/runs/.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

# --------------------------------------------------------------------------
# Environment / constants
# --------------------------------------------------------------------------
CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"
MM = 1.0e-3
DELTA = 2.0e-5          # thin equivalent-conductance interface thickness [m]
HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"

A_SIDE = 40.0 * MM      # square footprint side [m]  -> area A = A_SIDE**2
Q0 = 100.0              # reference applied power [W]
FILM_H = 1200.0         # reference top convection coefficient [W/(m^2 K)]

# Reference through-plane conductivities [W/(m K)] of the GPU stack materials.
K_SILICON = 130.0
K_CERAMIC = 0.25
K_GRAPHENE_Z = 10.0
K_GRAPHENE_XY = 1500.0
K_AL = 201.0


# --------------------------------------------------------------------------
# Stack definitions (bottom -> top). Heat enters the bottom, leaves the top.
#   solid: dict(kind='solid', name, t, nz, kz, [kxy])   kxy set => orthotropic
#   iface: dict(kind='iface', name, h)                  gap conductance [W/m^2K]
# --------------------------------------------------------------------------
BASE_NZ = {"silicon": 2, "ceramic": 2, "graphene": 4, "aluminum": 4}


def ref_layers(nz_scale=1.0):
    """The reference 4-layer stack; nz_scale refines the through-thickness grid."""
    def nz(name):
        return max(1, round(BASE_NZ[name] * nz_scale))
    return [
        dict(kind="solid", name="silicon", t=0.85 * MM, nz=nz("silicon"), kz=K_SILICON),
        dict(kind="solid", name="ceramic", t=0.40 * MM, nz=nz("ceramic"), kz=K_CERAMIC),
        dict(kind="solid", name="graphene", t=1.50 * MM, nz=nz("graphene"),
             kz=K_GRAPHENE_Z, kxy=K_GRAPHENE_XY),
        dict(kind="solid", name="aluminum", t=3.00 * MM, nz=nz("aluminum"), kz=K_AL),
    ]


def iface_layers(hc):
    """Reference stack with a gap-conductance interface between ceramic and graphene."""
    return [
        dict(kind="solid", name="silicon", t=0.85 * MM, nz=2, kz=K_SILICON),
        dict(kind="solid", name="ceramic", t=0.40 * MM, nz=2, kz=K_CERAMIC),
        dict(kind="iface", name="tim", h=hc),
        dict(kind="solid", name="graphene", t=1.50 * MM, nz=4,
             kz=K_GRAPHENE_Z, kxy=K_GRAPHENE_XY),
        dict(kind="solid", name="aluminum", t=3.00 * MM, nz=4, kz=K_AL),
    ]


# --------------------------------------------------------------------------
# Mesh: structured C3D8 hex column, equal a x a footprint on every layer.
# --------------------------------------------------------------------------
def build_column(layers, nx, ny, a):
    dx = a / nx
    dy = a / ny
    xs = [-a / 2 + i * dx for i in range(nx + 1)]
    ys = [-a / 2 + j * dy for j in range(ny + 1)]

    sub = []                 # per z-sublayer: (layer_dict, z0, z1)
    zlev = [0.0]
    z = 0.0
    plane_range = {}         # layer name -> (plane_index_bottom, plane_index_top)
    for L in layers:
        t = DELTA if L["kind"] == "iface" else L["t"]
        nz = 1 if L["kind"] == "iface" else L["nz"]
        p0 = len(zlev) - 1
        for s in range(nz):
            z0 = z + t * s / nz
            z1 = z + t * (s + 1) / nz
            sub.append((L, z0, z1))
            zlev.append(z1)
        z += t
        plane_range[L["name"]] = (p0, len(zlev) - 1)
    nzt = len(sub)

    nx1, ny1 = nx + 1, ny + 1

    def nid(i, j, k):
        return 1 + i + j * nx1 + k * nx1 * ny1

    nodes = []
    coord = {}
    for k in range(nzt + 1):
        for j in range(ny1):
            for i in range(nx1):
                n = nid(i, j, k)
                nodes.append((n, xs[i], ys[j], zlev[k]))
                coord[n] = (xs[i], ys[j], zlev[k])

    elems_by_region = {}
    top_faces = []
    bot_faces = []
    eid = 0
    for k in range(nzt):
        L = sub[k][0]
        el = elems_by_region.setdefault(L["name"], [])
        for j in range(ny):
            for i in range(nx):
                eid += 1
                n1 = nid(i, j, k);         n2 = nid(i + 1, j, k)
                n3 = nid(i + 1, j + 1, k); n4 = nid(i, j + 1, k)
                n5 = nid(i, j, k + 1);     n6 = nid(i + 1, j, k + 1)
                n7 = nid(i + 1, j + 1, k + 1); n8 = nid(i, j + 1, k + 1)
                el.append((eid, n1, n2, n3, n4, n5, n6, n7, n8))
                if k == 0:
                    bot_faces.append(eid)
                if k == nzt - 1:
                    top_faces.append(eid)

    planes = [[nid(i, j, k) for j in range(ny1) for i in range(nx1)]
              for k in range(nzt + 1)]

    return dict(nodes=nodes, coord=coord, elems_by_region=elems_by_region,
                top_faces=top_faces, bot_faces=bot_faces, zlev=zlev, planes=planes,
                plane_range=plane_range, nx=nx, ny=ny, nx1=nx1, ny1=ny1,
                a=a, dx=dx, dy=dy, nzt=nzt, nid=nid)


# --------------------------------------------------------------------------
# Deck writer
# --------------------------------------------------------------------------
def write_deck(layers, mesh, a, name, Q=None, film_h=None, top_fixedT=False,
               rho=None, cp=None):
    A = a * a
    out = ["*HEADING", " %s" % name, "*NODE"]
    for n, x, y, z in mesh["nodes"]:
        out.append("%d, %.9g, %.9g, %.9g" % (n, x, y, z))

    for rname, el in mesh["elems_by_region"].items():
        if not el:
            continue
        out.append("*ELEMENT, TYPE=C3D8, ELSET=%s" % rname)
        for e in el:
            out.append("%d, %d, %d, %d, %d, %d, %d, %d, %d" % e)

    for L in layers:
        nm = L["name"]
        out.append("*MATERIAL, NAME=mat_%s" % nm)
        if L["kind"] == "iface":
            out.append("*CONDUCTIVITY")
            out.append("%.9g" % (DELTA * L["h"]))          # k = delta * h_c
        elif L.get("kxy") is not None:
            out.append("*CONDUCTIVITY, TYPE=ORTHO")
            out.append("%.9g, %.9g, %.9g" % (L["kxy"], L["kxy"], L["kz"]))
        else:
            out.append("*CONDUCTIVITY")
            out.append("%.9g" % L["kz"])
        if rho is not None:
            out.append("*DENSITY")
            out.append("%.9g" % rho)
        if cp is not None:
            out.append("*SPECIFIC HEAT")
            out.append("%.9g" % cp)
        out.append("*SOLID SECTION, ELSET=%s, MATERIAL=mat_%s" % (nm, nm))

    out.append("*STEP")
    out.append("*HEAT TRANSFER, STEADY STATE")

    if Q is not None:
        qpp = Q / A                                        # surface flux [W/m^2]
        out.append("*DFLUX")
        for e in mesh["bot_faces"]:
            out.append("%d, S1, %.9g" % (e, qpp))          # face 1 = bottom

    if top_fixedT:
        out.append("*BOUNDARY")
        for n in mesh["planes"][-1]:
            out.append("%d, 11, 11, 0.0" % n)              # dof 11 = temperature

    if film_h is not None:
        out.append("*FILM")
        for e in mesh["top_faces"]:
            out.append("%d, F2, 0.0, %.9g" % (e, film_h))  # face 2 = top

    # Nodes are numbered contiguously 1..Ntot, so an all-node set is a range.
    # *NODE PRINT -> .dat gives 7 significant figures (frd gives only 6), which
    # is what lets the near-exact FE result meet a 1e-6 analytical tolerance.
    ntot = len(mesh["nodes"])
    out.append("*NSET, NSET=nall, GENERATE")
    out.append("1, %d, 1" % ntot)
    out.append("*NODE PRINT, NSET=nall")
    out.append("NT")
    out.append("*NODE FILE")
    out.append("NT")
    out.append("*END STEP")
    return "\n".join(out) + "\n"


def parse_dat_temps(dat_path):
    """Parse `*NODE PRINT` NT output (7 sig figs). Last time block wins."""
    temps = {}
    with open(dat_path) as f:
        for line in f:
            parts = line.split()
            if len(parts) != 2:
                continue
            try:
                nid = int(parts[0])
                val = float(parts[1])
            except ValueError:
                continue
            temps[nid] = val
    return temps


def parse_frd_temps(frd_path):
    temps = {}
    in_temp = False
    with open(frd_path) as f:
        for line in f:
            if line.startswith(" -4"):
                in_temp = "TEMP" in line
                continue
            if in_temp and line.startswith(" -1"):
                temps[int(line[3:13])] = float(line[13:25])
            elif line.startswith(" -3"):
                in_temp = False
    return temps


def run(layers, nx, ny, a, name, Q=None, film_h=None, top_fixedT=False,
        rho=None, cp=None):
    mesh = build_column(layers, nx, ny, a)
    deck = write_deck(layers, mesh, a, name, Q, film_h, top_fixedT, rho, cp)
    d = RUNS / name
    d.mkdir(parents=True, exist_ok=True)
    (d / (name + ".inp")).write_text(deck)
    r = subprocess.run([CCX, name], capture_output=True, text=True, cwd=str(d))
    (d / "ccx.log").write_text(r.stdout + "\n---STDERR---\n" + r.stderr)
    dat = d / (name + ".dat")
    frd = d / (name + ".frd")
    temps = {}
    if dat.exists():
        temps = parse_dat_temps(dat)          # 7 sig figs (preferred)
    if not temps and frd.exists():
        temps = parse_frd_temps(frd)          # 6 sig figs (fallback)
    return dict(mesh=mesh, temps=temps, ret=r.returncode, stdout=r.stdout,
                frd_exists=frd.exists())


# --------------------------------------------------------------------------
# Analytical resistance network + field helpers
# --------------------------------------------------------------------------
def R_network(layers, a, film_h):
    A = a * a
    R = 0.0
    for L in layers:
        if L["kind"] == "iface":
            R += 1.0 / (L["h"] * A)
        else:
            R += L["t"] / (L["kz"] * A)
    if film_h is not None:
        R += 1.0 / (film_h * A)
    return R


def plane_mean(res, k):
    ns = res["mesh"]["planes"][k]
    return sum(res["temps"][n] for n in ns) / len(ns)


def T_bottom(res):
    return plane_mean(res, 0)


def T_top(res):
    return plane_mean(res, res["mesh"]["nzt"])


def conv_out(res, film_h):
    mesh = res["mesh"]
    temps = res["temps"]
    a_cell = mesh["dx"] * mesh["dy"]
    node_of = {e[0]: e for el in mesh["elems_by_region"].values() for e in el}
    q = 0.0
    for e in mesh["top_faces"]:
        el = node_of[e]
        tavg = sum(temps[el[i]] for i in (5, 6, 7, 8)) / 4.0   # top face nodes
        q += film_h * a_cell * tavg
    return q


def rel_err(fe, ana):
    denom = abs(ana) if abs(ana) > 1e-30 else 1.0
    return abs(fe - ana) / denom


# --------------------------------------------------------------------------
# Suite framework
# --------------------------------------------------------------------------
class Suite:
    def __init__(self):
        self.rows = []

    def record(self, name, passed, err, tol, detail):
        self.rows.append(dict(name=name, passed=bool(passed), error=err,
                              tol=tol, detail=detail))
        tag = "PASS" if passed else "FAIL"
        errs = ("err=%.3e (tol %.1e)" % (err, tol)) if err is not None else ""
        print("[%s] %-34s %-22s %s" % (tag, name, errs, detail))

    @property
    def failed(self):
        return [r for r in self.rows if not r["passed"]]


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------
def check_base(S, base):
    """FE bottom/top temperatures vs the closed-form resistance network."""
    a = A_SIDE
    R = R_network(ref_layers(), a, FILM_H)
    ana_b = Q0 * R
    ana_t = Q0 / (FILM_H * a * a)
    eb = rel_err(T_bottom(base), ana_b)
    et = rel_err(T_top(base), ana_t)
    tol = 1e-6
    S.record("base_1d_agreement", eb < tol, eb, tol,
             "T_bot FE=%.6f ana=%.6f K" % (T_bottom(base), ana_b))
    S.record("base_top_film_drop", et < tol, et, tol,
             "T_top FE=%.6f ana=%.6f K" % (T_top(base), ana_t))


def check_power_linearity(S):
    a = A_SIDE
    R = R_network(ref_layers(), a, FILM_H)
    worst = 0.0
    detail = []
    for P in (50.0, 100.0, 200.0):
        res = run(ref_layers(), 2, 2, a, "lin_%d" % int(P), Q=P, film_h=FILM_H)
        e = rel_err(T_bottom(res), P * R)
        worst = max(worst, e)
        detail.append("%gW->%.3fK" % (P, T_bottom(res)))
    tol = 1e-6
    S.record("power_linearity", worst < tol, worst, tol, "  ".join(detail))


def check_conductivity_scaling(S):
    """Vary aluminium k_z; FE must track Q * R(k) (dT_layer ~ 1/k)."""
    a = A_SIDE
    worst = 0.0
    detail = []
    for factor in (0.5, 1.0, 2.0, 4.0):
        layers = ref_layers()
        for L in layers:
            if L["name"] == "aluminum":
                L["kz"] = K_AL * factor
        res = run(layers, 2, 2, a, "kscale_%g" % factor, Q=Q0, film_h=FILM_H)
        ana = Q0 * R_network(layers, a, FILM_H)
        e = rel_err(T_bottom(res), ana)
        worst = max(worst, e)
        detail.append("x%g->%.4fK" % (factor, T_bottom(res)))
    tol = 1e-6
    S.record("conductivity_scaling", worst < tol, worst, tol, "  ".join(detail))


def check_thickness_scaling(S):
    """Vary ceramic thickness; FE must track Q * R(t) (dT_layer ~ t)."""
    a = A_SIDE
    worst = 0.0
    detail = []
    for t_mm in (0.2, 0.4, 0.8, 1.6):
        layers = ref_layers()
        for L in layers:
            if L["name"] == "ceramic":
                L["t"] = t_mm * MM
        res = run(layers, 2, 2, a, "tscale_%g" % t_mm, Q=Q0, film_h=FILM_H)
        ana = Q0 * R_network(layers, a, FILM_H)
        e = rel_err(T_bottom(res), ana)
        worst = max(worst, e)
        detail.append("%gmm->%.3fK" % (t_mm, T_bottom(res)))
    tol = 1e-6
    S.record("thickness_scaling", worst < tol, worst, tol, "  ".join(detail))


def check_convection_scaling(S):
    """Vary film h; FE top rise must track Q/(hA) (dT_film ~ 1/h)."""
    a = A_SIDE
    worst = 0.0
    detail = []
    for h in (600.0, 1200.0, 2400.0, 4800.0):
        res = run(ref_layers(), 2, 2, a, "hscale_%d" % int(h), Q=Q0, film_h=h)
        ana_t = Q0 / (h * a * a)
        ana_b = Q0 * R_network(ref_layers(), a, h)
        e = max(rel_err(T_top(res), ana_t), rel_err(T_bottom(res), ana_b))
        worst = max(worst, e)
        detail.append("h%g->Ttop%.3f" % (h, T_top(res)))
    tol = 1e-6
    S.record("convection_scaling", worst < tol, worst, tol, "  ".join(detail))


def check_high_h_limit(S):
    """h -> inf approaches a fixed-temperature (Dirichlet) top face."""
    a = A_SIDE
    R_cond = R_network(ref_layers(), a, None)          # conduction only
    big = run(ref_layers(), 2, 2, a, "bigh", Q=Q0, film_h=1e8)
    fix = run(ref_layers(), 2, 2, a, "fixedT", Q=Q0, top_fixedT=True)
    # top rise should collapse to ~0 and bottom should match the fixed-T model.
    e_top = abs(T_top(big) - 0.0)
    e_match = rel_err(T_bottom(big), T_bottom(fix))
    e_cond = rel_err(T_bottom(fix), Q0 * R_cond)
    tol = 1e-4
    ok = (e_top < 1e-2) and (e_match < tol) and (e_cond < 1e-6)
    S.record("high_h_fixedT_limit", ok, max(e_match, e_cond), tol,
             "Ttop(bigh)=%.4e K  Tbot bigh=%.4f fixedT=%.4f cond=%.4f"
             % (T_top(big), T_bottom(big), T_bottom(fix), Q0 * R_cond))


def check_zero_cooling(S):
    """No sink at all -> pure-Neumann, ill-posed: solver must NOT converge."""
    res = run(ref_layers(), 2, 2, A_SIDE, "nosink", Q=Q0)
    tmax = max((abs(v) for v in res["temps"].values()), default=float("inf"))
    diverged = (res["ret"] != 0) or (tmax > 1e8) or ("cutback" in res["stdout"])
    S.record("zero_cooling_illposed", diverged, None, None,
             "ret=%d  max|T|=%.3e  (ill-posed correctly rejected)"
             % (res["ret"], tmax))


def check_layer_order(S, base):
    """Series resistances commute: reversing the stack leaves T_bottom unchanged."""
    a = A_SIDE
    rev = list(reversed(ref_layers()))
    res = run(rev, 2, 2, a, "reversed", Q=Q0, film_h=FILM_H)
    e = rel_err(T_bottom(res), T_bottom(base))
    tol = 1e-6
    S.record("layer_order_invariance", e < tol, e, tol,
             "T_bot base=%.6f reversed=%.6f K" % (T_bottom(base), T_bottom(res)))


def check_in_plane_independence(S):
    """Side-insulated 1-D flow ignores in-plane conductivity."""
    a = A_SIDE
    vals = []
    for kxy in (1.0, 100.0, 1e4):
        layers = ref_layers()
        for L in layers:
            if L["name"] == "graphene":
                L["kxy"] = kxy
        res = run(layers, 2, 2, a, "kxy_%g" % kxy, Q=Q0, film_h=FILM_H)
        vals.append(T_bottom(res))
    spread = max(vals) - min(vals)
    e = spread / abs(vals[0]) if vals[0] else spread
    tol = 1e-6
    S.record("in_plane_k_independence", e < tol, e, tol,
             "T_bot over kxy in {1,100,1e4} = %s" %
             ", ".join("%.6f" % v for v in vals))


def check_interface_jump(S):
    """Gap conductance h_c produces a temperature jump dT = Q/(h_c A)."""
    a = A_SIDE
    hc = 5000.0
    layers = iface_layers(hc)
    res = run(layers, 2, 2, a, "iface_jump", Q=Q0, film_h=FILM_H)
    p0, p1 = res["mesh"]["plane_range"]["tim"]
    jump = plane_mean(res, p0) - plane_mean(res, p1)
    ana = Q0 / (hc * a * a)
    e = rel_err(jump, ana)
    tol = 1e-6
    S.record("interface_conductance_jump", e < tol, e, tol,
             "dT jump FE=%.6f ana=%.6f K" % (jump, ana))


def check_symmetry(S, base):
    """Uniform centred flux -> each z-plane is isothermal and mirror-symmetric."""
    mesh = base["mesh"]
    temps = base["temps"]
    coord = mesh["coord"]
    # (a) lateral isothermality: max spread within any z-plane.
    iso = 0.0
    for pl in mesh["planes"]:
        ts = [temps[n] for n in pl]
        iso = max(iso, max(ts) - min(ts))
    # (b) mirror symmetry x->-x, y->-y.
    by_xyz = {(round(x, 9), round(y, 9), round(z, 9)): temps[n]
              for n, (x, y, z) in coord.items()}
    mirror = 0.0
    for (x, y, z), t in by_xyz.items():
        tm = by_xyz.get((round(-x, 9), round(-y, 9), round(z, 9)))
        if tm is not None:
            mirror = max(mirror, abs(t - tm))
    e = max(iso, mirror)
    tol = 1e-6
    S.record("symmetry_isothermal_planes", e < tol, e, tol,
             "plane spread=%.2e K  mirror diff=%.2e K" % (iso, mirror))


def check_rho_cp_independence(S, base):
    """Steady state must ignore density and specific heat."""
    a = A_SIDE
    ref = T_bottom(base)
    worst = 0.0
    detail = []
    for rho, cp in ((1.0, 1.0), (2330.0, 700.0), (9000.0, 385.0)):
        res = run(ref_layers(), 2, 2, a, "rhocp_%d" % int(rho),
                  Q=Q0, film_h=FILM_H, rho=rho, cp=cp)
        e = rel_err(T_bottom(res), ref)
        worst = max(worst, e)
        detail.append("(rho=%g,cp=%g)->%.6f" % (rho, cp, T_bottom(res)))
    tol = 1e-9
    S.record("steady_indep_rho_cp", worst < tol, worst, tol, "  ".join(detail))


def check_energy_conservation(S, base):
    """Global balance: applied power == convective power leaving the top film."""
    q_out = conv_out(base, FILM_H)
    e = rel_err(q_out, Q0)
    tol = 1e-6
    S.record("energy_conservation", e < tol, e, tol,
             "Q_in=%.6f W  Q_out=%.6f W" % (Q0, q_out))


def check_mesh_convergence(S):
    """QoI (bottom temperature) must be stable across three refinement levels."""
    a = A_SIDE
    levels = [("coarse", 1, 0.5), ("medium", 2, 1.0), ("fine", 4, 2.0)]
    vals = []
    for tag, nxy, nzs in levels:
        res = run(ref_layers(nzs), nxy, nxy, a, "mesh_%s" % tag,
                  Q=Q0, film_h=FILM_H)
        vals.append((tag, T_bottom(res), res["mesh"]))
    d1 = rel_err(vals[1][1], vals[0][1])       # coarse -> medium
    d2 = rel_err(vals[2][1], vals[1][1])       # medium -> fine
    worst = max(d1, d2)
    tol = 1e-6
    detail = "  ".join("%s(%dx%d x%dz)=%.6f" %
                       (t, m["nx"], m["ny"], m["nzt"], v) for t, v, m in vals)
    S.record("mesh_convergence_3level", worst < tol, worst, tol, detail)


# --------------------------------------------------------------------------
def main():
    RUNS.mkdir(parents=True, exist_ok=True)
    print("=" * 78)
    print("Thermal verification suite -- equal-area, side-insulated 1-D stack")
    print("Footprint a = %.1f mm  (A = %.4g m^2), reference Q = %.0f W, film h = %.0f"
          % (A_SIDE / MM, A_SIDE ** 2, Q0, FILM_H))
    print("=" * 78)

    S = Suite()

    # One reference solve reused by several checks.
    base = run(ref_layers(), 2, 2, A_SIDE, "base", Q=Q0, film_h=FILM_H)
    if not base["temps"]:
        print("FATAL: reference solve produced no temperatures; aborting.")
        return 2

    check_base(S, base)
    check_power_linearity(S)
    check_conductivity_scaling(S)
    check_thickness_scaling(S)
    check_convection_scaling(S)
    check_high_h_limit(S)
    check_zero_cooling(S)
    check_layer_order(S, base)
    check_in_plane_independence(S)
    check_interface_jump(S)
    check_symmetry(S, base)
    check_rho_cp_independence(S, base)
    check_energy_conservation(S, base)
    check_mesh_convergence(S)

    print("=" * 78)
    n = len(S.rows)
    nfail = len(S.failed)
    print("SUMMARY: %d/%d checks passed" % (n - nfail, n))
    if nfail:
        print("FAILED:", ", ".join(r["name"] for r in S.failed))

    (RUNS / "verification_report.json").write_text(
        json.dumps(dict(passed=n - nfail, total=n, checks=S.rows), indent=2))
    print("Report written to", RUNS / "verification_report.json")
    print("=" * 78)
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
