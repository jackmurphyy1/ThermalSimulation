"""DXF logo importer for FreeCAD parametric models.

Reads a 2D DXF (SPLINE, LWPOLYLINE, LINE, ARC, CIRCLE) using `ezdxf` and
returns a single `Part.Shape` in the XY plane. Does not depend on FreeCAD's
Draft / Qt module so it works in a headless Python venv.

The shape is returned at the DXF's native coordinates. Apply your own
scaling/translation via `Part.Shape.transformShape()` afterwards.
"""

from __future__ import annotations

import math
from typing import List

import ezdxf
import FreeCAD
import Part


def _dedup_wires(wires: List[Part.Wire]) -> List[Part.Wire]:
    """Drop coincident/duplicate closed wires (double-traced glyphs).

    Vector logos exported from Illustrator/CorelDraw frequently store a glyph
    twice (e.g. the two ``I`` bars of "INSTINCT" in ``AMDInstinct.dxf`` are
    exact duplicate rectangles). With an even-odd / nesting fill rule a
    coincident duplicate cancels its twin (each "contains" the other -> both
    flip to a hole) and the glyph vanishes, rendering as a hollow outline.

    We match duplicates by **geometric footprint** -- bounding-box centre AND
    size -- NOT by polygonal area. A re-exported SVG can double-trace a curved
    glyph (the "S"/"C" of "INSTINCT" in ``AMDInstinct.svg``) with slightly
    different point sampling, so the two copies have *different* areas but the
    SAME bounding box; the old area-keyed signature missed them and the
    even-odd rule then cancelled those letters out entirely (they disappeared
    from the render). Two distinct glyphs in a wordmark never share a bbox
    centre (they sit at different X), and a glyph never shares both centre AND
    size with its own counter (the counter is smaller), so footprint matching
    is safe -- and it catches the slightly-mismatched double-traces too.
    """
    kept: List[tuple] = []     # (cx, cy, sx, sy) of wires already accepted
    out: List[Part.Wire] = []
    for w in wires:
        bb = w.BoundBox
        cx, cy = (bb.XMin + bb.XMax) / 2.0, (bb.YMin + bb.YMax) / 2.0
        sx, sy = bb.XLength, bb.YLength
        # Relative tolerance: double-traces are geometrically near-identical;
        # ~2% of the glyph size is far smaller than inter-letter spacing.
        tol = 0.02 * max(sx, sy, 1.0)
        if any(abs(cx - ocx) <= tol and abs(cy - ocy) <= tol
               and abs(sx - osx) <= tol and abs(sy - osy) <= tol
               for (ocx, ocy, osx, osy) in kept):
            continue
        kept.append((cx, cy, sx, sy))
        out.append(w)
    return out


def _wire_material_point(wire: Part.Wire, face: Part.Face) -> "FreeCAD.Vector":
    """Return a point guaranteed to lie inside ``wire``'s *filled material*.

    This is the key to robust hole detection. ``face.CenterOfMass`` is NOT
    safe: for a glyph with a counter (e.g. "A", "D") the centroid can land
    *inside the counter* (i.e. outside the material), and for a thin stroke
    letter the centroid can land in the surrounding whitespace. Either makes
    the subsequent containment test classify the glyph's nesting depth wrong
    (a solid letter flips to "hole" and renders as a solid block, or a
    counter is never detected).

    Instead we walk the wire's edges, step a small epsilon along the inward
    2D normal at an edge midpoint, and accept the first offset point that is
    actually inside the wire's own face. The epsilon is shrunk progressively
    so it works for thin strokes too. CenterOfMass is only a last resort.
    """
    bb = wire.BoundBox
    base = max(min(bb.XLength or 1.0, bb.YLength or 1.0), 1e-6)
    edges = wire.Edges
    for frac in (0.02, 0.01, 0.005, 0.002, 0.001):
        eps = base * frac
        for e in edges:
            try:
                tm = 0.5 * (e.FirstParameter + e.LastParameter)
                p = e.valueAt(tm)
                tan = e.tangentAt(tm)
            except Exception:
                continue
            nx, ny = -tan.y, tan.x
            L = math.hypot(nx, ny)
            if L < 1e-12:
                continue
            nx, ny = nx / L, ny / L
            for s in (eps, -eps):
                cand = FreeCAD.Vector(p.x + s * nx, p.y + s * ny, 0.0)
                try:
                    if face.isInside(cand, 1e-6, True):
                        return cand
                except Exception:
                    continue
    return face.CenterOfMass


def _safe_face(args) -> Part.Face:
    """Build a planar ``Part.Face`` and repair it if OCCT marks it invalid.

    Some logo glyphs are stored as a single closed B-spline whose control
    polygon produces a face OCCT flags as invalid (tiny self-overlaps near
    sharp corners). An invalid face poisons the whole compound: extruding it
    yields an *invalid solid*, and using that invalid solid as a Part::Cut /
    Part::Fuse tool produces broken faces that look wrong once the model is
    exported to STEP and re-imported elsewhere (e.g. SolidWorks).

    ``Face.fix()`` (ShapeFix_Face under the hood) re-sews the wire and snaps
    out the micro-defects, turning it back into a valid face. We only invoke
    it when needed so valid faces are untouched.

    ``args`` is either a single ``Part.Wire`` or ``[outer_wire, *hole_wires]``.
    """
    f = Part.Face(args)
    if f.isValid():
        return f
    # The face is OCCT-"invalid". This happens routinely for glyph wires
    # (closed B-splines with tiny self-overlaps near sharp corners) even
    # though they tessellate and render perfectly. ``ShapeFix_Face`` repairs
    # genuine micro-defects -- but on a CONCAVE glyph ("S", "N", an "A"
    # counter, a thin stroke) it "heals" the concavity by filling it into the
    # bounding block, which is just wrong. So we only ACCEPT the repair when
    # it leaves the area essentially unchanged; otherwise we keep the
    # correctly-shaped (if technically-invalid) face -- it still extrudes and
    # renders correctly.
    area_before = f.Area
    try:
        g = f.copy()
        g.fix(1e-5, 1e-5, 1e-4)
        if g.isValid() and g.Area <= area_before * 1.05 + 1e-6:
            return g
    except Exception as exc:  # pragma: no cover - defensive
        FreeCAD.Console.PrintWarning(f"[dxf_logo] face fix failed: {exc}\n")
    return f


def _resolved_contour_face(wire: Part.Wire) -> Part.Face:
    """Return a *valid* filled face for one closed glyph contour.

    Many vector-logo glyphs are stored as a single closed path that
    **self-intersects** (the outline crosses itself) or is **double-traced**
    (the boundary is drawn twice, overlapping). ``Part.Face`` of such a wire
    still tessellates/renders as the correct glyph, but OCCT flags it invalid,
    so extruding it yields an *invalid solid* that breaks Part::Cut / STEP.

    We resolve that by splitting the wire's edges at their mutual
    intersections (a self general-fuse), re-sorting the pieces into simple
    closed loops, and rebuilding the face with the even-odd
    ``FaceMakerBullseye`` rule. That collapses a doubled trace back to the
    single true contour and turns a self-intersection into clean nested loops
    -- a valid face with the correct shape. Falls back to the direct (valid)
    face when no resolution is needed or possible.
    """
    f = Part.Face(wire)
    if f.isValid():
        return f
    try:
        edges = wire.Edges
        fused = (edges[0].generalFuse(edges[1:])[0] if len(edges) > 1
                 else edges[0].generalFuse([])[0])
        loops = Part.sortEdges(fused.Edges)
        sub = []
        for loop in loops:
            try:
                sw = Part.Wire(loop)
                if sw.isClosed():
                    sub.append(sw)
            except Exception:
                continue
        if sub:
            nf = Part.makeFace(sub, "Part::FaceMakerBullseye")
            if nf.isValid():
                return nf
    except Exception as exc:  # pragma: no cover - defensive
        FreeCAD.Console.PrintWarning(
            f"[dxf_logo] contour resolution failed: {exc}\n")
    # Last resort: the correctly-shaped (if invalid) face. Still renders.
    return f


def _spline_to_edge(spline) -> Part.Edge | None:
    """Convert an ezdxf SPLINE entity to a Part.Edge (B-spline).

    Note on closed/periodic: DXF's SPLINE `closed` flag merely means the
    first and last control points coincide (the curve forms a loop in
    space). It does NOT mean the NURBS basis is periodic. AutoCAD-style
    DXFs store clamped (non-periodic) knot vectors with
    `nKnots == nCP + degree + 1`, so we always build with `periodic=False`.
    """
    try:
        control_points = [
            FreeCAD.Vector(p[0], p[1], 0) for p in spline.control_points
        ]
        knots = list(spline.knots)
        degree = spline.dxf.degree
        weights = list(spline.weights) if spline.weights else [1.0] * len(control_points)
        # Collapse repeated knots into (distinct, multiplicities)
        distinct_knots: List[float] = []
        mults: List[int] = []
        for k in knots:
            if distinct_knots and abs(k - distinct_knots[-1]) < 1e-9:
                mults[-1] += 1
            else:
                distinct_knots.append(k)
                mults.append(1)

        bs = Part.BSplineCurve()
        bs.buildFromPolesMultsKnots(
            poles=control_points,
            mults=mults,
            knots=distinct_knots,
            periodic=False,   # DXF splines are clamped, not periodic
            degree=degree,
            weights=weights,
        )
        return bs.toShape()
    except Exception as exc:
        FreeCAD.Console.PrintWarning(f"[dxf_logo] spline skipped: {exc}\n")
        return None


def _lwpolyline_to_edges(poly) -> List[Part.Edge]:
    """Convert an LWPOLYLINE to a list of line/arc edges."""
    edges: List[Part.Edge] = []
    pts = list(poly.get_points("xyb"))  # x, y, bulge
    if not pts:
        return edges
    n = len(pts)
    closed = poly.closed
    iter_range = range(n) if closed else range(n - 1)
    for i in iter_range:
        x0, y0, bulge = pts[i]
        x1, y1, _ = pts[(i + 1) % n]
        p0 = FreeCAD.Vector(x0, y0, 0)
        p1 = FreeCAD.Vector(x1, y1, 0)
        if abs(bulge) < 1e-12:
            edges.append(Part.Edge(Part.LineSegment(p0, p1)))
        else:
            # Arc with given bulge factor
            # bulge = tan(theta/4) where theta is included angle
            theta = 4.0 * math.atan(bulge)
            chord = p1.sub(p0)
            chord_len = chord.Length
            if chord_len < 1e-12:
                continue
            sagitta = (bulge * chord_len) / 2.0
            # Midpoint of chord, perpendicular offset by sagitta
            mid = FreeCAD.Vector((x0 + x1) / 2, (y0 + y1) / 2, 0)
            # Perpendicular to chord (rotate 90 CCW)
            perp = FreeCAD.Vector(-chord.y, chord.x, 0).normalize()
            mid_arc = mid.add(perp.multiply(sagitta))
            edges.append(Part.Edge(Part.Arc(p0, mid_arc, p1)))
    return edges


def _entity_to_shapes(entity) -> List[Part.Shape]:
    """Convert a single DXF entity to a list of Part shapes.

    Returns an empty list if the entity type is not supported.
    INSERT entities are NOT handled here -- the caller should expand
    them via `ezdxf.entities.Insert.virtual_entities()` first.
    """
    out: List[Part.Shape] = []
    t = entity.dxftype()
    if t == "SPLINE":
        e = _spline_to_edge(entity)
        if e is not None:
            out.append(e)
    elif t == "LWPOLYLINE":
        out.extend(_lwpolyline_to_edges(entity))
    elif t == "POLYLINE":
        # 2D POLYLINE (older DXF; LWPOLYLINE replaced this)
        # Use ezdxf's built-in vertices iterator and emit line segments.
        verts = [(v.dxf.location.x, v.dxf.location.y) for v in entity.vertices]
        if len(verts) >= 2:
            iter_range = range(len(verts) if entity.is_closed else len(verts) - 1)
            for i in iter_range:
                x0, y0 = verts[i]
                x1, y1 = verts[(i + 1) % len(verts)]
                out.append(Part.Edge(Part.LineSegment(
                    FreeCAD.Vector(x0, y0, 0),
                    FreeCAD.Vector(x1, y1, 0),
                )))
    elif t == "LINE":
        out.append(Part.Edge(Part.LineSegment(
            FreeCAD.Vector(entity.dxf.start.x, entity.dxf.start.y, 0),
            FreeCAD.Vector(entity.dxf.end.x,   entity.dxf.end.y,   0),
        )))
    elif t == "ARC":
        c = entity.dxf.center
        r = entity.dxf.radius
        a0 = math.radians(entity.dxf.start_angle)
        a1 = math.radians(entity.dxf.end_angle)
        p0 = FreeCAD.Vector(c.x + r * math.cos(a0), c.y + r * math.sin(a0), 0)
        p1 = FreeCAD.Vector(c.x + r * math.cos(a1), c.y + r * math.sin(a1), 0)
        am = (a0 + a1) / 2
        pm = FreeCAD.Vector(c.x + r * math.cos(am), c.y + r * math.sin(am), 0)
        out.append(Part.Edge(Part.Arc(p0, pm, p1)))
    elif t == "CIRCLE":
        c = entity.dxf.center
        r = entity.dxf.radius
        circ = Part.Circle(FreeCAD.Vector(c.x, c.y, 0),
                           FreeCAD.Vector(0, 0, 1), r)
        out.append(circ.toShape())
    elif t == "ELLIPSE":
        # Convert via ezdxf's flattening: sample the ellipse at modest
        # resolution and build a B-spline through the points.
        try:
            pts = [FreeCAD.Vector(p.x, p.y, 0)
                   for p in entity.flattening(distance=0.01)]
            if len(pts) >= 2:
                bs = Part.BSplineCurve()
                bs.interpolate(pts)
                out.append(bs.toShape())
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[dxf_logo] ellipse skipped: {e}\n")
    elif t == "HATCH":
        # We could synthesize the boundary paths into wires, but most
        # logo DXFs encode glyphs as SPLINE/LWPOLYLINE outlines anyway.
        # Skip silently.
        pass
    else:
        FreeCAD.Console.PrintWarning(
            f"[dxf_logo] entity {t} not handled, skipping\n")
    return out


def _expand_inserts(entities):
    """Recursively expand DXF INSERT (block reference) entities into their
    transformed underlying geometry. Yields non-INSERT entities only.
    """
    for e in entities:
        if e.dxftype() == "INSERT":
            try:
                # virtual_entities() applies the block insertion transform
                # (translation, scale, rotation) and returns geometry copies
                # in modelspace coordinates. Nested INSERTs are expanded
                # recursively by this iterator.
                yield from _expand_inserts(e.virtual_entities())
            except Exception as exc:
                FreeCAD.Console.PrintWarning(
                    f"[dxf_logo] INSERT {e.dxf.name!r} could not be "
                    f"expanded: {exc}\n")
        else:
            yield e


def load_dxf_shape(path: str) -> Part.Compound:
    """Load a DXF file and return a Part.Compound of all 2D edges.

    Args:
        path: filesystem path to a DXF file.

    Returns:
        A `Part.Compound` containing every successfully converted edge.

    Supports: SPLINE, LWPOLYLINE, POLYLINE, LINE, ARC, CIRCLE, ELLIPSE.
    INSERT (block reference) entities are recursively expanded into their
    underlying geometry, with the insert's transform (translate / scale /
    rotate) applied.
    """
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    shapes: List[Part.Shape] = []
    for entity in _expand_inserts(msp):
        shapes.extend(_entity_to_shapes(entity))

    if not shapes:
        raise RuntimeError(f"No supported geometry found in {path}")
    return Part.makeCompound(shapes)


def make_logo_faces(path: str) -> Part.Shape:
    """Try to convert a DXF into one or more closed planar faces.

    Logo DXFs typically consist of multiple closed curves whose union
    represents the filled glyph. We:
      1. Collect all edges,
      2. Sort them into closed wires using Part.sortEdges + Part.Wire,
      3. Build faces from each closed wire,
      4. Return Part.makeCompound(faces). The caller can pocket / pad this.
    """
    comp = load_dxf_shape(path)
    edges = comp.Edges
    if not edges:
        raise RuntimeError("Compound contains no edges")

    # Group edges into closed wires
    wires: List[Part.Wire] = []
    try:
        sorted_edges = Part.sortEdges(edges)
        for group in sorted_edges:
            try:
                w = Part.Wire(group)
                if w.isClosed():
                    wires.append(w)
                else:
                    FreeCAD.Console.PrintWarning(
                        f"[dxf_logo] wire of {len(group)} edges is open, "
                        f"length={w.Length:.3f}, skipping for face creation\n")
            except Exception as e:
                FreeCAD.Console.PrintWarning(
                    f"[dxf_logo] could not build wire: {e}\n")
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[dxf_logo] sortEdges failed: {e}\n")

    if not wires:
        FreeCAD.Console.PrintWarning(
            "[dxf_logo] no closed wires found; returning raw edge compound\n")
        return comp

    return build_faces_from_wires(wires)


def build_faces_from_wires(wires: List[Part.Wire]) -> Part.Compound:
    """Turn a list of closed contour wires into filled glyph faces.

    This is the shared core used by BOTH ``dxf_logo.make_logo_faces`` and
    ``svg_logo.make_logo_faces`` -- the hole/counter handling MUST be
    identical regardless of input format, so it lives in one place.

    Build faces using an even-odd nesting rule driven by *true geometric
    containment* (not bounding boxes). For each contour we first build a
    VALID filled face (resolving self-intersecting / double-traced glyph
    outlines -- see ``_resolved_contour_face``). Then, for every contour, we
    find a point guaranteed inside its own material and count how many OTHER
    contour-faces contain that point: an even count means the contour bounds
    solid material (an outer contour / an island), an odd count means it
    bounds a hole (a counter). Each hole is attached to its tightest
    (deepest, then smallest-area) containing solid and removed with a boolean
    ``cut`` -- never by feeding a self-intersecting wire to ``Part.Face``,
    which would re-introduce an invalid face. This correctly renders:
      * filled glyphs whose counter is a separate inner contour ("D", "P",
        "R", "O") -- the counter subpath is cut out,
      * filled glyphs whose counter is part of a single self-bounding
        contour ("A", "M") -- they have no inner wire and stay solid,
      * thin-weight / outline letters (single thin strokes) as themselves,
    is immune to the duplicate-wire cancellation that broke the old
    bounding-box heuristic, and yields VALID solids on extrude (so the
    MI350 / VSVJ1760 logo Cut and STEP export stay clean).
    """
    # Drop coincident duplicates BEFORE classifying holes (see _dedup_wires).
    wires = _dedup_wires(wires)
    try:
        faces = [_resolved_contour_face(w) for w in wires]
        n = len(wires)
        areas = [f.Area for f in faces]
        mpts = [_wire_material_point(wires[i], faces[i]) for i in range(n)]

        parents: List[List[int]] = [[] for _ in range(n)]
        for i in range(n):
            p = mpts[i]
            for j in range(n):
                if i == j:
                    continue
                bb = faces[j].BoundBox
                if not (bb.XMin - 1e-6 <= p.x <= bb.XMax + 1e-6
                        and bb.YMin - 1e-6 <= p.y <= bb.YMax + 1e-6):
                    continue
                try:
                    if faces[j].isInside(p, 1e-6, True):
                        parents[i].append(j)
                except Exception:
                    continue
        depth = [len(parents[i]) for i in range(n)]

        # Even depth -> solid; odd depth -> hole. Attach each hole to its
        # tightest containing solid (greatest depth, then smallest area).
        holes_of = {i: [] for i in range(n) if depth[i] % 2 == 0}
        for h in range(n):
            if depth[h] % 2 == 0 or not parents[h]:
                continue
            best = max(parents[h], key=lambda j: (depth[j], -areas[j]))
            if best in holes_of:
                holes_of[best].append(h)

        final_faces: List[Part.Face] = []
        for s, hs in holes_of.items():
            gf = faces[s]
            if hs:
                try:
                    cutter = (faces[hs[0]] if len(hs) == 1
                              else faces[hs[0]].fuse([faces[k] for k in hs[1:]]))
                    cut = gf.cut(cutter).removeSplitter()
                    if cut.Faces:
                        final_faces.extend(cut.Faces)
                        continue
                except Exception as exc:
                    FreeCAD.Console.PrintWarning(
                        f"[dxf_logo] counter cut failed ({exc}); "
                        "using solid face without counter\n")
            final_faces.append(gf)

        return Part.makeCompound(final_faces)
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[dxf_logo] face building failed: {e}\n")
        return Part.makeCompound([Part.Face(w) for w in wires])

