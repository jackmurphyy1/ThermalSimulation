#!/usr/bin/env python
"""One-time SCAFFOLDER: emit a standalone, user-editable per-part builder
``library/build_<pkg>.py`` for each IC package in SPECS, from the
``build_vqfn64.py`` template. Create-if-missing (never clobbers edits).

    python library/_scaffold_ic_scripts.py            # write missing scripts
    python library/build_all_ics.py                   # then build all .FCStd

Each emitted script exposes an editable SILKSCREEN (multi-line, relative
sizes auto-scaled to fit) + a PACKAGE geometry dict. Markings are realistic
maker / part / lot-date strings -- edit freely per part.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# name: (desc, geom-kwargs, silkscreen-lines, pin1)
# geom uses build_leaded_part params: L,W,H, layout, n_x,n_y, pitch,
# lead_len, lead_w, lead_h, exposed_pad_frac, body_z_lift_frac.
SPECS = {
 # ---- QFN (quad, exposed pad, no lead lift) ----
 "VQFN48": ("Power-management QFN-48",
            dict(L=7.0, W=7.0, H=0.9, layout="quad", n_x=12, n_y=12, pitch=0.5,
                 lead_len=0.40, lead_w=0.25, lead_h=0.20, exposed_pad_frac=0.60),
            [{"text":"ADI","size":1.3},{"text":"ADP5054","size":1.0},{"text":"#2449","size":0.7}], True),
 "VQFN32": ("Buck-converter QFN-32",
            dict(L=5.0, W=5.0, H=0.85, layout="quad", n_x=8, n_y=8, pitch=0.5,
                 lead_len=0.40, lead_w=0.25, lead_h=0.20, exposed_pad_frac=0.60),
            [{"text":"TI","size":1.3},{"text":"TPS546","size":1.0},{"text":"AH2K","size":0.7}], True),
 "VQFN20": ("Power QFN-20",
            dict(L=4.0, W=4.0, H=0.85, layout="quad", n_x=5, n_y=5, pitch=0.5,
                 lead_len=0.40, lead_w=0.25, lead_h=0.20, exposed_pad_frac=0.55),
            [{"text":"MPS","size":1.3},{"text":"MP2940","size":1.0},{"text":"2438","size":0.7}], True),
 # ---- LQFP (quad, gull-wing leads, lifted body, no exposed pad) ----
 "LQFP100": ("MCU LQFP-100",
             dict(L=14.0, W=14.0, H=1.4, layout="quad", n_x=25, n_y=25, pitch=0.5,
                  lead_len=0.60, lead_w=0.22, lead_h=0.18, body_z_lift_frac=0.32),
             [{"text":"ST","size":1.3},{"text":"STM32H743","size":1.0},{"text":"VGT6  #41","size":0.7}], True),
 "LQFP64": ("MCU LQFP-64",
            dict(L=10.0, W=10.0, H=1.4, layout="quad", n_x=16, n_y=16, pitch=0.5,
                 lead_len=0.60, lead_w=0.22, lead_h=0.18, body_z_lift_frac=0.32),
            [{"text":"ST","size":1.3},{"text":"STM32F407","size":1.0},{"text":"VGT6","size":0.7}], True),
 "LQFP48": ("MCU LQFP-48",
            dict(L=7.0, W=7.0, H=1.4, layout="quad", n_x=12, n_y=12, pitch=0.5,
                 lead_len=0.60, lead_w=0.22, lead_h=0.18, body_z_lift_frac=0.32),
            [{"text":"MICROCHIP","size":1.1},{"text":"ATSAMD51","size":1.0},{"text":"J19A","size":0.7}], True),
 # ---- SOIC / TSSOP / MSOP (dual, gull-wing, lifted) ----
 "SOIC8": ("8-pin SOIC EEPROM",
           dict(L=4.9, W=3.9, H=1.5, layout="dual_x", n_x=4, pitch=1.27,
                lead_len=0.60, lead_w=0.41, lead_h=0.20, body_z_lift_frac=0.22),
           [{"text":"MICROCHIP","size":1.0},{"text":"24AA512","size":1.0},{"text":"I/SN","size":0.7}], True),
 "SOIC14": ("14-pin SOIC quad op-amp",
            dict(L=8.65, W=3.9, H=1.5, layout="dual_x", n_x=7, pitch=1.27,
                 lead_len=0.60, lead_w=0.41, lead_h=0.20, body_z_lift_frac=0.22),
            [{"text":"TI","size":1.3},{"text":"TL074","size":1.0},{"text":"CDR G4","size":0.7}], True),
 "SOIC16": ("16-pin SOIC isolator",
            dict(L=9.9, W=3.9, H=1.5, layout="dual_x", n_x=8, pitch=1.27,
                 lead_len=0.60, lead_w=0.41, lead_h=0.20, body_z_lift_frac=0.22),
            [{"text":"ADI","size":1.3},{"text":"ADM2587E","size":1.0},{"text":"#2440","size":0.7}], True),
 "TSSOP20": ("20-pin TSSOP level shifter",
             dict(L=6.5, W=4.4, H=1.1, layout="dual_x", n_x=10, pitch=0.65,
                  lead_len=0.55, lead_w=0.27, lead_h=0.15, body_z_lift_frac=0.20),
             [{"text":"TI","size":1.2},{"text":"TXS0108E","size":1.0},{"text":"PWR","size":0.7}], True),
 "TSSOP28": ("28-pin TSSOP MCU",
             dict(L=9.7, W=4.4, H=1.1, layout="dual_x", n_x=14, pitch=0.65,
                  lead_len=0.55, lead_w=0.27, lead_h=0.15, body_z_lift_frac=0.20),
             [{"text":"TI","size":1.2},{"text":"MSP430G2","size":1.0},{"text":"2447A","size":0.7}], True),
 "MSOP10": ("10-pin MSOP precision amp",
            dict(L=3.0, W=3.0, H=1.0, layout="dual_x", n_x=5, pitch=0.5,
                 lead_len=0.45, lead_w=0.22, lead_h=0.15, body_z_lift_frac=0.20),
            [{"text":"ADI","size":1.2},{"text":"ADM4168","size":1.0}], True),
 # ---- DFN (dual, exposed pad, no lift) ----
 "DFN8": ("8-pin DFN NOR flash",
          dict(L=6.0, W=5.0, H=0.75, layout="dual_x", n_x=4, pitch=1.27,
               lead_len=0.35, lead_w=0.40, lead_h=0.20, exposed_pad_frac=0.55),
          [{"text":"MICRON","size":1.1},{"text":"MT25QL128","size":1.0},{"text":"2438","size":0.7}], True),
 # ---- SOT / SOD (small; tiny codes, no pin-1) ----
 "SOT223": ("SOT-223 LDO regulator",
            dict(L=6.5, W=3.5, H=1.6, layout="dual_x", n_x=3, pitch=2.3,
                 lead_len=0.90, lead_w=0.70, lead_h=0.20, body_z_lift_frac=0.18),
            [{"text":"AMS","size":1.2},{"text":"1117-3.3","size":0.9}], False),
 "SOT23_6": ("SOT-23-6 converter",
             dict(L=2.9, W=1.6, H=1.0, layout="dual_x", n_x=3, pitch=0.95,
                  lead_len=0.50, lead_w=0.40, lead_h=0.15, body_z_lift_frac=0.15),
             [{"text":"TPS","size":1.0}], False),
 "SOT23_5": ("SOT-23-5 LDO",
             dict(L=2.9, W=1.6, H=1.0, layout="dual_x", n_x=3, pitch=0.95,
                  lead_len=0.50, lead_w=0.40, lead_h=0.15, body_z_lift_frac=0.15),
             [{"text":"LAOG","size":1.0}], False),
 "SOT23": ("SOT-23 transistor",
           dict(L=2.9, W=1.3, H=1.0, layout="dual_x", n_x=2, pitch=0.95,
                lead_len=0.50, lead_w=0.40, lead_h=0.15, body_z_lift_frac=0.15),
           [{"text":"1AM","size":1.0}], False),
 "SOD123": ("SOD-123 diode",
            dict(L=3.6, W=1.7, H=1.0, layout="dual_x", n_x=1, pitch=1.0,
                 lead_len=0.50, lead_w=1.10, lead_h=0.20, body_z_lift_frac=0.12),
            [{"text":"L4","size":1.0}], False),
 # ---- Power MOSFET (approx: dual source/gate + drain exposed pad) ----
 "LFPAK33": ("LFPAK33 power MOSFET",
             dict(L=3.3, W=3.3, H=1.0, layout="dual_x", n_x=3, pitch=0.65,
                  lead_len=0.45, lead_w=0.35, lead_h=0.20, exposed_pad_frac=0.62),
             [{"text":"NXP","size":1.2},{"text":"PSMN","size":1.0},{"text":"R30","size":0.7}], False),
}

TEMPLATE = '''#!/usr/bin/env python
"""library/parts/{name}.FCStd -- {desc}. Sketch-authored marked IC.

EDIT SILKSCREEN below: each line is {{"text": ..., "size": <rel>}}. ``size`` is
RELATIVE (a cap-height weight between lines); the whole block auto-scales to
fit the device top, so only the ratios matter. Add/remove lines freely.
Run: ~/.venvs/freecad-parametric-3.11/bin/python library/build_{lname}.py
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
SILKSCREEN = {silk}

# ---- PACKAGE GEOMETRY ------------------------------------------------------
PACKAGE = dict(
    name="{name}",
{geom}
    body_material=MATERIALS["ic_epoxy_black"],
    pad_material=MATERIALS["tin_lead"],
)


def build() -> str:
    return build_leaded_part(silkscreen=SILKSCREEN, pin1={pin1}, **PACKAGE)


if __name__ == "__main__":
    print("WROTE", build())
'''


def _fmt_silk(lines):
    rows = ",\n".join(
        '    {{"text": {!r}, "size": {}}}'.format(d["text"], d["size"]) for d in lines)
    return "[\n" + rows + ",\n]"


def _fmt_geom(geom):
    return "\n".join("    {}={!r},".format(k, v) for k, v in geom.items())


def main():
    created, skipped = [], []
    for name, (desc, geom, silk, pin1) in SPECS.items():
        lname = name.lower()
        path = os.path.join(HERE, "build_%s.py" % lname)
        if os.path.exists(path):
            skipped.append(lname)
            continue
        src = TEMPLATE.format(name=name, lname=lname, desc=desc,
                              silk=_fmt_silk(silk), geom=_fmt_geom(geom),
                              pin1=bool(pin1))
        with open(path, "w") as f:
            f.write(src)
        created.append(lname)
    print("created:", created)
    print("skipped (exists):", skipped)


if __name__ == "__main__":
    main()
