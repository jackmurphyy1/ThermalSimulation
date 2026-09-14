#!/usr/bin/env python
"""library/parts/BGA_8x8.FCStd -- 8x8 mm FBGA package, sketch-authored
(bevelled molded body + a 14x14 solder-ball grid). Run:
    ~/.venvs/freecad-parametric-3.11/bin/python library/build_bga8x8.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()
from materials import MATERIALS                  # noqa: E402
from library.build_helpers import build_bga_part  # noqa: E402


def build() -> str:
    return build_bga_part(
        name="BGA_8x8", L=8.0, W=8.0, H=1.0,
        n_x=14, n_y=14, pitch=0.5, ball_r=0.20, ball_h=0.25,
        body_material=MATERIALS["ic_epoxy_black"],
        ball_material=MATERIALS["sac305_solder"],
    )


if __name__ == "__main__":
    print("WROTE", build())
