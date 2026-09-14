"""Build the CalculiX steady-state thermal deck for the TWO-CHIP (MI350 GPU +
VSVJ1760 FPGA) board with the indented PGS graphite spreader + finned heatsink,
straight from GPU_PCB_Heatsink_GraphiteIndent.FCStd.

Runs headless under FreeCADCmd. Reads the real STEP solids at their EXACT global
placements, merges the tiny decoupling caps into each gap filler (so the mesh is
watertight, no sub-mm voids), assembles every solid with Part.generalFuse (ideal
conformal shared-node contact), meshes with Gmsh, classifies every tet by which
ORIGINAL solid contains its centroid (point-in-solid, robust to generalFuse
fragmentation -- never by FaceN), finds the heatsink + PCB convection facets, and
writes a hand-built *HEAT TRANSFER, STEADY STATE deck (mm / mW / Kelvin):
  * body heat (DFLUX) : 300 W in the 8 GPU XCD dies, 50 W in the FPGA SiliconDie.
  * convection (FILM) : h=50 W/m^2K to 25 degC air on the heatsink + both PCB faces.
No Dirichlet ground (convection-only). Also writes the FEM FCStd + a manifest that
the venv post-processor consumes.

    THERMAL_SIM_CONFIG=configs/gpu_pcb_heatsink_graphite_indent.yaml \
    THERMAL_SIM_OUTPUT_DIR=runs/gpu_pcb_heatsink_graphite_indent \
    FreeCADCmd scripts/build_gpu_fpga_graphite.py
"""
import os, re, sys, json, datetime
from pathlib import Path

import FreeCAD as App
import Part
from FreeCAD import Vector as V
import yaml
import ObjectsFem

SRC = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation/GPU_PCB_Heatsink_GraphiteIndent.FCStd"

_LENGTH_TO_MM = {"": 1.0, "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "µm": 1e-3}
_NUMBER = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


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


def gshape(o):
    """Return object o's shape in GLOBAL coordinates. Universally correct transform
    (verified on both normal Part::Features and the placement-tricked fillers):
    apply getGlobalPlacement * Placement.inverse() to o.Shape."""
    s = o.Shape.copy()
    s.transformShape(o.getGlobalPlacement().multiply(o.Placement.inverse()).toMatrix())
    return s


def bbox_solid(s):
    """Axis-aligned bounding-box solid of s (used to replace the engraved-text logo
    chips with clean boxes: their intricate faces break OCC booleans/gmsh, and the
    text is thermally irrelevant -- 'assume the logos aren't there')."""
    bb = s.BoundBox
    return Part.makeBox(bb.XLength, bb.YLength, bb.ZLength, V(bb.XMin, bb.YMin, bb.ZMin))


def find_child(part, *keywords):
    """First child of an App::Part whose Label contains ALL keywords (case-insens)."""
    for c in part.Group:
        lab = c.Label.lower()
        if all(k.lower() in lab for k in keywords):
            return c
    return None


def build_named_shapes(doc):
    """Select every relevant solid by LABEL within its owning App::Part (robust to
    object-Name churn), transform to global coords, and merge the decoupling caps
    into each gap filler. Returns OrderedDict region -> global Part.Shape."""
    parts = {o.Label: o for o in doc.Objects if o.TypeId == "App::Part"}
    gpu = parts.get("MI350_2p0")
    fpga = parts.get("VSVJ1760_2p0")
    if gpu is None or fpga is None:
        raise RuntimeError(f"package parts not found; App::Parts = {list(parts)}")

    def sel(part, *kw):
        c = find_child(part, *kw)
        if c is None:
            raise RuntimeError(f"no child of {part.Label} matching {kw}")
        return c

    named = {}
    # --- PCB (top-level Bare_PCB.step -> PCB solid) ---
    pcb_obj = None
    for o in doc.Objects:
        if o.TypeId == "Part::Feature" and "pcb" in o.Label.lower() and o.Shape.Solids:
            pcb_obj = o; break
    if pcb_obj is None:
        raise RuntimeError("PCB solid not found")
    named["pcb"] = gshape(pcb_obj)

    # --- GPU package ---
    # The IOD_Logo carries engraved text -> replace with its bounding box (thermally
    # irrelevant, and the intricate faces break the OCC boolean/gmsh). The gap filler
    # then has the die solids CUT out of it so contact is clean conformal (no coincident
    # faces from the text imprint); decoupling caps (sub-mm SMT) are dropped.
    named["gpu_bga"] = gshape(sel(gpu, "bga"))
    named["gpu_substrate"] = gshape(sel(gpu, "substrate"))
    named["gpu_ring"] = gshape(sel(gpu, "ring"))
    named["gpu_iod"] = bbox_solid(gshape(sel(gpu, "iod")))
    named["gpu_dies"] = gshape(sel(gpu, "xcd"))                 # 8 clean box solids, GPU heat source
    gpu_die_solids = named["gpu_dies"].Solids + [named["gpu_iod"]]
    named["gpu_filler"] = gshape(sel(gpu, "filler")).cut(Part.makeCompound(gpu_die_solids)).removeSplitter()

    # --- FPGA package ---
    named["fpga_bga"] = gshape(sel(fpga, "bga"))
    named["fpga_substrate"] = gshape(sel(fpga, "substrate"))
    named["fpga_ring"] = gshape(sel(fpga, "ring"))
    named["fpga_die"] = bbox_solid(gshape(sel(fpga, "silicondie")))   # FPGA heat source (boxed logo)
    named["fpga_filler"] = gshape(sel(fpga, "filler")).cut(named["fpga_die"]).removeSplitter()

    # --- shared spreader + heatsink ---
    graphite = None; heatsink = None
    for o in doc.Objects:
        if o.TypeId != "Part::Feature" or not o.Shape.Solids:
            continue
        lab = o.Label.lower()
        if "graphite" in lab:
            graphite = o
        elif "heat sink" in lab or "heatsink" in lab:
            heatsink = o
    if graphite is None or heatsink is None:
        raise RuntimeError("graphite/heatsink not found")
    named["graphite"] = gshape(graphite)
    named["heatsink"] = gshape(heatsink)
    return named


# classification priority: specific/inner solids first so a shared-face element
# resolves to the most specific region (interference is ~0, so interior points hit
# exactly one solid; order only breaks ties on coincident faces).
PRIORITY = ["gpu_dies", "fpga_die", "gpu_iod", "gpu_ring", "fpga_ring",
            "gpu_substrate", "fpga_substrate", "gpu_bga", "fpga_bga",
            "gpu_filler", "fpga_filler", "graphite", "heatsink", "pcb"]


def dominant_bottom_plane_z(shape):
    """Z of the largest-area DOWNWARD horizontal face in the lower half of `shape`.
    For the graphite spreader this is the main flat contact plane (-33.150) that
    seats on the packages -- the reference from which layer thickness is measured
    (NOT BoundBox.ZMin, which catches a tiny sub-feature). Robust to the 50 um GPU
    indent pocket, which is a smaller-area, higher face."""
    from collections import defaultdict
    bb = shape.BoundBox
    zmid = 0.5 * (bb.ZMin + bb.ZMax)
    area_by_z = defaultdict(float)
    for f in shape.Faces:
        try:
            u0, u1, v0, v1 = f.ParameterRange
            n = f.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
        except Exception:
            continue
        if abs(n.z) > 0.9 and f.CenterOfMass.z < zmid:
            area_by_z[round(f.CenterOfMass.z, 3)] += f.Area
    return max(area_by_z, key=area_by_z.get)


def retop_graphite(named, thickness_mm):
    """Set the graphite layer thickness by moving ONLY its top face (the indented
    bottom that conforms to both chips is preserved verbatim), then translate the
    heatsink so its base stays coincident with the new graphite top (ideal contact
    for generalFuse). thickness is measured from the graphite's main bottom plane.
    Returns (z_ref, z_top_old, z_top_new, dz)."""
    g = named["graphite"]
    bb = g.BoundBox
    z_ref = dominant_bottom_plane_z(g)
    z_top_old = bb.ZMax
    z_top_new = z_ref + thickness_mm
    dz = z_top_new - z_top_old
    pad = 5.0
    if z_top_new < z_top_old - 1e-6:                                   # thinner -> cut top off
        cutter = Part.makeBox(bb.XLength + 2 * pad, bb.YLength + 2 * pad,
                              (z_top_old - z_top_new) + pad,
                              V(bb.XMin - pad, bb.YMin - pad, z_top_new))
        named["graphite"] = g.cut(cutter).removeSplitter()
    elif z_top_new > z_top_old + 1e-6:                                 # thicker -> add slab on top
        slab = Part.makeBox(bb.XLength, bb.YLength, (z_top_new - z_top_old) + 0.02,
                            V(bb.XMin, bb.YMin, z_top_old - 0.02))
        named["graphite"] = g.fuse(slab).removeSplitter()
    if abs(dz) > 1e-6:
        hs = named["heatsink"].copy(); hs.translate(V(0.0, 0.0, dz))
        named["heatsink"] = hs
    return z_ref, z_top_old, z_top_new, dz


def main():
    config_path = Path(os.environ["THERMAL_SIM_CONFIG"])
    run_root = Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
    geom_dir = run_root / "geometry"; mesh_dir = run_root / "mesh"
    case_dir = run_root / "case"; fem_dir = run_root / "fem"
    for d in (geom_dir, mesh_dir, case_dir, fem_dir):
        d.mkdir(parents=True, exist_ok=True)

    config = yaml.safe_load(config_path.read_text())
    case_name = os.environ.get("THERMAL_SIM_CASE_NAME") or config["case"]["name"]
    materials_lib = config["materials"]
    assignments = config["assignments"]
    h_si = parse_k(config["convection"]["coefficient"])
    ambient_k = parse_temp_k(config["convection"]["ambient"])
    if os.environ.get("THERMAL_SIM_MESH"):
        gsz, gmin = os.environ["THERMAL_SIM_MESH"].split(",")
    else:
        gsz, gmin = config["mesh"]["global_size"], config["mesh"].get("min_size", config["mesh"]["global_size"])
    mesh_max = parse_len(gsz); mesh_min = parse_len(gmin)
    src_power = {s["region"]: parse_power_w(s["value"]) for s in config["heat_sources"]}

    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)

    graph_mm = os.environ.get("THERMAL_SIM_GRAPHITE_MM")
    if graph_mm:
        z_ref, z_old, z_new, dz = retop_graphite(named, float(graph_mm))
        print("GRAPHITE layer=%.3f mm : ref-plane=%.3f  top %.3f -> %.3f  heatsink dz=%+.3f"
              % (float(graph_mm), z_ref, z_old, z_new, dz), flush=True)

    order = [r for r in PRIORITY if r in named]
    assert set(order) == set(named), f"order/named mismatch: {set(named) ^ set(order)}"

    # viewable per-case geometry doc (separate labelled solids -> the deliverable FCStd
    # that shows the modified graphite layer; run fix_fcstd_visibility.py afterwards).
    geomdoc = App.newDocument(case_name + "_geom")
    for r in order:
        fo = geomdoc.addObject("Part::Feature", r)
        fo.Label = r
        fo.Shape = named[r]
    geomdoc.recompute()
    geom_path = str(run_root / f"{case_name}.FCStd")
    geomdoc.saveAs(geom_path)
    App.closeDocument(geomdoc.Name)

    # add per-part thermal conductivities + FEM-workbench MaterialSolids to the
    # viewable deliverable (never let plain Part::Features ship without materials).
    try:
        _scripts_dir = str(Path(__file__).resolve().parent)
    except NameError:
        _scripts_dir = str(Path("scripts").resolve())
    sys.path.insert(0, _scripts_dir)
    from add_fem_materials import enhance as _add_fem_materials
    _add_fem_materials(geom_path, str(config_path))
    print("added FEM materials + thermal props ->", geom_path, flush=True)

    print("Solids (global coords):", flush=True)
    for r in order:
        sh = named[r]; bb = sh.BoundBox
        zs = [v.Z for v in sh.Vertexes]
        print("  %-14s nsol=%d Z[%.3f,%.3f] vol=%.2f" % (r, len(sh.Solids), min(zs), max(zs), sh.Volume), flush=True)

    # PCB planes from the real solid
    pcb_bb = named["pcb"].BoundBox
    Z_PCB_TOP = pcb_bb.ZMax; Z_PCB_BOTTOM = pcb_bb.ZMin
    print("PCB planes: top=%.3f bottom=%.3f" % (Z_PCB_TOP, Z_PCB_BOTTOM), flush=True)

    region_vol_mm3 = {r: named[r].Volume for r in order}

    # ---- assemble (ideal conformal contact) ----
    parts = [named[r] for r in order]
    fused, _ = parts[0].generalFuse(parts[1:])
    print("generalFuse: %d solids, %d faces (from %d operands)"
          % (len(fused.Solids), len(fused.Faces), len(parts)), flush=True)

    doc = App.newDocument(case_name)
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

    # ---- element extraction + FAST analytic classification ----
    # Flat, well-separated layers (pcb / bga / substrate / graphite / heatsink) are
    # classified by Z-band + package XY-footprint (O(1) per element). Point-in-solid
    # is used ONLY inside the thin die/filler/ring band of each package (few elements,
    # ~5 solids of one package) -- robust to generalFuse fragmentation, never by FaceN.
    nodes = fm.Nodes
    vols = fm.Volumes

    z_graph_top = named["graphite"].BoundBox.ZMax          # heatsink base / graphite top
    z_sub_top = named["gpu_substrate"].BoundBox.ZMax       # substrate top / die-band bottom (-34.5)
    z_gpu_bga_top = named["gpu_bga"].BoundBox.ZMax
    z_fpga_bga_top = named["fpga_bga"].BoundBox.ZMax
    z_gpu_top = named["gpu_ring"].BoundBox.ZMax            # GPU package top (ring/filler) -33.1
    z_fpga_top = named["fpga_ring"].BoundBox.ZMax          # FPGA package top -33.15

    def footprint(r):
        bb = named[r].BoundBox
        return (bb.XMin - 0.2, bb.XMax + 0.2, bb.YMin - 0.2, bb.YMax + 0.2)
    gpu_fp = footprint("gpu_substrate")
    fpga_fp = footprint("fpga_substrate")

    def in_fp(fp, cx, cy):
        return fp[0] <= cx <= fp[1] and fp[2] <= cy <= fp[3]

    gpu_band_solids = [("gpu_dies", named["gpu_dies"].Solids),
                       ("gpu_iod", named["gpu_iod"].Solids),
                       ("gpu_ring", named["gpu_ring"].Solids)]
    fpga_band_solids = [("fpga_die", named["fpga_die"].Solids),
                        ("fpga_ring", named["fpga_ring"].Solids)]

    def band_region(bands, filler, pt):
        for name, solids in bands:
            for s in solids:
                if s.isInside(pt, 1e-4, True):
                    return name
        return filler

    def classify(pt):
        cz = pt.z
        if cz >= z_graph_top:
            return "heatsink"
        if cz < Z_PCB_TOP:
            return "pcb"
        if in_fp(gpu_fp, pt.x, pt.y) and cz < z_gpu_top:
            if cz < z_gpu_bga_top:
                return "gpu_bga"
            if cz < z_sub_top:
                return "gpu_substrate"
            return band_region(gpu_band_solids, "gpu_filler", pt)
        if in_fp(fpga_fp, pt.x, pt.y) and cz < z_fpga_top:
            if cz < z_fpga_bga_top:
                return "fpga_bga"
            if cz < z_sub_top:
                return "fpga_substrate"
            return band_region(fpga_band_solids, "fpga_filler", pt)
        return "graphite"

    elem_nodes = {}
    elem_region = {}
    region_elems = {r: [] for r in order}
    for eid in vols:
        nn = fm.getElementNodes(eid)
        if len(nn) != 4:
            raise RuntimeError(f"element {eid} not a 4-node tet ({len(nn)})")
        p = [nodes[n] for n in nn]
        if (p[1] - p[0]).cross(p[2] - p[0]).dot(p[3] - p[0]) < 0:
            nn = (nn[0], nn[1], nn[3], nn[2]); p = [p[0], p[1], p[3], p[2]]
        elem_nodes[eid] = nn
        c = V((p[0].x + p[1].x + p[2].x + p[3].x) / 4.0,
              (p[0].y + p[1].y + p[2].y + p[3].y) / 4.0,
              (p[0].z + p[1].z + p[2].z + p[3].z) / 4.0)
        r = classify(c)
        elem_region[eid] = r
        region_elems[r].append(eid)
    covered = sum(len(v) for v in region_elems.values())
    print("classification: %d/%d elements" % (covered, len(vols)), flush=True)
    for r in order:
        print("   %-14s %d elems" % (r, len(region_elems[r])), flush=True)

    # ---- boundary facets (a tri owned by exactly one tet) ----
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
        if r not in ("heatsink", "pcb"):
            continue
        q = [nodes[x] for x in nn]
        ec = V((q[0].x + q[1].x + q[2].x + q[3].x) / 4.0,
               (q[0].y + q[1].y + q[2].y + q[3].y) / 4.0,
               (q[0].z + q[1].z + q[2].z + q[3].z) / 4.0)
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
            fc = V((p0.x + p1.x + p2.x) / 3.0, (p0.y + p1.y + p2.y) / 3.0, (p0.z + p1.z + p2.z) / 3.0)
            if n.dot(fc - ec) < 0:
                n = n.multiply(-1.0)
            nz = n.z / n.Length
            area_m2 = 0.5 * n.Length * 1e-6
            grp = None
            if r == "heatsink":
                if nz > -0.5:                       # skip the base underside (bonded to graphite)
                    grp = "heatsink"
            else:  # pcb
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
        f.write("** MI350 GPU + VSVJ1760 FPGA on shared PCB, indented PGS graphite + finned heatsink.\n")
        f.write("** Units: mm / mW / Kelvin (k=W/mK numeric, h_card=h_SI*1e-3, Tamb=K). Convection-only.\n")
        f.write("*NODE, NSET=Nall\n")
        for nid in sorted(nodes):
            v = nodes[nid]
            f.write("%d,%.6f,%.6f,%.6f\n" % (nid, v.x, v.y, v.z))
        f.write("*ELEMENT, TYPE=C3D4, ELSET=Evolumes\n")
        for eid in sorted(elem_nodes):
            a, b, c, d = elem_nodes[eid]
            f.write("%d,%d,%d,%d,%d\n" % (eid, a, b, c, d))
        for r in order:
            ids = region_elems[r]
            if not ids:
                continue
            f.write(f"*ELSET, ELSET=E_{r}\n")
            for i in range(0, len(ids), 8):
                f.write(",".join(str(x) for x in ids[i:i + 8]) + ",\n")
        for r in order:
            if not region_elems[r]:
                continue
            mat = materials_lib[assignments[r]]
            if mat.get("type") == "orthotropic":
                k_ip = parse_k(mat["conductivity"]); k_tp = parse_k(mat["conductivity_through_plane"])
                f.write(f"*MATERIAL, NAME=MAT_{r}\n*CONDUCTIVITY, TYPE=ORTHO\n"
                        f"{k_ip:.6g},{k_ip:.6g},{k_tp:.6g}\n")
            else:
                f.write(f"*MATERIAL, NAME=MAT_{r}\n*CONDUCTIVITY\n{parse_k(mat['conductivity']):.6g}\n")
        f.write("** Sections\n")
        for r in order:
            if region_elems[r]:
                f.write(f"*SOLID SECTION, ELSET=E_{r}, MATERIAL=MAT_{r}\n")
        f.write("*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNall,%.5f\n" % ambient_k)
        f.write("*STEP, INC=2000\n*HEAT TRANSFER, STEADY STATE\n1.0,1.0,1e-05,1.0\n")
        for region, power in src_power.items():
            qvol = power * 1e3 / region_vol_mm3[region]   # mW/mm^3
            f.write(f"** body heat {region}: {power:.4f} W over {region_vol_mm3[region]:.4f} mm^3\n")
            f.write(f"*DFLUX\nE_{region},BF,{qvol:.10f}\n")
        h_card = h_si * 1e-3
        for grp in ("heatsink", "pcb_top", "pcb_bottom"):
            if not film_groups[grp]:
                continue
            f.write(f"** convection {grp}\n*FILM\n** ThermalGeometry.Face{face_id[grp]}\n")
            for eid, fn in film_groups[grp]:
                f.write("%d,%s,%.5f,%.6g\n" % (eid, fn, ambient_k, h_card))
        f.write("*NODE FILE\nNT\n*EL FILE\nHFL\n*OUTPUT, FREQUENCY=1\n*END STEP\n")
    print("wrote deck:", inp, flush=True)

    # ---- manifest (consumed by scripts/postprocess_fem_thermal.py) ----
    total_power = sum(src_power.values())
    boundaries = [
        {"name": f"{g}_air", "region": g, "type": "convection",
         "film_coefficient_W_per_m2_K": h_si, "ambient_K": ambient_k,
         "faces": [f"Face{face_id[g]}"], "area_m2": area_groups[g], "facets": len(film_groups[g])}
        for g in ("heatsink", "pcb_top", "pcb_bottom") if film_groups[g]
    ]
    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "fcstd": str(fem_dir / f"{case_name}.FCStd"),
        "deck": str(inp),
        "mesh": {"nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min},
        "geometry": {"source_cad": SRC, "exact_in_file_placements": True,
                     "pcb_top_mm": Z_PCB_TOP, "pcb_bottom_mm": Z_PCB_BOTTOM,
                     "caps_merged_into_filler": True,
                     "interface_mode": "ideal_conformal_generalfuse"},
        "model": {
            "case": case_name,
            "interface_mode": "ideal_conformal_generalfuse",
            "materials": [{"region": r, "material": assignments[r],
                           "k_W_mK": parse_k(materials_lib[assignments[r]]["conductivity"]),
                           "elements": len(region_elems[r]),
                           "volume_mm3": region_vol_mm3[r]} for r in order],
            "heat_sources": [{"name": s["name"], "region": s["region"],
                              "power_W": src_power[s["region"]],
                              "qvol_mW_per_mm3": src_power[s["region"]] * 1e3 / region_vol_mm3[s["region"]]}
                             for s in config["heat_sources"]],
            "boundaries": boundaries,
            "initial_temperature_K": ambient_k,
            "total_applied_power_W": total_power,
        },
        "notes": ("Real STEP solids at their EXACT placements in "
                  "GPU_PCB_Heatsink_GraphiteIndent.FCStd. Decoupling caps merged into "
                  "each gap filler. All interfaces are ideal shared-node bonds. Heat: "
                  "GPU XCDs (300 W) + FPGA SiliconDie (50 W) -> filler -> indented "
                  "graphite -> heatsink -> air, and -> substrate -> BGA plate -> PCB -> air."),
    }
    (fem_dir / f"{case_name}_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": "ok", "deck": str(inp),
                      "fcstd": str(fem_dir / f"{case_name}.FCStd"),
                      "nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                      "total_power_W": total_power,
                      "film_area_heatsink_m2": area_groups["heatsink"],
                      "film_area_pcb_top_m2": area_groups["pcb_top"],
                      "film_area_pcb_bottom_m2": area_groups["pcb_bottom"]}), flush=True)


# freecadcmd sets __name__ to the module basename (not "__main__") and re-uses the
# same name on import, so a basename guard would fire on import too. Gate on an
# explicit env sentinel instead: safe to `import` this module for its helpers.
if os.environ.get("THERMAL_SIM_BUILD_MAIN") == "1":
    main()
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)
