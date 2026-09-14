"""Deterministic CalculiX (.inp) deck writer for steady-state thermal cases.

Consumes a Gmsh MSH file (via meshio) plus a validated :class:`CaseConfig` and
the geometry manifest, and emits a CalculiX input deck whose keyword syntax has
been verified against the installed CalculiX 2.23 build.

Unit convention
---------------
Mesh coordinates come from FreeCAD/Gmsh in **millimetres**, so the whole deck
uses a consistent mm-based system:

======================  =========================  ==================
quantity                SI unit                    deck unit
======================  =========================  ==================
length                  m                          mm      (x1e3)
conductivity ``k``      W/(m*K)                    W/(mm*K)  (x1e-3)
volumetric source       W/m^3                      W/mm^3    (x1e-9)
gap conductance ``h``   W/(m^2*K)                  W/(mm^2*K) (x1e-6)
temperature             K / degC                   degC
======================  =========================  ==================

The analysis is purely conductive (no radiation, no temperature-dependent
properties), so temperatures are carried in degrees Celsius, matching the
benchmark's 25 degC cold plate and the reference results.

Thermal contact (verified with CalculiX 2.23) uses::

    *SURFACE, TYPE=ELEMENT      (element-face based, per side)
    *SURFACE INTERACTION
    *SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR
    *GAP CONDUCTANCE
    *CONTACT PAIR, TYPE=SURFACE TO SURFACE   (slave, master)

The two interface sides carry independent nodes (the geometry is a non-fused
compound), which is what makes a finite temperature jump possible.
"""

from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import meshio

from . import units
from .config import CaseConfig


# SI -> mm-system scale factors.
_K_SI_TO_MM = 1e-3        # W/(m*K)  -> W/(mm*K)
_QVOL_SI_TO_MM = 1e-9     # W/m^3    -> W/mm^3
_QSURF_SI_TO_MM = 1e-6    # W/m^2    -> W/mm^2
_H_SI_TO_MM = 1e-6        # W/(m^2*K)-> W/(mm^2*K)
_MM2_TO_M2 = 1e-6
_MM3_TO_M3 = 1e-9
_KELVIN_OFFSET = 273.15

# Contact stiffness for the (mechanically inert) LINEAR pressure-overclosure.
_CONTACT_STIFFNESS = 1.0e7
# Relative tolerance when checking meshed volume vs CAD volume, and contact area.
_VOLUME_TOL = 1e-2
_AREA_TOL = 1e-2

# CalculiX C3D4/C3D10 face definitions by corner-node local indices (0-based).
_TET_FACE_CORNERS: Tuple[Tuple[int, int, int], ...] = (
    (0, 1, 2),  # S1
    (0, 3, 1),  # S2
    (1, 3, 2),  # S3
    (2, 3, 0),  # S4
)

_CCX_TET_TYPE = {"tetra": "C3D4", "tetra10": "C3D10"}
_CCX_TET_CORNERS = 4


@dataclass
class ContactAudit:
    name: str
    slave_surface: str
    master_surface: str
    slave_area_mm2: float
    master_area_mm2: float
    contact_area_m2: float
    resistance_k_per_w: Optional[float]
    conductance_w_per_m2k: float


@dataclass
class SourceAudit:
    name: str
    region: str
    power_w: float
    cad_volume_m3: float
    meshed_volume_m3: float
    volumetric_source_w_per_m3: float
    applied_power_w: float
    kind: str = "volumetric"
    surface_area_m2: float = 0.0
    surface_flux_w_per_m2: float = 0.0


@dataclass
class WriterResult:
    inp_path: Path
    jobname: str
    element_type: str
    num_nodes: int
    num_volume_elements: int
    region_element_counts: Dict[str, int]
    sources: List[SourceAudit]
    contacts: List[ContactAudit]
    prescribed_temperatures_c: Dict[str, float]
    total_applied_power_w: float
    warnings: List[str] = field(default_factory=list)


@dataclass
class _MeshData:
    points: "meshio._mesh.numpy.ndarray"
    element_type: str  # meshio type: tetra / tetra10
    ccx_type: str
    elements: List[Tuple[int, str, List[int]]]  # (elem_id, region, node_ids 1-based)
    region_elements: Dict[str, List[int]]        # region -> [elem_id]
    surface_triangles: Dict[str, List[Tuple[int, int, int]]]  # group -> [corner node ids 1-based]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_mesh(mesh_path: Path) -> _MeshData:
    mesh = meshio.read(str(mesh_path))
    id_to_name = {int(v[0]): name for name, v in mesh.field_data.items()}
    phys = mesh.cell_data.get("gmsh:physical")
    if phys is None:
        raise ValueError(f"{mesh_path} has no 'gmsh:physical' cell data")

    tet_type = None
    for block in mesh.cells:
        if block.type in _CCX_TET_TYPE:
            if tet_type is not None and tet_type != block.type:
                raise ValueError("mixed tetra orders are not supported")
            tet_type = block.type
    if tet_type is None:
        raise ValueError(f"{mesh_path} contains no tetrahedra")

    elements: List[Tuple[int, str, List[int]]] = []
    region_elements: Dict[str, List[int]] = {}
    surface_triangles: Dict[str, List[Tuple[int, int, int]]] = {}

    next_eid = 1
    for block_index, block in enumerate(mesh.cells):
        block_phys = phys[block_index]
        if block.type == tet_type:
            for cell, pid in zip(block.data, block_phys):
                region = id_to_name[int(pid)]
                node_ids = [int(n) + 1 for n in cell]
                elements.append((next_eid, region, node_ids))
                region_elements.setdefault(region, []).append(next_eid)
                next_eid += 1
        elif block.type in ("triangle", "triangle6"):
            for cell, pid in zip(block.data, block_phys):
                name = id_to_name[int(pid)]
                corners = tuple(int(n) + 1 for n in cell[:3])
                surface_triangles.setdefault(name, []).append(corners)

    return _MeshData(
        points=mesh.points,
        element_type=tet_type,
        ccx_type=_CCX_TET_TYPE[tet_type],
        elements=elements,
        region_elements=region_elements,
        surface_triangles=surface_triangles,
    )


def _build_face_lookup(mesh: _MeshData) -> Dict[frozenset, Tuple[int, str]]:
    """Map a corner-node triple to the (element, CalculiX face) that owns it."""

    lookup: Dict[frozenset, Tuple[int, str]] = {}
    for eid, _region, nodes in mesh.elements:
        corners = nodes[:_CCX_TET_CORNERS]
        for face_index, (i, j, k) in enumerate(_TET_FACE_CORNERS):
            key = frozenset((corners[i], corners[j], corners[k]))
            lookup[key] = (eid, f"S{face_index + 1}")
    return lookup


def _surface_faces(
    mesh: _MeshData, group: str, face_lookup: Dict[frozenset, Tuple[int, str]]
) -> List[Tuple[int, str]]:
    faces: List[Tuple[int, str]] = []
    for triple in mesh.surface_triangles[group]:
        key = frozenset(triple)
        if key not in face_lookup:
            raise ValueError(
                f"surface triangle {triple} of group {group!r} has no owning element"
            )
        faces.append(face_lookup[key])
    # Deterministic order.
    return sorted(set(faces))


def _surface_nodes(mesh: _MeshData, group: str) -> List[int]:
    nodes: set = set()
    for triple in mesh.surface_triangles[group]:
        nodes.update(triple)
    return sorted(nodes)


def _triangle_area_mm2(points, triple: Tuple[int, int, int]) -> float:
    a = points[triple[0] - 1]
    b = points[triple[1] - 1]
    c = points[triple[2] - 1]
    ab = b - a
    ac = c - a
    cx = ab[1] * ac[2] - ab[2] * ac[1]
    cy = ab[2] * ac[0] - ab[0] * ac[2]
    cz = ab[0] * ac[1] - ab[1] * ac[0]
    return 0.5 * (cx * cx + cy * cy + cz * cz) ** 0.5


def _surface_area_mm2(mesh: _MeshData, group: str) -> float:
    return sum(_triangle_area_mm2(mesh.points, t) for t in mesh.surface_triangles[group])


def _tet_volume_mm3(points, node_ids: Sequence[int]) -> float:
    p0 = points[node_ids[0] - 1]
    p1 = points[node_ids[1] - 1]
    p2 = points[node_ids[2] - 1]
    p3 = points[node_ids[3] - 1]
    e1 = p1 - p0
    e2 = p2 - p0
    e3 = p3 - p0
    det = (
        e1[0] * (e2[1] * e3[2] - e2[2] * e3[1])
        - e1[1] * (e2[0] * e3[2] - e2[2] * e3[0])
        + e1[2] * (e2[0] * e3[1] - e2[1] * e3[0])
    )
    return abs(det) / 6.0


def _region_meshed_volume_mm3(mesh: _MeshData, region: str) -> float:
    total = 0.0
    eid_to_nodes = {eid: nodes for eid, _r, nodes in mesh.elements}
    for eid in mesh.region_elements[region]:
        total += _tet_volume_mm3(mesh.points, eid_to_nodes[eid][:_CCX_TET_CORNERS])
    return total


def _fmt(value: float) -> str:
    return f"{value:.12g}"


def write_calculix_deck(
    *,
    mesh_path: Path,
    config: CaseConfig,
    geometry_manifest: dict,
    output_dir: Path,
    jobname: str = "thermal",
) -> WriterResult:
    """Write ``<jobname>.inp`` for the case and return an audit of what was applied."""

    mesh_path = Path(mesh_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    mesh = _load_mesh(mesh_path)
    face_lookup = _build_face_lookup(mesh)
    warnings: List[str] = []

    cad_volume_m3 = {
        s["name"]: float(s["volume_m3"]) for s in geometry_manifest["solids"]
    }

    lines: List[str] = []
    lines.append("*HEADING")
    lines.append(
        f"{config.case.name} steady-state thermal (units: mm, W, degC) "
        f"generated {datetime.datetime.now(datetime.timezone.utc).isoformat()}"
    )

    # --- Nodes ---
    lines.append("*NODE, NSET=NALL")
    for index, point in enumerate(mesh.points, start=1):
        lines.append(f"{index}, {_fmt(point[0])}, {_fmt(point[1])}, {_fmt(point[2])}")

    # --- Elements, grouped into region ELSETs ---
    lines.append(f"*ELEMENT, TYPE={mesh.ccx_type}, ELSET=EALL")
    for eid, _region, nodes in mesh.elements:
        lines.extend(_element_card_lines(eid, nodes))
    for region in sorted(mesh.region_elements):
        lines.append(f"*ELSET, ELSET={_elset(region)}")
        lines.extend(_int_lines(sorted(mesh.region_elements[region])))

    # --- Materials and sections ---
    material_k_mm: Dict[str, float] = {}
    for name, spec in sorted(config.materials.items()):
        k_mm = units.conductivity_to_si(spec.conductivity) * _K_SI_TO_MM
        material_k_mm[name] = k_mm
        lines.append(f"*MATERIAL, NAME={_mat(name)}")
        lines.append("*CONDUCTIVITY")
        lines.append(f"{_fmt(k_mm)}")
    for region in sorted(mesh.region_elements):
        material_name = config.assignments[region]
        lines.append(
            f"*SOLID SECTION, ELSET={_elset(region)}, MATERIAL={_mat(material_name)}"
        )

    region_counts = {r: len(e) for r, e in mesh.region_elements.items()}

    # --- Interfaces: element-face surfaces + contact pairs ---
    contacts: List[ContactAudit] = []
    for interface in config.interfaces:
        contacts.append(
            _emit_interface(lines, mesh, face_lookup, interface, warnings)
        )

    # --- Prescribed-temperature node sets ---
    prescribed: Dict[str, float] = {}
    for boundary in config.boundaries:
        if boundary.type == "prescribed_temperature":
            nodes = _surface_nodes(mesh, boundary.region)
            lines.append(f"*NSET, NSET={_nset(boundary.region)}")
            lines.extend(_int_lines(nodes))
            temp_c = units.absolute_temperature_to_kelvin(boundary.value) - _KELVIN_OFFSET
            prescribed[boundary.region] = temp_c

    initial_temp_c = (
        min(prescribed.values()) if prescribed else 0.0
    )

    lines.append("*INITIAL CONDITIONS, TYPE=TEMPERATURE")
    lines.append(f"NALL, {_fmt(initial_temp_c)}")

    # --- Step ---
    lines.append("*STEP")
    lines.append("*HEAT TRANSFER, STEADY STATE")
    lines.append("1., 1.")

    for region in sorted(prescribed):
        lines.append("*BOUNDARY")
        lines.append(f"{_nset(region)}, 11, 11, {_fmt(prescribed[region])}")

    # Heat sources.
    sources: List[SourceAudit] = []
    total_applied = 0.0
    for source in config.heat_sources:
        audit = _emit_source(
            lines, mesh, source, cad_volume_m3, face_lookup, warnings
        )
        sources.append(audit)
        total_applied += audit.applied_power_w

    # Convection boundaries (element-face film), if any.
    for boundary in config.boundaries:
        if boundary.type == "convection":
            _emit_convection(lines, mesh, face_lookup, boundary)

    # Output requests.
    lines.append("*NODE PRINT, NSET=NALL")
    lines.append("NT")
    for region in sorted(prescribed):
        lines.append(f"*NODE PRINT, NSET={_nset(region)}, TOTALS=YES")
        lines.append("RFL")
    lines.append("*NODE FILE")
    lines.append("NT, RFL")
    lines.append("*EL FILE")
    lines.append("HFL")
    lines.append("*END STEP")

    inp_path = output_dir / f"{jobname}.inp"
    inp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return WriterResult(
        inp_path=inp_path,
        jobname=jobname,
        element_type=mesh.ccx_type,
        num_nodes=len(mesh.points),
        num_volume_elements=len(mesh.elements),
        region_element_counts=region_counts,
        sources=sources,
        contacts=contacts,
        prescribed_temperatures_c=prescribed,
        total_applied_power_w=total_applied,
        warnings=warnings,
    )


def _emit_interface(lines, mesh, face_lookup, interface, warnings) -> ContactAudit:
    side_a = interface.side_a
    side_b = interface.side_b
    area_a = _surface_area_mm2(mesh, side_a)
    area_b = _surface_area_mm2(mesh, side_b)
    # Slave = smaller (finer) surface; master = larger. The physical contact
    # area is the slave patch, which every slave node projects onto.
    if area_a <= area_b:
        slave, master, slave_area = side_a, side_b, area_a
    else:
        slave, master, slave_area = side_b, side_a, area_b

    contact_area_m2 = slave_area * _MM2_TO_M2

    if interface.type == "total_thermal_resistance":
        resistance = units.resistance_to_si(interface.value)
        conductance = 1.0 / (resistance * contact_area_m2)
    elif interface.type == "area_normalized_resistance":
        resistance = None
        conductance = 1.0 / units.area_resistance_to_si(interface.value)
    elif interface.type == "contact_conductance":
        resistance = None
        conductance = units.conductance_to_si(interface.value)
    else:
        raise ValueError(f"interface type {interface.type!r} not supported by writer")

    h_mm = conductance * _H_SI_TO_MM

    slave_faces = _surface_faces(mesh, slave, face_lookup)
    master_faces = _surface_faces(mesh, master, face_lookup)

    lines.append(f"*SURFACE, NAME={_surf(slave)}, TYPE=ELEMENT")
    for eid, face in slave_faces:
        lines.append(f"{eid}, {face}")
    lines.append(f"*SURFACE, NAME={_surf(master)}, TYPE=ELEMENT")
    for eid, face in master_faces:
        lines.append(f"{eid}, {face}")

    interaction = _interaction(interface.name)
    lines.append(f"*SURFACE INTERACTION, NAME={interaction}")
    lines.append("*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR")
    lines.append(f"{_fmt(_CONTACT_STIFFNESS)}")
    lines.append("*GAP CONDUCTANCE")
    lines.append(f"{_fmt(h_mm)}")
    lines.append(
        f"*CONTACT PAIR, INTERACTION={interaction}, TYPE=SURFACE TO SURFACE"
    )
    lines.append(f"{_surf(slave)}, {_surf(master)}")

    if abs(area_a - area_b) > _AREA_TOL * max(area_a, area_b):
        warnings.append(
            f"interface {interface.name!r}: side areas differ "
            f"({area_a:.1f} vs {area_b:.1f} mm^2); using slave patch "
            f"{slave_area:.1f} mm^2 as the contact area"
        )

    return ContactAudit(
        name=interface.name,
        slave_surface=slave,
        master_surface=master,
        slave_area_mm2=slave_area,
        master_area_mm2=max(area_a, area_b),
        contact_area_m2=contact_area_m2,
        resistance_k_per_w=resistance,
        conductance_w_per_m2k=conductance,
    )


def _emit_source(lines, mesh, source, cad_volume_m3, face_lookup, warnings) -> SourceAudit:
    region = source.region

    if source.type == "surface_heat_flux":
        return _emit_surface_flux(lines, mesh, source, face_lookup)

    meshed_mm3 = _region_meshed_volume_mm3(mesh, region)
    meshed_m3 = meshed_mm3 * _MM3_TO_M3
    cad_m3 = cad_volume_m3.get(region, meshed_m3)

    if source.type in ("total_power_in_volume", "total_power"):
        power = units.power_to_w(source.value)
        qvol_si = power / cad_m3
    elif source.type == "volumetric_generation":
        qvol_si = units.volumetric_source_to_si(source.value)
        power = qvol_si * cad_m3
    else:
        raise ValueError(f"heat source type {source.type!r} not supported by writer")

    if abs(meshed_m3 - cad_m3) > _VOLUME_TOL * cad_m3:
        warnings.append(
            f"heat source {source.name!r}: meshed volume {meshed_m3:.3e} m^3 differs "
            f"from CAD volume {cad_m3:.3e} m^3 by > {_VOLUME_TOL:.0%}"
        )

    qvol_mm = qvol_si * _QVOL_SI_TO_MM
    lines.append("*DFLUX")
    lines.append(f"{_elset(region)}, BF, {_fmt(qvol_mm)}")

    applied = qvol_si * meshed_m3
    return SourceAudit(
        name=source.name,
        region=region,
        power_w=power,
        cad_volume_m3=cad_m3,
        meshed_volume_m3=meshed_m3,
        volumetric_source_w_per_m3=qvol_si,
        applied_power_w=applied,
        kind="volumetric",
    )


def _emit_surface_flux(lines, mesh, source, face_lookup) -> SourceAudit:
    """Emit a distributed surface heat flux (``*DFLUX`` face load, verified S2 syntax)."""

    region = source.region
    faces = _surface_faces(mesh, region, face_lookup)
    area_mm2 = _surface_area_mm2(mesh, region)
    area_m2 = area_mm2 * _MM2_TO_M2
    qsurf_si = units.surface_flux_to_si(source.value)  # W/m^2
    qsurf_mm = qsurf_si * _QSURF_SI_TO_MM              # W/mm^2

    lines.append("*DFLUX")
    for eid, face in faces:
        lines.append(f"{eid}, {face}, {_fmt(qsurf_mm)}")

    applied = qsurf_si * area_m2
    return SourceAudit(
        name=source.name,
        region=region,
        power_w=applied,
        cad_volume_m3=0.0,
        meshed_volume_m3=0.0,
        volumetric_source_w_per_m3=0.0,
        applied_power_w=applied,
        kind="surface_flux",
        surface_area_m2=area_m2,
        surface_flux_w_per_m2=qsurf_si,
    )


def _emit_convection(lines, mesh, face_lookup, boundary) -> None:
    faces = _surface_faces(mesh, boundary.region, face_lookup)
    h_si = units.conductance_to_si(boundary.coefficient)
    h_mm = h_si * _H_SI_TO_MM
    sink_c = units.absolute_temperature_to_kelvin(boundary.ambient) - _KELVIN_OFFSET
    lines.append("*FILM")
    for eid, face in faces:
        film_face = "F" + face[1:]
        lines.append(f"{eid}, {film_face}, {_fmt(sink_c)}, {_fmt(h_mm)}")


def _element_card_lines(eid: int, nodes: Sequence[int]) -> List[str]:
    """Format an element card, wrapping long node lists onto continuation lines."""

    fields = [str(eid)] + [str(n) for n in nodes]
    out: List[str] = []
    # First line: element id + up to 10 nodes; continue in chunks.
    first_chunk = fields[:11]
    out.append(", ".join(first_chunk))
    rest = fields[11:]
    while rest:
        chunk = rest[:15]
        out.append(", ".join(chunk))
        rest = rest[15:]
    return out


def _int_lines(values: Sequence[int], per_line: int = 12) -> List[str]:
    out: List[str] = []
    for start in range(0, len(values), per_line):
        chunk = values[start:start + per_line]
        out.append(", ".join(str(v) for v in chunk))
    return out


def _sanitize(name: str) -> str:
    return name.upper().replace(" ", "_")


def _elset(region: str) -> str:
    return f"E_{_sanitize(region)}"


def _nset(name: str) -> str:
    return f"N_{_sanitize(name)}"


def _surf(name: str) -> str:
    return f"S_{_sanitize(name)}"


def _mat(name: str) -> str:
    return f"M_{_sanitize(name)}"


def _interaction(name: str) -> str:
    return f"IX_{_sanitize(name)}"
