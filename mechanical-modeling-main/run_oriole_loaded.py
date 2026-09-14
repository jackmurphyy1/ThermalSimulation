"""run_oriole_loaded.py -- CLI wrapper for build_oriole_loaded.py.

Builds the loaded Oriole GPU HyperCard model (enclosure + populated
board, latest chips) into the MODELING area
``models/oriole_gpu_hypercard/OrioleGPUHyperCard_loaded.FCStd``.

    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_loaded.py
    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_loaded.py --no-chip-refresh
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

MODEL = "oriole_gpu_hypercard"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--output", "-o",
        default=project_paths.model_path(
            MODEL, "OrioleGPUHyperCard_loaded.FCStd"),
        help="Output .FCStd (default models/oriole_gpu_hypercard/"
             "OrioleGPUHyperCard_loaded.FCStd)",
    )
    p.add_argument("--no-preview", action="store_true",
                   help="Skip the auto PNG preview.")
    p.add_argument("--no-chip-refresh", action="store_true",
                   help="Skip regenerating library MI350/VSVJ1760 from their "
                        "builders (use the existing library/parts copies).")
    p.add_argument("--keep-open", action="store_true",
                   help="Do not close the documents after saving.")
    add_render_args(p)
    args = p.parse_args(argv)

    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401
    from build_oriole_loaded import build

    out = str(Path(args.output).expanduser().resolve())
    build(output_path=out, write_preview=not args.no_preview,
          refresh_chips=not args.no_chip_refresh,
          close_doc=not args.keep_open)
    print(f"[run_oriole_loaded] Wrote: {out}")
    run_render(args, out, part=MODEL)
    return 0


if __name__ == "__main__":
    sys.exit(main())

