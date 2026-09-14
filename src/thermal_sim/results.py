"""Parse CalculiX steady-state thermal results (.dat / .frd).

Two authoritative outputs are parsed:

``<job>.dat``
    Text output produced by ``*NODE PRINT``. Contains the nodal temperatures
    (``temperatures for set NALL``) and the ``TOTALS=YES`` reaction-flux sums
    (printed as ``total heat generation for set <NSET>``) that give the heat
    removed through each prescribed-temperature boundary.

``<job>.frd``
    Binary-ish fixed-column output produced by ``*NODE FILE`` / ``*EL FILE``.
    Parsed here only for node coordinates (so temperature extrema can be located
    in space) and, as an independent cross-check, the nodal temperature field.

The parser is deterministic and unit-aware only in the trivial sense that the
deck is written in millimetres and degrees Celsius, so coordinates come back in
mm and temperatures in degC. No physics interpretation happens here -- that is
the job of :mod:`thermal_sim.validation`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# .dat block headers.
_DAT_TEMP_HEADER = re.compile(r"temperatures for set\s+(\S+)\s+and time", re.IGNORECASE)
_DAT_TOTAL_HEADER = re.compile(
    r"total heat generation for set\s+(\S+)\s+and time", re.IGNORECASE
)
_DAT_TIME = re.compile(r"and time\s+([0-9.eE+\-]+)")

# .frd fixed-column widths.
_FRD_KEY = slice(0, 3)
_FRD_NODE = slice(3, 13)
_FRD_VALUE_WIDTH = 12


@dataclass
class TemperatureStats:
    min_c: float
    min_node: int
    max_c: float
    max_node: int
    mean_c: float
    min_location_mm: Optional[Tuple[float, float, float]] = None
    max_location_mm: Optional[Tuple[float, float, float]] = None


@dataclass
class ResultsData:
    """Everything read back from a single solved job."""

    temperatures_c: Dict[int, float]
    total_heat_flow_w: Dict[str, float]
    coordinates_mm: Dict[int, Tuple[float, float, float]] = field(default_factory=dict)
    time: Optional[float] = None
    dat_path: Optional[Path] = None
    frd_path: Optional[Path] = None

    def all_finite(self) -> bool:
        import math

        return all(math.isfinite(v) for v in self.temperatures_c.values())

    def stats(self) -> TemperatureStats:
        return temperature_stats(self.temperatures_c, self.coordinates_mm)

    def average_temperature(self, node_ids: Iterable[int]) -> float:
        return average_temperature(self.temperatures_c, node_ids)


def _parse_float(token: str) -> float:
    return float(token)


def parse_dat(path: Path) -> Tuple[Dict[int, float], Dict[str, float], Optional[float]]:
    """Return (temperatures, total-heat-flow-per-set, time) from a ``.dat`` file."""

    path = Path(path)
    temperatures: Dict[int, float] = {}
    totals: Dict[str, float] = {}
    time: Optional[float] = None

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    index = 0
    n = len(lines)
    while index < n:
        line = lines[index]
        temp_match = _DAT_TEMP_HEADER.search(line)
        total_match = _DAT_TOTAL_HEADER.search(line)
        if time is None:
            time_match = _DAT_TIME.search(line)
            if time_match:
                time = _parse_float(time_match.group(1))

        if temp_match:
            index += 1
            while index < n:
                row = lines[index].strip()
                if not row:
                    if _is_blank_run_end(lines, index):
                        break
                    index += 1
                    continue
                if _DAT_TEMP_HEADER.search(row) or _DAT_TOTAL_HEADER.search(row) or "for set" in row:
                    index -= 1
                    break
                parts = row.split()
                if len(parts) >= 2 and parts[0].lstrip("-").isdigit():
                    temperatures[int(parts[0])] = _parse_float(parts[1])
                    index += 1
                else:
                    break
            index += 1
            continue

        if total_match:
            set_name = total_match.group(1)
            value = _read_next_scalar(lines, index + 1)
            if value is not None:
                totals[set_name] = value
            index += 1
            continue

        index += 1

    return temperatures, totals, time


def _is_blank_run_end(lines: List[str], index: int) -> bool:
    """A block ends when a blank line is followed by a non-data line (or EOF)."""

    nxt = index + 1
    while nxt < len(lines) and not lines[nxt].strip():
        nxt += 1
    if nxt >= len(lines):
        return True
    peek = lines[nxt].strip()
    parts = peek.split()
    return not (len(parts) >= 2 and parts[0].lstrip("-").isdigit())


def _read_next_scalar(lines: List[str], start: int) -> Optional[float]:
    for line in lines[start : start + 5]:
        row = line.strip()
        if not row:
            continue
        parts = row.split()
        try:
            return _parse_float(parts[0])
        except (ValueError, IndexError):
            return None
    return None


def parse_frd_node_coordinates(path: Path) -> Dict[int, Tuple[float, float, float]]:
    """Return node -> (x, y, z) in mm from the ``.frd`` nodal-coordinate block."""

    path = Path(path)
    coords: Dict[int, Tuple[float, float, float]] = {}
    in_block = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        key = line[_FRD_KEY].strip()
        if not in_block:
            if line[:6].strip() == "2C":
                in_block = True
            continue
        if key == "-3":
            break
        if key == "-1":
            node = int(line[_FRD_NODE])
            values = _frd_values(line, count=3)
            if len(values) == 3:
                coords[node] = (values[0], values[1], values[2])
    return coords


def parse_frd_temperatures(path: Path) -> Dict[int, float]:
    """Return node -> temperature (degC) from the ``.frd`` NDTEMP result block."""

    path = Path(path)
    temperatures: Dict[int, float] = {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    index = 0
    n = len(lines)
    in_temp = False
    while index < n:
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("-4"):
            in_temp = "NDTEMP" in stripped
            index += 1
            continue
        if in_temp and line[_FRD_KEY].strip() == "-1":
            node = int(line[_FRD_NODE])
            values = _frd_values(line, count=1)
            if values:
                temperatures[node] = values[0]
        elif in_temp and line[_FRD_KEY].strip() == "-3":
            in_temp = False
        index += 1
    return temperatures


def _frd_values(line: str, count: int) -> List[float]:
    body = line[_FRD_NODE.stop :]
    values: List[float] = []
    for i in range(count):
        chunk = body[i * _FRD_VALUE_WIDTH : (i + 1) * _FRD_VALUE_WIDTH]
        if not chunk.strip():
            break
        try:
            values.append(float(chunk))
        except ValueError:
            break
    return values


def temperature_stats(
    temperatures: Dict[int, float],
    coordinates: Optional[Dict[int, Tuple[float, float, float]]] = None,
) -> TemperatureStats:
    if not temperatures:
        raise ValueError("no temperatures to summarise")
    min_node = min(temperatures, key=lambda k: temperatures[k])
    max_node = max(temperatures, key=lambda k: temperatures[k])
    mean = sum(temperatures.values()) / len(temperatures)
    coords = coordinates or {}
    return TemperatureStats(
        min_c=temperatures[min_node],
        min_node=min_node,
        max_c=temperatures[max_node],
        max_node=max_node,
        mean_c=mean,
        min_location_mm=coords.get(min_node),
        max_location_mm=coords.get(max_node),
    )


def average_temperature(temperatures: Dict[int, float], node_ids: Iterable[int]) -> float:
    selected = [temperatures[n] for n in node_ids if n in temperatures]
    if not selected:
        raise ValueError("none of the requested nodes have a temperature")
    return sum(selected) / len(selected)


def load_results(
    dat_path: Optional[Path] = None,
    frd_path: Optional[Path] = None,
) -> ResultsData:
    """Load results, preferring ``.dat`` temperatures and ``.frd`` coordinates."""

    if dat_path is None and frd_path is None:
        raise ValueError("at least one of dat_path or frd_path is required")

    temperatures: Dict[int, float] = {}
    totals: Dict[str, float] = {}
    time: Optional[float] = None
    coordinates: Dict[int, Tuple[float, float, float]] = {}

    if dat_path is not None and Path(dat_path).is_file():
        temperatures, totals, time = parse_dat(Path(dat_path))
    if frd_path is not None and Path(frd_path).is_file():
        coordinates = parse_frd_node_coordinates(Path(frd_path))
        if not temperatures:
            temperatures = parse_frd_temperatures(Path(frd_path))

    if not temperatures:
        raise ValueError("no temperatures could be parsed from the provided files")

    return ResultsData(
        temperatures_c=temperatures,
        total_heat_flow_w=totals,
        coordinates_mm=coordinates,
        time=time,
        dat_path=Path(dat_path) if dat_path else None,
        frd_path=Path(frd_path) if frd_path else None,
    )
