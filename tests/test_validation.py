"""Tests for the physics-validation checks.

The individual check functions are pure and tested with synthetic inputs. An
integration test runs the full :func:`validate_case` against the real coarse
benchmark artifacts when they are present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from thermal_sim import validation as V
from thermal_sim.calculix_writer import ContactAudit

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_applied_power_pass_and_fail():
    assert V.check_applied_power(10.0, 10.0).passed
    assert not V.check_applied_power(9.0, 10.0).passed


def test_energy_balance_closes():
    check = V.check_energy_balance({"SINK": -10.0}, 10.0)
    assert check.passed
    bad = V.check_energy_balance({"SINK": -8.0}, 10.0)
    assert not bad.passed


def test_material_coverage_flags_missing():
    ok = V.check_material_coverage({"a": "al"}, ["al"], {"a": 100})
    assert ok.passed
    missing_mat = V.check_material_coverage({"a": "gold"}, ["al"], {"a": 100})
    assert not missing_mat.passed
    missing_region = V.check_material_coverage({}, ["al"], {"a": 100})
    assert not missing_region.passed
    empty = V.check_material_coverage({"a": "al"}, ["al"], {"a": 0})
    assert not empty.passed


def test_interface_coverage():
    class I:
        def __init__(self, name):
            self.name = name

    contact = ContactAudit("iface", "s", "m", 1.0, 2.0, 1e-6, 0.2, 3125.0)
    assert V.check_interface_coverage([I("iface")], [contact]).passed
    assert not V.check_interface_coverage([I("iface"), I("other")], [contact]).passed


def test_expected_and_measured_interface_delta_t():
    # h_c * A = 1/R ; R = 0.2 K/W -> dT = Q*R = 2 K for Q = 10 W.
    contact = ContactAudit(
        name="iface",
        slave_surface="s",
        master_surface="m",
        slave_area_mm2=1600.0,
        master_area_mm2=6400.0,
        contact_area_m2=1600.0e-6,
        resistance_k_per_w=0.2,
        conductance_w_per_m2k=1.0 / (0.2 * 1600.0e-6),
    )
    assert V.expected_interface_delta_t_k(contact, 10.0) == pytest.approx(2.0)

    # slave nodes at 27 C over x,y in [0,10]; master patch nodes at 25 C inside,
    # plus a cool shoulder node outside the footprint that must be excluded.
    temps = {1: 27.0, 2: 27.0, 10: 25.0, 11: 25.0, 99: 20.0}
    coords = {
        1: (0.0, 0.0, 5.0), 2: (10.0, 10.0, 5.0),
        10: (0.0, 0.0, 5.0), 11: (10.0, 10.0, 5.0),
        99: (80.0, 80.0, 5.0),
    }
    dt, n_slave, n_patch = V.measure_interface_delta_t([1, 2], [10, 11, 99], temps, coords)
    assert dt == pytest.approx(2.0)
    assert n_slave == 2 and n_patch == 2  # shoulder node 99 excluded


def test_interface_resistance_tolerance():
    assert V.check_interface_resistance(1.999, 2.0).passed
    assert not V.check_interface_resistance(2.5, 2.0).passed


def test_temperature_span_bracket():
    assert V.check_temperature_span_bracket(2.29, 2.0, 2.46).passed
    assert not V.check_temperature_span_bracket(5.0, 2.0, 2.46).passed


def test_convection_heat_out_and_surface_temp():
    import numpy as np
    from types import SimpleNamespace

    from thermal_sim import calculix_writer as cw

    # A flat 10 mm x 10 mm surface (100 mm^2 = 1e-4 m^2) held at 35 degC.
    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ]
    )
    mesh = cw._MeshData(
        points=points,
        element_type="tetra",
        ccx_type="C3D4",
        elements=[],
        region_elements={},
        surface_triangles={"top": [(1, 2, 3), (1, 3, 4)]},
    )
    results = SimpleNamespace(temperatures_c={1: 35.0, 2: 35.0, 3: 35.0, 4: 35.0})
    config = SimpleNamespace(
        boundaries=[
            SimpleNamespace(
                name="film",
                region="top",
                type="convection",
                coefficient="1000 W/(m^2*K)",
                ambient="25 degC",
            )
        ]
    )

    flows = V.convective_heat_out(config, mesh, results)
    assert len(flows) == 1
    flow = flows[0]
    assert flow.area_m2 == pytest.approx(1e-4)
    assert flow.t_surface_c == pytest.approx(35.0)
    # Q = h * A * dT = 1000 * 1e-4 * 10 = 1.0 W.
    assert flow.q_out_w == pytest.approx(1.0)

    # Surface temperature check: predicted rise = Q / (h*A) = 10 K.
    assert V.check_convection_surface_temp(flow, q_through_w=1.0).passed
    assert not V.check_convection_surface_temp(flow, q_through_w=2.0).passed


def test_mesh_convergence():
    converged = V.check_mesh_convergence([("coarse", 2.30), ("medium", 2.29), ("fine", 2.288)])
    assert converged.passed
    diverging = V.check_mesh_convergence([("coarse", 2.0), ("fine", 2.6)])
    assert not diverging.passed
    assert not V.check_mesh_convergence([("only", 1.0)]).passed


@pytest.mark.integration
def test_validate_real_coarse_case():
    from thermal_sim import calculix_writer as cw, results as R
    from thermal_sim.config import load_case_config

    geo = PROJECT_ROOT / "runs/benchmark_two_block/geometry/geometry_manifest.json"
    mesh = PROJECT_ROOT / "runs/benchmark_two_block/mesh/mesh_coarse.msh"
    out = PROJECT_ROOT / "runs/benchmark_two_block/solve_coarse"
    if not (geo.is_file() and mesh.is_file() and (out / "thermal_coarse.dat").is_file()):
        pytest.skip("coarse benchmark artifacts not generated")

    config = load_case_config(PROJECT_ROOT / "configs/benchmark_two_block.yaml")
    manifest = json.loads(geo.read_text())
    writer = cw.write_calculix_deck(
        mesh_path=mesh, config=config, geometry_manifest=manifest,
        output_dir=out, jobname="thermal_coarse",
    )
    data = R.load_results(out / "thermal_coarse.dat", out / "thermal_coarse.frd")
    report = V.validate_case(config, manifest, writer, data, mesh)
    assert report.passed, report.summary()
    names = {c.name for c in report.checks}
    assert {"energy_balance", "interface_resistance", "conduction_bracket"} <= names
