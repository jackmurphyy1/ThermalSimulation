"""Spec tables for every standard library part (AGENTS.md section 17).

The numbers below come from EIA / JEDEC industry-standard dimensions
(matched to what ``component_library/__init__.py`` has historically
returned). Each entry produces one ``library/parts/<NAME>.FCStd``
via ``library/build_all.py``.

Adding a new part: pick the right table (cap-like vs block-like),
add a row, run ``library/build_all.py``. The build_all driver also
backs up the existing file before regenerating so a botched run
doesn't destroy a working library file.
"""
from __future__ import annotations

from materials import MATERIALS


# ----------------------------------------------------------------------
#  Cap-like parts (body + 2 end caps)
#
#  fields: (name, L, W, H, term_frac, body_mat, cap_mat)
# ----------------------------------------------------------------------
CAP_SPECS = [
    # MLCC ceramic capacitors -- standard EIA imperial sizes
    ("C01005", 0.40, 0.20, 0.20, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C0201",  0.60, 0.30, 0.30, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C0402",  1.00, 0.50, 0.50, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C0603",  1.60, 0.80, 0.80, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C0805",  2.00, 1.25, 1.10, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C1206",  3.20, 1.60, 1.40, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C1210",  3.20, 2.50, 1.40, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),
    ("C1812",  4.50, 3.20, 1.60, 0.22,
     MATERIALS["mlcc_ceramic"], MATERIALS["sac305_solder"]),

    # Chip resistors -- dark body, light end caps
    ("R0201",  0.60, 0.30, 0.30, 0.25,
     MATERIALS["ic_epoxy_black"], MATERIALS["sac305_solder"]),
    ("R0402",  1.00, 0.50, 0.40, 0.25,
     MATERIALS["ic_epoxy_black"], MATERIALS["sac305_solder"]),
    ("R0603",  1.60, 0.80, 0.45, 0.25,
     MATERIALS["ic_epoxy_black"], MATERIALS["sac305_solder"]),
    ("R0805",  2.00, 1.25, 0.55, 0.25,
     MATERIALS["ic_epoxy_black"], MATERIALS["sac305_solder"]),
    ("R1206",  3.20, 1.60, 0.55, 0.25,
     MATERIALS["ic_epoxy_black"], MATERIALS["sac305_solder"]),

    # Tantalum / polymer bulk capacitors (wider end caps)
    ("TANT_B", 3.50, 2.80, 1.90, 0.18,
     MATERIALS["tantalum_polymer"], MATERIALS["sac305_solder"]),
    ("TANT_C", 6.00, 3.20, 2.50, 0.18,
     MATERIALS["tantalum_polymer"], MATERIALS["sac305_solder"]),
    ("TANT_D", 7.30, 4.30, 2.90, 0.18,
     MATERIALS["tantalum_polymer"], MATERIALS["sac305_solder"]),
    ("BULK_POLY_3216", 3.20, 1.60, 1.50, 0.18,
     MATERIALS["tantalum_polymer"], MATERIALS["sac305_solder"]),
    ("BULK_POLY_6032", 6.00, 3.20, 2.50, 0.18,
     MATERIALS["tantalum_polymer"], MATERIALS["sac305_solder"]),
]


# ----------------------------------------------------------------------
#  Block-like parts: body + optional dome + optional marking plate
#
#  Each entry is a dict so we can leave dome/plate fields out cleanly.
# ----------------------------------------------------------------------
BLOCK_SPECS = [
    # DDR5 / DDR4 DRAM FBGA -- bevelled body with raised label plate
    dict(name="DRAM_DDR5_FBGA", L=10.70, W=12.00, H=1.10,
         body_material=MATERIALS["ic_epoxy_black"],
         plate_inset=1.0, plate_thickness=0.02,
         plate_material=MATERIALS["ic_epoxy_black"].tweak(
             diffuse=(0.10, 0.10, 0.10))),

    # Power inductors -- bevelled body + raised wire-bundle dome
    dict(name="IND_4040",  L=4.00,  W=4.00,  H=1.80,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),
    dict(name="IND_5050",  L=5.00,  W=5.00,  H=2.20,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),
    dict(name="IND_7070",  L=7.00,  W=7.00,  H=3.20,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),
    dict(name="IND_1010",  L=10.00, W=10.00, H=4.50,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),
    dict(name="IND_1212",  L=12.00, W=12.00, H=6.00,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),

    # SMT crystals / oscillators -- single metallic / IC body
    dict(name="XTAL_5032", L=5.00, W=3.20, H=0.90,
         body_material=MATERIALS["nickel_steel"]),
    dict(name="OSC_7050",  L=7.00, W=5.00, H=1.40,
         body_material=MATERIALS["ic_epoxy_black"]),

    # DDR5 PMIC buck inductor -- molded metal-alloy choke + wire dome
    # (3.6 x 3.0 mm, the size used on a DDR5 RDIMM power cluster).
    dict(name="IND_3630",  L=3.60,  W=3.00,  H=1.50,
         body_material=MATERIALS["inductor_ferrite"],
         dome_r_frac=0.30, dome_h_frac=0.15,
         dome_material=MATERIALS["inductor_ferrite"].tweak(
             diffuse=(0.18, 0.18, 0.20))),

    # DDR5 RDIMM centre-logic ICs -- matte-black molded bodies. These
    # are JEDEC-class reusable parts (any DDR5 module carries an RCD,
    # PMIC, SPD hub and temp sensors), so they live in the library, not
    # inline in the board builder (AGENTS.md section 16/17).
    dict(name="DDR5_RCD",  L=13.00, W=13.00, H=1.40,
         body_material=MATERIALS["ic_epoxy_black"]),   # registering clock driver
    dict(name="DDR5_PMIC", L=6.50,  W=6.50,  H=1.10,
         body_material=MATERIALS["ic_epoxy_black"]),   # power-management IC
    dict(name="DDR5_SPD",  L=3.00,  W=3.00,  H=0.80,
         body_material=MATERIALS["ic_epoxy_black"]),   # SPD hub + temp sensor
    dict(name="DDR5_TS",   L=2.00,  W=1.60,  H=0.40,
         body_material=MATERIALS["ic_epoxy_black"]),   # discrete temp sensor WLCSP

    # Generic IC bodies (QFN / SPD / temp sensor stand-ins). These are
    # body-only -- full lead-frame topology is in the section-17
    # migration table priority 6 (still TODO).
    dict(name="IC_BLOCK_3x3",   L=3.00,  W=3.00,  H=0.90,
         body_material=MATERIALS["ic_epoxy_black"]),
    dict(name="IC_BLOCK_5x5",   L=5.00,  W=5.00,  H=0.90,
         body_material=MATERIALS["ic_epoxy_black"]),
    dict(name="IC_BLOCK_7x7",   L=7.00,  W=7.00,  H=0.90,
         body_material=MATERIALS["ic_epoxy_black"]),
    dict(name="IC_BLOCK_9x9",   L=9.00,  W=9.00,  H=0.90,
         body_material=MATERIALS["ic_epoxy_black"]),
    dict(name="IC_BLOCK_12x12", L=12.00, W=12.00, H=1.20,
         body_material=MATERIALS["ic_epoxy_black"]),
]

