#!/usr/bin/env python3
"""Expansion10: GPU(300W) + FPGA(50W) + 4-transceiver CAGE block(80W) on ONE
shared PCB, forced air at 400 LFM (2.032 m/s), solved together.

This EXTENDS the validated 58-fin vapor-chamber model (the Expansion9 optimum,
GPU Tj 86.6 C at 400 LFM) by adding, UPSTREAM of the main heat sink, a solid
aluminium block that reproduces the "4 Cage 2.0" transceiver envelope
(Heatsink2_Optimal_4Cage.FCStd). The block:

  * dissipates 80 W UNIFORMLY (4 transceivers x 20 W), modelled as a volumetric
    source spread over the whole block (aluminium 6063, k=201, the metal cage /
    module body -- user-selected).
  * is topped by a BARE copper plate-fin heat sink (no vapor chamber): 47 fins,
    0.5 mm thick, 2.0 mm pitch, 16.05 mm tall, 80 mm long, tops level with the
    main sink at Z=31.80 mm. That fin array is represented (exactly as the main
    sink is) by an effective top film h_top from a dedicated Elmer CFD unit cell
    (scripts.fin_density_sweep, cage geometry) at 400 LFM: G_eff=5.55 W/K,
    h_top=749.5 W/m2K.

Both subsystems share the FR4 PCB (orthotropic k 65/0.5) so the (weak) lateral
conduction coupling is captured. The upstream->downstream AIR preheat coupling
(the cage warms the air the main sink then sees) is NOT captured by the film
model -- it is quantified analytically in air_preheat_correction() and reported
as a caveat.

Everything runs in the .venv world (no FreeCAD): the GPU/FPGA package stack,
grid, CalculiX physics and FRD parsing are reused verbatim from the validated
solvers; only the cage block + its film are added.

Usage:
  .venv/bin/python scripts/solve_expansion10_cage.py final     # baseline+cage+gate
  .venv/bin/python scripts/solve_expansion10_cage.py one       # single quick solve
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_pcb1_stiffener as P                       # noqa: E402
import solve_gpu_fpga_dualchip as D                    # noqa: E402
import solve_splitdies_powersweep as S                 # noqa: E402
import solve_vaporchamber_1000fpm as VC                # noqa: E402
from solve_stack_case import CCX, DELTA, MM, parse_frd_temps  # noqa: E402
import frd_hex_to_vtu as Vtu                           # noqa: E402

OUT_ROOT = HERE.parent / "ThermalSimExpansion10" / "thermal_runs" / "cage_400lfm"

AMBIENT_C = 25.0
BOTTOM_H = 15.0                       # PCB board-side film (unchanged baseline)
MAIN_H_TOP = 328.94                   # W/m2K, 58-fin sink CFD @400 LFM (Expansion9)
GPU_POWER_W = 300.0
FPGA_POWER_W = 50.0
CAGE_POWER_W = 80.0

# --- cage block (mm), measured from Heatsink2_Optimal_4Cage.FCStd -------------
CAGE_FP_MM = (-81.523, 9.937, -27.333, 66.875)   # X0,X1,Y0,Y1 (91.46 x 94.208)
CAGE_Z0_MM = 1.50                                 # PCB top (block bottom seat)
CAGE_ZTOP_MM = 15.75                              # block top
CAGE_H_MM = CAGE_ZTOP_MM - CAGE_Z0_MM             # 14.25
K_CAGE = P.K_AL6063                                # aluminium 6063 (user choice)

# --- cage bare-fin heat sink -> effective top film (from cage Elmer CFD) ------
CAGE_FIN_FP_MM = (-70.063, 9.937, -26.769, 65.731)   # finned footprint 80 x 92.5
CAGE_H_TOP = 749.456                                  # W/m2K (cage_cfd_result.json)
CAGE_G_EFF = 5.5460                                   # W/K   (for analytical anchor)


def _fp_m(fp_mm):
    return tuple(v * MM for v in fp_mm)


CAGE_FP = _fp_m(CAGE_FP_MM)
CAGE_FIN_FP = _fp_m(CAGE_FIN_FP_MM)


# ---------------------------------------------------------------------------
def build_case(add_cage=True, target_z_mm=0.30, base_target_z_mm=1.0,
               cage_target_z_mm=1.0, cage_power=CAGE_POWER_W, name="cage_400lfm"):
    """Validated 58-fin vapor-chamber combined case, optionally + cage block.

    cage_power lets a control run keep the cage GEOMETRY + film (same grid) but
    drop the 80 W, isolating the true conduction coupling from the mesh-grid
    change that adding the cage footprint causes everywhere.
    """
    fp = VC.base_footprint(210.0, 115.0)
    case = VC.combined_case_vc(target_z_mm=target_z_mm, base_k=8000.0,
                               base_h_mm=8.0, footprint=fp,
                               base_target_z_mm=base_target_z_mm,
                               top_h=MAIN_H_TOP, name=name)
    case["fcstd"] = ("ThermalSimExpansion10/Heatsink2_Optimal_4Cage.FCStd")
    if not add_cage:
        case["source_W"] = GPU_POWER_W + FPGA_POWER_W
        case["_cage"] = None
        return case

    # inject the aluminium cage block as a new PART into every existing layer
    # whose z-range overlaps [CAGE_Z0, CAGE_ZTOP]; power split by overlap
    # thickness so the 80 W is UNIFORM volumetric over the whole block.
    z = 0.0
    z0c, z1c = CAGE_Z0_MM * MM, CAGE_ZTOP_MM * MM
    for L in case["layers"]:
        t = DELTA if L["kind"] == "iface" else L["t"]
        za, zb = z, z + t
        z = zb
        ov = max(0.0, min(zb, z1c) - max(za, z0c))
        if ov <= 1e-12 or L["kind"] == "iface":
            continue
        pw = cage_power * (ov / (CAGE_H_MM * MM))
        L.setdefault("parts", []).append(
            D._p("cage", [CAGE_FP], ("iso", K_CAGE), pw))

    # remaining cage height above the current stack top -> new cage-only layers
    stack_top = z
    if stack_top < z1c - 1e-9:
        rem = z1c - stack_top
        nz = max(1, int(math.ceil(rem / (cage_target_z_mm * MM) - 1e-9)))
        pw = cage_power * (rem / (CAGE_H_MM * MM))
        case["layers"].append(dict(
            kind="solid", name="cage_upper", t=rem, nz=nz,
            parts=[D._p("cage", [CAGE_FP], ("iso", K_CAGE), pw)]))

    case["source_W"] = GPU_POWER_W + FPGA_POWER_W + cage_power
    case["_cage"] = dict(footprint_mm=list(CAGE_FP_MM), z0_mm=CAGE_Z0_MM,
                         ztop_mm=CAGE_ZTOP_MM, power_W=cage_power,
                         k_WmK=K_CAGE, fin_fp_mm=list(CAGE_FIN_FP_MM),
                         h_top=CAGE_H_TOP, G_eff=CAGE_G_EFF)
    return case


# ---------------------------------------------------------------------------
def _col_top_faces(mesh, key_filter, fp=None):
    """Per-(x,y) column topmost element among parts matching key_filter,
    optionally restricted to those whose centre lies inside footprint fp."""
    coord = {n[0]: n for n in mesh["nodes"]}
    keys = [k for k in mesh["elems_by_part"] if key_filter(k)]
    col = {}
    for k in keys:
        for e in mesh["elems_by_part"][k]:
            n1, n7 = coord[e[1]], coord[e[7]]
            xc = 0.5 * (n1[1] + n7[1])
            yc = 0.5 * (n1[2] + n7[2])
            if fp is not None and not (fp[0] <= xc <= fp[1] and
                                       fp[2] <= yc <= fp[3]):
                continue
            zc = 0.5 * (n1[3] + n7[3])
            cur = col.get((round(xc, 7), round(yc, 7)))
            if cur is None or zc > cur[0]:
                col[(round(xc, 7), round(yc, 7))] = (zc, e[0])
    return [eid for _, eid in col.values()]


def make_films(case, mesh):
    """(faces, F-id, h) list: main sink top, cage sink top, PCB bottom."""
    films = []
    main = _col_top_faces(mesh, lambda k: "combined_block" in k)
    films.append(dict(name="main_sink", faces=main, fid="F2", h=MAIN_H_TOP,
                      idx=(5, 6, 7, 8)))
    if case.get("_cage"):
        cage = _col_top_faces(mesh, lambda k: k.endswith("__cage"),
                              fp=CAGE_FIN_FP)
        films.append(dict(name="cage_sink", faces=cage, fid="F2",
                          h=CAGE_H_TOP, idx=(5, 6, 7, 8)))
    films.append(dict(name="pcb_bottom", faces=mesh["bot_faces"], fid="F1",
                      h=BOTTOM_H, idx=(1, 2, 3, 4)))
    return films


def write_deck(case, mesh, films):
    """Validated C3D8 steady-thermal deck, generalised to N explicit films."""
    L, A = [], None
    out = []
    A = out.append
    A("*HEADING")
    A(" %s steady-state thermal (rise above %g C ambient)"
      % (case["name"], case["ambient_C"]))
    A("*NODE")
    for nn, x, y, z in mesh["nodes"]:
        A("%d, %.9g, %.9g, %.9g" % (nn, x, y, z))
    for key, elist in mesh["elems_by_part"].items():
        if not elist:
            continue
        A("*ELEMENT, TYPE=C3D8, ELSET=%s" % key)
        for e in elist:
            A("%d, %d, %d, %d, %d, %d, %d, %d, %d" % e)
    for key, meta in mesh["part_meta"].items():
        A("*MATERIAL, NAME=mat_%s" % key)
        if meta["kind"] == "iface":
            A("*CONDUCTIVITY")
            A("%.9g" % S.iface_k(meta["iface"]))
        else:
            mat = meta["mat"]
            if mat[0] == "iso":
                A("*CONDUCTIVITY")
                A("%.9g" % mat[1])
            else:
                A("*CONDUCTIVITY, TYPE=ORTHO")
                A("%.9g, %.9g, %.9g" % (mat[1], mat[1], mat[2]))
        A("*SOLID SECTION, ELSET=%s, MATERIAL=mat_%s" % (key, key))
    A("*STEP")
    A("*HEAT TRANSFER, STEADY STATE")
    for key, meta in mesh["part_meta"].items():
        if meta.get("power"):
            qvol = meta["power"] / P._part_volume(mesh, key)
            A("*DFLUX")
            A("%s, BF, %.9g" % (key, qvol))
    for f in films:
        if not f["faces"]:
            continue
        A("*FILM")
        for e in f["faces"]:
            A("%d, %s, 0.0, %.9g" % (e, f["fid"], f["h"]))
    A("*NODE FILE")
    A("NT")
    A("*EL FILE")
    A("HFL")
    A("*END STEP")
    return "\n".join(out) + "\n"


def energy_out(mesh, temps, films):
    node_of = {e[0]: e for elist in mesh["elems_by_part"].values() for e in elist}
    per = {}
    q = 0.0
    for f in films:
        qf = 0.0
        for e in f["faces"]:
            el = node_of[e]
            tavg = sum(temps[el[i]] for i in f["idx"]) / 4.0
            qf += f["h"] * mesh["cell_area"][e] * tavg
        per[f["name"]] = qf
        q += qf
    return q, per


def _src_nodes(mesh, which):
    """which in {'gpu','fpga','cage'}: node set of that source's powered parts."""
    nodes = set()
    for key, meta in mesh["part_meta"].items():
        if not meta.get("power"):
            continue
        pname = key.split("__")[-1]
        is_fpga = pname.startswith("fpga")
        is_cage = pname == "cage"
        tag = "cage" if is_cage else ("fpga" if is_fpga else "gpu")
        if tag != which:
            continue
        for e in mesh["elems_by_part"][key]:
            nodes.update(e[1:])
    return nodes


def _coverage(mesh):
    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    covered, uncovered, powered = 0, [], 0.0
    for key, elist in mesh["elems_by_part"].items():
        meta = mesh["part_meta"][key]
        if (meta.get("mat") is not None) or (meta.get("kind") == "iface"):
            covered += len(elist)
        else:
            uncovered.append(key)
        if meta.get("power"):
            powered += meta["power"]
    return dict(n_elem=nelem, n_elem_with_material=covered,
                material_coverage_ok=(covered == nelem and not uncovered),
                uncovered_parts=uncovered, total_source_W=powered)


# ---------------------------------------------------------------------------
def run(add_cage=True, target_z_mm=0.30, max_cell_mm=2.0, base_target_z_mm=1.0,
        cage_power=CAGE_POWER_W, name=None, write_vtu=False):
    name = name or ("cage" if add_cage else "baseline")
    S.MAX_CELL = max_cell_mm * MM
    case = build_case(add_cage=add_cage, target_z_mm=target_z_mm,
                      base_target_z_mm=base_target_z_mm, cage_power=cage_power,
                      name=name)
    out = OUT_ROOT / name
    out.mkdir(parents=True, exist_ok=True)

    mesh = P.build_mesh(case)
    films = make_films(case, mesh)
    if not films[0]["faces"]:
        raise RuntimeError("no main-sink top faces selected")
    if add_cage and not films[1]["faces"]:
        raise RuntimeError("no cage-sink top faces selected")

    deck = write_deck(case, mesh, films)
    (out / (name + ".inp")).write_text(deck)
    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    log = subprocess.run([CCX, name], capture_output=True, text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = out / (name + ".frd")
    if not frd.exists():
        print("[cage] CCX FAILED -- see ccx_stdout.txt")
        print(log.stdout[-1500:])
        raise RuntimeError("CalculiX produced no FRD")

    temps = parse_frd_temps(frd)
    gpu = max(temps[n] for n in _src_nodes(mesh, "gpu"))
    fpga = max(temps[n] for n in _src_nodes(mesh, "fpga"))
    q_out, per = energy_out(mesh, temps, films)
    q_in = case["source_W"]
    cov = _coverage(mesh)

    res = dict(
        case=name, add_cage=add_cage, fcstd=case["fcstd"],
        airflow=dict(LFM=400, m_per_s=2.032),
        power_W=dict(total=q_in, gpu=GPU_POWER_W, fpga=FPGA_POWER_W,
                     cage=(CAGE_POWER_W if add_cage else 0.0)),
        mesh=dict(target_z_mm=target_z_mm, max_cell_mm=max_cell_mm,
                  n_nodes=len(mesh["nodes"]), n_elem=nelem),
        ambient_C=AMBIENT_C,
        GPU=dict(Tj_rise_K=gpu, Tj_abs_C=gpu + AMBIENT_C),
        FPGA=dict(Tj_rise_K=fpga, Tj_abs_C=fpga + AMBIENT_C),
        energy=dict(Q_in_W=q_in, Q_out_W=q_out, per_film_W=per,
                    imbalance_frac=abs(q_out - q_in) / q_in),
        coverage=cov,
        finite_temperatures=all(abs(v) < 1e6 for v in temps.values()),
    )
    if add_cage and cage_power > 0:
        cage = max(temps[n] for n in _src_nodes(mesh, "cage"))
        cage_top = _col_top_faces(mesh, lambda k: k.endswith("__cage"),
                                  fp=CAGE_FIN_FP)
        node_of = {e[0]: e for el in mesh["elems_by_part"].values() for e in el}
        ct = [sum(temps[node_of[e][i]] for i in (5, 6, 7, 8)) / 4.0
              for e in cage_top]
        res["CAGE"] = dict(Tj_rise_K=cage, Tj_abs_C=cage + AMBIENT_C,
                           fin_base_mean_rise_K=(sum(ct) / len(ct) if ct else None),
                           fin_base_spread_K=(max(ct) - min(ct) if ct else None))
    (out / "result.json").write_text(json.dumps(res, indent=2))

    if write_vtu:
        vmesh = dict(nodes=mesh["nodes"], elems_by_layer=mesh["elems_by_part"])
        Vtu.write_vtu(vmesh, temps, out / (name + ".vtu"))
    return res, mesh, temps, films


def air_preheat_correction(cage_res):
    """Upstream cage warms the air the DOWNSTREAM main sink then sees.

    The reduced-order film model films every sink to the SAME ambient inlet, so
    it misses this. The energy-conserving MIXED-MEAN estimate: the 80 W raises
    the temperature of the air mass the main sink ingests by dT = Q / (mdot*cp),
    with mdot from the main sink's own frontal air column (= its CFD heat-
    capacity rate C). Because the main sink is heat-capacity-limited (eps~0.93),
    a dT rise of the inlet shifts the base and every downstream junction up by
    ~dT (linear superposition). The cage fin field (92.5 mm) sits inside the
    main sink span (115 mm) and is directly in line, so ~all cage-heated air
    enters the main sink -> the mixed mean is the right single number; the
    no-mixing bound (cage-stream-only) is higher, given for context.
    """
    RHO, CP, U = 1.164, 1007.0, 2.032
    # main-sink frontal column: span 115 mm x duct 31 mm (8 base+20 fin+3 clr)
    mdot_main = RHO * U * (0.115 * 0.031)             # ~ main-sink CFD C/cp
    dT_mixed = CAGE_POWER_W / (mdot_main * CP)
    # cage-stream-only (no vertical mixing): warms just its own frontal column
    mdot_cage = RHO * U * (0.0925 * 0.019)
    dT_cage_stream = CAGE_POWER_W / (mdot_cage * CP)
    gpu = cage_res["GPU"]["Tj_abs_C"]
    fpga = cage_res["FPGA"]["Tj_abs_C"]
    return dict(mdot_main_kg_s=mdot_main, dT_air_preheat_mixed_K=dT_mixed,
                dT_air_preheat_nomix_bound_K=dT_cage_stream,
                GPU_Tj_corrected_C=gpu + dT_mixed,
                FPGA_Tj_corrected_C=fpga + dT_mixed,
                GPU_Tj_worstcase_C=gpu + dT_cage_stream,
                note="mixed-mean is the energy-conserving best estimate; the "
                     "no-mix bound assumes the cage's stream reaches the lower "
                     "fins without blending with the bypass air (overpredicts).")


def final():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    # 1) baseline (no cage) must reproduce the Expansion9 58-fin result
    base, _, _, _ = run(add_cage=False, name="baseline")
    print("[baseline no-cage] GPU Tj=%.2f C  FPGA Tj=%.2f C  imbal=%.1e"
          % (base["GPU"]["Tj_abs_C"], base["FPGA"]["Tj_abs_C"],
             base["energy"]["imbalance_frac"]))

    # 2) with cage -- mesh-convergence ladder (coarse -> fine)
    ladder = [("L0", 0.40, 2.5, 1.5), ("L1", 0.30, 2.0, 1.0), ("L2", 0.24, 1.7, 0.8)]
    conv, best = [], None
    for lbl, tz, mc, bz in ladder:
        res, mesh, temps, films = run(add_cage=True, target_z_mm=tz,
                                      max_cell_mm=mc, base_target_z_mm=bz,
                                      name="cage_%s" % lbl,
                                      write_vtu=(lbl == "L2"))
        conv.append(dict(level=lbl, n_elem=res["mesh"]["n_elem"],
                         gpu=res["GPU"]["Tj_abs_C"], fpga=res["FPGA"]["Tj_abs_C"],
                         cage=res["CAGE"]["Tj_abs_C"],
                         imbalance_frac=res["energy"]["imbalance_frac"]))
        best = (res, mesh, temps, films)
        print("[cage %s] n_elem=%d  GPU=%.2f C  FPGA=%.2f C  CAGE=%.2f C  imbal=%.1e"
              % (lbl, res["mesh"]["n_elem"], res["GPU"]["Tj_abs_C"],
                 res["FPGA"]["Tj_abs_C"], res["CAGE"]["Tj_abs_C"],
                 res["energy"]["imbalance_frac"]))

    res = best[0]
    best_mc = ladder[-1][2]          # finest max_cell for the same-grid control
    dg = abs(conv[-1]["gpu"] - conv[-2]["gpu"]) / conv[-1]["gpu"]
    dc = abs(conv[-1]["cage"] - conv[-2]["cage"]) / conv[-1]["cage"]

    # 3) same-grid control: cage geometry + film present but 0 W, at the finest
    #    level -> isolates the true CONDUCTION coupling of the 80 W from the
    #    mesh-grid change that adding the cage footprint causes everywhere.
    ctrl, _, _, _ = run(add_cage=True, cage_power=0.0, target_z_mm=ladder[-1][1],
                        max_cell_mm=best_mc, base_target_z_mm=ladder[-1][3],
                        name="cage_L2_0W")
    print("[control cage 0W same-grid] GPU=%.2f C  FPGA=%.2f C"
          % (ctrl["GPU"]["Tj_abs_C"], ctrl["FPGA"]["Tj_abs_C"]))

    # --- analytical anchors ---
    cage = res["CAGE"]
    per = res["energy"]["per_film_W"]
    q_cage_fin = per["cage_sink"]                       # W actually out the fins
    R_cage_air = 1.0 / CAGE_G_EFF                       # K/W
    dT_cage_air_pred = q_cage_fin * R_cage_air          # fin-base rise vs inlet
    A_cage = (CAGE_FP_MM[1] - CAGE_FP_MM[0]) * (CAGE_FP_MM[3] - CAGE_FP_MM[2]) * MM * MM
    R_block = (CAGE_H_MM * MM) / (K_CAGE * A_cage)      # full-height conduction
    dT_block_pred = 0.5 * CAGE_POWER_W * R_block        # uniform src -> half-height
    anchors = dict(
        cage_air_side=dict(R_KperW=R_cage_air, q_through_fins_W=q_cage_fin,
                           dT_predicted_K=dT_cage_air_pred,
                           fin_base_FE_K=cage["fin_base_mean_rise_K"],
                           rel_err=abs(dT_cage_air_pred - cage["fin_base_mean_rise_K"])
                           / dT_cage_air_pred,
                           note="only ~%.0f%% of the 80 W leaves via the fins; "
                                "the rest spreads into the PCB (bottom film + "
                                "lateral), so Q_fin < 80 W" % (100 * q_cage_fin / CAGE_POWER_W)),
        cage_block_conduction=dict(R_KperW=R_block, dT_predicted_K=dT_block_pred,
                                   Tj_minus_finbase_FE_K=cage["Tj_rise_K"]
                                   - cage["fin_base_mean_rise_K"]),
        cage_junction_to_air=dict(R_KperW=cage["Tj_rise_K"] / CAGE_POWER_W),
    )
    preheat = air_preheat_correction(res)

    # --- coupling: cage HEAT effect on GPU/FPGA (same grid, 80 W vs 0 W) ---
    coupling = dict(
        GPU_dT_from_cage_heat_K=res["GPU"]["Tj_abs_C"] - ctrl["GPU"]["Tj_abs_C"],
        FPGA_dT_from_cage_heat_K=res["FPGA"]["Tj_abs_C"] - ctrl["FPGA"]["Tj_abs_C"],
        GPU_Tj_cage0W_C=ctrl["GPU"]["Tj_abs_C"],
        FPGA_Tj_cage0W_C=ctrl["FPGA"]["Tj_abs_C"],
        note="same-grid 80 W vs 0 W isolates the PCB-conduction coupling of the "
             "cage's heat (both films to ambient inlet); the air-preheat term "
             "below is the separate, dominant downstream-air penalty.")

    gate = dict(
        total_applied_heat_W=res["energy"]["Q_in_W"],
        total_applied_heat_matches=(abs(res["energy"]["Q_in_W"] - 430.0) < 1e-6),
        source_from_mesh_W=res["coverage"]["total_source_W"],
        source_matches=(abs(res["coverage"]["total_source_W"] - 430.0) < 1e-6),
        material_coverage_ok=res["coverage"]["material_coverage_ok"],
        heat_removal_path_present=(len(best[3][0]["faces"]) > 0
                                   and len(best[3][1]["faces"]) > 0),
        finite_temperatures=res["finite_temperatures"],
        energy_balance_imbalance_frac=res["energy"]["imbalance_frac"],
        energy_balance_ok=(res["energy"]["imbalance_frac"] < 1e-4),
        cage_air_anchor_rel_err=anchors["cage_air_side"]["rel_err"],
        cage_anchor_ok=(anchors["cage_air_side"]["rel_err"] < 0.15),
        mesh_convergence_GPU_rel_change=dg,
        mesh_convergence_CAGE_rel_change=dc,
        mesh_converged=(dg < 0.02 and dc < 0.02),
    )
    gate["ALL_PASS"] = all(v for k, v in gate.items()
                           if k.endswith("_ok") or k.endswith("matches")
                           or k in ("finite_temperatures", "mesh_converged",
                                    "heat_removal_path_present"))

    report = dict(
        case="expansion10_cage_400lfm",
        design=dict(
            main_sink="58-fin Cu vapor-chamber (Expansion9 optimum), h_top=%.1f" % MAIN_H_TOP,
            cage_block=dict(material="aluminium_6063", k_WmK=K_CAGE,
                            footprint_mm=list(CAGE_FP_MM[:2]) + list(CAGE_FP_MM[2:]),
                            height_mm=CAGE_H_MM, power_W=CAGE_POWER_W,
                            power_mode="uniform_volumetric"),
            cage_sink=dict(material="copper", n_fins=47, pitch_mm=2.0,
                           thickness_mm=0.5, height_mm=16.05, length_mm=80.0,
                           h_top_Wm2K=CAGE_H_TOP, G_eff_WperK=CAGE_G_EFF,
                           source="Elmer CFD unit cell @400 LFM")),
        airflow=dict(LFM=400, m_per_s=2.032),
        result=dict(GPU_Tj_C=res["GPU"]["Tj_abs_C"], GPU_rise_K=res["GPU"]["Tj_rise_K"],
                    FPGA_Tj_C=res["FPGA"]["Tj_abs_C"], FPGA_rise_K=res["FPGA"]["Tj_rise_K"],
                    CAGE_Tj_C=res["CAGE"]["Tj_abs_C"], CAGE_rise_K=res["CAGE"]["Tj_rise_K"],
                    cage_fin_base_rise_K=res["CAGE"]["fin_base_mean_rise_K"],
                    ambient_C=AMBIENT_C),
        baseline_no_cage=dict(GPU_Tj_C=base["GPU"]["Tj_abs_C"],
                              FPGA_Tj_C=base["FPGA"]["Tj_abs_C"]),
        cage_conduction_coupling=coupling,
        air_preheat_correction=preheat,
        analytical_anchors=anchors,
        energy_split_W=res["energy"]["per_film_W"],
        mesh_convergence=conv,
        validation_gate=gate,
    )
    (OUT_ROOT / "validation_report.json").write_text(json.dumps(report, indent=2))
    print("\n=== VALIDATION GATE ===")
    for k, v in gate.items():
        print("  %-40s %s" % (k, v))
    print("\nRESULT @400 LFM (conduction-coupled solve, films to ambient inlet):")
    print("  GPU  Tj = %.1f C (rise %.1f K)" % (res["GPU"]["Tj_abs_C"], res["GPU"]["Tj_rise_K"]))
    print("  FPGA Tj = %.1f C (rise %.1f K)" % (res["FPGA"]["Tj_abs_C"], res["FPGA"]["Tj_rise_K"]))
    print("  CAGE Tj = %.1f C (rise %.1f K)  [transceivers, 80 W]" % (res["CAGE"]["Tj_abs_C"], res["CAGE"]["Tj_rise_K"]))
    print("  air-preheat penalty on downstream sink: +%.1f K (mixed-mean) ->"
          " GPU %.1f C" % (preheat["dT_air_preheat_mixed_K"],
                           preheat["GPU_Tj_corrected_C"]))
    print("wrote", OUT_ROOT / "validation_report.json")
    return report


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "one"
    if cmd == "one":
        r, *_ = run(add_cage=True, name="cage")
        print(json.dumps(r, indent=2))
    elif cmd == "baseline":
        r, *_ = run(add_cage=False, name="baseline")
        print(json.dumps(r, indent=2))
    elif cmd == "final":
        final()
