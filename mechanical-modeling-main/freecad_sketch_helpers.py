"""Shared FreeCAD sketch helpers (parametric, expression-driven).

These helpers mirror the patterns proven in `connectx8_housing_v8.py` and
`build_vsvj1760.py`. They keep all geometry expression-bound to a
`Spreadsheet::Sheet` named ``Params`` so the user can tweak dimensions in
FreeCAD and press ``Ctrl+Shift+R`` to regenerate.

Important: the value ``0`` for a `DistanceX`/`DistanceY` constraint
degenerates the Sketcher solver -- use ``0.001`` instead. These helpers
substitute ``0.001`` for any near-zero seed value.
"""

from __future__ import annotations

import FreeCAD
import Part
import Sketcher


def add_rect_centered_sketch(sketch, w_val, h_val, w_expr, h_expr):
    """Add a rectangle centered on the sketch origin.

    All four corners are bound via DistanceX/DistanceY constraints whose
    values are spreadsheet expressions ``±w_expr/2`` and ``±h_expr/2``.

    Args:
        sketch:   the ``Sketcher::SketchObject`` to add geometry to.
        w_val:    numeric width seed (mm).
        h_val:    numeric height seed (mm).
        w_expr:   spreadsheet expression string for the width (e.g.
                  ``"Params.body_x"``).
        h_expr:   spreadsheet expression string for the height.

    Returns:
        list of 4 geometry indices (the line segments forming the rectangle).
    """
    hx, hy = w_val / 2.0, h_val / 2.0
    pts = [
        FreeCAD.Vector(-hx, -hy, 0),
        FreeCAD.Vector( hx, -hy, 0),
        FreeCAD.Vector( hx,  hy, 0),
        FreeCAD.Vector(-hx,  hy, 0),
    ]
    x_exprs = [f"-({w_expr}) / 2", f"({w_expr}) / 2",
               f"({w_expr}) / 2",  f"-({w_expr}) / 2"]
    y_exprs = [f"-({h_expr}) / 2", f"-({h_expr}) / 2",
               f"({h_expr}) / 2",  f"({h_expr}) / 2"]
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
        vx = pts[i].x if abs(pts[i].x) > 0.001 else 0.001
        vy = pts[i].y if abs(pts[i].y) > 0.001 else 0.001
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceX', -1, 1, geos[i], 1, vx))
        sketch.setExpression(f'Constraints[{ci}]', x_exprs[i])
        ci = sketch.addConstraint(
            Sketcher.Constraint('DistanceY', -1, 1, geos[i], 1, vy))
        sketch.setExpression(f'Constraints[{ci}]', y_exprs[i])
    return geos


def add_circle_with_expr(sketch, cx_val, cy_val, r_val,
                         cx_expr, cy_expr, r_expr):
    """Add a circle with center X/Y and radius bound to expressions.

    Returns the geometry index of the added circle.
    """
    g = sketch.addGeometry(Part.Circle(
        FreeCAD.Vector(cx_val, cy_val, 0),
        FreeCAD.Vector(0, 0, 1),
        r_val), False)
    ci = sketch.addConstraint(
        Sketcher.Constraint('DistanceX', -1, 1, g, 3,
                             cx_val if abs(cx_val) > 0.001 else 0.001))
    sketch.setExpression(f'Constraints[{ci}]', cx_expr)
    ci = sketch.addConstraint(
        Sketcher.Constraint('DistanceY', -1, 1, g, 3,
                             cy_val if abs(cy_val) > 0.001 else 0.001))
    sketch.setExpression(f'Constraints[{ci}]', cy_expr)
    ci = sketch.addConstraint(Sketcher.Constraint('Radius', g, r_val))
    sketch.setExpression(f'Constraints[{ci}]', r_expr)
    return g


def add_param_spline_profile(sketch, seed_points, pole_expr, *, closed=True):
    """Add a FULLY-CONSTRAINED, GUI-EDITABLE, spreadsheet-PARAMETRIC B-spline.

    This is the human-editable way to author a freeform profile (an airfoil,
    a board outline, a streamlined pod silhouette) in FreeCAD:

    * The curve is a real ``Part.BSplineCurve`` *in the sketch* -- the user
      can open the Sketcher and drag it.
    * ``exposeInternalGeometry`` turns its control poles into real
      construction points/circles, so every pole is individually visible
      and draggable in the GUI.
    * Each pole centre is pinned with ``DistanceX`` / ``DistanceY``
      constraints whose VALUES are spreadsheet **expressions** (via
      ``pole_expr``), so editing a ``Params`` cell + Ctrl+Shift+R regenerates
      the profile. The sketch comes out ``FullyConstrained`` -- the FreeCAD
      gold standard -- instead of a pile of inert, Python-baked coordinates.

    Args:
        sketch:      the ``Sketcher::SketchObject`` to author into (empty).
        seed_points: list of (x, y) at a reference scale -- the initial pole
                     layout. These are immediately replaced by the
                     expression-bound constraints, so they only seed the
                     solver (use the nominal-size profile).
        pole_expr:   callable ``(cx, cy) -> (x_expr, y_expr)`` returning the
                     spreadsheet expression strings for a realised pole whose
                     seed centre is at (cx, cy). Typically scales by a chord /
                     width / length alias, e.g.
                     ``lambda cx, cy: (f"Params.chord*{cx/C0:.6f}",
                                       f"Params.chord*{cy/C0:.6f}")``.
        closed:      if True, the seed loop is closed (first point appended).

    Returns:
        the GeoId of the B-spline edge (the profile wire used by Pad/Loft).
    """
    doc = sketch.Document
    pts = [FreeCAD.Vector(x, y, 0) for (x, y) in seed_points]
    if closed and (pts[0] - pts[-1]).Length > 1e-6:
        pts = pts + [pts[0]]
    bs = Part.BSplineCurve()
    bs.interpolate(pts, PeriodicFlag=False)
    gid = sketch.addGeometry(bs, False)
    doc.recompute()

    n_before = sketch.GeometryCount
    sketch.exposeInternalGeometry(gid)
    doc.recompute()
    n_after = sketch.GeometryCount

    # The exposed pole geometry is construction CIRCLES (centres = poles);
    # knots come out as construction POINTS. Pin every pole centre.
    for g in range(n_before, n_after):
        geo = sketch.Geometry[g]
        if geo.TypeId != "Part::GeomCircle":
            continue
        c = geo.Center
        x_expr, y_expr = pole_expr(c.x, c.y)
        ci = sketch.addConstraint(Sketcher.Constraint(
            'DistanceX', -1, 1, g, 3, c.x if abs(c.x) > 1e-3 else 1e-3))
        sketch.setExpression(f'Constraints[{ci}]', x_expr)
        ci = sketch.addConstraint(Sketcher.Constraint(
            'DistanceY', -1, 1, g, 3, c.y if abs(c.y) > 1e-3 else 1e-3))
        sketch.setExpression(f'Constraints[{ci}]', y_expr)
    doc.recompute()
    return gid


# ======================================================================
#  Expression-bound assembly placement (recompute-safe)
# ======================================================================
def set_param_row(ss, alias, value, desc=""):
    """Idempotently create or update a ``Params`` row addressed by ALIAS.

    Use this for a DERIVED placement value that must still be tabulated +
    GUI-editable -- e.g. a wing's chord-line Z that is *measured* from the
    built solid, or a stack-up offset computed from a measured part. The
    value lands in the spreadsheet (so a human sees it and can override
    it), and the feature/placement is then bound to the alias rather than
    to an inert Python float.

    Scans column A for ``alias``: updates B in place if found, else
    appends to the first empty row and sets the alias on column B.
    Returns ``alias``.
    """
    rr = 2
    while rr <= 2000:
        try:
            cur = ss.get(f"A{rr}")
        except Exception:
            cur = None
        if cur == alias:
            ss.set(f"B{rr}", str(value))
            return alias
        if cur in (None, ""):
            ss.set(f"A{rr}", alias)
            ss.set(f"B{rr}", str(value))
            if desc:
                ss.set(f"C{rr}", desc)
            ss.setAlias(f"B{rr}", alias)
            return alias
        rr += 1
    raise RuntimeError(f"Params sheet full (>2000 rows); alias {alias!r} "
                       f"could not be placed")


def bind_placement(obj, ss, axis_exprs, *, seeds=None, doc=None):
    """Expression-bind ``obj.Placement.Base.{x,y,z}`` to ``Params`` in a
    recompute-SAFE order.

    Order matters: binding a placement to a freshly-written derived alias
    BEFORE the spreadsheet has recomputed (or before the body's own
    datum/tip planes have settled) can race the recompute and invalidate
    those planes (this bit the hydrofoil wings). The safe order this helper
    enforces is:

        1. Seed ``obj.Placement.Base`` with numeric values (rotation kept).
        2. ``ss.recompute()`` -- so any derived alias just written by
           ``set_param_row`` resolves to a number.
        3. ``setExpression`` each requested axis.
        4. ``doc.recompute()`` ONCE.

    Args:
        obj:        object to place (Body / Part::Feature / App::Link).
        ss:         the ``Params`` ``Spreadsheet::Sheet``.
        axis_exprs: dict ``{"x"|"y"|"z": "Params.alias" | expr}``. Omitted
                    or ``None`` axes are left untouched (their numeric seed
                    stands -- keep them 0 so the params_bound check, which
                    only flags NON-zero unbound axes, stays green).
        seeds:      optional ``{"x"|"y"|"z": float}`` numeric seed; defaults
                    to the object's current ``Placement.Base``. The seed
                    only nudges the solver; the expression overwrites it.
        doc:        document to recompute (defaults to ``obj.Document``).

    Returns ``obj``.
    """
    doc = doc or obj.Document
    base = obj.Placement.Base
    seeds = seeds or {}
    sx = seeds.get("x", base.x)
    sy = seeds.get("y", base.y)
    sz = seeds.get("z", base.z)
    obj.Placement = FreeCAD.Placement(
        FreeCAD.Vector(sx, sy, sz), obj.Placement.Rotation)
    ss.recompute()
    for ax in ("x", "y", "z"):
        expr = axis_exprs.get(ax)
        if expr:
            obj.setExpression(f"Placement.Base.{ax}", expr)
    doc.recompute()
    return obj


def seat_measured_body(body, ss, *, target, derived_alias, axis="z",
                       ref="max", derived_desc="", base_exprs=None,
                       base_seeds=None, doc=None):
    """Seat a just-built body so its MEASURED reference extreme lands at a
    world ``target`` coordinate, recording the derived offset in ``Params``
    and binding the placement in the recompute-safe order above.

    This is the canonical "place a part against a measured surface" recipe
    (e.g. seat a wing's top tangent to a lofted pod's measured underside):
    the body MUST already be built at identity placement and recomputed, so
    its current bbox is meaningful. The derived offset is written to
    ``Params.<derived_alias>`` (tabulated + GUI-editable) and the seated
    axis is bound to it -- so the layout still regenerates from the
    spreadsheet, yet honours the as-built geometry.

    Args:
        body:          the ``PartDesign::Body`` to seat (built at identity).
        ss:            the ``Params`` sheet.
        target:        world coordinate the reference extreme should land on.
        derived_alias: ``Params`` alias to hold the derived offset.
        axis:          ``"x"|"y"|"z"`` -- the axis to seat along (default z).
        ref:           ``"max"|"min"`` -- which bbox extreme to seat.
        derived_desc:  description for the new Params row.
        base_exprs:    dict of the OTHER axes -> expression to bind
                       (e.g. ``{"y": "Params.front_le_y"}``).
        base_seeds:    dict of the OTHER axes -> numeric seed.
        doc:           document (defaults to ``body.Document``).

    Returns the body's world ``BoundBox`` AFTER seating (so the caller can
    read the final extents, e.g. to seat a fastener on the new surface).
    """
    doc = doc or body.Document
    bb = body.Shape.BoundBox
    ref_val = getattr(bb, f"{axis.upper()}{'Max' if ref == 'max' else 'Min'}")
    offset = target - ref_val
    set_param_row(ss, derived_alias, offset, derived_desc)
    ss.recompute()

    base_exprs = dict(base_exprs or {})
    base_seeds = dict(base_seeds or {})
    base_exprs[axis] = f"Params.{derived_alias}"
    base_seeds[axis] = offset
    bind_placement(body, ss, base_exprs, seeds=base_seeds, doc=doc)
    return body.Shape.BoundBox

