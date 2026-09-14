"""build_hydrofoil.py -- Hydrofoil Surfboard (complete rideable assembly)

A physically-laid-out, parametric hydrofoil ("surf foil") built with the
canonical Sketch -> Pad/Pocket/Revolution/Loft -> Dress -> Assemble recipe
(AGENTS.md section 2.5). Every part is a proper ``PartDesign::Body`` and
the whole thing is wrapped in an ``Assembly::AssemblyObject`` tree with
``App::Link`` fastener arrays.

Parts (all real-world hydrofoil components):

    Board        a standard ~5'4" foilboard (lofted hull->rail->domed deck)
    DeckPad      EVA traction pad on the deck
    Mast         vertical airfoil strut + integral mounting baseplate
    Fuselage     streamlined body of revolution (mast <-> wings spine)
    FrontWing    main lifting foil (lofted NACA sections, mirrored)
    RearWing     rear stabiliser foil (smaller, thinner)
    MountBolts   4x board<->plate fasteners        (App::Link)
    FuseBolts    2x mast<->fuselage fasteners       (App::Link)
    WingScrews   4x wing<->fuselage fasteners        (App::Link)

DESIGN NOTES
------------
* World frame:  X = span (left/right), Y = fore/aft (+Y = nose),
  Z = up. Board bottom sits at Z=0; mast hangs to -Z; the foil pod and
  wings live near Z = -mast_height.
* Every part MATES TANGENTIALLY (faces touch, solids do not interpenetrate)
  and every fastener head is flush-seated on the surface it bears against.
  This keeps the model physically honest AND keeps the cross-array
  interference auditor clean (it is a bbox test meant for non-touching
  parts; interpenetrating mating parts would read as false overlaps).
* Airfoil / board-outline *profiles* are the surfaces we will OPTIMISE
  later, so their point clouds are generated from the Params (chord,
  thickness, camber, span, sweep) at build time -- the optimisable
  shape -- while every PAD length, datum offset, body placement and
  fastener dimension is expression-bound to a ``Params`` alias so the
  layout regenerates from the spreadsheet (Ctrl+Shift+R).
"""
from __future__ import annotations

import math
from pathlib import Path

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part        # noqa: F401
import Sketcher    # noqa: F401

import project_paths
from fcstd_visibility import apply_default_visibility
from freecad_sketch_helpers import (add_circle_with_expr,
                                    add_param_spline_profile,
                                    seat_measured_body, set_param_row)
from materials import MATERIALS

_PART = "hydrofoil"
V = FreeCAD.Vector
R = FreeCAD.Rotation


# ======================================================================
#  Profile generators (the optimisable surfaces -- driven by Params)
# ======================================================================
def _naca4(m, p, t, chord, n=44):
    """Ordered closed loop of (chordwise, thickness) points in mm for a
    NACA 4-digit airfoil (m=max camber frac, p=camber pos frac, t=max
    thickness frac), LE at chordwise=0, TE at chordwise=chord."""
    xs = [0.5 * (1.0 - math.cos(math.pi * i / n)) for i in range(n + 1)]

    def yt(x):
        return 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x * x
                        + 0.2843 * x ** 3 - 0.1015 * x ** 4)

    def cam(x):
        if m <= 0.0:
            return 0.0, 0.0
        if x < p:
            yc = m / (p * p) * (2 * p * x - x * x)
            dy = 2 * m / (p * p) * (p - x)
        else:
            yc = m / ((1 - p) ** 2) * ((1 - 2 * p) + 2 * p * x - x * x)
            dy = 2 * m / ((1 - p) ** 2) * (p - x)
        return yc, math.atan(dy)

    up, lo = [], []
    for x in xs:
        th = yt(x)
        yc, ang = cam(x)
        up.append((x - th * math.sin(ang), yc + th * math.cos(ang)))
        lo.append((x + th * math.sin(ang), yc - th * math.cos(ang)))
    loop = up[::-1] + lo[1:]
    return [(px * chord, py * chord) for (px, py) in loop]



def _board_outline(length, width, nose_w, tail_w, widepoint_y):
    """Closed MODERN FOILBOARD plan outline (XY), symmetric about X=0.

    Short and stubby with a BLUNT, ROUNDED nose (NOT a pointy surfboard
    nose), near-parallel rails through the standing zone, and a wide
    rounded-corner squash tail. +Y = nose. ``nose_w`` / ``tail_w`` are the
    nose-shoulder / tail-shoulder widths; the actual nose and tail TIPS are
    rounded over by the closing B-spline (no sharp apex -> no "fish")."""
    hl = length / 2.0
    hw = width / 2.0
    nhw = nose_w / 2.0
    thw = tail_w / 2.0
    # Side stations (y, half_width) from the nose SHOULDER back to the tail
    # SHOULDER -- the very tips are explicit CENTRE points so the closed
    # spline forms controlled caps (a blunt round nose, a wide round-squash
    # tail) with NO unbounded overshoot (the board length stays = board_len).
    side = [
        (hl * 0.93,  nhw),            # nose shoulder (wide -> blunt)
        (hl * 0.70,  hw * 0.94),
        (hl * 0.40,  hw * 0.995),
        (widepoint_y, hw),            # widest point
        (-hl * 0.32, hw * 0.99),
        (-hl * 0.60, hw * 0.96),
        (-hl * 0.84, thw),            # tail shoulder (wide tail held)
    ]
    nose_c = (0.0, hl)                # blunt nose tip (centre)
    tail_c = (0.0, -hl)              # wide tail tip (centre)
    loop = [nose_c]
    loop += [(x, y) for (y, x) in side]              # starboard nose->tail
    loop += [tail_c]
    loop += [(-x, y) for (y, x) in reversed(side)]   # port tail->nose
    return loop


# ======================================================================
#  Small builder helpers
# ======================================================================
def _params(doc):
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

    # ---- Board (modern SHORT foilboard: stubby, blunt nose, wide tail) ----
    P("board_len", "1240", "Board length, Y (mm)")
    P("board_width", "560", "Board max width, X (mm)")
    P("board_thick", "115", "Board max thickness, Z (mm)")
    P("board_nose_w", "365", "Nose-shoulder width -- blunt round nose (mm)")
    P("board_tail_w", "440", "Tail-shoulder width -- wide squash tail (mm)")
    P("board_widepoint_y", "15", "Widepoint Y offset from centre (mm)")
    P("board_rail_z", "52", "Rail-apex height (loft mid layer Z, mm)")
    P("board_deck_z", "=board_thick", "Deck top height (loft top layer Z, mm)")

    # ---- Deck traction pad. pad_width/len/cy are RE-FITTED to the measured
    #      deck at build time (_fit_deckpad_to_board) so the pad can never
    #      overhang the rails -- the fitted values are written back here. ----
    P("pad_len", "560", "Traction pad length, Y (mm) -- fitted to deck")
    P("pad_width", "300", "Traction pad width, X (mm) -- fitted to deck")
    P("pad_thick", "12", "Traction pad thickness (mm)")
    P("pad_cy", "-150", "Pad centre Y (back-foot zone, mm) -- fitted to deck")
    P("pad_fillet", "45", "Pad corner radius (mm)")
    P("pad_rail_margin", "24", "Min pad-to-rail inset on the deck (mm)")
    P("pad_end_margin", "80", "Min pad-to-nose/tail inset on the deck (mm)")

    # ---- Mast + mounting plate ----
    P("mast_height", "760", "Mast height, board bottom to fuselage top (mm)")
    P("mast_chord", "130", "Mast chord, Y (mm)")
    P("mast_thick", "14", "Mast max thickness, X (mm)")
    P("mast_le_y", "-55", "Mast leading-edge Y (mm)")
    P("plate_len", "175", "Mount plate length, Y (mm)")
    P("plate_width", "95", "Mount plate width, X (mm)")
    P("plate_t", "12", "Mount plate thickness (mm)")
    P("plate_fillet", "10", "Mount plate corner radius (mm)")
    P("plate_cy", "=mast_le_y - mast_chord/2", "Plate centre Y (mm)")
    P("mast_strut_len", "=mast_height - plate_t", "Strut pad length (mm)")

    # ---- Fuselage (SLIM streamlined pod, body of revolution). Seated so
    #      its crown is tangent to the mast bottom at build time, so
    #      fuse_axis_z is DERIVED by seat_measured_body (not a fixed
    #      formula) -- this removes the old reliance on spline overshoot. ----
    P("fuse_radius", "12.5", "Fuselage max radius -- slim pod (mm)")
    P("fuse_front", "205", "Fuselage front-tip Y, world (mm)")
    P("fuse_rear", "-600", "Fuselage rear-tip Y, world (mm)")
    P("fuse_gap", "0.4", "Pod-crown-to-mast clearance (mm)")
    P("wing_gap", "1.0", "Wing-top-to-pod clearance (mm)")
    P("fuse_axis_z", "-780", "Fuselage axis Z (DERIVED: seated to mast crown)")
    P("fuse_angle", "360", "Revolution angle (deg)")

    # ---- Front wing (main lifting foil) -- HIGH ASPECT, thin, swept ----
    P("front_span", "1000", "Front wing tip-to-tip span, X (mm)")
    P("front_root_chord", "140", "Front wing root chord (mm)")
    P("front_tip_chord", "52", "Front wing tip chord (mm)")
    P("front_sweep", "105", "Front wing tip sweep aft (mm)")
    P("front_le_y", "70", "Front wing root leading-edge Y, world (mm)")

    # ---- Rear wing (stabiliser) -- small, thin, swept ----
    P("rear_span", "470", "Rear wing tip-to-tip span, X (mm)")
    P("rear_root_chord", "82", "Rear wing root chord (mm)")
    P("rear_tip_chord", "42", "Rear wing tip chord (mm)")
    P("rear_sweep", "62", "Rear wing tip sweep aft (mm)")
    P("rear_le_y", "-500", "Rear wing root leading-edge Y, world (mm)")

    # ---- Airfoil shape parameters (the surfaces to optimise later) ----
    P("foil_front_camber", "0.028", "Front wing NACA max camber (frac)")
    P("foil_front_thick", "0.10", "Front wing NACA max thickness (frac)")
    P("foil_rear_thick", "0.075", "Rear wing NACA max thickness (frac)")
    P("foil_mast_thick", "0.095", "Mast NACA max thickness (frac)")

    # ---- Fasteners ----
    P("mount_head_r", "7", "Mount-bolt head radius (mm)")
    P("mount_head_h", "6", "Mount-bolt head height (mm)")
    P("mount_socket_r", "3.2", "Mount-bolt drive-socket radius (mm)")
    P("mount_socket_d", "3", "Mount-bolt drive-socket depth (mm)")
    P("screw_head_r", "5", "Wing/fuse-screw head radius (mm)")
    P("screw_head_h", "4", "Wing/fuse-screw head height (mm)")
    P("screw_socket_r", "2.3", "Wing/fuse-screw socket radius (mm)")
    P("screw_socket_d", "2", "Wing/fuse-screw socket depth (mm)")

    ss.recompute()
    return ss


def _Vget(ss, alias):
    return float(ss.get(alias))



def _origin(body, prefix):
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith(prefix):
            return f
    raise RuntimeError(f"{prefix} not found on {body.Name}")


def _closed_bspline(sk, pts2d, periodic=True, drop_last=False):
    # Retained only as a thin fallback; all profiles now use the
    # parametric, GUI-editable add_param_spline_profile helper.
    vec = [V(x, y, 0) for (x, y) in pts2d]
    if drop_last:
        vec = vec[:-1]
    bs = Part.BSplineCurve()
    bs.interpolate(vec, PeriodicFlag=periodic)
    sk.addGeometry(bs, False)


def _datum_plane(body, base_plane, name, z_expr, z_val):
    dp = body.newObject("PartDesign::Plane", name)
    dp.AttachmentSupport = [(base_plane, "")]
    dp.MapMode = "FlatFace"
    dp.AttachmentOffset = FreeCAD.Placement(V(0, 0, z_val), R())
    if z_expr is not None:
        dp.setExpression("AttachmentOffset.Base.z", z_expr)
    return dp


# ======================================================================
#  Deck-pad fitting + containment VERIFICATION
#  (the solid-interference directive proves parts don't interpenetrate /
#   float, but NOT that the pad stays within the deck footprint -- so we
#   measure the real deck face and both FIT the pad to it and VERIFY it.)
# ======================================================================
def _board_deck_face(board, z_target):
    """The planar, UP-facing deck cap (top face) of the lofted board."""
    best = None
    for f in board.Shape.Faces:
        try:
            n = f.normalAt(0, 0)
        except Exception:
            continue
        if n.z > 0.8 and abs(f.CenterOfMass.z - z_target) < 2.0:
            if best is None or f.Area > best.Area:
                best = f
    return best


def _deck_halfwidth_at(face, y, zc, x_max):
    """Board half-width on the deck face at fore/aft station ``y`` (probe
    outward in X until the point leaves the deck face)."""
    hw, x = 0.0, 0.0
    while x <= x_max:
        if face.isInside(V(x, y, zc), 1e-3, True):
            hw = x
        x += 1.5
    return hw


def _fit_deckpad_to_board(board, ss):
    """Re-derive pad_width / pad_len / pad_cy / pad_fillet so the traction
    pad fits the MEASURED deck footprint with the rail + end margins -- this
    guarantees the pad never overhangs the rails (the bug the bbox/solid
    audits don't catch). Fitted values are written back to Params."""
    zt = _Vget(ss, "board_thick")
    face = _board_deck_face(board, zt)
    if face is None:
        print("[build_hydrofoil] WARN: no deck face found; pad not re-fitted")
        return
    bb = face.BoundBox
    zc = face.CenterOfMass.z
    end_m = _Vget(ss, "pad_end_margin")
    rail_m = _Vget(ss, "pad_rail_margin")
    cy = _Vget(ss, "pad_cy")
    half_len = _Vget(ss, "pad_len") / 2.0
    y_lo = max(cy - half_len, bb.YMin + end_m)
    y_hi = min(cy + half_len, bb.YMax - end_m)
    if y_hi <= y_lo:
        print("[build_hydrofoil] WARN: deck too short for pad; not re-fitted")
        return
    n = 41
    min_hw = 1e9
    for k in range(n):
        y = y_lo + (y_hi - y_lo) * k / (n - 1)
        min_hw = min(min_hw, _deck_halfwidth_at(face, y, zc, bb.XMax + 5.0))
    half_w = max(min_hw - rail_m, 20.0)
    cy_fit = 0.5 * (y_lo + y_hi)
    len_fit = (y_hi - y_lo)
    fil = min(_Vget(ss, "pad_fillet"), half_w * 0.8, len_fit * 0.4)
    set_param_row(ss, "pad_cy", cy_fit, "Pad centre Y (fitted to deck, mm)")
    set_param_row(ss, "pad_len", len_fit, "Pad length Y (fitted to deck, mm)")
    set_param_row(ss, "pad_width", 2.0 * half_w, "Pad width X (fitted, mm)")
    set_param_row(ss, "pad_fillet", fil, "Pad corner radius (fitted, mm)")
    ss.recompute()


def _assert_pad_on_board(board, ss):
    """VERIFY (not assert) the pad sits fully on the deck: sample its
    rectangular footprint perimeter + corners against the REAL deck face.
    Raises if any sample lands off the deck (an overhang). This is the
    check the directive gate didn't cover."""
    zt = _Vget(ss, "board_thick")
    face = _board_deck_face(board, zt)
    if face is None:
        print("[build_hydrofoil] WARN: no deck face; pad containment skipped")
        return
    zc = face.CenterOfMass.z
    pw = _Vget(ss, "pad_width"); pl = _Vget(ss, "pad_len"); cy = _Vget(ss, "pad_cy")
    hw, hl = pw / 2.0, pl / 2.0
    eps = 1e-3
    samples = []
    N = 28
    for k in range(N + 1):
        t = k / float(N)
        x = -hw + 2.0 * hw * t
        samples.append((x, cy - hl)); samples.append((x, cy + hl))
        y = (cy - hl) + 2.0 * hl * t
        samples.append((-hw, y)); samples.append((hw, y))
    bad = [(round(x, 1), round(y, 1)) for (x, y) in samples
           if not face.isInside(V(x, y, zc), eps, True)]
    if bad:
        raise RuntimeError(
            f"DeckPad OVERHANGS the board deck at {len(bad)}/{len(samples)} "
            f"perimeter sample(s) (e.g. {bad[0]}). Footprint "
            f"{pw:.0f}x{pl:.0f} mm @ y={cy:.0f} is not contained in the deck "
            f"face -- widen the board or shrink the pad / increase margins.")
    print(f"[build_hydrofoil] deck-pad containment VERIFIED "
          f"({pw:.0f}x{pl:.0f} mm @ y={cy:.0f}; all {len(samples)} "
          f"perimeter samples on-deck)")


# ======================================================================
#  Part builders
# ======================================================================
def _build_board(doc, ss):
    body = doc.addObject("PartDesign::Body", "Board")
    xy = _origin(body, "XY_Plane")

    length = _Vget(ss, "board_len"); width = _Vget(ss, "board_width")
    nose_w = _Vget(ss, "board_nose_w"); tail_w = _Vget(ss, "board_tail_w")
    wp = _Vget(ss, "board_widepoint_y")
    zmid = _Vget(ss, "board_rail_z"); ztop = _Vget(ss, "board_deck_z")
    base = _board_outline(length, width, nose_w, tail_w, wp)
    W0, L0 = width, length

    def scaled(wf, lf):
        return [(x * wf, y * lf) for (x, y) in base]

    # Pole expression: outline scales in X with board_width and in Y with
    # board_len (the per-layer width/length factor is baked into the seed
    # coords, so it scales proportionally and stays GUI-editable).
    def pexpr(cx, cy):
        return (f"Params.board_width * {cx / W0:.7f}",
                f"Params.board_len * {cy / L0:.7f}")

    # 3 stacked outlines -> a clean ruled lofted board. Boxier, fuller rails
    # than a surfboard: narrow tucked hull (bottom) -> full width at the rail
    # apex -> a WIDE deck (top) so the traction pad has room and the rails
    # read as a thick modern foilboard rather than a thin surfboard.
    sk_hull = body.newObject("Sketcher::SketchObject", "Sk_Hull")
    sk_hull.AttachmentSupport = [(xy, "")]; sk_hull.MapMode = "FlatFace"
    add_param_spline_profile(sk_hull, scaled(0.70, 0.92), pexpr)

    dp_mid = _datum_plane(body, xy, "DP_BoardMid", "Params.board_rail_z", zmid)
    dp_deck = _datum_plane(body, xy, "DP_BoardDeck", "Params.board_deck_z", ztop)
    doc.recompute()

    sk_mid = body.newObject("Sketcher::SketchObject", "Sk_Mid")
    sk_mid.AttachmentSupport = [(dp_mid, "")]; sk_mid.MapMode = "FlatFace"
    add_param_spline_profile(sk_mid, scaled(1.0, 1.0), pexpr)
    sk_deck = body.newObject("Sketcher::SketchObject", "Sk_Deck")
    sk_deck.AttachmentSupport = [(dp_deck, "")]; sk_deck.MapMode = "FlatFace"
    add_param_spline_profile(sk_deck, scaled(0.90, 0.97), pexpr)
    doc.recompute()

    loft = body.newObject("PartDesign::AdditiveLoft", "Loft_Board")
    loft.Profile = sk_hull
    loft.Sections = [sk_mid, sk_deck]
    # Ruled (linear) loft so the board keeps its true width/length and reads
    # as a clean hard-rail foilboard (a smooth loft bulges ~28%).
    loft.Ruled = True
    body.Tip = loft
    doc.recompute()
    return body


def _build_deckpad(doc, ss):
    body = doc.addObject("PartDesign::Body", "DeckPad")
    xy = _origin(body, "XY_Plane")
    # Body seats ON the deck (tangent at Z = board_thick); rect centred on
    # the body origin, body placement carries it to the back-foot zone.
    body.Placement = FreeCAD.Placement(
        V(0, _Vget(ss, "pad_cy"), _Vget(ss, "board_thick")), R())
    body.setExpression("Placement.Base.y", "Params.pad_cy")
    body.setExpression("Placement.Base.z", "Params.board_thick")

    pw = _Vget(ss, "pad_width"); pl = _Vget(ss, "pad_len")
    sk = body.newObject("Sketcher::SketchObject", "Sk_Pad")
    sk.AttachmentSupport = [(xy, "")]; sk.MapMode = "FlatFace"
    # Rectangle centred on origin, corners expression-bound to Params.
    pts = [V(-pw/2, -pl/2, 0), V(pw/2, -pl/2, 0),
           V(pw/2, pl/2, 0), V(-pw/2, pl/2, 0)]
    g = [sk.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]), False)
         for i in range(4)]
    for i in range(4):
        sk.addConstraint(Sketcher.Constraint('Coincident', g[i], 2, g[(i+1) % 4], 1))
    xex = ["-Params.pad_width/2", "Params.pad_width/2",
           "Params.pad_width/2", "-Params.pad_width/2"]
    yex = ["-Params.pad_len/2", "-Params.pad_len/2",
           "Params.pad_len/2", "Params.pad_len/2"]
    for i in range(4):
        ci = sk.addConstraint(Sketcher.Constraint('DistanceX', -1, 1, g[i], 1, pts[i].x))
        sk.setExpression(f'Constraints[{ci}]', xex[i])
        ci = sk.addConstraint(Sketcher.Constraint('DistanceY', -1, 1, g[i], 1, pts[i].y))
        sk.setExpression(f'Constraints[{ci}]', yex[i])
    doc.recompute()

    pad = body.newObject("PartDesign::Pad", "Pad_Pad")
    pad.Profile = sk
    pad.setExpression("Length", "Params.pad_thick")
    body.Tip = pad
    doc.recompute()

    # Round the 4 vertical corners (classified by geometry, not index).
    EPS = 1e-3
    vert = []
    for i, e in enumerate(pad.Shape.Edges, start=1):
        vs = e.Vertexes
        if (len(vs) == 2 and abs(vs[0].Z - vs[1].Z) > EPS
                and abs(vs[0].X - vs[1].X) < EPS and abs(vs[0].Y - vs[1].Y) < EPS):
            vert.append(f"Edge{i}")
    if vert:
        fil = body.newObject("PartDesign::Fillet", "Fil_Pad")
        fil.Base = (pad, vert)
        fil.setExpression("Radius", "Params.pad_fillet")
        body.Tip = fil
        doc.recompute()
    return body


def _build_plate(doc, ss):
    """Mounting baseplate -- its own body so the mount-bolt heads seat
    flush against it without falling inside the tall mast strut's bbox.
    Sits at Z[-plate_t, 0], tangent under the board bottom (Z=0)."""
    body = doc.addObject("PartDesign::Body", "MastPlate")
    xy = _origin(body, "XY_Plane")
    pcx, pcy = 0.0, _Vget(ss, "plate_cy")
    pw, pl = _Vget(ss, "plate_width"), _Vget(ss, "plate_len")
    sk = body.newObject("Sketcher::SketchObject", "Sk_Plate")
    sk.AttachmentSupport = [(xy, "")]; sk.MapMode = "FlatFace"
    corners = [(pcx - pw/2, pcy - pl/2), (pcx + pw/2, pcy - pl/2),
               (pcx + pw/2, pcy + pl/2), (pcx - pw/2, pcy + pl/2)]
    cv = [V(x, y, 0) for (x, y) in corners]
    gp = [sk.addGeometry(Part.LineSegment(cv[i], cv[(i+1) % 4]), False)
          for i in range(4)]
    for i in range(4):
        sk.addConstraint(Sketcher.Constraint('Coincident', gp[i], 2, gp[(i+1) % 4], 1))
    xex = ["-Params.plate_width/2", "Params.plate_width/2",
           "Params.plate_width/2", "-Params.plate_width/2"]
    yex = ["Params.plate_cy - Params.plate_len/2",
           "Params.plate_cy - Params.plate_len/2",
           "Params.plate_cy + Params.plate_len/2",
           "Params.plate_cy + Params.plate_len/2"]
    for i in range(4):
        ci = sk.addConstraint(Sketcher.Constraint('DistanceX', -1, 1, gp[i], 1, cv[i].x))
        sk.setExpression(f'Constraints[{ci}]', xex[i])
        ci = sk.addConstraint(Sketcher.Constraint('DistanceY', -1, 1, gp[i], 1, cv[i].y))
        sk.setExpression(f'Constraints[{ci}]', yex[i])
    doc.recompute()
    pad = body.newObject("PartDesign::Pad", "Pad_Plate")
    pad.Profile = sk
    pad.Reversed = True                              # pad DOWN to -plate_t
    pad.setExpression("Length", "Params.plate_t")
    # Round the plate's vertical corners for a finished look.
    body.Tip = pad
    doc.recompute()
    EPS = 1e-3
    vert = []
    for i, e in enumerate(pad.Shape.Edges, start=1):
        vs = e.Vertexes
        if (len(vs) == 2 and abs(vs[0].Z - vs[1].Z) > EPS
                and abs(vs[0].X - vs[1].X) < EPS and abs(vs[0].Y - vs[1].Y) < EPS):
            vert.append(f"Edge{i}")
    if vert:
        fil = body.newObject("PartDesign::Fillet", "Fil_Plate")
        fil.Base = (pad, vert)
        fil.setExpression("Radius", "Params.plate_fillet")
        body.Tip = fil
        doc.recompute()
    return body


def _build_mast(doc, ss):
    """Vertical airfoil strut (Mast). Constant NACA section padded from the
    plate underside (Z=-plate_t) down to Z=-mast_height. The strut bottom
    seats tangent on the fuselage crown."""
    body = doc.addObject("PartDesign::Body", "Mast")
    xy = _origin(body, "XY_Plane")
    plate_t = _Vget(ss, "plate_t")
    dp = _datum_plane(body, xy, "DP_StrutTop", "-Params.plate_t", -plate_t)
    doc.recompute()
    chord = _Vget(ss, "mast_chord"); thick = _Vget(ss, "foil_mast_thick")
    le_y = _Vget(ss, "mast_le_y")
    foil = _naca4(0.0, 0.5, thick, chord, n=12)     # symmetric mast section
    sk = body.newObject("Sketcher::SketchObject", "Sk_Strut")
    sk.AttachmentSupport = [(dp, "")]; sk.MapMode = "FlatFace"
    # local (u,v) -> world (X=u thickness, Y=v chord, aft = -Y). Seed coords
    # (th, le_y - c); poles scale thickness+chord with mast_chord and shift
    # the chordline with mast_le_y -> fully GUI-editable + parametric.
    seed = [(th, le_y - c) for (c, th) in foil]
    c0, l0 = chord, le_y

    def pexpr(cx, cy):
        return (f"Params.mast_chord * {cx / c0:.7f}",
                f"Params.mast_le_y - Params.mast_chord * {(l0 - cy) / c0:.7f}")

    add_param_spline_profile(sk, seed, pexpr)
    doc.recompute()
    strut = body.newObject("PartDesign::Pad", "Pad_Strut")
    strut.Profile = sk
    strut.Reversed = True
    strut.setExpression("Length", "Params.mast_strut_len")
    body.Tip = strut
    doc.recompute()
    return body


def _build_fuselage(doc, ss):
    body = doc.addObject("PartDesign::Body", "Fuselage")
    xy = _origin(body, "XY_Plane")
    yax = _origin(body, "Y_Axis")
    # Built at IDENTITY (revolution axis on world Y, z=0). The pod is SEATED
    # to the mast crown in build() via seat_measured_body, so its axis Z is
    # a DERIVED, recorded Param -- not a fragile "rely on spline overshoot".
    fr = _Vget(ss, "fuse_radius")
    yf = _Vget(ss, "fuse_front"); yr = _Vget(ss, "fuse_rear")
    # SLIM streamlined half-silhouette: u = radius (>=0), v = world Y. The
    # max radius is reached quickly near the nose then HELD through the
    # mid-body and drawn out to a long fine tail -> a needle-like modern
    # pod (closed by the rotation-axis line below).
    prof = [(0.001, yf),
            (fr * 0.38, yf - 26),
            (fr * 0.80, yf - 68),
            (fr, yf - 135),
            (fr, -40),
            (fr * 0.82, yr + 235),
            (fr * 0.44, yr + 95),
            (0.001, yr)]
    sk = body.newObject("Sketcher::SketchObject", "Sk_Fuse")
    sk.AttachmentSupport = [(xy, "")]; sk.MapMode = "FlatFace"
    fr0, yf0, yr0 = fr, yf, yr

    # Poles: radius (X) scales with fuse_radius; length position (Y) is a
    # parametric blend of fuse_front..fuse_rear -> GUI-editable + parametric.
    def pexpr(cx, cy):
        t = (cy - yr0) / (yf0 - yr0)
        return (f"Params.fuse_radius * {cx / fr0:.7f}",
                f"Params.fuse_rear + (Params.fuse_front - Params.fuse_rear) "
                f"* {t:.7f}")

    gid = add_param_spline_profile(sk, prof, pexpr, closed=False)
    # Close the silhouette with the rotation-axis segment, pinned to the
    # spline's own (already-parametric) front/rear tips.
    seed_start = V(prof[0][0], prof[0][1], 0)
    seed_end = V(prof[-1][0], prof[-1][1], 0)
    gline = sk.addGeometry(Part.LineSegment(seed_end, seed_start), False)
    sk.addConstraint(Sketcher.Constraint('Coincident', gline, 1, gid, 2))
    sk.addConstraint(Sketcher.Constraint('Coincident', gline, 2, gid, 1))
    doc.recompute()

    rev = body.newObject("PartDesign::Revolution", "Rev_Fuse")
    rev.Profile = sk
    rev.ReferenceAxis = (yax, [""])
    rev.setExpression("Angle", "Params.fuse_angle")
    body.Tip = rev
    doc.recompute()
    return body


def _build_wing(doc, ss, name, prefix, top_z):
    """Full-span wing as a 3-section RULED loft (tipL -> root -> tipR), every
    section a FULLY-CONSTRAINED, GUI-editable, parametric airfoil sketch.

    Parametric drivers (all live in Params, all GUI-editable):
      * root chord     -> ``{prefix}_root_chord``  (scales the root foil)
      * tip chord      -> ``{prefix}_tip_chord``   (scales the tip foil)
      * sweep          -> ``{prefix}_sweep``       (shifts the tip aft)
      * span           -> ``{prefix}_span``        (tip datum-plane offsets)
      * fore/aft + Z   -> ``{prefix}_le_y`` / ``{prefix}_z`` (body placement)

    The wing is built at identity, measured, then seated so its top sits at
    ``top_z``; the resulting chord-line Z is written back to ``Params`` and
    the placement is bound to it (derived value, still tabulated + editable).

    Returns (body, z_min, z_max) -- the MEASURED world Z extents."""
    body = doc.addObject("PartDesign::Body", name)
    yz = _origin(body, "YZ_Plane")
    span = _Vget(ss, f"{prefix}_span")
    rootc = _Vget(ss, f"{prefix}_root_chord")
    tipc = _Vget(ss, f"{prefix}_tip_chord")
    sweep = _Vget(ss, f"{prefix}_sweep")
    le_y = _Vget(ss, f"{prefix}_le_y")
    camber = _Vget(ss, "foil_front_camber") if prefix == "front" else 0.0
    thick = _Vget(ss, f"foil_{prefix}_thick")
    root = _naca4(camber, 0.4, thick, rootc, n=12)
    tip = _naca4(camber, 0.4, thick, tipc, n=12)

    # Root section on the body YZ_Plane: local (u,v) -> world (Y=u, Z=v).
    # chord aft = -Y so u = -(c); v = th. Poles scale uniformly with chord.
    sk_root = body.newObject("Sketcher::SketchObject", f"Sk_{name}_Root")
    sk_root.AttachmentSupport = [(yz, "")]; sk_root.MapMode = "FlatFace"

    def root_pexpr(cx, cy):
        return (f"Params.{prefix}_root_chord * {cx / rootc:.7f}",
                f"Params.{prefix}_root_chord * {cy / rootc:.7f}")

    add_param_spline_profile(sk_root, [(-c, th) for (c, th) in root], root_pexpr)

    # Tip datum planes at +/- half-span (bound to span).
    dp_r = _datum_plane(body, yz, f"DP_{name}_TipR",
                        f"Params.{prefix}_span / 2", span / 2.0)
    dp_l = _datum_plane(body, yz, f"DP_{name}_TipL",
                        f"-Params.{prefix}_span / 2", -span / 2.0)
    doc.recompute()

    def tip_pexpr(cx, cy):
        # seed cx = -c - sweep  ->  c_norm = (-cx - sweep)/tipc
        cnorm = ((-cx) - sweep) / tipc
        return (f"-(Params.{prefix}_tip_chord) * {cnorm:.7f} "
                f"- Params.{prefix}_sweep",
                f"Params.{prefix}_tip_chord * {cy / tipc:.7f}")

    sk_tip_r = body.newObject("Sketcher::SketchObject", f"Sk_{name}_TipR")
    sk_tip_r.AttachmentSupport = [(dp_r, "")]; sk_tip_r.MapMode = "FlatFace"
    add_param_spline_profile(sk_tip_r, [(-c - sweep, th) for (c, th) in tip],
                             tip_pexpr)
    sk_tip_l = body.newObject("Sketcher::SketchObject", f"Sk_{name}_TipL")
    sk_tip_l.AttachmentSupport = [(dp_l, "")]; sk_tip_l.MapMode = "FlatFace"
    add_param_spline_profile(sk_tip_l, [(-c - sweep, th) for (c, th) in tip],
                             tip_pexpr)
    doc.recompute()

    loft = body.newObject("PartDesign::AdditiveLoft", f"Loft_{name}")
    loft.Profile = sk_tip_l
    loft.Sections = [sk_root, sk_tip_r]
    loft.Ruled = True
    body.Tip = loft
    doc.recompute()

    if len(body.Shape.Solids) != 1:
        raise RuntimeError(f"{name} loft produced {len(body.Shape.Solids)} "
                           f"solids (expected 1)")

    # Seat the measured top tangent to top_z, record the derived chord-line
    # Z in Params, and bind the placement in a recompute-safe order. The
    # shared seat_measured_body helper handles the datum/tip-plane race that
    # a naive bind would trip (it measures -> tabulates the derived Z ->
    # ss.recompute -> setExpression -> doc.recompute, in that order).
    bb = seat_measured_body(
        body, ss, target=top_z, derived_alias=f"{prefix}_z", axis="z",
        ref="max", derived_desc=f"{name} chord-line Z, world (mm)",
        base_exprs={"y": f"Params.{prefix}_le_y"},
        base_seeds={"y": le_y}, doc=doc)

    if len(body.Shape.Solids) != 1:
        raise RuntimeError(f"{name} placement broke the solid "
                           f"({len(body.Shape.Solids)} solids)")
    return body, bb.ZMin, bb.ZMax


def _build_bolt(doc, name, head_r, head_h, sock_r, sock_d, pfx):
    """Socket-head fastener prototype (head + drive recess). Built head-up
    at the origin; the App::Link flips it 180deg about X so the socket
    faces outward and the head seats flush against a bearing surface."""
    body = doc.addObject("PartDesign::Body", name)
    xy = _origin(body, "XY_Plane")
    sk = body.newObject("Sketcher::SketchObject", f"Sk_{name}")
    sk.AttachmentSupport = [(xy, "")]; sk.MapMode = "FlatFace"
    add_circle_with_expr(sk, 0, 0, head_r, "0.001", "0.001", f"Params.{pfx}_head_r")
    doc.recompute()
    pad = body.newObject("PartDesign::Pad", f"Pad_{name}")
    pad.Profile = sk
    pad.setExpression("Length", f"Params.{pfx}_head_h")
    doc.recompute()
    # drive socket on the top face
    dp = _datum_plane(body, xy, f"DP_{name}Top", f"Params.{pfx}_head_h", head_h)
    doc.recompute()
    sks = body.newObject("Sketcher::SketchObject", f"Sk_{name}Sock")
    sks.AttachmentSupport = [(dp, "")]; sks.MapMode = "FlatFace"
    add_circle_with_expr(sks, 0, 0, sock_r, "0.001", "0.001", f"Params.{pfx}_socket_r")
    doc.recompute()
    poc = body.newObject("PartDesign::Pocket", f"Poc_{name}")
    poc.Profile = sks
    poc.setExpression("Length", f"Params.{pfx}_socket_d")
    body.Tip = poc
    doc.recompute()
    body.Visibility = False
    return body


def _bolt_link(doc, name, proto, placements):
    link = doc.addObject("App::Link", name)
    link.LinkedObject = proto
    link.ShowElement = False
    link.ElementCount = len(placements)
    link.PlacementList = placements
    link.ElementCount = len(placements)     # re-assert (PlacementList can clobber)
    doc.recompute()
    return link


def _flip():
    """180deg about X so a head-up bolt points head-down (socket outward)."""
    return R(V(1, 0, 0), 180.0)


# ======================================================================
#  Assemble
# ======================================================================
def build(*, output_path=None, write_preview=True, close_doc=True):
    if output_path is None:
        output_path = project_paths.output_path(_PART, "Hydrofoil.FCStd")
    output_path = str(Path(output_path).expanduser().resolve())

    doc = FreeCAD.newDocument("Hydrofoil")
    ss = _params(doc)

    # ---- parts ----
    board = _build_board(doc, ss)
    # Fit the traction pad to the MEASURED deck so it can never overhang the
    # rails, build it, then VERIFY containment against the real deck face.
    _fit_deckpad_to_board(board, ss)
    deckpad = _build_deckpad(doc, ss)
    _assert_pad_on_board(board, ss)

    plate = _build_plate(doc, ss)
    mast = _build_mast(doc, ss)

    # Build the slim pod at identity, then SEAT its crown tangent to the
    # mast bottom (derived placement, recorded in Params). This robustly
    # connects pod<->mast WITHOUT relying on B-spline radius overshoot.
    fuse = _build_fuselage(doc, ss)
    mast_bottom = -_Vget(ss, "mast_height")
    fbb = seat_measured_body(
        fuse, ss, target=mast_bottom - _Vget(ss, "fuse_gap"),
        derived_alias="fuse_axis_z", axis="z", ref="max",
        derived_desc="Fuselage axis Z (seated to mast crown, mm)")
    fuse_top = fbb.ZMax
    fuse_bottom = fbb.ZMin
    if fuse_top > mast_bottom + 0.05:
        raise RuntimeError(
            f"mast crown ({mast_bottom:.2f}) overlaps pod top "
            f"({fuse_top:.2f}); increase Params.fuse_gap")

    wing_top = fuse_bottom - _Vget(ss, "wing_gap")   # wing top just clear of pod

    frontwing, fz_min, _ = _build_wing(doc, ss, "FrontWing", "front", wing_top)
    rearwing, rz_min, _ = _build_wing(doc, ss, "RearWing", "rear", wing_top)

    # ---- fasteners (flush-seated heads -> tangent, no interpenetration) ----
    proto_mount = _build_bolt(doc, "Proto_MountBolt",
                              _Vget(ss, "mount_head_r"), _Vget(ss, "mount_head_h"),
                              _Vget(ss, "mount_socket_r"), _Vget(ss, "mount_socket_d"),
                              "mount")
    proto_screw = _build_bolt(doc, "Proto_Screw",
                              _Vget(ss, "screw_head_r"), _Vget(ss, "screw_head_h"),
                              _Vget(ss, "screw_socket_r"), _Vget(ss, "screw_socket_d"),
                              "screw")

    pcy = _Vget(ss, "plate_cy"); pw = _Vget(ss, "plate_width")
    pl = _Vget(ss, "plate_len"); plate_t = _Vget(ss, "plate_t")
    inset = 16.0
    mount_pls = [
        FreeCAD.Placement(V(sx * (pw/2 - inset), pcy + sy * (pl/2 - inset), -plate_t), _flip())
        for sy in (-1, 1) for sx in (-1, 1)
    ]
    mount = _bolt_link(doc, "MountBolts", proto_mount, mount_pls)

    # Mast<->fuselage bolts: seat under the pod, placed AFT of the front
    # wing's trailing edge so their (small) bboxes stay clear of the wing.
    front_te_y = _Vget(ss, "front_le_y") - _Vget(ss, "front_root_chord")
    fb_y0 = min(pcy, front_te_y - 12.0)
    fuse_pls = [
        FreeCAD.Placement(V(0, fb_y0 + dy, fuse_bottom), _flip())
        for dy in (0.0, -30.0)
    ]
    fusebolts = _bolt_link(doc, "FuseBolts", proto_screw, fuse_pls)

    f_mid_y = _Vget(ss, "front_le_y") - 0.4 * _Vget(ss, "front_root_chord")
    r_mid_y = _Vget(ss, "rear_le_y") - 0.4 * _Vget(ss, "rear_root_chord")
    wing_pls = [
        FreeCAD.Placement(V(sx * 26, f_mid_y, fz_min), _flip()) for sx in (-1, 1)
    ] + [
        FreeCAD.Placement(V(sx * 20, r_mid_y, rz_min), _flip()) for sx in (-1, 1)
    ]
    wingscrews = _bolt_link(doc, "WingScrews", proto_screw, wing_pls)

    # ---- hierarchy (Assembly root -> named App::Part containers) ----
    try:
        asm = doc.addObject("Assembly::AssemblyObject", "Hydrofoil_Assembly")
    except Exception:
        asm = doc.addObject("App::Part", "Hydrofoil_Assembly")

    def _container(nm, children):
        c = doc.addObject("App::Part", nm)
        for ch in children:
            try:
                c.addObject(ch)
            except Exception:
                pass
        return c

    board_grp = _container("Board_Group", [board, deckpad])
    foil_grp = _container("Foil_Assembly", [plate, mast, fuse, frontwing, rearwing])
    fast_grp = _container("Fasteners", [mount, fusebolts, wingscrews])
    proto_grp = _container("Prototypes", [proto_mount, proto_screw])
    for c in (board_grp, foil_grp, fast_grp, proto_grp):
        try:
            asm.addObject(c)
        except Exception:
            pass
    doc.recompute()

    # ---- mechanical interference + connectivity gate (real solid booleans,
    #      not bboxes) -- every part must mate without interpenetration and
    #      no part may float free of the assembly. Runs before the save so a
    #      regression aborts the build (AGENTS.md section 11.6). ----
    from interference_audit import assert_clean
    assert_clean(
        doc, bbox=False, solid=True, require_connected=True, connect_tol=2.0,
        label="Hydrofoil", raise_on_issue=True,
    )

    # ---- save + visibility/materials ----
    doc.saveAs(output_path)
    apply_default_visibility(
        doc, output_path,
        materials={
            "Board":      MATERIALS["board_deck_white"],
            "DeckPad":    MATERIALS["eva_traction_pad"],
            "MastPlate":  MATERIALS["anodized_aluminum"],
            "Mast":       MATERIALS["carbon_fiber"],
            "Fuselage":   MATERIALS["aluminum_fuselage"],
            "FrontWing":  MATERIALS["carbon_fiber"],
            "RearWing":   MATERIALS["carbon_fiber"],
            "MountBolts": MATERIALS["stainless_steel"],
            "FuseBolts":  MATERIALS["stainless_steel"],
            "WingScrews": MATERIALS["stainless_steel"],
        },
    )

    if write_preview:
        try:
            from render_preview import render_preview
            render_preview(output_path,
                           str(Path(output_path).with_suffix(".png")),
                           view="isometric")
        except Exception as e:
            print(f"[build_hydrofoil] preview skipped: {e}")

    print(f"[build_hydrofoil] wrote {output_path}")
    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    return output_path


if __name__ == "__main__":
    build()

