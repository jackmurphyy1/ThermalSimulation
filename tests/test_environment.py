"""Tests for environment-probe helpers that do not require external tools."""

from __future__ import annotations

from pathlib import Path

from thermal_sim.environment import (
    check_directory_writable,
    discover_freecad_locations,
    parse_version_text,
    unique_paths,
)


def test_parse_version_text_prefers_explicit_version_phrase() -> None:
    text = "FreeCAD 0.21.2, Libs: 0.21.2"
    assert parse_version_text(text) == "0.21.2"


def test_parse_version_text_handles_usage_with_semver() -> None:
    text = "Gmsh 4.11.1\nUsage: gmsh [options]"
    assert parse_version_text(text) == "4.11.1"


def test_unique_paths_preserves_order() -> None:
    paths = unique_paths([Path("/tmp/a"), Path("/tmp/a"), Path("/tmp/b")])
    assert paths == [Path("/tmp/a"), Path("/tmp/b")]


def test_check_directory_writable_round_trip(tmp_path: Path) -> None:
    result = check_directory_writable(tmp_path)
    assert result.writable is True
    assert result.error is None


def test_discover_freecad_locations_returns_paths() -> None:
    locations = discover_freecad_locations()
    assert all(isinstance(item, Path) for item in locations)
