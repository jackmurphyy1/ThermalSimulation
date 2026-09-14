from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BgaPackageSpec:
    """Parametric package specification for a BGA-like package body and ball field."""

    package_code: str
    manufacturer: str
    family: str
    body_size_x_mm: float
    body_size_y_mm: float
    body_thickness_mm: float
    ball_pitch_mm: float
    ball_diameter_mm: float
    target_ball_count: int
    nominal_grid_x: int
    nominal_grid_y: int
    excluded_ball_sites: tuple[tuple[int, int], ...] = field(default_factory=tuple)

    @property
    def actual_ball_count(self) -> int:
        return self.nominal_grid_x * self.nominal_grid_y - len(self.excluded_ball_sites)

    @property
    def row_span_mm(self) -> float:
        return (self.nominal_grid_x - 1) * self.ball_pitch_mm

    @property
    def col_span_mm(self) -> float:
        return (self.nominal_grid_y - 1) * self.ball_pitch_mm

    def as_dict(self) -> dict[str, object]:
        return {
            "package_code": self.package_code,
            "manufacturer": self.manufacturer,
            "family": self.family,
            "body_size_x_mm": self.body_size_x_mm,
            "body_size_y_mm": self.body_size_y_mm,
            "body_thickness_mm": self.body_thickness_mm,
            "ball_pitch_mm": self.ball_pitch_mm,
            "ball_diameter_mm": self.ball_diameter_mm,
            "target_ball_count": self.target_ball_count,
            "nominal_grid_x": self.nominal_grid_x,
            "nominal_grid_y": self.nominal_grid_y,
            "excluded_ball_sites": list(self.excluded_ball_sites),
            "actual_ball_count": self.actual_ball_count,
            "row_span_mm": self.row_span_mm,
            "col_span_mm": self.col_span_mm,
        }

