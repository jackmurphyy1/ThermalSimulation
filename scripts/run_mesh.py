"""Generate coarse/medium/fine meshes for a case from its geometry manifest.

Runs in the ordinary project environment (needs ``gmsh`` + this package, not
FreeCAD). Reads the validated case YAML for surface selectors and refinement
topology, and the geometry manifest for per-solid geometric properties.

Example
-------
    .venv/bin/python scripts/run_mesh.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry \\
        --output-dir runs/benchmark_two_block/mesh \\
        --levels coarse medium fine
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from thermal_sim import mesh as meshmod  # noqa: E402
from thermal_sim.config import CaseConfig, load_case_config  # noqa: E402


def collect_surface_selectors(config: CaseConfig) -> Dict[str, str]:
    """Every named surface the mesh must tag: interface sides, BC regions, and
    surface-heat-flux source faces."""

    selectors: Dict[str, str] = {}
    for interface in config.interfaces:
        selectors[interface.side_a] = interface.side_a
        selectors[interface.side_b] = interface.side_b
    for boundary in config.boundaries:
        selectors[boundary.region] = boundary.region
    for source in config.heat_sources:
        if source.type == "surface_heat_flux":
            selectors[source.region] = source.region
    return selectors


def collect_refine_selectors(config: CaseConfig) -> Tuple[str, ...]:
    """Resolve mesh.refinements (which name interfaces) to surface selectors."""

    interfaces_by_name = {i.name: i for i in config.interfaces}
    refine: List[str] = []
    for refinement in config.mesh.refinements:
        target = refinement.region
        if target in interfaces_by_name:
            interface = interfaces_by_name[target]
            refine.extend([interface.side_a, interface.side_b])
        else:
            refine.append(target)
    # De-duplicate while preserving order.
    seen: set = set()
    ordered = [s for s in refine if not (s in seen or seen.add(s))]
    return tuple(ordered)


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--levels",
        nargs="+",
        default=["coarse", "medium", "fine"],
        choices=sorted(meshmod.MESH_PRESETS),
    )
    parser.add_argument("--order", type=int, default=1, choices=[1, 2])
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    config = load_case_config(args.config)

    manifest_path = args.geometry_dir / "geometry_manifest.json"
    step_path = args.geometry_dir / "thermal_geometry.step"
    for path in (manifest_path, step_path):
        if not path.is_file():
            raise SystemExit(f"required geometry artifact missing: {path}")

    with manifest_path.open("r", encoding="utf-8") as handle:
        geometry_manifest = json.load(handle)
    manifest_solids = geometry_manifest["solids"]

    surface_selectors = collect_surface_selectors(config)
    refine_selectors = collect_refine_selectors(config)

    results = []
    for level in args.levels:
        global_mm, refine_mm = meshmod.MESH_PRESETS[level]
        sizing = meshmod.Sizing(
            global_size_mm=global_mm,
            refine_size_mm=refine_mm if refine_selectors else None,
            refine_selectors=refine_selectors,
        )
        result = meshmod.build_mesh(
            step_path=step_path,
            manifest_solids=manifest_solids,
            surface_selectors=surface_selectors,
            sizing=sizing,
            order=args.order,
            level=level,
            output_dir=args.output_dir,
            verbose=args.verbose,
        )
        results.append(result)
        print(
            f"[{level}] nodes={result.num_nodes} "
            f"elements={result.elements_by_type} "
            f"min_{result.quality_measure}={result.min_quality:.3f} "
            f"low_quality={result.low_quality_count}"
        )
        for group in sorted(result.groups, key=lambda g: (g.dim, g.name)):
            kind = "volume" if group.dim == 3 else "surface"
            print(f"    {kind:7s} group {group.name!r}: {group.element_count} elements")
        for warning in result.warnings:
            print(f"    WARNING: {warning}")

    print(json.dumps({"status": "ok", "levels": [r.level for r in results]}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
