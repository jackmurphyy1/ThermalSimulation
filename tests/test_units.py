"""Tests for SI-first unit parsing and conversion."""

from __future__ import annotations

import math

import pytest

from thermal_sim import units


def test_length_mm_to_m() -> None:
    assert units.length_to_m("40 mm") == pytest.approx(0.04)


def test_absolute_temperature_degc_to_kelvin() -> None:
    assert units.absolute_temperature_to_kelvin("25 degC") == pytest.approx(298.15)
    assert units.absolute_temperature_to_kelvin("298.15 K") == pytest.approx(298.15)


def test_conductivity_conversion() -> None:
    assert units.conductivity_to_si("205 W/(m*K)") == pytest.approx(205.0)


def test_resistance_kelvin_and_celsius_per_watt_equal() -> None:
    assert units.resistance_to_si("0.2 K/W") == pytest.approx(0.2)
    assert units.resistance_to_si("0.2 degC/W") == pytest.approx(0.2)


def test_volumetric_source_unit_scaling() -> None:
    assert units.volumetric_source_to_si("625000 W/m**3") == pytest.approx(625000.0)
    assert units.volumetric_source_to_si("10 W/mm**3") == pytest.approx(1.0e10, rel=1e-9)


def test_conductance_conversion() -> None:
    assert units.conductance_to_si("3125 W/(m**2*K)") == pytest.approx(3125.0)


def test_temperature_difference_kelvin_and_celsius_equal() -> None:
    assert units.temperature_difference_to_kelvin("2 K") == pytest.approx(2.0)
    assert units.temperature_difference_to_kelvin("2 delta_degC") == pytest.approx(2.0)
    assert units.temperature_difference_to_kelvin("2 degC") == pytest.approx(2.0)


def test_dimensionality_guard_rejects_wrong_units() -> None:
    with pytest.raises(units.UnitError):
        units.conductivity_to_si("40 mm")


def test_parse_quantity_rejects_unknown_unit() -> None:
    with pytest.raises(units.UnitError):
        units.parse_quantity("5 zorkmids")


def test_benchmark_derived_quantities() -> None:
    volume = 0.04 * 0.04 * 0.01
    q_vol = units.power_to_w("10 W") / volume
    assert q_vol == pytest.approx(625000.0)

    area = 0.04 * 0.04
    r_contact = units.resistance_to_si("0.2 K/W")
    h_contact = 1.0 / (r_contact * area)
    assert h_contact == pytest.approx(3125.0)

    delta_t = units.power_to_w("10 W") * r_contact
    assert delta_t == pytest.approx(2.0)

    r_slab = 0.005 / (205.0 * (0.08 * 0.08))
    assert math.isfinite(r_slab)
