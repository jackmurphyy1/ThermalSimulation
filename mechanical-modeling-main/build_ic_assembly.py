"""Demo: a board-level assembly that places VSVJ1760 and MI350
packages onto a PCB substrate using FreeCAD 1.1's native Assembly
workbench.

The assembly document references the per-package .FCStd files via
``App::Link`` (one link per placement), so:

  * The source packages remain canonical -- editing the VSVJ1760 builder
    and regenerating its .FCStd transparently updates the assembly on
    next open (no re-import needed).
  * The file stays small (a few KB of links + one PCB BRep).
  * The Assembly workbench can later apply real joints/mates.

Layout (mm, top view):

    +-------------------------------------------------------------+
    |                          PCB                                |
    |   +--------+        +-----------------+                     |
    |   |VSVJ1760|        |    MI350        |                     |
    |   | 40x40  |        |   71.5 x 71.5   |                     |
    |   +--------+        +-----------------+                     |
    +-------------------------------------------------------------+

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python build_ic_assembly.py

The assembly depends on:
  * `output/IC_Common.FCStd`  (built by build_ic_common.py if missing)
  * `output/VSVJ1760.FCStd`   (built by build_vsvj1760.py if missing)
  * `output/MI350.FCStd`      (built by build_mi350.py if missing)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


HERE = os.path.dirname(os.path.abspath(__file__))


def _ensure_dependency(filename: str, builder_module: str) -> str:
    """Return absolute path to ``output/<filename>``, building it via the
    given builder module if missing."""
    target = os.path.join(HERE, "output", filename)
    if os.path.exists(target):
        return target
    import importlib
    mod = importlib.import_module(builder_module)
    if hasattr(mod, "build"):
        # All our builders accept output_path + close_doc
        try:
            mod.build(output_path=target, close_doc=True)
        except TypeError:
            mod.build(output_path=target)
    if not os.path.exists(target):
        raise RuntimeError(
            f"Builder {builder_module} did not produce {target}"
        )
    return target


def build(
    *,
    output_path: Optional[str] = None,
    write_preview: bool = True,
    close_doc: bool = True,
) -> str:
    """Build the board-level assembly. Returns the saved path."""
    if output_path is None:
        output_path = os.path.join(HERE, "output", "IC_Board.FCStd")

    # Make sure required source files exist
    common_path = _ensure_dependency("IC_Common.FCStd",   "build_ic_common")
    vsvj_path   = _ensure_dependency("VSVJ1760.FCStd",    "build_vsvj1760")
    mi350_path  = _ensure_dependency("MI350.FCStd",       "build_mi350")

    import FreeCAD
    import Part

    # Open dependencies (Common first so cross-doc refs resolve)
    common_doc = FreeCAD.openDocument(common_path)
    vsvj_doc   = FreeCAD.openDocument(vsvj_path)
    mi350_doc  = FreeCAD.openDocument(mi350_path)

    # Fresh assembly document
    asm_doc = FreeCAD.newDocument("IC_Board")

    # Save FIRST so cross-doc expressions (referring to IC_Common) can
    # be resolved when added below.
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".",
                exist_ok=True)
    asm_doc.saveAs(output_path)

    # ----- Local spreadsheet with board geometry that pulls from IC_Common -----
    ss = asm_doc.addObject("Spreadsheet::Sheet", "Board")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    rows = [
        ("board_x",      "180.0",  "PCB length (mm)"),
        ("board_y",      "100.0",  "PCB width (mm)"),
        ("board_z",      "=<<IC_Common>>#Globals.board_t_std",
                                  "PCB thickness (from IC_Common)"),
        ("vsvj_offset_x", "-50.0", "VSVJ1760 X offset from board center"),
        ("vsvj_offset_y",  "0.0",  "VSVJ1760 Y offset"),
        ("mi350_offset_x", "35.0", "MI350 X offset from board center"),
        ("mi350_offset_y",  "0.0", "MI350 Y offset"),
    ]
    for i, (alias, val, desc) in enumerate(rows, start=2):
        ss.set(f"A{i}", alias)
        ss.set(f"B{i}", str(val))
        ss.set(f"C{i}", desc)
        ss.setAlias(f"B{i}", alias)
    ss.recompute()

    def V(alias):
        return float(ss.get(alias))

    # ----- PCB body -----
    bx, by, bz = V("board_x"), V("board_y"), V("board_z")
    pcb = asm_doc.addObject("Part::Feature", "PCB")
    pcb.Shape = Part.makeBox(
        bx, by, bz, FreeCAD.Vector(-bx / 2.0, -by / 2.0, -bz),
    )

    # ----- Assembly container -----
    asm = asm_doc.addObject("Assembly::AssemblyObject", "Assembly")

    def _top_level_solids(source_doc):
        """Return every top-level (no parents) object in source_doc that
        carries a non-empty Shape with solids. These are the "visible"
        roots of the package (Substrate, StiffenerRing, cap bodies,
        BgaBalls link, the engraved die, etc.)."""
        names_in_use = set()
        out = []
        for o in source_doc.Objects:
            if o.InList:                          # has a parent, skip
                continue
            tid = o.TypeId
            if tid not in (
                "Part::Feature", "Part::Cut", "Part::Compound",
                "Part::Fuse", "PartDesign::Body", "App::Link",
            ):
                continue
            shp = getattr(o, "Shape", None)
            if shp is None:
                continue
            try:
                if len(shp.Solids) == 0:
                    continue
            except Exception:
                continue
            # Skip hidden helper prototypes (BgaBalls_Proto etc.)
            if getattr(o, "Visibility", True) is False:
                continue
            if o.Name in names_in_use:
                continue
            names_in_use.add(o.Name)
            out.append(o)
        return out

    def _add_package(name: str, source_doc, x: float, y: float,
                     z: float) -> object:
        """Create an App::LinkGroup placed at (x, y, z) containing one
        App::Link per top-level solid in ``source_doc``. The whole group
        moves rigidly when you nudge its Placement.

        Z is the top of the PCB so the package's substrate (which sits
        at z=0 in the source) lands on the board top.
        """
        # Container link group -- moving this moves the entire package
        grp = asm_doc.addObject("App::LinkGroup", name)
        grp.LinkMode = "Auto Delete"   # cleanup children when grp removed
        grp.Placement.Base = FreeCAD.Vector(x, y, z)
        # Build one link per visible top-level solid
        children = []
        for src in _top_level_solids(source_doc):
            sub = asm_doc.addObject(
                "App::Link", f"{name}__{src.Name}",
            )
            sub.LinkedObject = src
            children.append(sub)
        grp.ElementList = children
        # Attach the group under the assembly tree
        asm.addObject(grp)
        return grp

    # Place the two packages on the top of the PCB. PCB top sits at z=0
    # (the box extends from -bz..0), so each package's substrate (which
    # lives at z=0 in its source document) lands flush on the board.
    vsvj_link  = _add_package("VSVJ1760_pkg", vsvj_doc,
                              V("vsvj_offset_x"), V("vsvj_offset_y"), 0.0)
    mi350_link = _add_package("MI350_pkg",    mi350_doc,
                              V("mi350_offset_x"), V("mi350_offset_y"), 0.0)

    # Bind the group Placement.Base.x/y to the spreadsheet so the user
    # can nudge offsets from the GUI without editing Python.
    vsvj_link.setExpression("Placement.Base.x", "Board.vsvj_offset_x")
    vsvj_link.setExpression("Placement.Base.y", "Board.vsvj_offset_y")
    mi350_link.setExpression("Placement.Base.x", "Board.mi350_offset_x")
    mi350_link.setExpression("Placement.Base.y", "Board.mi350_offset_y")

    asm_doc.recompute()
    asm_doc.save()

    # Visibility + materials for the PCB and links
    try:
        from fcstd_visibility import apply_default_visibility
        from materials import MATERIALS, Material
        pcb_material = Material(
            "PCB Solder Mask",
            diffuse=(0.10, 0.40, 0.15),
            specular=(0.20, 0.25, 0.22),
            shininess=0.40,
        )
        apply_default_visibility(
            asm_doc, output_path,
            materials={
                "PCB": pcb_material,
                # Each link group inherits the colors of its source
                # objects (App::Link does this automatically), so we do
                # not assign materials to the link groups themselves.
            },
        )
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"IC_Board: visibility injection failed: {e}\n"
        )

    if write_preview:
        try:
            from render_preview import render_preview
            png = os.path.splitext(output_path)[0] + ".png"
            render_preview(output_path, png,
                           width=1800, height=1100, view="isometric")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"IC_Board preview failed: {e}\n"
            )

    if close_doc:
        for d in (asm_doc, vsvj_doc, mi350_doc, common_doc):
            try:
                FreeCAD.closeDocument(d.Name)
            except Exception:
                pass

    return output_path


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    out = build()
    print(f"[build_ic_assembly] wrote {out}")

