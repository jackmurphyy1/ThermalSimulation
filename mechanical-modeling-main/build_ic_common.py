"""Generate ``output/IC_Common.FCStd`` -- the shared globals document.

This file exposes a single ``Spreadsheet::Sheet`` called ``Globals``
whose cell aliases hold values that ought to be the same across all IC
packages on a given board (JEDEC ball pitches, standard ENIG pad
finish thickness, default solder paste height, etc.). Other documents
reference these aliases via FreeCAD's cross-document expression
syntax::

    obj.setExpression("MyLength", "<<IC_Common>>#Globals.ball_pitch_jedec * 10")

**Important:** any document that uses cross-doc expressions MUST be
saved to disk BEFORE the expression is set. Otherwise FreeCAD raises
``RuntimeError: Owner document not saved`` because it can't resolve a
relative path. Builders that opt into this should:

  1. Open or rebuild `output/IC_Common.FCStd` (via :func:`build` here).
  2. Call ``doc.saveAs(my_output_path)`` on the *new* document first.
  3. Then add features and call ``setExpression`` with ``<<IC_Common>>``
     references.

The shared sheet is loaded into the open document tree automatically
the first time another document references it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

import FreeCAD


# Every value here is the "canonical" default. Per-package builders
# override them locally if they need to (e.g. a 0.45 mm pitch BGA).
GLOBALS = [
    # alias              value          unit / note
    ("ball_pitch_jedec",  "0.92",      "Default JEDEC BGA pitch (mm)"),
    ("ball_diameter_std", "0.45",      "JEDEC BGA ball diameter for that pitch (mm)"),
    ("ball_truncation",   "0.05",      "Ball flat contact patch height (mm)"),
    ("solder_mask_t",     "0.025",     "Solder mask thickness (mm)"),
    ("enig_finish_t",     "0.0005",    "ENIG nickel-gold pad finish thickness (mm)"),
    ("substrate_t_std",   "0.40",      "Default substrate thickness (mm)"),
    ("die_attach_t",      "0.025",     "Die attach material thickness (mm)"),
    ("stiffener_t_std",   "1.10",      "Typical stiffener metal thickness (mm)"),

    # PCB / board-level helpers (for the assembly demo)
    ("board_t_std",       "1.60",      "Default PCB thickness (mm)"),
    ("board_color_r",     "0.10",      "PCB solder-mask R"),
    ("board_color_g",     "0.40",      "PCB solder-mask G"),
    ("board_color_b",     "0.15",      "PCB solder-mask B"),
]


def build(*, output_path: Optional[str] = None, close_doc: bool = True) -> str:
    """Create ``IC_Common.FCStd``. Returns the path it was written to."""
    doc = FreeCAD.newDocument("IC_Common")
    ss = doc.addObject("Spreadsheet::Sheet", "Globals")
    ss.set("A1", "Parameter")
    ss.set("B1", "Value")
    ss.set("C1", "Description")
    r = 1
    for alias, val, desc in GLOBALS:
        r += 1
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)
    ss.recompute()

    if output_path is None:
        output_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "output", "IC_Common.FCStd",
        )
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".",
                exist_ok=True)
    doc.saveAs(output_path)

    # Visibility: the spreadsheet should be visible on open
    try:
        from fcstd_visibility import apply_default_visibility
        apply_default_visibility(doc, output_path)
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"IC_Common: could not inject GuiDocument.xml: {e}\n"
        )

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    return output_path


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401 -- re-import after path setup
    out = build()
    print(f"[build_ic_common] wrote {out}")

