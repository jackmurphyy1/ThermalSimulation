"""Tests for case-configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from thermal_sim.config import CaseConfig, load_case_config

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_CONFIG = PROJECT_ROOT / "configs" / "benchmark_two_block.yaml"


def test_benchmark_config_loads() -> None:
    config = load_case_config(BENCHMARK_CONFIG)
    assert config.case.name == "benchmark_two_block"
    assert set(config.geometry.parameters) == {"baseplate", "heat_block"}
    assert config.geometry.parameters["heat_block"].size_m() == (0.04, 0.04, 0.01)
    assert config.materials["aluminum"].conductivity_si() == pytest.approx(205.0)
    assert config.mesh.global_size_m() == pytest.approx(0.0025)


def _minimal_config_dict() -> dict:
    return {
        "case": {"name": "t"},
        "geometry": {
            "parameters": {
                "baseplate": {"size": ["80 mm", "80 mm", "5 mm"]},
                "heat_block": {"size": ["40 mm", "40 mm", "10 mm"]},
            }
        },
        "materials": {"aluminum": {"conductivity": "205 W/(m*K)"}},
        "assignments": {"baseplate": "aluminum", "heat_block": "aluminum"},
        "heat_sources": [
            {
                "name": "p",
                "region": "heat_block",
                "type": "total_power_in_volume",
                "value": "10 W",
            }
        ],
        "boundaries": [
            {
                "name": "cold",
                "region": "baseplate_bottom",
                "type": "prescribed_temperature",
                "value": "25 degC",
            }
        ],
        "interfaces": [],
        "mesh": {"global_size": "2.5 mm"},
    }


def test_valid_minimal_config() -> None:
    assert CaseConfig.model_validate(_minimal_config_dict()).case.name == "t"


def test_unassigned_region_is_rejected() -> None:
    data = _minimal_config_dict()
    del data["assignments"]["heat_block"]
    with pytest.raises(ValidationError):
        CaseConfig.model_validate(data)


def test_heat_source_unknown_region_is_rejected() -> None:
    data = _minimal_config_dict()
    data["heat_sources"][0]["region"] = "does_not_exist"
    with pytest.raises(ValidationError):
        CaseConfig.model_validate(data)


def test_heat_source_wrong_units_is_rejected() -> None:
    data = _minimal_config_dict()
    data["heat_sources"][0]["value"] = "10 mm"
    with pytest.raises(ValidationError):
        CaseConfig.model_validate(data)


def test_prescribed_temperature_requires_value() -> None:
    data = _minimal_config_dict()
    del data["boundaries"][0]["value"]
    with pytest.raises(ValidationError):
        CaseConfig.model_validate(data)


def test_unknown_key_is_rejected() -> None:
    data = _minimal_config_dict()
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        CaseConfig.model_validate(data)
