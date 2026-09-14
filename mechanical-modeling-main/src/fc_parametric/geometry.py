from __future__ import annotations

from typing import Iterable

from .params import BgaPackageSpec


def iter_ball_sites(spec: BgaPackageSpec) -> Iterable[tuple[int, int]]:
    """Yield logical grid sites excluding depopulated locations."""
    excluded = set(spec.excluded_ball_sites)
    for iy in range(spec.nominal_grid_y):
        for ix in range(spec.nominal_grid_x):
            if (ix, iy) not in excluded:
                yield (ix, iy)


def iter_ball_centers_mm(spec: BgaPackageSpec) -> Iterable[tuple[float, float]]:
    """Yield ball center XY positions in millimeters centered at origin."""
    x0 = -0.5 * (spec.nominal_grid_x - 1) * spec.ball_pitch_mm
    y0 = -0.5 * (spec.nominal_grid_y - 1) * spec.ball_pitch_mm
    for ix, iy in iter_ball_sites(spec):
        yield (x0 + ix * spec.ball_pitch_mm, y0 + iy * spec.ball_pitch_mm)


def validate_spec(spec: BgaPackageSpec) -> list[str]:
    """Return a list of validation errors; empty list means valid."""
    errors: list[str] = []

    if spec.body_size_x_mm <= 0 or spec.body_size_y_mm <= 0:
        errors.append("Body dimensions must be positive.")
    if spec.ball_pitch_mm <= 0:
        errors.append("Ball pitch must be positive.")
    if spec.ball_diameter_mm <= 0:
        errors.append("Ball diameter must be positive.")
    if spec.ball_diameter_mm >= spec.ball_pitch_mm:
        errors.append("Ball diameter should be smaller than pitch.")
    if spec.actual_ball_count != spec.target_ball_count:
        errors.append(
            f"Ball count mismatch: actual={spec.actual_ball_count}, target={spec.target_ball_count}."
        )
    if spec.row_span_mm > spec.body_size_x_mm or spec.col_span_mm > spec.body_size_y_mm:
        errors.append("Ball field span exceeds body dimensions.")

    return errors

