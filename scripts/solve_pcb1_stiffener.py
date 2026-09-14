#!/usr/bin/env python3
"""Expansion5: split-die HyperCard GPU on PCB_1 WITH a steel stiffener ring.

This adds the MI350 stiffener ring (measured from GPU_PCB_Heatsink.FCStd) as a
LATERAL / parallel heat path, and reworks the die -> graphene coupling per the
real stack heights:

  * the graphene spreader now rests on the RING TOP (Z = 3.7 mm, 0 mm gap),
  * the two silicon dies are shorter (die top Z = 2.75 mm), so a 0.95 mm gap
    opens between the dies and the graphene,
  * that gap is FILLED WITH TIM, sitting INSIDE the steel ring window,
  * the ring (6 mm wide frame, inner window 57.25 x 57.25 mm, Z[2.3,3.7]) forms
    a second vertical path substrate -> ring -> graphene.

Because a single through-thickness Z-band now contains MORE THAN ONE material
(die + TIM + steel side by side), the strict single-material-per-band mesher in
solve_splitdies_powersweep.py is generalised here: a solid band carries a list
of PARTS, each part = (regions, material, optional power); a cell is assigned to
the FIRST part whose XY footprint contains its centre. The structured C3D8 grid,
thin-interface handling, CalculiX physics and FRD parsing are otherwise reused
verbatim from the base solver.

Geometry is measured, not assumed (die centre 111.727, 26.731 mm; ring window and
outer footprint probed from the saved Expansion5 FCStd).

NOTE: the die -> graphene coupling here is a full 0.95 mm bulk-TIM block, which is
a much thicker bond line than the thin areal TIM of Expansion4; expect a higher
Tj. k_TIM and the ring material are single knobs (see constants) for sensitivity.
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

import solve_splitdies_powersweep as S            # noqa: E402
from solve_stack_case import CCX, DELTA, MM, parse_frd_temps  # noqa: E402
import frd_hex_to_vtu as V                          # noqa: E402

# ----------------------------------------------------------------------------
# measured placement / footprints (mm)  --  see probes in the session history
DX, DY = 111.727, 26.731                            # die-stack / package centre

# real PCB_1.step bounding rectangle + thickness
PCB1 = (-73.523 * MM, 226.977 * MM, -40.306 * MM, 77.768 * MM)
PCB_T = 1.5 * MM

# split-die footprints (43.6 x 10 mm strips), shifted onto the package centre
_DIE_REL = [(-21.8, 21.8, -22.3, -12.3), (-21.8, 21.8, 12.3, 22.3)]
DIES = [((x0 + DX) * MM, (x1 + DX) * MM, (y0 + DY) * MM, (y1 + DY) * MM)
        for (x0, x1, y0, y1) in _DIE_REL]

# stiffener ring, probed from the FCStd: outer half = 34.625, window half = 28.625
RING_OUT_H = 34.625
RING_WIN_H = 28.625


def rect_at(cx, cy, hx, hy):
    return ((cx - hx) * MM, (cx + hx) * MM, (cy - hy) * MM, (cy + hy) * MM)


WINDOW = rect_at(DX, DY, RING_WIN_H, RING_WIN_H)     # TIM-filled inner window
RING_OUTER = rect_at(DX, DY, RING_OUT_H, RING_OUT_H)
SUBSTRATE = rect_at(DX, DY, 35.75, 35.75)
SPREADER = rect_at(DX, DY, 40.0, 40.0)
HEATSINK = rect_at(DX, DY, 42.0, 42.0)


def ring_frame():
    """The 6 mm steel frame as 4 non-overlapping rectangles (outer minus window)."""
    ox0, ox1, oy0, oy1 = RING_OUTER
    wx0, wx1, wy0, wy1 = WINDOW
    return [
        (ox0, wx0, oy0, oy1),   # left bar
        (wx1, ox1, oy0, oy1),   # right bar
        (wx0, wx1, oy0, wy0),   # bottom bar
        (wx0, wx1, wy1, oy1),   # top bar
    ]


RING_FRAME = ring_frame()

# ----------------------------------------------------------------------------
# materials  [W/(m*K)]
K_PCB_XY, K_PCB_Z = 65.0, 0.5      # orthotropic low-loss NIC PCB
K_CERAMIC = 230.0                  # package substrate
K_SILICON = 130.0                  # dies
K_GRAPHENE_IN, K_GRAPHENE_Z = 1500.0, 10.0
K_AL6063 = 201.0                   # heatsink
K_TIM = 9.0                        # bulk TIM filling the die->graphene gap
K_STEEL = 16.2                     # SS304 stiffener ring

POWER_W = 300.0

# die geometry for volumetric-flux bookkeeping
DIE_AREA = sum((x1 - x0) * (y1 - y0) for x0, x1, y0, y1 in DIES)  # m^2
DIE_T_LOWER = 0.4 * MM             # Z[1.9, 2.3]
DIE_T_UPPER = 0.45 * MM            # Z[2.3, 2.75]
DIE_T_TOTAL = DIE_T_LOWER + DIE_T_UPPER   # 0.85 mm

# ----------------------------------------------------------------------------
# BGA + underfill homogenized slab (replaces the ideal package -> PCB bond).
K_SOLDER = 58.0                    # SAC solder ball
K_UNDERFILL = 0.6                  # capillary underfill (typ. range 0.3-1.0)
BGA_T = 0.5 * MM                   # common model band thickness (shared z-grid)


def bga_slab(n_balls, pitch_mm, dia_mm, gap_mm, foot_mm, band_mm=BGA_T / MM,
             ks=K_SOLDER, ku=K_UNDERFILL):
    """Homogenize a BGA ball array + underfill into ONE orthotropic slab.

    Through-plane the solder spheres conduct in PARALLEL with the underfill
    across the standoff; the spherical necking is captured by a series integral
    of parallel disks -> effective-medium k_z_eff.  In-plane the balls are
    isolated islands in the matrix (Maxwell-Eucken).  The true array conductance
    G = k_z_eff * (n*pitch^2) / gap is then reproduced by a slab of thickness
    band_mm over a foot_mm-square footprint, so the model band thickness and
    footprint are decoupled from the physics (G is preserved EXACTLY).
    Returns dict(k_ip, k_z, G, R, f, kz_eff).
    """
    a = dia_mm / 2.0
    Ac = pitch_mm * pitch_mm
    f = (4.0 / 3.0 * math.pi * a ** 3) / (Ac * gap_mm)      # solder vol-fraction
    n = 4000
    z0 = -a
    dz = 2.0 * a / n
    Rint = 0.0
    for i in range(n):
        z = z0 + (i + 0.5) * dz
        As = math.pi * max(a * a - z * z, 0.0)
        Rint += dz / (ks * As + ku * (Ac - As))
    kz_eff = gap_mm / (Rint * Ac)                          # effective-medium k_z
    kip = ku * (ks + 2 * ku + 2 * f * (ks - ku)) / (ks + 2 * ku - f * (ks - ku))
    A_arr = n_balls * Ac * 1e-6                            # m^2
    G = kz_eff * A_arr / (gap_mm * 1e-3)                   # W/K (true conductance)
    A_foot = (foot_mm * 1e-3) ** 2
    kz_model = G * (band_mm * 1e-3) / A_foot               # slab k to reproduce G
    return dict(k_ip=kip, k_z=kz_model, G=G, R=1.0 / G, f=f, kz_eff=kz_eff)


# GPU package BGA (measured GPUwithBGA_Array.FCStd): 5925 balls, dia 0.45 mm,
# pitch 0.92 mm, gap 0.45 mm; slab over the 71.5 mm-sq substrate footprint.
GPU_BGA_SLAB = bga_slab(5925, 0.92, 0.45, 0.45, 71.5)


def case_stiffener(power_W=POWER_W, target_z_mm=None, bga=False, spreader=True,
                   heatsink=True, bga_t_mm=None, gap_t_mm=None, bga_slab=None):
    """Full Expansion5 stack with the steel ring + gap-filling TIM.

    If target_z_mm is given, every solid band's nz = ceil(t / target_z); else a
    fixed, moderate nz per band is used.

    spreader=True  -> graphite spreader sits on the ring/TIM, heat sink on top.
    spreader=False -> graphite removed; the aluminium heat sink rests directly
                      on the stiffener-ring / TIM top (Z = 3.7 mm).
    heatsink=False -> omit the whole top stack (spreader + heat sink); the GPU
                      column terminates at the stiffener-ring / TIM top. Used by
                      the combined single-block model, which supplies its OWN
                      aluminium block spanning both packages on top of that plane.
    bga_t_mm / gap_t_mm / bga_slab -> override the homogenized-BGA band height,
                      the die-top->ring-top gap-band height, and the BGA slab
                      (all default to the legacy values). The combined-block
                      model passes the FCStd-measured heights (BGA 0.45 mm, gap
                      0.53 mm) so the GPU ring/TIM top lands at Z=3.75 mm exactly,
                      matching the FCStd; because bga_slab() preserves the true
                      array conductance for ANY band height, the BGA-height change
                      is purely geometric (no thermal change).
    """
    bt = (bga_t_mm * MM) if bga_t_mm is not None else BGA_T
    gt = (gap_t_mm * MM) if gap_t_mm is not None else 0.95 * MM
    slab = bga_slab if bga_slab is not None else GPU_BGA_SLAB

    def nz(t, default):
        if target_z_mm is None:
            return default
        return max(1, int(math.ceil(t / (target_z_mm * MM) - 1e-9)))

    p_lower = power_W * DIE_T_LOWER / DIE_T_TOTAL
    p_upper = power_W * DIE_T_UPPER / DIE_T_TOTAL

    # package -> PCB connection: homogenized BGA+underfill slab, or (legacy) an
    # ideal high-h contact iface when bga is disabled.
    if bga:
        conn = dict(kind="solid", name="bga_gpu", t=bt, nz=nz(bt, 2),
                    parts=[dict(name="bga_gpu", regions=[SUBSTRATE],
                                mat=("ortho", slab["k_ip"],
                                     slab["k_z"]))])
    else:
        conn = dict(kind="iface", name="substrate_to_pcb",
                    regions=[SUBSTRATE], h=20000.0)

    # top of stack: graphite spreader + heat sink, or (spreader=False) the
    # aluminium heat sink resting directly on the stiffener-ring / TIM top.
    # heatsink=False drops the whole top stack (combined-block model owns the
    # aluminium above the ring/TIM plane).
    if not heatsink:
        top_stack = []
    elif spreader:
        top_stack = [
            dict(kind="solid", name="spreader", t=1.5 * MM, nz=nz(1.5 * MM, 4),
                 parts=[dict(name="spreader", regions=[SPREADER],
                             mat=("ortho", K_GRAPHENE_IN, K_GRAPHENE_Z))]),
            dict(kind="iface", name="spreader_to_heatsink",
                 regions=[SPREADER], h=20000.0),
            dict(kind="solid", name="heatsink", t=3.0 * MM, nz=nz(3.0 * MM, 6),
                 parts=[dict(name="heatsink", regions=[HEATSINK],
                             mat=("iso", K_AL6063))]),
        ]
    else:
        top_stack = [
            dict(kind="solid", name="heatsink", t=3.0 * MM, nz=nz(3.0 * MM, 6),
                 parts=[dict(name="heatsink", regions=[HEATSINK],
                             mat=("iso", K_AL6063))]),
        ]

    return dict(
        name="hypercard_gpu_pcb_stiffener_%dW" % round(power_W),
        fcstd="ThermalSimExpansion5/thermal_hypercard_gpu_ceramic_pcb_stiffener.FCStd",
        layers=[
            dict(kind="solid", name="pcb", t=PCB_T, nz=nz(PCB_T, 4),
                 parts=[dict(name="pcb", regions=[PCB1],
                             mat=("ortho", K_PCB_XY, K_PCB_Z))]),
            conn,
            dict(kind="solid", name="substrate", t=0.4 * MM, nz=nz(0.4 * MM, 2),
                 parts=[dict(name="substrate", regions=[SUBSTRATE],
                             mat=("iso", K_CERAMIC))]),
            dict(kind="iface", name="gpu_to_substrate", regions=DIES, h=10000.0),

            # --- die lower band Z[1.9,2.3]: die=Si(source), rest of ring
            #     footprint = TIM (window fill + under-ring adhesive) ---
            dict(kind="solid", name="band_lo", t=DIE_T_LOWER, nz=nz(DIE_T_LOWER, 2),
                 parts=[
                     dict(name="die_lo", regions=DIES, mat=("iso", K_SILICON),
                          power=p_lower),
                     dict(name="tim_lo", regions=[RING_OUTER], mat=("iso", K_TIM)),
                 ]),

            # --- die upper band Z[2.3,2.75]: die=Si(source), window=TIM,
            #     frame=steel ring ---
            dict(kind="solid", name="band_mid", t=DIE_T_UPPER, nz=nz(DIE_T_UPPER, 2),
                 parts=[
                     dict(name="die_mid", regions=DIES, mat=("iso", K_SILICON),
                          power=p_upper),
                     dict(name="ring_mid", regions=RING_FRAME,
                          mat=("iso", K_STEEL)),
                     dict(name="tim_mid", regions=[WINDOW], mat=("iso", K_TIM)),
                 ]),

            # --- gap band Z[2.75,3.7]: dies gone -> full window = TIM,
            #     frame = steel ring; spreader/heat sink rest on top (3.7) ---
            dict(kind="solid", name="band_gap", t=gt, nz=nz(gt, 4),
                 parts=[
                     dict(name="ring_gap", regions=RING_FRAME,
                          mat=("iso", K_STEEL)),
                     dict(name="tim_gap", regions=[WINDOW], mat=("iso", K_TIM)),
                 ]),

            *top_stack,
        ],
        films=[dict(at="zmax", h=1200.0), dict(at="zmin", h=15.0)],
        ambient_C=25.0,
        source_W=power_W,
    )


# ----------------------------------------------------------------------------
def _parts_of(layer):
    """Normalise a solid layer to its list of parts."""
    if "parts" in layer:
        return layer["parts"]
    return [dict(name=layer["name"], regions=layer["regions"],
                 mat=layer.get("mat"), power=layer.get("power"))]


def _all_regions(layer):
    if layer["kind"] == "iface":
        return layer["regions"]
    out = []
    for p in _parts_of(layer):
        out.extend(p["regions"])
    return out


def build_mesh(case):
    """Structured C3D8 grid; each solid band supports multiple material PARTS."""
    xset, yset = set(), set()
    for L in case["layers"]:
        for x0, x1, y0, y1 in _all_regions(L):
            xset.update((x0, x1))
            yset.update((y0, y1))
    xs = S._grid_lines(xset, S.MAX_CELL)
    ys = S._grid_lines(yset, S.MAX_CELL)
    NX, NY = len(xs), len(ys)

    # z sublayers; iface = one DELTA-thick sublayer
    zlev = [0.0]
    sub = []                 # (layer, part_list_or_None, z0, z1)
    z = 0.0
    for L in case["layers"]:
        t = DELTA if L["kind"] == "iface" else L["t"]
        nzz = 1 if L["kind"] == "iface" else L["nz"]
        for s in range(nzz):
            sub.append((L, z + t * s / nzz, z + t * (s + 1) / nzz))
            zlev.append(z + t * (s + 1) / nzz)
        z += t
    nztot = len(sub)

    def nidx(i, j, k):
        return 1 + i + j * NX + k * NX * NY

    used = set()
    elems_by_part = {}       # elset name -> list of element tuples
    part_meta = {}           # elset name -> dict(mat, power, layer_name, kind)
    cell_area = {}
    top_faces, bot_faces = [], []
    eid = 0
    for k in range(nztot):
        L, _, _ = sub[k]
        if L["kind"] == "iface":
            parts = [dict(name=L["name"], regions=L["regions"], iface=L)]
        else:
            parts = _parts_of(L)
        for j in range(NY - 1):
            yc = 0.5 * (ys[j] + ys[j + 1])
            dy = ys[j + 1] - ys[j]
            for i in range(NX - 1):
                xc = 0.5 * (xs[i] + xs[i + 1])
                part = None
                for p in parts:
                    if S._in_regions(xc, yc, p["regions"]):
                        part = p
                        break
                if part is None:
                    continue
                eid += 1
                dx = xs[i + 1] - xs[i]
                n1 = nidx(i, j, k);         n2 = nidx(i + 1, j, k)
                n3 = nidx(i + 1, j + 1, k); n4 = nidx(i, j + 1, k)
                n5 = nidx(i, j, k + 1);     n6 = nidx(i + 1, j, k + 1)
                n7 = nidx(i + 1, j + 1, k + 1); n8 = nidx(i, j + 1, k + 1)
                key = "%s__%s" % (L["name"], part["name"]) \
                    if L["kind"] != "iface" else L["name"]
                elems_by_part.setdefault(key, []).append(
                    (eid, n1, n2, n3, n4, n5, n6, n7, n8))
                if key not in part_meta:
                    part_meta[key] = dict(
                        layer=L["name"], kind=L["kind"],
                        mat=part.get("mat"), power=part.get("power"),
                        iface=part.get("iface"))
                used.update((n1, n2, n3, n4, n5, n6, n7, n8))
                cell_area[eid] = dx * dy
                if k == nztot - 1:
                    top_faces.append(eid)
                if k == 0:
                    bot_faces.append(eid)

    nodes = []
    top_nodes = []
    for k in range(nztot + 1):
        zk = zlev[k]
        for j in range(NY):
            for i in range(NX):
                nn = nidx(i, j, k)
                if nn in used:
                    nodes.append((nn, xs[i], ys[j], zk))
                    if k == nztot:
                        top_nodes.append(nn)

    # accumulate powered part volumes for volumetric flux
    return dict(nodes=nodes, elems_by_part=elems_by_part, part_meta=part_meta,
                sub=sub, top_faces=top_faces, bot_faces=bot_faces,
                cell_area=cell_area, nztot=nztot, zlev=zlev, top_nodes=top_nodes)


def _part_volume(mesh, key):
    """Sum cell volumes (dx*dy*dz) for a part's elements."""
    # dz per element: infer from its k-band via node z-range is complex; instead
    # reuse cell_area * band thickness by matching element ids to sublayers.
    # Simpler: recompute from node coords.
    coord = {n[0]: n for n in mesh["nodes"]}
    vol = 0.0
    for e in mesh["elems_by_part"][key]:
        n1 = coord[e[1]]; n7 = coord[e[7]]
        dx = abs(n7[1] - n1[1]); dy = abs(n7[2] - n1[2]); dz = abs(n7[3] - n1[3])
        vol += dx * dy * dz
    return vol


def write_deck(case, mesh):
    L = []
    A = L.append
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
            qvol = meta["power"] / _part_volume(mesh, key)
            A("*DFLUX")
            A("%s, BF, %.9g" % (key, qvol))

    for film in case["films"]:
        faces = mesh["top_faces"] if film["at"] == "zmax" else mesh["bot_faces"]
        fid = "F2" if film["at"] == "zmax" else "F1"
        sink = (case.get("film_sink_rise") or {}).get(film["at"])
        A("*FILM")
        for e in faces:
            st = sink.get(e, 0.0) if sink else 0.0
            A("%d, %s, %.9g, %.9g" % (e, fid, st, film["h"]))

    # Conduction-to-air final pathway: pin the outer air-layer face at ambient
    # (rise = 0). DOF 11 is temperature in CalculiX heat transfer.
    if case.get("fixed_top_ambient"):
        A("*BOUNDARY")
        for nn in sorted(mesh["top_nodes"]):
            A("%d, 11, 11, 0.0" % nn)

    A("*NODE FILE")
    A("NT")
    A("*EL FILE")
    A("HFL")
    A("*END STEP")
    return "\n".join(L) + "\n"


def energy_out(case, mesh, temps):
    node_of = {e[0]: e for elist in mesh["elems_by_part"].values() for e in elist}
    q = 0.0
    per = {}
    for film in case["films"]:
        faces = mesh["top_faces"] if film["at"] == "zmax" else mesh["bot_faces"]
        idx = (5, 6, 7, 8) if film["at"] == "zmax" else (1, 2, 3, 4)
        sink = (case.get("film_sink_rise") or {}).get(film["at"])
        qf = 0.0
        for e in faces:
            el = node_of[e]
            tavg = sum(temps[el[i]] for i in idx) / 4.0
            st = sink.get(e, 0.0) if sink else 0.0
            qf += film["h"] * mesh["cell_area"][e] * (tavg - st)
        per[film["at"]] = qf
        q += qf

    # Conduction-to-air final pathway: heat leaves by Fourier conduction through
    # the topmost (air) element band into the pinned-ambient outer face.
    if case.get("fixed_top_ambient"):
        coord = {n[0]: n for n in mesh["nodes"]}
        k_air = case["air_k"]
        qf = 0.0
        for e in mesh["top_faces"]:
            el = node_of[e]
            t_bot = sum(temps[el[i]] for i in (1, 2, 3, 4)) / 4.0
            t_top = sum(temps[el[i]] for i in (5, 6, 7, 8)) / 4.0
            dz = coord[el[5]][3] - coord[el[1]][3]
            qf += k_air * mesh["cell_area"][e] * (t_bot - t_top) / dz
        per["ztop_cond"] = qf
        q += qf
    return q, per


def run_one(case, out_root):
    out = Path(out_root) / case["name"]
    out.mkdir(parents=True, exist_ok=True)
    mesh = build_mesh(case)
    deck = write_deck(case, mesh)
    job = out / case["name"]
    job.with_suffix(".inp").write_text(deck)

    nelem = sum(len(v) for v in mesh["elems_by_part"].values())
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

    src_nodes = set()
    for key, meta in mesh["part_meta"].items():
        if meta.get("power"):
            for e in mesh["elems_by_part"][key]:
                src_nodes.update(e[1:])
    tj = max(temps[n] for n in src_nodes)

    q_out, per = energy_out(case, mesh, temps)
    q_in = case["source_W"]
    result = dict(
        case=case["name"], fcstd=case["fcstd"],
        power_W=q_in, n_nodes=len(mesh["nodes"]), n_elem=nelem,
        parts={k: len(v) for k, v in mesh["elems_by_part"].items()},
        materials=dict(k_tim=K_TIM, k_steel_ring=K_STEEL,
                       k_graphene_xy=K_GRAPHENE_IN, k_pcb_xy=K_PCB_XY),
        Tjunction_rise_K=tj, Tjunction_abs_C=tj + case["ambient_C"],
        Tmax_rise_K=tmax, Tmax_abs_C=tmax + case["ambient_C"],
        Tmin_rise_K=tmin,
        Q_in_W=q_in, Q_out_conv_W=q_out,
        energy_imbalance_frac=abs(q_out - q_in) / q_in,
        per_film_W=per,
        finite_temperatures=all(abs(v) < 1e6 for v in temps.values()),
    )
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return result, mesh, temps


# ----------------------------------------------------------------------------
def dry():
    S.MAX_CELL = 2.0 * MM
    case = case_stiffener(POWER_W)
    mesh = build_mesh(case)
    print("n_nodes=%d  n_elem=%d"
          % (len(mesh["nodes"]), sum(len(v) for v in mesh["elems_by_part"].values())))
    print("%-24s %8s  %-16s %8s" % ("part(elset)", "n_elem", "material", "power_W"))
    total = 0
    for key, meta in mesh["part_meta"].items():
        ne = len(mesh["elems_by_part"][key])
        total += ne
        mat = meta["mat"]
        if meta["kind"] == "iface":
            ms = "iface h/Rp"
        elif mat[0] == "iso":
            ms = "iso k=%g" % mat[1]
        else:
            ms = "ortho %g/%g" % (mat[1], mat[2])
        pw = meta.get("power")
        print("%-24s %8d  %-16s %8s"
              % (key, ne, ms, ("%.2f" % pw) if pw else "-"))
    print("sum of part elems = %d (== n_elem: %s)" % (total, total ==
          sum(len(v) for v in mesh["elems_by_part"].values())))
    # powered-volume sanity: total applied power
    p = 0.0
    for key, meta in mesh["part_meta"].items():
        if meta.get("power"):
            qv = meta["power"] / _part_volume(mesh, key)
            p += qv * _part_volume(mesh, key)
    print("total applied power via DFLUX = %.4f W (target %.1f)" % (p, POWER_W))


OUT_ROOT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs"


def solve(power_W=POWER_W, write_vtu=True):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    S.MAX_CELL = 2.0 * MM
    case = case_stiffener(power_W)
    res = run_one(case, OUT_ROOT)
    if res is None:
        return None
    result, mesh, temps = res
    print(json.dumps({k: result[k] for k in
                      ("n_elem", "Tjunction_abs_C", "Tmax_abs_C",
                       "energy_imbalance_frac")}, indent=2))
    if write_vtu:
        # adapt mesh dict to the vtu writer (expects elems_by_layer)
        vmesh = dict(nodes=mesh["nodes"],
                     elems_by_layer=mesh["elems_by_part"])
        info = V.write_vtu(vmesh, temps,
                           OUT_ROOT / case["name"] / (case["name"] + ".vtu"))
        print("VTU:", info["vtu"], info["n_cells"], "cells")
    return result


if __name__ == "__main__":
    if "--dry" in sys.argv:
        dry()
    else:
        solve()
