"""Environment detection and command probing helpers."""

from __future__ import annotations

import importlib.metadata
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from thermal_sim.config import PackageSpec, ProbeSettings


VERSION_PATTERN = re.compile(r"(?i)\bversion\b[^0-9]*([0-9]+(?:\.[0-9]+)+(?:[^\s,;)]*)?)")
SEMVER_PATTERN = re.compile(r"\b([0-9]+(?:\.[0-9]+)+)\b")


@dataclass
class PermissionProbe:
    path: str
    writable: bool
    error: Optional[str] = None


@dataclass
class PackageProbe:
    import_name: str
    distribution_name: Optional[str]
    available: bool
    version: Optional[str]
    error: Optional[str] = None


@dataclass
class CommandAttempt:
    arguments: List[str]
    returncode: Optional[int]
    stdout: str
    stderr: str
    error: Optional[str] = None


@dataclass
class CommandProbe:
    family: str
    discovered_paths: List[str]
    selected_path: Optional[str]
    available: bool
    version: Optional[str]
    attempts: List[CommandAttempt] = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class EnvironmentReport:
    generated_at: str
    operating_system: str
    machine_architecture: str
    current_python_executable: str
    current_python_version: str
    current_working_directory: str
    project_directory: str
    project_directory_writable: PermissionProbe
    temporary_directory_writable: PermissionProbe
    likely_freecad_install_locations: List[str]
    discovered_executable_paths: List[str]
    freecad: CommandProbe
    gmsh: CommandProbe
    calculix: CommandProbe
    elmer: CommandProbe
    python_packages: List[PackageProbe]


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log line."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key.startswith("_") or key in {
                "name",
                "msg",
                "args",
                "levelname",
                "levelno",
                "pathname",
                "filename",
                "module",
                "exc_info",
                "exc_text",
                "stack_info",
                "lineno",
                "funcName",
                "created",
                "msecs",
                "relativeCreated",
                "thread",
                "threadName",
                "processName",
                "process",
            }:
                continue
            payload[key] = value
        return json.dumps(payload, sort_keys=True)


def build_logger(log_path: Optional[Path] = None) -> logging.Logger:
    """Create a structured logger for the probe."""

    logger = logging.getLogger("thermal_sim.environment")
    logger.setLevel(logging.INFO)
    logger.handlers = []
    logger.propagate = False

    formatter = JsonFormatter()

    stream_handler = logging.StreamHandler(stream=sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(str(log_path), encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def detect_project_root(script_path: Path) -> Path:
    """Return the project root from the script location."""

    return script_path.resolve().parents[1]


def check_directory_writable(directory: Path) -> PermissionProbe:
    """Check whether a directory can be written to without leaving files behind."""

    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return PermissionProbe(path=str(directory), writable=False, error=str(exc))

    temp_file = None
    try:
        fd, temp_file = tempfile.mkstemp(prefix=".thermal_sim_probe_", dir=str(directory))
        os.close(fd)
        return PermissionProbe(path=str(directory), writable=True)
    except OSError as exc:
        return PermissionProbe(path=str(directory), writable=False, error=str(exc))
    finally:
        if temp_file is not None:
            try:
                os.unlink(temp_file)
            except OSError:
                pass


def probe_temp_directory() -> PermissionProbe:
    """Check whether the system temporary directory is writable."""

    return check_directory_writable(Path(tempfile.gettempdir()))


def normalize_output_text(stdout: str, stderr: str) -> str:
    """Combine command output for parsing."""

    text = "\n".join([stdout.strip(), stderr.strip()]).strip()
    return text


def parse_version_text(text: str, anchors: Sequence[str] = ()) -> Optional[str]:
    """Extract a version string from command output when possible."""

    anchor_values = [anchor.lower() for anchor in anchors]
    for line in text.splitlines():
        line_lower = line.lower()
        stripped = line.strip()
        if anchor_values and not any(anchor in line_lower for anchor in anchor_values) and "version" not in line_lower:
            if SEMVER_PATTERN.fullmatch(stripped) is None:
                continue

        match = VERSION_PATTERN.search(line)
        if match is not None:
            return match.group(1)

        match = SEMVER_PATTERN.search(line)
        if match is not None:
            return match.group(1)

    if not anchor_values:
        match = VERSION_PATTERN.search(text)
        if match is not None:
            return match.group(1)

        match = SEMVER_PATTERN.search(text)
        if match is not None:
            return match.group(1)

    return None


def run_command(arguments: Sequence[str], timeout_seconds: float) -> Tuple[Optional[int], str, str, Optional[str]]:
    """Run a command and capture its output."""

    try:
        completed = subprocess.run(
            list(arguments),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except FileNotFoundError as exc:
        return None, "", "", str(exc)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return None, stdout, stderr, "timeout after %.1fs" % timeout_seconds
    except OSError as exc:
        return None, "", "", str(exc)

    return completed.returncode, completed.stdout, completed.stderr, None


def unique_paths(paths: Iterable[Path]) -> List[Path]:
    """Return the input paths in order with duplicates removed."""

    seen = set()
    ordered: List[Path] = []
    for path in paths:
        resolved = str(path)
        if resolved in seen:
            continue
        seen.add(resolved)
        ordered.append(path)
    return ordered


def discover_from_which(command_names: Sequence[str]) -> List[Path]:
    """Find commands using shutil.which."""

    discovered: List[Path] = []
    for command_name in command_names:
        found = shutil.which(command_name)
        if found:
            discovered.append(Path(found))
    return discovered


def discover_freecad_locations() -> List[Path]:
    """Search likely FreeCAD installation locations for executable bundles."""

    system = platform.system()
    candidates: List[Path] = []

    if system == "Darwin":
        candidates.extend(discover_mac_app_bundle_executables(["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"]))
    elif system == "Linux":
        for root in [Path("/usr/bin"), Path("/usr/local/bin"), Path("/snap/bin"), Path("/opt")]:
            if not root.exists():
                continue
            for name in ["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"]:
                candidate = root / name
                if candidate.exists():
                    candidates.append(candidate)
            for match in root.glob("FreeCAD*/bin/FreeCADCmd"):
                candidates.append(match)
            for match in root.glob("FreeCAD*/bin/freecadcmd"):
                candidates.append(match)
    elif system == "Windows":
        program_dirs = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        for root in program_dirs:
            if not root.exists():
                continue
            for match in root.glob("FreeCAD*/bin/FreeCADCmd.exe"):
                candidates.append(match)
            for match in root.glob("FreeCAD*/bin/FreeCAD.exe"):
                candidates.append(match)

    return unique_paths(candidates)


def candidate_freecad_locations() -> List[Path]:
    """Return likely FreeCAD locations, including paths that may not exist yet."""

    candidates: List[Path] = []
    system = platform.system()

    if system == "Darwin":
        for app_root in Path("/Applications").glob("FreeCAD*.app"):
            for relative_dir in [Path("Contents/MacOS"), Path("Contents/Resources/bin")]:
                for name in ["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"]:
                    candidates.append(app_root / relative_dir / name)
    elif system == "Linux":
        candidates.extend(
            [
                Path("/usr/bin/FreeCADCmd"),
                Path("/usr/bin/freecadcmd"),
                Path("/usr/bin/FreeCAD"),
                Path("/usr/bin/freecad"),
                Path("/usr/local/bin/FreeCADCmd"),
                Path("/usr/local/bin/freecadcmd"),
                Path("/usr/local/bin/FreeCAD"),
                Path("/usr/local/bin/freecad"),
                Path("/snap/bin/FreeCADCmd"),
                Path("/snap/bin/freecadcmd"),
            ]
        )
        for root in [Path("/opt")]:
            if root.exists():
                for match in root.glob("FreeCAD*/bin/FreeCADCmd"):
                    candidates.append(match)
                for match in root.glob("FreeCAD*/bin/freecadcmd"):
                    candidates.append(match)
                for match in root.glob("FreeCAD*/bin/FreeCAD"):
                    candidates.append(match)
                for match in root.glob("FreeCAD*/bin/freecad"):
                    candidates.append(match)
    elif system == "Windows":
        program_dirs = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        for root in program_dirs:
            if not root.exists():
                continue
            for match in root.glob("FreeCAD*/bin/FreeCADCmd.exe"):
                candidates.append(match)
            for match in root.glob("FreeCAD*/bin/FreeCAD.exe"):
                candidates.append(match)

    return unique_paths(candidates)


def discover_mac_app_bundle_executables(command_names: Sequence[str]) -> List[Path]:
    """Find executables bundled in the FreeCAD macOS application bundle."""

    if platform.system() != "Darwin":
        return []

    bundle_root = Path("/Applications")
    if not bundle_root.exists():
        return []

    candidates: List[Path] = []
    for app_root in bundle_root.glob("FreeCAD*.app"):
        for relative_dir in [Path("Contents/MacOS"), Path("Contents/Resources/bin")]:
            for command_name in command_names:
                candidate = app_root / relative_dir / command_name
                if candidate.exists():
                    candidates.append(candidate)

    return unique_paths(candidates)


def discover_family_paths(command_names: Sequence[str], likely_locations: Sequence[Path]) -> List[Path]:
    """Combine PATH and location-based discovery for a command family."""

    return unique_paths(discover_from_which(command_names) + [path for path in likely_locations if path.exists()])


def probe_family(
    family: str,
    command_names: Sequence[str],
    likely_locations: Sequence[Path],
    timeout_seconds: float,
    version_argument_sets: Sequence[Sequence[str]],
    version_anchors: Sequence[str],
) -> CommandProbe:
    """Probe one command family for availability and version output."""

    discovered = discover_family_paths(command_names, likely_locations)
    if not discovered:
        return CommandProbe(
            family=family,
            discovered_paths=[],
            selected_path=None,
            available=False,
            version=None,
            attempts=[],
            error="no executable found",
        )

    attempts: List[CommandAttempt] = []
    selected_path = str(discovered[0])
    version: Optional[str] = None
    final_error: Optional[str] = None

    for executable_path in discovered:
        for extra_args in version_argument_sets:
            arguments = [str(executable_path)] + list(extra_args)
            returncode, stdout, stderr, error = run_command(arguments, timeout_seconds)
            attempts.append(
                CommandAttempt(
                    arguments=arguments,
                    returncode=returncode,
                    stdout=stdout,
                    stderr=stderr,
                    error=error,
                )
            )
            output_text = normalize_output_text(stdout, stderr)
            parsed_version = parse_version_text(output_text, version_anchors)
            if parsed_version is not None:
                selected_path = str(executable_path)
                version = parsed_version
                final_error = None
                return CommandProbe(
                    family=family,
                    discovered_paths=[str(path) for path in discovered],
                    selected_path=selected_path,
                    available=True,
                    version=version,
                    attempts=attempts,
                    error=None,
                )
            if error is not None:
                final_error = error

    return CommandProbe(
        family=family,
        discovered_paths=[str(path) for path in discovered],
        selected_path=selected_path,
        available=True,
        version=version,
        attempts=attempts,
        error=final_error,
    )


def probe_python_packages(package_specs: Sequence[PackageSpec]) -> List[PackageProbe]:
    """Return availability and version information for Python packages."""

    probes: List[PackageProbe] = []
    for package_spec in package_specs:
        try:
            version = importlib.metadata.version(package_spec.distribution_name or package_spec.import_name)
        except importlib.metadata.PackageNotFoundError:
            probes.append(
                PackageProbe(
                    import_name=package_spec.import_name,
                    distribution_name=package_spec.distribution_name,
                    available=False,
                    version=None,
                    error="package not installed",
                )
            )
            continue
        except Exception as exc:
            probes.append(
                PackageProbe(
                    import_name=package_spec.import_name,
                    distribution_name=package_spec.distribution_name,
                    available=False,
                    version=None,
                    error=str(exc),
                )
            )
            continue

        probes.append(
            PackageProbe(
                import_name=package_spec.import_name,
                distribution_name=package_spec.distribution_name,
                available=True,
                version=version,
                error=None,
            )
        )

    return probes


def build_environment_report(project_root: Path, settings: ProbeSettings) -> EnvironmentReport:
    """Assemble a complete environment report."""

    freecad_candidate_locations = candidate_freecad_locations()
    freecad_likely_locations = discover_freecad_locations()
    freecad_bundle_paths = discover_mac_app_bundle_executables(["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"])
    gmsh_bundle_paths = discover_mac_app_bundle_executables(["gmsh"])
    calculix_bundle_paths = discover_mac_app_bundle_executables(["ccx"])
    elmer_bundle_paths = discover_mac_app_bundle_executables(["ElmerSolver", "elmersolver", "ElmerGrid", "elmergrid", "ElmerGUI", "elmergui"])
    freecad_paths = discover_family_paths(
        ["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"],
        freecad_likely_locations + freecad_bundle_paths,
    )
    gmsh_paths = discover_family_paths(
        ["gmsh"],
        [Path("/usr/bin/gmsh"), Path("/usr/local/bin/gmsh"), Path("/opt/homebrew/bin/gmsh")] + gmsh_bundle_paths,
    )
    calculix_paths = discover_family_paths(
        ["ccx", "ccx_2.20", "ccx_2.19", "CalculiX", "calculix"],
        [Path("/usr/bin/ccx"), Path("/usr/local/bin/ccx"), Path("/opt/homebrew/bin/ccx")] + calculix_bundle_paths,
    )
    elmer_paths = discover_family_paths(
        ["ElmerSolver", "elmersolver", "ElmerGrid", "elmergrid", "ElmerGUI", "elmergui"],
        [
            Path("/usr/bin/ElmerSolver"),
            Path("/usr/bin/ElmerGrid"),
            Path("/usr/local/bin/ElmerSolver"),
            Path("/usr/local/bin/ElmerGrid"),
        ]
        + elmer_bundle_paths,
    )

    discovered_executable_paths = unique_paths(
        freecad_paths + gmsh_paths + calculix_paths + elmer_paths
    )

    return EnvironmentReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        operating_system="%s %s" % (platform.system(), platform.release()),
        machine_architecture=platform.machine(),
        current_python_executable=sys.executable,
        current_python_version=sys.version.replace("\n", " "),
        current_working_directory=str(Path.cwd()),
        project_directory=str(project_root),
        project_directory_writable=check_directory_writable(project_root),
        temporary_directory_writable=probe_temp_directory(),
        likely_freecad_install_locations=[str(path) for path in freecad_candidate_locations],
        discovered_executable_paths=[str(path) for path in discovered_executable_paths],
        freecad=probe_family(
            "freecad",
            ["FreeCADCmd", "freecadcmd", "FreeCAD", "freecad"],
            freecad_likely_locations + freecad_bundle_paths,
            settings.timeout_seconds,
            [["--version"], ["-v"], ["--help"]],
            ["freecadcmd", "freecad"],
        ),
        gmsh=probe_family(
            "gmsh",
            ["gmsh"],
            [Path("/usr/bin/gmsh"), Path("/usr/local/bin/gmsh"), Path("/opt/homebrew/bin/gmsh")] + gmsh_bundle_paths,
            settings.timeout_seconds,
            [["--version"], ["-version"], ["--help"]],
            ["gmsh"],
        ),
        calculix=probe_family(
            "calculix",
            ["ccx", "ccx_2.20", "ccx_2.19", "CalculiX", "calculix"],
            [Path("/usr/bin/ccx"), Path("/usr/local/bin/ccx"), Path("/opt/homebrew/bin/ccx")] + calculix_bundle_paths,
            settings.timeout_seconds,
            [["-v"], ["--version"], ["-h"]],
            ["calculix", "ccx"],
        ),
        elmer=probe_family(
            "elmer",
            ["ElmerSolver", "elmersolver", "ElmerGrid", "elmergrid", "ElmerGUI", "elmergui"],
            [
                Path("/usr/bin/ElmerSolver"),
                Path("/usr/bin/ElmerGrid"),
                Path("/usr/local/bin/ElmerSolver"),
                Path("/usr/local/bin/ElmerGrid"),
            ]
            + elmer_bundle_paths,
            settings.timeout_seconds,
            [["-v"], ["--version"], ["-h"]],
            ["elmer"],
        ),
        python_packages=probe_python_packages(settings.package_specs),
    )


def report_to_dict(report: EnvironmentReport) -> Dict[str, object]:
    """Convert the report to a JSON-serializable dictionary."""

    return asdict(report)


def write_report_json(report: EnvironmentReport, output_dir: Path) -> Path:
    """Write the environment report to JSON and return the output path."""

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "environment_report.json"
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(report_to_dict(report), handle, indent=2, sort_keys=True)
        handle.write("\n")
    return output_path
