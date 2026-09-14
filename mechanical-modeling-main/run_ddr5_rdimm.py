"""Headless CLI: generate the DDR5 RDIMM visual model and save a .FCStd.

Run with the FreeCAD-compatible venv:

    ~/.venvs/freecad-parametric-3.11/bin/python run_ddr5_rdimm.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "ddr5_rdimm"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate DDR5 ECC RDIMM visual FreeCAD model headlessly."
    )
    parser.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "DDR5_RDIMM_32GB_2Rx8.FCStd"),
        help="Output .FCStd path (default: projects/ddr5_rdimm/output/DDR5_RDIMM_32GB_2Rx8.FCStd)",
    )
    parser.add_argument(
        "--dxf",
        default=project_paths.input_path(_PART, "DDR5_RDIMM_32GB_2Rx8_1.dxf"),
        help="Source DXF outline "
             "(default: projects/ddr5_rdimm/inputs/DDR5_RDIMM_32GB_2Rx8_1.dxf)",
    )
    parser.add_argument(
        "--variant-label", default="32GB 2Rx8",
        help="Marketing label printed at build time (default: '32GB 2Rx8').",
    )
    parser.add_argument(
        "--no-preview", action="store_true",
        help="Skip the auto-generated PNG preview render.",
    )
    parser.add_argument(
        "--with-drawing", action="store_true",
        help="Also generate a TechDraw datasheet (.FCStd + .svg) "
             "in the same output directory.",
    )
    parser.add_argument(
        "--keep-open", action="store_true",
        help="Do not close the document after saving (useful when embedded).",
    )
    add_render_args(parser)
    args = parser.parse_args(argv)

    from freecad_runtime import ensure_freecad
    lib = ensure_freecad()
    print(f"[run_ddr5_rdimm] Using FreeCAD lib dir: {lib}")

    import FreeCAD  # noqa: F401
    from build_ddr5_rdimm import build

    out_path = str(Path(args.output).expanduser().resolve())
    dxf_path = str(Path(args.dxf).expanduser().resolve())
    build(
        output_path=out_path,
        dxf_path=dxf_path,
        variant_label=args.variant_label,
        write_preview=not args.no_preview,
        close_doc=not args.keep_open,
    )
    print(f"[run_ddr5_rdimm] Wrote: {out_path}")

    if args.with_drawing:
        from techdraw_datasheet import build_datasheet
        d_fcstd, d_svg = build_datasheet(
            out_path,
            title=f"DDR5 ECC RDIMM {args.variant_label}",
        )
        print(f"[run_ddr5_rdimm] Drawing FCStd: {d_fcstd}")
        if d_svg:
            print(f"[run_ddr5_rdimm] Drawing SVG:   {d_svg}")

    run_render(args, out_path, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())

