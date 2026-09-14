"""Generic library-grade part builders (AGENTS.md section 17).

Two reusable topology builders -- ``build_cap_part`` (body + 2 end
caps) and ``build_block_part`` (single bevelled body, optionally
with a fused dome / marking plate) -- so the project doesn't need
one bespoke ``build_<name>.py`` per EIA size. The spec tables in
``library/specs.py`` drive them, and ``library/build_all.py`` is
the one-shot driver.

Every produced ``.FCStd`` follows the section-17 contract:

  * ``Params`` spreadsheet with one aliased row per dimension,
  * one ``PartDesign::Body`` per physically distinct sub-solid,
  * each body = Sketch (centered rect/circle, expression-bound)
    -> Pad (Length bound) -> Chamfer (Size bound),
  * body Placement.Base.* expression-bound where non-zero,
  * GuiDocument.xml + per-body PBR material persisted via
    ``apply_default_visibility``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()

import FreeCAD  # noqa: E402
import Part     # noqa: E402
import Sketcher  # noqa: E402

from materials import MATERIALS, Material         # noqa: E402
from fcstd_visibility import apply_default_visibility  # noqa: E402
from freecad_sketch_helpers import (              # noqa: E402
    add_rect_centered_sketch, add_circle_with_expr,
)

PARTS_DIR = HERE / "parts"
PARTS_DIR.mkdir(exist_ok=True)


def _render_mat_key(mat):
    """Reverse-look up the materials.MATERIALS registry KEY for a Material
    object (by identity first, then by display name). None if not a registry
    material (e.g. a one-off ``.tweak()``)."""
    for k, v in MATERIALS.items():
        if v is mat:
            return k
    for k, v in MATERIALS.items():
        if getattr(v, "name", None) == getattr(mat, "name", None):
            return k
    return None


def _write_render_mat(doc, mats) -> None:
    """Persist the part's ``object-name -> materials-KEY`` map into the .FCStd
    as a ``RenderMat`` spreadsheet. This makes the LIBRARY PART the single
    source of truth for its own appearance: any consumer -- a single-part
    render OR an assembly that links this part -- pulls the SAME materials
    (colours/textures) via ``library.loader.material_map_for()``, so a part
    looks identical everywhere (AGENTS.md section 17 uniformity)."""
    rows = []
    for obj_name, mat in (mats or {}).items():
        key = _render_mat_key(mat)
        if key:
            rows.append((str(obj_name), str(key)))
    if not rows:
        return
    try:
        ss = doc.addObject("Spreadsheet::Sheet", "RenderMat")
        ss.set("A1", "Object")
        ss.set("B1", "MaterialKey")
        for i, (obj_name, key) in enumerate(rows, start=2):
            ss.set(f"A{i}", obj_name)
            ss.set(f"B{i}", key)
        doc.recompute()
    except Exception:
        pass


# ----------------------------------------------------------------------
#  Internal helpers
# ----------------------------------------------------------------------
def _origin_xy_plane(body):
    """Look up the body's XY_Plane datum by NAME PREFIX (AGENTS.md
    section 3 -- duplicate bodies get suffixed names like
    ``XY_Plane001``, so numeric indexing breaks)."""
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith("XY_Plane"):
            return f
    raise RuntimeError("Body has no XY_Plane in OriginFeatures")


def _origin_axis(body, prefix: str):
    """Look up an origin axis (``X_Axis`` / ``Y_Axis`` / ``Z_Axis``) by
    NAME PREFIX -- duplicate bodies get suffixed names. Used as the
    LinearPattern Direction reference (App::Line + ``[""]`` token, per
    AGENTS.md section 8.10)."""
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith(prefix):
            return f
    raise RuntimeError(f"Body has no {prefix} in OriginFeatures")


def _add_params(doc, params: List[Tuple[str, str, str]]) -> object:
    """Create the ``Params`` spreadsheet and populate it from a list
    of ``(alias, value, description)`` triples. Values starting with
    ``=`` are persisted as expressions."""
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter")
    ss.set("B1", "Value")
    ss.set("C1", "Description")
    for i, (alias, val, desc) in enumerate(params, start=2):
        ss.set(f"A{i}", alias)
        ss.set(f"B{i}", str(val))
        ss.set(f"C{i}", desc)
        ss.setAlias(f"B{i}", alias)
    ss.recompute()
    return ss


def _attach_xy_sketch(body, name: str) -> object:
    """Add a new Sketch to ``body`` attached to its XY plane."""
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    return sk


def _pad_and_chamfer(body, sketch, pad_name: str, cham_name: str,
                     expr_length: str, expr_bevel: str | None):
    """Pad ``sketch`` by ``Params.<expr_length>`` then chamfer every
    edge by ``Params.<expr_bevel>`` (skip the chamfer if
    ``expr_bevel`` is None or empty). Returns the last feature
    (which becomes the body Tip automatically)."""
    pad = body.newObject("PartDesign::Pad", pad_name)
    pad.Profile = sketch
    pad.setExpression("Length", f"Params.{expr_length}")
    pad.Length2 = 0.0
    pad.Midplane = False
    pad.Reversed = False
    body.Document.recompute()
    if not expr_bevel:
        return pad
    cham = body.newObject("PartDesign::Chamfer", cham_name)
    cham.Base = (pad, [f"Edge{i + 1}" for i in range(len(pad.Shape.Edges))])
    cham.setExpression("Size", f"Params.{expr_bevel}")
    body.Document.recompute()
    return cham


# ----------------------------------------------------------------------
#  Cap-like part topology (body + 2 end caps)
# ----------------------------------------------------------------------
def build_cap_part(*, name: str, L: float, W: float, H: float,
                   term_frac: float = 0.22,
                   body_material: Material = MATERIALS["mlcc_ceramic"],
                   cap_material: Material = MATERIALS["sac305_solder"],
                   body_bevel_frac: float = 0.08,
                   term_bevel_frac: float = 0.06,
                   ) -> str:
    """Build a library .FCStd shaped like a chip cap / resistor:
    one ceramic body in the middle + 2 metallised end caps. Returns
    the absolute path of the written file.

    All five dimensions (L, W, H, term_frac, bevel sizes) become
    spreadsheet aliases, so the user can edit them in the GUI. The
    end caps are separate ``PartDesign::Body`` parts so renderers
    can paint them a different colour from the ceramic body.
    """
    out_path = str(PARTS_DIR / f"{name}.FCStd")
    doc = FreeCAD.newDocument(name)
    params = [
        ("cap_l",      f"{L}",         f"{name} length (mm) -- long axis"),
        ("cap_w",      f"{W}",         f"{name} width (mm)"),
        ("cap_h",      f"{H}",         f"{name} height (mm)"),
        ("term_frac",  f"{term_frac}", "End-cap length / cap_l fraction"),
        ("body_bevel", f"{round(min(H, W) * body_bevel_frac, 4)}",
                       "Ceramic body chamfer (mm)"),
        ("term_bevel", f"{round(min(H, W) * term_bevel_frac, 4)}",
                       "End-cap chamfer (mm)"),
        ("term_l",     "=cap_l * term_frac",       "End-cap length (mm)"),
        ("body_l",     "=cap_l - 2 * term_l",      "Ceramic body length (mm)"),
        ("term_off",   "=(body_l + term_l) / 2",   "End-cap centre offset"),
    ]
    _add_params(doc, params)

    # Ceramic body (centered on origin)
    cb = doc.addObject("PartDesign::Body", "Ceramic_Body")
    sk = _attach_xy_sketch(cb, "Sk_Body")
    add_rect_centered_sketch(sk, 1.0, 1.0,
                             "Params.body_l", "Params.cap_w")
    _pad_and_chamfer(cb, sk, "Pad_Body", "Cham_Body",
                     "cap_h", "body_bevel")

    # Two end caps (X-offset by +/- term_off)
    cap_specs = [("EndCap_Left", "-Params.term_off"),
                 ("EndCap_Right", "Params.term_off")]
    for body_name, x_expr in cap_specs:
        b = doc.addObject("PartDesign::Body", body_name)
        b.setExpression("Placement.Base.x", x_expr)
        sk = _attach_xy_sketch(b, f"Sk_{body_name}")
        add_rect_centered_sketch(sk, 1.0, 1.0,
                                 "Params.term_l", "Params.cap_w")
        _pad_and_chamfer(b, sk,
                         f"Pad_{body_name}", f"Cham_{body_name}",
                         "cap_h", "term_bevel")

    mats = {
        "Ceramic_Body": body_material,
        "EndCap_Left":  cap_material,
        "EndCap_Right": cap_material,
    }
    _write_render_mat(doc, mats)
    doc.recompute()
    doc.saveAs(out_path)
    apply_default_visibility(doc, out_path, materials=mats)
    FreeCAD.closeDocument(doc.Name)
    return out_path


# ----------------------------------------------------------------------
#  Block-like part topology (single bevelled body, optional add-ons)
# ----------------------------------------------------------------------
def build_block_part(*, name: str, L: float, W: float, H: float,
                     body_material: Material,
                     body_bevel_frac: float = 0.08,
                     dome_r_frac: float = 0.0,
                     dome_h_frac: float = 0.0,
                     dome_material: Material | None = None,
                     plate_inset: float = 0.0,
                     plate_thickness: float = 0.0,
                     plate_material: Material | None = None,
                     ) -> str:
    """Build a library .FCStd for a generic IC / inductor / DRAM
    body: one bevelled box centred on (X, Y) with bottom at Z=0,
    optionally with a cylindrical dome on top (inductor wire-bundle
    cap) AND/OR a thin raised marking plate (DRAM label area).

    Everything is a sketch + pad + chamfer (or sketch + pad for the
    thin plate); no ``Part.makeBox``. Materials are assigned per
    body via ``apply_default_visibility``."""
    out_path = str(PARTS_DIR / f"{name}.FCStd")
    doc = FreeCAD.newDocument(name)
    body_bevel = round(min(L, W, H) * body_bevel_frac, 4)

    # Pre-compute the FULL params list (including any dome / plate
    # rows) so the Params spreadsheet exists BEFORE any feature is
    # built. Otherwise features that call setExpression("Length",
    # "Params.body_h") have nothing to resolve against and recompute
    # silently to 0 solids -- the rebuilt spreadsheet later won't
    # un-stick those failed features.
    params = [
        ("body_l",     f"{L}",          f"{name} length X (mm)"),
        ("body_w",     f"{W}",          f"{name} width Y (mm)"),
        ("body_h",     f"{H}",          f"{name} height Z (mm)"),
        ("body_bevel", f"{body_bevel}", "Body chamfer (mm)"),
    ]
    dome_r = round(min(L, W) * dome_r_frac, 4) if dome_r_frac > 0 else 0.0
    dome_h = round(H * dome_h_frac, 4) if dome_h_frac > 0 else 0.0
    if dome_r > 0 and dome_h > 0 and dome_material is not None:
        params += [
            ("dome_r", f"{dome_r}", "Dome radius (mm)"),
            ("dome_h", f"{dome_h}", "Dome height (mm)"),
        ]
    if plate_thickness > 0 and plate_material is not None:
        params += [
            ("plate_inset",     f"{plate_inset}",
             "Marking plate inset from body edge (mm)"),
            ("plate_thickness", f"{plate_thickness}",
             "Marking plate thickness above body (mm)"),
            ("plate_l", "=body_l - 2 * plate_inset",
             "Marking plate length (mm)"),
            ("plate_w", "=body_w - 2 * plate_inset",
             "Marking plate width (mm)"),
        ]
    _add_params(doc, params)
    mats = {}

    # Main body
    mb = doc.addObject("PartDesign::Body", "Body")
    sk = _attach_xy_sketch(mb, "Sk_Body")
    add_rect_centered_sketch(sk, 1.0, 1.0,
                             "Params.body_l", "Params.body_w")
    _pad_and_chamfer(mb, sk, "Pad_Body", "Cham_Body",
                     "body_h", "body_bevel")
    mats["Body"] = body_material

    # Optional dome (e.g. inductor wire-bundle cap)
    if dome_r > 0 and dome_h > 0 and dome_material is not None:
        db = doc.addObject("PartDesign::Body", "Dome")
        # Dome sits on top of the body
        db.setExpression("Placement.Base.z", "Params.body_h")
        sk = _attach_xy_sketch(db, "Sk_Dome")
        # Single circle centred on origin
        add_circle_with_expr(sk, 0.001, 0.001, 1.0,
                             "0.001", "0.001", "Params.dome_r")
        _pad_and_chamfer(db, sk, "Pad_Dome", "Cham_Dome",
                         "dome_h", None)
        mats["Dome"] = dome_material

    # Optional raised marking plate (e.g. DRAM label)
    if plate_thickness > 0 and plate_material is not None:
        pb = doc.addObject("PartDesign::Body", "MarkingPlate")
        pb.setExpression("Placement.Base.z", "Params.body_h")
        sk = _attach_xy_sketch(pb, "Sk_Plate")
        add_rect_centered_sketch(sk, 1.0, 1.0,
                                 "Params.plate_l", "Params.plate_w")
        _pad_and_chamfer(pb, sk, "Pad_Plate", "Cham_Plate",
                         "plate_thickness", None)
        mats["MarkingPlate"] = plate_material

    doc.recompute()

    _write_render_mat(doc, mats)
    doc.saveAs(out_path)
    apply_default_visibility(doc, out_path, materials=mats)
    FreeCAD.closeDocument(doc.Name)
    return out_path


# ----------------------------------------------------------------------
#  Leaded-package topology (molded body + perimeter/side leads +
#  optional exposed thermal pad). Covers QFN / DFN / SOIC / MSOP / SOT.
# ----------------------------------------------------------------------
def _lead_row_body(doc, *, name, side, n, material,
                   place_x_expr, place_y_expr,
                   sk_w_expr, sk_h_expr,
                   pattern_axis, span_expr):
    """One PartDesign::Body holding a single lead pad (centered on the
    body origin, padded UP by Params.lead_h) optionally LinearPattern-ed
    into a row of ``n`` leads. ``side`` is purely for naming.

    place_x_expr / place_y_expr : Body Placement.Base.{x,y} expressions
        (position of the FIRST lead = the row start).
    sk_w_expr / sk_h_expr : the lead pad's X / Y size expressions.
    pattern_axis : "X_Axis" | "Y_Axis" | None (None = single lead).
    span_expr : LinearPattern Length expression = (n-1)*pitch.
    """
    b = doc.addObject("PartDesign::Body", name)
    b.setExpression("Placement.Base.x", place_x_expr)
    b.setExpression("Placement.Base.y", place_y_expr)
    sk = _attach_xy_sketch(b, f"Sk_{name}")
    add_rect_centered_sketch(sk, 1.0, 1.0, sk_w_expr, sk_h_expr)
    pad = b.newObject("PartDesign::Pad", f"Pad_{name}")
    pad.Profile = sk
    pad.setExpression("Length", "Params.lead_h")
    pad.Reversed = False
    doc.recompute()
    tip = pad
    if pattern_axis and n > 1:
        lp = b.newObject("PartDesign::LinearPattern", f"LP_{name}")
        lp.Originals = [pad]
        lp.Direction = (_origin_axis(b, pattern_axis), [""])
        lp.setExpression("Length", span_expr)
        lp.Occurrences = int(n)
        doc.recompute()
        tip = lp
    b.Tip = tip
    doc.recompute()
    return b, material


# ----------------------------------------------------------------------
#  Silkscreen part-marking (text + pin-1 dot)
# ----------------------------------------------------------------------
# Real headless text via FreeType (Part.makeWireString) -- NOT Draft (which
# pulls PySide and won't import headless). The extruded glyphs + pin-1 dot are
# printed MARKINGS (a documented exception to the sketch-only rule, same class
# as the logo engraving in AGENTS.md sec 6) added as thin Part::Feature solids
# on the body top, coloured with `silkscreen_white`.
DEFAULT_FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def make_text_solid(text: str, *, size: float, depth: float,
                    font: str = DEFAULT_FONT):
    """Extruded silkscreen text centred on (X, Y), base at Z=0, raised +Z by
    ``depth``. Returns a Part.Shape (or None if the font yields no glyphs)."""
    wires = Part.makeWireString(text, font, size)
    faces = []
    for ch in wires:
        chw = [w for w in (ch if isinstance(ch, (list, tuple)) else [ch]) if w]
        if not chw:
            continue
        try:
            faces.append(Part.Face(chw))          # outer contour + counters
        except Exception:
            for w in chw:
                try:
                    faces.append(Part.Face(w))
                except Exception:
                    pass
    if not faces:
        return None
    comp = Part.makeCompound(faces)
    c = comp.BoundBox.Center
    comp.translate(FreeCAD.Vector(-c.x, -c.y, 0.0))
    return comp.extrude(FreeCAD.Vector(0, 0, depth))


def _normalize_lines(silkscreen) -> List[Tuple[str, float]]:
    """Accept a flexible silkscreen spec and return [(text, rel_size), ...].

    Accepts: a plain string (one line); a list of strings; a list of
    ``{"text": str, "size": float}`` dicts; or a list of ``(text, size)``
    tuples. ``size`` is a RELATIVE weight (cap-height ratio between lines);
    the whole block is auto-scaled to fit the device, so only ratios matter.
    """
    if isinstance(silkscreen, str):
        return [(silkscreen, 1.0)]
    out: List[Tuple[str, float]] = []
    for it in silkscreen or []:
        if isinstance(it, str):
            out.append((it, 1.0))
        elif isinstance(it, dict):
            out.append((str(it.get("text", "")), float(it.get("size", 1.0))))
        elif isinstance(it, (list, tuple)):
            out.append((str(it[0]), float(it[1]) if len(it) > 1 else 1.0))
    return [(t, s) for (t, s) in out if t]


def _build_multiline_text(lines: List[Tuple[str, float]], *, depth: float,
                          font: str = DEFAULT_FONT, line_gap_frac: float = 0.35):
    """Stack ``lines`` (text, rel_size) top-to-bottom, each centred in X, with
    inter-line gap = ``line_gap_frac * rel_size``. Returns a Part.Shape (block
    centred on origin, base Z=0) preserving the relative line sizes."""
    shapes = []
    cursor = 0.0
    for text, rel in lines:
        t = make_text_solid(text, size=rel, depth=depth, font=font)
        if t is None:
            continue
        h = t.BoundBox.YLength
        t.translate(FreeCAD.Vector(0.0, cursor - h / 2.0, 0.0))
        shapes.append(t)
        cursor -= (h + line_gap_frac * rel)
    if not shapes:
        return None
    comp = shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)
    c = comp.BoundBox.Center
    comp.translate(FreeCAD.Vector(-c.x, -c.y, 0.0))
    return comp


def _add_marking(doc, *, top_z: float, body_l: float, body_w: float,
                 silkscreen, mark_material: Material,
                 depth: float = 0.02, pin1: bool = True,
                 fit_w_frac: float = 0.82, fit_h_frac: float = 0.80,
                 line_gap_frac: float = 0.35,
                 font: str = DEFAULT_FONT) -> Dict[str, Material]:
    """Add a (multi-line) silkscreen marking + pin-1 dot on the body top face
    at world Z=``top_z``. The whole text block is uniformly scaled to fit
    within ``fit_w_frac`` x ``fit_h_frac`` of the body footprint, preserving
    the relative per-line sizes. Returns {objName: Material} to merge in."""
    mats: Dict[str, Material] = {}
    lines = _normalize_lines(silkscreen)
    block = _build_multiline_text(lines, depth=depth, font=font,
                                  line_gap_frac=line_gap_frac) if lines else None
    if block is not None:
        bb = block.BoundBox
        if bb.XLength > 1e-6 and bb.YLength > 1e-6:
            # uniform XY scale so the block fits the device top (Z/depth fixed)
            s = min(body_l * fit_w_frac / bb.XLength,
                    body_w * fit_h_frac / bb.YLength)
            m = FreeCAD.Matrix(); m.scale(s, s, 1.0)
            block = block.transformGeometry(m)
        block.translate(FreeCAD.Vector(0.0, 0.0, top_z))
        f = doc.addObject("Part::Feature", "Marking")
        f.Shape = block
        mats["Marking"] = mark_material
    if pin1:
        r = max(0.10, min(body_l, body_w) * 0.045)
        inset = r * 2.4
        dot = Part.makeCylinder(
            r, depth,
            FreeCAD.Vector(-body_l / 2 + inset, -body_w / 2 + inset, top_z))
        f2 = doc.addObject("Part::Feature", "Pin1Dot")
        f2.Shape = dot
        mats["Pin1Dot"] = mark_material
    return mats


def build_leaded_part(*, name: str, L: float, W: float, H: float,
                      body_material: Material,
                      lead_material: Material = MATERIALS["tin_lead"],
                      layout: str = "quad",     # quad | dual_x | dual_y
                      n_x: int = 0, n_y: int = 0, pitch: float = 0.5,
                      lead_len: float = 0.45, lead_w: float = 0.25,
                      lead_h: float = 0.20,
                      exposed_pad_frac: float = 0.0,
                      pad_material: Material | None = None,
                      body_bevel_frac: float = 0.12,
                      body_z_lift_frac: float = 0.0,
                      silkscreen=None,          # str | list[str|dict|(text,size)]
                      pin1: bool = True,
                      mark_material: Material = MATERIALS["silkscreen_white"],
                      ) -> str:
    """Generic leaded SMT package as a proper sketch->feature library
    part: a bevelled molded body + lead rows on the active sides +
    optional exposed thermal pad. Every dimension is a Params alias.

      layout="quad"   -> leads on all four sides (QFN/DFN/SOIC-ish)
      layout="dual_x" -> leads on +-Y sides only, patterned along X
      layout="dual_y" -> leads on +-X sides only, patterned along Y

    Leads sit at the package bottom (Z in [0, lead_h]); the body is
    lifted by ``body_z_lift_frac * H`` so a gull-wing stand-off reads
    correctly (0 = body bottom flush with lead bottom = QFN).
    """
    out_path = str(PARTS_DIR / f"{name}.FCStd")
    doc = FreeCAD.newDocument(name)
    body_bevel = round(min(L, W, H) * body_bevel_frac, 4)
    body_lift = round(H * body_z_lift_frac, 4)

    params = [
        ("body_l",     f"{L}",          f"{name} body length X (mm)"),
        ("body_w",     f"{W}",          f"{name} body width Y (mm)"),
        ("body_h",     f"{H}",          f"{name} body height Z (mm)"),
        ("body_bevel", f"{body_bevel}", "Body chamfer (mm)"),
        ("body_lift",  f"{body_lift}",  "Body bottom stand-off above leads (mm)"),
        ("lead_len",   f"{lead_len}",   "Lead length (protrusion, mm)"),
        ("lead_w",     f"{lead_w}",     "Lead width (mm)"),
        ("lead_h",     f"{lead_h}",     "Lead / stand-off height (mm)"),
        ("pitch",      f"{pitch}",      "Lead pitch (mm)"),
        ("n_x",        f"{int(n_x)}",   "Leads per X-side row"),
        ("n_y",        f"{int(n_y)}",   "Leads per Y-side row"),
        # Derived row geometry
        ("row_x_start", "=-(n_x - 1) * pitch / 2", "First +-Y-side lead X"),
        ("row_y_start", "=-(n_y - 1) * pitch / 2", "First +-X-side lead Y"),
        ("row_x_span",  "=(n_x - 1) * pitch",      "X-row LinearPattern length"),
        ("row_y_span",  "=(n_y - 1) * pitch",      "Y-row LinearPattern length"),
        ("edge_y",      "=body_w / 2",             "+Y side body edge"),
        ("edge_x",      "=body_l / 2",             "+X side body edge"),
    ]
    if exposed_pad_frac > 0 and pad_material is not None:
        params += [
            ("ep_frac", f"{exposed_pad_frac}", "Exposed-pad size / body fraction"),
            ("ep_l", "=body_l * ep_frac", "Exposed pad length (mm)"),
            ("ep_w", "=body_w * ep_frac", "Exposed pad width (mm)"),
        ]
    _add_params(doc, params)

    mats: Dict[str, Material] = {}

    # --- Molded body (lifted by body_lift so leads show below it) ---
    mb = doc.addObject("PartDesign::Body", "Body")
    if body_lift > 0:
        mb.setExpression("Placement.Base.z", "Params.body_lift")
    sk = _attach_xy_sketch(mb, "Sk_Body")
    add_rect_centered_sketch(sk, 1.0, 1.0, "Params.body_l", "Params.body_w")
    _pad_and_chamfer(mb, sk, "Pad_Body", "Cham_Body", "body_h", "body_bevel")
    mats["Body"] = body_material

    # --- Optional exposed thermal pad (QFN/DFN bottom-center) ---
    if exposed_pad_frac > 0 and pad_material is not None:
        ep = doc.addObject("PartDesign::Body", "ExposedPad")
        sk = _attach_xy_sketch(ep, "Sk_ExposedPad")
        add_rect_centered_sketch(sk, 1.0, 1.0, "Params.ep_l", "Params.ep_w")
        pad = ep.newObject("PartDesign::Pad", "Pad_ExposedPad")
        pad.Profile = sk
        pad.setExpression("Length", "Params.lead_h")
        ep.Document.recompute()
        ep.Tip = pad
        mats["ExposedPad"] = pad_material

    # --- Lead rows ---
    lead_bodies = []
    want_x = layout in ("quad", "dual_x") and n_x > 0   # +-Y sides
    want_y = layout in ("quad", "dual_y") and n_y > 0   # +-X sides
    if want_x:
        # +Y side: lead centered at body edge, row along X
        lead_bodies.append(_lead_row_body(
            doc, name="Lead_Yp", side="+Y", n=n_x, material=lead_material,
            place_x_expr="Params.row_x_start", place_y_expr="Params.edge_y",
            sk_w_expr="Params.lead_w", sk_h_expr="Params.lead_len",
            pattern_axis="X_Axis", span_expr="Params.row_x_span"))
        lead_bodies.append(_lead_row_body(
            doc, name="Lead_Yn", side="-Y", n=n_x, material=lead_material,
            place_x_expr="Params.row_x_start", place_y_expr="-Params.edge_y",
            sk_w_expr="Params.lead_w", sk_h_expr="Params.lead_len",
            pattern_axis="X_Axis", span_expr="Params.row_x_span"))
    if want_y:
        lead_bodies.append(_lead_row_body(
            doc, name="Lead_Xp", side="+X", n=n_y, material=lead_material,
            place_x_expr="Params.edge_x", place_y_expr="Params.row_y_start",
            sk_w_expr="Params.lead_len", sk_h_expr="Params.lead_w",
            pattern_axis="Y_Axis", span_expr="Params.row_y_span"))
        lead_bodies.append(_lead_row_body(
            doc, name="Lead_Xn", side="-X", n=n_y, material=lead_material,
            place_x_expr="-Params.edge_x", place_y_expr="Params.row_y_start",
            sk_w_expr="Params.lead_len", sk_h_expr="Params.lead_w",
            pattern_axis="Y_Axis", span_expr="Params.row_y_span"))
    for b, mat in lead_bodies:
        mats[b.Name] = mat

    # --- Silkscreen part-marking + pin-1 dot on the body top ---
    if silkscreen:
        mats.update(_add_marking(
            doc, top_z=body_lift + H, body_l=L, body_w=W,
            silkscreen=silkscreen, mark_material=mark_material, pin1=pin1))

    doc.recompute()
    _write_render_mat(doc, mats)
    doc.saveAs(out_path)
    apply_default_visibility(doc, out_path, materials=mats)
    FreeCAD.closeDocument(doc.Name)
    return out_path


# ----------------------------------------------------------------------
#  BGA topology (molded body + hemispherical solder-ball grid)
# ----------------------------------------------------------------------
def build_bga_part(*, name: str, L: float, W: float, H: float,
                   n_x: int, n_y: int, pitch: float,
                   ball_r: float, ball_h: float,
                   body_material: Material = MATERIALS["ic_epoxy_black"],
                   ball_material: Material = MATERIALS["sac305_solder"],
                   body_bevel_frac: float = 0.10) -> str:
    """BGA/FBGA package: a bevelled molded body + a grid of solder
    balls authored as proper features. Each ball ROW is one
    PartDesign::Body = Sketch(half-disc) -> Revolution -> LinearPattern
    along X; the rows are stacked in Y by expression-bound body
    Placement (no nested LinearPattern, per AGENTS.md 8.10)."""
    out_path = str(PARTS_DIR / f"{name}.FCStd")
    doc = FreeCAD.newDocument(name)
    body_bevel = round(min(L, W, H) * body_bevel_frac, 4)

    params = [
        ("body_l",     f"{L}",          f"{name} body length X (mm)"),
        ("body_w",     f"{W}",          f"{name} body width Y (mm)"),
        ("body_h",     f"{H}",          f"{name} body height Z (mm)"),
        ("body_bevel", f"{body_bevel}", "Body chamfer (mm)"),
        ("ball_r",     f"{ball_r}",     "Solder-ball radius (mm)"),
        ("ball_h",     f"{ball_h}",     "Ball protrusion below body (mm)"),
        ("pitch",      f"{pitch}",      "Ball pitch (mm)"),
        ("n_x",        f"{int(n_x)}",   "Balls per row (X)"),
        ("n_y",        f"{int(n_y)}",   "Ball rows (Y)"),
        ("grid_x_start", "=-(n_x - 1) * pitch / 2", "First ball X"),
        ("grid_y_start", "=-(n_y - 1) * pitch / 2", "First row Y"),
        ("grid_x_span",  "=(n_x - 1) * pitch",      "Row LinearPattern length"),
    ]
    _add_params(doc, params)
    mats: Dict[str, Material] = {}

    # Body sits ABOVE the balls: body bottom at Z=0, balls hang below.
    mb = doc.addObject("PartDesign::Body", "Body")
    sk = _attach_xy_sketch(mb, "Sk_Body")
    add_rect_centered_sketch(sk, 1.0, 1.0, "Params.body_l", "Params.body_w")
    _pad_and_chamfer(mb, sk, "Pad_Body", "Cham_Body", "body_h", "body_bevel")
    mats["Body"] = body_material

    # One body per ball row. Each: a half-disc sketched on XZ, revolved
    # about Z to make a hemisphere sitting just under the body (Z<0),
    # then LinearPattern along X.
    for iy in range(int(n_y)):
        rb = doc.addObject("PartDesign::Body", f"BallRow_{iy:02d}")
        rb.setExpression("Placement.Base.x", "Params.grid_x_start")
        rb.setExpression("Placement.Base.y",
                         f"Params.grid_y_start + {iy} * Params.pitch")
        # Half-disc profile on the XZ plane (revolve about Z axis).
        sk = rb.newObject("Sketcher::SketchObject", f"Sk_BallRow_{iy:02d}")
        for f in rb.Origin.OriginFeatures:
            if f.Name.startswith("XZ_Plane"):
                xz = f
                break
        sk.AttachmentSupport = [(xz, "")]
        sk.MapMode = "FlatFace"
        # Profile: a half-disc whose flat side is on the revolve (Z) axis,
        # centered at z = -ball_h (so the ball hangs below the body).
        # Build with 3 sketch points -> arc + closing line, then bind.
        import Part as _P
        r = ball_r
        cz = -ball_h
        p_top = FreeCAD.Vector(0.001, cz + r, 0)
        p_bot = FreeCAD.Vector(0.001, cz - r, 0)
        p_mid = FreeCAD.Vector(r, cz, 0)
        a = sk.addGeometry(_P.ArcOfCircle(p_top, p_mid, p_bot), False)
        ln = sk.addGeometry(_P.LineSegment(p_bot, p_top), False)
        sk.addConstraint(Sketcher.Constraint("Coincident", a, 2, ln, 1))
        sk.addConstraint(Sketcher.Constraint("Coincident", a, 1, ln, 2))
        doc.recompute()
        rev = rb.newObject("PartDesign::Revolution", f"Rev_BallRow_{iy:02d}")
        rev.Profile = sk
        rev.ReferenceAxis = (_origin_axis(rb, "Z_Axis"), [""])
        rev.Angle = 360.0
        doc.recompute()
        tip = rev
        if int(n_x) > 1:
            lp = rb.newObject("PartDesign::LinearPattern", f"LP_BallRow_{iy:02d}")
            lp.Originals = [rev]
            lp.Direction = (_origin_axis(rb, "X_Axis"), [""])
            lp.setExpression("Length", "Params.grid_x_span")
            lp.Occurrences = int(n_x)
            doc.recompute()
            tip = lp
        rb.Tip = tip
        mats[rb.Name] = ball_material
    doc.recompute()
    _write_render_mat(doc, mats)
    doc.saveAs(out_path)
    apply_default_visibility(doc, out_path, materials=mats)
    FreeCAD.closeDocument(doc.Name)
    return out_path


