"""Gmsh meshing with geometric selectors, physical groups and a quality report.

This module meshes a FreeCAD-exported STEP file with the Gmsh Python API. It
runs in the ordinary project environment (it does *not* need FreeCAD); the only
heavy dependency is the ``gmsh`` wheel.

Design principles enforced here:

* Volumes are mapped to region names by geometric characteristics (center of
  mass and volume) taken from the geometry manifest, never by entity index.
* Boundary and interface faces are selected by owning solid plus coordinate
  extrema (a horizontal face at the minimum/maximum Z of its solid), never by
  an unstable ``Face7`` style tag.
* Any ambiguous selector fails loudly instead of guessing.
* The two solids meet at coincident-but-independent faces (the STEP is a
  non-fused compound), so each side of the interface keeps its own nodes. This
  is what a finite thermal-contact resistance needs downstream.

The mesh is written as a Gmsh MSH 2.2 file (portable, read cleanly by meshio)
together with a machine-readable ``*_mesh_manifest.json`` describing element
counts, per-group counts, quality metrics and warnings.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import gmsh


# Faces are treated as "horizontal" (a candidate top/bottom face) when their
# Z-extent is below this fraction of their in-plane size.
_FLATNESS_TOL = 1e-4
# Relative tolerance for matching a meshed volume to a manifest solid by volume.
_VOLUME_REL_TOL = 1e-3
# Default quality measure and the value below which an element is flagged.
_QUALITY_MEASURE = "minSICN"
_LOW_QUALITY = 0.10


@dataclass(frozen=True)
class Sizing:
    """Characteristic mesh sizes in millimetres."""

    global_size_mm: float
    refine_size_mm: Optional[float] = None
    refine_selectors: Tuple[str, ...] = ()
    # Distance over which the size grows from refine_size back to global_size.
    refine_distance_mm: Optional[float] = None


@dataclass
class GroupSummary:
    """Element accounting for one physical group."""

    name: str
    dim: int
    entity_tags: List[int]
    element_count: int


@dataclass
class MeshResult:
    """Everything a caller needs to know about a generated mesh."""

    level: str
    order: int
    sizing: Sizing
    mesh_path: Path
    manifest_path: Path
    num_nodes: int
    elements_by_type: Dict[str, int]
    groups: List[GroupSummary]
    quality_measure: str
    min_quality: float
    mean_quality: float
    low_quality_count: int
    warnings: List[str] = field(default_factory=list)


# Preset (global, refine) sizes in millimetres for a three-mesh convergence set.
MESH_PRESETS: Dict[str, Tuple[float, float]] = {
    "coarse": (4.0, 2.0),
    "medium": (2.5, 1.0),
    "fine": (1.5, 0.5),
}


def parse_face_selector(name: str, region_names: Sequence[str]) -> Tuple[str, str]:
    """Split a selector such as ``"heat_block_bottom"`` into (region, position).

    The region is matched as the longest region-name prefix so that region
    names containing underscores are handled correctly. The trailing keyword is
    normalised to ``"min_z"`` or ``"max_z"``.
    """

    candidates = sorted(
        (r for r in region_names if name == r or name.startswith(r + "_")),
        key=len,
        reverse=True,
    )
    if not candidates:
        raise ValueError(
            f"selector {name!r} does not start with any known region "
            f"(regions: {sorted(region_names)})"
        )
    region = candidates[0]
    keyword = name[len(region):].lstrip("_")
    if keyword.endswith("bottom"):
        position = "min_z"
    elif keyword.endswith("top"):
        position = "max_z"
    else:
        raise ValueError(
            f"selector {name!r}: unsupported position {keyword!r} "
            "(expected a name ending in 'bottom' or 'top')"
        )
    return region, position


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _match_volumes_to_regions(
    volumes: List[Tuple[int, Tuple[float, float, float], float]],
    manifest_solids: List[dict],
) -> Dict[str, int]:
    """Map each region name to a meshed volume tag by center of mass + volume."""

    mapping: Dict[str, int] = {}
    used: set = set()
    for solid in manifest_solids:
        name = solid["name"]
        target_com = solid["center_of_mass_mm"]
        target_vol = solid["volume_mm3"]
        matches: List[int] = []
        for tag, com, vol in volumes:
            if tag in used:
                continue
            if abs(vol - target_vol) > _VOLUME_REL_TOL * target_vol:
                continue
            distance = math.dist(com, target_com)
            if distance <= _VOLUME_REL_TOL * max(1.0, abs(target_vol) ** (1 / 3)) * 10:
                matches.append(tag)
        if len(matches) != 1:
            raise ValueError(
                f"region {name!r} matched {len(matches)} meshed volumes; "
                "expected exactly one (geometry/manifest mismatch)"
            )
        mapping[name] = matches[0]
        used.add(matches[0])
    return mapping


def _horizontal_face_at(volume_tag: int, position: str) -> int:
    """Return the tag of the horizontal boundary face at the volume's Z extreme."""

    faces = gmsh.model.getBoundary([(3, volume_tag)], oriented=False)
    horizontal: List[Tuple[int, float]] = []
    for _, ftag in faces:
        xmin, ymin, zmin, xmax, ymax, zmax = gmsh.model.getBoundingBox(2, ftag)
        in_plane = max(xmax - xmin, ymax - ymin, 1e-9)
        if (zmax - zmin) <= _FLATNESS_TOL * in_plane:
            horizontal.append((ftag, 0.5 * (zmin + zmax)))
    if not horizontal:
        raise ValueError(f"volume {volume_tag} has no horizontal face")
    extreme = min if position == "min_z" else max
    target_z = extreme(z for _, z in horizontal)
    selected = [
        ftag for ftag, z in horizontal if abs(z - target_z) <= _FLATNESS_TOL * (abs(target_z) + 1.0)
    ]
    if len(selected) != 1:
        raise ValueError(
            f"volume {volume_tag} has {len(selected)} horizontal faces at "
            f"{position}; selector is ambiguous"
        )
    return selected[0]


def _element_type_name(etype: int) -> str:
    props = gmsh.model.mesh.getElementProperties(etype)
    return props[0]


def _count_elements_on(dim: int, entity_tags: Sequence[int]) -> int:
    total = 0
    for tag in entity_tags:
        etypes, etags, _ = gmsh.model.mesh.getElements(dim, tag)
        total += sum(len(t) for t in etags)
    return total


def build_mesh(
    *,
    step_path: Path,
    manifest_solids: List[dict],
    surface_selectors: Dict[str, str],
    sizing: Sizing,
    order: int,
    level: str,
    output_dir: Path,
    quality_measure: str = _QUALITY_MEASURE,
    low_quality_threshold: float = _LOW_QUALITY,
    verbose: bool = False,
) -> MeshResult:
    """Mesh ``step_path`` and write a MSH 2.2 file plus a JSON mesh manifest.

    Parameters
    ----------
    manifest_solids:
        The ``solids`` list from ``geometry_manifest.json`` (each with ``name``,
        ``center_of_mass_mm`` and ``volume_mm3``).
    surface_selectors:
        Mapping of physical-surface-group name to selector string, e.g.
        ``{"heat_block_bottom": "heat_block_bottom"}``. Selector strings are
        resolved geometrically.
    order:
        1 for linear (C3D4) or 2 for quadratic (C3D10) tetrahedra.
    """

    step_path = Path(step_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    region_names = [s["name"] for s in manifest_solids]

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 1 if verbose else 0)
        gmsh.model.add(f"{step_path.stem}_{level}")
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()

        volumes: List[Tuple[int, Tuple[float, float, float], float]] = []
        for _, tag in gmsh.model.getEntities(3):
            com = gmsh.model.occ.getCenterOfMass(3, tag)
            vol = gmsh.model.occ.getMass(3, tag)
            volumes.append((tag, (com[0], com[1], com[2]), vol))
        if len(volumes) != len(region_names):
            raise ValueError(
                f"STEP has {len(volumes)} volumes but manifest has "
                f"{len(region_names)} regions"
            )

        region_to_volume = _match_volumes_to_regions(volumes, manifest_solids)

        # Resolve every surface selector to a single face tag (geometric).
        selector_to_face: Dict[str, int] = {}
        for group_name, selector in surface_selectors.items():
            region, position = parse_face_selector(selector, region_names)
            face = _horizontal_face_at(region_to_volume[region], position)
            selector_to_face[group_name] = face

        # Physical volume groups (one per region).
        for region, vtag in region_to_volume.items():
            pg = gmsh.model.addPhysicalGroup(3, [vtag])
            gmsh.model.setPhysicalName(3, pg, region)

        # Physical surface groups (one per selector).
        for group_name, ftag in selector_to_face.items():
            pg = gmsh.model.addPhysicalGroup(2, [ftag])
            gmsh.model.setPhysicalName(2, pg, group_name)

        # Mesh sizing: field-based local refinement near selected surfaces.
        gmsh.option.setNumber("Mesh.MeshSizeMin", 0.0)
        gmsh.option.setNumber("Mesh.MeshSizeMax", sizing.global_size_mm)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)

        if sizing.refine_size_mm is not None and sizing.refine_selectors:
            refine_faces = [selector_to_face[s] for s in sizing.refine_selectors]
            dist = gmsh.model.mesh.field.add("Distance")
            gmsh.model.mesh.field.setNumbers(dist, "SurfacesList", refine_faces)
            gmsh.model.mesh.field.setNumber(dist, "Sampling", 100)
            falloff = sizing.refine_distance_mm
            if falloff is None:
                falloff = 4.0 * sizing.refine_size_mm
            thr = gmsh.model.mesh.field.add("Threshold")
            gmsh.model.mesh.field.setNumber(thr, "InField", dist)
            gmsh.model.mesh.field.setNumber(thr, "SizeMin", sizing.refine_size_mm)
            gmsh.model.mesh.field.setNumber(thr, "SizeMax", sizing.global_size_mm)
            gmsh.model.mesh.field.setNumber(thr, "DistMin", 0.0)
            gmsh.model.mesh.field.setNumber(thr, "DistMax", falloff)
            gmsh.model.mesh.field.setAsBackgroundMesh(thr)

        gmsh.option.setNumber("Mesh.ElementOrder", order)
        if order >= 2:
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 0)
        gmsh.model.mesh.generate(3)
        if order >= 2:
            gmsh.model.mesh.optimize("HighOrderElastic")

        # Node / element accounting.
        node_tags, _, _ = gmsh.model.mesh.getNodes()
        num_nodes = len(node_tags)

        elements_by_type: Dict[str, int] = {}
        vol_elem_tags: List[int] = []
        for dim in (1, 2, 3):
            etypes, etags, _ = gmsh.model.mesh.getElements(dim)
            for etype, tags in zip(etypes, etags):
                name = _element_type_name(etype)
                elements_by_type[name] = elements_by_type.get(name, 0) + len(tags)
                if dim == 3:
                    vol_elem_tags.extend(int(t) for t in tags)

        # Per-group counts.
        groups: List[GroupSummary] = []
        for dim, pgtag in gmsh.model.getPhysicalGroups():
            name = gmsh.model.getPhysicalName(dim, pgtag)
            ents = [int(e) for e in gmsh.model.getEntitiesForPhysicalGroup(dim, pgtag)]
            count = _count_elements_on(dim, ents)
            groups.append(GroupSummary(name=name, dim=dim, entity_tags=ents, element_count=count))

        # Quality of volume elements.
        if vol_elem_tags:
            qualities = gmsh.model.mesh.getElementQualities(vol_elem_tags, quality_measure)
            min_quality = float(min(qualities))
            mean_quality = float(sum(qualities) / len(qualities))
            low_quality_count = int(sum(1 for q in qualities if q < low_quality_threshold))
        else:
            min_quality = mean_quality = 0.0
            low_quality_count = 0

        warnings = _quality_warnings(
            manifest_solids=manifest_solids,
            sizing=sizing,
            min_quality=min_quality,
            low_quality_count=low_quality_count,
            low_quality_threshold=low_quality_threshold,
        )

        # Write the mesh (only entities in physical groups) as MSH 2.2.
        gmsh.option.setNumber("Mesh.SaveAll", 0)
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        mesh_path = output_dir / f"mesh_{level}.msh"
        gmsh.write(str(mesh_path))
    finally:
        gmsh.finalize()

    result = MeshResult(
        level=level,
        order=order,
        sizing=sizing,
        mesh_path=mesh_path,
        manifest_path=output_dir / f"mesh_{level}_manifest.json",
        num_nodes=num_nodes,
        elements_by_type=elements_by_type,
        groups=groups,
        quality_measure=quality_measure,
        min_quality=min_quality,
        mean_quality=mean_quality,
        low_quality_count=low_quality_count,
        warnings=warnings,
    )
    _write_mesh_manifest(result, step_path)
    return result


def _quality_warnings(
    *,
    manifest_solids: List[dict],
    sizing: Sizing,
    min_quality: float,
    low_quality_count: int,
    low_quality_threshold: float,
) -> List[str]:
    warnings: List[str] = []
    if min_quality <= 0.0:
        warnings.append(
            f"invalid or degenerate elements present (min {sizing_measure_label()} "
            f"{min_quality:.3f} <= 0)"
        )
    if low_quality_count > 0:
        warnings.append(
            f"{low_quality_count} elements below quality threshold "
            f"{low_quality_threshold:.2f}"
        )
    # Through-thickness element count on the smallest dimension of each region.
    for solid in manifest_solids:
        bbox = solid["bbox_mm"]
        thickness = min(
            bbox["x_max"] - bbox["x_min"],
            bbox["y_max"] - bbox["y_min"],
            bbox["z_max"] - bbox["z_min"],
        )
        size = sizing.refine_size_mm or sizing.global_size_mm
        n_through = thickness / size if size > 0 else 0.0
        if n_through < 2.0:
            warnings.append(
                f"region {solid['name']!r} spans ~{n_through:.1f} elements through "
                f"its {thickness:.1f} mm thickness (< 2)"
            )
    return warnings


def sizing_measure_label() -> str:
    return _QUALITY_MEASURE


def _write_mesh_manifest(result: MeshResult, step_path: Path) -> None:
    manifest = {
        "level": result.level,
        "order": result.order,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source_step": str(step_path),
        "source_step_sha256": _sha256(step_path),
        "sizing_mm": {
            "global": result.sizing.global_size_mm,
            "refine": result.sizing.refine_size_mm,
            "refine_selectors": list(result.sizing.refine_selectors),
            "refine_distance": result.sizing.refine_distance_mm,
        },
        "num_nodes": result.num_nodes,
        "elements_by_type": result.elements_by_type,
        "groups": [
            {
                "name": g.name,
                "dim": g.dim,
                "entity_tags": g.entity_tags,
                "element_count": g.element_count,
            }
            for g in result.groups
        ],
        "quality": {
            "measure": result.quality_measure,
            "min": result.min_quality,
            "mean": result.mean_quality,
            "low_quality_count": result.low_quality_count,
        },
        "warnings": result.warnings,
        "mesh_file": str(result.mesh_path),
        "mesh_file_sha256": _sha256(result.mesh_path),
    }
    with result.manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")
