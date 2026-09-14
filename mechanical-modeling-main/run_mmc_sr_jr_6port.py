"""Headless CLI: generate the 6-port MMC Sr-to-Jr adapter .FCStd.

Run with the FreeCAD-compatible venv:

    ~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_6port.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "mmc_sr_jr"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a 6-port MMC Sr-to-Jr adapter from the 2-port reference FCStd."
    )
    parser.add_argument(
        "--source", "-s",
        default=project_paths.input_path(_PART, "2-port MMC Sr-Jr.FCStd"),
        help="Source 2-port .FCStd path "
             "(default: projects/mmc_sr_jr/inputs/2-port MMC Sr-Jr.FCStd)",
    )
    parser.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "MMC_Sr-Jr_6port.FCStd"),
        help="Output .FCStd path (default: projects/mmc_sr_jr/output/MMC_Sr-Jr_6port.FCStd)",
    )
    parser.add_argument(
        "--keep-open", action="store_true",
        help="Do not close the document after saving.",
    )
    add_render_args(parser)
    args = parser.parse_args(argv)

    from freecad_runtime import ensure_freecad
    lib = ensure_freecad()
    print(f"[run_mmc_sr_jr_6port] Using FreeCAD lib dir: {lib}")

    import FreeCAD  # noqa: F401  (verifies import works)
    from build_mmc_sr_jr_6port import build

    out_path = str(Path(args.output).expanduser().resolve())
    source_path = str(Path(args.source).expanduser().resolve())
    build(
        source_path=source_path,
        output_path=out_path,
        close_doc=not args.keep_open,
    )
    print(f"[run_mmc_sr_jr_6port] Wrote: {out_path}")

    run_render(args, out_path, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())

