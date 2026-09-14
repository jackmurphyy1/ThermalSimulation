"""CLI wrapper for the GPU HyperCard assembly builder."""

from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import freecad_runtime
print(f"[run_gpu_hypercard] Using FreeCAD lib dir: "
      f"{freecad_runtime.ensure_freecad()}")

import build_gpu_hypercard as builder
import project_paths
from render_cli import add_render_args, run_render

_PART = "gpu_hypercard"


def main() -> int:
    p = argparse.ArgumentParser(
        description="Build the GPU HyperCard assembly (PCB + MI350 + "
                    "VSVJ1760 + sprinkled discretes).",
    )
    p.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "GPU_HyperCard.FCStd"),
        help="Path to write the .FCStd (default: projects/gpu_hypercard/output/GPU_HyperCard.FCStd)",
    )
    p.add_argument(
        "--pcb",
        default=project_paths.input_path(_PART, "GPU HyperCard PCB.FCStd"),
        help="Path to the source PCB .FCStd",
    )
    p.add_argument(
        "--seed", type=int, default=7,
        help="Random seed for procedural component placement (default 7)",
    )
    p.add_argument(
        "--no-components", action="store_true",
        help="Skip placement of capacitors / ICs / MOSFETs (just PCB + dies)",
    )
    p.add_argument(
        "--no-preview", action="store_true",
        help="Skip auto-generated PNG render",
    )
    p.add_argument(
        "--with-drawing", action="store_true",
        help="Also produce a TechDraw datasheet (.FCStd + .svg)",
    )
    p.add_argument(
        "--keep-open", action="store_true",
        help="Don't close the FreeCAD documents at the end (for tests)",
    )
    add_render_args(p)
    args = p.parse_args()

    t0 = time.time()
    out = builder.build(
        output_path=args.output,
        pcb_path=args.pcb,
        include_components=not args.no_components,
        seed=args.seed,
        write_preview=not args.no_preview,
        close_doc=not args.keep_open,
    )
    print(f"[run_gpu_hypercard] Wrote: {out}  ({time.time()-t0:.1f}s)")

    if args.with_drawing:
        try:
            from techdraw_datasheet import build_datasheet
            fcstd, svg = build_datasheet(out)
            print(f"[run_gpu_hypercard] Drawing FCStd: {fcstd}")
            if svg:
                print(f"[run_gpu_hypercard] Drawing SVG:   {svg}")
        except Exception as e:
            print(f"[run_gpu_hypercard] Drawing generation failed: {e}",
                  file=sys.stderr)

    run_render(args, out, part=_PART)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

