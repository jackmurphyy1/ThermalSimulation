"""Add thermal materials to a per-case geometry FCStd (headless, FreeCADCmd).

Two deliverables the user requires on every FreeCAD model:
  (1) PER-PART thermal conductivities as visible custom properties
      -- ThermalConductivity_x_WmK / _y_ / _z_ (orthotropic-aware), ThermalModel,
         MaterialName -- exactly the scheme already on the source FCStd solids.
  (2) ASSIGNED MATERIALS IN THE FEM WORKBENCH -- a Fem::FemAnalysis container with
      one App::MaterialObjectPython (makeMaterialSolid) per region, its Thermal
      conductivity set and its References bound to that region's solid(s).

Region -> material mapping + k values come straight from the case YAML (single
source of truth), so this stays in sync with the CalculiX deck.

Run:  THERMAL_SIM_MAT_MAIN=1 THERMAL_SIM_MAT_FCSTD=<geom>.FCStd \
      THERMAL_SIM_CONFIG=configs/...yaml  FreeCADCmd scripts/add_fem_materials.py
or import enhance() from the build script.
"""
import os
import re
import sys
from pathlib import Path

import FreeCAD as App
import ObjectsFem
import yaml

FRIENDLY = {
    "fr4_effective": "FR4 (effective, Cu planes)",
    "copper_bga_gpu": "Effective BGA plate GPU (solder+air, area-derated)",
    "copper_bga_fpga": "Effective BGA plate FPGA (solder+air, area-derated)",
    "ceramic_alumina": "Alumina ceramic substrate",
    "silicon": "Silicon die",
    "stainless_steel": "Stainless steel stiffener ring",
    "tim_cr910": "Laird TFlex CR910 gap filler",
    "fpga_filler": "FPGA gap filler",
    "graphite_pgs": "Pyrolytic Graphite Sheet (PGS)",
    "aluminium": "Aluminium 6063",
}


def _num(text):
    return float(re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", text).group(0))


def kvals(mat):
    """(kx, ky, kz, model) from a config material entry (W/mK)."""
    k = _num(mat["conductivity"])
    if mat.get("type") == "orthotropic":
        return k, k, _num(mat["conductivity_through_plane"]), "orthotropic"
    return k, k, k, "isotropic"


def _set_prop(o, name, val, typ="App::PropertyFloat", group="Thermal"):
    if name not in o.PropertiesList:
        o.addProperty(typ, name, group, "thermal property (thermal-sim)")
    setattr(o, name, val)


def enhance(fcstd_path, config_path):
    """Add per-part thermal props + a FEM analysis with per-region MaterialSolids.
    Idempotent: re-running updates values / reuses the analysis. Returns a summary."""
    cfg = yaml.safe_load(Path(config_path).read_text())
    assign = cfg["assignments"]
    matlib = cfg["materials"]

    doc = App.openDocument(str(fcstd_path))
    objs = {o.Label: o for o in doc.Objects if o.TypeId == "Part::Feature"}

    analysis = next((o for o in doc.Objects if o.TypeId == "Fem::FemAnalysis"), None)
    if analysis is None:
        analysis = ObjectsFem.makeAnalysis(doc, "ThermalMaterials")

    existing_mats = {o.Name: o for o in doc.Objects if o.TypeId == "App::MaterialObjectPython"}
    done = []
    for region, matkey in assign.items():
        o = objs.get(region)
        if o is None:
            continue
        mat = matlib[matkey]
        kx, ky, kz, model = kvals(mat)
        friendly = FRIENDLY.get(matkey, matkey)

        _set_prop(o, "MaterialName", friendly, "App::PropertyString")
        _set_prop(o, "ThermalModel", model, "App::PropertyString")
        _set_prop(o, "ThermalConductivity_x_WmK", kx)
        _set_prop(o, "ThermalConductivity_y_WmK", ky)
        _set_prop(o, "ThermalConductivity_z_WmK", kz)

        mname = "MAT_%s" % region
        fm = existing_mats.get(mname) or ObjectsFem.makeMaterialSolid(doc, mname)
        md = dict(fm.Material)
        md["Name"] = friendly
        md["ThermalConductivity"] = "%g W/m/K" % kx        # in-plane (=iso k)
        fm.Material = md
        if model == "orthotropic":
            fm.Label = "%s [kx=%g ky=%g kz=%g W/mK]" % (friendly, kx, ky, kz)
        else:
            fm.Label = "%s [k=%g W/mK]" % (friendly, kx)
        nsol = len(o.Shape.Solids)
        fm.References = [(o, "Solid%d" % (i + 1)) for i in range(nsol)] if nsol else [(o, "")]
        if fm not in analysis.Group:
            analysis.addObject(fm)
        done.append((region, matkey, kx, ky, kz, model, nsol))

    doc.recompute()
    doc.save()
    name = doc.Name
    App.closeDocument(name)
    return done


def main():
    fcstd = os.environ["THERMAL_SIM_MAT_FCSTD"]
    config = os.environ["THERMAL_SIM_CONFIG"]
    done = enhance(fcstd, config)
    print("enhanced:", fcstd)
    for region, matkey, kx, ky, kz, model, nsol in done:
        print("  %-14s %-16s %-11s kx/ky/kz=%g/%g/%g  solids=%d"
              % (region, matkey, model, kx, ky, kz, nsol))
    print("regions assigned:", len(done))


if os.environ.get("THERMAL_SIM_MAT_MAIN") == "1":
    main()
    sys.stdout.flush()
    sys.exit(0)
