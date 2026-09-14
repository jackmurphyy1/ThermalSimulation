"""Automated physics validation for the steady-state thermal benchmark.

A solver that exits ``0`` proves nothing. This module turns the AGENTS
validation checklist into explicit, individually-reported checks:

* total applied heat matches the requested power,
* a heat-removal path exists and the steady-state energy balance closes
  (heat out == -heat in),
* every meshed region has a material and every boundary/interface was applied,
* all temperatures are finite and none fall below the coldest prescribed sink,
* the interface temperature jump matches the analytical ``dT = Q * R``,
* the overall temperature span sits inside an analytical conduction bracket,
* and (across a refinement series) the solution is mesh-converged.

Each check returns a :class:`Check`; :func:`validate_case` assembles them into a
:class:`ValidationReport` whose ``passed`` flag is the AND of every check.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import calculix_writer as _cw
from . import units
from .calculix_writer import ContactAudit, WriterResult
from .config import CaseConfig
from .results import ResultsData

_MM2_TO_M2 = 1e-6
_MM_TO_M = 1e-3
_KELVIN_OFFSET = 273.15


@dataclass
class Check:
    name: str
    passed: bool
    detail: str
    expected: Optional[float] = None
    actual: Optional[float] = None
    tolerance: Optional[float] = None

    def __post_init__(self) -> None:
        # Comparisons against numpy-derived floats yield numpy.bool_/float64,
        # which are not JSON-serialisable; coerce to native Python types.
        self.passed = bool(self.passed)
        self.detail = str(self.detail)
        if self.expected is not None:
            self.expected = float(self.expected)
        if self.actual is not None:
            self.actual = float(self.actual)
        if self.tolerance is not None:
            self.tolerance = float(self.tolerance)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class ValidationReport:
    checks: List[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks) and bool(self.checks)

    def add(self, check: Check) -> None:
        self.checks.append(check)

    def to_dict(self) -> Dict[str, object]:
        return {"passed": self.passed, "checks": [c.to_dict() for c in self.checks]}

    def summary(self) -> str:
        lines = []
        for check in self.checks:
            mark = "PASS" if check.passed else "FAIL"
            lines.append(f"[{mark}] {check.name}: {check.detail}")
        lines.append(f"Overall: {'PASS' if self.passed else 'FAIL'}")
        return "\n".join(lines)


def _rel_error(actual: float, expected: float) -> float:
    denom = abs(expected)
    if denom == 0.0:
        return abs(actual)
    return abs(actual - expected) / denom


# --------------------------------------------------------------------------- #
# Individual checks
# --------------------------------------------------------------------------- #
def check_applied_power(applied_w: float, expected_w: float, rel_tol: float = 1e-3) -> Check:
    err = _rel_error(applied_w, expected_w)
    return Check(
        name="applied_power",
        passed=err <= rel_tol,
        detail=f"applied {applied_w:.6g} W vs requested {expected_w:.6g} W (rel err {err:.2e})",
        expected=expected_w,
        actual=applied_w,
        tolerance=rel_tol,
    )


def check_energy_balance(
    total_heat_flow_w: Dict[str, float], applied_w: float, rel_tol: float = 1e-3
) -> Check:
    removed = sum(total_heat_flow_w.values())  # reaction fluxes are negative
    residual = applied_w + removed
    err = _rel_error(-removed, applied_w) if applied_w else abs(residual)
    return Check(
        name="energy_balance",
        passed=err <= rel_tol,
        detail=(
            f"heat in {applied_w:.6g} W, heat out {removed:.6g} W, "
            f"residual {residual:.3e} W (rel err {err:.2e})"
        ),
        expected=applied_w,
        actual=-removed,
        tolerance=rel_tol,
    )


def check_finite_temperatures(results: ResultsData) -> Check:
    bad = [n for n, t in results.temperatures_c.items() if not math.isfinite(t)]
    return Check(
        name="finite_temperatures",
        passed=not bad,
        detail=(
            f"all {len(results.temperatures_c)} nodal temperatures finite"
            if not bad
            else f"{len(bad)} non-finite temperatures (e.g. node {bad[0]})"
        ),
    )


def check_temperature_floor(
    results: ResultsData, min_prescribed_c: float, slack_c: float = 1e-2
) -> Check:
    stats = results.stats()
    passed = stats.min_c >= min_prescribed_c - slack_c
    return Check(
        name="temperature_floor",
        passed=passed,
        detail=(
            f"min temperature {stats.min_c:.4f} degC at node {stats.min_node} "
            f"vs coldest sink {min_prescribed_c:.4f} degC"
        ),
        expected=min_prescribed_c,
        actual=stats.min_c,
        tolerance=slack_c,
    )


def check_material_coverage(
    assignments: Dict[str, str],
    materials: Sequence[str],
    region_element_counts: Dict[str, int],
) -> Check:
    missing_region = [r for r in region_element_counts if r not in assignments]
    empty_region = [r for r, c in region_element_counts.items() if c <= 0]
    missing_material = [
        assignments[r] for r in region_element_counts
        if r in assignments and assignments[r] not in materials
    ]
    problems = []
    if missing_region:
        problems.append(f"regions without material: {missing_region}")
    if missing_material:
        problems.append(f"unknown materials: {missing_material}")
    if empty_region:
        problems.append(f"regions with no elements: {empty_region}")
    return Check(
        name="material_coverage",
        passed=not problems,
        detail="; ".join(problems)
        or f"all {len(region_element_counts)} meshed regions have a valid material",
    )


def check_boundary_coverage(config: CaseConfig) -> Check:
    sinks = [b for b in config.boundaries if b.type in ("prescribed_temperature", "convection")]
    sources = list(config.heat_sources)
    problems = []
    if not sources:
        problems.append("no heat source defined")
    if not sinks:
        problems.append("no heat-removal path (prescribed temperature or convection)")
    return Check(
        name="boundary_coverage",
        passed=not problems,
        detail="; ".join(problems)
        or f"{len(sources)} heat source(s), {len(sinks)} heat-removal path(s)",
    )


def check_interface_coverage(
    interfaces: Sequence, contacts: Sequence[ContactAudit]
) -> Check:
    requested = {i.name for i in interfaces}
    applied = {c.name for c in contacts}
    missing = requested - applied
    return Check(
        name="interface_coverage",
        passed=not missing,
        detail=(
            f"all {len(requested)} interface(s) emitted"
            if not missing
            else f"interfaces not emitted: {sorted(missing)}"
        ),
    )


def expected_interface_delta_t_k(contact: ContactAudit, q_through_w: float) -> float:
    """Analytical jump ``dT = Q / (h_c * A) = Q * R`` across the interface."""

    conductance_w_per_k = contact.conductance_w_per_m2k * contact.contact_area_m2
    if conductance_w_per_k <= 0.0:
        raise ValueError("non-positive interface conductance")
    return q_through_w / conductance_w_per_k


def measure_interface_delta_t(
    slave_nodes: Sequence[int],
    master_nodes: Sequence[int],
    temperatures: Dict[int, float],
    coordinates: Dict[int, Tuple[float, float, float]],
    pad_mm: float = 1e-6,
) -> Tuple[float, int, int]:
    """Slave-side mean temperature minus master temperature over the slave footprint.

    Restricting the master average to the slave's (x, y) footprint removes the
    cool shoulder of an oversized master face, isolating the true contact jump.
    """

    slave_present = [n for n in slave_nodes if n in temperatures]
    if not slave_present:
        raise ValueError("no slave-side temperatures available")
    xs = [coordinates[n][0] for n in slave_present if n in coordinates]
    ys = [coordinates[n][1] for n in slave_present if n in coordinates]
    if not xs or not ys:
        raise ValueError("slave-side coordinates unavailable for footprint")
    xmin, xmax = min(xs) - pad_mm, max(xs) + pad_mm
    ymin, ymax = min(ys) - pad_mm, max(ys) + pad_mm

    t_slave = sum(temperatures[n] for n in slave_present) / len(slave_present)
    patch = [
        n
        for n in master_nodes
        if n in temperatures
        and n in coordinates
        and xmin <= coordinates[n][0] <= xmax
        and ymin <= coordinates[n][1] <= ymax
    ]
    if not patch:
        raise ValueError("no master nodes fall within the slave footprint")
    t_master = sum(temperatures[n] for n in patch) / len(patch)
    return t_slave - t_master, len(slave_present), len(patch)


def check_interface_resistance(
    measured_dt_k: float, expected_dt_k: float, rel_tol: float = 0.05
) -> Check:
    err = _rel_error(measured_dt_k, expected_dt_k)
    return Check(
        name="interface_resistance",
        passed=err <= rel_tol,
        detail=(
            f"interface dT {measured_dt_k:.4f} K vs analytical {expected_dt_k:.4f} K "
            f"(rel err {err:.2e})"
        ),
        expected=expected_dt_k,
        actual=measured_dt_k,
        tolerance=rel_tol,
    )


@dataclass
class ConvectionFlow:
    name: str
    region: str
    h_w_per_m2k: float
    area_m2: float
    t_surface_c: float
    t_ambient_c: float
    q_out_w: float


def _area_weighted_surface_temp_c(
    mesh: "_cw._MeshData", group: str, temperatures_c: Dict[int, float]
) -> Tuple[float, float]:
    """Return (area-weighted mean surface temperature [degC], area [m^2])."""

    total_area_mm2 = 0.0
    weighted = 0.0
    for triple in mesh.surface_triangles[group]:
        area = _cw._triangle_area_mm2(mesh.points, triple)
        tri_temp = sum(temperatures_c[n] for n in triple) / 3.0
        total_area_mm2 += area
        weighted += area * tri_temp
    if total_area_mm2 <= 0.0:
        raise ValueError(f"surface group {group!r} has zero area")
    return weighted / total_area_mm2, total_area_mm2 * _MM2_TO_M2


def convective_heat_out(
    config: CaseConfig, mesh: "_cw._MeshData", results: ResultsData
) -> List[ConvectionFlow]:
    """Integrate ``q'' = h (T_s - T_amb)`` over every convection boundary.

    Uses the solved nodal field, so the returned ``q_out_w`` is an independent
    measurement of the heat leaving through each film -- not a value taken from
    the deck.
    """

    flows: List[ConvectionFlow] = []
    for boundary in config.boundaries:
        if boundary.type != "convection":
            continue
        h = units.conductance_to_si(boundary.coefficient)
        t_amb = units.absolute_temperature_to_kelvin(boundary.ambient) - _KELVIN_OFFSET
        t_surface, area_m2 = _area_weighted_surface_temp_c(
            mesh, boundary.region, results.temperatures_c
        )
        q_out = h * area_m2 * (t_surface - t_amb)
        flows.append(
            ConvectionFlow(
                name=boundary.name,
                region=boundary.region,
                h_w_per_m2k=h,
                area_m2=area_m2,
                t_surface_c=t_surface,
                t_ambient_c=t_amb,
                q_out_w=q_out,
            )
        )
    return flows


def check_convection_surface_temp(
    flow: ConvectionFlow, q_through_w: float, rel_tol: float = 0.02
) -> Check:
    """The area-mean film temperature must satisfy ``T_s = T_amb + Q/(h*A)``.

    This is the physics test for convection: it uses the *known* ``h``, ``A`` and
    applied power to predict the surface temperature and compares it against the
    solved field, so a wrong film coefficient or unit slip is caught.
    """

    denom = flow.h_w_per_m2k * flow.area_m2
    if denom <= 0.0:
        return Check("convection_surface_temp", False, f"{flow.name}: non-positive h*A")
    predicted_rise = q_through_w / denom
    measured_rise = flow.t_surface_c - flow.t_ambient_c
    err = _rel_error(measured_rise, predicted_rise)
    return Check(
        name="convection_surface_temp",
        passed=err <= rel_tol,
        detail=(
            f"{flow.name}: mean surface {flow.t_surface_c:.4f} degC "
            f"(rise {measured_rise:.4f} K) vs analytical {flow.t_ambient_c + predicted_rise:.4f} degC "
            f"(rise {predicted_rise:.4f} K, rel err {err:.2e})"
        ),
        expected=predicted_rise,
        actual=measured_rise,
        tolerance=rel_tol,
    )


def analytical_span_bracket_k(
    config: CaseConfig,
    geometry_manifest: dict,
    contact: ContactAudit,
    q_through_w: float,
    source_region: str,
    sink_region_solid: str,
) -> Tuple[float, float]:
    """Return (lower, upper) analytical bounds for ``Tmax - Tcold``.

    Lower bound: the interface jump alone (conduction through the solids
    ignored). Upper bound: the interface jump plus 1-D series conduction of the
    full power through each solid over the contact footprint -- an overestimate,
    because internal generation and lateral spreading both reduce the true rise.
    """

    interface_dt = expected_interface_delta_t_k(contact, q_through_w)
    area_m2 = contact.contact_area_m2

    solids = {s["name"]: s for s in geometry_manifest["solids"]}
    series = 0.0
    for region in (source_region, sink_region_solid):
        solid = solids.get(region)
        if solid is None:
            continue
        bbox = solid["bbox_mm"]
        thickness_m = (bbox["z_max"] - bbox["z_min"]) * _MM_TO_M
        material_name = config.assignments[region]
        k = config.materials[material_name].conductivity_si()
        series += q_through_w * thickness_m / (k * area_m2)

    return interface_dt, interface_dt + series


def check_temperature_span_bracket(
    measured_span_k: float, lower_k: float, upper_k: float, slack: float = 0.05
) -> Check:
    lo = lower_k * (1.0 - slack)
    hi = upper_k * (1.0 + slack)
    passed = lo <= measured_span_k <= hi
    return Check(
        name="conduction_bracket",
        passed=passed,
        detail=(
            f"temperature span {measured_span_k:.4f} K within analytical "
            f"bracket [{lower_k:.4f}, {upper_k:.4f}] K (+-{slack:.0%})"
        ),
        expected=0.5 * (lower_k + upper_k),
        actual=measured_span_k,
    )


def check_mesh_convergence(
    values: Sequence[Tuple[str, float]], rel_tol: float = 0.02
) -> Check:
    """Check a coarse->fine series has converged (last relative change small)."""

    if len(values) < 2:
        return Check(
            name="mesh_convergence",
            passed=False,
            detail=f"need >= 2 meshes, got {len(values)}",
        )
    changes = []
    for (label_a, a), (label_b, b) in zip(values[:-1], values[1:]):
        denom = abs(b) if b else 1.0
        changes.append((label_a, label_b, abs(b - a) / denom))
    last = changes[-1][2]
    detail = ", ".join(f"{la}->{lb}: {c:.2%}" for la, lb, c in changes)
    return Check(
        name="mesh_convergence",
        passed=last <= rel_tol,
        detail=f"successive change ({detail}); finest step {last:.2%}",
        expected=rel_tol,
        actual=last,
        tolerance=rel_tol,
    )


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def _coldest_prescribed_c(config: CaseConfig) -> Optional[float]:
    temps = [
        units.absolute_temperature_to_kelvin(b.value) - _KELVIN_OFFSET
        for b in config.boundaries
        if b.type == "prescribed_temperature" and b.value is not None
    ]
    return min(temps) if temps else None


def validate_case(
    config: CaseConfig,
    geometry_manifest: dict,
    writer: WriterResult,
    results: ResultsData,
    mesh_path: Path,
    q_through_w: Optional[float] = None,
) -> ValidationReport:
    """Run every applicable check for a single solved benchmark case."""

    report = ValidationReport()
    expected_power = sum(units.power_to_w(s.value) for s in config.heat_sources
                         if s.type in ("total_power_in_volume", "total_power"))
    if expected_power == 0.0:
        expected_power = writer.total_applied_power_w
    applied = writer.total_applied_power_w
    q_through = q_through_w if q_through_w is not None else applied

    report.add(check_applied_power(applied, expected_power))

    mesh = _cw._load_mesh(Path(mesh_path))
    conv_flows = convective_heat_out(config, mesh, results)

    # Energy balance combines prescribed-temperature reaction fluxes (negative)
    # with the heat integrated out through every convective film.
    flows = dict(results.total_heat_flow_w)
    for flow in conv_flows:
        flows[f"convection:{flow.name}"] = -flow.q_out_w
    report.add(check_energy_balance(flows, applied))

    report.add(check_finite_temperatures(results))
    report.add(check_boundary_coverage(config))
    report.add(
        check_material_coverage(
            config.assignments, list(config.materials.keys()), writer.region_element_counts
        )
    )
    report.add(check_interface_coverage(config.interfaces, writer.contacts))

    floor = _coldest_prescribed_c(config)
    prescribed_floor = floor
    if floor is None and conv_flows:
        floor = min(flow.t_ambient_c for flow in conv_flows)
    if floor is not None:
        report.add(check_temperature_floor(results, floor))

    stats = results.stats()

    for flow in conv_flows:
        report.add(check_convection_surface_temp(flow, q_through))

    for contact in writer.contacts:
        slave_nodes, master_nodes = _interface_node_sets(
            mesh_path, contact.slave_surface, contact.master_surface
        )
        try:
            measured_dt, n_slave, n_patch = measure_interface_delta_t(
                slave_nodes, master_nodes, results.temperatures_c, results.coordinates_mm
            )
        except ValueError as exc:
            report.add(Check("interface_resistance", False, f"{contact.name}: {exc}"))
            continue
        expected_dt = expected_interface_delta_t_k(contact, q_through)
        check = check_interface_resistance(measured_dt, expected_dt)
        check.detail = f"{contact.name} ({n_slave} slave / {n_patch} patch nodes): " + check.detail
        report.add(check)

    if writer.contacts and prescribed_floor is not None:
        contact = writer.contacts[0]
        source_region = config.heat_sources[0].region if config.heat_sources else ""
        source_solid = _owning_solid_of_face(config, source_region, geometry_manifest)
        sink_solid = _owning_solid_of_face(config, contact.master_surface, geometry_manifest)
        lower, upper = analytical_span_bracket_k(
            config, geometry_manifest, contact, q_through, source_solid, sink_solid
        )
        report.add(check_temperature_span_bracket(stats.max_c - floor, lower, upper))

    return report


def _interface_node_sets(
    mesh_path: Path, slave_group: str, master_group: str
) -> Tuple[List[int], List[int]]:
    mesh = _cw._load_mesh(Path(mesh_path))
    return _cw._surface_nodes(mesh, slave_group), _cw._surface_nodes(mesh, master_group)


def _owning_solid_of_face(config: CaseConfig, face_group: str, geometry_manifest: dict) -> str:
    """Best-effort map an interface face group to the solid region it belongs to."""

    regions = [s["name"] for s in geometry_manifest["solids"]]
    for region in sorted(regions, key=len, reverse=True):
        if face_group.startswith(region):
            return region
    return regions[0] if regions else ""
