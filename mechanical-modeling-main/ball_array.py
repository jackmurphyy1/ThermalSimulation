"""BGA ball-field generators -- a single helper shared by package builders.

Two backends are supported and selectable at build time:

* ``"compound"`` -- a ``Part::Feature`` whose Shape is a ``Part.Compound``
  of N truncated spheres. Fast to render, but the .FCStd file embeds N
  baked solids (file size grows linearly).

* ``"link"`` -- a single prototype ``Part::Feature`` plus an ``App::Link``
  with ``ElementCount = N`` and ``PlacementList = [...]``. The geometry
  is stored *once* and the GUI replicates it at draw time. Much smaller
  on disk, GUI-parametric (the user can change ElementCount or any
  placement), and full PartDesign integrations later (e.g. assembly
  attachments) all observe the array.

Both backends produce one selectable top-level object whose Name matches
``feature_name`` (default ``BgaBalls``). The link variant additionally
keeps the prototype object around (named ``feature_name + "_Proto"``),
hidden by default via :mod:`fcstd_visibility`.

Usage::

    from ball_array import build_ball_field
    feat = build_ball_field(
        doc, mode="link",
        nx=42, ny=42, pitch=0.92,
        radius=0.30, truncation=0.10,
        excluded={(0,0), (0,41), (41,0), (41,41)},
        feature_name="BgaBalls",
    )
"""

from __future__ import annotations

from typing import Iterable, Tuple, Optional

import FreeCAD
import Part


def _make_truncated_sphere(radius: float, truncation: float) -> Part.Shape:
    """Truncated sphere: a sphere of ``radius`` with a horizontal flat
    contact patch on the TOP, removing the top ``truncation`` mm. The
    resulting solid is positioned so its bottom apex sits at z=0; callers
    typically translate by -(radius - truncation) to put the *equator* at
    z=0 when ``ball_cz = -(R - trunc)`` semantics are expected.
    """
    prototype = Part.makeSphere(radius)
    cutter = Part.makeBox(
        3 * radius, 3 * radius, radius,
        FreeCAD.Vector(-1.5 * radius, -1.5 * radius, radius - truncation),
    )
    return prototype.cut(cutter)


def _grid_placements(
    nx: int, ny: int, pitch: float, ball_cz: float,
    excluded: Optional[Iterable[Tuple[int, int]]],
) -> list[FreeCAD.Placement]:
    """Build a centered nx x ny grid of placements with the requested
    cells removed."""
    excluded_set = set(excluded or ())
    fx0 = -((nx - 1) * pitch) / 2.0
    fy0 = -((ny - 1) * pitch) / 2.0
    pls: list[FreeCAD.Placement] = []
    for iy in range(ny):
        for ix in range(nx):
            if (ix, iy) in excluded_set:
                continue
            p = FreeCAD.Placement()
            p.Base = FreeCAD.Vector(
                fx0 + ix * pitch, fy0 + iy * pitch, ball_cz,
            )
            pls.append(p)
    return pls


def build_ball_field(
    doc,
    *,
    mode: str = "compound",
    nx: int,
    ny: int,
    pitch: float,
    radius: float,
    truncation: float,
    excluded: Optional[Iterable[Tuple[int, int]]] = None,
    feature_name: str = "BgaBalls",
) -> Tuple[object, Optional[object]]:
    """Build a BGA ball field. Returns ``(main_feature, prototype_or_None)``.

    ``main_feature`` is what callers should color / make visible. For
    ``mode="link"`` the prototype Part::Feature is returned as the
    second element so the caller can mark it hidden (or feed it to
    :func:`fcstd_visibility.build_default_visibility` which already
    hides intermediate sketches/datums).
    """
    ball_cz = -(radius - truncation)
    placements = _grid_placements(nx, ny, pitch, ball_cz, excluded)

    if mode == "compound":
        truncated = _make_truncated_sphere(radius, truncation)
        spheres = []
        for p in placements:
            s = truncated.copy()
            s.translate(p.Base)
            spheres.append(s)
        feat = doc.addObject("Part::Feature", feature_name)
        feat.Shape = Part.makeCompound(spheres)
        doc.recompute()
        return feat, None

    if mode == "link":
        truncated = _make_truncated_sphere(radius, truncation)
        proto = doc.addObject("Part::Feature", feature_name + "_Proto")
        proto.Shape = truncated
        doc.recompute()

        link = doc.addObject("App::Link", feature_name)
        link.LinkedObject = proto
        # Single shape replicated by the GUI / link mechanism -- this is
        # what keeps the file tiny. ShowElement=True would expose each
        # array element as a sub-object (useful for individual selection
        # in the GUI, but bloats the tree to N entries).
        link.ShowElement = False
        link.ElementCount = len(placements)
        link.PlacementList = placements
        doc.recompute()
        # Hide the prototype since the link is what should render.
        proto.Visibility = False
        return link, proto

    raise ValueError(f"Unknown ball field mode: {mode!r}")

