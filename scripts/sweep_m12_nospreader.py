#!/usr/bin/env python3
"""M12 "0 mm graphene" point: the graphene spreader is REMOVED entirely.

With no graphene there is no graphene->heatsink bond either — the die attaches
directly to the aluminum through a SINGLE interface (the die-attach TIM,
R = 0.1 K/W over the die footprint):

    die --(die_to_spreader TIM, R=0.1)--> heatsink

This is the physically real "no spreader" build. It is deliberately a DIFFERENT
stack than the graphene cases (which have two bonded joints: die->graphene and
graphene->heatsink): inserting even a very thin graphene sheet adds a second
bonded interface, so a thin sheet can be WORSE than none. That step is real
physics, not a plotting artifact.

Mesh settings match the production sweep (dx = 1.0 mm, die nz = 2,
heatsink nz = round(t/0.15)). Swept over the same heatsink thicknesses as the
graphene sweep (3..15 step 1, 16..28 step 2). Every point is a real CalculiX
solve; energy balance reported.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM
HEATSINK_T_MM = [float(h) for h in range(3, 16)] + [16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0]
OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m12_nospreader"
DX_MM = 1.00   # match the production graphene sweep exactly


def build_case(hs_t_mm, tag):
    """die (Si) -> die-attach TIM R=0.1 -> heatsink (Al). Graphene fully removed.

    A SINGLE interface: with no graphene there is no graphene->heatsink bond, so
    the die bonds directly to the aluminum through the die-attach TIM only. This
    is the real "no spreader" build, a different stack than the two-bond graphene
    cases.
    """
    m = ssc.case_m12()
    die = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "die"))
    iface = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "die_to_spreader"))
    hs = copy.deepcopy(next(L for L in m["layers"] if L["name"] == "heatsink"))
    hs["t"] = hs_t_mm * MM
    hs["nz"] = min(30, max(4, round(hs_t_mm / 0.15)))
    return dict(
        name="m12nospr_%s" % tag,
        fcstd=m["fcstd"],
        dx=DX_MM * MM,
        layers=[die, iface, hs],
        films=[dict(at="zmax", h=2000.0)],
        ambient_C=25.0,
        source_W=20.0,
    )


def die_nodes(mesh):
    s = set()
    for e in mesh["elems_by_layer"]["die"]:
        s.update(e[1:])
    return s


def frd_complete(frd, dnodes):
    if not frd.exists():
        return None
    temps = ssc.parse_frd_temps(frd)
    if not temps or not all(n in temps for n in dnodes):
        return None
    return temps


def get_tj(hs_t):
    tag = "hs%03d" % round(hs_t * 100)
    case = build_case(hs_t, tag)
    mesh = ssc.build_mesh(case)
    dnodes = die_nodes(mesh)
    out = OUT_ROOT / case["name"]
    frd = out / (case["name"] + ".frd")
    temps = frd_complete(frd, dnodes)
    if temps is None:
        out.mkdir(parents=True, exist_ok=True)
        (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        subprocess.run([ssc.CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
        temps = frd_complete(frd, dnodes)
        if temps is None:
            raise RuntimeError("solve failed for %s" % tag)
        status = "SOLVED"
    else:
        status = "reused"
    tj = max(temps[n] for n in dnodes)
    q_out, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q_out - case["source_W"]) / case["source_W"]
    nel = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("  hs=%4.1f  ->  Tj=%7.3f K   (%s, nel=%6d, imb=%.1e)"
          % (hs_t, tj, status, nel, imb), flush=True)
    return tj


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    print("=== M12 0 mm graphene (graphene removed: die -> TIM R=0.1 -> Al, ONE bond), dx=%.2f mm ===" % DX_MM)
    data = {str(hs): get_tj(hs) for hs in HEATSINK_T_MM}
    (OUT_ROOT / "m12_nospreader_results.json").write_text(json.dumps(
        dict(heatsink_t_mm=HEATSINK_T_MM, graphene_mm=0.0,
             contact="graphene REMOVED: single die-attach TIM R=0.1 directly to Al "
                     "(no graphene->heatsink bond) — a different stack than the graphene cases",
             m12_die_on_al=data), indent=2))

    fig, ax = plt.subplots(figsize=(8, 5))
    ys = [data[str(hs)] for hs in HEATSINK_T_MM]
    ax.plot(HEATSINK_T_MM, ys, "o-", color="crimson", lw=1.8, ms=4)
    ax.set_xlabel("Aluminum heatsink thickness (mm)")
    ax.set_ylabel("Chip temperature rise  \u0394T  (K)")
    ax.set_title("M12 \u2014 0 mm graphene: graphene REMOVED, Si die on Al via die-attach TIM R=0.1\n"
                 "single bond (no graphene\u2192heatsink joint), 20 W")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    (OUT_ROOT / "plots").mkdir(exist_ok=True)
    fig.savefig(OUT_ROOT / "plots" / "m12_nospreader_vs_heatsink.png", dpi=150, bbox_inches="tight")

    print("\nheatsink -> Tj (graphene removed: die -> TIM R=0.1 -> Al, one bond):")
    for hs in HEATSINK_T_MM:
        print("  %5.1f mm -> %.3f K" % (hs, data[str(hs)]))


if __name__ == "__main__":
    main()
