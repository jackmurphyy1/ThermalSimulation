"""GPU_to_Block steady-state conduction, run THROUGH the FreeCAD FEM workbench.

The heatsink is replaced by a SOLID aluminium block (same bbox as the real heatsink,
no fins) seated flat on the GPU/TIM top, PLUS one 1 mm-dia aluminium pole hanging from
the block down to the PCB top (a redundant block->PCB column). Boundary condition: NO
convection; the block TOP face is a fixed 25 degC thermal ground (the only sink). GPU
300 W split across the 8 dies. Ideal (shared-face) contact at every interface.

Pipeline (mirrors build_fem_workbench_thermal.py):
  1. build_named_shapes(); drop FPGA/graphite/ring; build block + pole.
  2. one Part::Feature per region -> Boolean Fragments (CompSolid) = one conformal mesh.
  3. Analysis + CalculiX CcxTools (thermomech / pure heat transfer / steady state).
  4. one MaterialSolid per material (k assigned, references = sub-solids).
  5. GPU body heat (Total Power, volume-weighted) on the 8 die sub-solids.
  6. fixed-temperature ground (ConstraintTemperature) on the block TOP face.
  7. Gmsh 1st-order mesh; interface probe markers at every layer boundary.
  8. PREPARE mode (default): save the inspectable FCStd, DO NOT solve.
     SOLVE mode: write the deck via CcxTools, ccx solve, post (frd -> temps + VTU +
     reaction-flux energy-balance gate + manifest).

Run headless:
  THERMAL_SIM_CONFIG=configs/gpu_to_block.yaml THERMAL_SIM_OUTPUT_DIR=<run_root> \
  THERMAL_SIM_CASE_NAME=<name> [THERMAL_SIM_GPU_W=300] [THERMAL_SIM_PREPARE_ONLY=1] \
  FreeCADCmd scripts/build_gpu_to_block.py
"""
import json
import math
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import FreeCAD as App
from FreeCAD import Vector as V
import Part
import ObjectsFem
import BOPTools.SplitFeatures as SplitFeatures
import yaml

from build_gpu_fpga_graphite import (build_named_shapes, SRC, parse_k,
                                     parse_temp_k, parse_power_w, parse_len)

GPU_REGIONS = ["gpu_bga", "gpu_substrate", "gpu_iod", "gpu_dies", "gpu_filler"]

DUMMY_MECH = {"YoungsModulus": "1000 MPa", "PoissonRatio": "0.30",
              "ThermalExpansionCoefficient": "1e-6 m/m/K",
              "Density": "2000 kg/m^3", "SpecificHeat": "700 J/kg/K"}

LOG = []


def P(*a):
    m = " ".join(str(x) for x in a)
    LOG.append(m)
    print(m, flush=True)


def map_subsolids_to_regions(assembly_solids, named, order):
    """{region: [1-based sub-solid indices]} by matching each assembly sub-solid to the
    original region solid with the same (volume, centroid). BooleanFragments preserves
    solid geometry, so this is exact."""
    originals = []
    for r in order:
        for s in named[r].Solids:
            c = s.CenterOfMass
            originals.append((r, (c.x, c.y, c.z), s.Volume))
    region_solids = {r: [] for r in order}
    for idx, s in enumerate(assembly_solids, 1):
        c = s.CenterOfMass
        vol = s.Volume
        best_r, best_d = None, 1e30
        for r, (ox, oy, oz), ov in originals:
            if ov <= 0 or abs(vol - ov) / ov > 0.02:
                continue
            d = (c.x - ox) ** 2 + (c.y - oy) ** 2 + (c.z - oz) ** 2
            if d < best_d:
                best_d, best_r = d, r
        if best_r is None:
            for r, (ox, oy, oz), ov in originals:
                d = (c.x - ox) ** 2 + (c.y - oy) ** 2 + (c.z - oz) ** 2
                if d < best_d:
                    best_d, best_r = d, r
        region_solids[best_r].append(idx)
    return region_solids


def external_face_indices(assembly):
    """1-based face indices of the CompSolid that belong to exactly one sub-solid
    (externally exposed). Internal contact faces are shared by two sub-solids."""
    shape = assembly.Shape
    solids = shape.Solids
    owner_count = defaultdict(int)
    for s in solids:
        for f in s.Faces:
            owner_count[f.hashCode()] += 1
    ext, internal = [], 0
    for fi, f in enumerate(shape.Faces, 1):
        if owner_count.get(f.hashCode(), 1) >= 2:
            internal += 1
        else:
            ext.append(fi)
    return ext, internal


def interface_faces_between(assembly, region_solids, top_region, z_plane, tol=0.05,
                            exclude=("pole",)):
    """1-based indices (and total area, mm^2) of the INTERNAL CompSolid faces lying on
    the z=z_plane interface that are shared between `top_region` (e.g. the block) and any
    region NOT in `exclude`. Used to place a virtual graphite SHELL on the block/TIM
    interface while skipping the aluminium-pole footprint (the graphite is bored around
    the pole, exactly as in the meshed-volume model)."""
    shape = assembly.Shape
    solid_region = {}
    for reg, idxs in region_solids.items():
        for si in idxs:
            solid_region[si] = reg
    face_owners = defaultdict(set)
    for si, s in enumerate(shape.Solids, 1):
        reg = solid_region.get(si)
        for f in s.Faces:
            face_owners[f.hashCode()].add(reg)
    idxs, area = [], 0.0
    excl = set(exclude)
    for fi, f in enumerate(shape.Faces, 1):
        owners = face_owners.get(f.hashCode(), set())
        if top_region not in owners:
            continue
        others = owners - {top_region}
        if not others or (others & excl):
            continue
        if abs(f.CenterOfMass.z - z_plane) > tol:
            continue
        idxs.append(fi)
        area += f.Area
    return idxs, area


# CalculiX C3D4 (linear tet) face -> local node map; kept for reference. The shell tris
# are extracted geometrically (the 3 tet nodes lying ON the interface plane), which is
# independent of the face-number convention and guarantees the shell reuses the SAME
# nodes as the surrounding solids (fully conformal / node-continuous).
def shell_tris_on_faces(femmesh, shape, face_idxs, z_plane, tol=0.02):
    """Sorted list of (n1,n2,n3) node triples for every conformal interface triangle on
    the given geometry faces. Each triple is the 3 nodes of a boundary tet that sit on
    the z=z_plane interface; deduplicated so the two touching solids contribute one shell
    element per physical facet."""
    tris = set()
    for fi in face_idxs:
        fobj = shape.Faces[fi - 1]
        for vid, _fnum in femmesh.getccxVolumesByFace(fobj):
            nds = femmesh.getElementNodes(vid)
            on = [n for n in nds if abs(femmesh.getNodeById(n).z - z_plane) < tol]
            if len(on) == 3:
                tris.add(tuple(sorted(on)))
    return sorted(tris)


def build_block(named, block_z_bottom, height_mm=None):
    """Solid aluminium block: same X/Y bbox as the real heatsink (no fins), seated
    so its underside is at block_z_bottom. Height defaults to the heatsink bbox
    ZLength but may be reduced (e.g. when a graphite sheet takes the bottom slice so
    the block TOP / ground plane stays put). Returns a dims dict."""
    hb = named["heatsink"].BoundBox
    h = hb.ZLength if height_mm is None else float(height_mm)
    block = Part.makeBox(hb.XLength, hb.YLength, h,
                         V(hb.XMin, hb.YMin, block_z_bottom))
    named["block"] = block
    del named["heatsink"]
    bb = block.BoundBox
    return {"footprint_mm": [round(hb.XLength, 3), round(hb.YLength, 3)],
            "height_mm": round(h, 3),
            "bbox_x_mm": [round(bb.XMin, 3), round(bb.XMax, 3)],
            "bbox_y_mm": [round(bb.YMin, 3), round(bb.YMax, 3)],
            "bbox_z_mm": [round(bb.ZMin, 3), round(bb.ZMax, 3)],
            "top_z_mm": round(bb.ZMax, 3)}


def build_graphite(named, foot_bbox, z_bottom, thickness_mm, cutters=None):
    """Flat pyrolytic-graphite sheet with the block footprint (matched X & Y), sitting
    on the GPU/TIM top. Bottom at z_bottom, thickness thickness_mm. If `cutters` is
    given (e.g. the pole shape), its footprint is bored clean through the sheet so the
    pole passes THROUGH the graphite as solid aluminium and contacts the block above
    directly (the pole is part of the heat sink, not dead-ended on the graphite bottom).
    Returns dims."""
    box = Part.makeBox(foot_bbox.XLength, foot_bbox.YLength, float(thickness_mm),
                       V(foot_bbox.XMin, foot_bbox.YMin, z_bottom))
    if cutters is not None:
        box = box.cut(cutters)
        if not box.Solids:
            raise RuntimeError("graphite sheet vanished after boring pole clearance holes")
    named["graphite"] = box
    gb = box.BoundBox
    return {"footprint_mm": [round(foot_bbox.XLength, 3), round(foot_bbox.YLength, 3)],
            "thickness_mm": round(float(thickness_mm), 3),
            "bbox_x_mm": [round(gb.XMin, 3), round(gb.XMax, 3)],
            "bbox_y_mm": [round(gb.YMin, 3), round(gb.YMax, 3)],
            "bbox_z_mm": [round(gb.ZMin, 3), round(gb.ZMax, 3)]}


def build_pole(named, diameter_mm, xy_list, z_bottom, z_top):
    """One or more vertical aluminium poles (cylinders) from z_bottom (PCB top) to
    z_top (block underside), each at an (x, y) in xy_list. Every pole must clear the
    GPU package and stay inside the block footprint. All poles are grouped into a
    single 'pole' region (a compound of cylinders). Returns a dims dict."""
    r = 0.5 * diameter_mm
    height = z_top - z_bottom
    if height <= 0:
        raise RuntimeError("pole height <= 0 (z_bottom=%.3f z_top=%.3f)" % (z_bottom, z_top))
    bb = named["block"].BoundBox
    cyls, per_pole = [], []
    for x, y in xy_list:
        pole = Part.makeCylinder(r, height, V(x, y, z_bottom), V(0, 0, 1))
        # must clear every GPU package solid (no protruding through the GPU)
        for reg in GPU_REGIONS:
            if reg not in named:
                continue
            if pole.common(named[reg]).Volume > 1e-9:
                raise RuntimeError("pole @ (%.2f,%.2f) intersects GPU region %s (move it clear)"
                                   % (x, y, reg))
        # must sit inside the block footprint
        if not (bb.XMin < x - r and x + r < bb.XMax and bb.YMin < y - r and y + r < bb.YMax):
            raise RuntimeError("pole @ (%.2f,%.2f) not inside block footprint" % (x, y))
        cyls.append(pole)
        per_pole.append({"location_xy_mm": [round(x, 3), round(y, 3)]})
    shape = cyls[0] if len(cyls) == 1 else Part.makeCompound(cyls)
    named["pole"] = shape
    pb = shape.BoundBox
    a_each = math.pi * r * r
    return {"diameter_mm": diameter_mm, "count": len(cyls),
            "locations_xy_mm": [p["location_xy_mm"] for p in per_pole],
            "z_bottom_mm": round(z_bottom, 3), "z_top_mm": round(z_top, 3),
            "length_mm": round(height, 3),
            "cross_section_mm2_each": round(a_each, 4),
            "cross_section_mm2_total": round(len(cyls) * a_each, 4),
            "bbox_z_mm": [round(pb.ZMin, 3), round(pb.ZMax, 3)]}


def parse_rfl(path):
    """Parse nodal reaction heat flux (RFL) from a CalculiX .frd -> {nid: flux_W}."""
    rfl = {}
    mode = None
    with open(path) as fh:
        for line in fh:
            s = line.rstrip("\n")
            st = s.strip()
            if st.startswith("-4"):
                mode = "rfl" if "RFL" in s else None
                continue
            if st.startswith("-3"):
                mode = None
                continue
            if st.startswith("-5"):
                continue
            if mode == "rfl" and st.startswith("-1"):
                try:
                    rfl[int(s[3:13])] = float(s[13:25])
                except ValueError:
                    pass
    return rfl


def find_top_face(assembly, block_top_z, foot_area):
    """1-based index of the block's TOP face: +Z normal, at z = block_top_z, ~full
    footprint area. This is the fixed-temperature ground face."""
    faces = assembly.Shape.Faces
    best_idx, best_area = None, 0.0
    for fi, f in enumerate(faces, 1):
        c = f.CenterOfMass
        if abs(c.z - block_top_z) > 0.05:
            continue
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if n.z > 0.5 and f.Area > 0.5 * foot_area and f.Area > best_area:
            best_area, best_idx = f.Area, fi
    if best_idx is None:
        raise RuntimeError("block top face not found (z=%.3f area>%.1f)" %
                           (block_top_z, 0.5 * foot_area))
    return best_idx, best_area


def main():
    t0 = time.time()
    config_path = Path(os.environ["THERMAL_SIM_CONFIG"])
    run_root = Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
    case_dir = run_root / "case"
    fem_dir = run_root / "fem"
    post_dir = run_root / "post"
    for d in (case_dir, fem_dir, post_dir):
        d.mkdir(parents=True, exist_ok=True)

    config = yaml.safe_load(config_path.read_text())
    case_name = os.environ.get("THERMAL_SIM_CASE_NAME") or config["case"]["name"]
    materials_lib = config["materials"]
    assignments = config["assignments"]
    mesh_max = parse_len(config["mesh"]["global_size"])
    mesh_min = parse_len(config["mesh"].get("min_size", config["mesh"]["global_size"]))
    src_power = {s["region"]: parse_power_w(s["value"]) for s in config["heat_sources"]}
    gpu_w_env = os.environ.get("THERMAL_SIM_GPU_W", "").strip()
    if gpu_w_env:
        src_power["gpu_dies"] = float(gpu_w_env)
    conv_cfg = config.get("convection")
    if conv_cfg:
        h_si = parse_k(conv_cfg["coefficient"])          # W/(m^2*K)
        ambient_k = parse_temp_k(conv_cfg["ambient"])
        ground_k = ambient_k                             # ambient is the thermal ground
    else:
        h_si = None
        ambient_k = None
        ground_k = parse_temp_k(config["ground"]["temperature"])
    pole_cfg = config["geometry"]["pole"]
    pole_dia = float(pole_cfg["diameter_mm"])
    if "locations_xy_mm" in pole_cfg:
        pole_xy_list = [[float(v) for v in xy] for xy in pole_cfg["locations_xy_mm"]]
    else:
        pole_xy_list = [[float(v) for v in pole_cfg["location_xy_mm"]]]
    prepare_only = os.environ.get("THERMAL_SIM_PREPARE_ONLY", "1").strip().lower() in ("1", "true", "yes")

    # ---- virtual graphite SHELL option ---------------------------------------------
    # When THERMAL_SIM_GRAPHITE_SHELL (thickness, mm) is set the 100 um pyrolytic-graphite
    # sheet is NOT meshed as a volume. Instead a 2D CalculiX shell (*SHELL SECTION) with an
    # orthotropic conductivity (in-plane kx=ky, through-plane kz) is placed on the shared
    # block/TIM interface face, reusing the solid nodes (node-continuous). This captures
    # in-plane heat spreading AND through-thickness resistance without the sliver-tet mesh.
    shell_thk_mm = float(os.environ.get("THERMAL_SIM_GRAPHITE_SHELL", "0") or "0")
    shell_kip = float(os.environ.get("THERMAL_SIM_SHELL_KIP", "1500"))
    shell_kz = float(os.environ.get("THERMAL_SIM_SHELL_KZ", "10"))

    P("=== %s : GPU=%.1f W  ground=%.2f K  %d pole(s) %.1f mm dia @ %s  %s%s ===" %
      (case_name, src_power.get("gpu_dies", 0.0), ground_k, len(pole_xy_list), pole_dia,
       ", ".join("(%.2f,%.2f)" % (x, y) for x, y in pole_xy_list),
       "PREPARE-ONLY" if prepare_only else "SOLVE",
       ("  +GRAPHITE-SHELL t=%.4g mm k=%g/%g" % (shell_thk_mm, shell_kip, shell_kz))
       if shell_thk_mm > 0 else ""))

    # ---- geometry: GPU + TIM + PCB, drop FPGA/graphite/ring, add block (+ optional
    #      graphite sheet) + pole ----
    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)
    for r in [x for x in list(named) if x.startswith("fpga")]:
        del named[r]
    for r in ["graphite", "gpu_ring"]:
        if r in named:
            del named[r]
    P("regions kept: %s" % sorted(named))

    z_gpu_top = max(named[r].BoundBox.ZMax for r in GPU_REGIONS if r in named)
    pcb_top_z = named["pcb"].BoundBox.ZMax
    P("z_gpu_top=%.3f  pcb_top=%.3f" % (z_gpu_top, pcb_top_z))

    # optional graphite sheet: takes the bottom `graphite_thk` slice of the old block
    # envelope so the block TOP (ground plane) stays fixed. Footprint = block footprint.
    graphite_cfg = config["geometry"].get("graphite")
    graphite_thk = float(graphite_cfg["thickness_mm"]) if graphite_cfg else 0.0
    foot_bbox = named["heatsink"].BoundBox    # capture before build_block deletes heatsink
    hs_height = foot_bbox.ZLength

    block_dims = build_block(named, z_gpu_top + graphite_thk, height_mm=hs_height - graphite_thk)
    P("BLOCK %s  height=%.3f  z[%.3f,%.3f]  top_z=%.3f" %
      (block_dims["footprint_mm"], block_dims["height_mm"],
       block_dims["bbox_z_mm"][0], block_dims["bbox_z_mm"][1], block_dims["top_z_mm"]))

    # Pole spans PCB top -> BLOCK underside (z_gpu_top + graphite_thk). When a graphite
    # sheet is present the pole passes THROUGH it (graphite is bored for clearance below)
    # so the pole is part of the heat sink -- solid aluminium making direct contact with
    # the block, not dead-ended on the graphite bottom.
    pole_top_z = z_gpu_top + graphite_thk
    pole_dims = build_pole(named, pole_dia, pole_xy_list, pcb_top_z, pole_top_z)
    P("POLE  count=%d  len=%.3f mm  A_each=%.4f mm^2  A_total=%.4f mm^2  z[%.3f,%.3f]" %
      (pole_dims["count"], pole_dims["length_mm"], pole_dims["cross_section_mm2_each"],
       pole_dims["cross_section_mm2_total"],
       pole_dims["bbox_z_mm"][0], pole_dims["bbox_z_mm"][1]))

    graphite_dims = None
    if graphite_thk > 0:
        graphite_dims = build_graphite(named, foot_bbox, z_gpu_top, graphite_thk,
                                       cutters=named["pole"])
        P("GRAPHITE %s  thickness=%.3f  z[%.3f,%.3f]  (in-plane 1500 / kz patched; pole bored through)" %
          (graphite_dims["footprint_mm"], graphite_dims["thickness_mm"],
           graphite_dims["bbox_z_mm"][0], graphite_dims["bbox_z_mm"][1]))

    # inner/specific solids first (tie-breaking on coincident faces)
    order = ["gpu_dies", "gpu_iod", "gpu_substrate", "gpu_bga", "gpu_filler",
             "graphite", "pole", "block", "pcb"]
    order = [r for r in order if r in named]
    for r in named:
        if r not in order:
            order.append(r)

    # ---- one doc: named Part::Features -> Boolean Fragments (CompSolid) ----
    doc = App.newDocument(case_name)
    region_objs = {}
    for r in order:
        fo = doc.addObject("Part::Feature", r)
        fo.Label = r
        fo.Shape = named[r]
        fo.Visibility = True
        region_objs[r] = fo
    doc.recompute()

    assembly = SplitFeatures.makeBooleanFragments(name="ThermalAssembly")
    assembly.Objects = [region_objs[r] for r in order]
    assembly.Mode = "CompSolid"
    assembly.Label = "ThermalAssembly"
    doc.recompute()
    if not assembly.Shape.Solids:
        raise RuntimeError("BooleanFragments produced no solids")
    assembly.Visibility = False
    for r in order:
        region_objs[r].Visibility = True
    asolids = assembly.Shape.Solids
    P("ThermalAssembly: %d sub-solids, %d faces (from %d regions)" %
      (len(asolids), len(assembly.Shape.Faces), len(order)))

    region_solids = map_subsolids_to_regions(asolids, named, order)
    for r in order:
        if not region_solids[r]:
            raise RuntimeError("region %s mapped to no sub-solid" % r)
    mapped = sum(len(v) for v in region_solids.values())
    P("sub-solid->region map: %d/%d mapped" % (mapped, len(asolids)))

    ext_faces, n_internal = external_face_indices(assembly)
    P("faces: %d external, %d internal (conduction interfaces)" % (len(ext_faces), n_internal))

    foot_area = block_dims["footprint_mm"][0] * block_dims["footprint_mm"][1]
    ground_face_idx, ground_area = find_top_face(assembly, block_dims["top_z_mm"], foot_area)
    P("GROUND face = Face%d  area=%.1f mm^2  (block top @ z=%.3f)" %
      (ground_face_idx, ground_area, block_dims["top_z_mm"]))

    # ---- virtual graphite SHELL: locate the block/TIM interface faces (skip pole) ----
    shell_iface_idxs, shell_iface_area = [], 0.0
    if shell_thk_mm > 0:
        if graphite_thk > 0:
            raise RuntimeError("THERMAL_SIM_GRAPHITE_SHELL is incompatible with a meshed "
                               "graphite volume (geometry.graphite in the config); use one.")
        shell_iface_idxs, shell_iface_area = interface_faces_between(
            assembly, region_solids, "block", z_gpu_top, tol=0.06, exclude=("pole",))
        if not shell_iface_idxs:
            raise RuntimeError("shell mode: no block interface faces at z=%.3f" % z_gpu_top)
        P("SHELL interface = Face%s  area=%.1f mm^2  (z=%.3f)  kx=ky=%g kz=%g  t=%.4g mm" %
          (",".join(str(i) for i in shell_iface_idxs), shell_iface_area, z_gpu_top,
           shell_kip, shell_kz, shell_thk_mm))

    # ---- FEM analysis + solver (pure heat transfer, steady state) ----
    analysis = ObjectsFem.makeAnalysis(doc, "GPU_to_Block")
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc, "CalculiX")
    solver.AnalysisType = "thermomech"
    solver.ThermoMechType = "pure heat transfer"
    solver.ThermoMechSteadyState = True
    solver.GeometricalNonlinearity = "linear"
    solver.MaterialNonlinearity = "linear"
    solver.ModelSpace = "3D"
    analysis.addObject(solver)

    # ---- one MaterialSolid per material, references = sub-solids ----
    matkey_regions = defaultdict(list)
    for r in order:
        matkey_regions[assignments[r]].append(r)
    graphite_assign = assignments.get("graphite")
    graphite_mat_name, graphite_k = None, None
    mat_solid_groups = []
    for matkey, regions in matkey_regions.items():
        mat = materials_lib[matkey]
        k_ip = parse_k(mat["conductivity"])
        ortho = mat.get("type") == "orthotropic"
        k_tp = parse_k(mat["conductivity_through_plane"]) if ortho else k_ip
        fm = ObjectsFem.makeMaterialSolid(doc, matkey)
        md = dict(fm.Material)
        md.update(DUMMY_MECH)
        md["Name"] = matkey
        # FreeCAD material is isotropic (in-plane value); the deck's *CONDUCTIVITY card
        # is patched to TYPE=ORTHO after the writer runs (see solve branch).
        md["ThermalConductivity"] = "%.6g W/m/K" % k_ip
        fm.Material = md
        refs, solid_idxs = [], []
        for r in regions:
            for si in region_solids[r]:
                refs.append((assembly, "Solid%d" % si))
                solid_idxs.append(si)
        fm.References = refs
        if ortho:
            fm.Label = "%s [kx=ky=%g, kz=%g W/mK]" % (matkey, k_ip, k_tp)
            graphite_mat_name, graphite_k = matkey, (k_ip, k_tp)
        else:
            fm.Label = "%s [k=%g W/mK]" % (matkey, k_ip)
        mat_solid_groups.append((fm.Name, solid_idxs))
        analysis.addObject(fm)
        P("MATERIAL %-22s k=%g%s regions=%s solids=%d" %
          (matkey, k_ip, (" kz=%g (ORTHO)" % k_tp) if ortho else "", regions, len(refs)))

    # ---- GPU body heat (Total Power, volume-weighted) on the die sub-solids ----
    for region, power in src_power.items():
        idxs = region_solids.get(region, [])
        if not idxs:
            continue
        solid_vol = {i: assembly.Shape.Solids[i - 1].Volume for i in idxs}
        v_total = sum(solid_vol.values())
        for i in idxs:
            bhs = ObjectsFem.makeConstraintBodyHeatSource(doc, "%s_src" % region)
            bhs.Mode = "Total Power"
            bhs.TotalPower = App.Units.Quantity("%.10g W" % (power * solid_vol[i] / v_total))
            bhs.References = [(assembly, ("Solid%d" % i,))]
            analysis.addObject(bhs)
        P("BODY HEAT %s: %.4f W over %d die sub-solids (%.4f W each avg)" %
          (region, power, len(idxs), power / len(idxs)))

    # ---- top-face sink: either fixed-temperature ground (Dirichlet) OR a convection
    #      film to ambient air. When convection is requested it is the ONLY heat-removal
    #      path (no Dirichlet anywhere), so ambient air is the thermal ground. ----
    if conv_cfg:
        film = ObjectsFem.makeConstraintHeatflux(doc, "Convection_top")
        film.ConstraintType = "Convection"
        film.References = [(assembly, ("Face%d" % ground_face_idx,))]
        film.FilmCoef = App.Units.Quantity("%.10g W/(m^2*K)" % h_si)
        film.AmbientTemp = App.Units.Quantity("%.5f K" % ambient_k)
        film.Label = "Convection h=%.1f to %.1f degC (block top)" % (h_si, ambient_k - 273.15)
        analysis.addObject(film)
        P("CONVECTION film h=%.3f W/m^2K  ambient=%.2f K (%.1f degC) on Face%d" %
          (h_si, ambient_k, ambient_k - 273.15, ground_face_idx))
    else:
        temp = ObjectsFem.makeConstraintTemperature(doc, "Ground_25C")
        temp.References = [(assembly, ("Face%d" % ground_face_idx,))]
        try:
            temp.ConstraintType = "Temperature"
        except Exception:
            pass
        temp.Temperature = App.Units.Quantity("%.5f K" % ground_k)
        temp.Label = "Ground %.1f degC (block top)" % (ground_k - 273.15)
        analysis.addObject(temp)
        P("GROUND ConstraintTemperature = %.2f K on Face%d" % (ground_k, ground_face_idx))

    # ---- initial temperature ----
    it = ObjectsFem.makeConstraintInitialTemperature(doc, "InitialTemperature")
    it.initialTemperature = App.Units.Quantity("%.5f K" % ground_k)
    analysis.addObject(it)

    # ---- mesh the CompSolid (1st order) ----
    femmesh = ObjectsFem.makeMeshGmsh(doc, "thermal")
    femmesh.Shape = assembly
    element_order = os.environ.get("THERMAL_SIM_ELEMENT_ORDER", "1st").strip()
    if element_order not in ("1st", "2nd"):
        raise RuntimeError("THERMAL_SIM_ELEMENT_ORDER must be '1st' or '2nd', got %r" % element_order)
    femmesh.ElementOrder = element_order
    femmesh.CharacteristicLengthMax = mesh_max
    femmesh.CharacteristicLengthMin = mesh_min
    analysis.addObject(femmesh)
    pole_refine = float(config["mesh"].get("pole_refine_mm", 0) or 0)
    if pole_refine > 0 and region_solids.get("pole"):
        mr = ObjectsFem.makeMeshRegion(doc, femmesh, pole_refine, "PoleRefine")
        mr.References = [(assembly, tuple("Solid%d" % si for si in region_solids["pole"]))]
        analysis.addObject(mr)
        P("MESH REGION PoleRefine=%.3f mm on pole Solid%s" % (pole_refine, region_solids["pole"]))
    from femmesh.gmshtools import GmshTools
    GmshTools(femmesh).create_mesh()
    fmesh = femmesh.FemMesh
    if fmesh.NodeCount == 0 or fmesh.VolumeCount == 0:
        raise RuntimeError("empty mesh")

    m = femmesh.FemMesh
    solidgrp = {}
    for g in m.Groups:
        nm = m.getGroupName(g)
        if m.getGroupElementType(g) == "Volume" and nm.startswith("Solid") and nm[5:].isdigit():
            solidgrp[nm] = list(m.getGroupElements(g))
    covered = 0
    for mat_name, solid_idxs in mat_solid_groups:
        eles = []
        for si in solid_idxs:
            key = "Solid%d" % si
            if key not in solidgrp:
                raise RuntimeError("mesh has no volume group for %s (material %s)" % (key, mat_name))
            eles += solidgrp[key]
        gid = m.addGroup(mat_name + "_Volumes", "Volume")
        m.addGroupElements(gid, eles)
        covered += len(eles)
    femmesh.FemMesh = m
    if covered != fmesh.VolumeCount:
        raise RuntimeError("material groups cover %d of %d volumes" % (covered, fmesh.VolumeCount))
    # pole must actually receive volume elements (1 mm dia vs mesh size)
    pole_eids = []
    for si in region_solids.get("pole", []):
        pole_eids += solidgrp.get("Solid%d" % si, [])
    if not pole_eids:
        raise RuntimeError("pole has NO volume elements -- reduce mesh min_size")
    # a thin graphite sheet must also mesh through its thickness (>=1 element across)
    graph_eids = []
    for si in region_solids.get("graphite", []):
        graph_eids += solidgrp.get("Solid%d" % si, [])
    if "graphite" in order and not graph_eids:
        raise RuntimeError("graphite sheet has NO volume elements -- sheet too thin for mesh")
    P("MESH nodes=%d volumes=%d ; %d material groups (cover %d/%d) ; pole elements=%d%s" %
      (fmesh.NodeCount, fmesh.VolumeCount, len(mat_solid_groups), covered, fmesh.VolumeCount,
       len(pole_eids), (" ; graphite elements=%d" % len(graph_eids)) if "graphite" in order else ""))
    doc.recompute()

    # ---- interface probe markers (labelled; temperatures filled in after a solve) ----
    probe_defs = [
        ("pcb_bga_iface",     35.0,  0.96, pcb_top_z),          # PCB <-> GPU BGA
        ("bga_substrate",     35.0,  0.96, -34.90),             # BGA <-> substrate
        ("substrate_die",     40.6, 18.16, -34.50),             # substrate <-> die
        ("die_tim_iface",     40.6, 18.16, -33.65),             # die top <-> TIM filler
        ("tim_top_iface",     35.0,  0.96, z_gpu_top),          # TIM top (<-> graphite/block)
        ("block_top_ground",  0.5 * sum(block_dims["bbox_x_mm"]),
                              0.5 * sum(block_dims["bbox_y_mm"]), block_dims["top_z_mm"]),
    ]
    for i, (px, py) in enumerate(pole_xy_list):
        suffix = "" if len(pole_xy_list) == 1 else str(i + 1)
        probe_defs.append(("pole_top_iface" + suffix, px, py, pole_top_z))   # pole top <-> block
        probe_defs.append(("pole_pcb_iface" + suffix, px, py, pcb_top_z))    # pole bottom <-> PCB
    if graphite_thk > 0:
        probe_defs.append(("graphite_block_iface", 35.0, 0.96, z_gpu_top + graphite_thk))
    for nm, px, py, pz in probe_defs:
        mk = doc.addObject("Part::Feature", "PROBE_" + nm)
        mk.Label = "PROBE %s" % nm
        mk.Shape = Part.makeSphere(1.0, V(px, py, pz))
        mk.addProperty("App::PropertyString", "ProbeName", "Probe").ProbeName = nm
        mk.addProperty("App::PropertyVector", "ProbeTarget_mm", "Probe").ProbeTarget_mm = V(px, py, pz)
    P("PROBES placed at %d interfaces" % len(probe_defs))

    # ---- virtual graphite SHELL: inert workbench objects for FCStd inspection ----
    #   ElementGeometry2D (thickness 0.1 mm) + a graphite material on the interface faces.
    #   These document the model in the saved FCStd; the physics is applied by injecting a
    #   matching *SHELL SECTION + orthotropic *CONDUCTIVITY into the CalculiX deck below
    #   (FreeCAD's Gmsh mesher emits no 2D elements on an internal CompSolid face, so the
    #   shell elements are built directly on the shared interface tris -> node-continuous).
    if shell_thk_mm > 0:
        try:
            sg = ObjectsFem.makeElementGeometry2D(doc, shell_thk_mm, "GraphiteShell")
            sg.References = [(assembly, tuple("Face%d" % i for i in shell_iface_idxs))]
            sg.Label = "GraphiteShell t=%.4g mm (block/TIM interface)" % shell_thk_mm
            sm = ObjectsFem.makeMaterialSolid(doc, "GraphitePGS_shell")
            smd = dict(sm.Material)
            smd.update(DUMMY_MECH)
            smd["Name"] = "GraphitePGS"
            smd["ThermalConductivity"] = "%.6g W/m/K" % shell_kip
            sm.Material = smd
            sm.References = [(assembly, tuple("Face%d" % i for i in shell_iface_idxs))]
            sm.Label = ("GraphitePGS [kx=ky=%g, kz=%g W/mK] shell (deck-injected ORTHO)"
                        % (shell_kip, shell_kz))
            P("SHELL doc objects: ElementGeometry2D + GraphitePGS material on Face%s"
              % ",".join(str(i) for i in shell_iface_idxs))
        except Exception as exc:
            P("WARN: could not create inert shell doc objects (%s); deck injection still applies" % exc)

    geom_fcstd = run_root / (case_name + ".FCStd")
    doc.recompute()
    doc.saveAs(str(geom_fcstd))
    P("FCStd ->", geom_fcstd.name)

    setup = {
        "case": case_name,
        "method": "fem_workbench_booleanfragments_compsolid_ccxtools_fixed_temperature_ground",
        "gpu_power_W": src_power.get("gpu_dies", 0.0),
        "ground": ({"type": "convection_film", "convection": "block_top",
                    "film_coefficient_W_per_m2_K": h_si,
                    "ambient_K": ambient_k, "ambient_C": round(ambient_k - 273.15, 3),
                    "face": "Face%d" % ground_face_idx, "area_mm2": round(ground_area, 1)}
                   if conv_cfg else
                   {"temperature_K": ground_k, "temperature_C": round(ground_k - 273.15, 3),
                    "face": "Face%d" % ground_face_idx, "area_mm2": round(ground_area, 1),
                    "type": "fixed_temperature_dirichlet", "convection": "NONE"}),
        "block": block_dims,
        "graphite": graphite_dims,
        "graphite_shell": ({"thickness_mm": shell_thk_mm,
                            "k_in_plane_WmK": shell_kip, "k_through_plane_WmK": shell_kz,
                            "interface_faces": ["Face%d" % i for i in shell_iface_idxs],
                            "interface_area_mm2": round(shell_iface_area, 1),
                            "interface_z_mm": round(z_gpu_top, 3),
                            "type": "orthotropic_ccx_shell_S3"}
                           if shell_thk_mm > 0 else None),
        "pole": pole_dims,
        "regions": order,
        "materials": {matkey: dict(
                          {"k_WmK": parse_k(materials_lib[matkey]["conductivity"]),
                           "regions": regs},
                          **({"kz_WmK": parse_k(materials_lib[matkey]["conductivity_through_plane"]),
                              "type": "orthotropic"}
                             if materials_lib[matkey].get("type") == "orthotropic" else {}))
                      for matkey, regs in matkey_regions.items()},
        "assembly": {"sub_solids": len(asolids), "material_coverage_ok": mapped == len(asolids),
                     "internal_faces": n_internal, "external_faces": len(ext_faces)},
        "mesh": {"nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min, "order": element_order,
                 "pole_elements": len(pole_eids)},
        "probes": [p[0] for p in probe_defs],
        "solver": {"AnalysisType": "thermomech", "ThermoMechType": "pure heat transfer",
                   "ThermoMechSteadyState": True},
        "files": {"fcstd": geom_fcstd.name},
        "runtime_s": round(time.time() - t0, 1),
    }

    if prepare_only:
        setup["status"] = "prepared_not_solved"
        man_path = fem_dir / (case_name + "_prepare_manifest.json")
        man_path.write_text(json.dumps(setup, indent=2))
        (run_root / "build.log").write_text("\n".join(LOG) + "\n")
        P("PREPARE-ONLY: setup complete, NOT solved. manifest -> %s" % man_path.name)
        print(json.dumps({"status": "prepared_not_solved", "case": case_name,
                          "nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                          "sub_solids": len(asolids), "pole_elements": len(pole_eids),
                          "ground_face": "Face%d" % ground_face_idx}), flush=True)
        return

    # ---- SOLVE: write deck via CcxTools (fast body-heat getter), ccx, post ----
    from femtools import ccxtools
    fea = ccxtools.FemToolsCcx(analysis, solver, test_mode=False)
    fea.update_objects()
    fea.setup_working_dir(str(case_dir))
    fea.setup_ccx()
    problems = fea.check_prerequisites()
    if problems:
        raise RuntimeError("FEM prerequisites failed: %s" % problems)
    fea.purge_results()

    from femmesh import meshsetsgetter
    from femtools import membertools
    import femsolver.calculix.writer as iw

    class FastGetter(meshsetsgetter.MeshSetsGetter):
        def get_constraints_bodyheatsource_elements(self):
            for femobj in self.member.cons_bodyheatsource:
                obj = femobj["Object"]
                res = []
                for feat, subs in obj.References:
                    for sub in subs:
                        res.append(((feat, (sub,)), list(solidgrp[sub]), False))
                femobj["BodyHeatSourceElements"] = res

    mdg = FastGetter(analysis, solver, femmesh, membertools.AnalysisMember(analysis))
    mdg.get_mesh_sets()
    writer = iw.FemInputWriterCcx(analysis, solver, femmesh, mdg.member,
                                  fea.working_dir, mdg.mat_geo_sets)
    fea.inp_file_name = writer.write_solver_input()
    inp_path = Path(fea.inp_file_name)
    P("workbench wrote deck ->", inp_path.name)

    # request nodal reaction heat flux (RFL) so we can verify the energy balance: the
    # fixed-temperature ground is the ONLY sink, so sum(RFL over ground) == applied power.
    import re as _re
    txt = inp_path.read_text()
    def _add_rfl(m):
        vars_line = m.group(2)
        if "RFL" in vars_line.upper():
            return m.group(0)
        return m.group(1) + vars_line.rstrip() + ",RFL\n"
    txt2, nrepl = _re.subn(r"(\*NODE FILE\b[^\n]*\n)([ \t]*[A-Za-z0-9, \t]+\n)", _add_rfl, txt, count=1)
    if nrepl == 1:
        inp_path.write_text(txt2)
        P("patched *NODE FILE -> +RFL")
    else:
        P("WARN: could not add RFL to *NODE FILE (n=%d); energy gate will be limited" % nrepl)

    # anisotropic graphite: an isotropic GUI material cannot express PGS anisotropy, so
    # swap ONLY the graphite material's *CONDUCTIVITY card to TYPE=ORTHO (kx,ky,kz).
    # CalculiX ORTHO conductivity uses the GLOBAL axes -> in-plane = X&Y, kz = Z, exactly
    # right for this horizontal sheet.
    if graphite_mat_name and graphite_k:
        k_ip, k_tp = graphite_k
        gtxt = inp_path.read_text()
        pat = _re.compile(r"(\*MATERIAL,\s*NAME=" + _re.escape(graphite_mat_name) +
                          r"\b.*?)\*CONDUCTIVITY\s*\n[^\n*]+\n", _re.DOTALL | _re.IGNORECASE)
        new_card = "*CONDUCTIVITY,TYPE=ORTHO\n%.6g,%.6g,%.6g\n" % (k_ip, k_ip, k_tp)
        gtxt2, ng = pat.subn(lambda m: m.group(1) + new_card, gtxt, count=1)
        if ng != 1:
            raise RuntimeError("failed to patch graphite ORTHO card (matches=%d)" % ng)
        inp_path.write_text(gtxt2)
        P("patched graphite -> *CONDUCTIVITY,TYPE=ORTHO %g,%g,%g" % (k_ip, k_ip, k_tp))

    # virtual graphite SHELL: build orthotropic S3 shell elements on the shared block/TIM
    # interface tris (reusing the solid nodes -> node-continuous) and inject them plus a
    # matching *SHELL SECTION + orthotropic *CONDUCTIVITY just before *STEP. CalculiX
    # expands each S3 into a 0.1 mm-thick prism: local dirs 1,2 = in-plane (kx=ky), dir 3 =
    # through-thickness (kz). This adds the graphite's in-plane spreading and through-plane
    # resistance without meshing the sliver volume.
    shell_n_tris = 0
    if shell_thk_mm > 0:
        m_shell = femmesh.FemMesh
        tris = shell_tris_on_faces(m_shell, assembly.Shape, shell_iface_idxs, z_gpu_top)
        if not tris:
            raise RuntimeError("shell mode: no interface triangles extracted for the shell")
        shell_n_tris = len(tris)
        allids = list(m_shell.Volumes) + list(m_shell.Faces) + list(m_shell.Edges)
        base = max(allids) if allids else 0
        lines = ["*ELEMENT, TYPE=S3, ELSET=GraphiteShell"]
        for k, (a, b, c) in enumerate(tris, 1):
            lines.append("%d, %d, %d, %d" % (base + k, a, b, c))
        lines.append("*MATERIAL, NAME=GraphitePGS")
        lines.append("*CONDUCTIVITY, TYPE=ORTHO")
        # thermal conductivity is numerically identical in SI and FreeCAD's mm-t-s deck
        # (1 W/m/K == 1 mW/mm/K); thickness is written in mm to match the deck's node coords
        lines.append("%.6g, %.6g, %.6g" % (shell_kip, shell_kip, shell_kz))
        lines.append("*SHELL SECTION, ELSET=GraphiteShell, MATERIAL=GraphitePGS")
        lines.append("%.6g" % shell_thk_mm)
        block_txt = "\n".join(lines) + "\n"
        dtxt = inp_path.read_text()
        si = dtxt.find("*STEP")
        if si < 0:
            raise RuntimeError("shell mode: no *STEP found in deck")
        inp_path.write_text(dtxt[:si] + block_txt + dtxt[si:])
        P("SHELL injected: %d S3 tris  ORTHO(%g,%g,%g)  t=%.4g mm  ELSET=GraphiteShell "
          "(node-continuous on the block/TIM interface)"
          % (shell_n_tris, shell_kip, shell_kip, shell_kz, shell_thk_mm))

    P("running CalculiX (ccx) ...")
    fea.ccx_run()
    frd = inp_path.with_suffix(".frd")
    if not frd.exists() or frd.stat().st_size == 0:
        raise RuntimeError("ccx produced no frd (%s)" % frd)
    P("ccx done -> %s" % frd.name)

    from frd_to_vtu import parse_frd, write_vtu
    frd_nodes, frd_elems, frd_temps = parse_frd(str(frd))
    if not frd_temps:
        raise RuntimeError("no nodal temperatures parsed from frd")
    tmin_c = min(frd_temps.values()) - 273.15
    tmax_c = max(frd_temps.values()) - 273.15
    P("RESULT Tmin=%.4f C  Tmax=%.4f C" % (tmin_c, tmax_c))

    # ---- per-region node sets (conformal mesh: an interface = the nodes SHARED by
    #      the two touching regions). Hotspot of each interface = its hottest node. ----
    region_nodes = {}
    for r in order:
        nds = set()
        for si in region_solids.get(r, []):
            for eid in solidgrp.get("Solid%d" % si, []):
                nn = frd_elems.get(eid)
                if nn:
                    nds.update(nn)
        region_nodes[r] = nds

    def hottest(nodeset, label):
        best = None
        for nid in nodeset:
            t = frd_temps.get(nid)
            if t is None:
                continue
            if best is None or t > best[1]:
                best = (nid, t)
        if best is None:
            raise RuntimeError("interface '%s' has no result nodes" % label)
        nid, t = best
        x, y, z = frd_nodes[nid]
        return {"node": nid, "x_mm": round(x, 3), "y_mm": round(y, 3), "z_mm": round(z, 3),
                "T_C": round(t - 273.15, 4), "n_nodes": len(nodeset)}

    # bottom-of-stack ordering for the X-vs-Z hotspot plot
    rn = region_nodes
    if "graphite" in rn and rn["graphite"]:
        iface_defs = [
            ("XCD (die volume)", rn["gpu_dies"]),
            ("XCD-ceramic",      rn["gpu_dies"] & rn["gpu_substrate"]),
            ("ceramic-BGA",      rn["gpu_substrate"] & rn["gpu_bga"]),
            ("BGA-PCB",          rn["gpu_bga"] & rn["pcb"]),
            ("TIM-XCD",          rn["gpu_dies"] & rn["gpu_filler"]),
            ("TIM-graphite",     rn["gpu_filler"] & rn["graphite"]),
            ("graphite-Block",   rn["graphite"] & rn["block"]),
            ("PCB-Al pole",      rn["pole"] & rn["pcb"]),
            ("pole-graphite",    rn["pole"] & rn["graphite"]),
            ("pole-Block",       rn["pole"] & rn["block"]),
        ]
    else:
        iface_defs = [
            ("XCD (die volume)", rn["gpu_dies"]),
            ("TIM-XCD",          rn["gpu_dies"] & rn["gpu_filler"]),
            ("Block-TIM",        rn["gpu_filler"] & rn["block"]),
            ("XCD-ceramic",      rn["gpu_dies"] & rn["gpu_substrate"]),
            ("ceramic-BGA",      rn["gpu_substrate"] & rn["gpu_bga"]),
            ("BGA-PCB",          rn["gpu_bga"] & rn["pcb"]),
            ("PCB-Al pole",      rn["pole"] & rn["pcb"]),
        ]
    probes = {}
    for nm, nds in iface_defs:
        probes[nm] = hottest(nds, nm)
        p = probes[nm]
        P("HOTNODE %-18s (x=%.2f y=%.2f z=%.3f) T=%.4f C  over %d shared nodes" %
          (nm, p["x_mm"], p["y_mm"], p["z_mm"], p["T_C"], p["n_nodes"]))

    junction = {"Tmax_C": probes["XCD (die volume)"]["T_C"],
                "hot_xyz_mm": [probes["XCD (die volume)"]["x_mm"],
                               probes["XCD (die volume)"]["y_mm"],
                               probes["XCD (die volume)"]["z_mm"]]}

    # swap the fixed-centre PREPARE markers for hotspot markers at the true locations
    for obj in list(doc.Objects):
        if obj.Name.startswith("PROBE_"):
            doc.removeObject(obj.Name)
    for nm, _ in iface_defs:
        p = probes[nm]
        safe = nm.replace(" ", "_").replace("(", "").replace(")", "").replace("-", "_")
        mk = doc.addObject("Part::Feature", "HOT_" + safe)
        mk.Label = "HOT %s %.2fC" % (nm, p["T_C"])
        mk.Shape = Part.makeSphere(1.0, V(p["x_mm"], p["y_mm"], p["z_mm"]))
        mk.addProperty("App::PropertyString", "Interface", "Probe").Interface = nm
        mk.addProperty("App::PropertyFloat", "Temperature_C", "Probe").Temperature_C = p["T_C"]

    # energy-balance gate. Two sink types:
    #  (a) fixed-temperature ground: all applied power leaves as nodal reaction flux
    #      (RFL) on the ground-face nodes -> sum(RFL) == applied power.
    #  (b) convection film: no Dirichlet -> RFL is ~0; instead ALL applied power must
    #      leave the top face convectively, Q_conv = sum_facets h*A*(T_face - T_amb).
    # FreeCAD writes the deck in the tonne-mm-s unit system (power unit mW); convert
    # native RFL -> W with 1e-3.
    W_PER_NATIVE = 1.0e-3
    total_power = sum(src_power.values())
    all_finite = all(t == t and abs(t) < 1e7 for t in frd_temps.values())
    rfl = parse_rfl(str(frd))
    ground_nodes = {nid for nid in region_nodes["block"]
                    if abs(frd_nodes[nid][2] - block_dims["top_z_mm"]) < 1e-2}
    q_ground = sum(rfl.get(nid, 0.0) for nid in ground_nodes) * W_PER_NATIVE
    q_all = sum(rfl.values()) * W_PER_NATIVE

    if conv_cfg:
        # integrate convective loss over the block-top facets (all 3 nodes on top plane)
        ztop = block_dims["top_z_mm"]
        block_solids = set(region_solids.get("block", []))
        block_eids = [eid for si in block_solids for eid in solidgrp.get("Solid%d" % si, [])]
        q_conv = 0.0
        top_facets = 0
        for eid in block_eids:
            nn = frd_elems.get(eid)
            if not nn:
                continue
            corners = nn[:4]
            for miss in range(4):
                tri = [corners[k] for k in range(4) if k != miss]
                if any(abs(frd_nodes[t][2] - ztop) > 1e-2 for t in tri):
                    continue
                p0, p1, p2 = (App.Vector(*frd_nodes[t]) for t in tri)
                area_mm2 = 0.5 * (p1 - p0).cross(p2 - p0).Length
                tmean = sum(frd_temps[t] for t in tri) / 3.0
                q_conv += h_si * (area_mm2 * 1e-6) * (tmean - ambient_k)
                top_facets += 1
        q_sink = q_conv
        rel_err = (q_conv - total_power) / total_power if total_power else None
    else:
        q_sink = q_ground
        rel_err = (abs(q_ground) - total_power) / total_power if total_power else None
    gate = {
        "total_applied_power_W": total_power,
        "ground_reaction_flux_W": round(q_ground, 4),
        "all_nodes_reaction_flux_W": round(q_all, 6),
        "energy_balance_rel_err": rel_err,
        "energy_balance_pass": (rel_err is not None and abs(rel_err) < 5e-2),
        "n_ground_nodes": len(ground_nodes),
        "rfl_available": len(rfl) > 0,
        "finite_temperatures": bool(all_finite),
        "material_coverage": mapped == len(asolids),
        "ground_face": "Face%d" % ground_face_idx,
        "ground_temperature_K": ground_k,
        "n_result_nodes": len(frd_temps),
    }
    if conv_cfg:
        gate["convection"] = "block_top h=%.3g W/m2K -> %.2f K" % (h_si, ambient_k)
        gate["convective_loss_W"] = round(q_conv, 4)
        gate["top_facets"] = top_facets
        gate["ambient_K"] = ambient_k
    else:
        gate["convection"] = "NONE"
    P("GATE:", json.dumps(gate))

    vtu_path = post_dir / (case_name + "_temperature.vtu")
    try:
        npts, ncells = write_vtu(str(vtu_path), frd_nodes, frd_elems, frd_temps)
        P("VTU points=%d cells=%d -> %s" % (npts, ncells, vtu_path.name))
    except Exception as e:
        P("VTU export failed:", repr(e))

    doc.recompute()
    doc.save()
    P("FCStd (final, with probe temps) ->", geom_fcstd.name)

    setup.update({
        "status": "solved",
        "temperature_C": {"min": tmin_c, "max": tmax_c},
        "junction": junction,
        "probes_solved": probes,
        "gate": gate,
        "files": {"fcstd": geom_fcstd.name, "inp": "case/thermal.inp",
                  "frd": "case/thermal.frd", "vtu": "post/" + vtu_path.name},
        "runtime_s": round(time.time() - t0, 1),
    })
    man_path = fem_dir / (case_name + "_manifest.json")
    man_path.write_text(json.dumps(setup, indent=2))
    (run_root / "build.log").write_text("\n".join(LOG) + "\n")
    print(json.dumps({"status": "ok", "case": case_name,
                      "gpu_power_W": total_power, "nodes": fmesh.NodeCount,
                      "junction_Tmax_C": junction["Tmax_C"], "Tmax_C": tmax_c,
                      "Tmin_C": tmin_c}), flush=True)


import traceback
try:
    main()
except BaseException:
    traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
