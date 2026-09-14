"""Configuration models for the thermal simulation workflow."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from thermal_sim import units


@dataclass(frozen=True)
class PackageSpec:
    """Describe a Python package to probe."""

    import_name: str
    distribution_name: Optional[str] = None


@dataclass(frozen=True)
class ProbeSettings:
    """Default settings for the environment probe."""

    timeout_seconds: float = 8.0
    diagnostics_root: str = "runs/diagnostics"
    package_specs: Tuple[PackageSpec, ...] = (
        PackageSpec("numpy"),
        PackageSpec("scipy"),
        PackageSpec("pandas"),
        PackageSpec("matplotlib"),
        PackageSpec("pydantic"),
        PackageSpec("pint"),
        PackageSpec("yaml", "PyYAML"),
        PackageSpec("meshio"),
        PackageSpec("pytest"),
        PackageSpec("gmsh"),
        PackageSpec("FreeCAD"),
    )


class _StrictModel(BaseModel):
    """Base model that rejects unknown keys to catch config typos early."""

    model_config = ConfigDict(extra="forbid")


class CaseInfo(_StrictModel):
    """Top-level case metadata."""

    name: str
    analysis: str = "steady_state_thermal"
    units: str = "SI"

    @field_validator("analysis")
    @classmethod
    def _known_analysis(cls, value: str) -> str:
        allowed = {"steady_state_thermal"}
        if value not in allowed:
            raise ValueError(f"analysis must be one of {sorted(allowed)}, got {value!r}")
        return value


class BoxSpec(_StrictModel):
    """A parametric rectangular solid defined with explicit length units."""

    size: List[str] = Field(min_length=3, max_length=3)
    placement: List[str] = Field(default=["0 mm", "0 mm", "0 mm"], min_length=3, max_length=3)

    @field_validator("size", "placement")
    @classmethod
    def _lengths_parse(cls, value: List[str]) -> List[str]:
        for item in value:
            units.length_to_m(item)
        return value

    def size_m(self) -> Tuple[float, float, float]:
        """Return the box dimensions in meters."""

        x, y, z = (units.length_to_m(item) for item in self.size)
        return (x, y, z)

    def placement_m(self) -> Tuple[float, float, float]:
        """Return the box placement in meters."""

        x, y, z = (units.length_to_m(item) for item in self.placement)
        return (x, y, z)


class GeometrySpec(_StrictModel):
    """Geometry source and named parametric solids."""

    source: str = "parametric_freecad"
    parameters: Dict[str, BoxSpec]

    @field_validator("source")
    @classmethod
    def _known_source(cls, value: str) -> str:
        allowed = {"parametric_freecad"}
        if value not in allowed:
            raise ValueError(f"geometry.source must be one of {sorted(allowed)}, got {value!r}")
        return value


class MaterialSpec(_StrictModel):
    """A thermal material. Steady-state conduction needs conductivity only."""

    conductivity: str

    @field_validator("conductivity")
    @classmethod
    def _conductivity_parses(cls, value: str) -> str:
        units.conductivity_to_si(value)
        return value

    def conductivity_si(self) -> float:
        """Return conductivity in W/(m*K)."""

        return units.conductivity_to_si(self.conductivity)


class HeatSourceSpec(_StrictModel):
    """A heat input applied to a named volume region."""

    name: str
    region: str
    type: str
    value: str

    @model_validator(mode="after")
    def _value_matches_type(self) -> "HeatSourceSpec":
        if self.type in {"total_power_in_volume", "total_power"}:
            units.power_to_w(self.value)
        elif self.type == "volumetric_generation":
            units.volumetric_source_to_si(self.value)
        elif self.type == "surface_heat_flux":
            units.surface_flux_to_si(self.value)
        else:
            raise ValueError(f"unknown heat source type {self.type!r} for {self.name!r}")
        return self


class BoundarySpec(_StrictModel):
    """A heat-removal or prescribed boundary condition."""

    name: str
    region: str
    type: str
    value: Optional[str] = None
    ambient: Optional[str] = None
    coefficient: Optional[str] = None

    @model_validator(mode="after")
    def _value_matches_type(self) -> "BoundarySpec":
        if self.type == "prescribed_temperature":
            if self.value is None:
                raise ValueError(f"{self.name!r}: prescribed_temperature requires a value")
            units.absolute_temperature_to_kelvin(self.value)
        elif self.type == "convection":
            if self.coefficient is None or self.ambient is None:
                raise ValueError(
                    f"{self.name!r}: convection requires 'coefficient' and 'ambient'"
                )
            units.conductance_to_si(self.coefficient)
            units.absolute_temperature_to_kelvin(self.ambient)
        else:
            raise ValueError(f"unknown boundary type {self.type!r} for {self.name!r}")
        return self


class InterfaceSpec(_StrictModel):
    """A thermal interface between two contact faces."""

    name: str
    side_a: str
    side_b: str
    type: str
    value: str

    @model_validator(mode="after")
    def _value_matches_type(self) -> "InterfaceSpec":
        if self.type == "total_thermal_resistance":
            units.resistance_to_si(self.value)
        elif self.type == "area_normalized_resistance":
            units.area_resistance_to_si(self.value)
        elif self.type == "contact_conductance":
            units.conductance_to_si(self.value)
        elif self.type == "perfect_bond":
            pass
        else:
            raise ValueError(f"unknown interface type {self.type!r} for {self.name!r}")
        return self


class MeshRefinement(_StrictModel):
    """Local mesh refinement in a named region."""

    region: str
    size: str

    @field_validator("size")
    @classmethod
    def _size_parses(cls, value: str) -> str:
        units.length_to_m(value)
        return value

    def size_m(self) -> float:
        """Return the refinement characteristic length in meters."""

        return units.length_to_m(self.size)


class MeshSpec(_StrictModel):
    """Global mesh controls and local refinements."""

    global_size: str
    refinements: List[MeshRefinement] = Field(default_factory=list)

    @field_validator("global_size")
    @classmethod
    def _global_parses(cls, value: str) -> str:
        units.length_to_m(value)
        return value

    def global_size_m(self) -> float:
        """Return the global characteristic length in meters."""

        return units.length_to_m(self.global_size)


def _selector_resolves(selector: str, regions: set) -> bool:
    """True if a face selector begins with a known solid-region name."""

    return any(selector == r or selector.startswith(f"{r}_") for r in regions)


class CaseConfig(_StrictModel):
    """A complete, validated thermal-simulation case definition."""

    case: CaseInfo
    geometry: GeometrySpec
    materials: Dict[str, MaterialSpec]
    assignments: Dict[str, str]
    heat_sources: List[HeatSourceSpec] = Field(default_factory=list)
    boundaries: List[BoundarySpec] = Field(default_factory=list)
    interfaces: List[InterfaceSpec] = Field(default_factory=list)
    mesh: MeshSpec

    @model_validator(mode="after")
    def _cross_references_resolve(self) -> "CaseConfig":
        regions = set(self.geometry.parameters)

        for region, material_name in self.assignments.items():
            if region not in regions:
                raise ValueError(f"assignment references unknown region {region!r}")
            if material_name not in self.materials:
                raise ValueError(
                    f"assignment for {region!r} references unknown material {material_name!r}"
                )

        for region in regions:
            if region not in self.assignments:
                raise ValueError(f"region {region!r} has no material assignment")

        for source in self.heat_sources:
            if source.type == "surface_heat_flux":
                if not _selector_resolves(source.region, regions):
                    raise ValueError(
                        f"surface heat source {source.name!r} region "
                        f"{source.region!r} does not resolve to any known solid"
                    )
            elif source.region not in regions:
                raise ValueError(
                    f"heat source {source.name!r} references unknown region {source.region!r}"
                )

        return self


def load_case_config(path: Path) -> CaseConfig:
    """Load and validate a case configuration from a YAML file."""

    path = Path(path)
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError(f"case config {path} must be a mapping at the top level")
    return CaseConfig.model_validate(raw)
