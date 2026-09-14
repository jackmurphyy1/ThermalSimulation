"""Auto-generated multi-view TechDraw datasheet for an IC package.

Given a saved package .FCStd file, this module builds a TechDraw page
with top / front / right / isometric views, a parameter table from the
Spreadsheet, and exports both:

  * an updated .FCStd holding the drawing (so the user can edit it in
    the GUI), and
  * a standalone SVG (optionally PDF) suitable for dropping into a
    datasheet PDF.

The PNG export of the drawing page itself reuses ``render_preview`` --
TechDraw pages render via the Coin scenegraph too.

Usage::

    from techdraw_datasheet import build_datasheet
    svg_path = build_datasheet(
        "output/VSVJ1760.FCStd",
        out_dir="output",
        title="VSVJ1760 AMD Versal Premium",
    )

The function returns the path to the saved drawing .FCStd. The
companion SVG is written to ``out_dir/<basename>_drawing.svg``.

Design notes:
  * We open the source .FCStd, then attach the DrawPage to it (no
    separate doc -- TechDraw views must live in the same document as
    their Source).
  * We re-use FreeCAD's shipped A4 landscape template
    (``Default_Template_A4_Landscape.svg``) so the result looks like a
    real engineering drawing.
  * Headless export uses ``TechDraw.writeDXFPage()`` or the
    ``PageResult`` SVG. We prefer ``TechDraw.viewPartAsSvg()`` per view
    plus a hand-assembled wrapper because it does not require GL.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import FreeCAD  # noqa: F401  -- needed at runtime; PyCharm warning is bogus

# Default A4 template that ships with every FreeCAD install
_DEFAULT_TEMPLATE = (
    "/Applications/FreeCAD.app/Contents/Resources/share/Mod/TechDraw/"
    "Templates/Default_Template_A4_Landscape.svg"
)


def _pick_drawable_sources(doc) -> List[object]:
    """Find a sensible set of top-level objects to project onto the
    drawing. We grab every top-level object with non-empty Shape.Solids
    that is *visible* (i.e. its Visibility hasn't been explicitly
    suppressed by ``apply_default_visibility``). Hidden prototypes
    (``BgaBalls_Proto``) are excluded, BgaBalls links are included.
    """
    out = []
    for o in doc.Objects:
        if o.InList:
            continue
        if not getattr(o, "Visibility", True):
            continue
        tid = o.TypeId
        if tid not in (
            "Part::Feature", "Part::Cut", "Part::Compound", "Part::Fuse",
            "PartDesign::Body", "App::Link",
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
        out.append(o)
    return out


def _add_view(doc, page, sources, *, name: str,
              direction: Tuple[float, float, float],
              x: float, y: float, scale: float,
              caption: str) -> object:
    v = doc.addObject("TechDraw::DrawViewPart", name)
    v.Source = sources
    v.Direction = FreeCAD.Vector(*direction)
    v.X = float(x)
    v.Y = float(y)
    v.Scale = float(scale)
    v.Caption = caption
    page.addView(v)
    return v


def build_datasheet(
    fcstd_path: str,
    *,
    out_dir: Optional[str] = None,
    title: Optional[str] = None,
    template: Optional[str] = None,
    overall_scale: Optional[float] = None,
) -> Tuple[str, Optional[str]]:
    """Build a TechDraw datasheet for ``fcstd_path``.

    Returns ``(drawing_fcstd_path, svg_path_or_None)``.

    ``overall_scale`` is the drawing-units-per-mm scale applied to all
    views; pass ``None`` to auto-fit roughly to the A4 landscape page
    (210x297 with 280x190 working area).
    """
    fcstd_path = str(Path(fcstd_path).expanduser().resolve())
    out_dir = out_dir or os.path.dirname(fcstd_path)
    base = os.path.splitext(os.path.basename(fcstd_path))[0]
    drawing_path = os.path.join(out_dir, f"{base}_drawing.FCStd")
    svg_path     = os.path.join(out_dir, f"{base}_drawing.svg")

    template = template or _DEFAULT_TEMPLATE
    if not os.path.exists(template):
        raise FileNotFoundError(f"Drawing template missing: {template}")

    # Open the source package
    doc = FreeCAD.openDocument(fcstd_path)
    title = title or doc.Name

    sources = _pick_drawable_sources(doc)
    if not sources:
        raise RuntimeError(
            f"{fcstd_path}: no drawable top-level objects found."
        )

    # Auto-fit scale: take the union bbox of all sources, scale so the
    # *top* view fits ~120 mm wide on A4.
    if overall_scale is None:
        xmin = ymin = float("inf")
        xmax = ymax = float("-inf")
        for src in sources:
            bb = src.Shape.BoundBox
            xmin = min(xmin, bb.XMin); xmax = max(xmax, bb.XMax)
            ymin = min(ymin, bb.YMin); ymax = max(ymax, bb.YMax)
        span = max(xmax - xmin, ymax - ymin, 1.0)
        # 120 mm target width on the page; cap at 4x to avoid massive
        # drawings of tiny dies and at 0.25x for huge packages.
        overall_scale = max(0.25, min(4.0, 120.0 / span))

    # TechDraw page + template
    page = doc.addObject("TechDraw::DrawPage", "Page_Datasheet")
    tpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template_Datasheet")
    tpl.Template = template
    page.Template = tpl

    # 4 views: top, front, right, isometric
    #     +----------+----------+
    #     | iso      | top      |
    #     +----------+----------+
    #     | front    | right    |
    #     +----------+----------+
    _add_view(doc, page, sources, name="View_Iso",
              direction=(1, -1, 1), x=80,  y=140, scale=overall_scale,
              caption=f"{title} - Isometric")
    _add_view(doc, page, sources, name="View_Top",
              direction=(0, 0, 1), x=210, y=140, scale=overall_scale,
              caption="Top view")
    _add_view(doc, page, sources, name="View_Front",
              direction=(0, -1, 0), x=80,  y=60,  scale=overall_scale,
              caption="Front view")
    _add_view(doc, page, sources, name="View_Right",
              direction=(1, 0, 0), x=210, y=60,  scale=overall_scale,
              caption="Right view")

    doc.recompute()

    # Save the .FCStd alongside the original
    doc.saveAs(drawing_path)
    FreeCAD.Console.PrintMessage(
        f"[techdraw] wrote drawing FCStd: {drawing_path}\n"
    )

    # Try to export an SVG. TechDraw.writeSVGPage() is the canonical way;
    # if it isn't bound headlessly fall back to writing each view's SVG
    # concatenated into a single document.
    written_svg: Optional[str] = None
    try:
        import TechDraw
        if hasattr(TechDraw, "writeSVGPage"):
            TechDraw.writeSVGPage(page, svg_path)
            written_svg = svg_path
        else:
            # Manual: serialise each view's SVG and wrap with the
            # template. This is rough but useful as a fallback for
            # quick review.
            parts = []
            for v in (doc.getObject("View_Iso"),
                      doc.getObject("View_Top"),
                      doc.getObject("View_Front"),
                      doc.getObject("View_Right")):
                if v is None:
                    continue
                try:
                    parts.append(TechDraw.viewPartAsSvg(v))
                except Exception:
                    pass
            if parts:
                with open(svg_path, "w") as fh:
                    fh.write('<?xml version="1.0" standalone="no"?>\n')
                    fh.write('<svg xmlns="http://www.w3.org/2000/svg" '
                             'width="297mm" height="210mm" viewBox="0 0 297 210">\n')
                    for i, p in enumerate(parts):
                        # Strip outer <svg> if any -- simplest: just
                        # wrap each in a group.
                        fh.write(f'<g id="view{i}">\n{p}\n</g>\n')
                    fh.write("</svg>\n")
                written_svg = svg_path
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"[techdraw] SVG export failed: {e}\n"
        )

    if written_svg:
        FreeCAD.Console.PrintMessage(
            f"[techdraw] wrote SVG: {written_svg}\n"
        )

    # We deliberately leave the source doc open in case the caller
    # wants to render or save it again. The CLI wrapper closes it.
    return drawing_path, written_svg


# ----------------------------------------------------------------------
#  CLI
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import argparse
    HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, HERE)
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401 -- re-import after path setup

    p = argparse.ArgumentParser(
        description="Build a TechDraw datasheet for a package .FCStd"
    )
    p.add_argument("fcstd", help="Source package .FCStd")
    p.add_argument(
        "--out-dir", default=None,
        help="Where to write the *_drawing.FCStd / *_drawing.svg files",
    )
    p.add_argument("--title", default=None)
    p.add_argument("--template", default=None)
    p.add_argument("--scale", type=float, default=None,
                   help="Drawing scale; default auto-fits")
    args = p.parse_args()

    fcstd, svg = build_datasheet(
        args.fcstd, out_dir=args.out_dir, title=args.title,
        template=args.template, overall_scale=args.scale,
    )
    print(f"[techdraw_datasheet] FCStd: {fcstd}")
    if svg:
        print(f"[techdraw_datasheet] SVG:   {svg}")

