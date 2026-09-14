#!/usr/bin/env python3
"""Temperature drop ACROSS THE ALUMINIUM heat sink only (no-graphite C6).

Rebuilds the deterministic C6 no-graphite mesh, groups the aluminium (iso,
k=K_AL6063) elsets into the GPU sink ("heatsink__heatsink") and the FPGA sink
("*fpga_hsink"), then reads each run's .frd temperatures (stored as rise above
the 25 C ambient).  For each sink it reports the conduction jump through the
metal along the hottest vertical column:

    dT_across_Al = T(Al bottom, hot column) - T(Al top, same column)

plus the whole-plate bottom-face-mean minus top-face-mean for context.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_gpu_fpga_dualchip as D          # noqa: E402
import solve_pcb1_stiffener as P             # noqa: E402
import solve_splitdies_powersweep as S       # noqa: E402
from solve_stack_case import MM              # noqa: E402

T_AMB_C = 25.0
RUNS = [
    ("k_Al = 201 W/mK (baseline)",
     "ThermalSimExpansion7/thermal_runs/al_sensitivity/nographite_C6_al_x1/nographite_C6_al_x1.frd"),
    ("k_Al = 402 W/mK (doubled)",
     "ThermalSimExpansion7/thermal_runs/al_sensitivity/nographite_C6_al_x2/nographite_C6_al_x2.frd"),
]


def al_groups(mesh):
    grp = {}
    for k, m in mesh["part_meta"].items():
        mat = m.get("mat")
        if mat and mat[0] == "iso" and abs(mat[1] - P.K_AL6063) < 1e-9:
            grp[k] = "FPGA" if "fpga" in k.lower() else "GPU"
    return grp


def sink_nodes(mesh, keys):
    ns = set()
    for k in keys:
        for e in mesh["elems_by_part"][k]:
            ns.update(e[1:])
    return ns


def profile(nodes, coord, temps):
    zmin = min(coord[n][2] for n in nodes)
    zmax = max(coord[n][2] for n in nodes)
    bot = [n for n in nodes if abs(coord[n][2] - zmin) < 1e-3]
    top = [n for n in nodes if abs(coord[n][2] - zmax) < 1e-3]
    hb = max(bot, key=lambda n: temps[n])           # hottest bottom node
    kx = (round(coord[hb][0], 3), round(coord[hb][1], 3))
    col = sorted([n for n in nodes
                  if (round(coord[n][0], 3), round(coord[n][1], 3)) == kx],
                 key=lambda n: coord[n][2])
    bmean = sum(temps[n] for n in bot) / len(bot)
    tmean = sum(temps[n] for n in top) / len(top)
    return dict(zmin=zmin, zmax=zmax, thk=zmax - zmin, col_xy=kx,
                t_bot=temps[col[0]], t_top=temps[col[-1]],
                dT_axis=temps[col[0]] - temps[col[-1]],
                dT_facemean=bmean - tmean)


def main():
    S.MAX_CELL = 1.7 * MM
    mesh = P.build_mesh(D.dual_case(0.24, spreader=False))
    coord = {n[0]: (n[1] / MM, n[2] / MM, n[3] / MM) for n in mesh["nodes"]}
    grp = al_groups(mesh)
    nodes = {"GPU": sink_nodes(mesh, [k for k, g in grp.items() if g == "GPU"]),
             "FPGA": sink_nodes(mesh, [k for k, g in grp.items() if g == "FPGA"])}

    for label, frd in RUNS:
        temps = D.parse_frd_temps(str(HERE.parent / frd))
        print("\n=== %s ===" % label)
        for chip in ("GPU", "FPGA"):
            r = profile(nodes[chip], coord, temps)
            print("  %-4s  Al z=[%.2f, %.2f] mm (thk %.2f)  hot column XY=%s" %
                  (chip, r["zmin"], r["zmax"], r["thk"], r["col_xy"]))
            print("        Al bottom %.2f C -> Al top %.2f C   (rise %.2f -> %.2f K)"
                  % (r["t_bot"] + T_AMB_C, r["t_top"] + T_AMB_C,
                     r["t_bot"], r["t_top"]))
            print("        dT ACROSS ALUMINIUM = %.2f K (hot column) | %.2f K (face-mean)"
                  % (r["dT_axis"], r["dT_facemean"]))


if __name__ == "__main__":
    main()
