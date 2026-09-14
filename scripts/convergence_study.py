"""Run the coarse/medium/fine mesh-convergence study for a benchmark case.

For each mesh preset this solves the case (via :func:`run_case.run_case`),
collects the peak temperature and the interface temperature jump, then checks
that the solution has converged (the finest refinement step changes the peak
temperature by less than a tolerance). A JSON report and -- when Matplotlib is
available -- a convergence plot are written to the output directory.

Prerequisite: the meshes ``mesh_<label>.msh`` must already exist (produced by
``scripts/run_mesh.py``).

Example
-------
    .venv/bin/python scripts/convergence_study.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry \\
        --mesh-dir runs/benchmark_two_block/mesh \\
        --output-dir runs/benchmark_two_block/convergence
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from thermal_sim import validation as V  # noqa: E402
import run_case  # noqa: E402

_DEFAULT_LABELS = ("coarse", "medium", "fine")


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--mesh-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--labels", nargs="+", default=list(_DEFAULT_LABELS))
    parser.add_argument("--tol", type=float, default=0.02, help="peak-temperature convergence tolerance")
    parser.add_argument("--ccx", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--threads", type=int, default=None)
    return parser.parse_args(argv)


def _interface_dt(report: dict) -> Optional[float]:
    for check in report.get("validation", {}).get("checks", []):
        if check["name"] == "interface_resistance":
            return check["actual"]
    return None


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    cases: List[dict] = []
    for label in args.labels:
        mesh_path = args.mesh_dir / f"mesh_{label}.msh"
        if not mesh_path.is_file():
            raise SystemExit(f"mesh not found for label {label!r}: {mesh_path}")
        report = run_case.run_case(
            config_path=args.config,
            geometry_dir=args.geometry_dir,
            mesh_path=mesh_path,
            output_dir=args.output_dir / f"case_{label}",
            jobname=f"thermal_{label}",
            ccx=args.ccx,
            timeout_s=args.timeout,
            num_threads=args.threads,
        )
        if not report.get("passed"):
            raise SystemExit(f"case {label!r} failed validation; see {report.get('report_path')}")
        results = report["results"]
        cases.append({
            "label": label,
            "num_nodes": results["num_nodes"],
            "max_temp_c": results["max_temp_c"],
            "interface_dt_k": _interface_dt(report),
        })
        print(json.dumps({
            "label": label,
            "num_nodes": results["num_nodes"],
            "max_temp_c": round(results["max_temp_c"], 5),
            "interface_dt_k": round(_interface_dt(report), 5),
        }))

    temp_series = [(c["label"], c["max_temp_c"]) for c in cases]
    dt_series = [(c["label"], c["interface_dt_k"]) for c in cases]
    temp_check = V.check_mesh_convergence(temp_series, rel_tol=args.tol)
    dt_check = V.check_mesh_convergence(dt_series, rel_tol=args.tol)

    plot_path: Optional[str] = None
    try:
        from thermal_sim import plotting

        entries = [(c["label"], c["num_nodes"], c["max_temp_c"]) for c in cases]
        out = plotting.plot_mesh_convergence(
            entries,
            args.output_dir / "mesh_convergence_max_temp.png",
            ylabel="peak temperature (degC)",
            title="Two-block benchmark: peak temperature convergence",
        )
        plot_path = str(out)
    except RuntimeError as exc:
        print(f"NOTE: skipping plot ({exc})")

    report = {
        "labels": list(args.labels),
        "cases": cases,
        "max_temp_convergence": temp_check.to_dict(),
        "interface_dt_convergence": dt_check.to_dict(),
        "converged": temp_check.passed,
        "plot": plot_path,
    }
    report_path = args.output_dir / "convergence_report.json"
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(f"[{'PASS' if temp_check.passed else 'FAIL'}] max_temp convergence: {temp_check.detail}")
    print(f"[{'PASS' if dt_check.passed else 'FAIL'}] interface_dt convergence: {dt_check.detail}")
    print(json.dumps({"status": "ok" if temp_check.passed else "not_converged", "report": str(report_path)}))
    return 0 if temp_check.passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
