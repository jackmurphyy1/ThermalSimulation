"""Render the solved temperature field from a job's .frd/.dat into a PNG.

Runs in the ordinary project environment (needs matplotlib). Produces a 3-D
node scatter plus a mid-plane slice so the through-thickness gradient and the
interface temperature jump are visible.

Example
-------
    .venv/bin/python scripts/plot_results.py \\
        --frd runs/benchmark_two_block/case_medium/thermal_medium.frd \\
        --output runs/benchmark_two_block/case_medium/temperature_field.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from thermal_sim import plotting, results  # noqa: E402


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frd", type=Path, required=True, help="job .frd result file")
    parser.add_argument("--dat", type=Path, default=None, help="optional .dat (for temperatures)")
    parser.add_argument("--output", type=Path, required=True, help="PNG path to write")
    parser.add_argument("--slice-axis", default="y", choices=["x", "y", "z"])
    parser.add_argument("--slice-value", type=float, default=None, help="slice position in mm")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    data = results.load_results(args.dat, args.frd)
    if not data.coordinates_mm:
        raise SystemExit("no node coordinates in .frd; cannot plot the field")
    out = plotting.plot_temperature_field(
        data.coordinates_mm,
        data.temperatures_c,
        args.output,
        slice_axis=args.slice_axis,
        slice_value=args.slice_value,
    )
    stats = data.stats()
    print(f"wrote {out}  (T {stats.min_c:.2f}-{stats.max_c:.2f} degC, {len(data.temperatures_c)} nodes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
