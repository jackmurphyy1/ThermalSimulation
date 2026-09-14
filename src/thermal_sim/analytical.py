"""Analytical benchmark quantities derived directly from the CAD geometry.

The AGENTS benchmark requires the software to *calculate from the actual CAD
geometry* (not from hard-coded numbers):

* solid volume,
* contact area,
* volumetric heat generation,
* interface conductance,
* expected contact temperature jump,
* and a simple analytical conduction resistance.

This module consolidates all of them in one place. Every quantity is taken from
the geometry manifest (volumes, contact area, bounding boxes measured by FreeCAD)
and the validated config (powers, conductivities, interface resistance), and
converted to SI. Nothing here runs a solver -- these are the closed-form
expectations a solved run is checked against.

For the two-block benchmark the results are:

* total block power ``10 W``,
* volumetric generation ``10 W / 1.6e-5 m^3 = 6.25e5 W/m^3``,
* interface conductance ``1 / (0.2 K/W * 1.6e-3 m^2) = 3125 W/(m^2*K)``,
* expected interface jump ``Q * R = 10 * 0.2 = 2 K``,
* block 1-D conduction resistance ``L/(kA) = 0.01 / (205 * 1.6e-3) = 0.0305 K/W``,
* plate 1-D conduction resistance ``0.005 / (205 * 1.6e-3) = 0.0152 K/W``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from . import units
from .config import CaseConfig

_MM_TO_M = 1e-3


@dataclass
class SolidQuantities:
    """Per-solid quantities measured from CAD plus a 1-D conduction resistance."""

    name: str
    material: str
    volume_m3: float
    conductivity_w_per_m_k: float
    through_thickness_m: float
    conduction_area_m2: float
    conduction_resistance_k_per_w: float

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class SourceQuantities:
    """A heat source resolved against the CAD volume it is applied to."""

    name: str
    region: str
    type: str
    power_w: float
    volume_m3: Optional[float] = None
    volumetric_generation_w_per_m3: Optional[float] = None
    surface_flux_w_per_m2: Optional[float] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class InterfaceQuantities:
    """Interface conductance and expected temperature jump from CAD contact area."""

    name: str
    side_a: str
    side_b: str
    contact_area_m2: float
    resistance_k_per_w: float
    conductance_w_per_m2_k: float
    total_conductance_w_per_k: float
    power_through_w: float
    expected_delta_t_k: float

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class BenchmarkQuantities:
    case_name: str
    total_power_w: float
    solids: List[SolidQuantities] = field(default_factory=list)
    sources: List[SourceQuantities] = field(default_factory=list)
    interfaces: List[InterfaceQuantities] = field(default_factory=list)
    series_conduction_resistance_k_per_w: float = 0.0
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "case_name": self.case_name,
            "total_power_w": self.total_power_w,
            "solids": [s.to_dict() for s in self.solids],
            "sources": [s.to_dict() for s in self.sources],
            "interfaces": [i.to_dict() for i in self.interfaces],
            "series_conduction_resistance_k_per_w": self.series_conduction_resistance_k_per_w,
            "notes": self.notes,
        }


def _through_thickness_m(bbox_mm: Dict[str, float]) -> float:
    """Through-thickness (z-extent) of a solid's bounding box, in meters."""

    return (bbox_mm["z_max"] - bbox_mm["z_min"]) * _MM_TO_M


def interface_resistance_k_per_w(interface, contact_area_m2: float) -> float:
    """Resolve any interface spec type to a total resistance in K/W."""

    if interface.type == "total_thermal_resistance":
        return units.resistance_to_si(interface.value)
    if interface.type == "area_normalized_resistance":
        return units.area_resistance_to_si(interface.value) / contact_area_m2
    if interface.type == "contact_conductance":
        return 1.0 / (units.conductance_to_si(interface.value) * contact_area_m2)
    if interface.type == "perfect_bond":
        return 0.0
    raise ValueError(f"unsupported interface type {interface.type!r}")


def _total_applied_power_w(config: CaseConfig, volumes_m3: Dict[str, float]) -> float:
    total = 0.0
    for source in config.heat_sources:
        if source.type in ("total_power_in_volume", "total_power"):
            total += units.power_to_w(source.value)
        elif source.type == "volumetric_generation":
            vol = volumes_m3.get(source.region, 0.0)
            total += units.volumetric_source_to_si(source.value) * vol
        elif source.type == "surface_heat_flux":
            # Surface area is a mesh quantity, not in the geometry manifest, so
            # the applied power for a pure-flux source is reported by the deck
            # writer instead; it is not part of the CAD-only analytical summary.
            continue
    return total


def compute_benchmark_quantities(
    config: CaseConfig, geometry_manifest: dict
) -> BenchmarkQuantities:
    """Derive every analytical benchmark quantity from CAD + config.

    Parameters
    ----------
    config:
        The validated case configuration (powers, conductivities, interface R).
    geometry_manifest:
        The FreeCAD-produced manifest with per-solid ``volume_m3`` / ``bbox_mm``
        and the measured ``contact`` area.
    """

    solids_by_name = {s["name"]: s for s in geometry_manifest["solids"]}
    volumes_m3 = {name: s["volume_m3"] for name, s in solids_by_name.items()}
    notes: List[str] = []

    contact = geometry_manifest.get("contact") or {}
    contact_area_m2 = contact.get("area_m2")

    total_power_w = _total_applied_power_w(config, volumes_m3)

    # --- Per-solid: volume (from CAD) + 1-D conduction resistance L/(k*A). ---
    solids: List[SolidQuantities] = []
    for name in sorted(config.assignments):
        solid = solids_by_name.get(name)
        if solid is None:
            continue
        material = config.assignments[name]
        k = config.materials[material].conductivity_si()
        thickness_m = _through_thickness_m(solid["bbox_mm"])
        # The natural 1-D cross-section is the contact footprint through which
        # heat flows to/from the interface. Fall back to a cube face if there is
        # no interface in the model.
        area_m2 = contact_area_m2
        if area_m2 is None or area_m2 <= 0.0:
            area_m2 = (solid["volume_m3"] / thickness_m) if thickness_m > 0 else 0.0
            notes.append(
                f"{name}: no contact area available; conduction area estimated "
                "from volume/thickness."
            )
        r_cond = thickness_m / (k * area_m2) if (k > 0 and area_m2 > 0) else 0.0
        solids.append(
            SolidQuantities(
                name=name,
                material=material,
                volume_m3=solid["volume_m3"],
                conductivity_w_per_m_k=k,
                through_thickness_m=thickness_m,
                conduction_area_m2=area_m2,
                conduction_resistance_k_per_w=r_cond,
            )
        )

    series_r = sum(s.conduction_resistance_k_per_w for s in solids)

    # --- Sources: volumetric generation from CAD volume. ---
    sources: List[SourceQuantities] = []
    for source in config.heat_sources:
        if source.type in ("total_power_in_volume", "total_power"):
            power = units.power_to_w(source.value)
            vol = volumes_m3.get(source.region)
            qvol = (power / vol) if (vol and vol > 0) else None
            sources.append(
                SourceQuantities(
                    name=source.name, region=source.region, type=source.type,
                    power_w=power, volume_m3=vol, volumetric_generation_w_per_m3=qvol,
                )
            )
        elif source.type == "volumetric_generation":
            qvol = units.volumetric_source_to_si(source.value)
            vol = volumes_m3.get(source.region)
            power = qvol * vol if vol else None
            sources.append(
                SourceQuantities(
                    name=source.name, region=source.region, type=source.type,
                    power_w=power or 0.0, volume_m3=vol,
                    volumetric_generation_w_per_m3=qvol,
                )
            )
        elif source.type == "surface_heat_flux":
            sources.append(
                SourceQuantities(
                    name=source.name, region=source.region, type=source.type,
                    power_w=0.0, surface_flux_w_per_m2=units.surface_flux_to_si(source.value),
                )
            )

    # --- Interfaces: conductance + expected temperature jump from CAD area. ---
    interfaces: List[InterfaceQuantities] = []
    for interface in config.interfaces:
        if contact_area_m2 is None or contact_area_m2 <= 0.0:
            notes.append(
                f"interface {interface.name!r}: no CAD contact area; skipping "
                "conductance and jump."
            )
            continue
        r = interface_resistance_k_per_w(interface, contact_area_m2)
        total_conductance = (1.0 / r) if r > 0 else float("inf")
        conductance_per_area = total_conductance / contact_area_m2
        # In a series path (source -> interface -> sink) all applied power
        # crosses the single interface at steady state.
        power_through = total_power_w
        expected_dt = power_through * r
        interfaces.append(
            InterfaceQuantities(
                name=interface.name,
                side_a=interface.side_a,
                side_b=interface.side_b,
                contact_area_m2=contact_area_m2,
                resistance_k_per_w=r,
                conductance_w_per_m2_k=conductance_per_area,
                total_conductance_w_per_k=total_conductance,
                power_through_w=power_through,
                expected_delta_t_k=expected_dt,
            )
        )

    return BenchmarkQuantities(
        case_name=config.case.name,
        total_power_w=total_power_w,
        solids=solids,
        sources=sources,
        interfaces=interfaces,
        series_conduction_resistance_k_per_w=series_r,
        notes=notes,
    )


def format_summary(q: BenchmarkQuantities) -> str:
    """A compact human-readable report of the analytical quantities."""

    lines = [f"Analytical benchmark quantities for {q.case_name!r}:"]
    lines.append(f"  total applied power: {q.total_power_w:.6g} W")
    for s in q.sources:
        if s.volumetric_generation_w_per_m3 is not None:
            lines.append(
                f"  source {s.name!r}: {s.power_w:.6g} W over CAD volume "
                f"{s.volume_m3:.6g} m^3 -> q''' = "
                f"{s.volumetric_generation_w_per_m3:.6g} W/m^3"
            )
        elif s.surface_flux_w_per_m2 is not None:
            lines.append(f"  source {s.name!r}: surface flux {s.surface_flux_w_per_m2:.6g} W/m^2")
    for s in q.solids:
        lines.append(
            f"  solid {s.name!r}: V={s.volume_m3:.6g} m^3, L={s.through_thickness_m:.6g} m, "
            f"A={s.conduction_area_m2:.6g} m^2, k={s.conductivity_w_per_m_k:.6g} W/(m*K) "
            f"-> R_cond = {s.conduction_resistance_k_per_w:.6g} K/W"
        )
    lines.append(
        f"  series conduction resistance: "
        f"{q.series_conduction_resistance_k_per_w:.6g} K/W"
    )
    for i in q.interfaces:
        lines.append(
            f"  interface {i.name!r}: A={i.contact_area_m2:.6g} m^2, R={i.resistance_k_per_w:.6g} K/W "
            f"-> h_c = {i.conductance_w_per_m2_k:.6g} W/(m^2*K); "
            f"expected jump Q*R = {i.expected_delta_t_k:.6g} K"
        )
    for note in q.notes:
        lines.append(f"  note: {note}")
    return "\n".join(lines)
