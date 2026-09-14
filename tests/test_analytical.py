"""Tests for the CAD-derived analytical benchmark quantities.

All quantities are checked against hand-computed values for the two-block
benchmark geometry, so a regression in any derived number is caught without
needing FreeCAD or a solver.
"""

from __future__ import annotations

import pytest

from thermal_sim import analytical as A
from thermal_sim.config import CaseConfig

# Geometry as FreeCAD measures it: block 40x40x10 (z 5..15), plate 80x80x5.
_MANIFEST = {
    "solids": [
        {"name": "baseplate", "volume_m3": 3.2e-5,
         "bbox_mm": {"x_min": 0, "x_max": 80, "y_min": 0, "y_max": 80, "z_min": 0, "z_max": 5}},
        {"name": "heat_block", "volume_m3": 1.6e-5,
         "bbox_mm": {"x_min": 20, "x_max": 60, "y_min": 20, "y_max": 60, "z_min": 5, "z_max": 15}},
    ],
    "contact": {"area_m2": 1.6e-3, "area_mm2": 1600.0, "plane_z_mm": 5.0, "upper_solid": "heat_block"},
}


def _config(interface_value="0.2 K/W", interface_type="total_thermal_resistance"):
    raw = {
        "case": {"name": "benchmark_two_block"},
        "geometry": {
            "source": "parametric_freecad",
            "parameters": {
                "baseplate": {"size": ["80 mm", "80 mm", "5 mm"]},
                "heat_block": {"size": ["40 mm", "40 mm", "10 mm"], "placement": ["20 mm", "20 mm", "5 mm"]},
            },
        },
        "materials": {"aluminum": {"conductivity": "205 W/(m*K)"}},
        "assignments": {"baseplate": "aluminum", "heat_block": "aluminum"},
        "heat_sources": [
            {"name": "block_power", "region": "heat_block", "type": "total_power_in_volume", "value": "10 W"}
        ],
        "boundaries": [
            {"name": "cold_plate", "region": "baseplate_bottom", "type": "prescribed_temperature", "value": "25 degC"}
        ],
        "interfaces": [
            {"name": "block_to_plate", "side_a": "heat_block_bottom", "side_b": "baseplate_contact_top",
             "type": interface_type, "value": interface_value}
        ],
        "mesh": {"global_size": "2.5 mm"},
    }
    return CaseConfig.model_validate(raw)


def test_total_power_and_volumetric_generation():
    q = A.compute_benchmark_quantities(_config(), _MANIFEST)
    assert q.total_power_w == pytest.approx(10.0)
    src = q.sources[0]
    assert src.volume_m3 == pytest.approx(1.6e-5)
    # 10 W / 1.6e-5 m^3 = 625000 W/m^3.
    assert src.volumetric_generation_w_per_m3 == pytest.approx(625000.0)


def test_solid_volumes_and_conduction_resistance():
    q = A.compute_benchmark_quantities(_config(), _MANIFEST)
    by_name = {s.name: s for s in q.solids}

    block = by_name["heat_block"]
    assert block.volume_m3 == pytest.approx(1.6e-5)
    assert block.through_thickness_m == pytest.approx(0.010)
    assert block.conduction_area_m2 == pytest.approx(1.6e-3)
    # R = L/(k*A) = 0.01 / (205 * 1.6e-3).
    assert block.conduction_resistance_k_per_w == pytest.approx(0.010 / (205 * 1.6e-3))

    plate = by_name["baseplate"]
    assert plate.through_thickness_m == pytest.approx(0.005)
    assert plate.conduction_resistance_k_per_w == pytest.approx(0.005 / (205 * 1.6e-3))

    assert q.series_conduction_resistance_k_per_w == pytest.approx(
        block.conduction_resistance_k_per_w + plate.conduction_resistance_k_per_w
    )


def test_interface_conductance_and_expected_jump():
    q = A.compute_benchmark_quantities(_config(), _MANIFEST)
    iface = q.interfaces[0]
    assert iface.contact_area_m2 == pytest.approx(1.6e-3)
    assert iface.resistance_k_per_w == pytest.approx(0.2)
    # h_c = 1/(R*A) = 1/(0.2*1.6e-3) = 3125 W/(m^2*K).
    assert iface.conductance_w_per_m2_k == pytest.approx(3125.0)
    assert iface.total_conductance_w_per_k == pytest.approx(1.0 / 0.2)
    # Expected jump Q*R = 10*0.2 = 2 K.
    assert iface.power_through_w == pytest.approx(10.0)
    assert iface.expected_delta_t_k == pytest.approx(2.0)


def test_interface_resistance_from_contact_conductance():
    # h = 3125 W/(m^2*K) over 1.6e-3 m^2 -> R = 1/(h*A) = 0.2 K/W.
    config = _config(interface_value="3125 W/(m^2*K)", interface_type="contact_conductance")
    q = A.compute_benchmark_quantities(config, _MANIFEST)
    assert q.interfaces[0].resistance_k_per_w == pytest.approx(0.2)
    assert q.interfaces[0].expected_delta_t_k == pytest.approx(2.0)


def test_interface_resistance_from_area_normalized():
    # R'' = 0.2 K/W * 1.6e-3 m^2 = 3.2e-4 m^2*K/W -> R = R''/A = 0.2 K/W.
    config = _config(interface_value="3.2e-4 m^2*K/W", interface_type="area_normalized_resistance")
    q = A.compute_benchmark_quantities(config, _MANIFEST)
    assert q.interfaces[0].resistance_k_per_w == pytest.approx(0.2)


def test_format_summary_mentions_all_quantities():
    q = A.compute_benchmark_quantities(_config(), _MANIFEST)
    text = A.format_summary(q)
    assert "q''' = 625000" in text
    assert "R_cond" in text
    assert "h_c = 3125" in text
    assert "expected jump Q*R = 2 K" in text
