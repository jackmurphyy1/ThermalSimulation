"""Headless CLI: generate the MI350 model and save a .FCStd.

Run with the FreeCAD-compatible venv:

    ~/.venvs/freecad-parametric-3.11/bin/python run_mi350.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "mi350"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate AMD MI350 FreeCAD model headlessly."
    )
    parser.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "MI350.FCStd"),
        help="Output .FCStd path (default: projects/mi350/output/MI350.FCStd)",
    )
    parser.add_argument(
        "--no-balls", action="store_true",
        help="Skip BGA ball field generation (faster iteration).",
    )
    parser.add_argument(
        "--no-logo", action="store_true",
        help="Skip AMD Instinct logo marking.",
    )
    parser.add_argument(
        "--logo-mode", choices=("engrave", "emboss"), default="engrave",
        help="Logo style: 'engrave' (recessed cut, default) or "
             "'emboss' (raised marking -- most robust for STEP export).",
    )
    parser.add_argument(
        "--ball-mode", choices=("link", "compound"), default="link",
        help="BGA backend: 'link' (App::Link array, tiny file, default) "
             "or 'compound' (baked Part::Compound).",
    )
    parser.add_argument(
        "--no-preview", action="store_true",
        help="Skip the auto-generated PNG preview render.",
    )
    parser.add_argument(
        "--with-drawing", action="store_true",
        help="Also generate a TechDraw datasheet (.FCStd + .svg).",
    )
    parser.add_argument(
        "--keep-open", action="store_true",
        help="Do not close the document after saving.",
    )
    add_render_args(parser)
    args = parser.parse_args(argv)

    from freecad_runtime import ensure_freecad
    lib = ensure_freecad()
    print(f"[run_mi350] Using FreeCAD lib dir: {lib}")

    import FreeCAD  # noqa: F401  (verifies import works)
    from build_mi350 import build

    out_path = str(Path(args.output).expanduser().resolve())
    build(
        output_path=out_path,
        include_balls=not args.no_balls,
        include_logo=not args.no_logo,
        logo_mode=args.logo_mode,
        ball_mode=args.ball_mode,
        write_preview=not args.no_preview,
        close_doc=not args.keep_open,
    )
    print(f"[run_mi350] Wrote: {out_path}")

    if args.with_drawing:
        from techdraw_datasheet import build_datasheet
        d_fcstd, d_svg = build_datasheet(
            out_path, title="AMD Instinct MI350X (CDNA4)",
        )
        print(f"[run_mi350] Drawing FCStd: {d_fcstd}")
        if d_svg:
            print(f"[run_mi350] Drawing SVG:   {d_svg}")

    run_render(args, out_path, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())

