"""Build + solve a steady-state thermal case for the RAW graphite-thickness study
(FPGA geometry kept but NOT heated), delivering an FCStd with materials assigned in
the FreeCAD FEM workbench + a CalculiX solve, per
FreeCAD_Static_Thermal_Simulation_Guide_4179.pdf.

Pipeline (proven, fast):
  1. Real STEP solids at their exact placements (GPU_PCB_Heatsink_GraphiteIndent.FCStd).
  2. Replace the indented graphite with a FLAT sheet flush with the GPU top (NO indent),
     thickness = THERMAL_SIM_GRAPHITE_MM mm (0 / unset => NO graphite; heatsink on GPU).
  3. generalFuse -> ideal conformal (shared-node) contact.
  4. Gmsh mesh (linear C3D4).  Elements classified to regions by Z-band + package
     XY-footprint (O(1)/element; point-in-solid only inside the thin die/ring band).
  5. Hand-built *HEAT TRANSFER, STEADY STATE deck (mm / mW / Kelvin):
       * body heat (DFLUX): GPU 300 W in the 8 XCD dies. FPGA: NO heat.
       * graphite PGS conductivity is orthotropic 1000 (in-plane) / 5 (through-plane)
         W/mK written as *CONDUCTIVITY, TYPE=ORTHO.
       * convection (FILM): h=50 W/m^2K to 25 degC on the heatsink outer faces +
         both PCB faces.
  6. Solve with CalculiX; import temperatures; extract two sensors (heatsink TOP
     plane, PCB BOTTOM plane), the hotspot, and an energy-balance gate.
  7. Deliverables under THERMAL_SIM_OUTPUT_DIR: <case>.FCStd (labelled solids +
     per-part k props + FEM-workbench MaterialSolids), <case>_result.FCStd (mesh +
     temperature result + post pipeline), case/thermal.inp, case/thermal.frd,
     post/<case>_temperature.vtu, mesh/, geometry/, manifest, build.log.

The FCStd MaterialSolids + per-part thermal props are added by add_fem_materials.enhance()
so the workbench shows the assigned materials with their conductivities.

Env:
  THERMAL_SIM_WB_MAIN=1  THERMAL_SIM_CONFIG=configs/graphite_test_no_fpga.yaml
  THERMAL_SIM_OUTPUT_DIR=<dir>  THERMAL_SIM_CASE_NAME=<name>
  THERMAL_SIM_GRAPHITE_MM=<mm|0>   [THERMAL_SIM_MESH="8,2.0"]
Run with FreeCADCmd.
"""
import os
import sys
import json
import subprocess
import datetime
from pathlib import Path

import FreeCAD as App
import Part
from FreeCAD import Vector as V
import yaml
import ObjectsFem

_HERE = str(Path(__file__).resolve().parent) if "__file__" in globals() else "scripts"
sys.path.insert(0, _HERE)
from build_gpu_fpga_graphite import (build_named_shapes, SRC, parse_k,
                                     parse_temp_k, parse_power_w, parse_len, PRIORITY)

CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"
GPU_REGIONS = ["gpu_bga", "gpu_substrate", "gpu_ring", "gpu_iod", "gpu_dies", "gpu_filler"]


def flat_graphite_box(named, thickness_mm, z_gpu_top):
    """Replace the indented graphite with a FLAT rectangular sheet whose bottom is
    flush with the GPU top (z_gpu_top) and whose thickness is thickness_mm. Same XY
    footprint as the original sheet. Returns (z_bottom, z_top)."""
    bb = named["graphite"].BoundBox
    box = Part.makeBox(bb.XLength, bb.YLength, thickness_mm, V(bb.XMin, bb.YMin, z_gpu_top))
    named["graphite"] = box
    return z_gpu_top, z_gpu_top + thickness_mm


def move_heatsink_base_to(named, target_base_z):
    hs = named["heatsink"]
    dz = target_base_z - hs.BoundBox.ZMin
    if abs(dz) > 1e-9:
        h = hs.copy()
        h.translate(V(0.0, 0.0, dz))
        named["heatsink"] = h
    return dz


def classify_solid(pt, named, order):
    """Region owning point pt: first original solid (PRIORITY order) that contains it.
    Used only as a fallback / for the hotspot label."""
    for r in order:
        for s in named[r].Solids:
            if s.isInside(pt, 1e-4, True):
                return r
    best, bd = order[-1], 1e30
    for r in order:
        d = (named[r].BoundBox.Center - pt).Length
        if d < bd:
            bd, best = d, r
    return best


def main():
    config_path = Path(os.environ["THERMAL_SIM_CONFIG"])
    run_root = Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
    case_dir = run_root / "case"
    mesh_dir = run_root / "mesh"
    fem_dir = run_root / "fem"
    post_dir = run_root / "post"
    geom_dir = run_root / "geometry"
    for d in (case_dir, mesh_dir, fem_dir, post_dir, geom_dir):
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
    mesh_max = parse_len(gsz)
    mesh_min = parse_len(gmin)
    src_power = {s["region"]: parse_power_w(s["value"]) for s in config["heat_sources"]}
    thickness = float(os.environ.get("THERMAL_SIM_GRAPHITE_MM", "0") or "0")

    log = []

    def P(*a):
        msg = " ".join(str(x) for x in a)
        log.append(msg)
        print(msg, flush=True)

    P("=== %s : graphite=%.3f mm  GPU=%.1f W  FPGA=ignored ===" %
      (case_name, thickness, src_power.get("gpu_dies", 0.0)))

    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)
    z_gpu_top = max(named[r].BoundBox.ZMax for r in GPU_REGIONS)
    P("z_gpu_top = %.4f (flush plane), heatsink base currently %.4f" %
      (z_gpu_top, named["heatsink"].BoundBox.ZMin))

    if thickness > 1e-9:
        z_b, z_t = flat_graphite_box(named, thickness, z_gpu_top)
        dz = move_heatsink_base_to(named, z_t)
        P("FLAT graphite Z[%.4f, %.4f] (%.3f mm), heatsink dz=%+.4f" % (z_b, z_t, thickness, dz))
    else:
        del named["graphite"]
        dz = move_heatsink_base_to(named, z_gpu_top)
        P("NO graphite: heatsink seated on GPU top, dz=%+.4f" % dz)

    order = [r for r in PRIORITY if r in named]

    # ---- assemble ideal conformal contact ----
    parts = [named[r] for r in order]
    fused, _ = parts[0].generalFuse(parts[1:])
    P("generalFuse: %d solids, %d faces (from %d operands)" %
      (len(fused.Solids), len(fused.Faces), len(parts)))

    doc = App.newDocument(case_name)
    geo = doc.addObject("Part::Feature", "ThermalGeometry")
    geo.Shape = fused
    doc.recompute()
    Part.export([geo], str(geom_dir / "assembled.step"))

    # ---- viewable per-case geometry doc: one labelled Part::Feature per region,
    #      then per-part k props + FEM-workbench MaterialSolids (the deliverable) ----
    geomdoc = App.newDocument(case_name + "_geom")
    for r in order:
        fo = geomdoc.addObject("Part::Feature", r)
        fo.Label = r
        fo.Shape = named[r]
    geomdoc.recompute()
    geom_fcstd = run_root / (case_name + ".FCStd")
    geomdoc.saveAs(str(geom_fcstd))
    App.closeDocument(geomdoc.Name)
    from add_fem_materials import enhance as _add_fem_materials
    _add_fem_materials(str(geom_fcstd), str(config_path))
    P("FCStd deliverable (labelled solids + FEM MaterialSolids) ->", geom_fcstd.name)

    # ---- FEM analysis + mesh (linear C3D4 tets) ----
    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")
    femmesh = ObjectsFem.makeMeshGmsh(doc, case_name + "_mesh")
    femmesh.Shape = geo
    femmesh.ElementOrder = "1st"
    femmesh.CharacteristicLengthMax = mesh_max
    femmesh.CharacteristicLengthMin = mesh_min
    analysis.addObject(femmesh)
    from femmesh.gmshtools import GmshTools
    GmshTools(femmesh).create_mesh()
    fm = femmesh.FemMesh
    if fm.NodeCount == 0 or fm.VolumeCount == 0:
        raise RuntimeError("empty mesh")
    P("MESH nodes=%d elements=%d" % (fm.NodeCount, fm.VolumeCount))
    fm.write(str(mesh_dir / (case_name + "_mesh.inp")))

    # ---- fast Z-band + XY-footprint element classification (O(1)/element) ----
    Z_PCB_TOP = named["pcb"].BoundBox.ZMax
    Z_PCB_BOTTOM = named["pcb"].BoundBox.ZMin
    region_vol_mm3 = {r: named[r].Volume for r in order}
    nodes = fm.Nodes
    vols = fm.Volumes

    graphite_present = "graphite" in order
    z_graph_top = named["heatsink"].BoundBox.ZMin          # heatsink base (= graphite top or gpu top)
    z_sub_top = named["gpu_substrate"].BoundBox.ZMax
    z_gpu_bga_top = named["gpu_bga"].BoundBox.ZMax
    z_fpga_bga_top = named["fpga_bga"].BoundBox.ZMax
    z_gpu_top_pkg = named["gpu_ring"].BoundBox.ZMax
    z_fpga_top_pkg = named["fpga_ring"].BoundBox.ZMax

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
        for nm, solids in bands:
            for s in solids:
                if s.isInside(pt, 1e-4, True):
                    return nm
        return filler

    def classify(pt):
        cz = pt.z
        if cz >= z_graph_top - 1e-9:
            return "heatsink"
        if cz < Z_PCB_TOP:
            return "pcb"
        if in_fp(gpu_fp, pt.x, pt.y) and cz < z_gpu_top_pkg:
            if cz < z_gpu_bga_top:
                return "gpu_bga"
            if cz < z_sub_top:
                return "gpu_substrate"
            return band_region(gpu_band_solids, "gpu_filler", pt)
        if in_fp(fpga_fp, pt.x, pt.y) and cz < z_fpga_top_pkg:
            if cz < z_fpga_bga_top:
                return "fpga_bga"
            if cz < z_sub_top:
                return "fpga_substrate"
            return band_region(fpga_band_solids, "fpga_filler", pt)
        return "graphite" if graphite_present else "__fallback__"

    elem_nodes = {}
    elem_region = {}
    region_elems = {r: [] for r in order}
    for eid in vols:
        nn = fm.getElementNodes(eid)
        if len(nn) != 4:
            raise RuntimeError("element %d not a 4-node tet (%d)" % (eid, len(nn)))
        p = [nodes[n] for n in nn]
        if (p[1] - p[0]).cross(p[2] - p[0]).dot(p[3] - p[0]) < 0:
            nn = (nn[0], nn[1], nn[3], nn[2]); p = [p[0], p[1], p[3], p[2]]
        elem_nodes[eid] = nn
        c = V((p[0].x + p[1].x + p[2].x + p[3].x) / 4.0,
              (p[0].y + p[1].y + p[2].y + p[3].y) / 4.0,
              (p[0].z + p[1].z + p[2].z + p[3].z) / 4.0)
        r = classify(c)
        if r not in region_elems:
            r = classify_solid(c, named, order)
        elem_region[eid] = r
        region_elems[r].append(eid)
    covered = sum(len(v) for v in region_elems.values())
    P("classification: %d/%d elements" % (covered, len(vols)))
    for r in order:
        P("   %-14s %d elems" % (r, len(region_elems[r])))
    empty = [r for r in order if not region_elems[r]]
    if empty:
        raise RuntimeError("regions with no elements: %s" % empty)

    # ---- boundary facets (a tri owned by exactly one tet), grouped for convection ----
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
                if nz > -0.5:                       # skip base underside (bonded to graphite/GPU)
                    grp = "heatsink"
            else:                                    # pcb
                if nz < -0.9 and fc.z < Z_PCB_TOP - 0.5:
                    grp = "pcb_bottom"
                elif nz > 0.9 and abs(fc.z - Z_PCB_TOP) < 0.05:
                    grp = "pcb_top"
            if grp is not None:
                cx_face = {0: "F3", 1: "F4", 2: "F2", 3: "F1"}[miss]
                film_groups[grp].append((eid, cx_face, tri, area_m2))
                area_groups[grp] += area_m2
    for grp in film_groups:
        P("film %-11s facets=%d area=%.5f m^2" % (grp, len(film_groups[grp]), area_groups[grp]))

    # ---- write the CalculiX deck (mm / mW / Kelvin) ----
    inp = case_dir / "thermal.inp"
    with inp.open("w") as f:
        f.write("** %s : flat graphite=%.3f mm, GPU=%.1f W, FPGA ignored (no heat).\n"
                % (case_name, thickness, src_power.get("gpu_dies", 0.0)))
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
            f.write("*ELSET, ELSET=E_%s\n" % r)
            for i in range(0, len(ids), 8):
                f.write(",".join(str(x) for x in ids[i:i + 8]) + ",\n")
        for r in order:
            if not region_elems[r]:
                continue
            mat = materials_lib[assignments[r]]
            if mat.get("type") == "orthotropic":
                k_ip = parse_k(mat["conductivity"]); k_tp = parse_k(mat["conductivity_through_plane"])
                f.write("*MATERIAL, NAME=MAT_%s\n*CONDUCTIVITY, TYPE=ORTHO\n%.6g,%.6g,%.6g\n"
                        % (r, k_ip, k_ip, k_tp))
            else:
                f.write("*MATERIAL, NAME=MAT_%s\n*CONDUCTIVITY\n%.6g\n"
                        % (r, parse_k(mat["conductivity"])))
        f.write("** Sections\n")
        for r in order:
            if region_elems[r]:
                f.write("*SOLID SECTION, ELSET=E_%s, MATERIAL=MAT_%s\n" % (r, r))
        f.write("*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNall,%.5f\n" % ambient_k)
        f.write("*STEP, INC=2000\n*HEAT TRANSFER, STEADY STATE\n1.0,1.0,1e-05,1.0\n")
        for region, power in src_power.items():
            if region not in region_elems or not region_elems[region]:
                continue
            qvol = power * 1e3 / region_vol_mm3[region]     # mW/mm^3
            f.write("** body heat %s: %.4f W over %.4f mm^3\n" % (region, power, region_vol_mm3[region]))
            f.write("*DFLUX\nE_%s,BF,%.10f\n" % (region, qvol))
        h_card = h_si * 1e-3
        for grp in ("heatsink", "pcb_top", "pcb_bottom"):
            if not film_groups[grp]:
                continue
            f.write("** convection %s\n*FILM\n" % grp)
            for eid, fn, tri, a_m2 in film_groups[grp]:
                f.write("%d,%s,%.5f,%.6g\n" % (eid, fn, ambient_k, h_card))
        f.write("*NODE FILE\nNT\n*EL FILE\nHFL\n*OUTPUT, FREQUENCY=1\n*END STEP\n")
    P("wrote deck:", inp)

    # ---- solve with CalculiX directly on the hand-deck ----
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = str(max(1, (os.cpu_count() or 4)))
    base = inp.stem
    proc = subprocess.run([CCX, "-i", base], cwd=str(case_dir), env=env,
                          capture_output=True, text=True)
    (case_dir / "ccx_stdout.txt").write_text(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    frd = case_dir / (base + ".frd")
    if proc.returncode != 0 or not frd.exists() or frd.stat().st_size == 0:
        P("CCX stdout tail:\n" + "\n".join(proc.stdout.splitlines()[-20:]))
        raise RuntimeError("ccx failed rc=%s frd=%s" % (proc.returncode, frd.exists()))
    P("ccx OK -> %s" % frd.name)

    # ---- load temperatures (Kelvin) straight from the .frd (headless-robust; the
    #      FreeCAD importFrd pipeline machinery is GUI-fragile) ----
    from frd_to_vtu import parse_frd, write_vtu
    frd_nodes, frd_elems, frd_temps = parse_frd(str(frd))
    if not frd_temps:
        raise RuntimeError("no nodal temperatures parsed from frd")
    tmin_c = min(frd_temps.values()) - 273.15
    tmax_c = max(frd_temps.values()) - 273.15
    P("RESULT Tmin=%.4f C  Tmax=%.4f C" % (tmin_c, tmax_c))

    # ---- two sensors: heatsink TOP plane (global z-max) + PCB BOTTOM plane
    #      (global z-min). These two solids are always the extreme-Z bodies. ----
    zs = [v[2] for v in frd_nodes.values()]
    hs_top_z = max(zs)
    pcb_bot_z = min(zs)

    def plane_stats(z_target, tol=0.20):
        vals = [frd_temps[nid] - 273.15 for nid, v in frd_nodes.items()
                if abs(v[2] - z_target) < tol and nid in frd_temps]
        if not vals:
            return None
        return {"z_mm": z_target, "n": len(vals),
                "mean_C": sum(vals) / len(vals), "max_C": max(vals), "min_C": min(vals)}
    sensors = {"heatsink_top": plane_stats(hs_top_z),
               "pcb_bottom": plane_stats(pcb_bot_z)}
    for name, st in sensors.items():
        P("SENSOR %-13s z=%.3f n=%d mean=%.4f C max=%.4f C" %
          (name, st["z_mm"], st["n"], st["mean_C"], st["max_C"]))

    # ---- hotspot ----
    hot_nid = max(frd_temps, key=frd_temps.get)
    hx, hy, hz = frd_nodes[hot_nid]
    hot_region = classify_solid(V(hx, hy, hz), named, order)
    P("HOTSPOT %.4f C in region %s at (%.2f,%.2f,%.2f)" %
      (tmax_c, hot_region, hx, hy, hz))

    # ---- point probes (measured from the frd, embedded in the FCStd) ----
    #   heatsink_top_center  : centre of heatsink top face (global z-max)
    #   pcb_bottom_center    : centre of PCB bottom face  (global z-min)
    #   <spreader>_bottom_*  : midpoints of the two farthest-apart edges of the
    #     graphite bottom face (or heatsink bottom face when no graphite), so the
    #     lateral temperature spread across the spreader can be read directly.
    def nearest_T(px, py, zref, tol=0.6):
        best, bd = None, 1e30
        for nid, (x, y, z) in frd_nodes.items():
            if abs(z - zref) > tol:
                continue
            d = (x - px) ** 2 + (y - py) ** 2
            if d < bd:
                bd, best = d, nid
        if best is None:
            for nid, (x, y, z) in frd_nodes.items():
                d = (x - px) ** 2 + (y - py) ** 2 + (z - zref) ** 2
                if d < bd:
                    bd, best = d, nid
        bx, by, bz = frd_nodes[best]
        return {"target_mm": [px, py, zref], "node_mm": [bx, by, bz],
                "dist_mm": bd ** 0.5, "T_C": frd_temps[best] - 273.15}

    hs_bb = named["heatsink"].BoundBox
    pcb_bb = named["pcb"].BoundBox
    spread_name = "graphite" if graphite_present else "heatsink"
    sp_bb = named[spread_name].BoundBox
    z_bottom = sp_bb.ZMin
    xc = 0.5 * (sp_bb.XMin + sp_bb.XMax)
    yc = 0.5 * (sp_bb.YMin + sp_bb.YMax)
    if sp_bb.XLength >= sp_bb.YLength:
        axis, eA, eB = "x", (sp_bb.XMin, yc), (sp_bb.XMax, yc)
    else:
        axis, eA, eB = "y", (xc, sp_bb.YMin), (xc, sp_bb.YMax)
    CENTER_Y_OFFSET = -14.0                      # global -Y shift for the two center probes
    probe_defs = [
        ("heatsink_top_center", 0.5 * (hs_bb.XMin + hs_bb.XMax),
         0.5 * (hs_bb.YMin + hs_bb.YMax) + CENTER_Y_OFFSET, hs_top_z),
        ("pcb_bottom_center", 0.5 * (pcb_bb.XMin + pcb_bb.XMax),
         0.5 * (pcb_bb.YMin + pcb_bb.YMax) + CENTER_Y_OFFSET, pcb_bot_z),
        ("%s_bottom_%smin" % (spread_name, axis), eA[0], eA[1], z_bottom),
        ("%s_bottom_%smax" % (spread_name, axis), eB[0], eB[1], z_bottom),
    ]
    probes = {}
    for nm, px, py, pz in probe_defs:
        pr = nearest_T(px, py, pz)
        probes[nm] = pr
        P("PROBE %-24s target(%.2f,%.2f,%.2f) node(%.2f,%.2f,%.2f) d=%.2fmm T=%.4f C" %
          (nm, px, py, pz, pr["node_mm"][0], pr["node_mm"][1], pr["node_mm"][2],
           pr["dist_mm"], pr["T_C"]))

    try:
        pdoc = App.openDocument(str(geom_fcstd))
        for nm, px, py, pz in probe_defs:
            pr = probes[nm]
            mk = pdoc.addObject("Part::Feature", "PROBE_" + nm)
            mk.Label = "PROBE %s %.2fC" % (nm, pr["T_C"])
            mk.Shape = Part.makeSphere(3.0, V(px, py, pz))
            mk.addProperty("App::PropertyFloat", "Temperature_C", "Probe").Temperature_C = pr["T_C"]
            mk.addProperty("App::PropertyVector", "ProbeTarget_mm", "Probe").ProbeTarget_mm = V(px, py, pz)
            mk.addProperty("App::PropertyVector", "NearestNode_mm", "Probe").NearestNode_mm = V(*pr["node_mm"])
            mk.addProperty("App::PropertyString", "ProbeName", "Probe").ProbeName = nm
        pdoc.recompute()
        pdoc.save()
        App.closeDocument(pdoc.Name)
        P("PROBES embedded in FCStd: %d markers" % len(probe_defs))
    except Exception as e:
        P("probe embed failed:", repr(e))

    # ---- validation gate (energy balance from the mesh film facets) ----
    total_power = sum(src_power.values())
    q_out = 0.0
    for grp in film_groups:
        for eid, fn, tri, a_m2 in film_groups[grp]:
            tf = sum(frd_temps[t] for t in tri) / 3.0     # Kelvin
            q_out += h_si * a_m2 * (tf - ambient_k)
    rel_err = (q_out - total_power) / total_power if total_power else None
    all_finite = all(t == t and abs(t) < 1e6 for t in frd_temps.values())
    gate = {
        "total_applied_power_W": total_power,
        "convective_heat_out_W": q_out,
        "energy_balance_rel_err": rel_err,
        "finite_temperatures": bool(all_finite),
        "material_coverage": covered == len(vols),
        "convection_paths": sum(len(film_groups[g]) for g in film_groups) > 0,
        "n_result_nodes": len(frd_temps),
    }
    P("GATE:", json.dumps(gate))

    # ---- VTU export (ParaView), written directly from the frd ----
    vtu_path = post_dir / (case_name + "_temperature.vtu")
    vtu_ok = False
    try:
        npts, ncells = write_vtu(str(vtu_path), frd_nodes, frd_elems, frd_temps)
        vtu_ok = vtu_path.exists()
        P("VTU points=%d cells=%d -> %s" % (npts, ncells, vtu_path.name))
    except Exception as e:
        P("VTU export failed:", repr(e))
    P("EXPORTS geom_fcstd=%s vtu=%s(%s)" % (geom_fcstd.name, vtu_path.name, vtu_ok))

    # ---- manifest ----
    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "method": "flat_graphite_generalfuse_handdeck_calculix_steady_heat_transfer",
        "graphite_mm": thickness,
        "graphite_flush_with_gpu_top_z": z_gpu_top,
        "fpga_heat": "ignored",
        "gpu_power_W": src_power.get("gpu_dies", 0.0),
        "mesh": {"nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min, "element": "C3D4"},
        "materials": [{"region": r, "material": assignments.get(r),
                       "type": (materials_lib.get(assignments.get(r), {}) or {}).get("type", "isotropic"),
                       "k_in_plane_W_mK": (parse_k(materials_lib[assignments[r]]["conductivity"])
                                           if r in assignments and assignments[r] in materials_lib else None),
                       "k_through_plane_W_mK": (parse_k(materials_lib[assignments[r]]["conductivity_through_plane"])
                                                if r in assignments and assignments[r] in materials_lib
                                                and (materials_lib[assignments[r]].get("type") == "orthotropic")
                                                else (parse_k(materials_lib[assignments[r]]["conductivity"])
                                                      if r in assignments and assignments[r] in materials_lib else None)),
                       "elements": len(region_elems.get(r, [])), "volume_mm3": region_vol_mm3.get(r)}
                      for r in order],
        "convection": {"h_W_m2K": h_si, "ambient_K": ambient_k,
                       "areas_m2": area_groups, "facets": {g: len(film_groups[g]) for g in film_groups}},
        "sensors": sensors,
        "probes": probes,
        "hotspot": {"T_C": tmax_c, "region": hot_region,
                    "xyz_mm": [hx, hy, hz]},
        "temperature_C": {"min": tmin_c, "max": tmax_c},
        "gate": gate,
        "files": {"fcstd": str(geom_fcstd),
                  "inp": str(inp), "frd": str(frd),
                  "vtu": str(vtu_path) if vtu_ok else None},
    }
    (fem_dir / (case_name + "_manifest.json")).write_text(json.dumps(manifest, indent=2) + "\n")
    (run_root / "build.log").write_text("\n".join(log) + "\n")
    print(json.dumps({"status": "ok", "case": case_name, "graphite_mm": thickness,
                      "nodes": int(fm.NodeCount), "elements": int(fm.VolumeCount),
                      "Tmax_C": tmax_c,
                      "heatsink_top_mean_C": sensors["heatsink_top"]["mean_C"],
                      "heatsink_top_max_C": sensors["heatsink_top"]["max_C"],
                      "pcb_bottom_mean_C": sensors["pcb_bottom"]["mean_C"],
                      "pcb_bottom_max_C": sensors["pcb_bottom"]["max_C"],
                      "energy_balance_rel_err": rel_err}), flush=True)


if os.environ.get("THERMAL_SIM_WB_MAIN") == "1":
    import traceback
    try:
        main()
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)
