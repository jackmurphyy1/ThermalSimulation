"""Deterministic Elmer solver-input-file (SIF) writer for steady-state heat.

.. warning::

   **UNVERIFIED against a running Elmer installation.** Elmer is *not* installed
   in this environment (see the environment probe report), so this writer has
   only been checked for deterministic, structurally-correct output -- never for
   a successful solve. CalculiX remains the default, verified solver
   (AGENTS 6.3: "Do not switch solvers merely to avoid diagnosing an
   installation problem"). Before trusting any SIF this module emits, confirm
   the items in :data:`VERIFICATION_NOTES` against the installed Elmer build.

What this module does
---------------------
Given a validated :class:`~thermal_sim.config.CaseConfig` and the geometry
manifest, it emits a syntactically-plausible steady-state Heat Equation SIF:

* one ``Body`` per solid region, each bound to a ``Material`` and (if it carries
  a volumetric source) a ``Body Force``,
* ``Material`` blocks with SI heat conductivity,
* ``Body Force`` blocks with the volumetric heat source,
* ``Boundary Condition`` blocks for prescribed temperature, convection, and
  surface heat flux.

Region and boundary *names* are written as comments next to the numeric IDs.
The numeric IDs are assigned deterministically from a sorted region list, but
the actual body/boundary numbering **must** be reconciled with the IDs that
``ElmerGrid`` produces when it converts the Gmsh mesh -- this is the single most
important thing to verify before use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import units
from .config import CaseConfig

_KELVIN_OFFSET = 273.15

#: Concrete, testable checklist a user must confirm against a real Elmer build.
VERIFICATION_NOTES: List[str] = [
    "Body/boundary numeric IDs must match ElmerGrid's conversion of the Gmsh "
    "physical groups; the IDs written here are name-sorted placeholders.",
    "Heat Source units: this writer emits volumetric power density (W/m^3) and "
    "sets Density = 1.0 so 'Heat Source' is numerically volumetric. Confirm this "
    "matches the installed Elmer's Heat Equation convention (some builds treat "
    "Heat Source as specific power, W/kg, scaled by Density).",
    "Convection uses 'Heat Transfer Coefficient' + 'External Temperature'; "
    "confirm these keyword names for the installed Heat Solver.",
    "Surface heat flux uses 'Heat Flux' (W/m^2) on a Boundary Condition; confirm "
    "sign convention (into vs out of the body).",
    "Thermal contact resistance across an internal interface is NOT emitted; "
    "Elmer needs a dedicated approach (e.g. a thin resistive layer or a "
    "mortar/contact boundary) that must be designed and verified separately.",
]


@dataclass
class ElmerWriteResult:
    sif_path: Path
    body_ids: Dict[str, int]
    boundary_ids: Dict[str, int]
    material_ids: Dict[str, int]
    unverified: bool = True
    verification_notes: List[str] = field(default_factory=lambda: list(VERIFICATION_NOTES))
    warnings: List[str] = field(default_factory=list)


def _fmt(value: float) -> str:
    return f"{value:.12g}"


def _volumetric_source_w_per_m3(
    config: CaseConfig, region: str, geometry_manifest: dict
) -> Optional[float]:
    """Volumetric power density (W/m^3) for a region, or ``None`` if unsourced."""

    volumes = {s["name"]: s["volume_m3"] for s in geometry_manifest["solids"]}
    total = 0.0
    found = False
    for source in config.heat_sources:
        if source.region != region:
            continue
        if source.type in ("total_power_in_volume", "total_power"):
            vol = volumes.get(region)
            if vol is None or vol <= 0.0:
                raise ValueError(f"region {region!r} has no positive CAD volume")
            total += units.power_to_w(source.value) / vol
            found = True
        elif source.type == "volumetric_generation":
            total += units.volumetric_source_to_si(source.value)
            found = True
    return total if found else None


def write_elmer_sif(
    config: CaseConfig,
    geometry_manifest: dict,
    output_dir: Path,
    mesh_dir: str = "mesh",
    filename: str = "case.sif",
) -> ElmerWriteResult:
    """Write a steady-state Heat Equation SIF. See the module warning: UNVERIFIED."""

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    warnings: List[str] = []

    regions = sorted(config.assignments)
    body_ids = {region: i + 1 for i, region in enumerate(regions)}
    material_names = sorted(config.materials)
    material_ids = {name: i + 1 for i, name in enumerate(material_names)}

    boundary_regions: List[str] = []
    for boundary in config.boundaries:
        boundary_regions.append(boundary.region)
    for source in config.heat_sources:
        if source.type == "surface_heat_flux":
            boundary_regions.append(source.region)
    boundary_ids = {region: i + 1 for i, region in enumerate(dict.fromkeys(boundary_regions))}

    if config.interfaces:
        warnings.append(
            "thermal interface(s) "
            + ", ".join(i.name for i in config.interfaces)
            + " not represented: Elmer contact resistance is not emitted (see "
            "VERIFICATION_NOTES)."
        )

    lines: List[str] = []
    lines.append("! Steady-state Heat Equation SIF -- UNVERIFIED (Elmer not installed).")
    lines.append("! Generated by thermal_sim.elmer_writer. Verify VERIFICATION_NOTES first.")
    lines.append("")
    lines.append("Header")
    lines.append(f'  Mesh DB "." "{mesh_dir}"')
    lines.append("End")
    lines.append("")
    lines.append("Simulation")
    lines.append("  Coordinate System = Cartesian")
    lines.append("  Simulation Type = Steady State")
    lines.append("  Steady State Max Iterations = 1")
    lines.append("  Output Intervals = 1")
    lines.append("End")
    lines.append("")

    # Bodies.
    body_force_ids: Dict[str, int] = {}
    next_bf = 1
    for region in regions:
        qvol = _volumetric_source_w_per_m3(config, region, geometry_manifest)
        if qvol is not None:
            body_force_ids[region] = next_bf
            next_bf += 1

    for region in regions:
        lines.append(f"Body {body_ids[region]}  ! {region}")
        lines.append("  Equation = 1")
        lines.append(f"  Material = {material_ids[config.assignments[region]]}")
        if region in body_force_ids:
            lines.append(f"  Body Force = {body_force_ids[region]}")
        lines.append("End")
        lines.append("")

    # Heat solver + equation.
    lines.append("Solver 1")
    lines.append("  Equation = Heat Equation")
    lines.append("  Variable = Temperature")
    lines.append("  Procedure = \"HeatSolve\" \"HeatSolver\"")
    lines.append("  Steady State Convergence Tolerance = 1.0e-7")
    lines.append("  Linear System Solver = Iterative")
    lines.append("  Linear System Iterative Method = BiCGStab")
    lines.append("  Linear System Convergence Tolerance = 1.0e-9")
    lines.append("  Linear System Max Iterations = 500")
    lines.append("  Nonlinear System Max Iterations = 1")
    lines.append("End")
    lines.append("")
    lines.append("Equation 1")
    lines.append("  Active Solvers(1) = 1")
    lines.append("End")
    lines.append("")

    # Materials. Density = 1 makes 'Heat Source' numerically volumetric (W/m^3);
    # see VERIFICATION_NOTES.
    for name in material_names:
        k = config.materials[name].conductivity_si()
        lines.append(f"Material {material_ids[name]}  ! {name}")
        lines.append(f"  Heat Conductivity = {_fmt(k)}")
        lines.append("  Density = 1.0")
        lines.append("End")
        lines.append("")

    # Body forces (volumetric heat).
    for region in regions:
        if region not in body_force_ids:
            continue
        qvol = _volumetric_source_w_per_m3(config, region, geometry_manifest)
        lines.append(f"Body Force {body_force_ids[region]}  ! {region}")
        lines.append(f"  Heat Source = {_fmt(qvol)}")
        lines.append("End")
        lines.append("")

    # Boundary conditions.
    for boundary in config.boundaries:
        bid = boundary_ids[boundary.region]
        lines.append(f"Boundary Condition {bid}  ! {boundary.name} on {boundary.region}")
        lines.append(f"  Target Boundaries(1) = {bid}")
        if boundary.type == "prescribed_temperature":
            temp_k = units.absolute_temperature_to_kelvin(boundary.value)
            lines.append(f"  Temperature = {_fmt(temp_k)}")
        elif boundary.type == "convection":
            h = units.conductance_to_si(boundary.coefficient)
            t_amb_k = units.absolute_temperature_to_kelvin(boundary.ambient)
            lines.append(f"  Heat Transfer Coefficient = {_fmt(h)}")
            lines.append(f"  External Temperature = {_fmt(t_amb_k)}")
        lines.append("End")
        lines.append("")

    for source in config.heat_sources:
        if source.type != "surface_heat_flux":
            continue
        bid = boundary_ids[source.region]
        qsurf = units.surface_flux_to_si(source.value)
        lines.append(f"Boundary Condition {bid}  ! {source.name} on {source.region}")
        lines.append(f"  Target Boundaries(1) = {bid}")
        lines.append(f"  Heat Flux = {_fmt(qsurf)}")
        lines.append("End")
        lines.append("")

    sif_path = output_dir / filename
    sif_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return ElmerWriteResult(
        sif_path=sif_path,
        body_ids=body_ids,
        boundary_ids=boundary_ids,
        material_ids=material_ids,
        warnings=warnings,
    )
