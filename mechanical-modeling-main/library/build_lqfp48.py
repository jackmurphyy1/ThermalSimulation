#!/usr/bin/env python
"""library/parts/LQFP48.FCStd -- MCU LQFP-48. Sketch-authored marked IC.

EDIT SILKSCREEN below: each line is {"text": ..., "size": <rel>}. ``size`` is
RELATIVE (a cap-height weight between lines); the whole block auto-scales to
fit the device top, so only the ratios matter. Add/remove lines freely.
Run: ~/.venvs/freecad-parametric-3.11/bin/python library/build_lqfp48.py
(See library/build_vqfn64.py for the full notes.)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()
from materials import MATERIALS                       # noqa: E402
from library.build_helpers import build_leaded_part   # noqa: E402

# ---- USER-EDITABLE SILKSCREEN (top marking) --------------------------------
SILKSCREEN = [
    {"text": 'MICROCHIP', "size": 1.1},
    {"text": 'ATSAMD51', "size": 1.0},
    {"text": 'J19A', "size": 0.7},
]

# ---- PACKAGE GEOMETRY ------------------------------------------------------
PACKAGE = dict(
    name="LQFP48",
    L=7.0,
    W=7.0,
    H=1.4,
    layout='quad',
    n_x=12,
    n_y=12,
    pitch=0.5,
    lead_len=0.6,
    lead_w=0.22,
    lead_h=0.18,
    body_z_lift_frac=0.32,
    body_material=MATERIALS["ic_epoxy_black"],
    pad_material=MATERIALS["tin_lead"],
)


def build() -> str:
    return build_leaded_part(silkscreen=SILKSCREEN, pin1=True, **PACKAGE)


if __name__ == "__main__":
    print("WROTE", build())
