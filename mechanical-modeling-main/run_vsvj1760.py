"""Headless CLI: generate the VSVJ1760 model and save a .FCStd.

Run with FreeCAD's bundled Python (recommended on macOS):

    /Applications/FreeCAD.app/Contents/Resources/bin/python run_vsvj1760.py

Or with any Python 3 (the script will inject FreeCAD's lib dir via
freecad_runtime). Note: importing FreeCAD requires a Python whose ABI
matches the one FreeCAD was built against (FreeCAD 1.0.2 ships Python 3.11
on macOS), so the bundled interpreter is the safest choice.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "vsvj1760"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate AMD VSVJ1760 FreeCAD model headlessly."
    )
    parser.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "VSVJ1760.FCStd"),
        help="Output .FCStd path (default: projects/vsvj1760/output/VSVJ1760.FCStd)",
    )
    parser.add_argument(
        "--no-balls", action="store_true",
        help="Skip BGA ball field generation.",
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
    print(f"[run_vsvj1760] Using FreeCAD lib dir: {lib}")

    import FreeCAD  # noqa: F401  (verifies import works)
    from build_vsvj1760 import build

    out_path = str(Path(args.output).expanduser().resolve())
    build(
        output_path=out_path,
        include_balls=not args.no_balls,
        ball_mode=args.ball_mode,
        write_preview=not args.no_preview,
        close_doc=not args.keep_open,
    )
    print(f"[run_vsvj1760] Wrote: {out_path}")

    if args.with_drawing:
        from techdraw_datasheet import build_datasheet
        d_fcstd, d_svg = build_datasheet(
            out_path, title="AMD VSVJ1760 Versal Premium Gen 2",
        )
        print(f"[run_vsvj1760] Drawing FCStd: {d_fcstd}")
        if d_svg:
            print(f"[run_vsvj1760] Drawing SVG:   {d_svg}")

    run_render(args, out_path, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())

