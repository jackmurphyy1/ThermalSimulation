"""Run-provenance manifest for a solved thermal case.

A reproducible run needs more than result files: it must record *what* was run,
*with which tools*, and *from which inputs*. This module gathers, into a single
deterministic JSON document:

* the original case configuration and its SI-resolved key quantities (so the
  physics is captured independently of the input units used),
* SHA-256 hashes, sizes, and existence of every input/output artifact,
* detected tool versions (FreeCAD, Gmsh, CalculiX) -- best effort,
* and the region -> element/surface-set mapping the deck writer produced, which
  the AGENTS specification requires the writer to expose.

Everything here runs in the ordinary project environment. Tool-version probing
is optional and injectable so the manifest can be built and tested without any
solver installed.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import calculix_writer as _cw
from . import units
from .config import CaseConfig

_CHUNK = 65536


# --------------------------------------------------------------------------- #
# Artifact records
# --------------------------------------------------------------------------- #
@dataclass
class FileRecord:
    """Existence, size, and content hash of a single run artifact."""

    role: str
    path: str
    exists: bool
    sha256: Optional[str] = None
    size_bytes: Optional[int] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file's contents."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_record(role: str, path: Path) -> FileRecord:
    """Build a :class:`FileRecord`, hashing the file when it exists."""

    path = Path(path)
    if not path.is_file():
        return FileRecord(role=role, path=str(path), exists=False)
    return FileRecord(
        role=role,
        path=str(path),
        exists=True,
        sha256=sha256_file(path),
        size_bytes=path.stat().st_size,
    )


# --------------------------------------------------------------------------- #
# SI-resolved configuration
# --------------------------------------------------------------------------- #
def resolved_si_quantities(config: CaseConfig) -> Dict[str, object]:
    """Convert every physically meaningful input to SI, unit-free.

    Capturing this alongside the raw config makes a run self-describing: the raw
    strings preserve intent, while these numbers pin down the physics.
    """

    materials = {
        name: {"conductivity_w_per_m_k": spec.conductivity_si()}
        for name, spec in config.materials.items()
    }

    sources: List[Dict[str, object]] = []
    for source in config.heat_sources:
        record: Dict[str, object] = {
            "name": source.name,
            "region": source.region,
            "type": source.type,
        }
        if source.type in ("total_power_in_volume", "total_power"):
            record["power_w"] = units.power_to_w(source.value)
        elif source.type == "volumetric_generation":
            record["volumetric_source_w_per_m3"] = units.volumetric_source_to_si(source.value)
        elif source.type == "surface_heat_flux":
            record["surface_flux_w_per_m2"] = units.surface_flux_to_si(source.value)
        sources.append(record)

    boundaries: List[Dict[str, object]] = []
    for boundary in config.boundaries:
        record = {"name": boundary.name, "region": boundary.region, "type": boundary.type}
        if boundary.type == "prescribed_temperature":
            record["temperature_k"] = units.absolute_temperature_to_kelvin(boundary.value)
        elif boundary.type == "convection":
            record["coefficient_w_per_m2_k"] = units.conductance_to_si(boundary.coefficient)
            record["ambient_k"] = units.absolute_temperature_to_kelvin(boundary.ambient)
        boundaries.append(record)

    interfaces: List[Dict[str, object]] = []
    for interface in config.interfaces:
        record = {
            "name": interface.name,
            "side_a": interface.side_a,
            "side_b": interface.side_b,
            "type": interface.type,
        }
        if interface.type == "total_thermal_resistance":
            record["resistance_k_per_w"] = units.resistance_to_si(interface.value)
        elif interface.type == "area_normalized_resistance":
            record["area_resistance_m2_k_per_w"] = units.area_resistance_to_si(interface.value)
        elif interface.type == "contact_conductance":
            record["conductance_w_per_m2_k"] = units.conductance_to_si(interface.value)
        interfaces.append(record)

    return {
        "materials": materials,
        "heat_sources": sources,
        "boundaries": boundaries,
        "interfaces": interfaces,
    }


# --------------------------------------------------------------------------- #
# Region / surface -> CalculiX set mapping
# --------------------------------------------------------------------------- #
def region_set_map(config: CaseConfig, writer: "_cw.WriterResult") -> Dict[str, object]:
    """Map every named region/interface/boundary to the deck set that carries it.

    The keys are the human-facing names from the config; the values are the
    sanitised CalculiX set names actually emitted, so a reader can trace a
    physical quantity from the YAML to the solver input.
    """

    region_elsets = {
        region: _cw._elset(region) for region in writer.region_element_counts
    }

    interface_surfaces = {
        contact.name: {
            "slave": {"region": contact.slave_surface, "surface": _cw._surf(contact.slave_surface)},
            "master": {"region": contact.master_surface, "surface": _cw._surf(contact.master_surface)},
        }
        for contact in writer.contacts
    }

    boundary_sets: Dict[str, object] = {}
    for boundary in config.boundaries:
        if boundary.type == "prescribed_temperature":
            boundary_sets[boundary.name] = {
                "region": boundary.region,
                "nset": _cw._nset(boundary.region),
            }
        elif boundary.type == "convection":
            boundary_sets[boundary.name] = {
                "region": boundary.region,
                "surface": _cw._surf(boundary.region),
            }

    source_sets: Dict[str, object] = {}
    for source in config.heat_sources:
        if source.type == "surface_heat_flux":
            source_sets[source.name] = {
                "region": source.region,
                "surface": _cw._surf(source.region),
            }
        else:
            source_sets[source.name] = {
                "region": source.region,
                "elset": _cw._elset(source.region),
            }

    return {
        "region_elsets": region_elsets,
        "heat_sources": source_sets,
        "boundaries": boundary_sets,
        "interfaces": interface_surfaces,
    }


# --------------------------------------------------------------------------- #
# Tool versions (best effort, injectable)
# --------------------------------------------------------------------------- #
@dataclass
class ToolProbe:
    """How to detect one external tool's version."""

    name: str
    command: str
    args: Sequence[str]
    anchors: Sequence[str] = ()


DEFAULT_TOOL_PROBES: List[ToolProbe] = [
    ToolProbe("gmsh", "gmsh", ("--version",), anchors=("gmsh",)),
    ToolProbe("calculix", "ccx", ("-v",), anchors=("version", "ccx")),
    ToolProbe("freecad", "FreeCADCmd", ("--version",), anchors=("freecad",)),
]


def detect_tool_versions(
    probes: Sequence[ToolProbe] = tuple(DEFAULT_TOOL_PROBES),
    timeout_s: float = 8.0,
) -> Dict[str, Dict[str, Optional[str]]]:
    """Best-effort {tool: {path, version}} probe. Never raises for a missing tool.

    Searches ``PATH`` and the known FreeCAD bundle locations (the same discovery
    the solver/mesher use), so tools shipped inside FreeCAD.app are found even
    when they are not on ``PATH``.
    """

    from .environment import (
        discover_family_paths,
        discover_mac_app_bundle_executables,
        parse_version_text,
        run_command,
    )

    detected: Dict[str, Dict[str, Optional[str]]] = {}
    for probe in probes:
        likely = discover_mac_app_bundle_executables([probe.command])
        candidates = discover_family_paths([probe.command], likely)
        path: Optional[str] = None
        for candidate in candidates:
            if candidate.is_file():
                path = str(candidate)
                break

        version: Optional[str] = None
        if path is not None:
            _code, stdout, stderr, _err = run_command(
                [path, *probe.args], timeout_seconds=timeout_s
            )
            version = parse_version_text(stdout + "\n" + stderr, anchors=probe.anchors)
        detected[probe.name] = {"path": path, "version": version}
    return detected


# --------------------------------------------------------------------------- #
# Assembled manifest
# --------------------------------------------------------------------------- #
@dataclass
class RunManifest:
    created_utc: str
    case_name: str
    config_raw: Dict[str, object]
    resolved_si: Dict[str, object]
    set_map: Dict[str, object]
    tool_versions: Dict[str, object]
    files: List[FileRecord] = field(default_factory=list)
    total_applied_power_w: Optional[float] = None
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        data = asdict(self)
        data["files"] = [f.to_dict() if isinstance(f, FileRecord) else f for f in self.files]
        return data

    def write(self, path: Path) -> Path:
        import json

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(self.to_dict(), handle, indent=2, sort_keys=True)
            handle.write("\n")
        return path


def build_manifest(
    config: CaseConfig,
    config_raw: Dict[str, object],
    writer: "_cw.WriterResult",
    artifacts: Dict[str, Path],
    tool_versions: Optional[Dict[str, object]] = None,
    notes: Optional[Sequence[str]] = None,
) -> RunManifest:
    """Assemble a :class:`RunManifest` from a solved case.

    ``artifacts`` maps a role name (e.g. ``"config"``, ``"mesh"``, ``"deck"``,
    ``"results_dat"``) to a path; each is hashed when present. ``tool_versions``
    may be injected (tests, or a cached environment report); when ``None`` the
    external tools are probed.
    """

    if tool_versions is None:
        tool_versions = detect_tool_versions()

    files = [file_record(role, path) for role, path in artifacts.items()]

    return RunManifest(
        created_utc=datetime.now(timezone.utc).isoformat(),
        case_name=config.case.name,
        config_raw=config_raw,
        resolved_si=resolved_si_quantities(config),
        set_map=region_set_map(config, writer),
        tool_versions=tool_versions,
        files=files,
        total_applied_power_w=writer.total_applied_power_w,
        notes=list(notes or []),
    )
