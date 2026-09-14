"""Run the CalculiX solver on a written deck and record a JSON run report.

Runs in the ordinary project environment. Requires that ``write_calculix.py``
has already produced ``<jobname>.inp`` in the output directory.

Example
-------
    .venv/bin/python scripts/run_solver.py \\
        --inp runs/benchmark_two_block/solve_medium/thermal_medium.inp \\
        --timeout 1800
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

from thermal_sim import solver  # noqa: E402


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inp", type=Path, required=True, help="path to <jobname>.inp")
    parser.add_argument("--ccx", type=Path, default=None, help="explicit ccx executable path")
    parser.add_argument("--timeout", type=float, default=1800.0, help="solver timeout in seconds")
    parser.add_argument("--threads", type=int, default=None, help="OMP_NUM_THREADS for ccx")
    return parser.parse_args(argv)


def _serialize(result: solver.SolverResult) -> dict:
    payload = dataclasses.asdict(result)
    payload["ok"] = result.ok
    for key, value in list(payload.items()):
        if isinstance(value, Path):
            payload[key] = str(value)
    return payload


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    result = solver.run_ccx(
        inp_path=args.inp,
        executable=args.ccx,
        timeout_s=args.timeout,
        num_threads=args.threads,
    )

    report = _serialize(result)
    report_path = result.run_dir / f"{result.jobname}_solver_report.json"
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(json.dumps({
        "status": "ok" if result.ok else "failed",
        "returncode": result.returncode,
        "runtime_s": round(result.runtime_s, 3),
        "converged": result.converged,
        "dat": str(result.dat_path) if result.dat_path else None,
        "report": str(report_path),
    }))
    for error in result.errors:
        print(f"ERROR: {error}", file=sys.stderr)

    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
