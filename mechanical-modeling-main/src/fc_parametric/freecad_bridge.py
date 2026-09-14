from __future__ import annotations

from pathlib import Path
from typing import Any


def freecad_available() -> bool:
    try:
        import FreeCAD  # type: ignore  # noqa: F401
        import Part  # type: ignore  # noqa: F401
    except Exception:
        return False
    return True


def build_bga_document(
    *,
    document_name: str,
    body_name: str,
    body_size_x_mm: float,
    body_size_y_mm: float,
    body_thickness_mm: float,
    pin1_marker_diameter_mm: float,
    pin1_marker_depth_mm: float,
    ball_centers_xy_mm: list[tuple[float, float]],
    ball_diameter_mm: float,
    include_balls: bool,
) -> Any:
    """Build a FreeCAD document for a package body and optional BGA spheres."""
    import FreeCAD as App  # type: ignore
    import Part  # type: ignore

    doc = App.newDocument(document_name)

    body_shape = Part.makeBox(body_size_x_mm, body_size_y_mm, body_thickness_mm)
    body_shape.translate(App.Vector(-0.5 * body_size_x_mm, -0.5 * body_size_y_mm, 0))

    marker_radius = 0.5 * pin1_marker_diameter_mm
    marker = Part.makeCylinder(marker_radius, pin1_marker_depth_mm)
    marker.translate(
        App.Vector(
            -0.5 * body_size_x_mm + 1.5 * pin1_marker_diameter_mm,
            0.5 * body_size_y_mm - 3.0 * pin1_marker_diameter_mm,
            body_thickness_mm - pin1_marker_depth_mm,
        )
    )
    body_with_marker = body_shape.cut(marker)

    final_shape = body_with_marker
    if include_balls:
        ball_radius = 0.5 * ball_diameter_mm
        ball_shapes = []
        for x_mm, y_mm in ball_centers_xy_mm:
            sph = Part.makeSphere(ball_radius)
            sph.translate(App.Vector(x_mm, y_mm, -ball_radius))
            ball_shapes.append(sph)
        if ball_shapes:
            final_shape = Part.makeCompound([body_with_marker] + ball_shapes)

    part_feature = doc.addObject("Part::Feature", body_name)
    part_feature.Shape = final_shape
    doc.recompute()
    return doc


def save_document(doc: Any, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveAs(str(output_path))

