"""Integration test for the case orchestrator.

Runs the full deck -> solve -> results -> validation pipeline on the coarse
benchmark mesh and asserts the run passes and produces a *valid JSON* report
(guards against non-serialisable numpy scalars leaking into the report).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = PROJECT_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _ccx_available() -> bool:
    from thermal_sim import solver

    try:
        solver.find_ccx_executable()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.integration
def test_run_case_coarse_end_to_end(tmp_path):
    import run_case

    geo = PROJECT_ROOT / "runs/benchmark_two_block/geometry"
    mesh = PROJECT_ROOT / "runs/benchmark_two_block/mesh/mesh_coarse.msh"
    if not (geo / "geometry_manifest.json").is_file() or not mesh.is_file():
        pytest.skip("coarse benchmark geometry/mesh not generated")
    if not _ccx_available():
        pytest.skip("ccx executable not available")

    report = run_case.run_case(
        config_path=PROJECT_ROOT / "configs/benchmark_two_block.yaml",
        geometry_dir=geo,
        mesh_path=mesh,
        output_dir=tmp_path / "case_coarse",
        jobname="thermal_coarse",
        timeout_s=600.0,
    )

    assert report["solver_ok"] is True
    assert report["passed"] is True

    # The written report must be valid JSON (no numpy scalars).
    report_path = Path(report["report_path"])
    loaded = json.loads(report_path.read_text())
    assert loaded["passed"] is True
    assert loaded["results"]["total_heat_flow_w"]["N_BASEPLATE_BOTTOM"] == pytest.approx(-10.0, abs=1e-3)
    names = {c["name"] for c in loaded["validation"]["checks"]}
    assert {"energy_balance", "interface_resistance", "conduction_bracket"} <= names
