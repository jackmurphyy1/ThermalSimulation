"""Structural tests for the Elmer SIF writer.

Elmer is NOT installed, so these tests only assert deterministic, structurally
correct SIF output and correct SI conversion -- never a successful solve. The
writer's own ``unverified`` flag and verification notes are asserted so the
"do not trust without checking" contract is enforced in CI.
"""

from __future__ import annotations

import pytest

from thermal_sim import elmer_writer as E
from thermal_sim.config import CaseConfig

_MANIFEST = {
    "solids": [
        {"name": "baseplate", "volume_m3": 3.2e-5},
        {"name": "heat_block", "volume_m3": 1.6e-5},
    ]
}


def _volumetric_config():
    raw = {
        "case": {"name": "elmer_case"},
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
            {
                "name": "block_to_plate",
                "side_a": "heat_block_bottom",
                "side_b": "baseplate_contact_top",
                "type": "total_thermal_resistance",
                "value": "0.2 K/W",
            }
        ],
        "mesh": {"global_size": "2.5 mm"},
    }
    return CaseConfig.model_validate(raw)


def test_writer_is_flagged_unverified(tmp_path):
    result = E.write_elmer_sif(_volumetric_config(), _MANIFEST, tmp_path)
    assert result.unverified is True
    assert result.verification_notes  # non-empty checklist
    # Contact resistance is not represented -> a warning must be raised.
    assert any("interface" in w.lower() for w in result.warnings)


def test_sif_structure_and_si_values(tmp_path):
    result = E.write_elmer_sif(_volumetric_config(), _MANIFEST, tmp_path)
    text = result.sif_path.read_text(encoding="utf-8")

    assert text.startswith("! Steady-state Heat Equation SIF -- UNVERIFIED")
    for section in ["Header", "Simulation", "Solver 1", "Equation 1", "Material 1", "Body Force 1", "Boundary Condition"]:
        assert section in text, section

    assert "Simulation Type = Steady State" in text
    # Conductivity in SI (205 W/(m*K)).
    assert "Heat Conductivity = 205" in text
    # Volumetric source: 10 W / 1.6e-5 m^3 = 625000 W/m^3.
    assert "Heat Source = 625000" in text
    # Prescribed temperature in kelvin (25 degC -> 298.15 K).
    assert "Temperature = 298.15" in text


def test_convection_and_flux_boundaries(tmp_path):
    raw = {
        "case": {"name": "elmer_mixed"},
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
            {"name": "top_flux", "region": "heat_block_top", "type": "surface_heat_flux", "value": "6250 W/m^2"}
        ],
        "boundaries": [
            {"name": "film", "region": "baseplate_bottom", "type": "convection",
             "coefficient": "500 W/(m^2*K)", "ambient": "25 degC"}
        ],
        "mesh": {"global_size": "2.5 mm"},
    }
    config = CaseConfig.model_validate(raw)
    result = E.write_elmer_sif(config, _MANIFEST, tmp_path)
    text = result.sif_path.read_text(encoding="utf-8")

    assert "Heat Transfer Coefficient = 500" in text
    assert "External Temperature = 298.15" in text
    assert "Heat Flux = 6250" in text


def test_output_is_deterministic(tmp_path):
    config = _volumetric_config()
    a = E.write_elmer_sif(config, _MANIFEST, tmp_path / "a").sif_path.read_text()
    b = E.write_elmer_sif(config, _MANIFEST, tmp_path / "b").sif_path.read_text()
    assert a == b
