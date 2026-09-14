"""
ConnectX-8 (C8240) PCIe Card Housing — FreeCAD Parametric Model  v8
====================================================================
Fixes from v7:
  - Cage/PCB pockets: datum moved to INNER wall face (X=wall, Y=wall),
    cut OUTWARD with Through All → only traverses wall thickness
  - Top housing shell: sketch on XY (Z=0), pocket upward (+Z) so that
    the CEILING (top) remains solid and the bottom is open
  - Bracket bolt holes: fixed depth (boss_len + wall), not Through All

Key insight: Through All from a datum at the outer face (X=0.01) cuts
through the ENTIRE body.  Through All from the inner face OUTWARD only
cuts through the wall, then exits the solid.

Usage:  Macro → Macros → Execute
"""

import FreeCAD
import Part
import Sketcher

doc = FreeCAD.newDocument("ConnectX8_v8")

# ================================================================
#  SPREADSHEET
# ================================================================
ss = doc.addObject("Spreadsheet::Sheet", "Params")
ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
_r = [1]

def P(alias, val, desc=""):
    _r[0] += 1; r = _r[0]
    ss.set(f"A{r}", alias); ss.set(f"B{r}", str(val)); ss.set(f"C{r}", desc)
    ss.setAlias(f"B{r}", alias)

P("card_width",             "168.40")
P("card_total_height",       "68.50")
P("pcie_connector_height",   "11.00")
P("housing_height",  "=card_total_height - pcie_connector_height")
P("total_thickness",         "14.50",  "Single-slot PCIe")
P("bot_depth",                "4.80",  "Bottom housing Z = split line")
P("top_depth",       "=total_thickness - bot_depth")
P("wall",                     "1.20")
P("pcb_thickness",            "1.60")
P("lip_height",               "1.50")
P("lip_step",                 "0.60")
P("lip_clearance",            "0.10")
P("notch_base_w",            "20.00")
P("notch_top_w",             "15.00")
P("notch_depth_y",            "4.00")
P("notch_inset_x",            "8.40")
P("notch_delta",  "=(notch_base_w - notch_top_w) / 2")
P("notch_diag",   "=sqrt(notch_delta^2 + notch_depth_y^2)")
P("pcb_slot_start",          "30.00")
P("pcb_slot_width",         "105.00")
P("cage_margin_bot",          "5.00")
P("cage_margin_top",          "5.00")
P("screw_clear_d",            "2.80")
P("cbore_d",                  "5.00")
P("cbore_depth",              "1.80")
P("standoff_od",              "5.50")
P("standoff_h",               "4.00")
P("thread_d",                 "2.50")
P("s1x", "18.0");  P("s1y", "47.0")
P("s2x", "65.0");  P("s2y", "49.0")
P("s3x", "100.0"); P("s3y", "51.0")
P("s4x", "148.0"); P("s4y", "49.0")
P("s5x", "18.0");  P("s5y", "17.0")
P("s6x", "90.0");  P("s6y", "12.0")
P("s7x", "148.0"); P("s7y", "12.0")
P("bracket_bolt_d",           "2.00")
P("bracket_boss_od",          "4.00")
P("bracket_boss_len",         "6.00")
P("gap",                      "0.50")
P("corner_factor",
  "=wall * (notch_diag - notch_delta) / notch_depth_y")
P("lip_corner_factor",
  "=(wall + lip_step) * (notch_diag - notch_delta) / notch_depth_y")
P("groove_corner_factor",
  "=(wall - lip_step - lip_clearance) * (notch_diag - notch_delta) / notch_depth_y")

ss.recompute()

# ================================================================
#  READ NUMERIC VALUES
# ================================================================
def V(a):
    return float(ss.get(a))

cw   = V("card_width");      hh  = V("housing_height")
w    = V("wall");             bd  = V("bot_depth");   td  = V("top_depth")
pcbt = V("pcb_thickness");    lh  = V("lip_height");  ls  = V("lip_step")
lc   = V("lip_clearance");    nb  = V("notch_base_w"); nt = V("notch_top_w")
ndy  = V("notch_depth_y");    ni  = V("notch_inset_x"); nd = V("notch_delta")
cf   = V("corner_factor");    lcf = V("lip_corner_factor")
gcf  = V("groove_corner_factor"); gap = V("gap"); gls = ls + lc
nlb  = cw - ni - nb

NLB = "Params.card_width - Params.notch_inset_x - Params.notch_base_w"


# ================================================================
#  SKETCH HELPERS
# ================================================================
def add_polygon_sketch(sketch, pts, x_exprs, y_exprs):
    """Closed polygon. P0 coincident with origin. P1..Pn via DistanceX/Y."""
    n = len(pts)
    geos = []
    for i in range(n):
        j = (i + 1) % n
        geos.append(sketch.addGeometry(
            Part.LineSegment(pts[i], pts[j]), False))
    for i in range(n):
        j = (i + 1) % n
        sketch.addConstraint(
            Sketcher.Constraint('Coincident', geos[i], 2, geos[j], 1))
    sketch.addConstraint(
        Sketcher.Constraint('Coincident', geos[0], 1, -1, 1))
    for i in range(1, n):
        val_x = pts[i].x if abs(pts[i].x) > 0.001 else 0.001
        val_y = pts[i].y if abs(pts[i].y) > 0.001 else 0.001
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceX', -1, 1, geos[i], 1, val_x))
        sketch.setExpression(f'Constraints[{ci}]', x_exprs[i])
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceY', -1, 1, geos[i], 1, val_y))
        sketch.setExpression(f'Constraints[{ci}]', y_exprs[i])
    return geos


def add_ring_sketch(sketch, pts, x_exprs, y_exprs):
    """Closed polygon ring. ALL vertices via DistanceX/Y from origin."""
    n = len(pts)
    geos = []
    for i in range(n):
        j = (i + 1) % n
        geos.append(sketch.addGeometry(
            Part.LineSegment(pts[i], pts[j]), False))
    for i in range(n):
        j = (i + 1) % n
        sketch.addConstraint(
            Sketcher.Constraint('Coincident', geos[i], 2, geos[j], 1))
    for i in range(n):
        val_x = pts[i].x if abs(pts[i].x) > 0.001 else 0.001
        val_y = pts[i].y if abs(pts[i].y) > 0.001 else 0.001
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceX', -1, 1, geos[i], 1, val_x))
        sketch.setExpression(f'Constraints[{ci}]', x_exprs[i])
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceY', -1, 1, geos[i], 1, val_y))
        sketch.setExpression(f'Constraints[{ci}]', y_exprs[i])
    return geos


def add_rect_sketch(sketch, x0, y0, w_val, h_val,
                     x0_expr, y0_expr, w_expr, h_expr):
    """Rectangle with ALL 4 corners via DistanceX/Y (no H/V constraints)."""
    p0 = FreeCAD.Vector(x0, y0, 0)
    p1 = FreeCAD.Vector(x0 + w_val, y0, 0)
    p2 = FreeCAD.Vector(x0 + w_val, y0 + h_val, 0)
    p3 = FreeCAD.Vector(x0, y0 + h_val, 0)
    pts = [p0, p1, p2, p3]
    x_exprs = [x0_expr, f"({x0_expr}) + ({w_expr})",
               f"({x0_expr}) + ({w_expr})", x0_expr]
    y_exprs = [y0_expr, y0_expr,
               f"({y0_expr}) + ({h_expr})", f"({y0_expr}) + ({h_expr})"]
    geos = []
    for i in range(4):
        j = (i + 1) % 4
        geos.append(sketch.addGeometry(
            Part.LineSegment(pts[i], pts[j]), False))
    for i in range(4):
        j = (i + 1) % 4
        sketch.addConstraint(
            Sketcher.Constraint('Coincident', geos[i], 2, geos[j], 1))
    for i in range(4):
        val_x = pts[i].x if abs(pts[i].x) > 0.001 else 0.001
        val_y = pts[i].y if abs(pts[i].y) > 0.001 else 0.001
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceX', -1, 1, geos[i], 1, val_x))
        sketch.setExpression(f'Constraints[{ci}]', x_exprs[i])
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceY', -1, 1, geos[i], 1, val_y))
        sketch.setExpression(f'Constraints[{ci}]', y_exprs[i])
    return geos


def add_circles_sketch(sketch, positions, r_val, r_expr,
                        custom_exprs=None):
    """Circles with expression-linked center and radius."""
    geos = []
    for idx, (cx, cy) in enumerate(positions):
        g = sketch.addGeometry(Part.Circle(
            FreeCAD.Vector(cx, cy, 0), FreeCAD.Vector(0, 0, 1), r_val), False)
        geos.append(g)
        if custom_exprs:
            xex, yex = custom_exprs[idx]
        else:
            i = idx + 1
            xex = f"Params.s{i}x"
            yex = f"Params.s{i}y"
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceX', -1, 1, g, 3, cx))
        sketch.setExpression(f'Constraints[{ci}]', xex)
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceY', -1, 1, g, 3, cy))
        sketch.setExpression(f'Constraints[{ci}]', yex)
        ci = sketch.addConstraint(
            Sketcher.Constraint('Radius', g, r_val))
        sketch.setExpression(f'Constraints[{ci}]', r_expr)
    return geos


# ================================================================
#  PROFILE POINT ARRAYS  (all in XY plane, used for both housings)
# ================================================================
outer_pts = [
    FreeCAD.Vector(0, 0, 0),           FreeCAD.Vector(nlb, 0, 0),
    FreeCAD.Vector(nlb + nd, ndy, 0),  FreeCAD.Vector(nlb + nb - nd, ndy, 0),
    FreeCAD.Vector(nlb + nb, 0, 0),    FreeCAD.Vector(cw, 0, 0),
    FreeCAD.Vector(cw, hh, 0),         FreeCAD.Vector(0, hh, 0),
]
outer_x = [None, NLB,
    f"({NLB}) + Params.notch_delta",
    "Params.card_width - Params.notch_inset_x - Params.notch_delta",
    "Params.card_width - Params.notch_inset_x",
    "Params.card_width", "Params.card_width", "0.001"]
outer_y = [None, "0.001", "Params.notch_depth_y", "Params.notch_depth_y",
    "0.001", "0.001", "Params.housing_height", "Params.housing_height"]

inner_pts = [
    FreeCAD.Vector(w, w, 0),              FreeCAD.Vector(nlb - cf, w, 0),
    FreeCAD.Vector(nlb + nd - cf, ndy + w, 0),
    FreeCAD.Vector(nlb + nb - nd + cf, ndy + w, 0),
    FreeCAD.Vector(nlb + nb + cf, w, 0),  FreeCAD.Vector(cw - w, w, 0),
    FreeCAD.Vector(cw - w, hh - w, 0),    FreeCAD.Vector(w, hh - w, 0),
]
inner_x = [
    "Params.wall",
    f"({NLB}) - Params.corner_factor",
    f"({NLB}) + Params.notch_delta - Params.corner_factor",
    "Params.card_width - Params.notch_inset_x - Params.notch_delta + Params.corner_factor",
    "Params.card_width - Params.notch_inset_x + Params.corner_factor",
    "Params.card_width - Params.wall",
    "Params.card_width - Params.wall",
    "Params.wall",
]
inner_y = [
    "Params.wall", "Params.wall",
    "Params.notch_depth_y + Params.wall", "Params.notch_depth_y + Params.wall",
    "Params.wall", "Params.wall",
    "Params.housing_height - Params.wall", "Params.housing_height - Params.wall",
]

lip_pts = [
    FreeCAD.Vector(w + ls, w + ls, 0),
    FreeCAD.Vector(nlb - lcf, w + ls, 0),
    FreeCAD.Vector(nlb + nd - lcf, ndy + w + ls, 0),
    FreeCAD.Vector(nlb + nb - nd + lcf, ndy + w + ls, 0),
    FreeCAD.Vector(nlb + nb + lcf, w + ls, 0),
    FreeCAD.Vector(cw - w - ls, w + ls, 0),
    FreeCAD.Vector(cw - w - ls, hh - w - ls, 0),
    FreeCAD.Vector(w + ls, hh - w - ls, 0),
]
lip_x = [
    "Params.wall + Params.lip_step",
    f"({NLB}) - Params.lip_corner_factor",
    f"({NLB}) + Params.notch_delta - Params.lip_corner_factor",
    "Params.card_width - Params.notch_inset_x - Params.notch_delta + Params.lip_corner_factor",
    "Params.card_width - Params.notch_inset_x + Params.lip_corner_factor",
    "Params.card_width - Params.wall - Params.lip_step",
    "Params.card_width - Params.wall - Params.lip_step",
    "Params.wall + Params.lip_step",
]
lip_y = [
    "Params.wall + Params.lip_step", "Params.wall + Params.lip_step",
    "Params.notch_depth_y + Params.wall + Params.lip_step",
    "Params.notch_depth_y + Params.wall + Params.lip_step",
    "Params.wall + Params.lip_step", "Params.wall + Params.lip_step",
    "Params.housing_height - Params.wall - Params.lip_step",
    "Params.housing_height - Params.wall - Params.lip_step",
]

groove_pts = [
    FreeCAD.Vector(w - gls, w - gls, 0),
    FreeCAD.Vector(nlb - gcf, w - gls, 0),
    FreeCAD.Vector(nlb + nd - gcf, ndy + w - gls, 0),
    FreeCAD.Vector(nlb + nb - nd + gcf, ndy + w - gls, 0),
    FreeCAD.Vector(nlb + nb + gcf, w - gls, 0),
    FreeCAD.Vector(cw - w + gls, w - gls, 0),
    FreeCAD.Vector(cw - w + gls, hh - w + gls, 0),
    FreeCAD.Vector(w - gls, hh - w + gls, 0),
]
groove_x = [
    "Params.wall - Params.lip_step - Params.lip_clearance",
    f"({NLB}) - Params.groove_corner_factor",
    f"({NLB}) + Params.notch_delta - Params.groove_corner_factor",
    "Params.card_width - Params.notch_inset_x - Params.notch_delta + Params.groove_corner_factor",
    "Params.card_width - Params.notch_inset_x + Params.groove_corner_factor",
    "Params.card_width - Params.wall + Params.lip_step + Params.lip_clearance",
    "Params.card_width - Params.wall + Params.lip_step + Params.lip_clearance",
    "Params.wall - Params.lip_step - Params.lip_clearance",
]
groove_y = [
    "Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.notch_depth_y + Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.notch_depth_y + Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.wall - Params.lip_step - Params.lip_clearance",
    "Params.housing_height - Params.wall + Params.lip_step + Params.lip_clearance",
    "Params.housing_height - Params.wall + Params.lip_step + Params.lip_clearance",
]

screw_pos = [(V(f"s{i}x"), V(f"s{i}y")) for i in range(1, 8)]
cy0 = V("cage_margin_bot")
cy1 = hh - V("cage_margin_top")


# ################################################################
#  BOTTOM HOUSING
# ################################################################
bot = doc.addObject("PartDesign::Body", "BottomHousing")

# --- A. Outer profile → Pad (+Z) ---
sk = bot.newObject("Sketcher::SketchObject", "Sk_Outer")
sk.AttachmentSupport = [(bot.Origin.OriginFeatures[3], "")]   # XY plane
sk.MapMode = "FlatFace"
add_polygon_sketch(sk, outer_pts, outer_x, outer_y)
doc.recompute()

pad = bot.newObject("PartDesign::Pad", "Pad_Outer")
pad.Profile = sk
pad.setExpression("Length", "Params.bot_depth")
doc.recompute()

# --- B. Shell pocket from top datum, cuts -Z (into body) ---
#   Leaves floor at Z=0..wall,  cavity Z=wall..bot_depth
dp_top = bot.newObject("PartDesign::Plane", "DP_Top")
dp_top.AttachmentSupport = [(bot.Origin.OriginFeatures[3], "")]
dp_top.MapMode = "FlatFace"
dp_top.setExpression("AttachmentOffset.Base.z", "Params.bot_depth")
doc.recompute()

sk2 = bot.newObject("Sketcher::SketchObject", "Sk_Inner")
sk2.AttachmentSupport = [(dp_top, "")]
sk2.MapMode = "FlatFace"
add_ring_sketch(sk2, inner_pts, inner_x, inner_y)
doc.recompute()

pock = bot.newObject("PartDesign::Pocket", "Pocket_Shell")
pock.Profile = sk2
pock.setExpression("Length", "Params.bot_depth - Params.wall")
pock.Reversed = False   # -Z from top datum → into body, leaves floor ✓
doc.recompute()

# --- C. Groove pocket from top datum ---
sk_gr = bot.newObject("Sketcher::SketchObject", "Sk_Groove")
sk_gr.AttachmentSupport = [(dp_top, "")]
sk_gr.MapMode = "FlatFace"
add_ring_sketch(sk_gr, groove_pts, groove_x, groove_y)
add_ring_sketch(sk_gr, inner_pts, inner_x, inner_y)
doc.recompute()

pock_gr = bot.newObject("PartDesign::Pocket", "Pocket_Groove")
pock_gr.Profile = sk_gr
pock_gr.setExpression("Length", "Params.lip_height + Params.lip_clearance")
pock_gr.Reversed = False   # -Z from top ✓
doc.recompute()

# --- D. PCB slot — datum at Y=wall (inner face of front wall) ---
#   XZ plane normal = +Y.  Default pocket = -Y (outward toward Y=0).
#   Through All outward exits at Y=0 → only cuts wall thickness.
dp_pcb = bot.newObject("PartDesign::Plane", "DP_PCBSlot")
dp_pcb.AttachmentSupport = [(bot.Origin.OriginFeatures[4], "")]   # XZ plane
dp_pcb.MapMode = "FlatFace"
dp_pcb.setExpression("AttachmentOffset.Base.y", "Params.wall")
doc.recompute()

sk_pcb = bot.newObject("Sketcher::SketchObject", "Sk_PCBSlot")
sk_pcb.AttachmentSupport = [(dp_pcb, "")]
sk_pcb.MapMode = "FlatFace"
# Sketch u = global X, v = global Z
add_rect_sketch(sk_pcb,
    V("pcb_slot_start"), bd - pcbt,
    V("pcb_slot_width"), pcbt,
    "Params.pcb_slot_start",
    "Params.bot_depth - Params.pcb_thickness",
    "Params.pcb_slot_width",
    "Params.pcb_thickness")
doc.recompute()

pock_pcb = bot.newObject("PartDesign::Pocket", "Pocket_PCBSlot")
pock_pcb.Profile = sk_pcb
pock_pcb.Type = 1          # Through All
pock_pcb.Reversed = False  # Default -Y = outward through wall, exits at Y=0 ✓
doc.recompute()

# --- E. Cage opening — datum at X=wall (inner face of bracket wall) ---
#   YZ plane normal = +X.  Default pocket = -X (outward toward X=0).
#   Through All outward exits at X=0 → only cuts wall thickness.
dp_cage = bot.newObject("PartDesign::Plane", "DP_Cage")
dp_cage.AttachmentSupport = [(bot.Origin.OriginFeatures[5], "")]   # YZ plane
dp_cage.MapMode = "FlatFace"
dp_cage.setExpression("AttachmentOffset.Base.x", "Params.wall")
doc.recompute()

sk_cage = bot.newObject("Sketcher::SketchObject", "Sk_Cage")
sk_cage.AttachmentSupport = [(dp_cage, "")]
sk_cage.MapMode = "FlatFace"
# Sketch u = global Y, v = global Z
add_rect_sketch(sk_cage,
    cy0, 0.001,
    cy1 - cy0, bd - 0.001,
    "Params.cage_margin_bot",
    "0.001",
    "Params.housing_height - Params.cage_margin_bot - Params.cage_margin_top",
    "Params.bot_depth - 0.001")
doc.recompute()

pock_cage = bot.newObject("PartDesign::Pocket", "Pocket_Cage")
pock_cage.Profile = sk_cage
pock_cage.Type = 1          # Through All
pock_cage.Reversed = False  # Default -X = outward, exits at X=0 ✓
doc.recompute()

# --- F. Screw clearance holes — Through All from top datum ---
sk_scr = bot.newObject("Sketcher::SketchObject", "Sk_ScrewHoles")
sk_scr.AttachmentSupport = [(dp_top, "")]
sk_scr.MapMode = "FlatFace"
add_circles_sketch(sk_scr, screw_pos, V("screw_clear_d") / 2,
                    "Params.screw_clear_d / 2")
doc.recompute()

pock_scr = bot.newObject("PartDesign::Pocket", "Pocket_ScrewHoles")
pock_scr.Profile = sk_scr
pock_scr.Type = 1           # Through All
pock_scr.Reversed = False   # -Z through body ✓
doc.recompute()

# --- G. Counterbores from bottom (XY plane, Z=0) ---
#   Normal = +Z, default = -Z (below body, nothing). Need +Z → Reversed = True.
sk_cb = bot.newObject("Sketcher::SketchObject", "Sk_Counterbores")
sk_cb.AttachmentSupport = [(bot.Origin.OriginFeatures[3], "")]
sk_cb.MapMode = "FlatFace"
add_circles_sketch(sk_cb, screw_pos, V("cbore_d") / 2, "Params.cbore_d / 2")
doc.recompute()

pock_cb = bot.newObject("PartDesign::Pocket", "Pocket_Counterbores")
pock_cb.Profile = sk_cb
pock_cb.setExpression("Length", "Params.cbore_depth")
pock_cb.Reversed = True   # +Z into body from bottom ✓
doc.recompute()


# ################################################################
#  TOP HOUSING
# ################################################################
top = doc.addObject("PartDesign::Body", "TopHousing")
top.setExpression("Placement.Base.z", "Params.bot_depth + Params.gap")

# --- A. Outer profile → Pad (+Z) ---
tsk = top.newObject("Sketcher::SketchObject", "Sk_Outer")
tsk.AttachmentSupport = [(top.Origin.OriginFeatures[3], "")]
tsk.MapMode = "FlatFace"
add_polygon_sketch(tsk, outer_pts, outer_x, outer_y)
doc.recompute()

tpad = top.newObject("PartDesign::Pad", "Pad_Outer")
tpad.Profile = tsk
tpad.setExpression("Length", "Params.top_depth")
doc.recompute()

# --- B. Shell pocket — sketch on XY (Z=0), pocket UPWARD (+Z) ---
#   Cuts from Z=0 up to Z=(top_depth - wall).
#   Leaves CEILING at Z=(top_depth-wall)..top_depth.  Bottom is OPEN.
#   Normal = +Z, default = -Z. Need +Z → Reversed = True.
tsk2 = top.newObject("Sketcher::SketchObject", "Sk_Inner")
tsk2.AttachmentSupport = [(top.Origin.OriginFeatures[3], "")]   # XY plane (Z=0)
tsk2.MapMode = "FlatFace"
add_ring_sketch(tsk2, inner_pts, inner_x, inner_y)
doc.recompute()

tpock = top.newObject("PartDesign::Pocket", "Pocket_Shell")
tpock.Profile = tsk2
tpock.setExpression("Length", "Params.top_depth - Params.wall")
tpock.Reversed = True   # +Z from Z=0 upward, leaves ceiling at top ✓
doc.recompute()

# --- C. Lip — Pad downward from XY plane (Z=0) ---
tsk_lip = top.newObject("Sketcher::SketchObject", "Sk_Lip")
tsk_lip.AttachmentSupport = [(top.Origin.OriginFeatures[3], "")]
tsk_lip.MapMode = "FlatFace"
add_ring_sketch(tsk_lip, inner_pts, inner_x, inner_y)
add_ring_sketch(tsk_lip, lip_pts, lip_x, lip_y)
doc.recompute()

tlip = top.newObject("PartDesign::Pad", "Pad_Lip")
tlip.Profile = tsk_lip
tlip.setExpression("Length", "Params.lip_height")
tlip.Reversed = True   # -Z below body ✓
doc.recompute()

# --- D. Cage opening — datum at X=wall, cut outward ---
#   Through All outward exits at X=0. Only cuts wall.
tdp_cage = top.newObject("PartDesign::Plane", "DP_Cage")
tdp_cage.AttachmentSupport = [(top.Origin.OriginFeatures[5], "")]   # YZ plane
tdp_cage.MapMode = "FlatFace"
tdp_cage.setExpression("AttachmentOffset.Base.x", "Params.wall")
doc.recompute()

tsk_cage = top.newObject("Sketcher::SketchObject", "Sk_Cage")
tsk_cage.AttachmentSupport = [(tdp_cage, "")]
tsk_cage.MapMode = "FlatFace"
# Sketch u = Y, v = Z (body-local). Include lip below Z=0.
add_rect_sketch(tsk_cage,
    cy0, -lh,
    cy1 - cy0, td + lh,
    "Params.cage_margin_bot",
    "-Params.lip_height",
    "Params.housing_height - Params.cage_margin_bot - Params.cage_margin_top",
    "Params.top_depth + Params.lip_height")
doc.recompute()

tpock_cage = top.newObject("PartDesign::Pocket", "Pocket_Cage")
tpock_cage.Profile = tsk_cage
tpock_cage.Type = 1          # Through All
tpock_cage.Reversed = False  # Default -X = outward, exits at X=0 ✓
doc.recompute()

# --- E. Standoff bosses — Pad downward from ceiling ---
tdp = top.newObject("PartDesign::Plane", "DP_Ceiling")
tdp.AttachmentSupport = [(top.Origin.OriginFeatures[3], "")]
tdp.MapMode = "FlatFace"
tdp.setExpression("AttachmentOffset.Base.z", "Params.top_depth")
doc.recompute()

tsk_so = top.newObject("Sketcher::SketchObject", "Sk_Standoffs")
tsk_so.AttachmentSupport = [(tdp, "")]
tsk_so.MapMode = "FlatFace"
add_circles_sketch(tsk_so, screw_pos, V("standoff_od") / 2,
                    "Params.standoff_od / 2")
doc.recompute()

tpad_so = top.newObject("PartDesign::Pad", "Pad_Standoffs")
tpad_so.Profile = tsk_so
tpad_so.setExpression("Length", "Params.standoff_h")
tpad_so.Reversed = True   # -Z from ceiling into cavity ✓
doc.recompute()

# --- F. Thread holes — Through All from ceiling ---
tsk_th = top.newObject("Sketcher::SketchObject", "Sk_ThreadHoles")
tsk_th.AttachmentSupport = [(tdp, "")]
tsk_th.MapMode = "FlatFace"
add_circles_sketch(tsk_th, screw_pos, V("thread_d") / 2, "Params.thread_d / 2")
doc.recompute()

tpock_th = top.newObject("PartDesign::Pocket", "Pocket_ThreadHoles")
tpock_th.Profile = tsk_th
tpock_th.Type = 1           # Through All
tpock_th.Reversed = False   # -Z through ceiling + standoffs ✓
doc.recompute()

# --- G. Bracket bosses — datum at X=wall, pad outward (-X) ---
#   Pad default from YZ = +X (into body). But bosses are external (bracket face).
#   Need -X → Reversed = True.  Actually, bosses pad from inner wall toward X=0.
#   But boss_len=6 > wall=1.2, so they extend BEYOND X=0 (outward from bracket).
tdp_bracket = top.newObject("PartDesign::Plane", "DP_Bracket")
tdp_bracket.AttachmentSupport = [(top.Origin.OriginFeatures[5], "")]
tdp_bracket.MapMode = "FlatFace"
tdp_bracket.setExpression("AttachmentOffset.Base.x", "Params.wall")
doc.recompute()

tsk_bb = top.newObject("Sketcher::SketchObject", "Sk_BracketBosses")
tsk_bb.AttachmentSupport = [(tdp_bracket, "")]
tsk_bb.MapMode = "FlatFace"
bb_y1 = V("cage_margin_bot") / 2
bb_y2 = hh - V("cage_margin_top") / 2
bb_z = td / 2
add_circles_sketch(tsk_bb,
    [(bb_y1, bb_z), (bb_y2, bb_z)],
    V("bracket_boss_od") / 2,
    "Params.bracket_boss_od / 2",
    custom_exprs=[
        ("Params.cage_margin_bot / 2", "Params.top_depth / 2"),
        ("Params.housing_height - Params.cage_margin_top / 2", "Params.top_depth / 2"),
    ])
doc.recompute()

tpad_bb = top.newObject("PartDesign::Pad", "Pad_BracketBosses")
tpad_bb.Profile = tsk_bb
tpad_bb.setExpression("Length", "Params.bracket_boss_len")
tpad_bb.Reversed = True   # -X outward from inner wall face ✓
doc.recompute()

# --- H. Bracket bolt holes — fixed depth through bosses ---
tsk_bh = top.newObject("Sketcher::SketchObject", "Sk_BracketHoles")
tsk_bh.AttachmentSupport = [(tdp_bracket, "")]
tsk_bh.MapMode = "FlatFace"
add_circles_sketch(tsk_bh,
    [(bb_y1, bb_z), (bb_y2, bb_z)],
    V("bracket_bolt_d") / 2,
    "Params.bracket_bolt_d / 2",
    custom_exprs=[
        ("Params.cage_margin_bot / 2", "Params.top_depth / 2"),
        ("Params.housing_height - Params.cage_margin_top / 2", "Params.top_depth / 2"),
    ])
doc.recompute()

tpock_bh = top.newObject("PartDesign::Pocket", "Pocket_BracketHoles")
tpock_bh.Profile = tsk_bh
tpock_bh.setExpression("Length", "Params.bracket_boss_len + Params.wall")
tpock_bh.Reversed = True   # -X through bosses, stops at boss end ✓
doc.recompute()


# ################################################################
#  APPEARANCE
# ################################################################
if hasattr(FreeCAD, "GuiUp") and FreeCAD.GuiUp:
    top.ViewObject.ShapeColor = (0.88, 0.80, 0.65)
    bot.ViewObject.ShapeColor = (0.30, 0.30, 0.32)
    for body in [bot, top]:
        for obj in body.Group:
            if hasattr(obj, "TypeId") and "Plane" in obj.TypeId:
                obj.ViewObject.Visibility = False
    import FreeCADGui
    FreeCADGui.ActiveDocument.ActiveView.fitAll()
    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()

print("\n" + "=" * 66)
print("  ConnectX-8 (C8240) Housing — v8")
print("=" * 66)
print(f"  Card: {cw:.1f} x {hh:.1f} x {V('total_thickness'):.1f} mm")
print(f"  Bot: {bd:.1f} mm  |  Top: {td:.1f} mm  |  Wall: {w:.1f} mm")
print(f"  v8 fixes:")
print(f"    - Cage/PCB datums at inner wall face, Through All outward")
print(f"    - Top shell: sketch at Z=0, pocket +Z, ceiling stays")
print(f"    - Bracket holes: fixed depth, not Through All")
print(f"  Edit 'Params' → Ctrl-Shift-R to update.")
print("=" * 66 + "\n")
