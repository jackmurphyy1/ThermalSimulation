"""Build the MI350 GPU/PCB + finned heatsink model WITH the Laird Tflex CR910 gap
filler (the real solid already in GPU_PCB_Heatsink.FCStd) filling the void inside
the stiffener ring and around/over the 8 XCD dies, PLUS an effective copper-BGA
plate for the downward path, and write a CalculiX steady-state thermal deck.

This is the "filler" counterpart of scripts/build_realgeo_heatsink.py and
scripts/build_tim_heatsink.py. Geometry is taken EXACTLY from the FCStd (heatsink
resting on the ring, 150 um die-to-heatsink gap, CR910 filler solid); the only
assembly change is the standard BGA standoff -- the package (substrate, ring,
dies, filler AND heatsink) is nudged up SHIFT=0.45 mm to open room for the copper
plate, so every top-side relationship (heatsink-on-ring contact, 150 um die gap,
the filler) is preserved exactly.

HEAT PATHS:
  (1) die -> CR910 filler -> heatsink ; die sidewalls -> filler -> ring -> heatsink
  (2) die -> substrate -> effective copper plate -> PCB -> ambient

COPPER-BGA PLATE: full package-footprint 0.45 mm plate at an EFFECTIVE conductivity
k_eff = 385 * (ball_metal_area / footprint_area) so its vertical conductance equals
the real 5925 x 0.45 mm copper-ball field (k_eff = 70.97 W/mK, from the config).

Runs under FreeCAD's interpreter (freecadcmd). Env:
  THERMAL_SIM_CONFIG, THERMAL_SIM_OUTPUT_DIR, THERMAL_SIM_MESH (optional "global,min" mm).

Deck unit system = mm / mW / Kelvin (matches the validated baseline and
scripts/postprocess_fem_thermal.py).
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

import FreeCAD as App
import Part
import ObjectsFem
import yaml

_NUMBER = re.compile(r"[+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?")
_LENGTH_TO_MM = {"": 1.0, "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "µm": 1e-3}
V = App.Vector

SRC = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation/GPU_PCB_Heatsink.FCStd"
N_PCB = "Bare_PCB_step"
N_SUB = "Part__Feature6091"
N_RING = "Part__Feature6092"
N_DIES = [f"Part__Feature{n}" for n in range(6093, 6101)]
N_HS = "Part__Feature003"
N_FILLER = "TFlex_CR910_GapFiller"
N_GRAPHITE = "Graphite_Spreader"

SHIFT = 0.45          # BGA copper-ball standoff (mm) -- package nudged up by this
# Interface planes (mm) AFTER the +SHIFT nudge. The fused conformal mesh never
# straddles these, so an element-centroid test assigns each element to exactly one
# material. (unshifted plane + SHIFT)
Z_PCB_TOP = -35.30    # PCB top / copper-plate bottom (PCB is NOT shifted)
Z_CU_TOP = -34.85     # copper-plate top / substrate bottom   (-35.30 + 0.45)
Z_SUB_TOP = -34.45    # substrate top / die bottom / filler bottom  (-34.90 + 0.45)
Z_DIE_TOP = -33.60    # XCD die top / filler-cap bottom       (-34.05 + 0.45)
Z_CONTACT = -33.45    # ring top = filler top = graphite bottom  (-33.90 + 0.45)
Z_GRAPHITE_TOP = -33.40  # graphite top = heatsink base       (-33.85 + 0.45)


def parse_len(text):
    m = re.match(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµ]*)\s*$", text)
    return float(m.group(1)) * _LENGTH_TO_MM[m.group(2)]


def parse_power_w(text):
    m = re.match(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)\s*$", text)
    return float(m.group(1)) * {"": 1.0, "W": 1.0, "kW": 1e3, "mW": 1e-3}[m.group(2)]


def parse_temp_k(text):
    m = re.match(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z°]*)\s*$", text)
    mag = float(m.group(1)); u = m.group(2).lstrip("°").lower()
    return mag if u in ("k", "kelvin") else mag + 273.15


def parse_k(text):
    return float(_NUMBER.search(text).group(0))


def build_named_shapes(srcdoc, graphite_t=None):
    """Load every solid at its EXACT placement in GPU_PCB_Heatsink.FCStd, then nudge
    the package (substrate/ring/dies/filler/heatsink) up by SHIFT to open room for
    the copper-BGA plate. The PCB stays fixed. The copper plate is a full package-
    footprint box filling PCB-top..substrate-bottom. Only boolean: ring.cut(sub)
    (removes the ~590 mm^3 ring/substrate interpenetration; does not move the ring).

    graphite_t (mm): if None, the 50 um spreader is read straight from the FCStd
    solid (validated baseline). If set, the spreader is rebuilt as a box over the
    full heatsink base footprint spanning [Z_CONTACT, Z_CONTACT+t] and the heatsink
    is lifted by (t - 0.05) so it bonds to the graphite top -- the physical
    "spreader bonded under the base" design used for the thickness sweep."""
    def g(name):                      # package parts: identity own placement, parent frame
        obj = srcdoc.getObject(name)
        s = obj.Shape.copy()
        s.transformShape(obj.getGlobalPlacement().toMatrix())
        return s

    pcb = g(N_PCB)                     # NOT shifted
    sub = g(N_SUB)
    ring = g(N_RING)
    dies = [g(n) for n in N_DIES]
    filler = srcdoc.getObject(N_FILLER).Shape.copy()   # top-level, already global
    hs = srcdoc.getObject(N_HS).Shape.copy()           # top-level raw shape, base at -33.85

    if graphite_t is None:
        graphite = srcdoc.getObject(N_GRAPHITE).Shape.copy()  # top-level, already global
        for s in (sub, ring, filler, graphite, hs, *dies):
            s.translate(V(0, 0, SHIFT))
    else:
        for s in (sub, ring, filler, hs, *dies):
            s.translate(V(0, 0, SHIFT))
        hbb = hs.BoundBox              # heatsink base footprint (full rectangle) + base Z
        z_g_top = Z_CONTACT + graphite_t
        hs.translate(V(0, 0, z_g_top - hbb.ZMin))   # land heatsink base on graphite top (idempotent)
        graphite = Part.makeBox(hbb.XLength, hbb.YLength, graphite_t,
                                V(hbb.XMin, hbb.YMin, Z_CONTACT))
    ring = ring.cut(sub)               # ring rests on substrate top (drop interpenetration)

    # effective copper-BGA plate over the substrate footprint, PCB-top..substrate-bottom
    sb = sub.BoundBox
    cu = Part.makeBox(sb.XLength, sb.YLength, Z_CU_TOP - Z_PCB_TOP,
                      V(sb.XMin, sb.YMin, Z_PCB_TOP))

    named = {"pcb": pcb, "copper_plate": cu, "substrate": sub, "ring": ring}
    for i, d in enumerate(dies):
        named[f"die_{i}"] = d
    named["filler"] = filler
    named["graphite"] = graphite
    named["heatsink"] = hs
    return named


def classify_material(cx, cy, cz, die_boxes, filler_shape, filler_bb, z_g_top=Z_GRAPHITE_TOP):
    """Region name for an element centroid (analytic Z/footprint fast-path + a
    point-in-solid test only for the ring-vs-filler lateral band)."""
    if cz < Z_PCB_TOP:
        return "pcb"
    if cz < Z_CU_TOP:
        return "copper_plate"
    if cz < Z_SUB_TOP:
        return "substrate"
    if cz >= z_g_top:
        return "heatsink"
    if cz >= Z_CONTACT:
        return "graphite"          # PGS band [Z_CONTACT, z_g_top]
    # Z_SUB_TOP <= cz < Z_CONTACT
    for i, (x0, x1, y0, y1) in enumerate(die_boxes):
        if x0 - 0.05 <= cx <= x1 + 0.05 and y0 - 0.05 <= cy <= y1 + 0.05:
            if cz < Z_DIE_TOP:
                return f"die_{i}"
            return "filler"            # 150 um CR910 cap over the die
    # outside every die footprint: filler (inside ring opening) or ring frame
    if not (filler_bb.XMin - 0.02 <= cx <= filler_bb.XMax + 0.02 and
            filler_bb.YMin - 0.02 <= cy <= filler_bb.YMax + 0.02):
        return "ring"
    if filler_shape.isInside(V(cx, cy, cz), 1e-3, True):
        return "filler"
    return "ring"


def main():
    config_path = Path(os.environ["THERMAL_SIM_CONFIG"])
    run_root = Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
    geom_dir = run_root / "geometry"
    mesh_dir = run_root / "mesh"
    case_dir = run_root / "case"
    fem_dir = run_root / "fem"
    for d in (geom_dir, mesh_dir, case_dir, fem_dir):
        d.mkdir(parents=True, exist_ok=True)

    config = yaml.safe_load(config_path.read_text())
    case_name = config["case"]["name"]
    materials_lib = config["materials"]
    assignments = config["assignments"]
    h_si = parse_k(config["convection"]["coefficient"])
    ambient_k = parse_temp_k(config["convection"]["ambient"])
    gsz, gmin = os.environ.get("THERMAL_SIM_MESH", "").split(",") if os.environ.get("THERMAL_SIM_MESH") else (
        config["mesh"]["global_size"], config["mesh"].get("min_size", config["mesh"]["global_size"]))
    mesh_max = parse_len(gsz)
    mesh_min = parse_len(gmin)

    die_power = {s["region"]: parse_power_w(s["value"]) for s in config["heat_sources"]}

    graphite_t_env = os.environ.get("THERMAL_SIM_GRAPHITE_T")
    graphite_t = float(graphite_t_env) if graphite_t_env else None
    ground_c = os.environ.get("THERMAL_SIM_HEATSINK_GROUND_C")
    ground_k = (float(ground_c) + 273.15) if ground_c is not None else None
    ground_top = os.environ.get("THERMAL_SIM_GROUND_TOP") not in (None, "", "0")
    ground_top_tol = float(os.environ.get("THERMAL_SIM_GROUND_TOP_TOL", "0.05"))

    # ---- geometry (EXACT in-file placements; package nudged +SHIFT for the BGA plate) ----
    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc, graphite_t)
    # derive the graphite-top / heatsink-base plane from the actual solid so the
    # classifier stays correct whatever graphite thickness the master FCStd carries.
    z_g_top = named["graphite"].BoundBox.ZMax
    filler_shape = named["filler"]
    filler_bb = filler_shape.BoundBox
    print("Exact in-file geometry; package nudged +%.3f mm for copper plate. Planes: "
          "CU_TOP=%.2f SUB_TOP=%.2f DIE_TOP=%.2f CONTACT=%.2f | graphite_t=%s mm z_g_top=%.3f"
          % (SHIFT, Z_CU_TOP, Z_SUB_TOP, Z_DIE_TOP, Z_CONTACT,
             ("%.3f" % graphite_t) if graphite_t is not None else "50um(FCStd)", z_g_top), flush=True)
    for nm, sh in named.items():
        bb = sh.BoundBox
        print("  %-12s Z[%.3f,%.3f] vol=%.2f" % (nm, bb.ZMin, bb.ZMax, sh.Volume), flush=True)
    die_boxes = []
    for i in range(8):
        bb = named[f"die_{i}"].BoundBox
        die_boxes.append((bb.XMin, bb.XMax, bb.YMin, bb.YMax))
    die_vol_mm3 = {f"die_{i}": named[f"die_{i}"].Volume for i in range(8)}

    order = list(named)
    parts = [named[n] for n in order]
    fused, _ = parts[0].generalFuse(parts[1:])
    if len(fused.Solids) != len(named):
        raise RuntimeError(f"fuse produced {len(fused.Solids)} solids, expected {len(named)}")
    print("generalFuse ok: %d solids, %d faces" % (len(fused.Solids), len(fused.Faces)), flush=True)

    doc = App.newDocument(f"{case_name}")
    thermal = doc.addObject("Part::Feature", "ThermalGeometry")
    thermal.Shape = fused
    doc.recompute()
    Part.export([thermal], str(geom_dir / "assembled.step"))

    # ---- mesh ----
    mesh_obj = ObjectsFem.makeMeshGmsh(doc, f"{case_name}_mesh")
    mesh_obj.Shape = thermal
    mesh_obj.CharacteristicLengthMax = mesh_max
    mesh_obj.CharacteristicLengthMin = mesh_min
    from femmesh.gmshtools import GmshTools
    GmshTools(mesh_obj).create_mesh()
    fm = mesh_obj.FemMesh
    if fm.NodeCount == 0 or fm.VolumeCount == 0:
        raise RuntimeError("empty mesh")
    print("MESH nodes=%d elements=%d" % (fm.NodeCount, fm.VolumeCount), flush=True)
    mesh_obj.FemMesh.write(str(mesh_dir / f"{case_name}.inp"))
    doc.saveAs(str(fem_dir / f"{case_name}.FCStd"))

    # ---- extract nodes / elements ----
    nodes = fm.Nodes
    vols = fm.Volumes
    elem_nodes = {}
    elem_region = {}
    region_elems = {r: [] for r in named}
    for eid in vols:
        nn = fm.getElementNodes(eid)
        if len(nn) != 4:
            raise RuntimeError(f"element {eid} is not a 4-node tet (got {len(nn)})")
        p = [nodes[n] for n in nn]
        signed = (p[1] - p[0]).cross(p[2] - p[0]).dot(p[3] - p[0])
        if signed < 0:
            nn = (nn[0], nn[1], nn[3], nn[2])
            p = [p[0], p[1], p[3], p[2]]
        elem_nodes[eid] = nn
        cx = (p[0].x + p[1].x + p[2].x + p[3].x) / 4.0
        cy = (p[0].y + p[1].y + p[2].y + p[3].y) / 4.0
        cz = (p[0].z + p[1].z + p[2].z + p[3].z) / 4.0
        r = classify_material(cx, cy, cz, die_boxes, filler_shape, filler_bb, z_g_top)
        elem_region[eid] = r
        region_elems[r].append(eid)
    covered = sum(len(v) for v in region_elems.values())
    print("material coverage: %d/%d elements assigned" % (covered, len(vols)), flush=True)
    for r in order:
        print("   %-12s %d elems" % (r, len(region_elems[r])), flush=True)

    # ---- boundary facets (a tri shared by exactly one tet is on the boundary) ----
    face_count = {}
    for eid, nn in elem_nodes.items():
        for miss in range(4):
            tri = tuple(sorted(nn[k] for k in range(4) if k != miss))
            face_count[tri] = face_count.get(tri, 0) + 1
    film_groups = {"heatsink": [], "pcb_top": [], "pcb_bottom": []}
    area_groups = {"heatsink": 0.0, "pcb_top": 0.0, "pcb_bottom": 0.0}
    seen = set()
    for eid, nn in elem_nodes.items():
        r = elem_region[eid]
        ec = None
        for miss in range(4):
            tri_nodes = [nn[k] for k in range(4) if k != miss]
            tri = tuple(sorted(tri_nodes))
            if face_count.get(tri, 0) != 1 or tri in seen:
                continue
            seen.add(tri)
            p0, p1, p2 = (nodes[t] for t in tri_nodes)
            n = (p1 - p0).cross(p2 - p0)
            if n.Length == 0:
                continue
            if ec is None:
                q = [nodes[x] for x in nn]
                ec = V((q[0].x + q[1].x + q[2].x + q[3].x) / 4.0,
                       (q[0].y + q[1].y + q[2].y + q[3].y) / 4.0,
                       (q[0].z + q[1].z + q[2].z + q[3].z) / 4.0)
            fc = V((p0.x + p1.x + p2.x) / 3.0, (p0.y + p1.y + p2.y) / 3.0, (p0.z + p1.z + p2.z) / 3.0)
            if n.dot(fc - ec) < 0:
                n = n.multiply(-1.0)
            nz = n.z / n.Length
            area_m2 = 0.5 * n.Length * 1e-6
            grp = None
            if r == "heatsink":
                if nz > -0.5:
                    grp = "heatsink"
            elif r == "pcb":
                if nz < -0.9 and fc.z < Z_PCB_TOP - 0.5:
                    grp = "pcb_bottom"
                elif nz > 0.9 and abs(fc.z - Z_PCB_TOP) < 0.05:
                    grp = "pcb_top"
            if grp is not None:
                cx_face = {0: "F3", 1: "F4", 2: "F2", 3: "F1"}[miss]
                film_groups[grp].append((eid, cx_face))
                area_groups[grp] += area_m2
    for grp in film_groups:
        print("film %-11s facets=%d area=%.5f m^2" % (grp, len(film_groups[grp]), area_groups[grp]), flush=True)

    # ---- write the CalculiX deck ----
    inp = case_dir / "thermal.inp"
    face_id = {"heatsink": 9001, "pcb_top": 9002, "pcb_bottom": 9003}
    with inp.open("w") as f:
        f.write("** MI350 GPU/PCB + finned heatsink + CR910 gap filler + effective copper-BGA plate, steady thermal.\n")
        f.write("** Units: mm / mW / Kelvin (k=W/mK numeric, h_card=h_SI*1e-3, Tamb=K).\n")
        f.write("*NODE, NSET=Nall\n")
        for nid in sorted(nodes):
            v = nodes[nid]
            f.write("%d,%.6f,%.6f,%.6f\n" % (nid, v.x, v.y, v.z))
        f.write("*ELEMENT, TYPE=C3D4, ELSET=Evolumes\n")
        for eid in sorted(elem_nodes):
            a, b, c, d = elem_nodes[eid]
            f.write("%d,%d,%d,%d,%d\n" % (eid, a, b, c, d))

        def elset_name(r):
            return "E_" + r
        for r in order:
            ids = region_elems[r]
            if not ids:
                continue
            f.write(f"*ELSET, ELSET={elset_name(r)}\n")
            for i in range(0, len(ids), 8):
                f.write(",".join(str(x) for x in ids[i:i + 8]) + ",\n")
        if ground_k is not None:
            hs_all = sorted({n for eid in region_elems["heatsink"] for n in elem_nodes[eid]})
            if ground_top:
                z_top = max(nodes[n].z for n in hs_all)
                gnodes = sorted(n for n in hs_all if nodes[n].z >= z_top - ground_top_tol)
                print("ground = heatsink TOP plane z=%.3f (+/- %.3f): %d/%d nodes"
                      % (z_top, ground_top_tol, len(gnodes), len(hs_all)), flush=True)
            else:
                gnodes = hs_all
                print("ground = ENTIRE heatsink: %d nodes" % len(gnodes), flush=True)
            f.write("*NSET, NSET=Nheatsink\n")
            for i in range(0, len(gnodes), 8):
                f.write(",".join(str(x) for x in gnodes[i:i + 8]) + ",\n")
        for r in order:
            if not region_elems[r]:
                continue
            mat = materials_lib[assignments[r]]
            if mat.get("type") == "orthotropic":
                k_ip = parse_k(mat["conductivity"])
                k_tp = parse_k(mat["conductivity_through_plane"])
                f.write(f"*MATERIAL, NAME=MAT_{r}\n*CONDUCTIVITY, TYPE=ORTHO\n"
                        f"{k_ip:.6g},{k_ip:.6g},{k_tp:.6g}\n")
            else:
                k = parse_k(mat["conductivity"])
                f.write(f"*MATERIAL, NAME=MAT_{r}\n*CONDUCTIVITY\n{k:.6g}\n")
        f.write("** Sections\n")
        for r in order:
            if region_elems[r]:
                f.write(f"*SOLID SECTION, ELSET={elset_name(r)}, MATERIAL=MAT_{r}\n")
        f.write("*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNall,%.5f\n" % ambient_k)
        f.write("*STEP, INC=2000\n*HEAT TRANSFER, STEADY STATE\n1.0,1.0,1e-05,1.0\n")
        for i in range(8):
            r = f"die_{i}"
            qvol = die_power[r] * 1e3 / die_vol_mm3[r]   # mW/mm^3
            f.write(f"** body heat {r}\n*DFLUX\n{elset_name(r)},BF,{qvol:.10f}\n")
        h_card = h_si * 1e-3
        skip_hs_film = ground_k is not None and not ground_top
        conv_groups = ("pcb_top", "pcb_bottom") if skip_hs_film else ("heatsink", "pcb_top", "pcb_bottom")
        for grp in conv_groups:
            if not film_groups[grp]:
                continue
            f.write(f"** convection {grp}\n*FILM\n** ThermalGeometry.Face{face_id[grp]}\n")
            for eid, fn in film_groups[grp]:
                f.write("%d,%s,%.5f,%.6g\n" % (eid, fn, ambient_k, h_card))
        if ground_k is not None:
            gnote = "heatsink TOP plane" if ground_top else "entire heat sink"
            f.write(f"** {gnote} held at fixed thermal ground (Dirichlet)\n"
                    "*BOUNDARY\nNheatsink,11,11,%.5f\n" % ground_k)
        f.write("*NODE FILE\nNT\n*EL FILE\nHFL\n")
        if ground_k is not None:
            f.write("*NODE PRINT, NSET=Nheatsink, TOTALS=YES\nRFL\n")
        f.write("*OUTPUT, FREQUENCY=1\n*END STEP\n")
    print("wrote deck:", inp, flush=True)

    # ---- manifest ----
    total_power = sum(die_power.values())
    conv_groups_m = ("pcb_top", "pcb_bottom") if (ground_k is not None and not ground_top) else ("heatsink", "pcb_top", "pcb_bottom")
    boundaries = [
        {"name": f"{g}_air", "region": g, "type": "convection",
         "film_coefficient_W_per_m2_K": h_si, "ambient_K": ambient_k,
         "faces": [f"Face{face_id[g]}"], "area_m2": area_groups[g], "facets": len(film_groups[g])}
        for g in conv_groups_m
    ]
    if ground_k is not None:
        boundaries.append({"name": "heatsink_ground",
                           "region": "heatsink_top" if ground_top else "heatsink",
                           "type": "prescribed_temperature", "temperature_K": ground_k,
                           "note": ("heat sink TOP plane clamped at fixed thermal ground (Dirichlet)"
                                    if ground_top else
                                    "entire heat sink clamped at fixed thermal ground (Dirichlet)")})
    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "fcstd": str(fem_dir / f"{case_name}.FCStd"),
        "deck": str(inp),
        "mesh": {"nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min},
        "geometry": {
            "source_cad": SRC, "exact_in_file_placements": True,
            "package_shift_for_bga_mm": SHIFT,
            "planes": {"pcb_top": Z_PCB_TOP, "cu_top": Z_CU_TOP, "sub_top": Z_SUB_TOP,
                       "die_top": Z_DIE_TOP, "contact": Z_CONTACT, "graphite_top": z_g_top},
            "graphite_thickness_mm": (graphite_t if graphite_t is not None else 0.05),
            "ring_cut_by_substrate": True, "heatsink_from_raw_shape": True,
            "filler_from_fcstd_solid": True,
            "interface_mode": "ideal_conformal_fused_with_real_filler",
        },
        "model": {
            "case": case_name,
            "interface_mode": "ideal_conformal_fused_with_real_filler",
            "copper_plate_note": ("effective medium for 5925 x 0.45mm copper balls: "
                                  "k_eff = 385 * 942.34/5112.2 = 70.97 W/mK over the full footprint"),
            "materials": [{"region": r, "material": assignments[r],
                           "k_W_mK": parse_k(materials_lib[assignments[r]]["conductivity"]),
                           "elements": len(region_elems[r])} for r in order],
            "heat_sources": [{"name": f"xcd_{r}_power", "region": r, "power_W": die_power[r],
                              "qvol_mW_per_mm3": die_power[r] * 1e3 / die_vol_mm3[r]}
                             for r in [f"die_{i}" for i in range(8)]],
            "boundaries": boundaries,
            "initial_temperature_K": ambient_k,
            "total_applied_power_W": total_power,
        },
        "notes": ("Real STEP solids at their EXACT placements in GPU_PCB_Heatsink.FCStd; "
                  "the package (substrate/ring/dies/CR910-filler/heatsink) is nudged up "
                  "0.45 mm for the copper-ball standoff, preserving the heatsink-on-ring "
                  "contact, the 150 um die gap and the filler. Heat: die->CR910 filler->"
                  "heatsink (and die->filler->ring->heatsink laterally), plus die->substrate"
                  "->effective-copper plate->PCB->air. All interfaces are ideal shared-node "
                  "bonds; the CR910 (k=9.2) sets the die-to-heatsink resistance."),
    }
    (fem_dir / f"{case_name}_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": "ok", "deck": str(inp), "fcstd": str(fem_dir / f"{case_name}.FCStd"),
                      "nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                      "film_area_heatsink_m2": area_groups["heatsink"]}), flush=True)


if __name__ in ("__main__", os.path.splitext(os.path.basename(__file__))[0]):
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
