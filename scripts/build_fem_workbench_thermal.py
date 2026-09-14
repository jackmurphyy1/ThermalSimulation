"""Steady-state thermal simulation run THROUGH the FreeCAD FEM workbench.

This is the corrected pipeline (replaces the hand-written-deck approach). It follows
the user's 17-step workflow:

  1. Build the real named solids (build_gpu_fpga_graphite.build_named_shapes),
     make the graphite a FLAT sheet flush with the GPU top (thickness per env),
     seat the heatsink on the graphite/GPU top.
  2. One Part::Feature per region  ->  Part Boolean Fragments (Mode=CompSolid) =
     "ThermalAssembly"  ->  ONE continuous conformal mesh (touching solids share
     faces so heat actually crosses interfaces).
  3. FEM Analysis + CalculiX CcxTools solver set to
        AnalysisType = thermomech, ThermoMechType = 'pure heat transfer',
        ThermoMechSteadyState = True, 3D, linear.
  4. One FEM MaterialSolid per config material, its ThermalConductivity set and its
     References bound to the matching ThermalAssembly sub-solids (materials assigned
     to individual solids -- the workbench compiles them into the .inp). Dummy
     mechanical props are added ONLY because the CcxTools thermomech material writer
     unconditionally emits *ELASTIC/*EXPANSION cards (ignored by heat transfer).
  5. GPU 300 W as a Body Heat Source (Mode='Total Power') on the die sub-solids.
  6. Convection (film, h, ambient) on EVERY externally-exposed face (faces belonging
     to exactly one sub-solid); internal contact faces get none. No fixed-temperature
     heatsink -> convection is the only sink.
  7. Gmsh 1st-order volume mesh.
  8. CcxTools writes the .inp, we surgically patch ONLY the graphite *CONDUCTIVITY
     card to TYPE=ORTHO (1000,1000,kz) -- an isotropic GUI material cannot express
     graphite anisotropy (the guide's step 6 explicitly allows this edited card) --
     then ccx solves the workbench-generated deck.
  9. Post: temperatures (Kelvin) from the .frd, two plane sensors + four embedded
     probe markers + hotspot + energy-balance gate + VTU + manifest.

Run headless (one case):
  THERMAL_SIM_CONFIG=configs/graphite_test_no_fpga.yaml \
  THERMAL_SIM_OUTPUT_DIR=<run_root> THERMAL_SIM_CASE_NAME=<name> \
  THERMAL_SIM_GRAPHITE_MM=<mm|0>  FreeCADCmd scripts/build_fem_workbench_thermal.py
"""
import json
import os
import re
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
                                     parse_temp_k, parse_power_w, parse_len, PRIORITY)

GPU_REGIONS = ["gpu_bga", "gpu_substrate", "gpu_ring", "gpu_iod", "gpu_dies", "gpu_filler"]

# harmless mechanical props (heat transfer ignores them; the thermomech material
# writer just insists on their presence)
DUMMY_MECH = {"YoungsModulus": "1000 MPa", "PoissonRatio": "0.30",
              "ThermalExpansionCoefficient": "1e-6 m/m/K",
              "Density": "2000 kg/m^3", "SpecificHeat": "700 J/kg/K"}

LOG = []


def P(*a):
    m = " ".join(str(x) for x in a)
    LOG.append(m)
    print(m, flush=True)


def flat_graphite_box(named, thickness_mm, z_gpu_top):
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


def rebuild_heatsink(named, base_mm, fin_mm):
    """Replace the real heatsink with a parametric one that KEEPS the real fin comb
    (count / thickness / pitch / footprint) but sets a solid base of `base_mm` and a
    fin length of `fin_mm`. The real fins are a constant-Z extrusion, so the fin
    cross-section sampled at mid-height fully defines the comb; we re-extrude it to
    `fin_mm` and seat it on a full-footprint `base_mm` slab. Absolute Z is irrelevant
    (main() re-seats the base afterwards). Returns a dimensions dict for the manifest."""
    hs = named["heatsink"]
    bb = hs.BoundBox
    foot_mm2 = bb.XLength * bb.YLength
    if fin_mm <= 1e-9:                          # bare base slab, no fins (HyperCard base)
        base = Part.makeBox(bb.XLength, bb.YLength, base_mm, V(bb.XMin, bb.YMin, bb.ZMin))
        if not base.Solids or len(base.Solids) != 1:
            raise RuntimeError("rebuild_heatsink: base-only box produced %d solids" % len(base.Solids))
        named["heatsink"] = base
        return {"footprint_mm2": round(foot_mm2, 1), "n_fins": 0,
                "fin_cross_section_mm2": 0.0, "base_mm": base_mm, "fin_mm": 0.0,
                "total_height_mm": round(base.BoundBox.ZLength, 3),
                "volume_mm3": round(base.Volume, 1)}
    zc = bb.ZMin + 0.55 * bb.ZLength          # inside the fin stack, clear of base+tips
    t = 0.5
    slab = Part.makeBox(bb.XLength + 2, bb.YLength + 2, t,
                        V(bb.XMin - 1, bb.YMin - 1, zc - t / 2))
    fin_slice = hs.common(slab)
    zb = zc - t / 2
    downs = []
    for f in fin_slice.Faces:
        c = f.CenterOfMass
        if abs(c.z - zb) < 1e-3:
            try:
                if f.normalAt(0, 0).z < -0.5:
                    downs.append(f)
            except Exception:
                pass
    fin_area_mm2 = sum(f.Area for f in downs)
    if not downs or not (0.05 * foot_mm2 < fin_area_mm2 < 0.95 * foot_mm2):
        raise RuntimeError("rebuild_heatsink: bad fin cross-section (%d faces, area=%.1f, foot=%.1f)"
                           % (len(downs), fin_area_mm2, foot_mm2))
    fins = Part.makeCompound(downs).extrude(V(0.0, 0.0, fin_mm))
    base = Part.makeBox(bb.XLength, bb.YLength, base_mm, V(bb.XMin, bb.YMin, zb - base_mm))
    newhs = base.fuse(fins).removeSplitter()
    if not newhs.Solids or len(newhs.Solids) != 1:
        raise RuntimeError("rebuild_heatsink: fuse produced %d solids" % len(newhs.Solids))
    named["heatsink"] = newhs
    return {"footprint_mm2": round(foot_mm2, 1), "n_fins": len(downs),
            "fin_cross_section_mm2": round(fin_area_mm2, 1),
            "base_mm": base_mm, "fin_mm": fin_mm,
            "total_height_mm": round(newhs.BoundBox.ZLength, 3),
            "volume_mm3": round(newhs.Volume, 1)}


def map_subsolids_to_regions(assembly_solids, named, order):
    """Return {region: [1-based sub-solid indices]} by matching each assembly
    sub-solid to the original region solid with the same (volume, centroid).
    BooleanFragments preserves solid geometry, so this is exact."""
    originals = []  # (region, centroid, volume)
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
        if best_r is None:  # volume didn't match any original -> nearest centroid
            for r, (ox, oy, oz), ov in originals:
                d = (c.x - ox) ** 2 + (c.y - oy) ** 2 + (c.z - oz) ** 2
                if d < best_d:
                    best_d, best_r = d, r
        region_solids[best_r].append(idx)
    return region_solids


def external_face_indices(assembly):
    """Face indices (1-based) of the CompSolid that belong to exactly one sub-solid
    (= externally exposed). Internal contact faces are shared by two sub-solids."""
    shape = assembly.Shape
    solids = shape.Solids
    # hashCode of the shared TopoDS face is identical in both owning solids
    owner_count = defaultdict(int)
    for s in solids:
        for f in s.Faces:
            owner_count[f.hashCode()] += 1
    ext, internal = [], 0
    for fi, f in enumerate(shape.Faces, 1):
        c = owner_count.get(f.hashCode(), 1)
        if c >= 2:
            internal += 1
        else:
            ext.append(fi)
    # fallback if hashCode failed to detect any interfaces (should not happen)
    if internal == 0 and len(solids) > 1:
        P("WARN: hashCode found no internal faces; falling back to area+centroid")
        key_count = defaultdict(int)

        def key(f):
            c = f.CenterOfMass
            return (round(f.Area, 4), round(c.x, 3), round(c.y, 3), round(c.z, 3))
        for s in solids:
            for f in s.Faces:
                key_count[key(f)] += 1
        ext = [fi for fi, f in enumerate(shape.Faces, 1) if key_count.get(key(f), 1) < 2]
        internal = len(shape.Faces) - len(ext)
    return ext, internal


def select_region_axial_face(assembly, ext_faces, face_owner_solid, solid_region, region, which):
    """Pick the horizontal (normal ~ +/-Z) external face of `region` at the extreme
    Z: which='top' -> max-Z face, which='bottom' -> min-Z face. Purely geometric
    (owning solid + horizontality + Z-extremum) -- NEVER a stable-less FaceN name.
    Returns 1-based face indices (usually one). Fails loudly if none resolve."""
    faces = assembly.Shape.Faces
    cand = []
    for fi in ext_faces:
        f = faces[fi - 1]
        si = face_owner_solid.get(f.hashCode())
        if si is None or solid_region.get(si) != region:
            continue
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if abs(n.z) > 0.9:                       # sign-agnostic: face orientation may point either way
            cand.append((fi, f.CenterOfMass.z))
    if not cand:
        raise RuntimeError("convection: region %r has no horizontal external face (for %r)"
                           % (region, which))
    if which == "top":
        z_sel = max(z for _, z in cand)
    elif which == "bottom":
        z_sel = min(z for _, z in cand)
    else:
        raise RuntimeError("convection: unknown face selector %r (use 'top' or 'bottom')" % which)
    picked = [fi for fi, z in cand if abs(z - z_sel) < 1e-3]
    if not picked:
        raise RuntimeError("convection: no %s face resolved for region %r" % (which, region))
    return picked


def main():
    t0 = time.time()
    config_path = Path(os.environ["THERMAL_SIM_CONFIG"])
    run_root = Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
    case_dir = run_root / "case"
    fem_dir = run_root / "fem"
    post_dir = run_root / "post"
    geom_dir = run_root / "geometry"
    for d in (case_dir, fem_dir, post_dir, geom_dir):
        d.mkdir(parents=True, exist_ok=True)

    config = yaml.safe_load(config_path.read_text())
    case_name = os.environ.get("THERMAL_SIM_CASE_NAME") or config["case"]["name"]
    materials_lib = config["materials"]
    assignments = config["assignments"]
    # FreeCAD's CalculiX writer maps a material to its mesh element-set by
    # femmesh group name via `grp_name.startswith(obj.Name + "_")`
    # (Mod/Fem/femmesh/meshtools.py:get_femmesh_groupdata_sets_by_name). The
    # synthesized groups are "<material>_Volumes", so if one material key is a
    # prefix of another (e.g. "copper" vs "copper_bga_gpu"), the shorter one
    # grabs the wrong group, femelements_count_ok() fails, and the writer falls
    # back to the O(N-solids x N-elements) geometric getNodesBySolid classifier
    # -- a silent multi-hour hang. Reject such names loudly, up front.
    _mnames = list(materials_lib)
    _clash = [(a, b) for a in _mnames for b in _mnames
              if a != b and b.startswith(a + "_")]
    if _clash:
        raise RuntimeError(
            "material name prefix collision(s) %s: no material key may be a prefix "
            "of another (FreeCAD matches mesh groups by 'name_' -> the shorter key "
            "claims the wrong element set and the solver silently falls back to the "
            "O(N) getNodesBySolid classifier). Rename e.g. 'copper' -> 'copper_c110'."
            % ["%s < %s" % (a, b) for a, b in _clash])
    conv_cfg = config["convection"]
    conv_surfaces_cfg = conv_cfg.get("surfaces")
    h_si = parse_k(conv_cfg["coefficient"]) if conv_cfg.get("coefficient") else None
    ambient_k = parse_temp_k(conv_cfg["ambient"])
    mesh_max = parse_len(config["mesh"]["global_size"])
    mesh_min = parse_len(config["mesh"].get("min_size", config["mesh"]["global_size"]))
    src_power = {s["region"]: parse_power_w(s["value"]) for s in config["heat_sources"]}
    src_split = {s["region"]: s.get("split", "volume_weighted") for s in config["heat_sources"]}
    gpu_w_env = os.environ.get("THERMAL_SIM_GPU_W", "").strip()
    if gpu_w_env:
        src_power["gpu_dies"] = float(gpu_w_env)
    thickness = float(os.environ.get("THERMAL_SIM_GRAPHITE_MM", "0") or "0")
    no_fpga = os.environ.get("THERMAL_SIM_NO_FPGA", "").strip().lower() in ("1", "true", "yes")
    drop_env = os.environ.get("THERMAL_SIM_DROP", "").strip()
    drop_regions = [r.strip() for r in drop_env.split(",") if r.strip()]
    base_mm = os.environ.get("THERMAL_SIM_BASE_MM", "").strip()
    fin_mm = os.environ.get("THERMAL_SIM_FIN_MM", "").strip()
    base_mm = float(base_mm) if base_mm else None
    fin_mm = float(fin_mm) if fin_mm else None
    prepare_only = os.environ.get("THERMAL_SIM_PREPARE_ONLY", "").strip().lower() in ("1", "true", "yes")
    # regions whose externally-exposed faces convect to air (default: all). The
    # user's model: ONLY the PCB and heatsink see ambient; every other exposed
    # surface (die/filler/substrate/bga edges) is adiabatic.
    # regions whose externally-exposed faces convect to air. With the per-surface
    # `surfaces:` schema this is the set of regions carrying a FILM (for the energy
    # gate); otherwise it falls back to the legacy single-coefficient `regions:` list.
    if conv_surfaces_cfg:
        convect_regions = sorted({s["region"] for s in conv_surfaces_cfg})
    else:
        convect_regions = conv_cfg.get("regions")

    P("=== %s : graphite=%.4f mm  GPU=%.1f W  FPGA=%s  (FEM workbench) ===" %
      (case_name, thickness, src_power.get("gpu_dies", 0.0),
       "REMOVED" if no_fpga else "ignored"))

    # ---- geometry ----
    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)
    if no_fpga:
        removed = [r for r in list(named) if r.startswith("fpga")]
        for r in removed:
            del named[r]
        P("NO FPGA: removed regions %s" % removed)
    if drop_regions:
        dropped = [r for r in drop_regions if r in named]
        for r in dropped:
            del named[r]
        P("DROPPED regions %s" % dropped)
    hs_dims = None
    if base_mm is not None or fin_mm is not None:
        b = base_mm if base_mm is not None else 6.0
        f = fin_mm if fin_mm is not None else 21.0
        hs_dims = rebuild_heatsink(named, b, f)
        P("HEATSINK rebuilt: base=%g mm + fins=%g mm = %.3f mm total, %d fins, vol=%.1f mm^3" %
          (hs_dims["base_mm"], hs_dims["fin_mm"], hs_dims["total_height_mm"],
           hs_dims["n_fins"], hs_dims["volume_mm3"]))
    z_gpu_top = max(named[r].BoundBox.ZMax for r in GPU_REGIONS if r in named)
    if thickness > 1e-9:
        z_b, z_t = flat_graphite_box(named, thickness, z_gpu_top)
        dz = move_heatsink_base_to(named, z_t)
        P("FLAT graphite Z[%.4f, %.4f] (%.3f mm); heatsink dz=%+.4f" % (z_b, z_t, thickness, dz))
    else:
        del named["graphite"]
        dz = move_heatsink_base_to(named, z_gpu_top)
        P("NO graphite: heatsink seated on GPU top, dz=%+.4f" % dz)
    order = [r for r in PRIORITY if r in named]
    graphite_present = "graphite" in order

    # ---- one doc: named Part::Features + Boolean Fragments (CompSolid) ----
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
    for r in order:                       # keep the named parts as the visible, toggleable bodies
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
    P("faces: %d external, %d internal (conduction interfaces)" %
      (len(ext_faces), n_internal))

    # Map each external face -> owning region (external faces belong to exactly one
    # sub-solid), so convection can be restricted to chosen regions.
    solid_region = {}
    for r, idxs in region_solids.items():
        for si in idxs:
            solid_region[si] = r
    face_owner_solid = {}
    for si, s in enumerate(assembly.Shape.Solids, 1):
        for f in s.Faces:
            face_owner_solid.setdefault(f.hashCode(), si)  # external faces: unique owner
    if convect_regions:
        conv_faces = []
        for fi in ext_faces:
            si = face_owner_solid.get(assembly.Shape.Faces[fi - 1].hashCode())
            if si is not None and solid_region.get(si) in convect_regions:
                conv_faces.append(fi)
        convect_solid_idxs = set(i for i, r in solid_region.items() if r in convect_regions)
        P("CONVECTION restricted to regions %s: %d of %d external faces convect (rest adiabatic)" %
          (convect_regions, len(conv_faces), len(ext_faces)))
    else:
        conv_faces = list(ext_faces)
        convect_solid_idxs = set(solid_region)
        P("CONVECTION on ALL %d external faces" % len(conv_faces))

    # ---- FEM analysis + solver (pure heat transfer, steady state) ----
    analysis = ObjectsFem.makeAnalysis(doc, "SteadyStateThermal")
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc, "CalculiX")
    solver.AnalysisType = "thermomech"
    solver.ThermoMechType = "pure heat transfer"
    solver.ThermoMechSteadyState = True
    solver.GeometricalNonlinearity = "linear"
    solver.MaterialNonlinearity = "linear"
    solver.ModelSpace = "3D"
    analysis.addObject(solver)

    # ---- one MaterialSolid per config material, references = sub-solids ----
    matkey_regions = defaultdict(list)
    for r in order:
        matkey_regions[assignments[r]].append(r)
    graphite_mat_name = None
    mat_solid_groups = []  # (material_object_name, [solid indices]) for synth mesh groups
    for matkey, regions in matkey_regions.items():
        mat = materials_lib[matkey]
        k_ip = parse_k(mat["conductivity"])
        fm = ObjectsFem.makeMaterialSolid(doc, matkey)
        md = dict(fm.Material)
        md.update(DUMMY_MECH)
        md["Name"] = matkey
        md["ThermalConductivity"] = "%.6g W/m/K" % k_ip
        fm.Material = md
        refs = []
        solid_idxs = []
        for r in regions:
            for si in region_solids[r]:
                refs.append((assembly, "Solid%d" % si))
                solid_idxs.append(si)
        fm.References = refs
        mat_solid_groups.append((fm.Name, solid_idxs))
        if mat.get("type") == "orthotropic":
            k_tp = parse_k(mat["conductivity_through_plane"])
            fm.Label = "%s [kx=ky=%g, kz=%g W/mK]" % (matkey, k_ip, k_tp)
            graphite_mat_name = fm.Name
            P("MATERIAL %-16s k_inplane=%g kz(patched)=%g regions=%s solids=%d" %
              (matkey, k_ip, k_tp, regions, len(refs)))
        else:
            fm.Label = "%s [k=%g W/mK]" % (matkey, k_ip)
            P("MATERIAL %-16s k=%g regions=%s solids=%d" % (matkey, k_ip, regions, len(refs)))
        analysis.addObject(fm)

    # ---- GPU body heat source (Total Power) on the die sub-solids ----
    # NOTE: FreeCAD's "Total Power" mode writes heat_i = TotalPower / volume_i for EACH
    # referenced sub-solid independently. Referencing all N dies from a single source
    # therefore dissipates N x TotalPower in total. Emit one source per die sub-solid,
    # volume-weighted, so the summed dissipation equals `power` exactly (uniform flux).
    for region, power in src_power.items():
        idxs = region_solids.get(region, [])
        if not idxs:
            continue
        solid_vol = {i: assembly.Shape.Solids[i - 1].Volume for i in idxs}
        v_total = sum(solid_vol.values())
        mode = src_split.get(region, "volume_weighted")
        for i in idxs:
            p_i = power / len(idxs) if mode == "equal" else power * solid_vol[i] / v_total
            bhs = ObjectsFem.makeConstraintBodyHeatSource(doc, "%s_src" % region)
            bhs.Mode = "Total Power"
            bhs.TotalPower = App.Units.Quantity("%.10g W" % p_i)
            bhs.References = [(assembly, ("Solid%d" % i,))]
            analysis.addObject(bhs)
        P("BODY HEAT %s: %.4f W total (%s split) over %d die sub-solids "
          "(Vtot=%.4g mm^3)" % (region, power, mode, len(idxs), v_total))

    # ---- convection FILM constraints ----
    # Per-surface schema (`convection.surfaces`): each entry pins ONE region's
    # extreme-Z horizontal external face (top=max-Z, bottom=min-Z) and gets its own
    # film coefficient; every other external face stays adiabatic. Falls back to the
    # legacy single-coefficient "all external faces of convect_regions" behaviour.
    conv_report = []
    if conv_surfaces_cfg:
        film_faces_all = []
        for surf in conv_surfaces_cfg:
            region, which = surf["region"], surf["face"]
            h = parse_k(surf["coefficient"])
            picked = select_region_axial_face(
                assembly, ext_faces, face_owner_solid, solid_region, region, which)
            cname = surf.get("name", "conv_%s_%s" % (region, which))
            conv = ObjectsFem.makeConstraintHeatflux(doc, cname)
            conv.ConstraintType = "Convection"
            conv.AmbientTemp = App.Units.Quantity("%.5f K" % ambient_k)
            conv.FilmCoef = App.Units.Quantity("%.6g W/m^2/K" % h)
            conv.References = [(assembly, tuple("Face%d" % fi for fi in picked))]
            analysis.addObject(conv)
            area_mm2 = sum(assembly.Shape.Faces[fi - 1].Area for fi in picked)
            film_faces_all += picked
            conv_report.append({"name": cname, "region": region, "face": which,
                                "h_W_m2K": h, "faces": picked, "area_mm2": round(area_mm2, 3)})
            P("CONVECTION[%s] region=%s face=%s h=%g W/m^2K ambient=%.2fK -> faces=%s area=%.1f mm^2" %
              (cname, region, which, h, ambient_k, picked, area_mm2))
        conv_faces = film_faces_all
    else:
        conv = ObjectsFem.makeConstraintHeatflux(doc, "Convection")
        conv.ConstraintType = "Convection"
        conv.AmbientTemp = App.Units.Quantity("%.5f K" % ambient_k)
        conv.FilmCoef = App.Units.Quantity("%.6g W/m^2/K" % h_si)
        conv.References = [(assembly, tuple("Face%d" % fi for fi in conv_faces))]
        analysis.addObject(conv)
        conv_report.append({"name": "Convection", "region": convect_regions or "ALL",
                            "face": "all_external", "h_W_m2K": h_si, "faces": conv_faces})
        P("CONVECTION h=%g W/m^2K ambient=%.2fK on %d faces (regions=%s)" %
          (h_si, ambient_k, len(conv_faces), convect_regions or "ALL"))

    # ---- initial temperature ----
    it = ObjectsFem.makeConstraintInitialTemperature(doc, "InitialTemperature")
    it.initialTemperature = App.Units.Quantity("%.5f K" % ambient_k)
    analysis.addObject(it)

    # ---- mesh the CompSolid (1st order) ----
    femmesh = ObjectsFem.makeMeshGmsh(doc, "thermal")
    femmesh.Shape = assembly
    femmesh.ElementOrder = "1st"
    femmesh.CharacteristicLengthMax = mesh_max
    femmesh.CharacteristicLengthMin = mesh_min
    analysis.addObject(femmesh)
    from femmesh.gmshtools import GmshTools
    GmshTools(femmesh).create_mesh()
    fmesh = femmesh.FemMesh
    if fmesh.NodeCount == 0 or fmesh.VolumeCount == 0:
        raise RuntimeError("empty mesh")

    # Gmsh tags per-solid "SolidN" volume groups for free. Union them into one
    # <material>_Volumes group per material so CcxTools' fast group-name path
    # assigns element sets instantly (no O(N) per-solid geometric node search).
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
    # element ids that convect (parent solid is in a convecting region) -- used by the
    # energy-balance gate so it sums h*A*dT ONLY over facets that actually have *FILM.
    convect_eids = set()
    for si in convect_solid_idxs:
        convect_eids.update(solidgrp.get("Solid%d" % si, []))
    P("MESH nodes=%d volumes=%d ; %d material volume groups synthesized (cover %d/%d) ; "
      "%d convecting elements" %
      (fmesh.NodeCount, fmesh.VolumeCount, len(mat_solid_groups), covered, fmesh.VolumeCount,
       len(convect_eids)))
    doc.recompute()

    geom_fcstd = run_root / (case_name + ".FCStd")
    doc.saveAs(str(geom_fcstd))
    P("FCStd (pre-solve checkpoint) ->", geom_fcstd.name)

    if prepare_only:
        prep = {
            "case": case_name,
            "status": "prepared_not_solved",
            "method": "fem_workbench_booleanfragments_compsolid_ccxtools_pure_heat_transfer_steady",
            "graphite_mm": thickness,
            "graphite_present": graphite_present,
            "fpga": "removed" if no_fpga else "present_passive",
            "heatsink": hs_dims,
            "gpu_power_W": src_power.get("gpu_dies", 0.0),
            "gpu_source_solids": len(region_solids.get("gpu_dies", [])),
            "solver": {"AnalysisType": "thermomech", "ThermoMechType": "pure heat transfer",
                       "ThermoMechSteadyState": True},
            "mesh": {"nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                     "global_size_mm": mesh_max, "min_size_mm": mesh_min, "order": "1st"},
            "materials": {matkey: {"k_WmK": parse_k(materials_lib[matkey]["conductivity"]),
                                   "regions": regs}
                          for matkey, regs in matkey_regions.items()},
            "convection": {"ambient_K": ambient_k,
                           "surfaces": conv_report,
                           "convecting_faces": len(conv_faces),
                           "external_faces_total": len(ext_faces)},
            "assembly": {"sub_solids": len(asolids), "material_coverage_ok": mapped == len(asolids)},
            "files": {"fcstd": geom_fcstd.name},
            "runtime_s": round(time.time() - t0, 1),
        }
        man_path = fem_dir / (case_name + "_prepare_manifest.json")
        man_path.write_text(json.dumps(prep, indent=2))
        (run_root / "build.log").write_text("\n".join(LOG) + "\n")
        P("PREPARE-ONLY: setup complete, NOT solved. manifest -> %s" % man_path.name)
        print(json.dumps({"status": "prepared_not_solved", "case": case_name,
                          "nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                          "sub_solids": len(asolids),
                          "material_coverage_ok": mapped == len(asolids)}), flush=True)
        return

    # ---- write .inp via CcxTools (custom fast mesh-set getter), patch graphite ORTHO, solve ----
    from femtools import ccxtools
    fea = ccxtools.FemToolsCcx(analysis, solver, test_mode=False)
    fea.update_objects()
    fea.setup_working_dir(str(case_dir))
    fea.setup_ccx()
    problems = fea.check_prerequisites()
    if problems:
        raise RuntimeError("FEM prerequisites failed: %s" % problems)
    fea.purge_results()

    # CcxTools' stock body-heat and convection resolvers rebuild a full 1.4M-element
    # bit-pattern table per solid / per face (hours for 2729 convection faces). Inject
    # the sets directly: die element IDs from the SolidN groups, and convection film
    # faces via the C++ getccxVolumesByFace (both already computed / near-instant).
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

        def get_constraints_heatflux_faces(self):
            # Per-surface schema: each convection constraint references its OWN CAD
            # face(s). Resolve them exactly with getccxVolumesByFace (only a couple of
            # faces -> cheap) so each film gets ONLY its facets at its OWN coefficient.
            # The fast whole-boundary pass below is the legacy single-coefficient path.
            if conv_surfaces_cfg:
                for femobj in self.member.cons_heatflux:
                    obj = femobj["Object"]
                    elems = []
                    for o, subs in obj.References:
                        for sub in subs:
                            elems += list(self.femmesh.getccxVolumesByFace(o.Shape.getElement(sub)))
                    femobj["HeatFluxFaces"] = [((obj, (obj.Name,)), elems, True)]
                    P("CONVECTION[%s] film facets=%d (exact CAD faces)" % (obj.Name, len(elems)))
                return
            # Convection covers the externally-exposed faces of the CONVECTING regions
            # only. Rather than resolve CAD faces one-by-one (getccxVolumesByFace is
            # O(mesh) PER face), find every boundary tet-face in one O(4N) pass: a
            # triangular face shared by exactly one tetrahedron is on the mesh boundary.
            # CalculiX C3D4 face-number convention (verified against FreeCAD
            # getccxVolumesByFace): sorted local nodes (0,1,2)->F1, (0,1,3)->F2,
            # (0,2,3)->F3, (1,2,3)->F4. A boundary facet convects iff its parent element
            # belongs to a convecting region (convect_eids); otherwise it is adiabatic.
            fmesh = self.femmesh
            seen = {}
            gen = fmesh.getElementNodes
            for e in fmesh.Volumes:
                nd = gen(e)
                if len(nd) != 4:
                    continue
                a, b, c, d = nd
                for key, fno in ((tuple(sorted((a, b, c))), 1),
                                 (tuple(sorted((a, b, d))), 2),
                                 (tuple(sorted((a, c, d))), 3),
                                 (tuple(sorted((b, c, d))), 4)):
                    if key in seen:
                        seen[key] = None            # shared -> interior
                    else:
                        seen[key] = (e, fno)
            surf = [v for v in seen.values() if v is not None]
            n_total = len(surf)
            if convect_regions:
                surf = [(e, fno) for (e, fno) in surf if e in convect_eids]
            for femobj in self.member.cons_heatflux:
                obj = femobj["Object"]
                femobj["HeatFluxFaces"] = [((obj, (obj.Name,)), surf, True)]
            P("CONVECTION film faces (mesh boundary) = %d of %d (regions=%s)" %
              (len(surf), n_total, convect_regions or "ALL"))

    mdg = FastGetter(analysis, solver, femmesh, membertools.AnalysisMember(analysis))
    mdg.get_mesh_sets()
    writer = iw.FemInputWriterCcx(analysis, solver, femmesh, mdg.member,
                                  fea.working_dir, mdg.mat_geo_sets)
    fea.inp_file_name = writer.write_solver_input()
    inp_path = Path(fea.inp_file_name)
    P("workbench wrote deck ->", inp_path.name)

    if graphite_present and graphite_mat_name:
        k_ip = parse_k(materials_lib[assignments["graphite"]]["conductivity"])
        k_tp = parse_k(materials_lib[assignments["graphite"]]["conductivity_through_plane"])
        txt = inp_path.read_text()
        # scope to the graphite material block, swap its isotropic conductivity card
        pat = re.compile(r"(\*MATERIAL,\s*NAME=" + re.escape(graphite_mat_name) +
                         r".*?)\*CONDUCTIVITY\s*\n[^\n*]+\n", re.DOTALL | re.IGNORECASE)
        new_card = "*CONDUCTIVITY,TYPE=ORTHO\n%.6g,%.6g,%.6g\n" % (k_ip, k_ip, k_tp)
        txt2, n = pat.subn(lambda m: m.group(1) + new_card, txt, count=1)
        if n != 1:
            raise RuntimeError("failed to patch graphite ORTHO card (matches=%d)" % n)
        inp_path.write_text(txt2)
        P("patched graphite -> *CONDUCTIVITY,TYPE=ORTHO %g,%g,%g" % (k_ip, k_ip, k_tp))

    P("running CalculiX (ccx) on the workbench deck ...")
    fea.ccx_run()
    frd = inp_path.with_suffix(".frd")
    if not frd.exists() or frd.stat().st_size == 0:
        raise RuntimeError("ccx produced no frd (%s)" % frd)
    P("ccx done -> %s" % frd.name)

    # ---- temperatures (Kelvin) from the frd ----
    from frd_to_vtu import parse_frd, write_vtu
    frd_nodes, frd_elems, frd_temps = parse_frd(str(frd))
    if not frd_temps:
        raise RuntimeError("no nodal temperatures parsed from frd")
    tmin_c = min(frd_temps.values()) - 273.15
    tmax_c = max(frd_temps.values()) - 273.15
    P("RESULT Tmin=%.4f C  Tmax=%.4f C" % (tmin_c, tmax_c))

    zs = [v[2] for v in frd_nodes.values()]
    hs_top_z, pcb_bot_z = max(zs), min(zs)

    def plane_stats(z_target, tol=0.20):
        vals = [frd_temps[nid] - 273.15 for nid, v in frd_nodes.items()
                if abs(v[2] - z_target) < tol and nid in frd_temps]
        if not vals:
            return None
        return {"z_mm": z_target, "n": len(vals), "mean_C": sum(vals) / len(vals),
                "max_C": max(vals), "min_C": min(vals)}
    sensors = {"heatsink_top": plane_stats(hs_top_z), "pcb_bottom": plane_stats(pcb_bot_z)}
    for nm, st in sensors.items():
        P("SENSOR %-13s z=%.3f n=%d mean=%.4f C max=%.4f C" %
          (nm, st["z_mm"], st["n"], st["mean_C"], st["max_C"]))

    hot_nid = max(frd_temps, key=frd_temps.get)
    hx, hy, hz = frd_nodes[hot_nid]
    P("HOTSPOT %.4f C at (%.2f,%.2f,%.2f)" % (tmax_c, hx, hy, hz))

    # ---- GPU junction temperature over the ACTUAL die elements (the key output) ----
    die_eids = set()
    for si in region_solids.get("gpu_dies", []):
        die_eids.update(solidgrp.get("Solid%d" % si, []))
    die_nodes = set()
    for eid in die_eids:
        nn = frd_elems.get(eid)
        if nn:
            die_nodes.update(nn)
    dvals = [(nid, frd_temps[nid]) for nid in die_nodes if nid in frd_temps]
    if not dvals:
        raise RuntimeError("no die nodes found for junction probe")
    jhot_nid = max(dvals, key=lambda kv: kv[1])[0]
    jx, jy, jz = frd_nodes[jhot_nid]
    jt = [t - 273.15 for _, t in dvals]
    junction = {"Tmax_C": max(jt), "Tmin_C": min(jt), "Tmean_C": sum(jt) / len(jt),
                "n_die_nodes": len(jt), "hot_node_mm": [jx, jy, jz]}
    P("JUNCTION dies: Tmax=%.4f Tmean=%.4f Tmin=%.4f C over %d die nodes" %
      (junction["Tmax_C"], junction["Tmean_C"], junction["Tmin_C"], len(jt)))

    # ---- probes (nearest node to targets), embedded as markers ----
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
    CENTER_Y_OFFSET = -14.0
    probe_defs = [
        ("gpu_junction_max", jx, jy, jz),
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
        P("PROBE %-24s node(%.2f,%.2f,%.2f) d=%.2fmm T=%.4f C" %
          (nm, pr["node_mm"][0], pr["node_mm"][1], pr["node_mm"][2], pr["dist_mm"], pr["T_C"]))
    for nm, px, py, pz in probe_defs:
        pr = probes[nm]
        mk = doc.addObject("Part::Feature", "PROBE_" + nm)
        mk.Label = "PROBE %s %.2fC" % (nm, pr["T_C"])
        mk.Shape = Part.makeSphere(3.0, V(px, py, pz))
        mk.addProperty("App::PropertyFloat", "Temperature_C", "Probe").Temperature_C = pr["T_C"]
        mk.addProperty("App::PropertyVector", "ProbeTarget_mm", "Probe").ProbeTarget_mm = V(px, py, pz)
        mk.addProperty("App::PropertyVector", "NearestNode_mm", "Probe").NearestNode_mm = V(*pr["node_mm"])
        mk.addProperty("App::PropertyString", "ProbeName", "Probe").ProbeName = nm

    # ---- energy-balance gate: convection is the only sink, so at steady state
    #      sum(h*A*(T-Tamb)) over the CONVECTING boundary facets must equal applied
    #      power. Only facets whose parent element is in a convecting region carry a
    #      *FILM in the deck; all other exposed facets are adiabatic. ----
    face_count = {}
    tet = {}
    for eid, nn in frd_elems.items():
        if len(nn) != 4:
            continue
        tet[eid] = nn
        for miss in range(4):
            tri = tuple(sorted(nn[k] for k in range(4) if k != miss))
            face_count[tri] = face_count.get(tri, 0) + 1
    q_out = 0.0
    n_bfacet = 0        # convecting boundary facets
    n_bfacet_adiab = 0  # exposed-but-adiabatic boundary facets
    seen = set()
    restrict = bool(convect_regions)
    # Per-surface energy accounting: each convecting region carries ONE film face at
    # its own h, on its extreme-Z horizontal plane. Map convecting element -> region
    # and region -> (h, which, z_plane) so q_out sums h*A*dT with the correct h and
    # only over the actual film facets (not every exposed facet of the region).
    per_surface = bool(conv_surfaces_cfg)
    eid_region = {}
    region_film = {}
    if per_surface:
        for r in convect_regions:
            for si in region_solids.get(r, []):
                for e in solidgrp.get("Solid%d" % si, []):
                    eid_region[e] = r
        for s in conv_report:
            z_t = sum(assembly.Shape.Faces[fi - 1].CenterOfMass.z for fi in s["faces"]) / len(s["faces"])
            region_film[s["region"]] = (s["h_W_m2K"], s["face"], z_t)
    for eid, nn in tet.items():
        for miss in range(4):
            tri_nodes = [nn[k] for k in range(4) if k != miss]
            tri = tuple(sorted(tri_nodes))
            if face_count.get(tri, 0) != 1 or tri in seen:
                continue
            seen.add(tri)
            p0, p1, p2 = (V(*frd_nodes[t]) for t in tri_nodes)
            if per_surface:
                film = region_film.get(eid_region.get(eid))
                if film is None:
                    n_bfacet_adiab += 1
                    continue
                h_f, _which, z_t = film
                nrm = (p1 - p0).cross(p2 - p0)
                nl = nrm.Length
                zc = (p0.z + p1.z + p2.z) / 3.0
                if nl < 1e-12 or abs(nrm.z) / nl < 0.9 or abs(zc - z_t) > 1e-2:
                    n_bfacet_adiab += 1     # exposed facet of a convecting region, but not the film plane
                    continue
                area_m2 = 0.5 * nl * 1e-6
                tf = sum(frd_temps[t] for t in tri) / 3.0
                q_out += h_f * area_m2 * (tf - ambient_k)
                n_bfacet += 1
                continue
            convects = (not restrict) or (eid in convect_eids)
            if not convects:
                n_bfacet_adiab += 1
                continue
            area_m2 = 0.5 * (p1 - p0).cross(p2 - p0).Length * 1e-6
            tf = sum(frd_temps[t] for t in tri) / 3.0
            q_out += h_si * area_m2 * (tf - ambient_k)
            n_bfacet += 1
    total_power = sum(src_power.values())
    rel_err = (q_out - total_power) / total_power if total_power else None
    all_finite = all(t == t and abs(t) < 1e6 for t in frd_temps.values())
    gate = {
        "total_applied_power_W": total_power,
        "convective_heat_out_W": q_out,
        "energy_balance_rel_err": rel_err,
        "finite_temperatures": bool(all_finite),
        "material_coverage": mapped == len(asolids),
        "convection_paths": len(conv_faces) > 0,
        "convection_regions": convect_regions or "ALL",
        "convecting_boundary_facets": n_bfacet,
        "adiabatic_boundary_facets": n_bfacet_adiab,
        "n_result_nodes": len(frd_temps),
        "no_fixed_temperature_sink": True,
    }
    P("GATE:", json.dumps(gate))

    vtu_path = post_dir / (case_name + "_temperature.vtu")
    try:
        npts, ncells = write_vtu(str(vtu_path), frd_nodes, frd_elems, frd_temps)
        P("VTU points=%d cells=%d -> %s" % (npts, ncells, vtu_path.name))
    except Exception as e:
        P("VTU export failed:", repr(e))

    doc.recompute()
    doc.save()
    P("FCStd (final, with probes) ->", geom_fcstd.name)

    manifest = {
        "case": case_name,
        "method": "fem_workbench_booleanfragments_compsolid_ccxtools_pure_heat_transfer_steady",
        "graphite_mm": thickness,
        "graphite_present": graphite_present,
        "fpga_heat": 0.0,
        "gpu_power_W": src_power.get("gpu_dies", 0.0),
        "solver": {"AnalysisType": "thermomech", "ThermoMechType": "pure heat transfer",
                   "ThermoMechSteadyState": True},
        "mesh": {"nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                 "global_size_mm": mesh_max, "min_size_mm": mesh_min, "order": "1st"},
        "materials": {matkey: {"k_inplane_WmK": parse_k(materials_lib[matkey]["conductivity"]),
                               "k_through_WmK": parse_k(materials_lib[matkey]["conductivity_through_plane"])
                               if materials_lib[matkey].get("type") == "orthotropic" else
                               parse_k(materials_lib[matkey]["conductivity"]),
                               "regions": regs}
                      for matkey, regs in matkey_regions.items()},
        "convection": {"ambient_K": ambient_k,
                       "surfaces": conv_report,
                       "convecting_faces": len(conv_faces),
                       "external_faces_total": len(ext_faces)},
        "heatsink": hs_dims,
        "fpga": "removed" if no_fpga else "present_passive",
        "dropped_regions": drop_regions,
        "sensors": sensors,
        "probes": probes,
        "junction": junction,
        "hotspot": {"T_C": tmax_c, "xyz_mm": [hx, hy, hz]},
        "temperature_C": {"min": tmin_c, "max": tmax_c},
        "gate": gate,
        "files": {"fcstd": geom_fcstd.name, "inp": "case/thermal.inp",
                  "frd": "case/thermal.frd", "vtu": "post/" + vtu_path.name},
        "runtime_s": round(time.time() - t0, 1),
    }
    man_path = fem_dir / (case_name + "_manifest.json")
    man_path.write_text(json.dumps(manifest, indent=2))
    (run_root / "build.log").write_text("\n".join(LOG) + "\n")
    print(json.dumps({"status": "ok", "case": case_name, "graphite_mm": thickness,
                      "gpu_power_W": src_power.get("gpu_dies", 0.0),
                      "nodes": fmesh.NodeCount, "volumes": fmesh.VolumeCount,
                      "junction_Tmax_C": junction["Tmax_C"], "Tmax_C": tmax_c,
                      "energy_balance_rel_err": rel_err, "q_out_W": q_out}), flush=True)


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
