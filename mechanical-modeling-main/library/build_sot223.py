#!/usr/bin/env python
"""library/parts/SOT223.FCStd -- SOT-223 LDO regulator. Sketch-authored marked IC.

EDIT SILKSCREEN below: each line is {"text": ..., "size": <rel>}. ``size`` is
RELATIVE (a cap-height weight between lines); the whole block auto-scales to
fit the device top, so only the ratios matter. Add/remove lines freely.
Run: ~/.venvs/freecad-parametric-3.11/bin/python library/build_sot223.py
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
    {"text": 'AMS', "size": 1.2},
    {"text": '1117-3.3', "size": 0.9},
]

# ---- PACKAGE GEOMETRY ------------------------------------------------------
PACKAGE = dict(
    name="SOT223",
    L=6.5,
    W=3.5,
    H=1.6,
    layout='dual_x',
    n_x=3,
    pitch=2.3,
    lead_len=0.9,
    lead_w=0.7,
    lead_h=0.2,
    body_z_lift_frac=0.18,
    body_material=MATERIALS["ic_epoxy_black"],
    pad_material=MATERIALS["tin_lead"],
)


def build() -> str:
    return build_leaded_part(silkscreen=SILKSCREEN, pin1=False, **PACKAGE)


if __name__ == "__main__":
    print("WROTE", build())
