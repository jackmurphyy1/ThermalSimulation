"""Unit tests for the pure-Python helpers in ``scripts/run_freecad_fem_model.py``.

The script itself runs under FreeCAD's interpreter, but its unit-parsing helpers
are plain Python. The module guards its FreeCAD imports, so it can be loaded here
without FreeCAD, Gmsh, or CalculiX installed and the parsers exercised directly.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_freecad_fem_model.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("_fem_model_under_test", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fem = _load_module()


def test_parse_power_units():
    assert fem.parse_power_w("10 W") == pytest.approx(10.0)
    assert fem.parse_power_w("2.5 kW") == pytest.approx(2500.0)
    assert fem.parse_power_w("500 mW") == pytest.approx(0.5)


def test_parse_temperature_celsius_to_kelvin():
    assert fem.parse_temperature_k("25 degC") == pytest.approx(298.15)
    assert fem.parse_temperature_k("25 C") == pytest.approx(298.15)
    assert fem.parse_temperature_k("300 K") == pytest.approx(300.0)


def test_parse_temperature_rejects_unknown_unit():
    with pytest.raises(ValueError):
        fem.parse_temperature_k("25 furlongs")


def test_parse_conductivity_extracts_magnitude():
    assert fem.parse_conductivity_w_per_m_k("205 W/(m*K)") == pytest.approx(205.0)
    assert fem.parse_conductivity_w_per_m_k("0.5 W/m/K") == pytest.approx(0.5)


def test_parse_length_units():
    assert fem.parse_length_mm("40 mm") == pytest.approx(40.0)
    assert fem.parse_length_mm("4 cm") == pytest.approx(40.0)
    assert fem.parse_length_mm("0.04 m") == pytest.approx(40.0)


def test_freecad_imports_are_guarded():
    # Loading the module without FreeCAD must succeed with the bindings set None.
    assert fem.App is None
    assert fem.Part is None
    assert fem.ObjectsFem is None


def test_interface_conductance_total_resistance_uses_area():
    # 0.2 K/W over a 1.6e-3 m^2 contact -> h = 1/(R*A) = 3125 W/(m^2*K).
    interface = {"type": "total_thermal_resistance", "value": "0.2 K/W"}
    h, r = fem.interface_conductance_w_per_m2_k(interface, 1.6e-3)
    assert h == pytest.approx(3125.0)
    assert r == pytest.approx(0.2)


def test_interface_conductance_area_normalized_and_direct():
    h_area, r_area = fem.interface_conductance_w_per_m2_k(
        {"type": "area_normalized_resistance", "value": "3.2e-4 m^2*K/W"}, 1.6e-3
    )
    assert h_area == pytest.approx(3125.0)
    assert r_area is None
    h_dir, r_dir = fem.interface_conductance_w_per_m2_k(
        {"type": "contact_conductance", "value": "3125 W/(m^2*K)"}, 1.6e-3
    )
    assert h_dir == pytest.approx(3125.0)
    assert r_dir is None


def test_interface_conductance_si_to_freecad_mm_scale():
    # 3125 W/(m^2*K) expressed in FreeCAD's mm/mW units is 3.125 mW/(mm^2*K).
    assert 3125.0 * fem._CONDUCTANCE_SI_TO_FREECAD_MM == pytest.approx(3.125)


def test_interface_conductance_rejects_unknown_type():
    with pytest.raises(ValueError):
        fem.interface_conductance_w_per_m2_k({"type": "magic", "value": "1"}, 1.6e-3)
