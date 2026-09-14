"""
AMD VSVJ1760 (Versal Premium Gen 2, 2VP3202) — FreeCAD Parametric Model
=======================================================================
Headless-friendly version.

Two ways to use this file:

1) From plain Python via the bundled FreeCAD module (recommended):
       python3 run_vsvj1760.py
   This will internally call `build_vsvj1760.build(...)` and save a .FCStd.

2) Inside FreeCAD as a Macro:
       Open FreeCAD -> Macro -> Macros... -> Execute this file.
   When run as a script (no `__name__ == "__main__"` invocation other than
   the macro path), the bottom of this file will call build() with defaults.

Style mirrors the working `connectx8_housing_v8.py`:
   - Spreadsheet `Params` with aliases
   - PartDesign Body + Sketches with expression-linked constraints
   - Pad / Pocket features driven by spreadsheet expressions
"""

from __future__ import annotations

import FreeCAD
import Part
import Sketcher

# ================================================================
#  SKETCH HELPERS
#  Re-export the shared helpers (see freecad_sketch_helpers.py).
#  They live in a separate module so other builders can reuse them.
# ================================================================
from freecad_sketch_helpers import (
    add_rect_centered_sketch as _add_rect_centered_sketch,
    add_circle_with_expr as _add_circle_with_expr,
)
from ball_array import build_ball_field
from materials import MATERIALS
from pd_caps import build_pd_cap_rows, cap_ring_rows


# ================================================================
#  MAIN BUILDER
# ================================================================
def build(
    *,
    document_name: str = "VSVJ1760",
    output_path: str | None = None,
    include_balls: bool = True,
    ball_mode: str = "link",           # "link" (App::Link array) or "compound"
    caps_mode: str = "partdesign",     # "partdesign" (Body+Sketch+Pad+LP) or "compound"
    write_preview: bool = True,        # render output/<name>.png via freecadcmd
    close_doc: bool = False,
):
    """Build the VSVJ1760 model in a fresh FreeCAD document.

    Args:
        document_name: name of the document to create.
        output_path: if provided, the document is saved to this .FCStd file.
        include_balls: include the BGA ball field body.
        close_doc: close the document after saving (useful in headless mode).

    Returns:
        The FreeCAD document object (or None if closed).
    """
    doc = FreeCAD.newDocument(document_name)

    # --- Spreadsheet ---
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias, val, desc=""):
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    # Identification
    P("package_code", "VSVJ1760", "AMD package code")
    P("device",       "2VP3202",  "Versal Premium Gen 2 FPGA")

    # Overall package envelope
    P("body_x", "40.0", "Package size X (mm)")
    P("body_y", "40.0", "Package size Y (mm)")
    P("body_z", "1.65", "Total package thickness (mm) -- AMD spec")

    # Stack-up:
    #   Z=[0 .. substrate_z]            : organic substrate (laminate)
    #   Z=[substrate_z .. body_z]       : metallic stiffener RING (picture frame)
    #   Z=[substrate_z .. die_top]      : silicon die in ring opening
    #   Z=[substrate_z .. cap_z]        : SMT decoupling caps around die
    P("substrate_z",   "0.30", "Substrate (laminate) thickness (mm)")
    P("ring_z",        "=body_z - substrate_z", "Stiffener ring height (mm)")
    P("ring_outer_inset", "0.50",
      "Ring outer edge inset from substrate edge (mm)")
    P("ring_width",    "5.00",  "Ring frame width (picture-frame thickness) (mm)")

    # Silicon die (the actual FPGA SoC chiplet)
    P("die_x",         "23.0",  "Silicon die X size (mm)")
    P("die_y",         "23.0",  "Silicon die Y size (mm)")
    P("die_z",         "0.78",  "Silicon die thickness (mm)  -- slightly below ring top")

    # Decoupling capacitors (0402-class LICCs around the die)
    P("cap_x",         "1.00",  "Cap length (mm)")
    P("cap_y",         "0.50",  "Cap width (mm)")
    P("cap_z",         "0.50",  "Cap height (mm)")
    P("cap_gap_die",   "1.20",  "Gap between die edge and nearest cap row (mm)")
    P("cap_pitch",     "1.30",  "Cap-to-cap center pitch along a row (mm)")
    P("cap_rows",      "2",     "Number of cap rows along each side of the die")
    P("cap_row_pitch", "0.90",  "Distance between adjacent rows (mm)")

    # Ball field (BGA)
    # NOTE: exaggerated for visibility. AMD-accurate values:
    #   diameter 0.45, truncation ~0.05.
    P("ball_pitch",      "0.92", "Ball pitch (mm)")
    P("ball_diameter",   "0.60", "Nominal ball diameter (mm) [exaggerated]")
    P("ball_truncation", "0.10", "Flat contact patch height removed from top (mm)")
    P("grid_nx",         "42",   "Ball grid columns")
    P("grid_ny",         "42",   "Ball grid rows")
    P("ball_count",      "1760", "Populated ball count (4 corners depopulated)")

    # Pin 1 marker (laser-etched dimple on the stiffener ring)
    P("pin1_d",     "0.80", "Pin-1 marker diameter (mm)")
    P("pin1_depth", "0.10", "Pin-1 marker pocket depth (mm)")
    P("pin1_inset", "2.00", "Pin-1 marker inset from ring outer corner (mm)")

    # Cosmetic (stiffener ring is a sheet-metal stamping -> all fillets, no
    # chamfers; large radii on the four inner vertical corners give the deep
    # rounded opening of a formed metal frame, smaller radii on the outer
    # vertical corners, and a unified medium radius on every horizontal rim.
    P("ring_fillet_h",       "0.50",
      "Ring horizontal-edge fillet (all top & bottom inner+outer rims) (mm)")
    P("ring_fillet_vert_in", "3.00",
      "Ring inner vertical-corner fillet (around the die opening) (mm)")
    P("ring_fillet_vert_out","1.00",
      "Ring outer vertical-corner fillet (outer corners of the frame) (mm)")
    P("die_top_chamfer",  "0.10", "Die top-edge chamfer (mm)")

    # AMD logo (Versal Premium wordmark, engraved into die top)
    # Versal.dxf has aspect ~1.7:1 so we size it conservatively to fit the
    # square die. Use logo_width as the limiting dimension; the helper
    # scales uniformly.
    P("logo_width",     "16.0", "Versal logo target width on die (mm)")
    P("logo_depth",     "0.04", "Logo engraving depth (mm)")
    P("logo_y_offset",  "0.0",  "Logo Y offset from die center (mm)")

    # Derived
    P("ball_radius",  "=ball_diameter / 2")
    P("field_span_x", "=(grid_nx - 1) * ball_pitch")
    P("field_span_y", "=(grid_ny - 1) * ball_pitch")
    P("field_x0",     "=-field_span_x / 2", "Lower-left ball X")
    P("field_y0",     "=-field_span_y / 2", "Lower-left ball Y")
    P("ring_outer_x", "=body_x - 2 * ring_outer_inset")
    P("ring_outer_y", "=body_y - 2 * ring_outer_inset")
    P("ring_inner_x", "=ring_outer_x - 2 * ring_width")
    P("ring_inner_y", "=ring_outer_y - 2 * ring_width")

    ss.recompute()

    def V(alias):
        return float(ss.get(alias))

    bx = V("body_x"); by = V("body_y"); bz = V("body_z")
    sub_z = V("substrate_z"); ring_z = V("ring_z")
    ring_inset = V("ring_outer_inset"); ring_w = V("ring_width")
    die_x = V("die_x"); die_y = V("die_y"); die_z = V("die_z")
    cap_x = V("cap_x"); cap_y = V("cap_y"); cap_z = V("cap_z")
    cap_gap = V("cap_gap_die"); cap_pitch = V("cap_pitch")
    cap_rows = int(V("cap_rows")); cap_row_pitch = V("cap_row_pitch")
    pitch = V("ball_pitch"); ball_r = V("ball_radius"); trunc = V("ball_truncation")
    nx = int(V("grid_nx")); ny = int(V("grid_ny"))
    fx0 = V("field_x0");    fy0 = V("field_y0")
    excluded = {(0, 0), (0, ny - 1), (nx - 1, 0), (nx - 1, ny - 1)}

    # ============================================================
    #  SUBSTRATE BODY (bottom laminate, where balls attach)
    #  Z = [0 .. substrate_z]
    # ============================================================
    substrate = doc.addObject("PartDesign::Body", "Substrate")

    sk_sub = substrate.newObject("Sketcher::SketchObject", "Sk_Substrate")
    sk_sub.AttachmentSupport = [(substrate.Origin.OriginFeatures[3], "")]
    sk_sub.MapMode = "FlatFace"
    _add_rect_centered_sketch(sk_sub, bx, by, "Params.body_x", "Params.body_y")
    doc.recompute()

    pad_sub = substrate.newObject("PartDesign::Pad", "Pad_Substrate")
    pad_sub.Profile = sk_sub
    pad_sub.setExpression("Length", "Params.substrate_z")
    doc.recompute()

    # ============================================================
    #  STIFFENER RING BODY  (metal picture frame around the die)
    #  Pad outer rect, then pocket inner rect through it -> hollow frame.
    #  Z = [substrate_z .. body_z]
    # ============================================================
    ring = doc.addObject("PartDesign::Body", "StiffenerRing")
    ring.setExpression("Placement.Base.z", "Params.substrate_z")

    # Outer profile
    sk_ring_outer = ring.newObject("Sketcher::SketchObject", "Sk_RingOuter")
    sk_ring_outer.AttachmentSupport = [(ring.Origin.OriginFeatures[3], "")]
    sk_ring_outer.MapMode = "FlatFace"
    rox = bx - 2 * ring_inset
    roy = by - 2 * ring_inset
    _add_rect_centered_sketch(
        sk_ring_outer, rox, roy,
        "Params.ring_outer_x", "Params.ring_outer_y",
    )
    doc.recompute()

    pad_ring = ring.newObject("PartDesign::Pad", "Pad_Ring")
    pad_ring.Profile = sk_ring_outer
    pad_ring.setExpression("Length", "Params.ring_z")
    doc.recompute()

    # Inner cutout (the big opening that exposes the die area)
    sk_ring_inner = ring.newObject("Sketcher::SketchObject", "Sk_RingInner")
    sk_ring_inner.AttachmentSupport = [(ring.Origin.OriginFeatures[3], "")]
    sk_ring_inner.MapMode = "FlatFace"
    rix = rox - 2 * ring_w
    riy = roy - 2 * ring_w
    _add_rect_centered_sketch(
        sk_ring_inner, rix, riy,
        "Params.ring_inner_x", "Params.ring_inner_y",
    )
    doc.recompute()

    pock_ring = ring.newObject("PartDesign::Pocket", "Pocket_RingOpening")
    pock_ring.Profile = sk_ring_inner
    pock_ring.Type = 1  # Through All
    pock_ring.Reversed = True   # cut +Z (upward through the pad)
    doc.recompute()

    # Pin-1 dimple on the ring top corner
    dp_ring_top = ring.newObject("PartDesign::Plane", "DP_RingTop")
    dp_ring_top.AttachmentSupport = [(ring.Origin.OriginFeatures[3], "")]
    dp_ring_top.MapMode = "FlatFace"
    dp_ring_top.setExpression("AttachmentOffset.Base.z", "Params.ring_z")
    doc.recompute()

    sk_pin1 = ring.newObject("Sketcher::SketchObject", "Sk_Pin1")
    sk_pin1.AttachmentSupport = [(dp_ring_top, "")]
    sk_pin1.MapMode = "FlatFace"
    p1_cx = -rox / 2 + V("pin1_inset")
    p1_cy =  roy / 2 - V("pin1_inset")
    _add_circle_with_expr(
        sk_pin1, p1_cx, p1_cy, V("pin1_d") / 2,
        "-Params.ring_outer_x / 2 + Params.pin1_inset",
        " Params.ring_outer_y / 2 - Params.pin1_inset",
        "Params.pin1_d / 2",
    )
    doc.recompute()

    pock_pin1 = ring.newObject("PartDesign::Pocket", "Pocket_Pin1")
    pock_pin1.Profile = sk_pin1
    pock_pin1.setExpression("Length", "Params.pin1_depth")
    pock_pin1.Reversed = False
    doc.recompute()

    # Sheet-metal stiffener: ALL edges are fillets (no chamfers).
    #
    # Applied in three passes, in this specific order so OCCT can blend
    # them into a smooth formed-metal surface:
    #
    #   1. INNER vertical corners (Radius = ring_fillet_vert_in, ~3 mm)
    #      The 4 corners of the rectangular opening that frames the die.
    #      Large radius -> opening looks like a generously-rounded rectangle.
    #   2. OUTER vertical corners (Radius = ring_fillet_vert_out, ~1 mm)
    #      The 4 outside corners of the frame.
    #   3. HORIZONTAL edges (Radius = ring_fillet_h, ~0.5 mm)
    #      Every top + bottom rim, both outer and inner. After the vertical
    #      corner fillets, the rims are now made of straight segments +
    #      arcs; OCCT fillets the entire chain smoothly.
    #
    # Edges are classified by VERTEX POSITION (not Edge index), so the
    # classification is stable across previous fillet passes that
    # renumber edges.
    EPS = 1e-3
    rtz = float(V("ring_z"))
    half_ox = rox / 2.0; half_oy = roy / 2.0   # outer half-widths
    half_ix = rix / 2.0; half_iy = riy / 2.0   # inner half-widths

    def _edges_at_inner_vertical_corners(shape):
        """Vertical straight edges whose midpoint XY is at an inner corner."""
        names = []
        for i, e in enumerate(shape.Edges, start=1):
            v0, v1 = e.Vertexes[0], e.Vertexes[-1]
            # Must be vertical (Z differs, XY constant) and straight
            if abs(v0.Z - v1.Z) < EPS:
                continue
            if abs(v0.X - v1.X) > EPS or abs(v0.Y - v1.Y) > EPS:
                continue   # not a pure vertical line
            x, y = v0.X, v0.Y
            # Inner corner: |x| close to half_ix AND |y| close to half_iy
            if (abs(abs(x) - half_ix) < EPS) and (abs(abs(y) - half_iy) < EPS):
                names.append(f"Edge{i}")
        return names

    def _edges_at_outer_vertical_corners(shape):
        names = []
        for i, e in enumerate(shape.Edges, start=1):
            v0, v1 = e.Vertexes[0], e.Vertexes[-1]
            if abs(v0.Z - v1.Z) < EPS:
                continue
            if abs(v0.X - v1.X) > EPS or abs(v0.Y - v1.Y) > EPS:
                continue
            x, y = v0.X, v0.Y
            if (abs(abs(x) - half_ox) < EPS) and (abs(abs(y) - half_oy) < EPS):
                names.append(f"Edge{i}")
        return names

    def _horizontal_edges(shape):
        """Every edge whose endpoints share the same Z (top or bottom rim)."""
        names = []
        for i, e in enumerate(shape.Edges, start=1):
            v0, v1 = e.Vertexes[0], e.Vertexes[-1]
            if abs(v0.Z - v1.Z) < EPS:
                names.append(f"Edge{i}")
        return names

    last = pock_ring

    # Pass 1: inner vertical corners (large radius)
    inner_v = _edges_at_inner_vertical_corners(last.Shape)
    if inner_v:
        fl_iv = ring.newObject("PartDesign::Fillet", "Fillet_RingInnerVert")
        fl_iv.Base = (last, inner_v)
        fl_iv.setExpression("Radius", "Params.ring_fillet_vert_in")
        doc.recompute()
        last = fl_iv

    # Pass 2: outer vertical corners (smaller radius)
    outer_v = _edges_at_outer_vertical_corners(last.Shape)
    if outer_v:
        fl_ov = ring.newObject("PartDesign::Fillet", "Fillet_RingOuterVert")
        fl_ov.Base = (last, outer_v)
        fl_ov.setExpression("Radius", "Params.ring_fillet_vert_out")
        doc.recompute()
        last = fl_ov

    # Pass 3: every horizontal rim edge (small unified radius)
    horiz = _horizontal_edges(last.Shape)
    if horiz:
        fl_h = ring.newObject("PartDesign::Fillet", "Fillet_RingHorizRims")
        fl_h.Base = (last, horiz)
        fl_h.setExpression("Radius", "Params.ring_fillet_h")
        doc.recompute()
        last = fl_h

    # ============================================================
    #  SILICON DIE  (the FPGA chiplet, centered in ring opening)
    #  Z = [substrate_z .. substrate_z + die_z]
    # ============================================================
    die = doc.addObject("PartDesign::Body", "SiliconDie")
    die.setExpression("Placement.Base.z", "Params.substrate_z")

    sk_die = die.newObject("Sketcher::SketchObject", "Sk_Die")
    sk_die.AttachmentSupport = [(die.Origin.OriginFeatures[3], "")]
    sk_die.MapMode = "FlatFace"
    _add_rect_centered_sketch(sk_die, die_x, die_y, "Params.die_x", "Params.die_y")
    doc.recompute()

    pad_die = die.newObject("PartDesign::Pad", "Pad_Die")
    pad_die.Profile = sk_die
    pad_die.setExpression("Length", "Params.die_z")
    doc.recompute()

    # Tiny chamfer on die top edges for realism
    die_top_edges = []
    dtz = float(V("die_z"))
    for i, e in enumerate(pad_die.Shape.Edges, start=1):
        v0, v1 = e.Vertexes[0], e.Vertexes[-1]
        if abs(v0.Z - dtz) < 1e-6 and abs(v1.Z - dtz) < 1e-6:
            die_top_edges.append(f"Edge{i}")
    if die_top_edges:
        ch = die.newObject("PartDesign::Chamfer", "Chamfer_DieTop")
        ch.Base = (pad_die, die_top_edges)
        ch.setExpression("Size", "Params.die_top_chamfer")
        doc.recompute()

    # ============================================================
    #  AMD LOGO  (engraved on top of the silicon die)
    #  - Read DXF (vector outlines of "AMD" wordmark) via dxf_logo helper
    #  - Build a flat compound of faces, scale to logo_width, translate
    #    to die-top center
    #  - Extrude downward by logo_depth and Part::Cut from the die body
    # ============================================================
    logo_cut = None
    try:
        from dxf_logo import make_logo_faces
        import os
        import project_paths
        # Versal Premium wordmark DXF -- resolved via the per-part layout
        # (projects/vsvj1760/inputs/) with legacy docs/ fallback. See
        # AGENTS.md section 19.
        dxf_path = project_paths.input_path("vsvj1760", "Versal.dxf")
        if not os.path.exists(dxf_path):
            raise FileNotFoundError(dxf_path)

        logo_flat = make_logo_faces(dxf_path)
        bb = logo_flat.BoundBox
        native_w = bb.XMax - bb.XMin
        native_h = bb.YMax - bb.YMin
        target_w = float(V("logo_width"))
        scale = target_w / native_w
        target_h = native_h * scale

        # Place logo so it is centered on die top:
        #   die top is at Z = substrate_z + die_z (world)
        #   logo lives in a separate top-level body that we'll position
        die_top_z = sub_z + V("die_z")
        center_x = - (bb.XMin + native_w / 2)  # shift so center at 0
        center_y = - (bb.YMin + native_h / 2)

        # Transform: translate to origin, scale, then translate to die top
        m = FreeCAD.Matrix()
        # 1) translate native bbox center to origin
        # 2) scale uniformly
        # 3) translate to (0, logo_y_offset, die_top_z)
        m.move(FreeCAD.Vector(center_x, center_y, 0))
        m.scale(scale, scale, 1.0)
        m.move(FreeCAD.Vector(0.0, V("logo_y_offset"), die_top_z))
        logo_flat_xformed = logo_flat.transformGeometry(m)

        # Extrude downward by logo_depth so the engraving is recessed
        eng_depth = float(V("logo_depth"))
        logo_solid = logo_flat_xformed.extrude(FreeCAD.Vector(0, 0, -eng_depth))

        # Persist the logo solid as a feature so we can use it for boolean ops
        logo_tool = doc.addObject("Part::Feature", "AMD_Logo_Tool")
        logo_tool.Shape = logo_solid
        doc.recompute()

        # Boolean subtraction: die - logo_tool  -> engraved die
        logo_cut = doc.addObject("Part::Cut", "SiliconDie_Logo")
        logo_cut.Base = die
        logo_cut.Tool = logo_tool
        doc.recompute()

        # Hide the intermediate tool (and die body, since SiliconDie_Logo
        # supersedes it as the visible silicon)
        if getattr(FreeCAD, "GuiUp", False):
            logo_tool.ViewObject.Visibility = False

        FreeCAD.Console.PrintMessage(
            f"VSVJ1760: engraved AMD logo "
            f"({target_w:.2f} x {target_h:.2f} mm, depth {eng_depth:.3f}).\n"
        )
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"VSVJ1760: AMD logo skipped ({e})\n"
        )

    # ============================================================
    #  DECOUPLING CAPS  (rows of SMT caps around the die, inside ring)
    #  Sit on top of substrate (Z = substrate_z .. substrate_z + cap_z).
    #
    #  Two backends, selectable via ``caps_mode``:
    #   - "partdesign" (default): one PartDesign::Body per side per
    #     radial row, with a Sketch+Pad prototype + LinearPattern.
    #     Fully editable in the GUI (pitch/count/cap size all live
    #     through to the array).
    #   - "compound": legacy Part::Compound of N baked boxes. Used by
    #     callers that need a single selectable feature.
    # ============================================================
    half_die_x = die_x / 2
    half_die_y = die_y / 2
    n_caps_x = int(die_x // cap_pitch)
    n_caps_y = int(die_y // cap_pitch)
    # how many concentric rows fit between die edge + cap_gap and ring inner edge
    slot = (rix / 2) - (die_x / 2) - cap_gap
    n_rows_actual = max(0, min(cap_rows,
                               int(slot // cap_row_pitch) if cap_row_pitch > 0 else 0))

    caps_feature = None
    cap_body_names: list[str] = []

    if n_rows_actual > 0 and caps_mode == "partdesign":
        # One Body per side, with one Pad + LinearPattern per radial row.
        # Concretely we build N_ROWS * 4 (= sides) PartDesign rows, but
        # group them into 4 bodies so the user sees "DecouplingCaps_top",
        # "..._bottom", "..._left", "..._right" instead of 8 entries.
        rows_payload: list[dict] = []
        for r in range(n_rows_actual):
            off = cap_gap + r * cap_row_pitch + cap_y / 2
            rows_payload += [
                dict(side=f"top_r{r}",    along="x", n=n_caps_x,
                     pitch=cap_pitch, center_off=half_die_y + off),
                dict(side=f"bottom_r{r}", along="x", n=n_caps_x,
                     pitch=cap_pitch, center_off=-(half_die_y + off)),
                dict(side=f"right_r{r}",  along="y", n=n_caps_y,
                     pitch=cap_pitch, center_off=half_die_x + off),
                dict(side=f"left_r{r}",   along="y", n=n_caps_y,
                     pitch=cap_pitch, center_off=-(half_die_x + off)),
            ]
        cap_bodies = build_pd_cap_rows(
            doc,
            name_prefix="DecouplingCaps",
            sub_z=sub_z,
            cap_x=cap_x, cap_y=cap_y, cap_z=cap_z,
            rows=rows_payload,
        )
        cap_body_names = [b.Name for b in cap_bodies]
        # Pick the first as the "representative" for the legacy code path
        caps_feature = cap_bodies[0] if cap_bodies else None
        FreeCAD.Console.PrintMessage(
            f"VSVJ1760: built {len(cap_bodies)} PartDesign cap rows "
            f"({n_rows_actual} radial row(s) x 4 sides).\n"
        )

    elif n_rows_actual > 0:
        # Legacy compound backend (kept for completeness / regression).
        cap_blocks: list = []
        def _add_cap_block(cx, cy, length_axis):
            lx, ly = (cap_x, cap_y) if length_axis == 'x' else (cap_y, cap_x)
            b = Part.makeBox(lx, ly, cap_z,
                             FreeCAD.Vector(cx - lx / 2, cy - ly / 2, sub_z))
            cap_blocks.append(b)

        def _line_centers(n, pitch_v):
            return [(-((n - 1) / 2) + i) * pitch_v for i in range(n)]

        for r in range(n_rows_actual):
            off = cap_gap + r * cap_row_pitch + cap_y / 2
            for cx in _line_centers(n_caps_x, cap_pitch):
                _add_cap_block(cx, half_die_y + off, 'x')
                _add_cap_block(cx, -(half_die_y + off), 'x')
            for cy in _line_centers(n_caps_y, cap_pitch):
                _add_cap_block(half_die_x + off, cy, 'y')
                _add_cap_block(-(half_die_x + off), cy, 'y')

        caps_feature = doc.addObject("Part::Feature", "DecouplingCaps")
        caps_feature.Shape = Part.makeCompound(cap_blocks)
        cap_body_names = [caps_feature.Name]
        doc.recompute()
        FreeCAD.Console.PrintMessage(
            f"VSVJ1760: built {len(cap_blocks)} decoupling caps (compound "
            f"backend, {n_rows_actual} row(s) per side).\n"
        )

    balls_body = None
    if include_balls:
        # Truncated spheres (real BGA balls have a flat contact patch at the top
        # where they reflow-bond to the substrate pad).
        #
        # Two backends, selected by ``ball_mode``:
        #   - "compound": Part::Compound of N baked solids. Fast to render,
        #     bigger file (~MBs for 1760 balls).
        #   - "link":     single prototype + App::Link with ElementCount &
        #     PlacementList. Tiny on disk; GUI-parametric (the user can
        #     bump ElementCount or edit a placement). Recommended default
        #     since FreeCAD 1.1 ships robust App::Link support.
        #
        # Both routes silently fall back to producing one selectable
        # top-level object named "BgaBalls" so the rest of the file
        # (visibility, colors, materials) doesn't need to care.
        balls_body, _proto = build_ball_field(
            doc,
            mode=ball_mode,
            nx=nx, ny=ny, pitch=pitch,
            radius=ball_r, truncation=trunc,
            excluded=excluded,
            feature_name="BgaBalls",
        )

        FreeCAD.Console.PrintMessage(
            f"VSVJ1760: built BGA field via mode={ball_mode!r} "
            f"(grid {nx}x{ny}, populated "
            f"{nx*ny - len(excluded)}, target {int(V('ball_count'))}).\n"
        )

    # GUI-only cosmetics
    if getattr(FreeCAD, "GuiUp", False):
        substrate.ViewObject.ShapeColor = (0.20, 0.45, 0.20)  # green laminate
        ring.ViewObject.ShapeColor      = (0.72, 0.72, 0.74)  # nickel/aluminum metal
        die.ViewObject.ShapeColor       = (0.18, 0.18, 0.22)  # dark silicon
        if logo_cut is not None:
            logo_cut.ViewObject.ShapeColor = (0.18, 0.18, 0.22)  # same silicon color
            # Hide the underlying un-engraved die since SiliconDie_Logo is the
            # canonical visible silicon body now.
            die.ViewObject.Visibility = False
        if caps_feature is not None:
            caps_feature.ViewObject.ShapeColor = (0.45, 0.32, 0.20)  # MLCC brown
        if balls_body is not None:
            balls_body.ViewObject.ShapeColor = (0.80, 0.78, 0.55)  # solder
            balls_body.ViewObject.Visibility = True
        for b in (substrate, ring, die):
            for obj in b.Group:
                if hasattr(obj, "TypeId") and "Plane" in obj.TypeId:
                    obj.ViewObject.Visibility = False
        try:
            import FreeCADGui
            FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
            FreeCADGui.ActiveDocument.ActiveView.fitAll()
        except Exception:
            pass

    if output_path:
        import os
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".",
                    exist_ok=True)
        doc.saveAs(output_path)
        FreeCAD.Console.PrintMessage(f"Saved: {output_path}\n")

        # Post-process: inject GuiDocument.xml so the headless save isn't
        # missing per-object visibility/color. Without this, FreeCAD opens
        # the file and hides all PartDesign features by default (and the
        # bodies render as empty boxes because their Tip is hidden too).
        # apply_default_visibility() walks the document, marks every
        # Body's Tip + every top-level Part::Feature visible, hides every
        # sketch / datum plane / intermediate feature, and applies our
        # color palette.
        try:
            from fcstd_visibility import apply_default_visibility
            # Optional per-face palette: paint the recessed logo bottom
            # faces matte ("etched silicon") while keeping the rest of
            # the die polished. Only faces whose center is at
            # Z == die_top - logo_depth (in world coords, with a small
            # tolerance) belong to the recess floor.
            face_palette = None
            if logo_cut is not None and hasattr(logo_cut, "Shape"):
                polished = MATERIALS["silicon_die"].diffuse
                etched   = MATERIALS["silicon_etched"].diffuse
                target_z = sub_z + V("die_z") - V("logo_depth")
                tol = max(V("logo_depth") * 0.5, 1e-3)
                colors_per_face = []
                for face in logo_cut.Shape.Faces:
                    # COG Z within tolerance of recess floor AND face
                    # normal pointing +Z means "recess bottom".
                    try:
                        n = face.normalAt(0, 0)
                        is_up = n.z > 0.5
                    except Exception:
                        is_up = False
                    cog_z = face.CenterOfMass.z
                    if is_up and abs(cog_z - target_z) < tol:
                        colors_per_face.append(etched)
                    else:
                        colors_per_face.append(polished)
                face_palette = {"SiliconDie_Logo": colors_per_face}

            # Materials map: assign mlcc_ceramic to EVERY cap body
            # (one body per side per radial row when caps_mode=partdesign).
            cap_mat = MATERIALS["mlcc_ceramic"]
            materials_map = {
                "Substrate":       MATERIALS["solder_mask_green"],
                "StiffenerRing":   MATERIALS["nickel_steel"],
                "SiliconDie":      MATERIALS["silicon_die"],
                "SiliconDie_Logo": MATERIALS["silicon_die"],
                "BgaBalls":        MATERIALS["sac305_solder"],
            }
            for cap_name in cap_body_names:
                materials_map[cap_name] = cap_mat

            apply_default_visibility(
                doc, output_path,
                # SiliconDie is the raw die; SiliconDie_Logo is the same
                # die with the engraved logo. Show the engraved one.
                superseded={"SiliconDie": "SiliconDie_Logo"} if logo_cut is not None else None,
                # Materials = full PBR (ambient/diffuse/specular/emissive/
                # shininess/transparency). FreeCAD 1.1 honors these via
                # ShapeMaterial; older versions fall back to the diffuse
                # color that apply_default_visibility derives automatically.
                materials=materials_map,
                face_colors=face_palette,
            )
            FreeCAD.Console.PrintMessage(
                "Injected GuiDocument.xml (visibility + colors + materials).\n")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"Could not inject visibility settings: {e}\n")

        # Auto-render a preview PNG next to the .FCStd. Best-effort: this
        # subprocess-launches freecadcmd, so if anything goes wrong with
        # the GL context we just skip the preview and keep the build green.
        if write_preview:
            try:
                from render_preview import render_preview
                png_path = os.path.splitext(output_path)[0] + ".png"
                if render_preview(output_path, png_path,
                                  width=1600, height=1000, view="isometric"):
                    FreeCAD.Console.PrintMessage(
                        f"Rendered preview: {png_path}\n")
                else:
                    FreeCAD.Console.PrintWarning(
                        "Preview rendering skipped (see stderr).\n")
            except Exception as e:
                FreeCAD.Console.PrintWarning(
                    f"Preview rendering failed: {e}\n")

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
        return None
    return doc


# If executed directly (PyCharm ▶ on this file, or `python build_vsvj1760.py`),
# build the model AND save it so the user actually sees an output file.
# When imported by run_vsvj1760.py this block is skipped.
if __name__ == "__main__":
    import project_paths
    _default_out = project_paths.output_path("vsvj1760", "VSVJ1760.FCStd")
    build(output_path=_default_out, include_balls=True, close_doc=True)
    print(f"[build_vsvj1760] Wrote: {_default_out}")

