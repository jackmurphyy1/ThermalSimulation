#!/usr/bin/env python3
"""M13 "0 mm graphene" point: the graphene spreader is REMOVED entirely.

With no graphene there is no graphene->heatsink bond either — the GPU attaches
directly to the aluminum through a SINGLE interface (the gpu-attach TIM,
R = 0.02 K/W over the gpu footprint):

    pcb -(gpu_to_pcb)- gpu(300W) -(gpu_to_spreader TIM, R=0.02)-> heatsink

This is the physically real "no spreader" build. It is deliberately a DIFFERENT
stack than the graphene cases (which have two bonded joints: gpu->graphene and
graphene->heatsink): inserting even a very thin graphene sheet adds a second
bonded interface, so a thin sheet can be WORSE than none. That step is real
physics, not a plotting artifact. Everything else is unchanged: PCB, gpu_to_pcb
joint, top forced-air film (h=1200), PCB-bottom natural-convection film (h=15).
Mesh settings match the production M13 sweep (dx = 2.0 mm, pcb/gpu nz = 2,
heatsink nz = round(t/0.15)).

Swept over the same heatsink thicknesses as the graphene sweep (3..15 step 1,
16..28 step 2). Every point is a real CalculiX solve; energy balance reported.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM
HEATSINK_T_MM = [float(h) for h in range(3, 16)] + [16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0]
OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m13_nospreader"
SRC_LAYER = "gpu"


def build_case(hs_t_mm, tag):
    """pcb -> gpu_to_pcb -> gpu(300W) -> gpu-attach TIM R=0.02 -> heatsink.

    Graphene fully removed: a SINGLE upward interface. With no graphene there is
    no graphene->heatsink bond, so the GPU bonds directly to the aluminum through
    the gpu-attach TIM only — a different stack than the two-bond graphene cases.
    """
    m = ssc.case_m13()
    pcb = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "pcb"))
    g2p = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "gpu_to_pcb"))
    gpu = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "gpu"))
    iface = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "gpu_to_spreader"))
    hs = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "heatsink"))
    hs["t"] = hs_t_mm * MM
    hs["nz"] = min(30, max(4, round(hs_t_mm / 0.15)))
    return dict(
        name="m13nospr_%s" % tag,
        fcstd=m["fcstd"],
        dx=m["dx"],
        layers=[pcb, g2p, gpu, iface, hs],
        films=[dict(at="zmax", h=1200.0), dict(at="zmin", h=15.0)],
        ambient_C=25.0,
        source_W=300.0,
    )


def src_nodes(mesh):
    s = set()
    for e in mesh["elems_by_layer"][SRC_LAYER]:
        s.update(e[1:])
    return s


def frd_complete(frd, snodes):
    if not frd.exists():
        return None
    temps = ssc.parse_frd_temps(frd)
    if not temps or not all(n in temps for n in snodes):
        return None
    return temps


def get_tj(hs_t):
    tag = "hs%03d" % round(hs_t * 100)
    case = build_case(hs_t, tag)
    mesh = ssc.build_mesh(case)
    snodes = src_nodes(mesh)
    out = OUT_ROOT / case["name"]
    frd = out / (case["name"] + ".frd")
    temps = frd_complete(frd, snodes)
    if temps is None:
        out.mkdir(parents=True, exist_ok=True)
        (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        subprocess.run([ssc.CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
        temps = frd_complete(frd, snodes)
        if temps is None:
            raise RuntimeError("solve failed for %s" % tag)
        status = "SOLVED"
    else:
        status = "reused"
    tj = max(temps[n] for n in snodes)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("  hs=%4.1f  ->  Tj=%7.3f K   (%s, nel=%6d, imb=%.1e)"
          % (hs_t, tj, status, nel, imb), flush=True)
    return tj


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    print("=== M13 0 mm graphene (graphene removed: gpu -> TIM R=0.02 -> Al, ONE bond), 300 W ===")
    data = {str(hs): get_tj(hs) for hs in HEATSINK_T_MM}
    (OUT_ROOT / "m13_nospreader_results.json").write_text(json.dumps(
        dict(heatsink_t_mm=HEATSINK_T_MM, graphene_mm=0.0,
             contact="graphene REMOVED: single gpu-attach TIM R=0.02 directly to Al "
                     "(no graphene->heatsink bond) — a different stack than the graphene cases",
             m13_die_on_al=data), indent=2))
    print("\nheatsink -> Tj (graphene removed: gpu -> TIM R=0.02 -> Al, one bond):")
    for hs in HEATSINK_T_MM:
        print("  %5.1f mm -> %.3f K" % (hs, data[str(hs)]))


if __name__ == "__main__":
    main()
