"""Tests for the run-provenance manifest.

The pure builders (SI resolution, set mapping, file hashing) are tested with
synthetic inputs. Tool-version probing is injectable, so nothing here needs
FreeCAD, Gmsh, or CalculiX installed.
"""

from __future__ import annotations

import json

import pytest

from thermal_sim import manifest as M
from thermal_sim.calculix_writer import ContactAudit, WriterResult
from thermal_sim.config import CaseConfig


def _config():
    raw = {
        "case": {"name": "manifest_case"},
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
    return CaseConfig.model_validate(raw), raw


def _writer():
    contact = ContactAudit(
        name="block_to_plate",
        slave_surface="heat_block_bottom",
        master_surface="baseplate_contact_top",
        slave_area_mm2=1600.0,
        master_area_mm2=6400.0,
        contact_area_m2=1600.0e-6,
        resistance_k_per_w=0.2,
        conductance_w_per_m2k=1.0 / (0.2 * 1600.0e-6),
    )
    return WriterResult(
        inp_path=__import__("pathlib").Path("deck.inp"),
        jobname="job",
        element_type="C3D4",
        num_nodes=100,
        num_volume_elements=200,
        region_element_counts={"baseplate": 120, "heat_block": 80},
        sources=[],
        contacts=[contact],
        prescribed_temperatures_c={"baseplate_bottom": 25.0},
        total_applied_power_w=10.0,
    )


def test_resolved_si_quantities():
    config, _ = _config()
    si = M.resolved_si_quantities(config)
    assert si["materials"]["aluminum"]["conductivity_w_per_m_k"] == pytest.approx(205.0)
    assert si["heat_sources"][0]["power_w"] == pytest.approx(10.0)
    # 25 degC -> 298.15 K.
    assert si["boundaries"][0]["temperature_k"] == pytest.approx(298.15)
    assert si["interfaces"][0]["resistance_k_per_w"] == pytest.approx(0.2)


def test_region_set_map():
    config, _ = _config()
    mapping = M.region_set_map(config, _writer())
    assert mapping["region_elsets"]["heat_block"] == "E_HEAT_BLOCK"
    assert mapping["boundaries"]["cold_plate"]["nset"] == "N_BASEPLATE_BOTTOM"
    iface = mapping["interfaces"]["block_to_plate"]
    assert iface["slave"]["surface"] == "S_HEAT_BLOCK_BOTTOM"
    assert iface["master"]["surface"] == "S_BASEPLATE_CONTACT_TOP"


def test_surface_flux_source_maps_to_surface():
    raw = {
        "case": {"name": "flux_case"},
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
            {"name": "cold_plate", "region": "baseplate_bottom", "type": "prescribed_temperature", "value": "25 degC"}
        ],
        "mesh": {"global_size": "2.5 mm"},
    }
    config = CaseConfig.model_validate(raw)
    mapping = M.region_set_map(config, _writer())
    assert mapping["heat_sources"]["top_flux"]["surface"] == "S_HEAT_BLOCK_TOP"
    si = M.resolved_si_quantities(config)
    assert si["heat_sources"][0]["surface_flux_w_per_m2"] == pytest.approx(6250.0)


def test_convection_boundary_si():
    raw = {
        "case": {"name": "conv_case"},
        "geometry": {
            "source": "parametric_freecad",
            "parameters": {"baseplate": {"size": ["80 mm", "80 mm", "5 mm"]}},
        },
        "materials": {"aluminum": {"conductivity": "205 W/(m*K)"}},
        "assignments": {"baseplate": "aluminum"},
        "heat_sources": [
            {"name": "gen", "region": "baseplate", "type": "total_power_in_volume", "value": "10 W"}
        ],
        "boundaries": [
            {"name": "film", "region": "baseplate_bottom", "type": "convection",
             "coefficient": "500 W/(m^2*K)", "ambient": "25 degC"}
        ],
        "mesh": {"global_size": "2.5 mm"},
    }
    config = CaseConfig.model_validate(raw)
    si = M.resolved_si_quantities(config)
    film = si["boundaries"][0]
    assert film["coefficient_w_per_m2_k"] == pytest.approx(500.0)
    assert film["ambient_k"] == pytest.approx(298.15)


def test_file_record_hashes(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello", encoding="utf-8")
    record = M.file_record("input", f)
    assert record.exists
    assert record.size_bytes == 5
    # Known SHA-256 of "hello".
    assert record.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

    missing = M.file_record("input", tmp_path / "nope.txt")
    assert not missing.exists
    assert missing.sha256 is None


def test_build_manifest_injected_versions(tmp_path):
    config, raw = _config()
    writer = _writer()
    f = tmp_path / "config.yaml"
    f.write_text("name: x", encoding="utf-8")

    manifest = M.build_manifest(
        config=config,
        config_raw=raw,
        writer=writer,
        artifacts={"config": f},
        tool_versions={"gmsh": {"path": "/x/gmsh", "version": "4.15"}},
        notes=["unit test"],
    )
    out = manifest.write(tmp_path / "run_manifest.json")
    loaded = json.loads(out.read_text(encoding="utf-8"))

    assert loaded["case_name"] == "manifest_case"
    assert loaded["total_applied_power_w"] == 10.0
    assert loaded["tool_versions"]["gmsh"]["version"] == "4.15"
    assert loaded["files"][0]["role"] == "config"
    assert loaded["files"][0]["exists"] is True
    assert loaded["notes"] == ["unit test"]
