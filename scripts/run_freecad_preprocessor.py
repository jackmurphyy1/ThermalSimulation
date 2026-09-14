"""Build the two-block benchmark geometry headlessly with FreeCAD.

Run this with FreeCAD's bundled interpreter, for example::

    THERMAL_SIM_CONFIG=configs/benchmark_two_block.yaml \\
        THERMAL_SIM_OUTPUT_DIR=runs/benchmark_two_block/geometry \\
        /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \\
        scripts/run_freecad_preprocessor.py

Paths are passed through environment variables because FreeCADCmd treats any
existing file path on its command line as a document to open. Environment
variables keep the config/output paths away from FreeCAD's own argument
handling. Under an ordinary interpreter, ``--config`` and ``--output-dir`` also
work.

This script deliberately depends only on FreeCAD, ``Part`` and the Python
standard library, because it runs inside FreeCAD's Python (3.11 in this build),
which does not have the project's ``.venv`` packages (Pint/Pydantic). Unit
validation is owned by ``thermal_sim.config`` in the ordinary environment; here
lengths are re-parsed locally into millimetres, FreeCAD's native unit.

It is rerunnable: it always creates a fresh document and overwrites the
deterministic output files.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

import FreeCAD as App
import Part


_LENGTH = re.compile(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµ]*)\s*$")
_LENGTH_TO_MM = {"": 1.0, "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "µm": 1e-3}


def parse_length_mm(text: str) -> float:
    """Parse a length string such as ``"40 mm"`` into millimetres."""

    match = _LENGTH.match(text)
    if match is None:
        raise ValueError(f"cannot parse length {text!r}")
    magnitude = float(match.group(1))
    unit = match.group(2)
    if unit not in _LENGTH_TO_MM:
        raise ValueError(f"unsupported length unit {unit!r} in {text!r}")
    return magnitude * _LENGTH_TO_MM[unit]


def _triple_mm(values: List[str]) -> Tuple[float, float, float]:
    if len(values) != 3:
        raise ValueError(f"expected 3 components, got {values!r}")
    x, y, z = (parse_length_mm(item) for item in values)
    return (x, y, z)


def build_box(size_mm: Tuple[float, float, float], placement_mm: Tuple[float, float, float]) -> Part.Shape:
    """Create an axis-aligned box solid at the requested placement."""

    box = Part.makeBox(size_mm[0], size_mm[1], size_mm[2])
    box.translate(App.Vector(*placement_mm))
    return box


def bottom_face_area_mm2(solid: Part.Shape) -> float:
    """Return the area of the solid's lower (-Z) face.

    The face is selected geometrically (flat, at the solid's minimum Z), not by
    a topological index, so it is stable if the model changes.
    """

    z_min = solid.BoundBox.ZMin
    tol = 1e-6 * max(1.0, solid.BoundBox.DiagonalLength)
    candidates = []
    for face in solid.Faces:
        bbox = face.BoundBox
        if bbox.ZLength <= tol and abs(bbox.ZMin - z_min) <= tol:
            candidates.append(face)
    if len(candidates) != 1:
        raise ValueError(f"expected exactly one bottom face, found {len(candidates)}")
    return float(candidates[0].Area)


def bbox_dict_mm(shape: Part.Shape) -> Dict[str, float]:
    bbox = shape.BoundBox
    return {
        "x_min": bbox.XMin,
        "x_max": bbox.XMax,
        "y_min": bbox.YMin,
        "y_max": bbox.YMax,
        "z_min": bbox.ZMin,
        "z_max": bbox.ZMax,
    }


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_script_args(argv: List[str]) -> List[str]:
    """Return only this script's own arguments.

    Under FreeCADCmd, ``sys.argv`` is ``[FreeCADCmd, script.py, ...]`` and script
    options are conventionally passed after a ``--`` separator. Under an ordinary
    interpreter, ``sys.argv`` is ``[script.py, ...]``. Both are handled.
    """

    if "--" in argv:
        return argv[argv.index("--") + 1:]
    here = os.path.basename(__file__)
    for index, token in enumerate(argv):
        if os.path.basename(str(token)) == here:
            return argv[index + 1:]
    return argv[1:]


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Case YAML config (or set THERMAL_SIM_CONFIG).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for geometry outputs (or set THERMAL_SIM_OUTPUT_DIR).",
    )
    return parser.parse_args(argv)


def resolve_paths(args: argparse.Namespace) -> Tuple[Path, Path]:
    """Resolve config and output paths from CLI args or environment variables."""

    config = args.config or (
        Path(os.environ["THERMAL_SIM_CONFIG"])
        if os.environ.get("THERMAL_SIM_CONFIG")
        else None
    )
    output_dir = args.output_dir or (
        Path(os.environ["THERMAL_SIM_OUTPUT_DIR"])
        if os.environ.get("THERMAL_SIM_OUTPUT_DIR")
        else None
    )
    if config is None:
        raise SystemExit(
            "no config given: pass --config or set THERMAL_SIM_CONFIG"
        )
    if output_dir is None:
        raise SystemExit(
            "no output dir given: pass --output-dir or set THERMAL_SIM_OUTPUT_DIR"
        )
    if not config.is_file():
        raise SystemExit(f"config not found: {config}")
    return config, output_dir


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    config_path, output_dir = resolve_paths(args)
    with config_path.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    case_name = config["case"]["name"]
    parameters = config["geometry"]["parameters"]

    output_dir.mkdir(parents=True, exist_ok=True)

    doc = App.newDocument(case_name)

    named_shapes: Dict[str, Part.Shape] = {}
    for name, spec in parameters.items():
        size_mm = _triple_mm(spec["size"])
        placement_mm = _triple_mm(spec.get("placement", ["0 mm", "0 mm", "0 mm"]))
        shape = build_box(size_mm, placement_mm)
        if shape.isNull():
            raise ValueError(f"region {name!r} produced a null shape")
        if not shape.isValid():
            raise ValueError(f"region {name!r} produced an invalid shape")
        if not shape.Solids:
            raise ValueError(f"region {name!r} is not a solid")
        named_shapes[name] = shape
        feature = doc.addObject("Part::Feature", name)
        feature.Shape = shape

    names = list(named_shapes)
    if len(names) < 2:
        raise ValueError("benchmark geometry requires at least two solids")

    # A non-fused compound keeps each region a distinct solid with its own
    # interface faces and nodes. This is required for a finite thermal-contact
    # resistance (gap conductance) at the interface; a boolean fuse would weld
    # the interface into a single shared face with no possible temperature jump.
    compound = Part.Compound([named_shapes[name] for name in names])
    if compound.isNull():
        raise ValueError("compound geometry is null")
    if len(compound.Solids) != len(named_shapes):
        raise ValueError(
            f"compound has {len(compound.Solids)} solids; expected {len(named_shapes)}"
        )

    thermal = doc.addObject("Part::Feature", "ThermalGeometry")
    thermal.Shape = compound
    doc.recompute()

    step_path = output_dir / "thermal_geometry.step"
    fcstd_path = output_dir / f"{case_name}.FCStd"
    compound.exportStep(str(step_path))
    doc.saveAs(str(fcstd_path))

    solids_report = []
    for name in names:
        solid = named_shapes[name]
        com = solid.CenterOfMass
        solids_report.append(
            {
                "name": name,
                "volume_mm3": solid.Volume,
                "volume_m3": solid.Volume * 1e-9,
                "center_of_mass_mm": [com.x, com.y, com.z],
                "bbox_mm": bbox_dict_mm(solid),
                "surface_area_mm2": solid.Area,
                "is_valid": bool(solid.isValid()),
                "is_solid": bool(solid.Solids),
            }
        )

    # Contact area from the upper solid's bottom face (geometric selector).
    upper_name = max(names, key=lambda n: named_shapes[n].BoundBox.ZMin)
    upper_solid = named_shapes[upper_name]
    contact_area_mm2 = bottom_face_area_mm2(upper_solid)
    contact_plane_z_mm = upper_solid.BoundBox.ZMin

    manifest = {
        "case": case_name,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "freecad_version": ".".join(App.Version()[0:3]),
        "inputs_mm": {
            name: {
                "size": list(_triple_mm(parameters[name]["size"])),
                "placement": list(
                    _triple_mm(parameters[name].get("placement", ["0 mm", "0 mm", "0 mm"]))
                ),
            }
            for name in names
        },
        "solids": solids_report,
        "contact": {
            "upper_solid": upper_name,
            "plane_z_mm": contact_plane_z_mm,
            "area_mm2": contact_area_mm2,
            "area_m2": contact_area_mm2 * 1e-6,
        },
        "exports": {
            "step": str(step_path),
            "step_sha256": sha256_of(step_path),
            "fcstd": str(fcstd_path),
        },
    }

    manifest_path = output_dir / "geometry_manifest.json"
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(json.dumps({"status": "ok", "manifest": str(manifest_path)}))
    return 0


if __name__ in ("__main__", os.path.splitext(os.path.basename(__file__))[0]):
    sys.exit(main(extract_script_args(sys.argv)))
