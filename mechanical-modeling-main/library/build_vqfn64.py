#!/usr/bin/env python
"""Build library/parts/VQFN64.FCStd -- a marked QFN-64 IC, sketch-authored.

Run:  ~/.venvs/freecad-parametric-3.11/bin/python library/build_vqfn64.py

-----------------------------------------------------------------------------
EDIT THE SILKSCREEN BELOW.
  * Each entry is one LINE of top marking: {"text": "...", "size": <number>}.
  * ``size`` is RELATIVE (a cap-height weight between lines) -- the whole
    block is auto-scaled to fit the device top, so only the RATIOS matter
    (e.g. a title line at 1.4 prints ~40% taller than a 1.0 line).
  * Add/remove lines freely; the block re-fits and re-centres automatically.
-----------------------------------------------------------------------------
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
    {"text": "AMD",    "size": 1.3},   # logo/maker line (largest)
    {"text": "VQFN64", "size": 1.0},   # part / package
    {"text": "M2480",  "size": 0.7},   # lot / date code (smallest)
]

# ---- PACKAGE GEOMETRY (JEDEC MO-220 VQFN-64, 9x9, 0.5 mm pitch) -------------
PACKAGE = dict(
    name="VQFN64", L=9.0, W=9.0, H=0.9,
    body_material=MATERIALS["ic_epoxy_black"],
    layout="quad", n_x=16, n_y=16, pitch=0.5,
    lead_len=0.40, lead_w=0.25, lead_h=0.20,
    exposed_pad_frac=0.62, pad_material=MATERIALS["tin_lead"],
)


def build() -> str:
    return build_leaded_part(silkscreen=SILKSCREEN, pin1=True, **PACKAGE)


if __name__ == "__main__":
    print("WROTE", build())
