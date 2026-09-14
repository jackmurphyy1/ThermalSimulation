#!/usr/bin/env python3
"""Expansion6 dual-chip trial: GPU + FPGA on ONE shared PCB, solved together.

  * GPU  : the validated Expansion5 split-die stack (steel ring + gap TIM), driven
           at 300 W total -> 150 W per chiplet (power split by die volume, the two
           chiplets are equal, so 150 W each).
  * FPGA : a NEW stack added at the measured VSVJ1760 location (centre 36.727,
           26.731 mm): ALN substrate -> 23x23 die (50 W uniform) -> graphene
           spreader -> aluminium heat sink, using the geometry built into
           ThermalSimExpansion6/...fpga.FCStd.

The GPU geometry/physics are reused UNCHANGED from solve_pcb1_stiffener.py so the
GPU result stays comparable to every prior study.  The FPGA is overlaid on the
same structured C3D8 grid as extra material PARTS:

  * GPU contact-resistance interfaces (h) are re-expressed as equivalent DELTA-thick
    solids (k = DELTA*h -> identical conductance) so the FPGA column stays
    vertically CONTINUOUS through them (a raw *iface* band would leave a DELTA gap
    under the FPGA and float it).
  * every GPU band is split at the FPGA's Z break-points (1.8, 2.58, 4.08, 7.8 mm)
    and the FPGA material for that Z is appended; the 50 W is spread across the die
    sub-bands by thickness (== uniform volumetric).
  * the top convection film (forced air, h=1200) is applied to the topmost
    ALUMINIUM element of EACH column, so BOTH heat-sink tops are cooled (the base
    solver only films the single global top band).

FPGA interfaces are modelled as ideal/bonded (the FCStd seats every FPGA layer with
a 0.0 mm gap, no TIM); the GPU keeps its measured contact resistances.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_pcb1_stiffener as P                       # noqa: E402  (GPU model)
import solve_splitdies_powersweep as S                 # noqa: E402  (grid helpers)
from solve_stack_case import CCX, DELTA, MM, parse_frd_temps  # noqa: E402
import frd_hex_to_vtu as V                             # noqa: E402

# ---------------------------------------------------------------------------
# FPGA geometry (mm) -- measured VSVJ1760 placement, matches the Expansion6 FCStd
FCX, FCY = 36.727, 26.731
FPGA_ALN_FP = P.rect_at(FCX, FCY, 20.0, 20.0)          # 40 x 40 substrate/graphene/HS
FPGA_DIE_FP = P.rect_at(FCX, FCY, 11.5, 11.5)          # 23 x 23 die
FPGA_WINDOW_FP = P.rect_at(FCX, FCY, 14.5, 14.5)       # 29 mm stiffener-ring window (TIM)
_FPGA_RING_OUT = P.rect_at(FCX, FCY, 19.5825, 19.5825) # 39.165 mm ring outer (VSVJ1760)


def _fpga_ring_frame():
    """FPGA steel ring as 4 non-overlapping rectangles (outer minus window)."""
    ox0, ox1, oy0, oy1 = _FPGA_RING_OUT
    wx0, wx1, wy0, wy1 = FPGA_WINDOW_FP
    return [(ox0, wx0, oy0, oy1), (wx1, ox1, oy0, oy1),
            (wx0, wx1, oy0, wy0), (wx0, wx1, wy1, oy1)]


FPGA_RING_FRAME = _fpga_ring_frame()
FPGA_TIM_GAP_MM = 0.57     # ring top (1.35) - die (0.78): TIM plug flush with ring top

GPU_POWER_W = 300.0
FPGA_POWER_W = 50.0

# Combined single-block heat sink (Expansion8): ONE aluminium block spanning both
# packages, replacing the two per-chip heat sinks. Footprint from the Expansion8
# FCStd (CombinedHeatsink) in the shared PCB frame; 27 mm tall (Z along stack).
COMBINED_BLOCK_FP = (11.98 * MM, 221.98 * MM, -15.73 * MM, 64.27 * MM)
COMBINED_BLOCK_H_MM = 27.0
# The block is thick aluminium (k=201) with a mild vertical gradient, so it is
# meshed with its OWN coarse through-thickness target, independent of the fine
# chip-stack target_z (a 27 mm block at target_z=0.24 would be ~113 layers).
BLOCK_TARGET_Z_MM = 2.0

# FPGA package BGA (measured FPGAwithBGA_Array.FCStd): 1760 balls, dia 0.60 mm,
# pitch 0.92 mm, gap 0.60 mm; homogenized slab over the 40 mm-sq ALN footprint.
FPGA_BGA_SLAB = P.bga_slab(1760, 0.92, 0.60, 0.60, 40.0)
GPU_BGA_SLAB = P.GPU_BGA_SLAB

# The homogenized BGA slab (common P.BGA_T thickness) is inserted between the
# shared PCB top (1.50 mm) and each package substrate, raising the whole FPGA
# stack by BGA_T.  Segments are rebuilt from layer thicknesses so the shift is
# applied once, in one place.
FZ_PCB_TOP = 1.50
BGA_T_MM = P.BGA_T / MM


def _p(name, regions, mat, power=0.0):
    return dict(name=name, regions=regions, mat=mat, power=power)


def _build_fpga_segs(spreader=True, heatsink=True, seat_z_mm=None,
                     bga_t_mm=None, bga_slab=None):
    """Absolute-Z FPGA bands: (z0, z1, [part,...]); BGA slab first.

    spreader=True  -> legacy stack: ALN -> die -> graphene spreader -> heat sink
                      (graphene sits directly on the die; no ring/TIM modelled).
    spreader=False -> graphite removed: a TIM plug fills die-top up to the
                      stiffener-ring top (flush), the steel ring frames it, and
                      the aluminium heat sink rests directly on that ring/TIM top.
    heatsink=False -> omit the FPGA's own aluminium heat sink (combined-block
                      model). If seat_z_mm is given AND exceeds the FPGA ring/TIM
                      top, a thin CERAMIC riser lifts the FPGA contact plane to
                      seat_z_mm (a fallback for a height mismatch); with the
                      FCStd-exact BGA height the two chips already meet at 3.75 mm
                      so no riser is emitted.
    bga_t_mm / bga_slab -> override the FPGA BGA band height and slab. The
                      combined-block model passes the FCStd-measured 0.60 mm (vs
                      the legacy common 0.50 mm) so the FPGA ring/TIM top lands at
                      Z=3.75 mm, flush with the GPU and the block bottom. Because
                      bga_slab() preserves the true conductance for ANY band
                      height, this is a purely geometric correction.
    """
    bt = bga_t_mm if bga_t_mm is not None else BGA_T_MM
    slab = bga_slab if bga_slab is not None else FPGA_BGA_SLAB
    segs = []
    z = FZ_PCB_TOP
    segs.append((z, z + bt,
                 [_p("fpga_bga", [FPGA_ALN_FP],
                     ("ortho", slab["k_ip"], slab["k_z"]))]))
    z += bt
    segs.append((z, z + 0.30, [_p("fpga_aln", [FPGA_ALN_FP], ("iso", P.K_CERAMIC))]))
    z += 0.30
    if spreader:
        segs.append((z, z + 0.78, [_p("fpga_die", [FPGA_DIE_FP],
                                       ("iso", P.K_SILICON), FPGA_POWER_W)]))
        z += 0.78
        segs.append((z, z + 1.50, [_p("fpga_graph", [FPGA_ALN_FP],
                                       ("ortho", P.K_GRAPHENE_IN, P.K_GRAPHENE_Z))]))
        z += 1.50
        if heatsink:
            segs.append((z, z + 3.72, [_p("fpga_hsink", [FPGA_ALN_FP],
                                          ("iso", P.K_AL6063))]))
            z += 3.72
    else:
        # die height: Si die, TIM filling the window around it, steel ring frame
        segs.append((z, z + 0.78, [
            _p("fpga_die", [FPGA_DIE_FP], ("iso", P.K_SILICON), FPGA_POWER_W),
            _p("fpga_tim_die", [FPGA_WINDOW_FP], ("iso", P.K_TIM)),
            _p("fpga_ring_die", FPGA_RING_FRAME, ("iso", P.K_STEEL)),
        ]))
        z += 0.78
        # TIM plug flush to the ring top (die gone) + steel ring frame
        segs.append((z, z + FPGA_TIM_GAP_MM, [
            _p("fpga_tim_gap", [FPGA_WINDOW_FP], ("iso", P.K_TIM)),
            _p("fpga_ring_gap", FPGA_RING_FRAME, ("iso", P.K_STEEL)),
        ]))
        z += FPGA_TIM_GAP_MM
        if heatsink:
            # aluminium heat sink rests directly on the ring/TIM top
            segs.append((z, z + 3.72, [_p("fpga_hsink", [FPGA_ALN_FP],
                                          ("iso", P.K_AL6063))]))
            z += 3.72
        elif seat_z_mm is not None and seat_z_mm > z + 1e-9:
            # combined-block model: lift the FPGA contact plane to the GPU
            # ring/TIM plane with a thin ceramic riser (negligible resistance)
            segs.append((z, seat_z_mm, [_p("fpga_riser", [FPGA_ALN_FP],
                                           ("iso", P.K_CERAMIC))]))
            z = seat_z_mm
    return segs


FPGA_SEGS = _build_fpga_segs()
FPGA_BREAKS_MM = sorted({s[0] for s in FPGA_SEGS} | {s[1] for s in FPGA_SEGS})


def _fpga_parts(segs, zmid_mm, sub_t_m):
    """FPGA parts occupying the band whose midpoint is zmid_mm ([] if bare)."""
    for z0, z1, parts in segs:
        if z0 < zmid_mm < z1:
            seg_t = (z1 - z0) * MM
            out = []
            for pt in parts:
                power = (pt["power"] * (sub_t_m / seg_t)) if pt.get("power") else None
                out.append(dict(name=pt["name"], regions=pt["regions"],
                                mat=pt["mat"], power=power))
            return out
    return []


def _merge_gpu_fpga(cs_layers, segs, target_z_mm):
    """Overlay FPGA segs onto the GPU layer stack on a shared z-grid.

    Returns new_layers: every GPU band split at the FPGA z break-points, with the
    FPGA material for that Z appended and ifaces re-expressed as DELTA solids.
    """
    breaks = sorted({s[0] for s in segs} | {s[1] for s in segs})
    new_layers = []
    z = 0.0
    idx = 0
    for L in cs_layers:
        if L["kind"] == "iface":                       # -> equivalent DELTA solid
            t = DELTA
            base_parts = [dict(name=L["name"], regions=L["regions"],
                               mat=("iso", DELTA * L["h"]), power=None)]
        else:
            t = L["t"]
            base_parts = [dict(name=p["name"], regions=p["regions"],
                               mat=p.get("mat"), power=p.get("power"))
                          for p in P._parts_of(L)]
        za, zb = z, z + t
        z = zb
        bps = sorted(b * MM for b in breaks if za + 1e-12 < b * MM < zb - 1e-12)
        edges = [za] + bps + [zb]
        for s in range(len(edges) - 1):
            e0, e1 = edges[s], edges[s + 1]
            sub_t = e1 - e0
            frac = sub_t / t
            parts = [dict(name=bp["name"], regions=bp["regions"], mat=bp["mat"],
                          power=(bp["power"] * frac if bp["power"] else None))
                     for bp in base_parts]
            parts.extend(_fpga_parts(segs, 0.5 * (e0 + e1) / MM, sub_t))
            idx += 1
            nz = max(1, int(math.ceil(sub_t / (target_z_mm * MM) - 1e-9)))
            new_layers.append(dict(kind="solid",
                                   name="Z%02d_%s" % (idx, base_parts[0]["name"]),
                                   t=sub_t, nz=nz, parts=parts))
    return new_layers


def dual_case(target_z_mm=0.30, spreader=True):
    """Augment the validated GPU case with the FPGA stack on the same grid.

    spreader=False removes the graphite from BOTH packages: the GPU heat sink
    rests on its ring/TIM (via case_stiffener) and the FPGA gets a flush TIM
    plug + steel ring with the aluminium heat sink on top.
    """
    cs = P.case_stiffener(GPU_POWER_W, target_z_mm=target_z_mm, bga=True,
                          spreader=spreader)
    segs = _build_fpga_segs(spreader)
    cs["layers"] = _merge_gpu_fpga(cs["layers"], segs, target_z_mm)
    cs["name"] = "gpu300_fpga50_dualchip" + ("" if spreader else "_nographite")
    cs["fcstd"] = "ThermalSimExpansion6/thermal_hypercard_gpu_ceramic_pcb_stiffener_fpga.FCStd"
    cs["source_W"] = GPU_POWER_W + FPGA_POWER_W
    return cs


def combined_case(target_z_mm=0.30, block_target_z_mm=BLOCK_TARGET_Z_MM):
    """Dual-chip stack with ONE aluminium block spanning both packages.

    Geometry matches the Expansion8 FCStd EXACTLY: both packages' stiffener-ring
    / TIM tops land at Z=3.75 mm and the single 210x80x27 mm aluminium block
    (CombinedHeatsink) seats flat on both (block 3.75 -> 30.75 mm). The FCStd
    per-layer heights are used -- GPU BGA 0.45 mm + gap 0.53 mm, FPGA BGA 0.60 mm
    -- instead of the legacy solver's inflated stack (which topped the GPU at
    4.22 mm and needed a riser). Both per-chip heat sinks and all graphite are
    removed; the shared block gives lateral GPU<->FPGA coupling. Only the block
    top (forced air, h) and the PCB bottom are filmed (block sides adiabatic ->
    conservative, and matches the two-heat-sink baseline's top-only cooling).

    BGA-height changes are purely geometric: bga_slab() reproduces the true array
    conductance for ANY band height, so only the GPU gap correction (0.95->0.53,
    removing ~0.42 mm of spurious TIM/ring that the legacy stack carried) changes
    the physics -- toward the FCStd truth.
    """
    gpu_slab = P.bga_slab(5925, 0.92, 0.45, 0.45, 71.5, band_mm=0.45)
    cs = P.case_stiffener(GPU_POWER_W, target_z_mm=target_z_mm, bga=True,
                          spreader=False, heatsink=False,
                          bga_t_mm=0.45, gap_t_mm=0.53, bga_slab=gpu_slab)
    seat_m = sum(DELTA if L["kind"] == "iface" else L["t"] for L in cs["layers"])
    seat_mm = seat_m / MM

    fpga_slab = P.bga_slab(1760, 0.92, 0.60, 0.60, 40.0, band_mm=0.60)
    segs = _build_fpga_segs(spreader=False, heatsink=False,
                            bga_t_mm=0.60, bga_slab=fpga_slab)
    fpga_top_mm = segs[-1][1]
    if abs(fpga_top_mm - seat_mm) > 1e-6:
        raise ValueError("combined_case: GPU top %.4f mm != FPGA top %.4f mm "
                         "(block would not seat flat)" % (seat_mm, fpga_top_mm))

    new_layers = _merge_gpu_fpga(cs["layers"], segs, target_z_mm)

    # single aluminium block on top of the shared seat plane (own coarse nz)
    block_t = COMBINED_BLOCK_H_MM * MM
    nzb = max(1, int(math.ceil(block_t / (block_target_z_mm * MM) - 1e-9)))
    new_layers.append(dict(
        kind="solid", name="combined_block", t=block_t, nz=nzb,
        parts=[_p("combined_block", [COMBINED_BLOCK_FP], ("iso", P.K_AL6063))]))

    cs["layers"] = new_layers
    cs["films"] = [dict(at="zmax", h=1200.0), dict(at="zmin", h=15.0)]
    cs["name"] = "gpu300_fpga50_combined_block"
    cs["fcstd"] = ("ThermalSimExpansion8/thermal_hypercard_gpu_ceramic_pcb_"
                   "stiffener_fpga_nographite_combined_heatsink.FCStd")
    cs["source_W"] = GPU_POWER_W + FPGA_POWER_W
    cs["combined_block"] = dict(seat_z_mm=seat_mm, height_mm=COMBINED_BLOCK_H_MM,
                                block_target_z_mm=block_target_z_mm, n_block_nz=nzb,
                                footprint_mm=[v / MM for v in COMBINED_BLOCK_FP])
    return cs


def heatsink_top_faces(mesh):
    """Per-column topmost ALUMINIUM element -> the exposed heat-sink top faces.

    Cools BOTH heat sinks (GPU top ~8.2 mm, FPGA top ~7.8 mm) while leaving the
    bare PCB top uncooled, matching the base model's heat-sink-only top film.
    """
    coord = {n[0]: n for n in mesh["nodes"]}
    al_keys = [k for k, m in mesh["part_meta"].items()
               if m.get("mat") and m["mat"][0] == "iso"
               and abs(m["mat"][1] - P.K_AL6063) < 1e-9]
    col_top = {}
    for k in al_keys:
        for e in mesh["elems_by_part"][k]:
            n1, n7 = coord[e[1]], coord[e[7]]
            xc = round(0.5 * (n1[1] + n7[1]), 7)
            yc = round(0.5 * (n1[2] + n7[2]), 7)
            zc = 0.5 * (n1[3] + n7[3])
            cur = col_top.get((xc, yc))
            if cur is None or zc > cur[0]:
                col_top[(xc, yc)] = (zc, e[0])
    return [eid for _, eid in col_top.values()]


def _src_nodes(mesh, want_fpga):
    nodes = set()
    for key, meta in mesh["part_meta"].items():
        if not meta.get("power"):
            continue
        pname = key.split("__")[-1]
        if pname.startswith("fpga") != want_fpga:
            continue
        for e in mesh["elems_by_part"][key]:
            nodes.update(e[1:])
    return nodes


OUT_ROOT = HERE.parent / "ThermalSimExpansion6" / "thermal_runs"


def run(target_z_mm=0.30, max_cell_mm=2.0, write_vtu=True, name=None, out_root=None,
        top_h=None, spreader=True, combined=False, block_target_z_mm=BLOCK_TARGET_Z_MM):
    S.MAX_CELL = max_cell_mm * MM
    if combined:
        case = combined_case(target_z_mm, block_target_z_mm=block_target_z_mm)
    else:
        case = dual_case(target_z_mm, spreader=spreader)
    if name:
        case["name"] = name
    if top_h is not None:
        for f in case["films"]:
            if f["at"] == "zmax":
                f["h"] = float(top_h)
    out = (Path(out_root) if out_root else OUT_ROOT) / case["name"]
    out.mkdir(parents=True, exist_ok=True)

    mesh = P.build_mesh(case)
    mesh["top_faces"] = heatsink_top_faces(mesh)       # cool BOTH heat sinks
    deck = P.write_deck(case, mesh)
    job = out / case["name"]
    job.with_suffix(".inp").write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    log = subprocess.run([CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = job.with_suffix(".frd")
    if not frd.exists():
        print("[dualchip] CCX FAILED -- see ccx_stdout.txt")
        print(log.stdout[-1500:])
        return None

    temps = parse_frd_temps(frd)
    if not temps:
        print("[dualchip] no temperatures parsed")
        return None

    amb = case["ambient_C"]
    gpu_src = _src_nodes(mesh, want_fpga=False)
    fpga_src = _src_nodes(mesh, want_fpga=True)
    gpu_tj = max(temps[n] for n in gpu_src)
    fpga_tj = max(temps[n] for n in fpga_src)
    tmax, tmin = max(temps.values()), min(temps.values())

    q_out, per = P.energy_out(case, mesh, temps)
    q_in = case["source_W"]

    result = dict(
        case=case["name"], fcstd=case["fcstd"],
        mesh=dict(target_z_mm=target_z_mm, max_cell_mm=max_cell_mm,
                  n_nodes=len(mesh["nodes"]), n_elem=nelem),
        power_W=dict(total=q_in, gpu=GPU_POWER_W, gpu_per_chiplet=GPU_POWER_W / 2.0,
                     fpga=FPGA_POWER_W),
        ambient_C=amb,
        top_film_h=next((f["h"] for f in case["films"] if f["at"] == "zmax"), None),
        GPU=dict(Tj_rise_K=gpu_tj, Tj_abs_C=gpu_tj + amb),
        FPGA=dict(Tj_rise_K=fpga_tj, Tj_abs_C=fpga_tj + amb),
        Tmax_abs_C=tmax + amb, Tmin_abs_C=tmin + amb,
        energy=dict(Q_in_W=q_in, Q_out_W=q_out,
                    Q_top_W=per.get("zmax"), Q_bottom_W=per.get("zmin"),
                    imbalance_frac=abs(q_out - q_in) / q_in),
        materials=dict(k_aln_ceramic=P.K_CERAMIC, k_silicon=P.K_SILICON,
                       k_graphene_xy=P.K_GRAPHENE_IN, k_graphene_z=P.K_GRAPHENE_Z,
                       k_al6063=P.K_AL6063, k_tim=P.K_TIM, k_steel_ring=P.K_STEEL,
                       k_pcb_xy=P.K_PCB_XY, k_pcb_z=P.K_PCB_Z),
        bga=dict(
            band_t_mm=BGA_T_MM,
            GPU=dict(k_z_model=GPU_BGA_SLAB["k_z"], k_ip=GPU_BGA_SLAB["k_ip"],
                     kz_eff=GPU_BGA_SLAB["kz_eff"], solder_frac=GPU_BGA_SLAB["f"],
                     G_W_per_K=GPU_BGA_SLAB["G"], R_K_per_W=GPU_BGA_SLAB["R"]),
            FPGA=dict(k_z_model=FPGA_BGA_SLAB["k_z"], k_ip=FPGA_BGA_SLAB["k_ip"],
                      kz_eff=FPGA_BGA_SLAB["kz_eff"], solder_frac=FPGA_BGA_SLAB["f"],
                      G_W_per_K=FPGA_BGA_SLAB["G"], R_K_per_W=FPGA_BGA_SLAB["R"]),
            underfill_k=P.K_UNDERFILL, solder_k=P.K_SOLDER),
        finite_temperatures=all(abs(v) < 1e6 for v in temps.values()),
    )
    (out / "result.json").write_text(json.dumps(result, indent=2))

    if write_vtu:
        vmesh = dict(nodes=mesh["nodes"], elems_by_layer=mesh["elems_by_part"])
        info = V.write_vtu(vmesh, temps, job.with_suffix(".vtu"))
        result["vtu"] = str(info["vtu"])

    print(json.dumps(result, indent=2))
    return result, mesh, temps


def dry(target_z_mm=0.30, max_cell_mm=2.0, spreader=True, combined=False,
        block_target_z_mm=BLOCK_TARGET_Z_MM):
    S.MAX_CELL = max_cell_mm * MM
    if combined:
        case = combined_case(target_z_mm, block_target_z_mm=block_target_z_mm)
    else:
        case = dual_case(target_z_mm, spreader=spreader)
    mesh = P.build_mesh(case)
    mesh["top_faces"] = heatsink_top_faces(mesh)
    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
    print("mesh: n_nodes=%d  n_elem=%d  (target_z=%.2f mm, max_cell=%.1f mm)"
          % (len(mesh["nodes"]), nelem, target_z_mm, max_cell_mm))
    print("top-film (heat-sink) faces: %d" % len(mesh["top_faces"]))
    p_gpu = p_fpga = 0.0
    for key, meta in mesh["part_meta"].items():
        if meta.get("power"):
            pw = meta["power"]
            if key.split("__")[-1].startswith("fpga"):
                p_fpga += pw
            else:
                p_gpu += pw
    print("applied power: GPU=%.4f W  FPGA=%.4f W  total=%.4f W (target 350)"
          % (p_gpu, p_fpga, p_gpu + p_fpga))


if __name__ == "__main__":
    tz = 0.30
    mc = 2.0
    spreader = "--nographite" not in sys.argv
    combined = "--combined" in sys.argv
    for a in sys.argv[1:]:
        if a.startswith("--tz="):
            tz = float(a.split("=")[1])
        elif a.startswith("--mc="):
            mc = float(a.split("=")[1])
    if "--dry" in sys.argv:
        dry(tz, mc, spreader=spreader, combined=combined)
    else:
        run(tz, mc, spreader=spreader, combined=combined)
