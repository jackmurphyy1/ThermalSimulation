#!/usr/bin/env python3
"""Split-die ceramic-substrate GPU stack: steady-state thermal FE, swept power.

This is the SPLIT-DIE rework of solve_ceramic_powersweep.py. The single 40x40 mm
GPU die is replaced by the TWO dies actually modeled in
ThermSimExpansion3_splitDies/thermal_hypercard_gpu_ceramic_splitdies.FCStd
(a 43.6 x 44.6 mm pad with the central Y[-12.3,+12.3] strip pocketed away), and
the ceramic package substrate is given k = 230 W/mK (was 0.25).

Measured split geometry (from the FCStd solids, mm):
  die A : X[-21.8, 21.8]  Y[-22.3, -12.3]  Z[2.000, 2.850]   43.6 x 10.0 x 0.85
  die B : X[-21.8, 21.8]  Y[ 12.3,  22.3]  Z[2.000, 2.850]   43.6 x 10.0 x 0.85
  (24.6 mm gap between the two dies; total die footprint 872 mm^2, was 1600.)

Why a NEW mesher: the baseline solve_stack_case.build_mesh only meshes a single
box CENTERED on the origin per layer (|xc|<=hx, |yc|<=hy). It cannot place two
off-center dies. This module keeps the same structured-hex / thin-interface /
CalculiX physics, but generalizes a layer to a UNION OF AXIS-ALIGNED RECTANGLES
on a NON-UNIFORM grid whose lines fall exactly on every feature edge, so each
footprint (both dies, the gap, the substrate, spreader, etc.) is captured
exactly with no partial cells.

Interfaces are expressed as AREAL properties so that the ONLY intended physics
changes vs the single-die ceramic sweep are (1) the split geometry and (2) the
ceramic k. A per-unit-area conductance h [W/(m^2 K)] is unchanged; the die-to-
spreader TIM keeps its original AREAL resistance Rp = R*A = 0.02 K/W * 1600 mm^2
= 3.2e-5 K.m^2/W (same physical TIM), so its total resistance auto-scales to the
new die area instead of being silently held at a per-die-area value.

The GPU power is applied as a uniform volumetric flux over BOTH dies (equal
split, half the power per die), swept over the requested set.

Geometry (bottom -> top), centered on origin in XY:
  pcb        100x100x1.6  Z[0.000, 1.600]   FR4        k=0.3
  substrate   71.5x71.5x0.4 Z[1.600, 2.000] ceramic    k=230   (was 0.25)
  gpu (x2)   two 43.6x10 strips  Z[2.000, 2.850]  silicon k=130 (heat source)
  spreader     80x80x1.5  Z[2.850, 4.350]   graphene   k=1500 in-plane / 10 z
  heatsink     84x84x3.0  Z[4.350, 7.350]   Al 6063    k=201
"""
from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Reuse the exact constants + FRD parser from the baseline tool.
from solve_stack_case import CCX, DELTA, MM, parse_frd_temps  # noqa: E402

POWERS_W = [250.0, 275.0, 300.0, 325.0, 350.0]

MAX_CELL = 2.0 * MM  # target in-plane cell size (matches the baseline dx)

# Thermal conductivities [W/(m*K)].
K_FR4 = 0.3
K_CERAMIC = 230.0          # <-- user change: ceramic substrate now 230 W/mK
K_SILICON = 130.0
K_GRAPHENE_IN = 1500.0     # spreader in-plane (X,Y)
K_GRAPHENE_Z = 10.0        # spreader through-plane (Z)
K_AL6063 = 201.0

# Original die-to-spreader TIM: R = 0.02 K/W over the 40x40 mm die -> areal
# resistance preserved so the SAME TIM now acts over the split die footprint.
TIM_RP = 0.02 * (0.040 * 0.040)   # 3.2e-5 K*m^2/W

# Split-die footprints (metres) measured from the FCStd.
DIE_A = (-21.8 * MM, 21.8 * MM, -22.3 * MM, -12.3 * MM)
DIE_B = (-21.8 * MM, 21.8 * MM, 12.3 * MM, 22.3 * MM)
DIE_REGIONS = [DIE_A, DIE_B]


def rect(hx, hy):
    """A single origin-centered rectangle (x0,x1,y0,y1) from half-widths."""
    return (-hx, hx, -hy, hy)


def case_splitdies(power_W):
    """M13 ceramic stack, TWO dies, ceramic k=230, source = power_W (split)."""
    return dict(
        name="hypercard_gpu_splitdies_%dW" % round(power_W),
        fcstd="ThermSimExpansion3_splitDies/"
              "thermal_hypercard_gpu_ceramic_splitdies.FCStd",
        layers=[
            dict(kind="solid", name="pcb", regions=[rect(50 * MM, 50 * MM)],
                 t=1.6 * MM, nz=2, mat=("iso", K_FR4)),
            # BGA / substrate-to-board bond, full substrate footprint.
            dict(kind="iface", name="substrate_to_pcb",
                 regions=[rect(35.75 * MM, 35.75 * MM)], h=20000.0),
            # Ceramic package substrate (k now 230).
            dict(kind="solid", name="substrate",
                 regions=[rect(35.75 * MM, 35.75 * MM)],
                 t=0.4 * MM, nz=2, mat=("iso", K_CERAMIC)),
            # Die attach, under BOTH dies only.
            dict(kind="iface", name="gpu_to_substrate",
                 regions=DIE_REGIONS, h=10000.0),
            # The two silicon dies (equal-split heat source).
            dict(kind="solid", name="gpu", regions=DIE_REGIONS,
                 t=0.85 * MM, nz=2, mat=("iso", K_SILICON), power=power_W),
            # TIM to graphene spreader, over BOTH dies only; areal R preserved.
            dict(kind="iface", name="gpu_to_spreader",
                 regions=DIE_REGIONS, Rp=TIM_RP),
            dict(kind="solid", name="spreader",
                 regions=[rect(40 * MM, 40 * MM)],
                 t=1.5 * MM, nz=4, mat=("ortho", K_GRAPHENE_IN, K_GRAPHENE_Z)),
            dict(kind="iface", name="spreader_to_heatsink",
                 regions=[rect(40 * MM, 40 * MM)], h=20000.0),
            dict(kind="solid", name="heatsink",
                 regions=[rect(42 * MM, 42 * MM)],
                 t=3.0 * MM, nz=4, mat=("iso", K_AL6063)),
        ],
        films=[dict(at="zmax", h=1200.0),   # heatsink top, forced air
               dict(at="zmin", h=15.0)],    # pcb bottom, natural convection
        ambient_C=25.0,
        source_W=power_W,
    )


# ---------------------------------------------------------------------------
def _grid_lines(coords, max_cell):
    """Sorted unique coords, subdivided so no interval exceeds max_cell."""
    uc = sorted(set(round(c, 9) for c in coords))
    out = [uc[0]]
    for a, b in zip(uc[:-1], uc[1:]):
        n = max(1, int(math.ceil((b - a) / max_cell - 1e-9)))
        for s in range(1, n + 1):
            out.append(a + (b - a) * s / n)
    return out


def iface_k(layer):
    """Equivalent isotropic conductivity of a thin interface sublayer.

    Conductance h [W/(m^2 K)] -> k = DELTA*h (area independent).
    Areal resistance Rp [K m^2/W] -> k = DELTA/Rp (area independent).
    """
    if "h" in layer:
        return DELTA * layer["h"]
    return DELTA / layer["Rp"]


def _in_regions(xc, yc, regions):
    for x0, x1, y0, y1 in regions:
        if x0 - 1e-12 <= xc <= x1 + 1e-12 and y0 - 1e-12 <= yc <= y1 + 1e-12:
            return True
    return False


def build_mesh(case):
    """Non-uniform structured C3D8 grid over a union-of-rectangles per layer."""
    xset, yset = set(), set()
    for L in case["layers"]:
        for x0, x1, y0, y1 in L["regions"]:
            xset.update((x0, x1))
            yset.update((y0, y1))
    xs = _grid_lines(xset, MAX_CELL)
    ys = _grid_lines(yset, MAX_CELL)
    NX, NY = len(xs), len(ys)

    # z-sublayers: expand each layer; iface = one DELTA-thick sublayer.
    zlev = [0.0]
    sub = []            # (layer_dict, z0, z1)
    z = 0.0
    for L in case["layers"]:
        t = DELTA if L["kind"] == "iface" else L["t"]
        nz = 1 if L["kind"] == "iface" else L["nz"]
        for s in range(nz):
            sub.append((L, z + t * s / nz, z + t * (s + 1) / nz))
            zlev.append(z + t * (s + 1) / nz)
        z += t
    nztot = len(sub)

    def nidx(i, j, k):
        return 1 + i + j * NX + k * NX * NY

    used = set()
    elems_by_layer = {}
    cell_area = {}       # eid -> dx*dy (face area for films/energy)
    top_faces, bot_faces = [], []
    eid = 0
    for k in range(nztot):
        L, _, _ = sub[k]
        regions = L["regions"]
        elist = elems_by_layer.setdefault(L["name"], [])
        for j in range(NY - 1):
            yc = 0.5 * (ys[j] + ys[j + 1])
            dy = ys[j + 1] - ys[j]
            for i in range(NX - 1):
                xc = 0.5 * (xs[i] + xs[i + 1])
                if not _in_regions(xc, yc, regions):
                    continue
                eid += 1
                dx = xs[i + 1] - xs[i]
                n1 = nidx(i, j, k);         n2 = nidx(i + 1, j, k)
                n3 = nidx(i + 1, j + 1, k); n4 = nidx(i, j + 1, k)
                n5 = nidx(i, j, k + 1);     n6 = nidx(i + 1, j, k + 1)
                n7 = nidx(i + 1, j + 1, k + 1); n8 = nidx(i, j + 1, k + 1)
                elist.append((eid, n1, n2, n3, n4, n5, n6, n7, n8))
                used.update((n1, n2, n3, n4, n5, n6, n7, n8))
                cell_area[eid] = dx * dy
                if k == nztot - 1:
                    top_faces.append(eid)
                if k == 0:
                    bot_faces.append(eid)

    nodes = []
    for k in range(nztot + 1):
        zk = zlev[k]
        for j in range(NY):
            for i in range(NX):
                nn = nidx(i, j, k)
                if nn in used:
                    nodes.append((nn, xs[i], ys[j], zk))

    return dict(nodes=nodes, elems_by_layer=elems_by_layer, sub=sub,
                top_faces=top_faces, bot_faces=bot_faces,
                cell_area=cell_area, nztot=nztot)


def _region_volume(layer):
    return sum((x1 - x0) * (y1 - y0) for x0, x1, y0, y1 in layer["regions"]) \
        * layer["t"]


def write_deck(case, mesh):
    L = []
    A = L.append
    A("*HEADING")
    A(" %s steady-state thermal (rise above %g C ambient)"
      % (case["name"], case["ambient_C"]))

    A("*NODE")
    for nn, x, y, z in mesh["nodes"]:
        A("%d, %.9g, %.9g, %.9g" % (nn, x, y, z))

    for name, elist in mesh["elems_by_layer"].items():
        if not elist:
            continue
        A("*ELEMENT, TYPE=C3D8, ELSET=%s" % name)
        for e in elist:
            A("%d, %d, %d, %d, %d, %d, %d, %d, %d" % e)

    for layer in case["layers"]:
        name = layer["name"]
        A("*MATERIAL, NAME=mat_%s" % name)
        if layer["kind"] == "iface":
            A("*CONDUCTIVITY")
            A("%.9g" % iface_k(layer))
        else:
            mat = layer["mat"]
            if mat[0] == "iso":
                A("*CONDUCTIVITY")
                A("%.9g" % mat[1])
            else:
                kxy, kz = mat[1], mat[2]
                A("*CONDUCTIVITY, TYPE=ORTHO")
                A("%.9g, %.9g, %.9g" % (kxy, kxy, kz))
        A("*SOLID SECTION, ELSET=%s, MATERIAL=mat_%s" % (name, name))

    A("*STEP")
    A("*HEAT TRANSFER, STEADY STATE")

    # uniform volumetric heat over the powered elset(s) (both dies)
    for layer in case["layers"]:
        if layer.get("power"):
            qvol = layer["power"] / _region_volume(layer)
            A("*DFLUX")
            A("%s, BF, %.9g" % (layer["name"], qvol))

    for film in case["films"]:
        faces = mesh["top_faces"] if film["at"] == "zmax" else mesh["bot_faces"]
        fid = "F2" if film["at"] == "zmax" else "F1"
        A("*FILM")
        for e in faces:
            A("%d, %s, 0.0, %.9g" % (e, fid, film["h"]))

    A("*NODE FILE")
    A("NT")
    A("*EL FILE")
    A("HFL")
    A("*END STEP")
    return "\n".join(L) + "\n"


def energy_out(case, mesh, temps):
    """Convective heat leaving the films, using per-cell (non-uniform) areas."""
    node_of = {e[0]: e for elist in mesh["elems_by_layer"].values()
               for e in elist}
    q = 0.0
    per = {}
    for film in case["films"]:
        faces = mesh["top_faces"] if film["at"] == "zmax" else mesh["bot_faces"]
        idx = (5, 6, 7, 8) if film["at"] == "zmax" else (1, 2, 3, 4)
        qf = 0.0
        for e in faces:
            el = node_of[e]
            tavg = sum(temps[el[i]] for i in idx) / 4.0
            qf += film["h"] * mesh["cell_area"][e] * tavg
        per[film["at"]] = qf
        q += qf
    return q, per


def run_one(case, out_root):
    out = Path(out_root) / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = build_mesh(case)
    deck = write_deck(case, mesh)
    job = out / case["name"]
    job.with_suffix(".inp").write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_layer"].values())
    log = subprocess.run([CCX, case["name"]], capture_output=True, text=True,
                         cwd=str(out))
    (out / "ccx_stdout.txt").write_text(
        log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = job.with_suffix(".frd")
    if not frd.exists():
        print("[%s] CCX FAILED -- see ccx_stdout.txt" % case["name"])
        print(log.stdout[-1500:])
        return None

    temps = parse_frd_temps(frd)
    if not temps:
        print("[%s] no temperatures parsed" % case["name"])
        return None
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
        case=case["name"], fcstd=case["fcstd"],
        power_W=q_in, n_nodes=len(mesh["nodes"]), n_elem=nelem,
        n_dies=len([r for l in case["layers"] if l.get("power")
                    for r in l["regions"]]),
        die_footprint_mm2=round(_region_volume(
            next(l for l in case["layers"] if l.get("power")))
            / (0.85 * MM) * 1e6, 2),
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
    out_root = HERE.parent / "ThermSimExpansion3_splitDies" / "thermal_runs"
    out_root.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in POWERS_W:
        r = run_one(case_splitdies(p), out_root)
        if r is None:
            return 1
        rows.append(r)
        print(json.dumps(r))

    csv_path = out_root / "power_sweep_summary.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["power_W", "Tjunction_rise_K", "Tjunction_abs_C",
                    "Tmax_abs_C", "Q_out_conv_W", "energy_imbalance_frac",
                    "per_film_zmax_W", "per_film_zmin_W", "n_nodes", "n_elem"])
        for r in rows:
            w.writerow([r["power_W"], r["Tjunction_rise_K"], r["Tjunction_abs_C"],
                        r["Tmax_abs_C"], r["Q_out_conv_W"],
                        r["energy_imbalance_frac"],
                        r["per_film_W"].get("zmax"), r["per_film_W"].get("zmin"),
                        r["n_nodes"], r["n_elem"]])
    (out_root / "power_sweep_summary.json").write_text(json.dumps(rows, indent=2))
    print("WROTE", csv_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
