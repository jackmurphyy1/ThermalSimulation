from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
from typing import Any

from fc_parametric.freecad_bridge import build_bga_document, freecad_available, save_document
from fc_parametric.geometry import iter_ball_centers_mm, validate_spec
from fc_parametric.params import BgaPackageSpec


# Assumption: 42x42 nominal matrix for 1764 locations with 4 depopulated corner sites.
DEFAULT_SPEC = BgaPackageSpec(
    package_code="VSVJ1760",
    manufacturer="AMD",
    family="Versal Premium Gen 2 FPGA (2VP3202)",
    body_size_x_mm=40.0,
    body_size_y_mm=40.0,
    body_thickness_mm=1.65,
    ball_pitch_mm=0.92,
    ball_diameter_mm=0.45,
    target_ball_count=1760,
    nominal_grid_x=42,
    nominal_grid_y=42,
    excluded_ball_sites=((0, 0), (0, 41), (41, 0), (41, 41)),
)


def build_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a parameter-driven FreeCAD model for AMD VSVJ1760 package."
    )
    parser.add_argument(
        "--output",
        default="output/VSVJ1760.FCStd",
        help="Output FreeCAD file path (.FCStd) for model export.",
    )
    parser.add_argument(
        "--with-balls",
        action="store_true",
        help="Include BGA balls in the generated model (heavier model).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print package metadata without requiring FreeCAD.",
    )
    parser.add_argument(
        "--body-thickness-mm",
        type=float,
        default=DEFAULT_SPEC.body_thickness_mm,
        help="Override package body thickness.",
    )
    parser.add_argument(
        "--ball-diameter-mm",
        type=float,
        default=DEFAULT_SPEC.ball_diameter_mm,
        help="Override nominal ball diameter.",
    )
    return parser


def _spec_from_args(args: argparse.Namespace) -> BgaPackageSpec:
    return replace(
        DEFAULT_SPEC,
        body_thickness_mm=args.body_thickness_mm,
        ball_diameter_mm=args.ball_diameter_mm,
    )


def run_from_cli(args: argparse.Namespace) -> dict[str, Any]:
    spec = _spec_from_args(args)
    errors = validate_spec(spec)
    if errors:
        return {"status": "error", "error": " | ".join(errors)}

    centers = list(iter_ball_centers_mm(spec))
    result: dict[str, Any] = {
        "status": "ok",
        "spec": spec.as_dict(),
        "computed_ball_centers": len(centers),
        "with_balls": bool(args.with_balls),
    }

    if args.dry_run:
        return result

    if not freecad_available():
        return {
            "status": "error",
            "error": (
                "FreeCAD Python modules are not available. Run this script inside a FreeCAD "
                "Python environment or use --dry-run for validation only."
            ),
        }

    output_path = Path(args.output).expanduser().resolve()
    doc = build_bga_document(
        document_name=spec.package_code,
        body_name=spec.package_code,
        body_size_x_mm=spec.body_size_x_mm,
        body_size_y_mm=spec.body_size_y_mm,
        body_thickness_mm=spec.body_thickness_mm,
        pin1_marker_diameter_mm=0.8,
        pin1_marker_depth_mm=0.15,
        ball_centers_xy_mm=centers,
        ball_diameter_mm=spec.ball_diameter_mm,
        include_balls=bool(args.with_balls),
    )
    save_document(doc, output_path)
    result["output_file"] = str(output_path)
    return result

