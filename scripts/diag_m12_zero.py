#!/usr/bin/env python3
"""M12 diagnostic: why does '0 mm graphene' look like it wins, and does power matter?

Two questions:
  Q1 (discontinuity): the graphene stack has TWO interfaces
        die -(R=0.1)-> graphene -(h=20000)-> heatsink
      but the '0 mm' reference used only ONE (die -(R=0.1)-> heatsink), so it
      silently dropped the graphene->heatsink bond. Here we build the CONTINUOUS
      t->0 limit: die -(R=0.1)-> [thin graphene] -(h=20000)-> heatsink, keeping
      BOTH interfaces, and shrink the graphene toward 0. If T(t) is smooth into
      that limit (and that limit is worse than mid graphene), then graphene DOES
      help and the earlier '0 mm wins' was the missing-interface artifact.

  Q2 (linearity): steady conduction + linear convection is LINEAR, so the chip
      temperature RISE scales with power and the optimal thickness is
      power-INDEPENDENT. We re-run the SAME M12 geometry at 20 W and 300 W and
      check the optimum thickness is identical (ratio == 15 everywhere).

All at heatsink = 3 mm, dx = 0.5 mm converged. Real ccx solves; energy balance
printed.
"""
from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM
OUT_ROOT = ROOT / "runs" / "fcstd_stack_fe" / "_m12_diag"
HS_MM = 3.0
DX_MM = 0.5


def L(case, name):
    return next(x for x in case["layers"] if x["name"] == name)


def base(power_W, hs_mm):
    c = copy.deepcopy(ssc.case_m12())
    c["dx"] = DX_MM * MM
    L(c, "die")["power"] = power_W
    c["source_W"] = power_W
    hs = L(c, "heatsink")
    hs["t"] = hs_mm * MM
    hs["nz"] = min(30, max(4, round(hs_mm / 0.15)))
    return c


def with_graphene(power_W, t_mm, both_ifaces=True):
    """Full stack die -> R0.1 -> graphene(t) -> h20000 -> heatsink."""
    c = base(power_W, HS_MM)
    spr = L(c, "spreader")
    spr["t"] = t_mm * MM
    spr["nz"] = min(80, max(6, round(t_mm / 0.05)))
    if not both_ifaces:
        c["layers"] = [x for x in c["layers"] if x["name"] != "bond_spreader_heatsink"]
    c["name"] = "diag_g_%dW_%03d" % (power_W, round(t_mm * 100))
    return c


def no_graphene(power_W, both_ifaces):
    """0 mm graphene. both_ifaces=False: die -R0.1-> heatsink (what we plotted).
       both_ifaces=True: die -R0.1-> [gap h20000] -> heatsink (continuous limit)."""
    c = base(power_W, HS_MM)
    die = copy.deepcopy(L(c, "die"))
    iface1 = copy.deepcopy(L(c, "die_to_spreader"))
    hs = copy.deepcopy(L(c, "heatsink"))
    layers = [die, iface1]
    if both_ifaces:
        bond = copy.deepcopy(L(c, "bond_spreader_heatsink"))
        layers.append(bond)
    layers.append(hs)
    c["layers"] = layers
    c["name"] = "diag_ng_%dW_%s" % (power_W, "2if" if both_ifaces else "1if")
    return c


def solve(case):
    mesh = ssc.build_mesh(case)
    dn = set()
    for e in mesh["elems_by_layer"]["die"]:
        dn.update(e[1:])
    out = OUT_ROOT / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    (out / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
    subprocess.run([ssc.CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
    temps = ssc.parse_frd_temps(out / (case["name"] + ".frd"))
    if not temps or not all(n in temps for n in dn):
        raise RuntimeError("solve failed: " + case["name"])
    tj = max(temps[n] for n in dn)
    q, _ = ssc.energy_out(case, mesh, temps)
    imb = abs(q - case["source_W"]) / case["source_W"]
    return tj, imb


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    ths = [0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.00]

    print("=== Q1: continuity of the t->0 limit (M12, 20 W, hs=3) ===")
    ng1, i = solve(no_graphene(20, both_ifaces=False))
    print("  0.00 mm  (1 interface: die->R0.1->Al)          Tj=%7.3f K  imb=%.0e" % (ng1, i))
    ng2, i = solve(no_graphene(20, both_ifaces=True))
    print("  0.00 mm  (2 interfaces: die->R0.1->[h20000]->Al) Tj=%7.3f K  imb=%.0e  <-- true t->0 limit" % (ng2, i))
    print("  --- graphene present, BOTH interfaces (die->R0.1->graphene->h20000->Al):")
    g = {}
    for t in ths:
        tj, i = solve(with_graphene(20, t, both_ifaces=True))
        g[t] = tj
        print("  %4.2f mm                                         Tj=%7.3f K  imb=%.0e" % (t, tj, i))
    bt = min(g, key=g.get)
    print("  best graphene = %.2f mm = %.3f K   |   2-iface 0mm limit = %.3f K   |   1-iface 0mm = %.3f K"
          % (bt, g[bt], ng2, ng1))
    verdict = "graphene HELPS" if g[bt] < ng2 else "graphene does NOT help"
    print("  -> vs the CONTINUOUS (2-interface) baseline: %s (%.3f vs %.3f K)\n" % (verdict, g[bt], ng2))

    print("=== Q2: is the optimum power-dependent? same geometry at 20 W vs 300 W ===")
    print("  t(mm) |   20 W ΔT  |  300 W ΔT  |  ratio")
    for t in ths:
        t20, _ = solve(with_graphene(20, t, both_ifaces=True))
        t300, _ = solve(with_graphene(300, t, both_ifaces=True))
        print("  %4.2f  | %8.3f  | %9.3f  | %6.2f" % (t, t20, t300, t300 / t20))
    print("  (identical ratio => the optimal thickness is the SAME at 20 W and 300 W;")
    print("   power only rescales ΔT, it does not move the optimum.)")


if __name__ == "__main__":
    main()
