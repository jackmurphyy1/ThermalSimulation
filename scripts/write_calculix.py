"""Write a deterministic CalculiX deck for a case from its mesh + geometry.

Runs in the ordinary project environment (needs meshio + this package, not
FreeCAD). Requires that the geometry preprocessor and mesher have already run.

Example
-------
    .venv/bin/python scripts/write_calculix.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry \\
        --mesh runs/benchmark_two_block/mesh/mesh_medium.msh \\
        --output-dir runs/benchmark_two_block/solve_medium \\
        --jobname thermal_medium
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import List

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from thermal_sim import calculix_writer as cw  # noqa: E402
from thermal_sim.config import load_case_config  # noqa: E402


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--jobname", default="thermal")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    config = load_case_config(args.config)

    manifest_path = args.geometry_dir / "geometry_manifest.json"
    for path in (manifest_path, args.mesh):
        if not path.is_file():
            raise SystemExit(f"required artifact missing: {path}")
    with manifest_path.open("r", encoding="utf-8") as handle:
        geometry_manifest = json.load(handle)

    result = cw.write_calculix_deck(
        mesh_path=args.mesh,
        config=config,
        geometry_manifest=geometry_manifest,
        output_dir=args.output_dir,
        jobname=args.jobname,
    )

    audit = {
        "inp": str(result.inp_path),
        "element_type": result.element_type,
        "num_nodes": result.num_nodes,
        "num_volume_elements": result.num_volume_elements,
        "region_element_counts": result.region_element_counts,
        "prescribed_temperatures_c": result.prescribed_temperatures_c,
        "total_applied_power_w": result.total_applied_power_w,
        "sources": [dataclasses.asdict(s) for s in result.sources],
        "contacts": [dataclasses.asdict(c) for c in result.contacts],
        "warnings": result.warnings,
    }
    audit_path = args.output_dir / f"{args.jobname}_writer_audit.json"
    with audit_path.open("w", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(json.dumps({"status": "ok", "inp": str(result.inp_path), "audit": str(audit_path)}))
    for warning in result.warnings:
        print(f"WARNING: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
