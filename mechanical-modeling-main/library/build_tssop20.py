#!/usr/bin/env python
"""library/parts/TSSOP20.FCStd -- 20-pin TSSOP level shifter. Sketch-authored marked IC.

EDIT SILKSCREEN below: each line is {"text": ..., "size": <rel>}. ``size`` is
RELATIVE (a cap-height weight between lines); the whole block auto-scales to
fit the device top, so only the ratios matter. Add/remove lines freely.
Run: ~/.venvs/freecad-parametric-3.11/bin/python library/build_tssop20.py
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
    {"text": 'TI', "size": 1.2},
    {"text": 'TXS0108E', "size": 1.0},
    {"text": 'PWR', "size": 0.7},
]

# ---- PACKAGE GEOMETRY ------------------------------------------------------
PACKAGE = dict(
    name="TSSOP20",
    L=6.5,
    W=4.4,
    H=1.1,
    layout='dual_x',
    n_x=10,
    pitch=0.65,
    lead_len=0.55,
    lead_w=0.27,
    lead_h=0.15,
    body_z_lift_frac=0.2,
    body_material=MATERIALS["ic_epoxy_black"],
    pad_material=MATERIALS["tin_lead"],
)


def build() -> str:
    return build_leaded_part(silkscreen=SILKSCREEN, pin1=True, **PACKAGE)


if __name__ == "__main__":
    print("WROTE", build())
