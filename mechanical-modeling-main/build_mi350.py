"""
AMD MI350 (Instinct CDNA4) Packaged Die — FreeCAD Parametric Model
==================================================================
Headless-friendly. Same architecture as ``build_vsvj1760.py``:

  * Spreadsheet ``Params`` with aliases (every dimension)
  * Multiple PartDesign Bodies for "real" parts (substrate, ring, dies)
  * Part::Compound for big arrays (BGA balls, decoupling caps)
  * Sheet-metal stiffener uses 3-pass fillet (inner verticals, then outer,
    then horizontal rims) for a smooth formed-metal look
  * AMD Instinct logo marked on the central IOD top face (engraved via
    Part::Cut, or embossed/raised via Part::Fuse)

MI350 architecture modeled here:

    +----------------------------------------------------+
    |  stiffener ring (metal, all-fillets)               |
    |  +--------------------------------------------+    |
    |  |  XCD  XCD  XCD  XCD                        |    |  XCDs above IOD
    |  |    [-----------IOD-----------]             |    |  IOD (rectangle)
    |  |  XCD  XCD  XCD  XCD                        |    |  XCDs below IOD
    |  |  (caps in a single inner row around dies)  |    |
    |  +--------------------------------------------+    |
    +----------------------------------------------------+

The IOD is the large rectangular active interposer / I/O die in the
middle. Eight XCD (Accelerated Compute Die) chiplets flank its long
edges, 4 above and 4 below.

Note on HBM: this model does NOT include the 8 HBM3E stacks. Real MI350
also has 8 HBM stacks on the short sides of the IOD. Set
``include_hbm=True`` (TODO) to add them in a future revision.

Run:
    python build_mi350.py
    -> writes output/MI350.FCStd

CLI flags via ``run_mi350.py``:
    --output PATH        custom .FCStd path
    --no-balls           skip BGA generation (much faster for iteration)
    --no-logo            skip AMD Instinct logo marking
    --logo-mode MODE     'engrave' (recessed, default) or 'emboss' (raised)
"""

from __future__ import annotations

import os
import FreeCAD
import Part
import Sketcher

from freecad_sketch_helpers import (
    add_rect_centered_sketch as _add_rect_centered_sketch,
    add_circle_with_expr as _add_circle_with_expr,
)
from ball_array import build_ball_field
from materials import MATERIALS
from pd_caps import build_pd_cap_rows


# ================================================================
#  MAIN BUILDER
# ================================================================
def build(
    *,
    document_name: str = "MI350",
    output_path: str | None = None,
    include_balls: bool = True,
    include_logo: bool = True,
    logo_mode: str = "engrave",        # "engrave" (recessed) or "emboss" (raised)
    ball_mode: str = "link",           # "link" (App::Link array) or "compound"
    caps_mode: str = "partdesign",     # "partdesign" or "compound"
    write_preview: bool = True,
    close_doc: bool = False,
):
    """Build the MI350 model in a fresh FreeCAD document.

    Args:
        document_name: name of the document to create.
        output_path:   if provided, the document is saved to this .FCStd file.
        include_balls: include the BGA ball field body (large, slow-ish).
        include_logo:  mark the AMD Instinct logo on top of the IOD.
        logo_mode:     ``"engrave"`` cuts a recess into the die top (default);
                       ``"emboss"`` fuses a raised marking standing proud of it.
                       Emboss is the most robust choice for STEP round-trips
                       because it is a purely additive solid (no thin recess
                       floor that a downstream tessellator can collapse).
        close_doc:     close the document after saving (useful in headless mode).

    Returns:
        The FreeCAD document object (or None if closed).
    """
    doc = FreeCAD.newDocument(document_name)

    # --- Spreadsheet ----------------------------------------------------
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
    P("package_code", "MI350",  "AMD Instinct MI350X packaged die")
    P("device",       "CDNA4",  "Compute architecture")

    # Overall package envelope (approximated from OAM module dimensions)
    P("body_x", "71.5", "Package size X (mm)")
    P("body_y", "71.5", "Package size Y (mm)")
    P("body_z", "1.80", "Total package thickness (mm) -- approximation")

    # Stack-up
    P("substrate_z",   "0.40", "Substrate (laminate) thickness (mm)")
    P("ring_z",        "=body_z - substrate_z", "Stiffener ring height (mm)")
    P("ring_outer_inset", "1.00",
      "Ring outer edge inset from substrate edge (mm)")
    P("ring_width",    "6.00",
      "Ring frame width (picture-frame thickness) (mm)")

    # IOD (the big rectangular silicon die in the middle)
    P("iod_x",         "46.0", "IOD die X size (long side, mm)")
    P("iod_y",         "22.0", "IOD die Y size (short side, mm)")
    P("iod_z",         "0.78", "IOD die thickness (mm)")

    # XCD chiplets (4 above + 4 below the IOD, along its long edges)
    P("xcd_x",         "10.0", "XCD chiplet X size (mm)")
    P("xcd_y",         "10.0", "XCD chiplet Y size (mm)")
    P("xcd_z",         "0.85", "XCD chiplet thickness (mm) -- slightly taller than IOD")
    P("xcd_count_side", "4",   "Number of XCDs per side (top + bottom rows)")
    P("xcd_y_gap",     "1.20",
      "Gap between IOD edge and XCD edge along Y (mm)")
    P("xcd_x_pitch",   "11.20",
      "XCD-to-XCD pitch along X within a row (mm)")

    # Decoupling capacitors (single inner row, very small 0201-class)
    P("cap_x",         "0.60", "Cap length (mm)")
    P("cap_y",         "0.30", "Cap width (mm)")
    P("cap_z",         "0.30", "Cap height (mm)")
    P("cap_gap_die",   "1.00",
      "Gap between die-cluster envelope and cap row (mm)")
    P("cap_pitch",     "0.80", "Cap-to-cap center pitch along a row (mm)")

    # BGA ball field
    # 77 x 77 grid at 0.92 mm pitch fits 70.92 mm span on a 71.5 mm package
    # with about 0.3 mm clearance on each side. 4 corner balls depopulated.
    P("ball_pitch",      "0.92", "Ball pitch (mm)")
    P("ball_diameter",   "0.45", "Ball diameter (mm)")
    P("ball_truncation", "0.05",
      "Flat contact patch height removed from top of sphere (mm)")
    P("grid_nx",         "77",   "Ball grid columns")
    P("grid_ny",         "77",   "Ball grid rows")
    P("ball_count",      "5925",
      "Populated ball count (4 corners depopulated)")

    # Pin 1 marker (dimple on stiffener ring corner)
    P("pin1_d",     "0.80", "Pin-1 marker diameter (mm)")
    P("pin1_depth", "0.10", "Pin-1 marker pocket depth (mm)")
    P("pin1_inset", "3.00", "Pin-1 marker inset from ring outer corner (mm)")

    # Stiffener fillets (all radii, no chamfers - sheet metal stamping)
    # Inner vertical corners get the biggest radius (around the die opening).
    P("ring_fillet_vert_in",  "5.00",
      "Ring inner vertical-corner fillet (around the die opening) (mm)")
    P("ring_fillet_vert_out", "1.50",
      "Ring outer vertical-corner fillet (mm)")
    P("ring_fillet_h",        "0.50",
      "Ring horizontal-edge fillet (all top & bottom rims) (mm)")

    # Die top chamfer
    P("die_top_chamfer", "0.10", "Die top-edge chamfer (mm)")

    # AMD Instinct logo
    P("logo_width",    "32.0",
      "AMD Instinct logo target width marked on IOD top (mm)")
    P("logo_depth",    "0.15",
      "Logo engraving depth -- recess cut into the die top (mm)")
    P("logo_height",   "0.10",
      "Logo emboss height -- raised marking above the die top (mm)")
    P("logo_y_offset", "0.0",
      "Logo Y offset from IOD center (mm) -- 0 = centered")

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

    bx = V("body_x"); by = V("body_y")
    sub_z = V("substrate_z"); ring_z = V("ring_z")
    ring_inset = V("ring_outer_inset"); ring_w = V("ring_width")
    iod_x = V("iod_x"); iod_y = V("iod_y"); iod_z = V("iod_z")
    xcd_x = V("xcd_x"); xcd_y = V("xcd_y"); xcd_z_val = V("xcd_z")
    xcd_n  = int(V("xcd_count_side"))
    xcd_yg = V("xcd_y_gap"); xcd_xp = V("xcd_x_pitch")
    cap_x = V("cap_x"); cap_y = V("cap_y"); cap_z_val = V("cap_z")
    cap_gap = V("cap_gap_die"); cap_pitch = V("cap_pitch")
    pitch = V("ball_pitch"); ball_r = V("ball_radius")
    trunc = V("ball_truncation")
    nx = int(V("grid_nx")); ny = int(V("grid_ny"))
    fx0 = V("field_x0");    fy0 = V("field_y0")
    excluded = {(0, 0), (0, ny - 1), (nx - 1, 0), (nx - 1, ny - 1)}

    # ============================================================
    #  SUBSTRATE BODY
    # ============================================================
    substrate = doc.addObject("PartDesign::Body", "Substrate")
    sk_sub = substrate.newObject("Sketcher::SketchObject", "Sk_Substrate")
    sk_sub.AttachmentSupport = [(substrate.Origin.OriginFeatures[3], "")]
    sk_sub.MapMode = "FlatFace"
    _add_rect_centered_sketch(sk_sub, bx, by,
                              "Params.body_x", "Params.body_y")
    doc.recompute()

    pad_sub = substrate.newObject("PartDesign::Pad", "Pad_Substrate")
    pad_sub.Profile = sk_sub
    pad_sub.setExpression("Length", "Params.substrate_z")
    doc.recompute()

    # ============================================================
    #  STIFFENER RING (sheet-metal stamping, all fillets)
    # ============================================================
    ring = doc.addObject("PartDesign::Body", "StiffenerRing")
    ring.setExpression("Placement.Base.z", "Params.substrate_z")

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
    pock_ring.Reversed = True   # cut upward through the pad
    doc.recompute()

    # Pin-1 dimple on ring top corner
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
    doc.recompute()

    # 3-pass fillet for smooth formed-metal look
    EPS = 1e-3
    half_ox = rox / 2.0; half_oy = roy / 2.0
    half_ix = rix / 2.0; half_iy = riy / 2.0

    def _edges_at_inner_vertical_corners(shape):
        names = []
        for i, e in enumerate(shape.Edges, start=1):
            v0, v1 = e.Vertexes[0], e.Vertexes[-1]
            if abs(v0.Z - v1.Z) < EPS:
                continue
            if abs(v0.X - v1.X) > EPS or abs(v0.Y - v1.Y) > EPS:
                continue
            x, y = v0.X, v0.Y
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
        names = []
        for i, e in enumerate(shape.Edges, start=1):
            v0, v1 = e.Vertexes[0], e.Vertexes[-1]
            if abs(v0.Z - v1.Z) < EPS:
                names.append(f"Edge{i}")
        return names

    last = pock_ring

    inner_v = _edges_at_inner_vertical_corners(last.Shape)
    if inner_v:
        fl_iv = ring.newObject("PartDesign::Fillet", "Fillet_RingInnerVert")
        fl_iv.Base = (last, inner_v)
        fl_iv.setExpression("Radius", "Params.ring_fillet_vert_in")
        doc.recompute()
        last = fl_iv

    outer_v = _edges_at_outer_vertical_corners(last.Shape)
    if outer_v:
        fl_ov = ring.newObject("PartDesign::Fillet", "Fillet_RingOuterVert")
        fl_ov.Base = (last, outer_v)
        fl_ov.setExpression("Radius", "Params.ring_fillet_vert_out")
        doc.recompute()
        last = fl_ov

    horiz = _horizontal_edges(last.Shape)
    if horiz:
        fl_h = ring.newObject("PartDesign::Fillet", "Fillet_RingHorizRims")
        fl_h.Base = (last, horiz)
        fl_h.setExpression("Radius", "Params.ring_fillet_h")
        doc.recompute()

    # ============================================================
    #  IOD  (the big rectangular silicon I/O die in the middle)
    # ============================================================
    iod = doc.addObject("PartDesign::Body", "IOD")
    iod.setExpression("Placement.Base.z", "Params.substrate_z")

    sk_iod = iod.newObject("Sketcher::SketchObject", "Sk_IOD")
    sk_iod.AttachmentSupport = [(iod.Origin.OriginFeatures[3], "")]
    sk_iod.MapMode = "FlatFace"
    _add_rect_centered_sketch(sk_iod, iod_x, iod_y,
                              "Params.iod_x", "Params.iod_y")
    doc.recompute()

    pad_iod = iod.newObject("PartDesign::Pad", "Pad_IOD")
    pad_iod.Profile = sk_iod
    pad_iod.setExpression("Length", "Params.iod_z")
    doc.recompute()

    # Chamfer top edges of IOD
    iod_top_edges = []
    iod_top_z = float(V("iod_z"))
    for i, e in enumerate(pad_iod.Shape.Edges, start=1):
        v0, v1 = e.Vertexes[0], e.Vertexes[-1]
        if abs(v0.Z - iod_top_z) < 1e-6 and abs(v1.Z - iod_top_z) < 1e-6:
            iod_top_edges.append(f"Edge{i}")
    if iod_top_edges:
        ch = iod.newObject("PartDesign::Chamfer", "Chamfer_IODTop")
        ch.Base = (pad_iod, iod_top_edges)
        ch.setExpression("Size", "Params.die_top_chamfer")
        doc.recompute()

    # ============================================================
    #  AMD INSTINCT LOGO  -- marked on top of the IOD
    #
    #  Two modes (selectable via ``logo_mode``):
    #    * "engrave": Part::Cut a recess into the die top. Realistic for a
    #      laser-marked die. The recess floor gets a matte etched material.
    #    * "emboss":  Part::Fuse a raised marking standing on the die top.
    #      Purely additive -> bullet-proof for STEP round-trips (no razor-thin
    #      recess floor for a downstream mesher to collapse).
    #
    #  Either way the glyph faces are repaired by ``dxf_logo.make_logo_faces``
    #  (it calls ShapeFix on any invalid B-spline glyph) so the extruded tool
    #  solid is valid -- an invalid tool was why the old, very shallow engrave
    #  looked broken once exported to STEP and re-imported.
    # ============================================================
    logo_cut = None
    logo_is_emboss = (logo_mode == "emboss")
    if include_logo:
        try:
            from dxf_logo import make_logo_faces
            import project_paths
            # AMD Instinct wordmark DXF -- per-part layout
            # (projects/mi350/inputs/) with legacy docs/ fallback (section 19).
            dxf_path = project_paths.input_path("mi350", "AMDInstinctplain.dxf")
            if not os.path.exists(dxf_path):
                raise FileNotFoundError(dxf_path)

            logo_flat = make_logo_faces(dxf_path)
            bb = logo_flat.BoundBox
            native_w = bb.XMax - bb.XMin
            native_h = bb.YMax - bb.YMin
            target_w = float(V("logo_width"))
            scale = target_w / native_w
            target_h = native_h * scale

            iod_top_z_world = sub_z + iod_z
            center_x = -(bb.XMin + native_w / 2)
            center_y = -(bb.YMin + native_h / 2)

            m = FreeCAD.Matrix()
            m.move(FreeCAD.Vector(center_x, center_y, 0))
            m.scale(scale, scale, 1.0)
            m.move(FreeCAD.Vector(0.0, V("logo_y_offset"), iod_top_z_world))
            logo_flat_xformed = logo_flat.transformGeometry(m)

            if logo_is_emboss:
                # Raise the marking above the die top face.
                rise = float(V("logo_height"))
                logo_solid = logo_flat_xformed.extrude(
                    FreeCAD.Vector(0, 0, rise))
            else:
                # Cut down into the die top face.
                eng_depth = float(V("logo_depth"))
                logo_solid = logo_flat_xformed.extrude(
                    FreeCAD.Vector(0, 0, -eng_depth))

            # Guard: a malformed tool solid silently corrupts the boolean and
            # produces the "looks wrong in SolidWorks" geometry. Repair + verify.
            if not logo_solid.isValid():
                logo_solid = logo_solid.removeSplitter()
            if not logo_solid.isValid():
                raise RuntimeError("logo tool solid is invalid after repair")

            logo_tool = doc.addObject("Part::Feature", "AMD_Logo_Tool")
            logo_tool.Shape = logo_solid
            doc.recompute()

            if logo_is_emboss:
                logo_cut = doc.addObject("Part::Fuse", "IOD_Logo")
                logo_cut.Base = iod
                logo_cut.Tool = logo_tool
            else:
                logo_cut = doc.addObject("Part::Cut", "IOD_Logo")
                logo_cut.Base = iod
                logo_cut.Tool = logo_tool
            doc.recompute()

            if getattr(FreeCAD, "GuiUp", False):
                logo_tool.ViewObject.Visibility = False

            FreeCAD.Console.PrintMessage(
                f"MI350: {logo_mode}d AMD Instinct logo "
                f"({target_w:.2f} x {target_h:.2f} mm, "
                f"{'height' if logo_is_emboss else 'depth'} "
                f"{(V('logo_height') if logo_is_emboss else V('logo_depth')):.3f}, "
                f"solids={len(logo_cut.Shape.Solids)}).\n"
            )
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"MI350: AMD Instinct logo skipped ({e})\n"
            )

    # ============================================================
    #  XCDs  (8 Accelerated Compute Dies, 4 above + 4 below the IOD)
    #  Built as a Part::Compound of 8 boxes -- a separate body per
    #  chiplet is overkill and would clutter the tree.
    # ============================================================
    xcd_blocks = []
    iod_half_y = iod_y / 2.0
    # Y centerline of top XCD row = iod_top_y + xcd_yg + xcd_y/2
    y_top = iod_half_y + xcd_yg + xcd_y / 2.0
    y_bot = -y_top
    # X centers symmetric around 0 with pitch xcd_xp
    x_centers = [(-((xcd_n - 1) / 2.0) + i) * xcd_xp for i in range(xcd_n)]
    for yc in (y_top, y_bot):
        for xc in x_centers:
            b = Part.makeBox(
                xcd_x, xcd_y, xcd_z_val,
                FreeCAD.Vector(xc - xcd_x / 2.0,
                               yc - xcd_y / 2.0,
                               sub_z),
            )
            xcd_blocks.append(b)

    xcds_feature = doc.addObject("Part::Feature", "XCDs")
    xcds_feature.Shape = Part.makeCompound(xcd_blocks)
    doc.recompute()
    FreeCAD.Console.PrintMessage(
        f"MI350: built {len(xcd_blocks)} XCD chiplets.\n"
    )

    # ============================================================
    #  DECOUPLING CAPS (single row hugging the die cluster envelope)
    #
    #  Two backends:
    #   - "partdesign" (default): one Body per side with Sketch+Pad+LP.
    #   - "compound": legacy Part::Compound (single feature).
    # ============================================================
    cluster_half_x = max(iod_x / 2.0, x_centers[-1] + xcd_x / 2.0)
    cluster_half_y = y_top + xcd_y / 2.0
    perim_x = 2 * cluster_half_x
    perim_y = 2 * cluster_half_y
    n_caps_x = int(perim_x // cap_pitch)
    n_caps_y = int(perim_y // cap_pitch)

    caps_feature = None
    cap_body_names: list[str] = []

    if caps_mode == "partdesign":
        rows_payload = [
            dict(side="top",    along="x", n=n_caps_x, pitch=cap_pitch,
                 center_off=cluster_half_y + cap_gap + cap_y / 2.0),
            dict(side="bottom", along="x", n=n_caps_x, pitch=cap_pitch,
                 center_off=-(cluster_half_y + cap_gap + cap_y / 2.0)),
            dict(side="right",  along="y", n=n_caps_y, pitch=cap_pitch,
                 center_off=cluster_half_x + cap_gap + cap_y / 2.0),
            dict(side="left",   along="y", n=n_caps_y, pitch=cap_pitch,
                 center_off=-(cluster_half_x + cap_gap + cap_y / 2.0)),
        ]
        cap_bodies = build_pd_cap_rows(
            doc,
            name_prefix="DecouplingCaps",
            sub_z=sub_z,
            cap_x=cap_x, cap_y=cap_y, cap_z=cap_z_val,
            rows=rows_payload,
        )
        cap_body_names = [b.Name for b in cap_bodies]
        caps_feature = cap_bodies[0] if cap_bodies else None
        FreeCAD.Console.PrintMessage(
            f"MI350: built {len(cap_bodies)} PartDesign cap rows "
            f"({n_caps_x*2 + n_caps_y*2} caps total).\n"
        )
    else:
        # Legacy Part::Compound backend
        cap_blocks: list = []
        cap_top_y = cluster_half_y + cap_gap + cap_y / 2.0
        cap_bot_y = -cap_top_y
        cap_right_x = cluster_half_x + cap_gap + cap_y / 2.0
        cap_left_x  = -cap_right_x
        x_seed = [(-((n_caps_x - 1) / 2.0) + i) * cap_pitch for i in range(n_caps_x)]
        y_seed = [(-((n_caps_y - 1) / 2.0) + i) * cap_pitch for i in range(n_caps_y)]
        for cy in (cap_top_y, cap_bot_y):
            for cx in x_seed:
                cap_blocks.append(Part.makeBox(
                    cap_x, cap_y, cap_z_val,
                    FreeCAD.Vector(cx - cap_x / 2.0, cy - cap_y / 2.0, sub_z),
                ))
        for cx in (cap_right_x, cap_left_x):
            for cy in y_seed:
                cap_blocks.append(Part.makeBox(
                    cap_y, cap_x, cap_z_val,
                    FreeCAD.Vector(cx - cap_y / 2.0, cy - cap_x / 2.0, sub_z),
                ))
        caps_feature = doc.addObject("Part::Feature", "DecouplingCaps")
        caps_feature.Shape = Part.makeCompound(cap_blocks)
        cap_body_names = [caps_feature.Name]
        doc.recompute()
        FreeCAD.Console.PrintMessage(
            f"MI350: built {len(cap_blocks)} decoupling caps (compound backend).\n"
        )

    # ============================================================
    #  BGA balls (truncated spheres, flush against substrate bottom)
    # ============================================================
    balls_body = None
    if include_balls:
        balls_body, _proto = build_ball_field(
            doc,
            mode=ball_mode,
            nx=nx, ny=ny, pitch=pitch,
            radius=ball_r, truncation=trunc,
            excluded=excluded,
            feature_name="BgaBalls",
        )
        FreeCAD.Console.PrintMessage(
            f"MI350: built BGA field via mode={ball_mode!r} "
            f"(grid {nx}x{ny}, populated "
            f"{nx*ny - len(excluded)}, target {int(V('ball_count'))}).\n"
        )

    # GUI-only cosmetics
    if getattr(FreeCAD, "GuiUp", False):
        substrate.ViewObject.ShapeColor   = (0.20, 0.45, 0.20)
        ring.ViewObject.ShapeColor        = (0.72, 0.72, 0.74)
        iod.ViewObject.ShapeColor         = (0.18, 0.18, 0.22)
        if logo_cut is not None:
            logo_cut.ViewObject.ShapeColor = (0.18, 0.18, 0.22)
            iod.ViewObject.Visibility = False
        if xcds_feature is not None:
            xcds_feature.ViewObject.ShapeColor = (0.18, 0.18, 0.22)
        if caps_feature is not None:
            caps_feature.ViewObject.ShapeColor = (0.45, 0.32, 0.20)
        if balls_body is not None:
            balls_body.ViewObject.ShapeColor = (0.80, 0.78, 0.55)
            balls_body.ViewObject.Visibility = True
        for b in (substrate, ring, iod):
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
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".",
                    exist_ok=True)
        doc.saveAs(output_path)
        FreeCAD.Console.PrintMessage(f"Saved: {output_path}\n")

        # Inject GuiDocument.xml so the file opens with visible parts
        # (see fcstd_visibility.py for the why).
        try:
            from fcstd_visibility import apply_default_visibility
            # Per-face palette for IOD_Logo: matte etched-silicon for the
            # marking face (recess floor when engraved, raised top when
            # embossed), polished silicon everywhere else.
            face_palette = None
            if logo_cut is not None and hasattr(logo_cut, "Shape"):
                polished = MATERIALS["silicon_die"].diffuse
                etched   = MATERIALS["silicon_etched"].diffuse
                if logo_is_emboss:
                    target_z = sub_z + iod_z + V("logo_height")
                    tol = max(V("logo_height") * 0.5, 1e-3)
                else:
                    target_z = sub_z + iod_z - V("logo_depth")
                    tol = max(V("logo_depth") * 0.5, 1e-3)
                colors_per_face = []
                for face in logo_cut.Shape.Faces:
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
                face_palette = {"IOD_Logo": colors_per_face}

            cap_mat = MATERIALS["mlcc_ceramic"]
            materials_map = {
                "Substrate":      MATERIALS["solder_mask_green"],
                "StiffenerRing":  MATERIALS["nickel_steel"],
                "IOD":            MATERIALS["silicon_die"],
                "IOD_Logo":       MATERIALS["silicon_die"],
                "XCDs":           MATERIALS["silicon_die"],
                "BgaBalls":       MATERIALS["sac305_solder"],
            }
            for cap_name in cap_body_names:
                materials_map[cap_name] = cap_mat

            apply_default_visibility(
                doc, output_path,
                superseded={"IOD": "IOD_Logo"} if logo_cut is not None else None,
                materials=materials_map,
                face_colors=face_palette,
            )
            FreeCAD.Console.PrintMessage(
                "Injected GuiDocument.xml (visibility + colors + materials).\n")
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"Could not inject visibility settings: {e}\n")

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


# If executed directly (PyCharm ▶ on this file, or `python build_mi350.py`)
# build the model AND save it.
if __name__ == "__main__":
    import project_paths
    _default_out = project_paths.output_path("mi350", "MI350.FCStd")
    build(output_path=_default_out, include_balls=True,
          include_logo=True, close_doc=True)
    print(f"[build_mi350] Wrote: {_default_out}")

