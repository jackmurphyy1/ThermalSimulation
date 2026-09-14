"""Convection-only MI350 thermal post-processing helpers (project venv).

Parses a CalculiX deck (thermal.inp) written by build_filler/graphite_heatsink.py
to recover nodes, element connectivity, ELSETs and *FILM facets, then:
  * derives the two probes (heatsink-top, PCB-bottom) from the ACTUAL mesh,
  * reads a .frd (Kelvin) and reports probe/junction temperatures,
  * computes an independent convective energy balance from face temps x areas.

Pure stdlib + thermal_sim.results. No FreeCAD, no numpy required.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from thermal_sim.results import parse_frd_temperatures  # noqa: E402

# CalculiX C3D4 face -> local node positions (0-indexed into the 4-node list)
C3D4_FACE = {
    "F1": (0, 1, 2),
    "F2": (0, 3, 1),
    "F3": (1, 3, 2),
    "F4": (2, 3, 0),
}


def parse_inp(inp_path):
    """Return dict(nodes, elem_nodes, elsets, films).

    nodes: {nid: (x,y,z)}  (mm)
    elem_nodes: {eid: (n1,n2,n3,n4)}
    elsets: {name: set(eid)}
    films: {group_name: [(eid, 'F#'), ...]}  keyed by the '** ThermalGeometry.Face' comment
    """
    nodes = {}
    elem_nodes = {}
    elsets = {}
    films = {}
    mode = None
    cur_elset = None
    cur_film_group = None
    face_id_to_group = {"9001": "heatsink", "9002": "pcb_top", "9003": "pcb_bottom"}
    with open(inp_path) as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            if s.startswith("**"):
                # film group marker: "** ThermalGeometry.Face9001"
                if "ThermalGeometry.Face" in s:
                    fid = s.split("Face")[-1].strip()
                    cur_film_group = face_id_to_group.get(fid, fid)
                    films.setdefault(cur_film_group, [])
                continue
            if s.startswith("*"):
                u = s.upper()
                if u.startswith("*NODE FILE") or u.startswith("*NODE PRINT"):
                    mode = None
                elif u.startswith("*NODE"):
                    mode = "node"
                elif u.startswith("*ELEMENT"):
                    mode = "element"
                elif u.startswith("*ELSET"):
                    mode = "elset"
                    # *ELSET, ELSET=E_die_0
                    cur_elset = s.split("ELSET=")[-1].strip().split(",")[0].strip()
                    elsets.setdefault(cur_elset, set())
                elif u.startswith("*FILM"):
                    mode = "film"
                else:
                    mode = None
                continue
            # data line
            if mode == "node":
                parts = s.split(",")
                nid = int(parts[0])
                nodes[nid] = (float(parts[1]), float(parts[2]), float(parts[3]))
            elif mode == "element":
                parts = [p for p in s.split(",") if p != ""]
                eid = int(parts[0])
                elem_nodes[eid] = tuple(int(x) for x in parts[1:5])
            elif mode == "elset":
                for tok in s.split(","):
                    tok = tok.strip()
                    if tok:
                        elsets[cur_elset].add(int(tok))
            elif mode == "film":
                # eid,F#,Tamb,h
                parts = s.split(",")
                eid = int(parts[0])
                fn = parts[1].strip()
                films[cur_film_group].append((eid, fn))
    return {"nodes": nodes, "elem_nodes": elem_nodes, "elsets": elsets, "films": films}


def nodes_of_elset(mesh, elset_name):
    en = mesh["elem_nodes"]
    ns = set()
    for eid in mesh["elsets"].get(elset_name, ()):  # noqa
        for n in en[eid]:
            ns.add(n)
    return ns


def derive_probes(mesh, xy_override=None, ztol=0.2):
    """heatsink-top probe (Zmax fin tops) and PCB-bottom probe (Zmin).

    If xy_override is given (x,y), use it as the target (x,y) for BOTH probes
    (used so Trial B reuses Trial A's (x,y)).  Returns dict with probe info.
    """
    nodes = mesh["nodes"]
    hs_nodes = nodes_of_elset(mesh, "E_heatsink")
    pcb_nodes = nodes_of_elset(mesh, "E_pcb")
    # heatsink top plane
    zmax = max(nodes[n][2] for n in hs_nodes)
    top_plane = [n for n in hs_nodes if nodes[n][2] >= zmax - ztol]
    if xy_override is None:
        cx = sum(nodes[n][0] for n in top_plane) / len(top_plane)
        cy = sum(nodes[n][1] for n in top_plane) / len(top_plane)
    else:
        cx, cy = xy_override
    # heatsink node nearest (cx,cy) among top-plane nodes
    def d2(n):
        x, y, z = nodes[n]
        return (x - cx) ** 2 + (y - cy) ** 2
    hs_probe = min(top_plane, key=d2)
    # PCB bottom
    zmin = min(nodes[n][2] for n in pcb_nodes)
    bot_plane = [n for n in pcb_nodes if nodes[n][2] <= zmin + ztol]
    pcb_probe = min(bot_plane, key=d2)
    return {
        "target_xy": (cx, cy),
        "heatsink_top": {"node": hs_probe, "xyz": nodes[hs_probe], "zmax_plane": zmax},
        "pcb_bottom": {"node": pcb_probe, "xyz": nodes[pcb_probe], "zmin_plane": zmin},
    }


def junction_node(mesh, temps):
    """hottest node among E_die_0..7."""
    best_n, best_t = None, -1e30
    for i in range(8):
        for n in nodes_of_elset(mesh, f"E_die_{i}"):
            t = temps.get(n)
            if t is not None and t > best_t:
                best_t, best_n = t, n
    return best_n, best_t


def _tri_area_mm2(p0, p1, p2):
    ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    cx = ay * bz - az * by
    cy = az * bx - ax * bz
    cz = ax * by - ay * bx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def energy_balance(mesh, temps, h_si=50.0, tamb_k=298.15):
    """Independent convective heat-out per film group (W) from face temps x areas.

    q = sum_facets h * (Tmean_face - Tamb) * Area_m2.
    Returns {group: {"area_m2":.., "q_W":..}, "total_q_W":..}
    """
    nodes = mesh["nodes"]
    en = mesh["elem_nodes"]
    out = {}
    total = 0.0
    total_area = 0.0
    for grp, facets in mesh["films"].items():
        area_m2 = 0.0
        q = 0.0
        for eid, fn in facets:
            nn = en[eid]
            i0, i1, i2 = C3D4_FACE[fn]
            a, b, c = nn[i0], nn[i1], nn[i2]
            p0, p1, p2 = nodes[a], nodes[b], nodes[c]
            area = _tri_area_mm2(p0, p1, p2) * 1e-6  # m^2
            tmean = (temps[a] + temps[b] + temps[c]) / 3.0
            q += h_si * (tmean - tamb_k) * area
            area_m2 += area
        out[grp] = {"area_m2": area_m2, "q_W": q}
        total += q
        total_area += area_m2
    out["total_q_W"] = total
    out["total_area_m2"] = total_area
    return out


if __name__ == "__main__":
    import json
    case_dir = Path(sys.argv[1])
    inp = case_dir / "thermal.inp"
    mesh = parse_inp(inp)
    print("nodes", len(mesh["nodes"]), "elements", len(mesh["elem_nodes"]),
          "elsets", {k: len(v) for k, v in mesh["elsets"].items()})
    probes = derive_probes(mesh)
    print(json.dumps(probes, indent=2))
