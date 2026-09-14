"""Report the analytical benchmark quantities derived from the CAD geometry.

Runs in the ordinary project environment. It reads a case config and the
FreeCAD-produced geometry manifest and prints (and optionally writes as JSON)
every quantity the benchmark requires the software to calculate from the actual
CAD geometry: solid volume, contact area, volumetric heat generation, interface
conductance, expected contact temperature jump, and the simple analytical
conduction resistance. No mesh or solver is needed.

Example
-------
    .venv/bin/python scripts/analytical_summary.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from thermal_sim import analytical as A  # noqa: E402
from thermal_sim.config import load_case_config  # noqa: E402


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=None,
        help="Optional path to write the quantities as JSON.",
    )
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    manifest_path = args.geometry_dir / "geometry_manifest.json"
    if not manifest_path.is_file():
        raise SystemExit(f"geometry manifest missing: {manifest_path}")

    config = load_case_config(args.config)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    quantities = A.compute_benchmark_quantities(config, manifest)

    print(A.format_summary(quantities))

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8") as handle:
            json.dump(quantities.to_dict(), handle, indent=2, sort_keys=True)
            handle.write("\n")
        print(f"\nwrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
