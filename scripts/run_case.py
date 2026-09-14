"""Orchestrate one benchmark case: deck -> solve -> results -> validation.

Runs in the ordinary project environment (gmsh/meshio/ccx, not FreeCAD). The
geometry (FreeCAD) and mesh (Gmsh) prerequisites must already exist -- see
``scripts/run_freecad_preprocessor.py`` and ``scripts/run_mesh.py``. Given a
config, the geometry manifest, and a mesh, this writes the CalculiX deck, runs
the solver, parses the results, runs every physics check, and writes a single
``<jobname>_case_report.json`` summarising the whole run.

Example
-------
    .venv/bin/python scripts/run_case.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry \\
        --mesh runs/benchmark_two_block/mesh/mesh_medium.msh \\
        --output-dir runs/benchmark_two_block/case_medium \\
        --jobname thermal_medium
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import List, Optional

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from thermal_sim import analytical as A  # noqa: E402
from thermal_sim import calculix_writer as cw  # noqa: E402
from thermal_sim import manifest as M  # noqa: E402
from thermal_sim import results as R  # noqa: E402
from thermal_sim import solver as S  # noqa: E402
from thermal_sim import validation as V  # noqa: E402
from thermal_sim.config import load_case_config  # noqa: E402


def _jsonify(value):
    if isinstance(value, Path):
        return str(value)
    if type(value).__module__ == "numpy" and hasattr(value, "item"):
        return value.item()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonify(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {k: _jsonify(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify(v) for v in value]
    return value


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--jobname", default="thermal")
    parser.add_argument("--ccx", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--threads", type=int, default=None)
    return parser.parse_args(argv)


def run_case(
    config_path: Path,
    geometry_dir: Path,
    mesh_path: Path,
    output_dir: Path,
    jobname: str,
    ccx: Optional[Path] = None,
    timeout_s: float = 1800.0,
    num_threads: Optional[int] = None,
) -> dict:
    config = load_case_config(config_path)
    manifest_path = geometry_dir / "geometry_manifest.json"
    for path in (manifest_path, mesh_path):
        if not path.is_file():
            raise SystemExit(f"required artifact missing: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Deck
    writer = cw.write_calculix_deck(
        mesh_path=mesh_path, config=config, geometry_manifest=manifest,
        output_dir=output_dir, jobname=jobname,
    )

    # Analytical benchmark quantities derived purely from CAD + config, computed
    # before any solve so they can be compared against the solution.
    analytical = A.compute_benchmark_quantities(config, manifest)

    # 2. Solve
    solver_result = S.run_ccx(
        inp_path=writer.inp_path, executable=ccx,
        timeout_s=timeout_s, num_threads=num_threads,
    )

    report: dict = {
        "jobname": jobname,
        "mesh": str(mesh_path),
        "writer": _jsonify(writer),
        "analytical": analytical.to_dict(),
        "solver": _jsonify(solver_result),
        "solver_ok": solver_result.ok,
    }

    # 3. Results + 4. Validation (only when the solve actually finished)
    if solver_result.ok and solver_result.dat_path is not None:
        data = R.load_results(solver_result.dat_path, solver_result.frd_path)
        stats = data.stats()
        validation = V.validate_case(config, manifest, writer, data, mesh_path)
        report["results"] = {
            "num_nodes": len(data.temperatures_c),
            "total_heat_flow_w": data.total_heat_flow_w,
            "min_temp_c": stats.min_c,
            "max_temp_c": stats.max_c,
            "mean_temp_c": stats.mean_c,
            "max_location_mm": stats.max_location_mm,
        }
        report["validation"] = validation.to_dict()
        report["passed"] = validation.passed
    else:
        report["passed"] = False

    report_path = output_dir / f"{jobname}_case_report.json"
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    report["report_path"] = str(report_path)

    # Run-provenance manifest: raw + SI inputs, artifact hashes, tool versions,
    # and the region -> CalculiX set mapping.
    import yaml  # local import; keeps FreeCAD-free scripts import-light

    config_raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    project_root = Path(__file__).resolve().parents[1]
    exports = manifest.get("exports", {})
    artifacts = {
        "config": config_path,
        "geometry_manifest": manifest_path,
        "mesh": mesh_path,
        "deck": writer.inp_path,
        "case_report": report_path,
    }
    if exports.get("step"):
        artifacts["geometry_step"] = project_root / exports["step"]
    if exports.get("fcstd"):
        artifacts["geometry_fcstd"] = project_root / exports["fcstd"]
    if solver_result.dat_path is not None:
        artifacts["results_dat"] = solver_result.dat_path
    if solver_result.frd_path is not None:
        artifacts["results_frd"] = solver_result.frd_path

    run_manifest = M.build_manifest(
        config=config, config_raw=config_raw, writer=writer, artifacts=artifacts
    )
    manifest_out = run_manifest.write(output_dir / f"{jobname}_run_manifest.json")
    report["run_manifest_path"] = str(manifest_out)
    return report


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    report = run_case(
        config_path=args.config, geometry_dir=args.geometry_dir, mesh_path=args.mesh,
        output_dir=args.output_dir, jobname=args.jobname, ccx=args.ccx,
        timeout_s=args.timeout, num_threads=args.threads,
    )
    print(json.dumps({
        "status": "ok" if report.get("passed") else "failed",
        "solver_ok": report.get("solver_ok"),
        "passed": report.get("passed"),
        "report": report.get("report_path"),
    }))
    if "validation" in report:
        for check in report["validation"]["checks"]:
            mark = "PASS" if check["passed"] else "FAIL"
            print(f"[{mark}] {check['name']}: {check['detail']}")
    for error in report["solver"].get("errors", []):
        print(f"SOLVER ERROR: {error}", file=sys.stderr)
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
