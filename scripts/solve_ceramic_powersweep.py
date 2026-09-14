#!/usr/bin/env python3
"""Ceramic-substrate GPU stack: steady-state thermal FE, swept GPU power.

Reuses the SAME structured-hex CalculiX machinery as solve_stack_case.py (the
tool that produced runs/fcstd_stack_fe/hypercard_gpu), so results here are
directly comparable to the M13 baseline. The ONLY geometry/physics changes vs
M13 are the two the user requested:

  * a NEW ceramic substrate layer (71.5 x 71.5 x 0.4 mm, k = 0.25 W/mK) inserted
    between the PCB and the GPU die, and
  * the GPU die thinned 1.0 -> 0.85 mm.

Everything else (footprints, spreader, heatsink, TIM, bonds, convection films,
ambient) is identical to the validated M13 case. The GPU volumetric power is
swept over the requested set; heat is uniformly distributed across the GPU
volume (*DFLUX BF, W/m^3).

Geometry (bottom -> top), all centered on origin in XY:
  pcb        100x100x1.6  Z[0.000, 1.600]   FR4        k=0.3
  substrate   71.5x71.5x0.4 Z[1.600, 2.000] ceramic    k=0.25   (NEW)
  gpu          40x40x0.85 Z[2.000, 2.850]   silicon    k=130   (heat source)
  spreader     80x80x1.5  Z[2.850, 4.350]   graphene   k=1500 in-plane / 10 z
  heatsink     84x84x3.0  Z[4.350, 7.350]   Al 6063    k=201
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Reuse the exact mesh/deck/solve/parse machinery from the baseline tool.
from solve_stack_case import (  # noqa: E402
    CCX, MM, build_mesh, write_deck, parse_frd_temps, energy_out,
)
import subprocess  # noqa: E402

POWERS_W = [250.0, 275.0, 300.0, 325.0, 350.0]

# Thermal conductivities [W/(m*K)] used in this model (also reported to user).
K_FR4 = 0.3
K_CERAMIC = 0.25          # user-specified ceramic substrate
K_SILICON = 130.0
K_GRAPHENE_IN = 1500.0    # spreader in-plane (X,Y)
K_GRAPHENE_Z = 10.0       # spreader through-plane (Z)
K_AL6063 = 201.0


def case_ceramic(power_W):
    """M13 stack + ceramic substrate; GPU die = 0.85 mm; source = power_W."""
    return dict(
        name="hypercard_gpu_ceramic_%dW" % round(power_W),
        fcstd="ThermSimExpansion_ceramic/thermal_hypercard_gpu_ceramic.FCStd",
        dx=2.0 * MM,
        layers=[
            dict(kind="solid", name="pcb", hx=50 * MM, hy=50 * MM, t=1.6 * MM,
                 nz=2, mat=("iso", K_FR4)),
            # BGA / substrate-to-board bond (full substrate footprint).
            dict(kind="iface", name="substrate_to_pcb",
                 hx=35.75 * MM, hy=35.75 * MM, h=20000.0),
            # NEW ceramic package substrate.
            dict(kind="solid", name="substrate", hx=35.75 * MM, hy=35.75 * MM,
                 t=0.4 * MM, nz=2, mat=("iso", K_CERAMIC)),
            # Die attach (die footprint) -- was the old gpu_to_pcb conductance.
            dict(kind="iface", name="gpu_to_substrate",
                 hx=20 * MM, hy=20 * MM, h=10000.0),
            dict(kind="solid", name="gpu", hx=20 * MM, hy=20 * MM, t=0.85 * MM,
                 nz=2, mat=("iso", K_SILICON), power=power_W),
            # TIM to the graphene spreader (unchanged from M13).
            dict(kind="iface", name="gpu_to_spreader",
                 hx=20 * MM, hy=20 * MM, R=0.02),
            dict(kind="solid", name="spreader", hx=40 * MM, hy=40 * MM, t=1.5 * MM,
                 nz=4, mat=("ortho", K_GRAPHENE_IN, K_GRAPHENE_Z)),
            dict(kind="iface", name="spreader_to_heatsink",
                 hx=40 * MM, hy=40 * MM, h=20000.0),
            dict(kind="solid", name="heatsink", hx=42 * MM, hy=42 * MM, t=3.0 * MM,
                 nz=4, mat=("iso", K_AL6063)),
        ],
        films=[dict(at="zmax", h=1200.0),   # heatsink top, forced air
               dict(at="zmin", h=15.0)],    # pcb bottom, natural convection
        ambient_C=25.0,
        source_W=power_W,
    )


def run_one(case, out_root):
    out = Path(out_root) / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = build_mesh(case)
    deck = write_deck(case, mesh)
    job = out / case["name"]
    job.with_suffix(".inp").write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_layer"].values())
    log = subprocess.run([CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = job.with_suffix(".frd")
    if not frd.exists():
        print("[%s] CCX FAILED -- see ccx_stdout.txt" % case["name"])
        print(log.stdout[-1500:])
        return None

    temps = parse_frd_temps(frd)
    tmax = max(temps.values())
    tmin = min(temps.values())
    src_name = next(l["name"] for l in case["layers"] if l.get("power"))
    src_nodes = set()
    for e in mesh["elems_by_layer"][src_name]:
        src_nodes.update(e[1:])
    tj = max(temps[n] for n in src_nodes)

    q_out, per = energy_out(case, mesh, temps)
    q_in = case["source_W"]
    result = dict(
        case=case["name"], power_W=q_in,
        n_nodes=len(mesh["nodes"]), n_elem=nelem,
        Tjunction_rise_K=tj, Tjunction_abs_C=tj + case["ambient_C"],
        Tmax_rise_K=tmax, Tmax_abs_C=tmax + case["ambient_C"],
        Tmin_rise_K=tmin,
        Q_in_W=q_in, Q_out_conv_W=q_out,
        energy_imbalance_frac=abs(q_out - q_in) / q_in,
        per_film_W=per,
        finite_temperatures=all(abs(v) < 1e6 for v in temps.values()),
    )
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    out_root = HERE.parent / "ThermSimExpansion_ceramic" / "thermal_runs"
    out_root.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in POWERS_W:
        r = run_one(case_ceramic(p), out_root)
        if r is None:
            return 1
        rows.append(r)
        print(json.dumps(r))

    # write a compact CSV summary
    csv_path = out_root / "power_sweep_summary.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["power_W", "Tjunction_rise_K", "Tjunction_abs_C",
                    "Tmax_abs_C", "Q_out_conv_W", "energy_imbalance_frac",
                    "per_film_zmax_W", "per_film_zmin_W", "n_nodes", "n_elem"])
        for r in rows:
            w.writerow([r["power_W"], r["Tjunction_rise_K"], r["Tjunction_abs_C"],
                        r["Tmax_abs_C"], r["Q_out_conv_W"], r["energy_imbalance_frac"],
                        r["per_film_W"].get("zmax"), r["per_film_W"].get("zmin"),
                        r["n_nodes"], r["n_elem"]])
    (out_root / "power_sweep_summary.json").write_text(json.dumps(rows, indent=2))
    print("WROTE", csv_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
