"""Build a library-grade MLCC capacitor ``.FCStd``.

This is the **canonical template** for every reusable part in
``library/parts/`` (AGENTS.md section 17). It demonstrates the
required pattern end-to-end:

  1. A ``Params`` spreadsheet holds every dimension as an aliased
     cell. The user can edit any row in the FreeCAD GUI and
     Ctrl+Shift+R regenerates the part.
  2. One ``PartDesign::Body`` per physically distinct sub-solid
     (here: ceramic body + 2 metallic end caps).
  3. Each body is built by Sketch (centered rectangle, expression-
     bound to Params) -> Pad (Length bound to Params) -> Chamfer
     (Size bound to Params). NO ``Part.makeBox`` ANYWHERE.
  4. The body Placement is expression-bound so the end caps slide
     correctly when the cap length changes.
  5. The output is saved as ``library/parts/<NAME>.FCStd`` with
     visibility / materials persisted via ``apply_default_visibility``.

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_c0402.py

The same template -- parameterised on (L, W, H, term_frac, NAME) --
is what every future MLCC size, resistor size, IC body, etc. should
follow. Copy this file, rename, change the Params rows, ship it.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
sys.path.insert(0, str(PROJECT_ROOT))

import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()

import FreeCAD  # noqa: E402
import Part     # noqa: E402
import Sketcher  # noqa: E402

from materials import MATERIALS                    # noqa: E402
from fcstd_visibility import apply_default_visibility  # noqa: E402
from freecad_sketch_helpers import add_rect_centered_sketch  # noqa: E402


# ----------------------------------------------------------------------
#  EIA C0402 capacitor (1.00 x 0.50 x 0.50 mm body, 22% end-cap fraction)
# ----------------------------------------------------------------------
PART_NAME = "C0402"
PARAMS = [
    # (alias,     value, description)
    ("cap_l",      "1.00",  "Overall package length (mm) -- long axis"),
    ("cap_w",      "0.50",  "Overall package width (mm) -- short axis"),
    ("cap_h",      "0.50",  "Overall package height (mm) -- Z axis"),
    ("term_frac",  "0.22",  "End-cap (termination) length as fraction of cap_l"),
    ("body_bevel", "0.04",  "Chamfer on ceramic body edges (mm)"),
    ("term_bevel", "0.03",  "Chamfer on end-cap edges (mm)"),
    # Derived
    ("term_l",     "=cap_l * term_frac",     "End-cap length (mm)"),
    ("body_l",     "=cap_l - 2 * term_l",    "Ceramic body length (mm)"),
    ("term_off",   "=(body_l + term_l) / 2", "End-cap centre offset from origin"),
]


def _add_params(doc) -> object:
    """Create the ``Params`` spreadsheet and populate it from
    ``PARAMS``. Returns the spreadsheet object."""
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter")
    ss.set("B1", "Value")
    ss.set("C1", "Description")
    for i, (alias, val, desc) in enumerate(PARAMS, start=2):
        ss.set(f"A{i}", alias)
        ss.set(f"B{i}", str(val))
        ss.set(f"C{i}", desc)
        ss.setAlias(f"B{i}", alias)
    ss.recompute()
    return ss


def _origin_xy_plane(body):
    """Look up the body's XY_Plane datum by NAME PREFIX (AGENTS.md
    section 3 -- duplicate bodies get suffixed names like
    ``XY_Plane001``, so numeric indexing breaks)."""
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith("XY_Plane"):
            return f
    raise RuntimeError("Body has no XY_Plane in OriginFeatures")


def _build_centered_rect_sketch(body, name: str,
                                expr_w: str, expr_h: str,
                                seed_w: float = 1.0,
                                seed_h: float = 1.0) -> object:
    """Add a centered-on-origin rectangle Sketch to ``body``,
    attached to its XY plane. Width and height are bound to the
    Params expressions ``expr_w`` and ``expr_h``.

    Uses the canonical ``add_rect_centered_sketch`` helper from
    ``freecad_sketch_helpers`` (AGENTS.md section 8) -- this is the
    proven pattern for expression-driven rectangles."""
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    add_rect_centered_sketch(
        sk, seed_w, seed_h, f"Params.{expr_w}", f"Params.{expr_h}")
    body.Document.recompute()
    return sk


def _build_pad_with_chamfer(body, sketch, pad_name: str,
                            chamfer_name: str,
                            expr_length: str, expr_bevel: str):
    """Pad the sketch by ``Params.<expr_length>`` then chamfer every
    edge of the resulting solid by ``Params.<expr_bevel>``. Returns
    (pad, chamfer)."""
    pad = body.newObject("PartDesign::Pad", pad_name)
    pad.Profile = sketch
    pad.setExpression("Length", f"Params.{expr_length}")
    pad.Length2 = 0.0
    pad.Midplane = False
    pad.Reversed = False
    body.Document.recompute()

    cham = body.newObject("PartDesign::Chamfer", chamfer_name)
    # Chamfer ALL edges of the pad. Classify by geometric criterion
    # (every edge has nonzero length) rather than hard-coding indices
    # (AGENTS.md section 7).
    edges = [f"Edge{i + 1}" for i in range(len(pad.Shape.Edges))]
    cham.Base = (pad, edges)
    cham.setExpression("Size", f"Params.{expr_bevel}")
    body.Document.recompute()
    return pad, cham


def build(output_path: str | None = None,
          *, close_doc: bool = True) -> str:
    """Build the library-grade ``C0402.FCStd``.

    Returns the path the file was written to."""
    if output_path is None:
        output_path = str(HERE / "parts" / f"{PART_NAME}.FCStd")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    doc = FreeCAD.newDocument(PART_NAME)
    _add_params(doc)

    # ---- Ceramic body (centered on origin) -------------------------
    body = doc.addObject("PartDesign::Body", "Ceramic_Body")
    sk_body = _build_centered_rect_sketch(
        body, "Sk_Body", expr_w="body_l", expr_h="cap_w")
    _build_pad_with_chamfer(
        body, sk_body, "Pad_Body", "Cham_Body",
        expr_length="cap_h", expr_bevel="body_bevel")

    # ---- Left end cap ---------------------------------------------
    left = doc.addObject("PartDesign::Body", "EndCap_Left")
    # Translate the body so the cap sits at X = -term_off
    left.Placement.Base = FreeCAD.Vector(0, 0, 0)
    left.setExpression("Placement.Base.x", "-Params.term_off")
    sk_left = _build_centered_rect_sketch(
        left, "Sk_LeftCap", expr_w="term_l", expr_h="cap_w")
    _build_pad_with_chamfer(
        left, sk_left, "Pad_LeftCap", "Cham_LeftCap",
        expr_length="cap_h", expr_bevel="term_bevel")

    # ---- Right end cap --------------------------------------------
    right = doc.addObject("PartDesign::Body", "EndCap_Right")
    right.setExpression("Placement.Base.x", "Params.term_off")
    sk_right = _build_centered_rect_sketch(
        right, "Sk_RightCap", expr_w="term_l", expr_h="cap_w")
    _build_pad_with_chamfer(
        right, sk_right, "Pad_RightCap", "Cham_RightCap",
        expr_length="cap_h", expr_bevel="term_bevel")

    doc.recompute()

    # ---- Save + persist GUI artefacts (visibility + PBR materials)
    doc.saveAs(output_path)
    apply_default_visibility(
        doc, output_path,
        materials={
            "Ceramic_Body":  MATERIALS["mlcc_ceramic"],
            "EndCap_Left":   MATERIALS["sac305_solder"],
            "EndCap_Right":  MATERIALS["sac305_solder"],
        },
    )

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    return output_path


if __name__ == "__main__":
    path = build()
    print(f"[library/build_c0402] wrote {path}")

