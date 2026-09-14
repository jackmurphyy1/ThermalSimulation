"""Tests for the CalculiX deck writer.

Pure helpers (geometry math, face lookup, card formatting, name sanitising) are
tested directly. An integration test builds a tiny two-tet mesh in memory,
writes it to a MSH file with meshio, and checks that the generated deck has the
expected keyword structure and unit-converted values.
"""

from __future__ import annotations

import numpy as np
import pytest

from thermal_sim import calculix_writer as cw


def test_tet_volume_unit_tet():
    points = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    )
    vol = cw._tet_volume_mm3(points, [1, 2, 3, 4])
    assert vol == pytest.approx(1.0 / 6.0)


def test_triangle_area_right_triangle():
    points = np.array([[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [0.0, 4.0, 0.0]])
    area = cw._triangle_area_mm2(points, (1, 2, 3))
    assert area == pytest.approx(6.0)


def test_element_card_wraps_c3d10():
    lines = cw._element_card_lines(5, list(range(1, 11)))  # 10 nodes
    assert lines[0].startswith("5, ")
    # 11 fields max on the first line (id + 10 nodes) -> single line here.
    assert len(lines) == 1
    lines2 = cw._element_card_lines(5, list(range(1, 21)))  # 20 nodes
    assert len(lines2) == 2


def test_sanitizers():
    assert cw._elset("heat_block") == "E_HEAT_BLOCK"
    assert cw._nset("baseplate_bottom") == "N_BASEPLATE_BOTTOM"
    assert cw._surf("heat_block_bottom") == "S_HEAT_BLOCK_BOTTOM"
    assert cw._mat("aluminum") == "M_ALUMINUM"


def test_scale_factors():
    # 205 W/(m*K) -> 0.205 W/(mm*K)
    assert 205.0 * cw._K_SI_TO_MM == pytest.approx(0.205)
    # 625000 W/m^3 -> 6.25e-4 W/mm^3
    assert 625000.0 * cw._QVOL_SI_TO_MM == pytest.approx(6.25e-4)
    # 3125 W/(m^2*K) -> 3.125e-3 W/(mm^2*K)
    assert 3125.0 * cw._H_SI_TO_MM == pytest.approx(3.125e-3)
    # 6250 W/m^2 -> 6.25e-3 W/mm^2
    assert 6250.0 * cw._QSURF_SI_TO_MM == pytest.approx(6.25e-3)


def _two_tet_mesh(path):
    """A block-over-plate-ish pair: two tets sharing no interface node.

    Not physically a benchmark, just enough topology to exercise the writer:
    a 'baseplate' tet and a 'heat_block' tet, a prescribed-temperature triangle
    on the baseplate and an interface triangle on each side.
    """

    import meshio

    points = np.array(
        [
            [0.0, 0.0, 0.0],   # 0
            [1.0, 0.0, 0.0],   # 1
            [0.0, 1.0, 0.0],   # 2
            [0.0, 0.0, 1.0],   # 3  (plate apex, z=1 interface corner)
            [0.4, 0.4, 1.0],   # 4  (block base, independent node at z=1)
            [1.0, 0.0, 1.0],   # 5
            [0.0, 1.0, 1.0],   # 6
            [0.3, 0.3, 2.0],   # 7  (block apex)
        ]
    )
    cells = [
        ("tetra", np.array([[0, 1, 2, 3], [4, 5, 6, 7]])),
        # baseplate bottom face (nodes 0,1,2) and interface faces.
        ("triangle", np.array([[0, 1, 2], [1, 2, 3], [4, 5, 6]])),
    ]
    # physical ids: 1=baseplate(3D),2=heat_block(3D),
    # 5=baseplate_bottom,6=baseplate_contact_top,7=heat_block_bottom
    cell_data = {
        "gmsh:physical": [
            np.array([1, 2]),
            np.array([5, 6, 7]),
        ]
    }
    field_data = {
        "baseplate": np.array([1, 3]),
        "heat_block": np.array([2, 3]),
        "baseplate_bottom": np.array([5, 2]),
        "baseplate_contact_top": np.array([6, 2]),
        "heat_block_bottom": np.array([7, 2]),
    }
    m = meshio.Mesh(points=points, cells=cells, cell_data=cell_data)
    m.field_data = field_data
    meshio.write(str(path), m, file_format="gmsh22", binary=False)


def _benchmark_config():
    from thermal_sim.config import CaseConfig

    raw = {
        "case": {"name": "unit_case"},
        "geometry": {
            "source": "parametric_freecad",
            "parameters": {
                "baseplate": {"size": ["1 mm", "1 mm", "1 mm"]},
                "heat_block": {"size": ["1 mm", "1 mm", "1 mm"], "placement": ["0 mm", "0 mm", "1 mm"]},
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


@pytest.mark.integration
def test_write_deck_structure(tmp_path):
    mesh_path = tmp_path / "tiny.msh"
    _two_tet_mesh(mesh_path)
    config = _benchmark_config()
    geometry_manifest = {
        "solids": [
            {"name": "baseplate", "volume_m3": 1e-9},
            {"name": "heat_block", "volume_m3": 1e-9},
        ]
    }

    result = cw.write_calculix_deck(
        mesh_path=mesh_path,
        config=config,
        geometry_manifest=geometry_manifest,
        output_dir=tmp_path / "solve",
        jobname="tiny",
    )
    text = result.inp_path.read_text()

    assert result.element_type == "C3D4"
    assert result.num_nodes == 8
    assert result.num_volume_elements == 2

    # Required keyword cards present.
    for card in [
        "*HEAT TRANSFER, STEADY STATE",
        "*CONDUCTIVITY",
        "*SURFACE, NAME=S_HEAT_BLOCK_BOTTOM, TYPE=ELEMENT",
        "*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR",
        "*GAP CONDUCTANCE",
        "*CONTACT PAIR, INTERACTION=IX_BLOCK_TO_PLATE, TYPE=SURFACE TO SURFACE",
        "*DFLUX",
        "*BOUNDARY",
    ]:
        assert card in text, card

    # Conductivity converted to mm-system (0.205 W/mm/K).
    assert "0.205" in text
    # Prescribed temperature in degC.
    assert result.prescribed_temperatures_c["baseplate_bottom"] == pytest.approx(25.0)

    # Contact: slave is the smaller face, conductance = 1/(R*A).
    contact = result.contacts[0]
    assert contact.slave_surface == "heat_block_bottom"
    expected_h = 1.0 / (0.2 * contact.contact_area_m2)
    assert contact.conductance_w_per_m2k == pytest.approx(expected_h)


def _flux_mesh(path):
    """Same topology as ``_two_tet_mesh`` plus a ``heat_block_top`` element face."""

    import meshio

    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
            [0.4, 0.4, 1.0],
            [1.0, 0.0, 1.0],
            [0.0, 1.0, 1.0],
            [0.3, 0.3, 2.0],
        ]
    )
    cells = [
        ("tetra", np.array([[0, 1, 2, 3], [4, 5, 6, 7]])),
        # baseplate_bottom, interface (plate side / block side), heat_block_top.
        ("triangle", np.array([[0, 1, 2], [1, 2, 3], [4, 5, 6], [5, 6, 7]])),
    ]
    cell_data = {
        "gmsh:physical": [np.array([1, 2]), np.array([5, 6, 7, 8])],
    }
    field_data = {
        "baseplate": np.array([1, 3]),
        "heat_block": np.array([2, 3]),
        "baseplate_bottom": np.array([5, 2]),
        "baseplate_contact_top": np.array([6, 2]),
        "heat_block_bottom": np.array([7, 2]),
        "heat_block_top": np.array([8, 2]),
    }
    m = meshio.Mesh(points=points, cells=cells, cell_data=cell_data)
    m.field_data = field_data
    meshio.write(str(path), m, file_format="gmsh22", binary=False)


@pytest.mark.integration
def test_write_deck_surface_flux(tmp_path):
    mesh_path = tmp_path / "flux.msh"
    _flux_mesh(mesh_path)

    from thermal_sim.config import CaseConfig

    raw = {
        "case": {"name": "flux_case"},
        "geometry": {
            "source": "parametric_freecad",
            "parameters": {
                "baseplate": {"size": ["1 mm", "1 mm", "1 mm"]},
                "heat_block": {"size": ["1 mm", "1 mm", "1 mm"], "placement": ["0 mm", "0 mm", "1 mm"]},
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
    config = CaseConfig.model_validate(raw)
    geometry_manifest = {
        "solids": [
            {"name": "baseplate", "volume_m3": 1e-9},
            {"name": "heat_block", "volume_m3": 1e-9},
        ]
    }

    result = cw.write_calculix_deck(
        mesh_path=mesh_path,
        config=config,
        geometry_manifest=geometry_manifest,
        output_dir=tmp_path / "solve",
        jobname="flux",
    )
    text = result.inp_path.read_text()

    source = result.sources[0]
    assert source.kind == "surface_flux"
    # Applied power = q'' * area; area from the tagged top triangle.
    mesh = cw._load_mesh(mesh_path)
    area_m2 = cw._surface_area_mm2(mesh, "heat_block_top") * cw._MM2_TO_M2
    assert source.surface_area_m2 == pytest.approx(area_m2)
    assert source.applied_power_w == pytest.approx(6250.0 * area_m2)
    assert result.total_applied_power_w == pytest.approx(6250.0 * area_m2)

    # *DFLUX face load addresses an element face (S1-S4), not a body flux (BF).
    assert "*DFLUX" in text
    dflux_line = text.splitlines()[text.splitlines().index("*DFLUX") + 1]
    assert ", S" in dflux_line and ", BF," not in dflux_line
    # Magnitude converted to the mm system: 6250 W/m^2 -> 6.25e-3 W/mm^2.
    assert "0.00625" in dflux_line
