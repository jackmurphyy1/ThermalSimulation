"""Build the real-geometry MI350 GPU/PCB + finned heatsink model and WRITE a
CalculiX steady-state thermal deck directly from the FreeCAD mesh.

Runs under FreeCAD's interpreter (freecadcmd). It:
  1. imports the REAL STEP solids (PCB, ceramic substrate, hollow stiffener ring,
     8 silicon XCD dies, finned aluminium heatsink) at their assembled positions,
  2. replaces the ~5,925 BGA balls with ONE solid copper plate,
  3. welds the whole stack into ONE conformal body with Part.generalFuse -- every
     internal interface, incl. dies->heatsink and ring->heatsink, is an ideal
     zero-resistance bond (authorised ideal contact),
  4. meshes it with Gmsh (linear C3D4 tets),
  5. writes a CalculiX *HEAT TRANSFER, STEADY STATE deck by hand -- assigning each
     element's material analytically (robust: the conformal mesh never crosses a
     material interface) and classifying every boundary facet into a convection
     film group (heatsink fins/sides/top, pcb_top exposed, pcb_bottom).

Writing the deck directly avoids FreeCAD's element-face<->CAD-face mapper, which
does not scale to the 221 fin faces x 5e5 elements of this model.

Deck unit system = FreeCAD's mm / mW / Kelvin (matches the validated baseline and
scripts/postprocess_fem_thermal.py):
  length mm | conductivity k_SI (W/mK == mW/mmK) | q_vol = P[W]*1e3 / vol[mm^3]
  film h_card = h_SI * 1e-3 | temperatures in Kelvin (ambient 298.15 K)

Env: THERMAL_SIM_CONFIG, THERMAL_SIM_OUTPUT_DIR (the run root, e.g.
runs/gpu_pcb_heatsink_realgeo), THERMAL_SIM_MESH (global,min in mm, optional).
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

SHIFT = 0.45          # BGA ball standoff (mm)
Z_CONTACT = -33.45    # die-top / ring-top / heatsink-base contact plane (mm)
# interface planes (mm) -- fused mesh never straddles these, so a centroid test
# assigns each element to exactly one material.
Z_PCB_TOP = -35.30
Z_CU_TOP = -34.85
Z_SUB_TOP = -34.45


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


def build_named_shapes(srcdoc):
    def g(name):
        obj = srcdoc.getObject(name)
        s = obj.Shape.copy()
        s.transformShape(obj.getGlobalPlacement().toMatrix())
        return s

    pcb = g(N_PCB)
    sub = g(N_SUB)
    ring = g(N_RING)
    dies = [g(n) for n in N_DIES]
    hs = srcdoc.getObject(N_HS).Shape.copy()      # RAW shape (spurious placement ignored)

    cu = Part.makeBox(70.37, 70.37, 0.45, V(-0.19, -34.23, Z_PCB_TOP))
    for s in (sub, ring, *dies):
        s.translate(V(0, 0, SHIFT))
    ring = ring.cut(sub)                          # ring rests on substrate top
    ext = []
    for d in dies:                                # extend die top to the contact plane
        bb = d.BoundBox
        cap = Part.makeBox(bb.XLength, bb.YLength, Z_CONTACT - bb.ZMax, V(bb.XMin, bb.YMin, bb.ZMax))
        ext.append(d.fuse(cap).removeSplitter())
    hs.translate(V(0, 0, Z_CONTACT - hs.BoundBox.ZMin))

    named = {"pcb": pcb, "copper_plate": cu, "substrate": sub, "ring": ring}
    for i, d in enumerate(ext):
        named[f"die_{i}"] = d
    named["heatsink"] = hs
    return named


def classify_material(cx, cy, cz, die_boxes):
    """Return region name for an element centroid (analytic, conformal mesh)."""
    if cz < Z_PCB_TOP:
        return "pcb"
    if cz < Z_CU_TOP:
        return "copper_plate"
    if cz < Z_SUB_TOP:
        return "substrate"
    if cz < Z_CONTACT:
        for i, (x0, x1, y0, y1) in enumerate(die_boxes):
            if x0 - 0.05 <= cx <= x1 + 0.05 and y0 - 0.05 <= cy <= y1 + 0.05:
                return f"die_{i}"
        return "ring"
    return "heatsink"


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

    # ---- geometry ----
    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)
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
    mesh_obj.FemMesh.write(str(mesh_dir / f"{case_name}.inp"))  # backup mesh dump
    doc.saveAs(str(fem_dir / f"{case_name}.FCStd"))             # geometry + mesh for result load

    # ---- extract nodes / elements ----
    nodes = fm.Nodes                    # {id: Vector} (mm)
    vols = fm.Volumes
    elem_nodes = {}
    elem_region = {}
    region_elems = {r: [] for r in named}
    for eid in vols:
        nn = fm.getElementNodes(eid)
        if len(nn) != 4:
            raise RuntimeError(f"element {eid} is not a 4-node tet (got {len(nn)})")
        p = [nodes[n] for n in nn]
        # CalculiX needs a positive Jacobian: enforce positive signed volume by
        # swapping the last two nodes when the tet is inverted.
        signed = (p[1] - p[0]).cross(p[2] - p[0]).dot(p[3] - p[0])
        if signed < 0:
            nn = (nn[0], nn[1], nn[3], nn[2])
            p = [p[0], p[1], p[3], p[2]]
        elem_nodes[eid] = nn
        cx = (p[0].x + p[1].x + p[2].x + p[3].x) / 4.0
        cy = (p[0].y + p[1].y + p[2].y + p[3].y) / 4.0
        cz = (p[0].z + p[1].z + p[2].z + p[3].z) / 4.0
        r = classify_material(cx, cy, cz, die_boxes)
        elem_region[eid] = r
        region_elems[r].append(eid)
    covered = sum(len(v) for v in region_elems.values())
    print("material coverage: %d/%d elements assigned" % (covered, len(vols)), flush=True)
    for r in named:
        print("   %-12s %d elems" % (r, len(region_elems[r])), flush=True)

    # ---- boundary facets (a tri shared by exactly one tet is on the boundary) ----
    # local-face node index sets for C3D4 (missing local node -> CalculiX face id)
    face_of_missing = {4: "F1", 3: "F2", 2: "F4", 1: "F3"}
    face_count = {}
    for eid, nn in elem_nodes.items():
        for miss in range(4):
            tri = tuple(sorted(nn[k] for k in range(4) if k != miss))
            face_count[tri] = face_count.get(tri, 0) + 1
    # second pass: emit boundary faces with owner element + local face id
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
                if nz > -0.5:                       # exclude downward base underside
                    grp = "heatsink"
            elif r == "pcb":
                if nz < -0.9 and fc.z < Z_PCB_TOP - 0.5:
                    grp = "pcb_bottom"
                elif nz > 0.9 and abs(fc.z - Z_PCB_TOP) < 0.05:
                    grp = "pcb_top"
            if grp is not None:
                # CalculiX C3D4 face from the missing local node index (0-based):
                cx_face = {0: "F3", 1: "F4", 2: "F2", 3: "F1"}[miss]
                film_groups[grp].append((eid, cx_face))
                area_groups[grp] += area_m2
    for grp in film_groups:
        print("film %-11s facets=%d area=%.5f m^2" % (grp, len(film_groups[grp]), area_groups[grp]), flush=True)

    # ---- write the CalculiX deck ----
    inp = case_dir / "thermal.inp"
    face_id = {"heatsink": 9001, "pcb_top": 9002, "pcb_bottom": 9003}
    with inp.open("w") as f:
        f.write("** Real-geometry MI350 GPU/PCB + finned heatsink, steady thermal.\n")
        f.write("** Units: mm / mW / Kelvin (k=W/mK numeric, h_card=h_SI*1e-3, Tamb=K).\n")
        f.write("*NODE, NSET=Nall\n")
        for nid in sorted(nodes):
            v = nodes[nid]
            f.write("%d,%.6f,%.6f,%.6f\n" % (nid, v.x, v.y, v.z))
        f.write("*ELEMENT, TYPE=C3D4, ELSET=Evolumes\n")
        for eid in sorted(elem_nodes):
            a, b, c, d = elem_nodes[eid]
            f.write("%d,%d,%d,%d,%d\n" % (eid, a, b, c, d))
        # material element sets
        def elset_name(r):
            return "E_" + r
        for r in order:
            ids = region_elems[r]
            if not ids:
                continue
            f.write(f"*ELSET, ELSET={elset_name(r)}\n")
            for i in range(0, len(ids), 8):
                f.write(",".join(str(x) for x in ids[i:i + 8]) + ",\n")
        # materials
        for r in order:
            if not region_elems[r]:
                continue
            k = parse_k(materials_lib[assignments[r]]["conductivity"])
            f.write(f"*MATERIAL, NAME=MAT_{r}\n*CONDUCTIVITY\n{k:.6g}\n")
        f.write("** Sections\n")
        for r in order:
            if region_elems[r]:
                f.write(f"*SOLID SECTION, ELSET={elset_name(r)}, MATERIAL=MAT_{r}\n")
        f.write("*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNall,%.5f\n" % ambient_k)
        f.write("*STEP, INC=2000\n*HEAT TRANSFER, STEADY STATE\n1.0,1.0,1e-05,1.0\n")
        # body heat sources (per die)
        for i in range(8):
            r = f"die_{i}"
            qvol = die_power[r] * 1e3 / die_vol_mm3[r]   # mW/mm^3
            f.write(f"** body heat {r}\n*DFLUX\n{elset_name(r)},BF,{qvol:.10f}\n")
        # convection films
        h_card = h_si * 1e-3
        for grp in ("heatsink", "pcb_top", "pcb_bottom"):
            if not film_groups[grp]:
                continue
            f.write(f"** convection {grp}\n*FILM\n** ThermalGeometry.Face{face_id[grp]}\n")
            for eid, fn in film_groups[grp]:
                f.write("%d,%s,%.5f,%.6g\n" % (eid, fn, ambient_k, h_card))
        f.write("*NODE FILE\nNT\n*EL FILE\nHFL\n*OUTPUT, FREQUENCY=1\n*END STEP\n")
    print("wrote deck:", inp, flush=True)

    # ---- manifest (for postprocess_fem_thermal + reproducibility) ----
    total_power = sum(die_power.values())
    boundaries = [
        {"name": f"{g}_air", "region": g, "type": "convection",
         "film_coefficient_W_per_m2_K": h_si, "ambient_K": ambient_k,
         "faces": [f"Face{face_id[g]}"], "area_m2": area_groups[g], "facets": len(film_groups[g])}
        for g in ("heatsink", "pcb_top", "pcb_bottom")
    ]
    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "fcstd": str(fem_dir / f"{case_name}.FCStd"),
        "deck": str(inp),
        "mesh": {"nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min},
        "geometry": {
            "source_cad": SRC, "ball_standoff_shift_mm": SHIFT, "contact_plane_z_mm": Z_CONTACT,
            "ring_cut_by_substrate": True, "die_extended_to_contact_plane_mm": Z_CONTACT,
            "heatsink_from_raw_shape": True, "interface_mode": "ideal_conformal_fused",
        },
        "model": {
            "case": case_name,
            "interface_mode": "ideal_conformal_fused",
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
        "notes": ("Real STEP solids fused into one conformal body; every interface "
                  "(incl. dies->heatsink and ring->heatsink) is an ideal zero-resistance "
                  "bond. BGA balls -> solid copper plate. Deck written directly from the "
                  "FreeCAD mesh (FreeCAD's CAD-face film mapper does not scale to the fins)."),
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
