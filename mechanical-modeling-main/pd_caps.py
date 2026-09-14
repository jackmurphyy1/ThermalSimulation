"""PartDesign-native decoupling-cap rows.

Replaces the older "Part::Compound of N boxes" trick with a real
PartDesign tree (one Body per side, with a Sketch+Pad prototype plus
one PartDesign::LinearPattern per row). The result is fully editable
in the GUI: users can adjust pitch / count / cap size from the
spreadsheet, and the changes propagate through the pattern.

Why this design (and not "one mega-body with everything"):

* **OCCT scales 1D LinearPatterns well** but **2D nested patterns
  silently fail** (returns 0 solids). So we use *one row = one
  LinearPattern*; nesting is what killed our earlier BGA attempt.
* Up to ~100 occurrences per row recomputes in well under a second.
  For huge fields (BGA-class), use ``ball_array.build_ball_field``
  with ``mode="link"`` instead.
* One Body per cap-band side (top/bottom/left/right) keeps the Tip
  semantics clean: each side has exactly one solid you can color and
  toggle.

Public entry point::

    from pd_caps import build_pd_cap_rows
    caps = build_pd_cap_rows(
        doc, name_prefix="DecouplingCaps",
        sub_z=0.30,
        cap_x=1.0, cap_y=0.5, cap_z=0.5,
        rows=[
            # one dict per band
            dict(side="top",    along="x", n=20, pitch=1.30, center_off=12.4),
            dict(side="bottom", along="x", n=20, pitch=1.30, center_off=12.4),
            dict(side="right",  along="y", n=20, pitch=1.30, center_off=12.4),
            dict(side="left",   along="y", n=20, pitch=1.30, center_off=12.4),
        ],
        params_alias_prefix="cap_",   # spreadsheet hookup, optional
    )

Returns a list of the created PartDesign::Body objects (one per row).
"""

from __future__ import annotations

from typing import List, Sequence, Dict, Any

import FreeCAD
import Part
import Sketcher


# ----------------------------------------------------------------------
#  Origin axis helpers
# ----------------------------------------------------------------------
# NOTE on OriginFeatures indexing: empirically (FreeCAD 1.1.1) the order
# is [X_Axis, Y_Axis, Z_Axis, XY_Plane, XZ_Plane, YZ_Plane, Origin].
# Older AGENTS.md prose claimed [Origin, X, Y, XY, ...] which is WRONG
# and caused this module to pattern along Z by mistake. Match by Name
# prefix because FreeCAD suffixes duplicates with 001/002/... when
# multiple bodies live in the same document.
def _origin_axis(body, name: str):
    """Return the body.Origin axis (App::Line) matching ``name``
    ('X_Axis' | 'Y_Axis' | 'Z_Axis'). Tolerates auto-suffixed names
    such as 'X_Axis001' that appear when multiple Bodies coexist."""
    for f in body.Origin.OriginFeatures:
        if f.Name == name or f.Name.startswith(name):
            return f
    raise RuntimeError(
        f"Body {body.Name} has no Origin axis named {name!r}; "
        f"available: {[f.Name for f in body.Origin.OriginFeatures]}"
    )


def _origin_xy_plane(body):
    """Return the body's XY datum plane (App::Plane)."""
    for f in body.Origin.OriginFeatures:
        if f.Name == "XY_Plane" or f.Name.startswith("XY_Plane"):
            return f
    raise RuntimeError(f"Body {body.Name} has no XY_Plane")


def _make_rect_sketch(body, name: str, cx: float, cy: float,
                      lx: float, ly: float) -> "Sketcher.SketchObject":
    """Add a 4-line centered rectangle sketch on the body's XY plane,
    centered at (cx, cy) with given size. No expression links here --
    the caller binds them via setExpression() if desired.
    """
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    hx, hy = lx / 2.0, ly / 2.0
    pts = [
        FreeCAD.Vector(cx - hx, cy - hy, 0),
        FreeCAD.Vector(cx + hx, cy - hy, 0),
        FreeCAD.Vector(cx + hx, cy + hy, 0),
        FreeCAD.Vector(cx - hx, cy + hy, 0),
    ]
    for i in range(4):
        sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]), False)
    # Endpoint coincidences (4 vertices, modelled as Coincident pairs)
    for i in range(4):
        sk.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
    # Two horizontal + two vertical to make it actually rectangular
    sk.addConstraint(Sketcher.Constraint("Horizontal", 0))
    sk.addConstraint(Sketcher.Constraint("Horizontal", 2))
    sk.addConstraint(Sketcher.Constraint("Vertical", 1))
    sk.addConstraint(Sketcher.Constraint("Vertical", 3))
    return sk


def build_pd_cap_rows(
    doc,
    *,
    name_prefix: str = "DecouplingCaps",
    sub_z: float,
    cap_x: float,
    cap_y: float,
    cap_z: float,
    rows: Sequence[Dict[str, Any]],
) -> List[object]:
    """Build PartDesign-native rows of decoupling caps.

    Each ``rows`` entry is a dict with:
      * ``side`` -- label suffix ("top"/"bottom"/"left"/"right")
      * ``along`` -- "x" or "y": axis the row extends along
      * ``n`` -- count of caps in the row (>= 1)
      * ``pitch`` -- center-to-center distance (mm)
      * ``center_off`` -- perpendicular offset from origin (mm). For
        ``along="x"`` this is the Y-coordinate of the row center; for
        ``along="y"`` it is the X-coordinate. Sign matters.

    Returns the list of created `PartDesign::Body` objects (one per row).
    Each body is positioned with `Placement.Base.z = sub_z` so the caps
    sit on top of the substrate.
    """
    bodies: List[object] = []

    for ri, row in enumerate(rows):
        side    = str(row["side"])
        along   = str(row["along"])
        n       = int(row["n"])
        pitch   = float(row["pitch"])
        cofs    = float(row["center_off"])
        if n <= 0:
            continue

        body = doc.addObject(
            "PartDesign::Body", f"{name_prefix}_{side}",
        )
        body.Placement.Base = FreeCAD.Vector(0, 0, sub_z)
        bodies.append(body)

        # Position of the *first* cap in the row. We center the whole row
        # on origin along the row axis.
        first_offset = -((n - 1) / 2.0) * pitch
        if along == "x":
            # Long axis = X. cap_x runs along the row.
            lx, ly = cap_x, cap_y
            cx0, cy0 = first_offset, cofs
            axis_name = "X_Axis"
        elif along == "y":
            # Long axis = Y. cap_y runs along the row (after rotating
            # the cap footprint 90 deg so its long side aligns with Y).
            lx, ly = cap_y, cap_x
            cx0, cy0 = cofs, first_offset
            axis_name = "Y_Axis"
        else:
            raise ValueError(f"row[{ri}].along must be 'x' or 'y', got {along!r}")

        # Sketch + Pad: ONE cap at the first position
        sk = _make_rect_sketch(
            body, f"Sk_Cap_{side}", cx0, cy0, lx, ly,
        )
        doc.recompute()

        pad = body.newObject("PartDesign::Pad", f"Pad_Cap_{side}")
        pad.Profile = sk
        pad.Length = cap_z
        doc.recompute()

        # LinearPattern along the row to produce the remaining n-1 caps.
        # NOTE: PartDesign LinearPattern with Occurrences = 1 is a no-op,
        # so skip the pattern in the single-cap edge case.
        if n > 1:
            lp = body.newObject("PartDesign::LinearPattern", f"LP_Cap_{side}")
            lp.Originals = [pad]
            # Sub-element token MUST be "" for App::Line axis objects --
            # passing "H_Axis"/"V_Axis" (the Sketcher tokens) silently
            # picks the wrong axis. Verified against FreeCAD's own
            # PartDesignTests/TestLinearPattern.py.
            lp.Direction = (_origin_axis(body, axis_name), [""])
            lp.Length = (n - 1) * pitch
            lp.Occurrences = n
            # Explicitly mark the LP as the Body's Tip. Without this the
            # body's "rendered" shape stays at the Pad (one cap) and the
            # remaining n-1 patterned solids never appear in the viewer
            # -- even though lp.Shape contains them.
            body.Tip = lp
            doc.recompute()

    return bodies


# ---------------------------------------------------------------
#  Quad cap-ring helper (top/bottom/left/right around a rect die)
# ---------------------------------------------------------------
def cap_ring_rows(
    *,
    half_die_x: float,
    half_die_y: float,
    cap_y: float,
    cap_gap: float,
    cap_pitch: float,
    die_count_x: int,
    die_count_y: int,
) -> List[Dict[str, Any]]:
    """Generate a ``rows=[...]`` payload for a rectangular die surrounded
    by 4 cap rows -- top + bottom (length axis = X) and left + right
    (length axis = Y). The caller passes the result to
    :func:`build_pd_cap_rows`.
    """
    off = cap_gap + cap_y / 2.0   # perpendicular distance from die edge to row center
    return [
        {"side": "top",    "along": "x", "n": die_count_x,
         "pitch": cap_pitch, "center_off":  half_die_y + off},
        {"side": "bottom", "along": "x", "n": die_count_x,
         "pitch": cap_pitch, "center_off": -(half_die_y + off)},
        {"side": "right",  "along": "y", "n": die_count_y,
         "pitch": cap_pitch, "center_off":  half_die_x + off},
        {"side": "left",   "along": "y", "n": die_count_y,
         "pitch": cap_pitch, "center_off": -(half_die_x + off)},
    ]

