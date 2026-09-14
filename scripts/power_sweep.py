"""Sweep the block power and plot hotspot temperature rise vs power.

For each power level this re-solves the two-block benchmark through the validated
deck-based workflow (:func:`run_case.run_case`) and records the peak (hotspot)
temperature and the interface temperature jump. Because the mesh does not depend
on the load, a single pre-built mesh is reused for every solve.

The hotspot rise is measured against the prescribed cold-plate temperature (the
"thermal ground", 25 degC for the benchmark). Steady-state conduction is linear,
so the rise is expected to follow ``delta_T = R_total * Q`` -- a straight line
through the origin; the script fits that slope and overlays it, and marks the
nominal design power (10 W).

Outputs (under ``--output-dir``): ``power_sweep.json``, ``power_sweep.csv`` and,
when Matplotlib is available, ``power_sweep_delta_t.png``.

Example
-------
    .venv/bin/python scripts/power_sweep.py \\
        --config configs/benchmark_two_block.yaml \\
        --geometry-dir runs/benchmark_two_block/geometry \\
        --mesh runs/benchmark_two_block/mesh/mesh_medium.msh \\
        --output-dir runs/benchmark_two_block/power_sweep \\
        --powers 2 4 6 8 10 12 15 20
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from thermal_sim import units  # noqa: E402
import run_case  # noqa: E402

_DEFAULT_POWERS = (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0)
_DEFAULT_DESIGN_POWER_W = 10.0


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--geometry-dir", type=Path, required=True)
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--powers",
        type=float,
        nargs="+",
        default=list(_DEFAULT_POWERS),
        help="block power values in watts to sweep",
    )
    parser.add_argument(
        "--design-power",
        type=float,
        default=_DEFAULT_DESIGN_POWER_W,
        help="nominal design power in watts, marked on the plot",
    )
    parser.add_argument("--ccx", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--threads", type=int, default=None)
    return parser.parse_args(argv)


def _ground_temperature_c(config_raw: dict) -> float:
    """Return the prescribed cold-plate ('thermal ground') temperature in degC."""

    for boundary in config_raw.get("boundaries") or []:
        if boundary.get("type") == "prescribed_temperature":
            kelvin = units.absolute_temperature_to_kelvin(boundary["value"])
            return kelvin - 273.15
    raise SystemExit("no prescribed_temperature boundary found to use as thermal ground")


def _heat_source_region(config_raw: dict) -> str:
    sources = config_raw.get("heat_sources") or []
    if not sources:
        raise SystemExit("config has no heat_sources to sweep")
    return sources[0].get("name", "heat_source")


def _write_power_config(base_raw: dict, power_w: float, out_path: Path) -> Path:
    """Write a copy of the config with the first heat source set to ``power_w``."""

    config = json.loads(json.dumps(base_raw))  # deep copy of plain YAML data
    sources = config.get("heat_sources") or []
    if not sources:
        raise SystemExit("config has no heat_sources to sweep")
    sources[0]["value"] = f"{power_w:g} W"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(config, handle, sort_keys=False)
    return out_path


def _interface_dt(report: dict) -> Optional[float]:
    for check in report.get("validation", {}).get("checks", []):
        if check["name"] == "interface_resistance":
            return check["actual"]
    return None


def _fit_slope_through_origin(points: List[Tuple[float, float]]) -> Optional[float]:
    """Least-squares slope of ``y = m x`` (forced through the origin)."""

    sxx = sum(x * x for x, _ in points)
    if sxx == 0.0:
        return None
    sxy = sum(x * y for x, y in points)
    return sxy / sxx


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    base_raw = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    ground_c = _ground_temperature_c(base_raw)
    source_name = _heat_source_region(base_raw)
    config_dir = args.output_dir / "configs"

    rows: List[dict] = []
    for power_w in args.powers:
        case_config = _write_power_config(
            base_raw, power_w, config_dir / f"power_{power_w:g}W.yaml"
        )
        report = run_case.run_case(
            config_path=case_config,
            geometry_dir=args.geometry_dir,
            mesh_path=args.mesh,
            output_dir=args.output_dir / f"case_{power_w:g}W",
            jobname=f"thermal_{power_w:g}W",
            ccx=args.ccx,
            timeout_s=args.timeout,
            num_threads=args.threads,
        )
        if not (report.get("solver_ok") and "results" in report):
            raise SystemExit(
                f"solve failed at {power_w:g} W; see {report.get('report_path')}"
            )
        results = report["results"]
        max_c = results["max_temp_c"]
        row = {
            "power_w": power_w,
            "max_temp_c": max_c,
            "min_temp_c": results["min_temp_c"],
            "hotspot_rise_k": max_c - ground_c,
            "interface_dt_k": _interface_dt(report),
            "total_heat_flow_w": results["total_heat_flow_w"],
            "passed": report.get("passed", False),
        }
        rows.append(row)
        print(json.dumps({
            "power_w": power_w,
            "hotspot_rise_k": round(row["hotspot_rise_k"], 5),
            "interface_dt_k": None if row["interface_dt_k"] is None else round(row["interface_dt_k"], 5),
            "max_temp_c": round(max_c, 5),
        }))

    rise_points = [(r["power_w"], r["hotspot_rise_k"]) for r in rows]
    fit_slope = _fit_slope_through_origin(rise_points)

    csv_path = args.output_dir / "power_sweep.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "power_w", "max_temp_c", "min_temp_c", "hotspot_rise_k",
                "interface_dt_k", "total_heat_flow_w", "passed",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    plot_path: Optional[str] = None
    try:
        from thermal_sim import plotting

        out = plotting.plot_power_sweep(
            rise_points,
            args.output_dir / "power_sweep_delta_t.png",
            fit_slope_k_per_w=fit_slope,
            design_power_w=args.design_power,
            ylabel=f"hotspot rise above {ground_c:g} degC ground (K)",
            title="Two-block benchmark: hotspot rise vs block power",
        )
        plot_path = str(out)
    except RuntimeError as exc:
        print(f"NOTE: skipping plot ({exc})")

    summary = {
        "config": str(args.config),
        "mesh": str(args.mesh),
        "ground_temp_c": ground_c,
        "heat_source": source_name,
        "design_power_w": args.design_power,
        "fit_slope_k_per_w": fit_slope,
        "points": rows,
        "csv": str(csv_path),
        "plot": plot_path,
    }
    report_path = args.output_dir / "power_sweep.json"
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(json.dumps({
        "status": "ok",
        "fit_slope_k_per_w": None if fit_slope is None else round(fit_slope, 6),
        "report": str(report_path),
        "csv": str(csv_path),
        "plot": plot_path,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
