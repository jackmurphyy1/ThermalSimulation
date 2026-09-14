"""Probe the local thermal-simulation toolchain without modifying the system."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve()
PROJECT_ROOT = SCRIPT_PATH.parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from thermal_sim.config import ProbeSettings  # noqa: E402
from thermal_sim.environment import (  # noqa: E402
    build_environment_report,
    build_logger,
    detect_project_root,
    write_report_json,
)


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--timeout",
        type=float,
        default=ProbeSettings().timeout_seconds,
        help="Timeout in seconds for each executable probe.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=PROJECT_ROOT / ProbeSettings().diagnostics_root,
        help="Directory under which the JSON report will be written.",
    )
    return parser.parse_args()


def main() -> int:
    """Run the environment probe."""

    args = parse_args()
    settings = ProbeSettings(timeout_seconds=args.timeout)
    project_root = detect_project_root(SCRIPT_PATH)
    output_root = args.output_root
    log_path = output_root / "environment.log"
    logger = build_logger(log_path)

    logger.info(
        "starting environment probe",
        extra={
            "project_root": str(project_root),
            "output_root": str(output_root),
            "timeout_seconds": settings.timeout_seconds,
        },
    )

    report = build_environment_report(project_root, settings)
    report_path = write_report_json(report, output_root)

    logger.info(
        "environment probe complete",
        extra={
            "report_path": str(report_path),
            "discovered_executables": report.discovered_executable_paths,
        },
    )

    print(str(report_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
