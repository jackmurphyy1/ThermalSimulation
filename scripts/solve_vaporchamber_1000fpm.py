#!/usr/bin/env python3
"""Optimal vapor-chamber + finned heat sink for the Expansion8 GPU(300W)+FPGA(50W)
stack, forced air at 1000 ft/min (5.08 m/s).

This is a thin wrapper over the validated dual-chip pipeline
(solve_gpu_fpga_dualchip.py).  The package/PCB/BGA/stiffener physics are reused
UNCHANGED; only the top-side heat sink is redesigned:

  * base spreader   : a thin (6-8 mm) high-k plate replacing the 27 mm Al block.
                      base_k selects the technology:
                        201  = solid aluminium 6063   (spreading-limited)
                        390  = solid copper
                        >=5000 = VAPOR CHAMBER effective k (near-isothermal)
  * fin array       : represented by an effective top film h_top_equiv from the
                      CFD-calibrated finned_h_model.py (fins are not meshed; the
                      film reproduces the finned-array + airflow conductance).
  * footprint       : parametric base L x W (wider base -> larger fin field ->
                      lower air-side dT).  Centred on the shared PCB.

The base-top film is applied to the topmost element of the SPREADER (by part
name, so it works for any base material -- the parent selector keyed on Al only).

Usage:
  .venv/bin/python scripts/solve_vaporchamber_1000fpm.py sweep
  .venv/bin/python scripts/solve_vaporchamber_1000fpm.py final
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
from solve_stack_case import CCX, DELTA, MM, parse_frd_temps  # noqa: E402
import frd_hex_to_vtu as V                             # noqa: E402
import finned_h_model as FM                            # noqa: E402

OUT_ROOT = HERE.parent / "ThermalSimExpansion9" / "thermal_runs" / "vc_1000fpm"

# the redesigned model this study produces (built by build_vaporchamber_fcstd.py)
OPT_FCSTD = "ThermalSimExpansion9/Heatsink2_Optimal.FCStd"

AMBIENT_C = 25.0
BOTTOM_H = 15.0           # PCB-bottom board-side film (unchanged from baseline)

# Footprint helper: base centred on the shared PCB (PCB1 y-centre 18.73 mm), L
# along flow (X).  Returns (x0, x1, y0, y1) in metres.
PCB_YC = 0.5 * (-40.306 + 77.768)     # 18.731 mm
BASE_X0_MM = 11.98                    # keep the original leading edge over the pkgs


def base_footprint(L_mm=210.0, W_mm=110.0):
    x0 = BASE_X0_MM
    x1 = x0 + L_mm
    y0 = PCB_YC - 0.5 * W_mm
    y1 = PCB_YC + 0.5 * W_mm
    return (x0 * MM, x1 * MM, y0 * MM, y1 * MM)


def combined_case_vc(target_z_mm=0.30, base_k=8000.0, base_h_mm=8.0,
                     footprint=None, base_target_z_mm=1.0, top_h=863.0,
                     name="vc_1000fpm"):
    """Expansion8 dual-chip stack with a parametric spreader + fin-film top."""
    case = D.combined_case(target_z_mm=target_z_mm,
                           block_target_z_mm=base_target_z_mm)
    blk = case["layers"][-1]
    if blk.get("name") != "combined_block":
        raise RuntimeError("expected combined_block as the top layer")

    fp = footprint if footprint is not None else base_footprint()
    blk["t"] = base_h_mm * MM
    blk["nz"] = max(1, int(math.ceil(base_h_mm / base_target_z_mm - 1e-9)))
    blk["parts"] = [D._p("combined_block", [fp], ("iso", base_k))]

    case["films"] = [dict(at="zmax", h=float(top_h)), dict(at="zmin", h=BOTTOM_H)]
    case["name"] = name
    case["fcstd"] = OPT_FCSTD
    case["_base"] = dict(base_k=base_k, base_h_mm=base_h_mm, top_h=top_h,
                         footprint_mm=[v / MM for v in fp],
                         L_mm=(fp[1] - fp[0]) / MM, W_mm=(fp[3] - fp[2]) / MM)
    return case


def base_top_faces(mesh):
    """Topmost element of the SPREADER per (x,y) column, by part name.

    Works for any base material (the parent heatsink_top_faces() keyed on the
    aluminium conductivity and would miss a copper / vapor-chamber base).
    """
    coord = {n[0]: n for n in mesh["nodes"]}
    keys = [k for k in mesh["elems_by_part"] if "combined_block" in k]
    col_top = {}
    for k in keys:
        for e in mesh["elems_by_part"][k]:
            n1, n7 = coord[e[1]], coord[e[7]]
            xc = round(0.5 * (n1[1] + n7[1]), 7)
            yc = round(0.5 * (n1[2] + n7[2]), 7)
            zc = 0.5 * (n1[3] + n7[3])
            cur = col_top.get((xc, yc))
            if cur is None or zc > cur[0]:
                col_top[(xc, yc)] = (zc, e[0])
    return [eid for _, eid in col_top.values()]


def run_vc(target_z_mm=0.30, max_cell_mm=2.0, base_k=8000.0, base_h_mm=8.0,
           footprint=None, top_h=863.0, base_target_z_mm=1.0, name="vc_1000fpm",
           out_root=None, write_vtu=True, extra=None):
    S.MAX_CELL = max_cell_mm * MM
    case = combined_case_vc(target_z_mm=target_z_mm, base_k=base_k,
                            base_h_mm=base_h_mm, footprint=footprint,
                            base_target_z_mm=base_target_z_mm, top_h=top_h,
                            name=name)
    out = (Path(out_root) if out_root else OUT_ROOT) / name
    out.mkdir(parents=True, exist_ok=True)

    mesh = P.build_mesh(case)
    mesh["top_faces"] = base_top_faces(mesh)
    if not mesh["top_faces"]:
        raise RuntimeError("no spreader-top faces selected for the film")
    deck = P.write_deck(case, mesh)
    # NB: build paths by concatenation, not Path.with_suffix -- a job name with a
    # dot (e.g. "p1.6") would make with_suffix strip everything after the dot.
    job = out / name
    (out / (name + ".inp")).write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    log = subprocess.run([CCX, name], capture_output=True, text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = out / (name + ".frd")
    if not frd.exists():
        print("[vc] CCX FAILED -- see ccx_stdout.txt")
        print(log.stdout[-1500:])
        return None

    temps = parse_frd_temps(frd)
    if not temps:
        print("[vc] no temperatures parsed")
        return None

    gpu_src = D._src_nodes(mesh, want_fpga=False)
    fpga_src = D._src_nodes(mesh, want_fpga=True)
    gpu_tj = max(temps[n] for n in gpu_src)
    fpga_tj = max(temps[n] for n in fpga_src)
    tmax, tmin = max(temps.values()), min(temps.values())

    q_out, per = P.energy_out(case, mesh, temps)
    q_in = case["source_W"]

    # base-top mean rise (spreading uniformity metric for the vapor chamber)
    coord = {n[0]: n for n in mesh["nodes"]}
    top_node_rise = [temps[n] for n in mesh["top_nodes"]]
    base_top_mean = sum(top_node_rise) / len(top_node_rise)
    base_top_spread = max(top_node_rise) - min(top_node_rise)

    result = dict(
        case=name, fcstd=case["fcstd"],
        design=case["_base"],
        airflow=dict(ft_per_min=1000.0, m_per_s=1000.0 * FM.FPM_TO_MS),
        mesh=dict(target_z_mm=target_z_mm, max_cell_mm=max_cell_mm,
                  base_target_z_mm=base_target_z_mm,
                  n_nodes=len(mesh["nodes"]), n_elem=nelem),
        power_W=dict(total=q_in, gpu=D.GPU_POWER_W,
                     gpu_per_chiplet=D.GPU_POWER_W / 2.0, fpga=D.FPGA_POWER_W),
        ambient_C=AMBIENT_C, top_film_h=top_h,
        GPU=dict(Tj_rise_K=gpu_tj, Tj_abs_C=gpu_tj + AMBIENT_C),
        FPGA=dict(Tj_rise_K=fpga_tj, Tj_abs_C=fpga_tj + AMBIENT_C),
        Tmax_abs_C=tmax + AMBIENT_C, Tmin_abs_C=tmin + AMBIENT_C,
        base_top=dict(mean_rise_K=base_top_mean, spread_K=base_top_spread),
        energy=dict(Q_in_W=q_in, Q_out_W=q_out, Q_top_W=per.get("zmax"),
                    Q_bottom_W=per.get("zmin"),
                    imbalance_frac=abs(q_out - q_in) / q_in),
        finite_temperatures=all(abs(v) < 1e6 for v in temps.values()),
    )
    if extra:
        result.update(extra)
    (out / "result.json").write_text(json.dumps(result, indent=2))

    if write_vtu:
        vmesh = dict(nodes=mesh["nodes"], elems_by_layer=mesh["elems_by_part"])
        info = V.write_vtu(vmesh, temps, out / (name + ".vtu"))
        result["vtu"] = str(info["vtu"])

    return result, mesh, temps


U_1000FPM = 1000.0 * FM.FPM_TO_MS      # 5.08 m/s


def _h_top_for(W_mm, H_mm, pitch_mm, base_h_mm, k_fin=390.0):
    r = FM.finned(U_1000FPM, W_mm * 1e-3, H_mm * 1e-3, L=0.210,
                  pitch=pitch_mm * 1e-3, fin_t=pitch_mm / 2.0 * 1e-3,
                  k_fin=k_fin, base_t=base_h_mm * 1e-3, clearance=0.004)
    return r.h_top_equiv, r


def sweep():
    """Design sweep: base technology x fin design, GPU/FPGA Tj at 1000 fpm."""
    rows = []
    base_h = 8.0

    # --- Part A: base technology (fixed fin design W110/H40/p1.2) ---
    h863, fr = _h_top_for(110, 40, 1.2, base_h)
    for tag, k in (("aluminium_k201", 201.0), ("copper_k390", 390.0),
                   ("vaporchamber_k8000", 8000.0)):
        fp = base_footprint(210.0, 110.0)
        res, _, _ = run_vc(base_k=k, base_h_mm=base_h, footprint=fp, top_h=h863,
                           name="A_%s" % tag, write_vtu=False,
                           extra=dict(sweep="base_tech", fin="W110H40p1.2",
                                      h_top_equiv=h863))
        rows.append(dict(group="A_base_tech", tag=tag, base_k=k,
                         W_mm=110, H_mm=40, pitch_mm=1.2, h_top=h863,
                         gpu=res["GPU"]["Tj_rise_K"], fpga=res["FPGA"]["Tj_rise_K"],
                         base_spread=res["base_top"]["spread_K"],
                         gpu_abs=res["GPU"]["Tj_abs_C"]))
        print("[A] %-20s k=%6.0f -> GPU %.2f K  FPGA %.2f K  base_spread %.2f K"
              % (tag, k, res["GPU"]["Tj_rise_K"], res["FPGA"]["Tj_rise_K"],
                 res["base_top"]["spread_K"]))

    # --- Part B: fin design (fixed vapor-chamber base k=8000) ---
    fin_designs = [(80, 30, 1.6), (110, 30, 1.6), (110, 40, 1.6),
                   (110, 40, 1.2), (115, 42, 1.0)]
    for W, H, p in fin_designs:
        h_top, fr = _h_top_for(W, H, p, base_h)
        fp = base_footprint(210.0, float(W))
        tag = "W%dH%dp%02d" % (W, H, int(round(p * 10)))
        res, _, _ = run_vc(base_k=8000.0, base_h_mm=base_h, footprint=fp,
                           top_h=h_top, name="B_%s" % tag, write_vtu=False,
                           extra=dict(sweep="fin_design", fin=tag,
                                      h_top_equiv=h_top, G_eff=fr.G_eff_WperK,
                                      C_ceiling=fr.C_WperK, eps=fr.effectiveness,
                                      n_fins=fr.n_fins, warnings=fr.warnings))
        rows.append(dict(group="B_fin_design", tag=tag, base_k=8000.0,
                         W_mm=W, H_mm=H, pitch_mm=p, h_top=h_top,
                         n_fins=fr.n_fins, G_eff=fr.G_eff_WperK,
                         eps=fr.effectiveness, gpu=res["GPU"]["Tj_rise_K"],
                         fpga=res["FPGA"]["Tj_rise_K"],
                         gpu_abs=res["GPU"]["Tj_abs_C"]))
        print("[B] %-12s Nfin=%3d h_top=%4.0f Geff=%5.2f eps=%.2f -> GPU %.2f K "
              "(%.1f C)  FPGA %.2f K" % (tag, fr.n_fins, h_top, fr.G_eff_WperK,
              fr.effectiveness, res["GPU"]["Tj_rise_K"], res["GPU"]["Tj_abs_C"],
              res["FPGA"]["Tj_rise_K"]))

    # --- Part C: vapor-chamber k sensitivity (fixed best fin design) ---
    hbest, fr = _h_top_for(115, 42, 1.0, base_h)
    for k in (3000.0, 5000.0, 8000.0, 20000.0):
        fp = base_footprint(210.0, 115.0)
        res, _, _ = run_vc(base_k=k, base_h_mm=base_h, footprint=fp, top_h=hbest,
                           name="C_vck%d" % int(k), write_vtu=False,
                           extra=dict(sweep="vc_k_sensitivity", vc_k=k))
        rows.append(dict(group="C_vc_k", tag="k%d" % int(k), base_k=k,
                         W_mm=115, H_mm=42, pitch_mm=1.0, h_top=hbest,
                         gpu=res["GPU"]["Tj_rise_K"], fpga=res["FPGA"]["Tj_rise_K"],
                         base_spread=res["base_top"]["spread_K"],
                         gpu_abs=res["GPU"]["Tj_abs_C"]))
        print("[C] vc_k=%6.0f -> GPU %.2f K  base_spread %.3f K"
              % (k, res["GPU"]["Tj_rise_K"], res["base_top"]["spread_K"]))

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / "sweep_summary.json").write_text(json.dumps(rows, indent=2))
    print("\nwrote", OUT_ROOT / "sweep_summary.json")
    return rows


OPT = dict(W_mm=115.0, H_mm=42.0, pitch_mm=1.0, base_k=8000.0, base_h_mm=8.0,
           k_fin=390.0)


def _coverage_checks(mesh):
    """Material + BC coverage: every element in a material set, sources & films
    accounted."""
    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    covered = 0
    uncovered_parts = []
    powered_W = 0.0
    for key, elist in mesh["elems_by_part"].items():
        meta = mesh["part_meta"][key]
        has_mat = (meta.get("mat") is not None) or (meta.get("kind") == "iface")
        if has_mat:
            covered += len(elist)
        else:
            uncovered_parts.append(key)
        if meta.get("power"):
            powered_W += meta["power"]
    return dict(n_elem=nelem, n_elem_with_material=covered,
                material_coverage_ok=(covered == nelem and not uncovered_parts),
                uncovered_parts=uncovered_parts,
                total_source_W=powered_W,
                n_top_film_faces=len(mesh["top_faces"]),
                n_bottom_film_faces=len(mesh["bot_faces"]),
                bc_paths_ok=(len(mesh["top_faces"]) > 0
                             and len(mesh["bot_faces"]) > 0))


def final():
    """Optimal design: high-res solve + mesh convergence + analytical anchors +
    Definition-of-Done validation gate."""
    W, H, p = OPT["W_mm"], OPT["H_mm"], OPT["pitch_mm"]
    h_top, fr = _h_top_for(W, H, p, OPT["base_h_mm"], k_fin=OPT["k_fin"])
    fp = base_footprint(210.0, W)
    G_eff = fr.G_eff_WperK

    # --- mesh convergence ladder (coarse -> fine) ---
    ladder = [("L0", 2.5, 0.40), ("L1", 2.0, 0.30),
              ("L2", 1.7, 0.24), ("L3", 1.4, 0.20)]
    conv, best = [], None
    for lbl, mc, tz in ladder:
        res, mesh, temps = run_vc(
            target_z_mm=tz, max_cell_mm=mc, base_k=OPT["base_k"],
            base_h_mm=OPT["base_h_mm"], footprint=fp, top_h=h_top,
            base_target_z_mm=1.0, name="final_%s" % lbl,
            write_vtu=(lbl == "L3"),
            extra=dict(design_opt=OPT, h_top_equiv=h_top, G_eff_WperK=G_eff))
        cov = _coverage_checks(mesh)
        row = dict(level=lbl, max_cell_mm=mc, target_z_mm=tz,
                   n_elem=res["mesh"]["n_elem"], n_nodes=res["mesh"]["n_nodes"],
                   gpu=res["GPU"]["Tj_rise_K"], fpga=res["FPGA"]["Tj_rise_K"],
                   gpu_abs_C=res["GPU"]["Tj_abs_C"],
                   base_top_mean_K=res["base_top"]["mean_rise_K"],
                   base_top_spread_K=res["base_top"]["spread_K"],
                   imbalance_frac=res["energy"]["imbalance_frac"],
                   coverage=cov)
        conv.append(row)
        best = (res, cov)
        print("[final %s] n_elem=%d  GPU %.2f K (%.1f C)  FPGA %.2f K  "
              "base_mean %.2f K  imbal %.1e" %
              (lbl, row["n_elem"], row["gpu"], row["gpu_abs_C"], row["fpga"],
               row["base_top_mean_K"], row["imbalance_frac"]))

    res, cov = best
    gpu = res["GPU"]["Tj_rise_K"]
    fpga = res["FPGA"]["Tj_rise_K"]
    q_top = res["energy"]["Q_top_W"]

    # convergence: relative change of GPU Tj between the two finest levels
    dg = abs(conv[-1]["gpu"] - conv[-2]["gpu"]) / conv[-1]["gpu"]

    # --- analytical anchors (limiting cases / hand calc) ---
    R_film = 1.0 / G_eff                                  # K/W  air-side
    dT_film_pred = q_top * R_film                         # base-top rise
    base_h_m = OPT["base_h_mm"] * 1e-3
    A_base = (fp[1] - fp[0]) * (fp[3] - fp[2])            # m2
    R_vc = base_h_m / (OPT["base_k"] * A_base)            # K/W  through the VC
    dT_vc_pred = q_top * R_vc                             # ~0 (near-isothermal)
    anchors = dict(
        air_side=dict(R_film_KperW=R_film, dT_film_predicted_K=dT_film_pred,
                      dT_base_top_FE_K=res["base_top"]["mean_rise_K"],
                      rel_err=abs(dT_film_pred - res["base_top"]["mean_rise_K"])
                      / dT_film_pred),
        vapor_chamber=dict(R_vc_KperW=R_vc, dT_vc_predicted_K=dT_vc_pred,
                           base_top_spread_FE_K=res["base_top"]["spread_K"],
                           note="predicted through-VC drop ~0 -> FE base is "
                                "near-isothermal (spread small)"),
        source_to_air=dict(R_gpu_junction_to_air_KperW=gpu / D.GPU_POWER_W,
                           R_fpga_junction_to_air_KperW=fpga / D.FPGA_POWER_W),
    )

    gate = dict(
        total_applied_heat_W=res["energy"]["Q_in_W"],
        total_applied_heat_matches=(abs(res["energy"]["Q_in_W"] - 350.0) < 1e-6),
        source_from_mesh_W=cov["total_source_W"],
        heat_removal_path_present=cov["bc_paths_ok"],
        material_coverage_ok=cov["material_coverage_ok"],
        n_elem=cov["n_elem"], n_elem_with_material=cov["n_elem_with_material"],
        finite_temperatures=res["finite_temperatures"],
        energy_balance_imbalance_frac=res["energy"]["imbalance_frac"],
        energy_balance_ok=(res["energy"]["imbalance_frac"] < 1e-4),
        analytical_air_side_rel_err=anchors["air_side"]["rel_err"],
        analytical_anchor_ok=(anchors["air_side"]["rel_err"] < 0.05),
        mesh_convergence_GPU_rel_change=dg,
        mesh_converged=(dg < 0.02),
    )
    gate["ALL_PASS"] = all(v for k, v in gate.items()
                           if k.endswith("_ok") or k.endswith("matches")
                           or k in ("finite_temperatures", "mesh_converged",
                                    "heat_removal_path_present"))

    report = dict(
        case="vc_1000fpm_OPTIMAL",
        design=dict(base="vapor_chamber", base_k_eff_WmK=OPT["base_k"],
                    base_thickness_mm=OPT["base_h_mm"],
                    base_footprint_mm=[210.0, W],
                    fins=dict(material="copper", k_WmK=OPT["k_fin"],
                              n_fins=fr.n_fins, height_mm=H, thickness_mm=p / 2,
                              gap_mm=p - p / 2, pitch_mm=p, length_mm=210.0),
                    h_top_equiv_Wm2K=h_top, air_side=asdict_min(fr)),
        airflow=dict(ft_per_min=1000.0, m_per_s=U_1000FPM),
        result=dict(GPU_Tj_C=res["GPU"]["Tj_abs_C"], GPU_rise_K=gpu,
                    FPGA_Tj_C=res["FPGA"]["Tj_abs_C"], FPGA_rise_K=fpga,
                    ambient_C=AMBIENT_C, Tj_max_minus_ambient_K=gpu),
        analytical_anchors=anchors,
        mesh_convergence=conv,
        validation_gate=gate,
    )
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / "validation_report.json").write_text(json.dumps(report, indent=2))
    (OUT_ROOT / "convergence_summary.json").write_text(json.dumps(conv, indent=2))
    print("\n=== VALIDATION GATE ===")
    for k, v in gate.items():
        print("  %-40s %s" % (k, v))
    print("\nOPTIMAL: GPU Tj = %.1f C (rise %.1f K), FPGA Tj = %.1f C (rise %.1f K)"
          % (res["GPU"]["Tj_abs_C"], gpu, res["FPGA"]["Tj_abs_C"], fpga))
    print("wrote", OUT_ROOT / "validation_report.json")
    return report


def asdict_min(fr):
    return dict(G_eff_WperK=fr.G_eff_WperK, C_ceiling_WperK=fr.C_WperK,
                effectiveness=fr.effectiveness, fin_efficiency=fr.fin_eff,
                Re_Dh=fr.Re_Dh, h_channel_Wm2K=fr.h_channel,
                warnings=fr.warnings)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "dry"
    if cmd == "one":
        r = run_vc()
        print(json.dumps(r[0], indent=2))
    elif cmd == "sweep":
        sweep()
    elif cmd == "final":
        final()
