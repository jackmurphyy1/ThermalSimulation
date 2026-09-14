"""run_hydrofoil.py -- CLI wrapper for build_hydrofoil.py.

    ~/.venvs/freecad-parametric-3.11/bin/python run_hydrofoil.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "hydrofoil"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build Hydrofoil Surfboard (board + mast + fuselage + front/rear wings + fasteners) headlessly.")
    p.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "Hydrofoil.FCStd"),
        help="Output .FCStd (default projects/hydrofoil/output/Hydrofoil.FCStd)",
    )
    p.add_argument("--no-preview", action="store_true",
                   help="Skip the auto PNG preview.")
    p.add_argument("--keep-open", action="store_true",
                   help="Do not close the document after saving.")
    add_render_args(p)
    args = p.parse_args(argv)

    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401
    from build_hydrofoil import build

    out = str(Path(args.output).expanduser().resolve())
    build(output_path=out, write_preview=not args.no_preview,
          close_doc=not args.keep_open)
    print(f"[run_hydrofoil] Wrote: {out}")
    run_render(args, out, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())
