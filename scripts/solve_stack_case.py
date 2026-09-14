#!/usr/bin/env python3
"""Steady-state thermal FE of the two box-stack FCStd demonstrators.

Runs in the ordinary project venv (no FreeCAD import): builds a centered
structured C3D8 hex deck for a vertical stack of axis-aligned box layers, solves
with CalculiX (ccx), then parses temperatures and runs the validation gate.

WHY structured hex, not a tet mesh of the FCStd: both parts
(thermal_graphene_spreader.FCStd = M12, thermal_hypercard_gpu.FCStd = M13) are
pure axis-aligned box stacks centered on the origin in XY. A structured hex grid
with the *same* layer dimensions IS that geometry, meshed cleanly, and is fully
reproducible. Dimensions below were measured directly from the FCStd solids with
FreeCADCmd; physics (materials, powers, BCs, interfaces) is from the YAMLs
(graphene_spreader.yaml, hypercard_gpu.yaml).

Units: SI (metres). Convection sink T = 0, so nodal T == RISE above the 25 degC
ambient; absolute T = rise + 25.

Interfaces (finite thermal resistance / conductance) are embedded as a thin
(delta = 0.02 mm) equivalent-conductivity sublayer over the true contact
footprint:
    total resistance R [K/W] over area A  ->  k = delta / (R * A)
    conductance h [W/(m^2 K)]              ->  k = delta * h
so the sublayer's face-to-face resistance equals the specified interface value.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"
DELTA = 2.0e-5  # 0.02 mm thin interface-layer thickness [m]

MM = 1.0e-3


# ---------------------------------------------------------------------------
# Case definitions: each is a bottom->top list of layers.
#   solid layer: dict(kind='solid', name, hx, hy, t, nz, mat, power=W or None)
#       mat = ('iso', k) or ('ortho', kxy, kz)
#   iface layer: dict(kind='iface', name, hx, hy, R=..) or (.., h=..)
#       hx,hy = half-widths of the true CONTACT footprint [m]
# films: list of dict(at='zmax'|'zmin', h=..)  (footprint = adjacent solid face)
# All half-widths in metres. Dimensions measured from the FCStd solids.
# ---------------------------------------------------------------------------
def case_m12():
    return dict(
        name="graphene_spreader",
        fcstd="thermal_graphene_spreader.FCStd",
        dx=1.0 * MM,               # die half-width 5 mm -> need 1 mm grid
        layers=[
            dict(kind="solid", name="die", hx=5 * MM, hy=5 * MM, t=0.5 * MM,
                 nz=2, mat=("iso", 130.0), power=20.0),
            dict(kind="iface", name="die_to_spreader", hx=5 * MM, hy=5 * MM, R=0.1),
            dict(kind="solid", name="spreader", hx=20 * MM, hy=20 * MM, t=1.0 * MM,
                 nz=4, mat=("ortho", 1500.0, 10.0)),
            dict(kind="iface", name="bond_spreader_heatsink", hx=20 * MM, hy=20 * MM, h=20000.0),
            dict(kind="solid", name="heatsink", hx=20 * MM, hy=20 * MM, t=3.0 * MM,
                 nz=4, mat=("iso", 201.0)),
        ],
        films=[dict(at="zmax", h=2000.0)],   # heatsink top only; all else adiabatic
        ambient_C=25.0,
        source_W=20.0,
    )


def case_m13():
    return dict(
        name="hypercard_gpu",
        fcstd="thermal_hypercard_gpu.FCStd",
        dx=2.0 * MM,               # half-widths 20/40/42/50 mm all even -> 2 mm grid
        layers=[
            dict(kind="solid", name="pcb", hx=50 * MM, hy=50 * MM, t=1.6 * MM,
                 nz=2, mat=("iso", 0.3)),
            dict(kind="iface", name="gpu_to_pcb", hx=20 * MM, hy=20 * MM, h=10000.0),
            dict(kind="solid", name="gpu", hx=20 * MM, hy=20 * MM, t=1.0 * MM,
                 nz=2, mat=("iso", 130.0), power=300.0),
            dict(kind="iface", name="gpu_to_spreader", hx=20 * MM, hy=20 * MM, R=0.02),
            dict(kind="solid", name="spreader", hx=40 * MM, hy=40 * MM, t=1.5 * MM,
                 nz=4, mat=("ortho", 1500.0, 10.0)),
            dict(kind="iface", name="spreader_to_heatsink", hx=40 * MM, hy=40 * MM, h=20000.0),
            dict(kind="solid", name="heatsink", hx=42 * MM, hy=42 * MM, t=3.0 * MM,
                 nz=4, mat=("iso", 201.0)),
        ],
        films=[dict(at="zmax", h=1200.0),    # heatsink top (forced air)
               dict(at="zmin", h=15.0)],     # pcb bottom (natural conv)
        ambient_C=25.0,
        source_W=300.0,
    )


CASES = {"m12": case_m12, "graphene_spreader": case_m12,
         "m13": case_m13, "hypercard_gpu": case_m13}


# ---------------------------------------------------------------------------
def iface_k(layer):
    """Equivalent isotropic conductivity for a thin interface sublayer."""
    if "h" in layer:                       # conductance W/(m^2 K)
        return DELTA * layer["h"]
    A = (2 * layer["hx"]) * (2 * layer["hy"])   # contact area [m^2]
    return DELTA / (layer["R"] * A)             # from total resistance R [K/W]


def build_mesh(case):
    """Return dict with nodes, elements-by-layer, grid metadata."""
    dx = case["dx"]
    hx_max = max(l["hx"] for l in case["layers"])
    hy_max = max(l["hy"] for l in case["layers"])
    nx = round(hx_max / dx)
    ny = round(hy_max / dx)
    xs = [(-nx + i) * dx for i in range(2 * nx + 1)]
    ys = [(-ny + j) * dx for j in range(2 * ny + 1)]

    # z-levels: expand each layer into sublayers; record (layer, region-name).
    zlev = [0.0]
    sub = []  # per z-sublayer: (layer_dict, z0, z1)
    z = 0.0
    for L in case["layers"]:
        t = DELTA if L["kind"] == "iface" else L["t"]
        nz = 1 if L["kind"] == "iface" else L["nz"]
        for s in range(nz):
            z0 = z + t * s / nz
            z1 = z + t * (s + 1) / nz
            sub.append((L, z0, z1))
            zlev.append(z1)
        z += t
    nztot = len(sub)

    def nidx(i, j, k):
        return 1 + i + j * (2 * nx + 1) + k * (2 * nx + 1) * (2 * ny + 1)

    used = set()
    elems_by_layer = {}   # layer-name -> list of (eid, n1..n8)
    top_faces = []        # elements on global zmax face: (eid,)
    bot_faces = []        # elements on global zmin face
    eid = 0
    for k in range(nztot):
        L, z0, z1 = sub[k]
        name = L["name"]
        elist = elems_by_layer.setdefault(name, [])
        for j in range(2 * ny):
            yc = (ys[j] + ys[j + 1]) / 2.0
            if abs(yc) > L["hy"] + 1e-12:
                continue
            for i in range(2 * nx):
                xc = (xs[i] + xs[i + 1]) / 2.0
                if abs(xc) > L["hx"] + 1e-12:
                    continue
                eid += 1
                n1 = nidx(i, j, k);     n2 = nidx(i + 1, j, k)
                n3 = nidx(i + 1, j + 1, k); n4 = nidx(i, j + 1, k)
                n5 = nidx(i, j, k + 1); n6 = nidx(i + 1, j, k + 1)
                n7 = nidx(i + 1, j + 1, k + 1); n8 = nidx(i, j + 1, k + 1)
                elist.append((eid, n1, n2, n3, n4, n5, n6, n7, n8))
                used.update((n1, n2, n3, n4, n5, n6, n7, n8))
                if k == nztot - 1:
                    top_faces.append(eid)      # F2 = top face (z+)
                if k == 0:
                    bot_faces.append(eid)      # F1 = bottom face (z-)

    # emit only used nodes
    nodes = []
    for k in range(nztot + 1):
        zk = zlev[k]
        for j in range(2 * ny + 1):
            for i in range(2 * nx + 1):
                nn = nidx(i, j, k)
                if nn in used:
                    nodes.append((nn, xs[i], ys[j], zk))
    return dict(nodes=nodes, elems_by_layer=elems_by_layer, sub=sub,
                top_faces=top_faces, bot_faces=bot_faces,
                nx=nx, ny=ny, dx=dx, nztot=nztot)


def write_deck(case, mesh):
    L = []
    A = L.append
    A("*HEADING")
    A(" %s steady-state thermal (rise above %g C ambient)" % (case["name"], case["ambient_C"]))

    A("*NODE")
    for nn, x, y, z in mesh["nodes"]:
        A("%d, %.9g, %.9g, %.9g" % (nn, x, y, z))

    # elements grouped per region (elset = region name)
    for name, elist in mesh["elems_by_layer"].items():
        if not elist:
            continue
        A("*ELEMENT, TYPE=C3D8, ELSET=%s" % name)
        for e in elist:
            A("%d, %d, %d, %d, %d, %d, %d, %d, %d" % e)

    # materials + solid sections (one material per region for clarity)
    for layer in case["layers"]:
        name = layer["name"]
        if layer["kind"] == "iface":
            k = iface_k(layer)
            A("*MATERIAL, NAME=mat_%s" % name)
            A("*CONDUCTIVITY")
            A("%.9g" % k)
        else:
            mat = layer["mat"]
            A("*MATERIAL, NAME=mat_%s" % name)
            if mat[0] == "iso":
                A("*CONDUCTIVITY")
                A("%.9g" % mat[1])
            else:  # ortho: kxy,kxy,kz  (through_axis z)
                kxy, kz = mat[1], mat[2]
                A("*CONDUCTIVITY, TYPE=ORTHO")
                A("%.9g, %.9g, %.9g" % (kxy, kxy, kz))
        A("*SOLID SECTION, ELSET=%s, MATERIAL=mat_%s" % (name, name))

    A("*STEP")
    A("*HEAT TRANSFER, STEADY STATE")

    # body heat source(s): DFLUX BF over the die/gpu elset
    for layer in case["layers"]:
        if layer.get("power"):
            vol = (2 * layer["hx"]) * (2 * layer["hy"]) * layer["t"]
            qvol = layer["power"] / vol
            A("*DFLUX")
            A("%s, BF, %.9g" % (layer["name"], qvol))

    # convection films (sink T = 0 -> nodal T = rise)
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


def parse_frd_temps(frd_path):
    """Return {node_id: temperature} from the NDTEMP block of a .frd."""
    temps = {}
    in_temp = False
    with open(frd_path) as f:
        for line in f:
            if line.startswith(" -4"):
                in_temp = "NDTEMP" in line or "TEMP" in line
                continue
            if in_temp and line.startswith(" -1"):
                nid = int(line[3:13])
                val = float(line[13:25])
                temps[nid] = val
            elif line.startswith(" -3"):
                in_temp = False
    return temps


def energy_out(case, mesh, temps):
    """Sum convective heat leaving through the films: Q = h*A_face*(T_avg-0)."""
    dx = mesh["dx"]
    a_cell = dx * dx
    q = 0.0
    per = {}
    node_of = {e[0]: e for elist in mesh["elems_by_layer"].values() for e in elist}
    for film in case["films"]:
        faces = mesh["top_faces"] if film["at"] == "zmax" else mesh["bot_faces"]
        # face nodes: F2 = n5..n8 (top), F1 = n1..n4 (bottom)
        idx = (5, 6, 7, 8) if film["at"] == "zmax" else (1, 2, 3, 4)
        qf = 0.0
        for e in faces:
            el = node_of[e]
            tavg = sum(temps[el[i]] for i in idx) / 4.0
            qf += film["h"] * a_cell * tavg
        per[film["at"]] = qf
        q += qf
    return q, per


def run_case(key, out_root):
    case = CASES[key]()
    out = Path(out_root) / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = build_mesh(case)
    deck = write_deck(case, mesh)
    job = out / case["name"]
    inp = job.with_suffix(".inp")
    inp.write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_layer"].values())
    print("[%s] geometry from %s" % (case["name"], case["fcstd"]))
    print("[%s] mesh: %d nodes, %d C3D8 elements, %d z-sublayers, dx=%.3g mm"
          % (case["name"], len(mesh["nodes"]), nelem, mesh["nztot"], mesh["dx"] / MM))

    log = subprocess.run([CCX, case["name"]], capture_output=True, text=True, cwd=str(out))
    (out / "ccx_stdout.txt").write_text(log.stdout + "\n---STDERR---\n" + log.stderr)
    frd = job.with_suffix(".frd")
    if not frd.exists():
        print("[%s] CCX FAILED -- see ccx_stdout.txt" % case["name"])
        print(log.stdout[-1500:])
        return None

    temps = parse_frd_temps(frd)
    if not temps:
        print("[%s] no temperatures parsed from frd" % case["name"])
        return None
    tmax = max(temps.values())
    tmin = min(temps.values())

    # die/junction region max: nodes belonging to the powered solid
    src_name = next(l["name"] for l in case["layers"] if l.get("power"))
    src_nodes = set()
    for e in mesh["elems_by_layer"][src_name]:
        src_nodes.update(e[1:])
    tj = max(temps[n] for n in src_nodes)

    q_out, per = energy_out(case, mesh, temps)
    q_in = case["source_W"]
    imbalance = abs(q_out - q_in) / q_in

    finite = all(abs(v) < 1e6 for v in temps.values())
    result = dict(
        case=case["name"], fcstd=case["fcstd"], ambient_C=case["ambient_C"],
        source_W=q_in, n_nodes=len(mesh["nodes"]), n_elem=nelem,
        Tjunction_rise_K=tj, Tjunction_abs_C=tj + case["ambient_C"],
        Tmax_rise_K=tmax, Tmin_rise_K=tmin,
        Tmax_abs_C=tmax + case["ambient_C"],
        Q_in_W=q_in, Q_out_conv_W=q_out, energy_imbalance_frac=imbalance,
        per_film_W=per, finite_temperatures=finite,
        interfaces=[l["name"] for l in case["layers"] if l["kind"] == "iface"],
        materials=[l["name"] for l in case["layers"] if l["kind"] == "solid"],
    )
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="*", default=["m12", "m13"])
    ap.add_argument("--out", default="runs/fcstd_stack_fe")
    args = ap.parse_args()
    keys = args.cases or ["m12", "m13"]
    results = []
    for k in keys:
        r = run_case(k, args.out)
        if r:
            results.append(r)
            print(json.dumps(r, indent=2))
    return 0 if len(results) == len(keys) else 1


if __name__ == "__main__":
    sys.exit(main())
