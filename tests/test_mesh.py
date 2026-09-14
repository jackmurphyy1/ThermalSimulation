"""Tests for the Gmsh meshing module.

Pure selector/matching/quality logic is tested directly. A self-contained
integration test builds a small two-solid STEP with Gmsh and meshes it, so it
needs no FreeCAD and no pre-generated artifacts.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from thermal_sim import mesh as meshmod


REGIONS = ["baseplate", "heat_block"]


def test_parse_face_selector_positions():
    assert meshmod.parse_face_selector("heat_block_bottom", REGIONS) == ("heat_block", "min_z")
    assert meshmod.parse_face_selector("baseplate_contact_top", REGIONS) == ("baseplate", "max_z")
    assert meshmod.parse_face_selector("baseplate_bottom", REGIONS) == ("baseplate", "min_z")


def test_parse_face_selector_unknown_region():
    with pytest.raises(ValueError, match="does not start with any known region"):
        meshmod.parse_face_selector("mystery_top", REGIONS)


def test_parse_face_selector_unsupported_position():
    with pytest.raises(ValueError, match="unsupported position"):
        meshmod.parse_face_selector("heat_block_side", REGIONS)


def test_parse_face_selector_prefers_longest_region():
    regions = ["block", "heat_block"]
    assert meshmod.parse_face_selector("heat_block_bottom", regions) == ("heat_block", "min_z")


def _solid(name, com, vol, bbox=None):
    if bbox is None:
        bbox = {
            "x_min": 0, "x_max": 10, "y_min": 0, "y_max": 10, "z_min": 0, "z_max": 10,
        }
    return {"name": name, "center_of_mass_mm": list(com), "volume_mm3": vol, "bbox_mm": bbox}


def test_match_volumes_to_regions_ok():
    manifest = [
        _solid("baseplate", (40, 40, 2.5), 32000.0),
        _solid("heat_block", (40, 40, 10.0), 16000.0),
    ]
    volumes = [
        (7, (40.0, 40.0, 10.0), 16000.0),
        (3, (40.0, 40.0, 2.5), 32000.0),
    ]
    mapping = meshmod._match_volumes_to_regions(volumes, manifest)
    assert mapping == {"baseplate": 3, "heat_block": 7}


def test_match_volumes_to_regions_ambiguous():
    manifest = [_solid("baseplate", (40, 40, 2.5), 32000.0)]
    volumes = [
        (1, (40.0, 40.0, 2.5), 32000.0),
        (2, (40.0, 40.0, 2.5), 32000.0),
    ]
    with pytest.raises(ValueError, match="matched 2 meshed volumes"):
        meshmod._match_volumes_to_regions(volumes, manifest)


def test_quality_warnings_thin_region_and_bad_quality():
    thin = _solid(
        "film", (0, 0, 0), 1.0,
        bbox={"x_min": 0, "x_max": 40, "y_min": 0, "y_max": 40, "z_min": 0, "z_max": 1.0},
    )
    sizing = meshmod.Sizing(global_size_mm=2.5)
    warnings = meshmod._quality_warnings(
        manifest_solids=[thin],
        sizing=sizing,
        min_quality=-0.1,
        low_quality_count=5,
        low_quality_threshold=0.1,
    )
    joined = " ".join(warnings)
    assert "invalid or degenerate" in joined
    assert "below quality threshold" in joined
    assert "through" in joined


def test_mesh_presets_are_monotone():
    coarse = meshmod.MESH_PRESETS["coarse"]
    medium = meshmod.MESH_PRESETS["medium"]
    fine = meshmod.MESH_PRESETS["fine"]
    assert coarse[0] > medium[0] > fine[0]
    assert coarse[1] > medium[1] > fine[1]


def _write_two_block_step(path: Path) -> None:
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("twoblock")
        gmsh.model.occ.addBox(0, 0, 0, 80, 80, 5)
        gmsh.model.occ.addBox(20, 20, 5, 40, 40, 10)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


@pytest.mark.integration
def test_build_mesh_end_to_end(tmp_path):
    step = tmp_path / "two_block.step"
    _write_two_block_step(step)

    manifest_solids = [
        _solid(
            "baseplate", (40, 40, 2.5), 32000.0,
            bbox={"x_min": 0, "x_max": 80, "y_min": 0, "y_max": 80, "z_min": 0, "z_max": 5},
        ),
        _solid(
            "heat_block", (40, 40, 10.0), 16000.0,
            bbox={"x_min": 20, "x_max": 60, "y_min": 20, "y_max": 60, "z_min": 5, "z_max": 15},
        ),
    ]
    surface_selectors = {
        "heat_block_bottom": "heat_block_bottom",
        "baseplate_contact_top": "baseplate_contact_top",
        "baseplate_bottom": "baseplate_bottom",
    }
    sizing = meshmod.Sizing(
        global_size_mm=4.0,
        refine_size_mm=2.0,
        refine_selectors=("heat_block_bottom", "baseplate_contact_top"),
    )
    result = meshmod.build_mesh(
        step_path=step,
        manifest_solids=manifest_solids,
        surface_selectors=surface_selectors,
        sizing=sizing,
        order=1,
        level="coarse",
        output_dir=tmp_path / "mesh",
    )

    assert result.mesh_path.is_file()
    assert result.manifest_path.is_file()
    assert result.num_nodes > 0

    group_names = {g.name for g in result.groups}
    assert {"baseplate", "heat_block"} <= group_names
    assert {"heat_block_bottom", "baseplate_contact_top", "baseplate_bottom"} <= group_names

    # Volume tets exist and are valid.
    assert result.elements_by_type.get("Tetrahedron 4", 0) > 0
    assert result.min_quality > 0.0

    # Interface sides keep independent nodes (contact-ready).
    import meshio

    m = meshio.read(str(result.mesh_path))
    name_by_id = {v[0]: k for k, v in m.field_data.items()}
    phys = m.cell_data["gmsh:physical"]
    side_nodes = {"heat_block_bottom": set(), "baseplate_contact_top": set()}
    for block_index, cell in enumerate(m.cells):
        if cell.type != "triangle":
            continue
        for tri, pid in zip(cell.data, phys[block_index]):
            name = name_by_id[pid]
            if name in side_nodes:
                side_nodes[name].update(tri.tolist())
    shared = side_nodes["heat_block_bottom"] & side_nodes["baseplate_contact_top"]
    assert shared == set()
