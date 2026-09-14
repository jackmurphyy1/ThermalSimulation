"""Headless inspector for generated .FCStd files.

Loads any FreeCAD document and dumps a structured report covering:

  * Top-level objects (those with empty ``InList``) and their geometry
    summary (solids, faces, edges, vertices, bbox, volume).
  * PartDesign body internals: each feature in ``body.Group`` with its
    own shape stats and an explicit ``<TIP>`` marker on the body's Tip.
  * App::Link arrays: linked-object name, ``ElementCount``,
    ``ShowElement``, and the first/last placement so you can sanity-
    check that the array landed where expected.
  * Cross-document references discovered via ``ExpressionEngine``.
  * Zip-level inventory (file size + names) so you can see things like
    ``DiffuseColor_<Name>`` blobs and ``PlacementList`` files.
  * GuiDocument.xml summary (ViewProvider entries with Visibility,
    ShapeColor, ShapeMaterial, DiffuseColor flags).

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python inspect_fcstd.py \\
        output/VSVJ1760.FCStd

Common filtering::

    # Only show objects whose name contains "Cap" (case-insensitive)
    python inspect_fcstd.py output/VSVJ1760.FCStd --filter cap

    # Skip zip / GuiDocument.xml sections (geometry only)
    python inspect_fcstd.py output/VSVJ1760.FCStd --no-zip --no-gui

    # Dump face classification for one object (normals + centers of mass)
    python inspect_fcstd.py output/VSVJ1760.FCStd --faces SiliconDie_Logo

This is the canonical inspector for the "verification workflow" step in
AGENTS.md section 11. Use it BEFORE asking the user to open FreeCAD;
wrong-by-design geometry should be caught here.
"""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path
from typing import Iterable, Optional


HERE = os.path.dirname(os.path.abspath(__file__))


# ----------------------------------------------------------------------
#  Formatting helpers (kept stdout-friendly; no terminal colors)
# ----------------------------------------------------------------------
def _fmt_bbox(bb) -> str:
    try:
        return (
            f"X[{bb.XMin:8.3f},{bb.XMax:8.3f}] "
            f"Y[{bb.YMin:8.3f},{bb.YMax:8.3f}] "
            f"Z[{bb.ZMin:8.3f},{bb.ZMax:8.3f}]"
        )
    except Exception:
        return "<no bbox>"


def _shape_stats(shp) -> str:
    """Compact one-line geometry summary for a Part.Shape."""
    if shp is None:
        return "<no Shape>"
    try:
        n_sol = len(shp.Solids)
        n_fac = len(shp.Faces)
        n_edg = len(shp.Edges)
        vol = shp.Volume if n_sol > 0 else 0.0
        return f"solids={n_sol:>4} faces={n_fac:>4} edges={n_edg:>4} vol={vol:>10.3f}"
    except Exception as e:
        return f"<shape err: {e!r}>"


# ----------------------------------------------------------------------
#  Per-section dumpers
# ----------------------------------------------------------------------
def _dump_objects(doc, *, name_filter: Optional[str] = None,
                  show_bbox: bool = False) -> None:
    print(f"\n=== Objects in document '{doc.Name}' "
          f"({len(doc.Objects)} total) ===")
    needle = name_filter.lower() if name_filter else None

    # Group: top-level (no parents) first, then everything else
    top, inner = [], []
    for o in doc.Objects:
        if needle and needle not in o.Name.lower() and needle not in o.Label.lower():
            continue
        (top if not o.InList else inner).append(o)

    def _print_one(o, indent=""):
        shp = getattr(o, "Shape", None)
        line = f"{indent}{o.Name:30s} {o.TypeId:30s} {_shape_stats(shp)}"
        # App::Link extras
        if o.TypeId == "App::Link":
            lo = getattr(o, "LinkedObject", None)
            ec = getattr(o, "ElementCount", 0)
            pl = getattr(o, "PlacementList", []) or []
            se = getattr(o, "ShowElement", None)
            line += (
                f"  -> {lo.Name if lo else 'BROKEN'} EC={ec} "
                f"pls={len(pl)} ShowElement={se}"
            )
        elif o.TypeId == "App::LinkGroup":
            kids = getattr(o, "ElementList", []) or []
            line += f"  -> LinkGroup of {len(kids)} child(ren)"
        # Position info
        try:
            base = o.Placement.Base
            if any(abs(c) > 1e-9 for c in (base.x, base.y, base.z)):
                line += f"  @({base.x:.2f},{base.y:.2f},{base.z:.2f})"
        except Exception:
            pass
        if not getattr(o, "Visibility", True):
            line += "  [hidden]"
        print(line)
        # Optional: print the WORLD bbox of the rendered shape. Critical
        # for catching "right-shape-but-wrong-Z" bugs like patterned
        # caps that end up floating in air because LinearPattern picked
        # the wrong axis (see AGENTS.md section 8.10).
        if show_bbox and shp is not None:
            try:
                if len(shp.Solids) > 0:
                    bb = shp.BoundBox
                    print(f"{indent}{'':30s} {'':30s} "
                          f"bbox X[{bb.XMin:8.2f},{bb.XMax:8.2f}] "
                          f"Y[{bb.YMin:8.2f},{bb.YMax:8.2f}] "
                          f"Z[{bb.ZMin:8.2f},{bb.ZMax:8.2f}]")
            except Exception:
                pass

    print("\n-- Top-level (potential render roots) --")
    for o in top:
        _print_one(o)
        # Expand PartDesign bodies inline so the Tip is immediately visible
        if o.TypeId == "PartDesign::Body":
            tip = getattr(o, "Tip", None)
            tip_name = tip.Name if tip is not None else None
            for f in o.Group:
                marker = "  <TIP> " if f.Name == tip_name else "        "
                shp = getattr(f, "Shape", None)
                vis = "" if getattr(f, "Visibility", True) else " [hidden]"
                print(f"      {marker}{f.Name:28s} {f.TypeId:28s} "
                      f"{_shape_stats(shp)}{vis}")

    if inner:
        print("\n-- Owned (has parent, hidden from this top-level view) --")
        for o in inner:
            # Already printed under their body above
            if o.TypeId in ("Sketcher::SketchObject", "PartDesign::Plane",
                            "PartDesign::Pad", "PartDesign::Pocket",
                            "PartDesign::Fillet", "PartDesign::Chamfer",
                            "PartDesign::LinearPattern", "PartDesign::Mirrored",
                            "App::Origin", "App::Line", "App::Plane",
                            "App::Point"):
                continue
            _print_one(o, "  ")


def _dump_expressions(doc, *, name_filter: Optional[str] = None) -> None:
    print(f"\n=== ExpressionEngine bindings ===")
    needle = name_filter.lower() if name_filter else None
    any_xdoc = False
    for o in doc.Objects:
        if needle and needle not in o.Name.lower():
            continue
        ee = getattr(o, "ExpressionEngine", None) or []
        if not ee:
            continue
        for prop, expr in ee:
            tag = " [X-DOC]" if "<<" in str(expr) else ""
            if "<<" in str(expr):
                any_xdoc = True
            print(f"  {o.Name:25s} . {prop:25s} = {expr}{tag}")
    if any_xdoc:
        print("\n(NOTE: X-DOC = cross-document reference; the source doc must "
              "be open in the same process for the value to resolve.)")


def _dump_zip(path: str) -> None:
    print(f"\n=== ZIP inventory: {path} ===")
    try:
        with zipfile.ZipFile(path) as z:
            total = 0
            entries = sorted(z.infolist(), key=lambda i: i.filename)
            for info in entries:
                total += info.file_size
                tag = ""
                if info.filename == "GuiDocument.xml":
                    tag = "  <- visibility + colors + materials"
                elif info.filename == "Document.xml":
                    tag = "  <- object graph"
                elif info.filename.startswith("DiffuseColor_"):
                    n = (info.file_size - 4) // 4
                    tag = f"  <- per-face colors ({n} faces)"
                elif info.filename == "PlacementList":
                    tag = "  <- App::Link array placements"
                elif info.filename.endswith(".brp"):
                    tag = "  <- BRep geometry"
                print(f"  {info.file_size:>9d}  {info.filename}{tag}")
            print(f"  ---\n  {total:>9d}  TOTAL uncompressed")
            print(f"  on-disk size: {os.path.getsize(path)} bytes")
    except Exception as e:
        print(f"  <zip read error: {e}>")


def _dump_gui(path: str) -> None:
    print(f"\n=== GuiDocument.xml summary ===")
    try:
        with zipfile.ZipFile(path) as z:
            if "GuiDocument.xml" not in z.namelist():
                print("  (no GuiDocument.xml -- model will open with all "
                      "features hidden. Call apply_default_visibility.)")
                return
            gui = z.read("GuiDocument.xml").decode("utf-8", errors="replace")
    except Exception as e:
        print(f"  <read error: {e}>")
        return

    # Cheap parse: split by <ViewProvider, look at attributes/properties
    import re
    blocks = re.findall(
        r'<ViewProvider name="([^"]+)"[^>]*>(.*?)</ViewProvider>',
        gui, flags=re.DOTALL,
    )
    print(f"  {len(blocks)} ViewProvider entries")
    for name, body in blocks:
        flags = []
        m = re.search(r'<Property name="Visibility"[^>]*>\s*<Bool value="([^"]+)"', body)
        flags.append(f"vis={m.group(1) if m else '?'}")
        if 'ShapeColor' in body:
            flags.append("color")
        if 'ShapeMaterial' in body:
            flags.append("material")
        if 'DiffuseColor' in body:
            m2 = re.search(r'<ColorList file="([^"]+)"', body)
            flags.append(f"face-colors({m2.group(1) if m2 else '?'})")
        print(f"  {name:32s} {' '.join(flags)}")


def _dump_faces(doc, target_name: str) -> None:
    """Per-face classification for one named object. Useful when designing
    a face_colors palette: prints normal direction + center-of-mass for
    each face so you can pick the right geometric criterion."""
    obj = doc.getObject(target_name)
    if obj is None:
        print(f"\n  ERROR: no object named {target_name!r}")
        return
    shp = getattr(obj, "Shape", None)
    if shp is None or not shp.Faces:
        print(f"\n  {target_name}: no faces.")
        return
    print(f"\n=== Face dump for {target_name} ({len(shp.Faces)} faces) ===")
    print(f"  {'idx':>4} {'normal(z)':>9} {'CoM(x,y,z)':>30} {'area':>10}")
    for i, face in enumerate(shp.Faces, start=1):
        try:
            n = face.normalAt(0, 0)
            nz = n.z
        except Exception:
            nz = float("nan")
        cog = face.CenterOfMass
        print(f"  {i:>4} {nz:>+9.3f} "
              f"({cog.x:>8.3f},{cog.y:>8.3f},{cog.z:>8.3f}) "
              f"{face.Area:>10.3f}")


# ----------------------------------------------------------------------
#  CLI entry point
# ----------------------------------------------------------------------
def inspect(
    fcstd_path: str,
    *,
    show_zip: bool = True,
    show_gui: bool = True,
    show_expr: bool = True,
    show_bbox: bool = False,
    name_filter: Optional[str] = None,
    face_targets: Iterable[str] = (),
) -> None:
    fcstd_path = str(Path(fcstd_path).expanduser().resolve())

    sys.path.insert(0, HERE)
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401

    print(f"### Inspecting {fcstd_path}")
    if show_zip:
        _dump_zip(fcstd_path)
    if show_gui:
        _dump_gui(fcstd_path)

    doc = FreeCAD.openDocument(fcstd_path)
    try:
        _dump_objects(doc, name_filter=name_filter, show_bbox=show_bbox)
        if show_expr:
            _dump_expressions(doc, name_filter=name_filter)
        for name in face_targets:
            _dump_faces(doc, name)
    finally:
        try:
            FreeCAD.closeDocument(doc.Name)
        except Exception:
            pass


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Headless inspector for FreeCAD .FCStd files",
    )
    p.add_argument("fcstd", help="Path to the .FCStd file")
    p.add_argument(
        "--filter", default=None,
        help="Only show objects whose Name or Label contains this substring "
             "(case-insensitive).",
    )
    p.add_argument(
        "--faces", action="append", default=[],
        help="Dump per-face classification (normal + CoM) for the named "
             "object. May be passed multiple times.",
    )
    p.add_argument(
        "--no-zip", action="store_true", help="Skip ZIP inventory section",
    )
    p.add_argument(
        "--no-gui", action="store_true",
        help="Skip GuiDocument.xml summary section",
    )
    p.add_argument(
        "--no-expr", action="store_true",
        help="Skip ExpressionEngine listing",
    )
    p.add_argument(
        "--bbox", action="store_true",
        help="Print WORLD bbox (X/Y/Z min..max) under every top-level "
             "object that has solids. Essential for catching geometry "
             "that built correctly but landed in the wrong place "
             "(e.g. caps patterned along Z by mistake).",
    )
    args = p.parse_args()

    inspect(
        args.fcstd,
        show_zip=not args.no_zip,
        show_gui=not args.no_gui,
        show_expr=not args.no_expr,
        show_bbox=args.bbox,
        name_filter=args.filter,
        face_targets=args.faces,
    )

