from __future__ import annotations

import unittest

from fc_parametric.geometry import iter_ball_centers_mm, validate_spec
from fc_parametric.models.vsvj1760 import DEFAULT_SPEC


class GeometryTests(unittest.TestCase):
    def test_vsvj1760_ball_count_matches_target(self) -> None:
        centers = list(iter_ball_centers_mm(DEFAULT_SPEC))
        self.assertEqual(len(centers), DEFAULT_SPEC.target_ball_count)

    def test_vsvj1760_centering_and_extents(self) -> None:
        centers = list(iter_ball_centers_mm(DEFAULT_SPEC))
        xs = [c[0] for c in centers]
        ys = [c[1] for c in centers]
        self.assertAlmostEqual(max(xs), -min(xs), places=7)
        self.assertAlmostEqual(max(ys), -min(ys), places=7)
        self.assertLessEqual(max(xs) - min(xs), DEFAULT_SPEC.body_size_x_mm)
        self.assertLessEqual(max(ys) - min(ys), DEFAULT_SPEC.body_size_y_mm)

    def test_spec_is_valid(self) -> None:
        self.assertEqual(validate_spec(DEFAULT_SPEC), [])


if __name__ == "__main__":
    unittest.main()

