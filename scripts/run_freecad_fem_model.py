"""Embed a full FreeCAD FEM thermal model into an ``.FCStd`` document.

This complements the modular deck-based workflow (FreeCAD geometry -> Gmsh mesh
-> CalculiX deck). That path writes materials and boundary conditions straight
into a CalculiX ``.inp`` file and never stores them in the FreeCAD document, so
opening the geometry ``.FCStd`` in FreeCAD shows only shapes. This script builds
a native FreeCAD FEM ``Analysis`` -- mesh, materials, heat source, prescribed
temperature and a CalculiX solver object -- so the whole model is visible and
runnable inside FreeCAD's FEM workbench, matching the PDF tutorial.

Run it with FreeCAD's bundled interpreter, for example::

    THERMAL_SIM_CONFIG=configs/benchmark_two_block.yaml \\
        THERMAL_SIM_OUTPUT_DIR=runs/benchmark_two_block/fem \\
        /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \\
        scripts/run_freecad_fem_model.py

Paths are passed through environment variables because FreeCADCmd treats any
existing file path on its command line as a document to open.

Every FreeCAD FEM API used here was verified against the installed build
(FreeCAD 1.1.1) before use, per the project's "never invent FreeCAD APIs" rule.
Geometry sub-elements (which solid, which face) are resolved with geometric
selectors -- owning solid, surface normal, coordinate extrema -- and the script
fails loudly when a selector is ambiguous, rather than trusting ``Face5``-style
indices.

Steady-state heat conduction in FreeCAD's CalculiX toolchain is expressed as a
steady-state thermo-mechanical analysis with the ``pure heat transfer`` sub-type
(``AnalysisType = 'thermomech'``, ``ThermoMechSteadyState = True``,
``ThermoMechType = 'pure heat transfer'``). That writes a CalculiX
``*HEAT TRANSFER, STEADY STATE`` step: a temperature-only solve that needs only
thermal conductivity and has no mechanical degrees of freedom (so no rigid-body
singularity). This matches the PDF's instruction to "select pure thermal or
uncoupled thermal operation where available".

The two solids meet at a coincident interface. The geometry is built with a
boolean general-fuse so that interface becomes shared topology; Gmsh then
produces a conformal mesh (shared nodes across the interface) and heat conducts
across it natively, with no tie constraint required. FreeCAD's CalculiX toolset
does not expose a thermal gap conductance, so the finite 0.2 K/W contact
resistance (and its ~2 K temperature jump) is represented only by the deck-based
writer; the embedded GUI model assumes perfect interface contact. This is called
out in the printed summary.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

try:  # FreeCAD is only available under its own interpreter; guard so the pure
    # helper functions below can be imported and unit-tested without it.
    import FreeCAD as App
    import Part
    import ObjectsFem
except ImportError:  # pragma: no cover - exercised only outside FreeCAD
    App = None
    Part = None
    ObjectsFem = None


_NUMBER = re.compile(r"[+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?")
_LENGTH = re.compile(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµ]*)\s*$")
_LENGTH_TO_MM = {"": 1.0, "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "µm": 1e-3}


def parse_length_mm(text: str) -> float:
    match = _LENGTH.match(text)
    if match is None:
        raise ValueError(f"cannot parse length {text!r}")
    unit = match.group(2)
    if unit not in _LENGTH_TO_MM:
        raise ValueError(f"unsupported length unit {unit!r} in {text!r}")
    return float(match.group(1)) * _LENGTH_TO_MM[unit]


def _triple_mm(values: List[str]) -> Tuple[float, float, float]:
    if len(values) != 3:
        raise ValueError(f"expected 3 components, got {values!r}")
    x, y, z = (parse_length_mm(item) for item in values)
    return (x, y, z)


def parse_power_w(text: str) -> float:
    """Parse a power string such as ``"10 W"`` into watts."""

    match = re.match(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)\s*$", text)
    if match is None:
        raise ValueError(f"cannot parse power {text!r}")
    scale = {"": 1.0, "W": 1.0, "kW": 1e3, "mW": 1e-3}
    unit = match.group(2)
    if unit not in scale:
        raise ValueError(f"unsupported power unit {unit!r} in {text!r}")
    return float(match.group(1)) * scale[unit]


def parse_temperature_k(text: str) -> float:
    """Parse a temperature string such as ``"25 degC"`` into kelvin."""

    match = re.match(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z°]*)\s*$", text)
    if match is None:
        raise ValueError(f"cannot parse temperature {text!r}")
    magnitude = float(match.group(1))
    unit = match.group(2).lstrip("°").lower()
    if unit in ("k", "kelvin"):
        return magnitude
    if unit in ("c", "degc", "celsius"):
        return magnitude + 273.15
    raise ValueError(f"unsupported temperature unit {match.group(2)!r} in {text!r}")


def parse_conductivity_w_per_m_k(text: str) -> float:
    """Extract the numeric conductivity in W/(m*K) from a config string."""

    match = _NUMBER.search(text)
    if match is None:
        raise ValueError(f"cannot parse conductivity {text!r}")
    return float(match.group(0))


# Interface descriptors that map to a finite CalculiX gap conductance.
_CONTACT_INTERFACE_TYPES = frozenset(
    {"total_thermal_resistance", "area_normalized_resistance", "contact_conductance"}
)

# Convert a contact conductance from SI, W/(m^2*K), to FreeCAD's consistent
# mm/mW unit system, mW/(mm^2*K): 1 W/(m^2*K) = 1e-6 W/(mm^2*K) = 1e-3 mW/(mm^2*K).
_CONDUCTANCE_SI_TO_FREECAD_MM = 1.0e-3


def interface_conductance_w_per_m2_k(
    interface: dict, contact_area_m2: float
) -> Tuple[float, Optional[float]]:
    """Return ``(conductance W/(m^2*K), resistance K/W or None)`` for an interface.

    Mirrors the deck-based writer's interface descriptors, deriving conductance
    from the actual CAD contact area where a total resistance is given:

      * ``total_thermal_resistance``   value in K/W       -> h = 1/(R*A)
      * ``area_normalized_resistance`` value in m^2*K/W    -> h = 1/R''
      * ``contact_conductance``        value in W/(m^2*K)  -> h given directly

    The numeric magnitude is taken from the value string in its canonical unit.
    """

    itype = interface.get("type")
    number = _NUMBER.search(str(interface.get("value", "")))
    if number is None:
        raise ValueError(f"cannot parse interface value {interface.get('value')!r}")
    magnitude = float(number.group(0))
    if itype == "total_thermal_resistance":
        if contact_area_m2 <= 0:
            raise ValueError("contact area must be positive to convert K/W to conductance")
        return 1.0 / (magnitude * contact_area_m2), magnitude
    if itype == "area_normalized_resistance":
        return 1.0 / magnitude, None
    if itype == "contact_conductance":
        return magnitude, None
    raise ValueError(f"unsupported interface type {itype!r}")


def build_box(size_mm: Tuple[float, float, float], placement_mm: Tuple[float, float, float]) -> Part.Shape:
    box = Part.makeBox(size_mm[0], size_mm[1], size_mm[2])
    box.translate(App.Vector(*placement_mm))
    return box


def _matches(a: App.Vector, b: App.Vector, tol: float) -> bool:
    return abs(a.x - b.x) <= tol and abs(a.y - b.y) <= tol and abs(a.z - b.z) <= tol


def resolve_solid_subelement(
    thermal_shape: Part.Shape, target: Part.Shape
) -> str:
    """Return the ``SolidN`` sub-element of ``thermal_shape`` matching ``target``.

    Matching is by centre of mass and volume (geometric selectors), not by
    topological order. Raises if the match is not unique.
    """

    tol = 1e-6 * max(1.0, thermal_shape.BoundBox.DiagonalLength)
    hits = []
    for index, solid in enumerate(thermal_shape.Solids):
        same_com = _matches(solid.CenterOfMass, target.CenterOfMass, tol)
        same_vol = abs(solid.Volume - target.Volume) <= 1e-3 * max(1.0, target.Volume)
        if same_com and same_vol:
            hits.append(f"Solid{index + 1}")
    if len(hits) != 1:
        raise ValueError(
            f"solid selector ambiguous: matched {hits} for target "
            f"com={tuple(round(c, 3) for c in target.CenterOfMass)}"
        )
    return hits[0]


def resolve_extreme_face_subelement(
    thermal_shape: Part.Shape, owning_solid: Part.Shape, side: str
) -> str:
    """Return the ``FaceN`` sub-element for the bottom/top face of a solid.

    Selects the flat horizontal face of ``owning_solid`` at its minimum
    (``side='bottom'``) or maximum (``side='top'``) Z, then locates the same
    face inside the compound ``thermal_shape``. Fails when not unique.
    """

    bbox = owning_solid.BoundBox
    tol = 1e-6 * max(1.0, bbox.DiagonalLength)
    if side == "bottom":
        target_z = bbox.ZMin
        want_nz = -1.0
    elif side == "top":
        target_z = bbox.ZMax
        want_nz = 1.0
    else:
        raise ValueError(f"unsupported face side {side!r}")

    x_min, x_max = bbox.XMin, bbox.XMax
    y_min, y_max = bbox.YMin, bbox.YMax
    hits = []
    for index, face in enumerate(thermal_shape.Faces):
        fbb = face.BoundBox
        if fbb.ZLength > tol or abs(fbb.ZMin - target_z) > tol:
            continue
        com = face.CenterOfMass
        if not (x_min - tol <= com.x <= x_max + tol and y_min - tol <= com.y <= y_max + tol):
            continue
        u0, u1, v0, v1 = face.ParameterRange
        normal = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
        if abs(normal.z - want_nz) > 1e-3:
            continue
        hits.append(f"Face{index + 1}")
    if len(hits) != 1:
        raise ValueError(
            f"face selector ambiguous for {side} face: matched {hits}"
        )
    return hits[0]


def resolve_face_region_subelement(
    thermal_shape: Part.Shape, named_shapes: Dict[str, Part.Shape], region: str
) -> str:
    """Resolve a face-region name such as ``baseplate_bottom`` to ``FaceN``.

    The owning solid is found by longest-prefix match against the known solid
    names, and the side (``bottom``/``top``) from the region suffix, so the
    selection is geometric rather than an index. Handles interface aliases such
    as ``baseplate_contact_top`` (owning solid ``baseplate``, top face).
    """

    candidates = [name for name in named_shapes if region == name or region.startswith(name + "_")]
    if not candidates:
        raise ValueError(f"cannot resolve owning solid for face region {region!r}")
    solid_name = max(candidates, key=len)
    if region.endswith("bottom"):
        side = "bottom"
    elif region.endswith("top"):
        side = "top"
    else:
        raise ValueError(f"face region {region!r} must end with 'bottom' or 'top'")
    return resolve_extreme_face_subelement(thermal_shape, named_shapes[solid_name], side)


def _region_owner_and_side(named_shapes: Dict[str, Part.Shape], region: str) -> Tuple[str, str]:
    candidates = [name for name in named_shapes if region == name or region.startswith(name + "_")]
    if not candidates:
        raise ValueError(f"cannot resolve owning solid for face region {region!r}")
    solid_name = max(candidates, key=len)
    if region.endswith("bottom"):
        side = "bottom"
    elif region.endswith("top"):
        side = "top"
    else:
        raise ValueError(f"face region {region!r} must end with 'bottom' or 'top'")
    return solid_name, side


def resolve_exposed_faces_region(
    thermal_shape: Part.Shape, named_shapes: Dict[str, Part.Shape], region: str
) -> List[str]:
    """Resolve a face region to the list of its *exposed external* ``FaceN`` subs.

    Unlike :func:`resolve_face_region_subelement` (which demands exactly one
    horizontal face), this returns every horizontal face at the owning solid's
    extreme Z that is on the *outer* boundary of the fused compound -- i.e. not
    covered by another stacked solid. When a fuse imprints stacked footprints
    onto a face (e.g. the 8 dies + 4 ring bars welded onto ``substrate_top``, or
    the copper plate welded onto ``pcb_top``), the exposed region is split into
    one or more coplanar fragments; all uncovered fragments are returned and the
    covered (internal, shared) fragments are dropped. This is exactly the surface
    that a convection film should land on, so no area is double-counted under a
    stacked part. Fails loudly if no exposed fragment is found.
    """

    solid_name, side = _region_owner_and_side(named_shapes, region)
    owning = named_shapes[solid_name]
    bbox = owning.BoundBox
    tol = 1e-6 * max(1.0, bbox.DiagonalLength)
    if side == "top":
        target_z = bbox.ZMax
        eps = 0.02
    else:
        target_z = bbox.ZMin
        eps = -0.02

    hits: List[str] = []
    for index, face in enumerate(thermal_shape.Faces):
        fbb = face.BoundBox
        if fbb.ZLength > tol or abs(fbb.ZMin - target_z) > tol:
            continue
        com = face.CenterOfMass
        if not (bbox.XMin - tol <= com.x <= bbox.XMax + tol and
                bbox.YMin - tol <= com.y <= bbox.YMax + tol):
            continue
        u0, u1, v0, v1 = face.ParameterRange
        normal = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
        if abs(abs(normal.z) - 1.0) > 1e-3:
            continue
        # Exposed test: a point just off the face (outward) must not lie inside
        # any *other* solid. Covered (internal, shared) fragments have a stacked
        # solid on their outward side and are dropped.
        probe = App.Vector(com.x, com.y, target_z + eps)
        covered = False
        for other_name, other in named_shapes.items():
            if other_name == solid_name:
                continue
            if other.isInside(probe, 1e-6, True):
                covered = True
                break
        if not covered:
            hits.append(f"Face{index + 1}")
    if not hits:
        raise ValueError(
            f"no exposed {side} face found for region {region!r} (owning solid "
            f"{solid_name!r}); the face may be fully covered by a stacked solid"
        )
    return hits


def face_area_m2(thermal_shape: Part.Shape, face_sub: str) -> float:
    """Return the area in m^2 of the ``FaceN`` sub-element of a shape."""

    index = int(face_sub.replace("Face", "")) - 1
    return thermal_shape.Faces[index].Area * 1.0e-6


def extract_script_args(argv: List[str]) -> List[str]:
    if "--" in argv:
        return argv[argv.index("--") + 1:]
    here = os.path.basename(__file__)
    for index, token in enumerate(argv):
        if os.path.basename(str(token)) == here:
            return argv[index + 1:]
    return argv[1:]


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Embed a FreeCAD FEM thermal model.")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    solve_group = parser.add_mutually_exclusive_group()
    solve_group.add_argument(
        "--solve",
        dest="solve",
        action="store_true",
        default=None,
        help="Run Gmsh + CalculiX headlessly and embed the temperature results.",
    )
    solve_group.add_argument(
        "--no-solve",
        dest="solve",
        action="store_false",
        help="Only build the model; do not mesh or solve.",
    )
    parser.add_argument(
        "--ideal-contact",
        dest="ideal_contact",
        action="store_true",
        help=(
            "Force a fused, conformal (ideal zero-resistance) interface even when "
            "the config specifies a finite contact resistance."
        ),
    )
    return parser.parse_args(argv)


def _want_solve(args: argparse.Namespace) -> bool:
    if args.solve is not None:
        return args.solve
    env = os.environ.get("THERMAL_SIM_FEM_SOLVE")
    if env is not None:
        return env.strip().lower() not in ("0", "false", "no", "off", "")
    return True


def resolve_paths(args: argparse.Namespace) -> Tuple[Path, Path]:
    config = args.config or (
        Path(os.environ["THERMAL_SIM_CONFIG"]) if os.environ.get("THERMAL_SIM_CONFIG") else None
    )
    output_dir = args.output_dir or (
        Path(os.environ["THERMAL_SIM_OUTPUT_DIR"]) if os.environ.get("THERMAL_SIM_OUTPUT_DIR") else None
    )
    if config is None:
        raise SystemExit("no config given: pass --config or set THERMAL_SIM_CONFIG")
    if output_dir is None:
        raise SystemExit("no output dir given: pass --output-dir or set THERMAL_SIM_OUTPUT_DIR")
    if not config.is_file():
        raise SystemExit(f"config not found: {config}")
    return config, output_dir


def _mesh_size_mm(config: dict) -> Optional[float]:
    mesh = config.get("mesh") or {}
    size = mesh.get("global_size")
    if size is None:
        return None
    return parse_length_mm(size)


def mesh_and_solve(analysis, mesh_obj, solver, work_dir: Path) -> dict:
    """Run Gmsh then CalculiX headlessly and load results into the document.

    Returns a status dict recording node/element counts and the temperature
    range. Meshing/solving happen in ``work_dir``. Any failure is raised to the
    caller so the model can still be saved without results.
    """
    from femmesh.gmshtools import GmshTools
    from femtools.ccxtools import FemToolsCcx

    work_dir.mkdir(parents=True, exist_ok=True)

    gmsh = GmshTools(mesh_obj)
    gmsh.create_mesh()
    femmesh = mesh_obj.FemMesh
    node_count = femmesh.NodeCount
    volume_count = femmesh.VolumeCount
    if node_count == 0 or volume_count == 0:
        raise RuntimeError("Gmsh produced an empty mesh")

    fea = FemToolsCcx(analysis, solver)
    fea.update_objects()
    fea.setup_working_dir(str(work_dir))
    fea.setup_ccx()
    fea.write_inp_file()
    if not getattr(fea, "inp_file_name", None):
        raise RuntimeError("CalculiX input deck was not written")
    fea.ccx_run()
    fea.load_results()

    result = None
    for obj in analysis.Group:
        if obj.isDerivedFrom("Fem::FemResultObject"):
            result = obj
            break
    if result is None:
        raise RuntimeError("CalculiX finished but no result object was loaded")

    temps = list(getattr(result, "Temperature", []) or [])
    status = {
        "solved": True,
        "nodes": int(node_count),
        "volume_elements": int(volume_count),
        "result_object": result.Name,
        "working_dir": str(work_dir),
    }
    if temps:
        status["temperature_min_K"] = min(temps)
        status["temperature_max_K"] = max(temps)
    return status


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    config_path, output_dir = resolve_paths(args)
    with config_path.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    case_name = config["case"]["name"]
    parameters = config["geometry"]["parameters"]
    output_dir.mkdir(parents=True, exist_ok=True)

    doc = App.newDocument(f"{case_name}_fem")

    named_shapes: Dict[str, Part.Shape] = {}
    for name, spec in parameters.items():
        size_mm = _triple_mm(spec["size"])
        placement_mm = _triple_mm(spec.get("placement", ["0 mm", "0 mm", "0 mm"]))
        shape = build_box(size_mm, placement_mm)
        if not (shape.isValid() and shape.Solids):
            raise ValueError(f"region {name!r} did not produce a valid solid")
        named_shapes[name] = shape

    names = list(named_shapes)
    interfaces = config.get("interfaces") or []
    contact_interfaces = [i for i in interfaces if i.get("type") in _CONTACT_INTERFACE_TYPES]
    use_contact = bool(contact_interfaces) and not args.ideal_contact

    if use_contact:
        # Keep the solids independent (a plain compound, not a boolean fuse) so
        # the coincident interface faces stay distinct. Gmsh then meshes each
        # solid separately with its own nodes at the interface (a non-conformal
        # mesh), and a CalculiX contact pair with a finite *GAP CONDUCTANCE is the
        # only thermal path across it. This reproduces the finite contact
        # resistance (and its ~2 K jump) that the deck-based writer also models.
        geom_shape = Part.makeCompound([named_shapes[name] for name in names])
        interface_mode = "finite_contact_resistance"
    else:
        # A boolean general-fuse imprints the coincident interface into shared
        # topology: the touching faces become one shared face, so Gmsh produces a
        # conformal mesh (shared nodes at the interface) and heat conducts across
        # it natively with no contact constraint. This is the ideal
        # (zero-resistance) interface; used when no finite resistance is
        # configured or when --ideal-contact is requested.
        geom_shape, _map = named_shapes[names[0]].generalFuse(
            [named_shapes[name] for name in names[1:]]
        )
        interface_mode = "ideal_conformal"

    if len(geom_shape.Solids) != len(named_shapes):
        raise ValueError(
            f"geometry produced {len(geom_shape.Solids)} solids; "
            f"expected {len(named_shapes)} (mode={interface_mode})"
        )

    thermal = doc.addObject("Part::Feature", "ThermalGeometry")
    thermal.Shape = geom_shape
    doc.recompute()
    thermal_shape = thermal.Shape

    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    mesh_obj = ObjectsFem.makeMeshGmsh(doc, f"{case_name}_mesh")
    mesh_obj.Shape = thermal
    size_mm = _mesh_size_mm(config)
    if size_mm is not None:
        mesh_obj.CharacteristicLengthMax = size_mm
        mesh_obj.CharacteristicLengthMin = 0.0
    analysis.addObject(mesh_obj)

    summary = {
        "case": case_name,
        "interface_mode": interface_mode,
        "materials": [],
        "heat_sources": [],
        "boundaries": [],
        "contacts": [],
        "not_embedded": [],
    }

    materials_lib = config.get("materials") or {}
    assignments = config.get("assignments") or {}
    for region, material_key in assignments.items():
        if region not in named_shapes:
            raise ValueError(f"assignment references unknown region {region!r}")
        material_spec = materials_lib.get(material_key)
        if material_spec is None:
            raise ValueError(f"unknown material {material_key!r}")
        k_w_mk = parse_conductivity_w_per_m_k(material_spec["conductivity"])
        solid_sub = resolve_solid_subelement(thermal_shape, named_shapes[region])
        obj_name = f"Material_{region.title().replace('_', '')}_{material_key.title()}"
        mat = ObjectsFem.makeMaterialSolid(doc, obj_name)
        card = mat.Material
        card["Name"] = material_key.title()
        card["ThermalConductivity"] = f"{k_w_mk:.6g} W/m/K"
        # The steady-state 'pure heat transfer' solve depends only on thermal
        # conductivity. FreeCAD's CalculiX writer, however, keys its material
        # prerequisites off the 'thermomech' analysis type and will not emit a
        # complete deck unless density, specific heat and the mechanical
        # properties are present. These are supplied from the config when given,
        # otherwise from nominal aluminum values; none of them affect the
        # converged steady-state temperature field.
        card["Density"] = material_spec.get("density", "2700 kg/m^3")
        card["SpecificHeat"] = material_spec.get("specific_heat", "900 J/kg/K")
        card["YoungsModulus"] = material_spec.get("youngs_modulus", "70000 MPa")
        card["PoissonRatio"] = str(material_spec.get("poisson_ratio", "0.33"))
        card["ThermalExpansionCoefficient"] = material_spec.get(
            "thermal_expansion", "23.6 um/m/K"
        )
        mat.Material = card
        mat.References = [(thermal, (solid_sub,))]
        analysis.addObject(mat)
        summary["materials"].append(
            {"region": region, "material": material_key, "k_W_mK": k_w_mk, "solid": solid_sub}
        )

    for source in config.get("heat_sources") or []:
        if source.get("type") != "total_power_in_volume":
            summary["not_embedded"].append(f"heat_source {source.get('name')} type {source.get('type')}")
            continue
        region = source["region"]
        if region not in named_shapes:
            raise ValueError(f"heat source references unknown solid region {region!r}")
        power_w = parse_power_w(source["value"])
        solid_sub = resolve_solid_subelement(thermal_shape, named_shapes[region])
        bhs = ObjectsFem.makeConstraintBodyHeatSource(doc, f"BodyHeat_{source['name']}")
        bhs.Mode = "Total Power"
        bhs.TotalPower = f"{power_w:.6g} W"
        bhs.References = [(thermal, (solid_sub,))]
        analysis.addObject(bhs)
        summary["heat_sources"].append(
            {"name": source["name"], "region": region, "power_W": power_w, "solid": solid_sub}
        )

    prescribed_temp_k: Optional[float] = None
    convection_ambient_k: Optional[float] = None
    for boundary in config.get("boundaries") or []:
        btype = boundary.get("type")
        if btype == "prescribed_temperature":
            region = boundary["region"]
            temp_k = parse_temperature_k(boundary["value"])
            if prescribed_temp_k is None:
                prescribed_temp_k = temp_k
            face_sub = resolve_face_region_subelement(thermal_shape, named_shapes, region)
            temp = ObjectsFem.makeConstraintTemperature(doc, f"Temp_{boundary['name']}")
            temp.ConstraintType = "Temperature"
            temp.Temperature = f"{temp_k:.6g} K"
            temp.References = [(thermal, (face_sub,))]
            analysis.addObject(temp)
            summary["boundaries"].append(
                {"name": boundary["name"], "region": region, "temperature_K": temp_k, "face": face_sub}
            )
        elif btype == "convection":
            # Film / convection sink. In FreeCAD 1.1 a convective boundary is a
            # ConstraintHeatflux with ConstraintType='Convection': it writes a
            # CalculiX *FILM card (q = h*(T - T_ambient)), a genuine heat-removal
            # path. FilmCoef's unit kg/(s^3*K) is numerically identical to
            # W/(m^2*K), so the SI coefficient magnitude carries over directly.
            region = boundary["region"]
            coeff_match = _NUMBER.search(str(boundary.get("coefficient", "")))
            if coeff_match is None:
                raise ValueError(
                    f"convection boundary {boundary.get('name')!r} missing/invalid coefficient"
                )
            h_si = float(coeff_match.group(0))  # W/(m^2*K)
            ambient_k = parse_temperature_k(boundary["ambient"])
            if convection_ambient_k is None:
                convection_ambient_k = ambient_k
            # Resolve to every *exposed* external face fragment of the owning
            # solid. On a fused (conformal) build the stacked footprints imprint
            # coplanar splits into faces such as substrate_top / pcb_top; the
            # resolver returns only the uncovered fragments, so the film lands on
            # the true exposed area and never double-counts area under a stacked
            # die / ring bar / copper plate.
            face_subs = resolve_exposed_faces_region(thermal_shape, named_shapes, region)
            film = ObjectsFem.makeConstraintHeatflux(doc, f"Convection_{boundary['name']}")
            film.ConstraintType = "Convection"
            film.AmbientTemp = f"{ambient_k:.6g} K"
            # Set the film coefficient robustly: prefer the physical unit string,
            # fall back to the raw float (identical magnitude in kg/(s^3*K)), then
            # prove it took by reading it back > 0.
            try:
                film.FilmCoef = f"{h_si:.6g} W/(m^2*K)"
            except Exception:  # noqa: BLE001 - fall back to raw float below
                film.FilmCoef = float(h_si)
            if float(film.FilmCoef) <= 0.0:
                film.FilmCoef = float(h_si)
            if float(film.FilmCoef) <= 0.0:
                raise RuntimeError(
                    f"convection FilmCoef failed to set for {boundary.get('name')!r}"
                )
            film.References = [(thermal, tuple(face_subs))]
            analysis.addObject(film)
            summary["boundaries"].append(
                {
                    "name": boundary["name"],
                    "region": region,
                    "type": "convection",
                    "film_coefficient_W_per_m2_K": h_si,
                    "ambient_K": ambient_k,
                    "faces": face_subs,
                }
            )
        else:
            summary["not_embedded"].append(
                f"boundary {boundary.get('name')} type {boundary.get('type')}"
            )

    # A uniform initial temperature is required by CalculiX as a starting field
    # for the steady-state heat-transfer step. It does not affect the converged
    # steady solution. Use the prescribed cold-plate value when present; else the
    # convection ambient (so a convection-only model starts at its sink
    # temperature rather than an arbitrary default); else a nominal 293.15 K.
    if prescribed_temp_k is not None:
        init_temp_k = prescribed_temp_k
    elif convection_ambient_k is not None:
        init_temp_k = convection_ambient_k
    else:
        init_temp_k = 293.15
    init = ObjectsFem.makeConstraintInitialTemperature(doc, "InitialTemperature")
    init.initialTemperature = f"{init_temp_k:.6g} K"
    analysis.addObject(init)
    summary["initial_temperature_K"] = init_temp_k

    # Interface handling. When the geometry keeps the solids independent
    # (use_contact), each configured interface becomes a CalculiX contact pair
    # with a finite gap conductance derived from the actual CAD contact area, so
    # the model reproduces the finite contact resistance and its temperature
    # jump. When the geometry was fused (ideal mode), the shared interface nodes
    # give a zero-resistance path and the finite resistance is recorded as not
    # represented.
    for interface in interfaces:
        itype = interface.get("type")
        name = interface.get("name", "interface")
        if itype not in _CONTACT_INTERFACE_TYPES:
            summary["not_embedded"].append(f"interface {name} type {itype}")
            continue
        if not use_contact:
            summary["not_embedded"].append(
                f"interface {name} resistance ({itype} = {interface.get('value')}) - "
                "this model uses a fused (conformal) interface = ideal "
                "zero-resistance contact; rebuild without --ideal-contact to embed "
                "the finite contact resistance and its temperature jump"
            )
            continue

        slave_region = interface["side_a"]
        master_region = interface["side_b"]
        slave_sub = resolve_face_region_subelement(thermal_shape, named_shapes, slave_region)
        master_sub = resolve_face_region_subelement(thermal_shape, named_shapes, master_region)
        contact_area_m2 = face_area_m2(thermal_shape, slave_sub)
        conductance_si, resistance_k_per_w = interface_conductance_w_per_m2_k(
            interface, contact_area_m2
        )
        conductance_mm = conductance_si * _CONDUCTANCE_SI_TO_FREECAD_MM

        contact = ObjectsFem.makeConstraintContact(doc, f"Contact_{name}")
        # References: slave face first, master face second (FreeCAD writer maps
        # References[0] -> slave/DEP surface, References[1] -> master/IND surface).
        # Slave is the smaller (block) face, master the larger (baseplate) face.
        contact.References = [(thermal, (slave_sub,)), (thermal, (master_sub,))]
        # A mechanically bonded ('Tied') behavior with no separation; the steady
        # 'pure heat transfer' solve carries no displacement DOF, so this only
        # keeps the contact closed. The thermal path is the gap conductance.
        contact.SurfaceBehavior = "Tied"
        try:
            contact.Slope = "1000 MPa/mm"
        except Exception:  # noqa: BLE001 - nominal mechanical stiffness only
            pass
        contact.EnableThermalContact = True
        contact.ThermalContactConductance = [f"{conductance_mm:.9g}"]
        analysis.addObject(contact)
        summary["contacts"].append(
            {
                "name": name,
                "type": itype,
                "slave_face": slave_sub,
                "master_face": master_sub,
                "contact_area_m2": contact_area_m2,
                "resistance_K_per_W": resistance_k_per_w,
                "conductance_W_per_m2_K": conductance_si,
                "conductance_freecad_mm": conductance_mm,
            }
        )

    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc, "SolverCalculiX")
    solver.AnalysisType = "thermomech"
    solver.ThermoMechSteadyState = True
    solver.ThermoMechType = "pure heat transfer"
    analysis.addObject(solver)

    doc.recompute()

    solve_status: dict = {"solved": False}
    if _want_solve(args):
        try:
            solve_status = mesh_and_solve(
                analysis, mesh_obj, solver, output_dir / "solve"
            )
            doc.recompute()
        except Exception as exc:  # noqa: BLE001 - report, still save the model
            solve_status = {"solved": False, "error": f"{type(exc).__name__}: {exc}"}
            print(f"WARNING: headless solve failed: {solve_status['error']}", flush=True)

    fcstd_path = output_dir / f"{case_name}_fem.FCStd"
    doc.saveAs(str(fcstd_path))

    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "fcstd": str(fcstd_path),
        "analysis_objects": [obj.Name for obj in analysis.Group],
        "model": summary,
        "solve": solve_status,
        "notes": (
            "Steady-state conduction is modelled as a steady-state 'pure heat "
            "transfer' analysis (CalculiX *HEAT TRANSFER). "
            + (
                "The interface keeps the solids independent and uses a CalculiX "
                "contact pair with a finite *GAP CONDUCTANCE, so it reproduces the "
                "configured contact resistance and its temperature jump."
                if interface_mode == "finite_contact_resistance"
                else "The interface is a fused (conformal) boundary = ideal "
                "zero-resistance contact; rebuild without --ideal-contact to embed "
                "a finite contact resistance."
            )
        ),
    }
    manifest_path = output_dir / f"{case_name}_fem_manifest.json"
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(json.dumps({"status": "ok", "fcstd": str(fcstd_path), "manifest": str(manifest_path), "solve": solve_status}))
    sys.stdout.flush()
    sys.stderr.flush()
    return 0


def _run_and_exit() -> None:
    rc = main(extract_script_args(sys.argv))
    sys.stdout.flush()
    sys.stderr.flush()
    # Loading CalculiX results builds a VTK post-processing pipeline whose
    # teardown can crash FreeCADCmd's headless interpreter at shutdown (after the
    # document and manifest are already saved). Exit hard past that teardown so
    # the exit code reflects the work, which has fully completed and persisted.
    os._exit(rc)


if __name__ in ("__main__", os.path.splitext(os.path.basename(__file__))[0]):
    _run_and_exit()
