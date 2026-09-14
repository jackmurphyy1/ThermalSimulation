"""SVG logo importer for FreeCAD parametric models.

Reads a 2D SVG (``<path>`` elements) using only the Python standard library
(``xml.etree``) plus FreeCAD ``Part`` -- no ``svgpathtools`` dependency and,
crucially, no FreeCAD Draft / ``importSVG`` (which pulls Qt/PySide2 and fails
in the headless venv). It returns FreeCAD geometry in the XY plane at the
SVG's native (viewBox) coordinates; apply your own scaling/translation via
``Part.Shape.transformGeometry()`` afterwards, exactly like ``dxf_logo``.

WHY SVG (see AGENTS.md section 6): a vector logo exported to DXF stores its
filled glyphs as ``HATCH`` entities (which ``dxf_logo`` discards) and often
double-traces outlines, so glyph counters (the holes in A / D / R / O) and
the filled-vs-outline intent are lost or ambiguous. SVG has NO hatch concept:
a glyph is EITHER filled (``fill:<color>`` + a ``fill-rule``) OR an outline
(``fill:none`` + ``stroke``), with counters as plain subpaths. That maps 1:1
to "outer contour + holes -> face with holes", and it lets the file ITSELF
declare which rows are filled vs engraved-outline.

This module honours that distinction:

* **filled paths** (``fill`` != ``none``) -> ``make_logo_faces`` returns the
  glyph FACES with counters cut, via the shared
  ``dxf_logo.build_faces_from_wires`` (so DXF and SVG holes behave
  identically). Extrude these for a proud/recessed FILLED wordmark.
* **stroked paths** (``fill:none`` + ``stroke``) -> ``make_stroke_outlines``
  returns thin RIBBON faces following each contour (offset by the SVG
  ``stroke-width``). Extrude these for an engraved/proud OUTLINE wordmark.

``load_svg_logo`` returns both in one pass.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

import FreeCAD
import Part

import dxf_logo  # for build_faces_from_wires (shared hole handling)

Vec = FreeCAD.Vector

# --- SVG path-data tokenizer -------------------------------------------------
# A number: optional sign, int/float, optional exponent. The findall approach
# correctly splits chained decimals like "-11.23.05" into "-11.23" and ".05".
_NUM_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_CMD_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])")


def _nums(s: str) -> List[float]:
    return [float(t) for t in _NUM_RE.findall(s)]


def _tokenize_path(d: str) -> List[Tuple[str, List[float]]]:
    """Split a path ``d`` string into (command, numbers) tuples."""
    out: List[Tuple[str, List[float]]] = []
    parts = _CMD_RE.split(d)
    i = 1
    while i < len(parts):
        cmd = parts[i]
        args = parts[i + 1] if i + 1 < len(parts) else ""
        out.append((cmd, _nums(args)))
        i += 2
    return out


# --- 2D affine transforms (SVG transform=... + viewBox y-flip) ---------------
class _Affine:
    """2x3 affine: x' = a*x + c*y + e ; y' = b*x + d*y + f."""

    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, a=1.0, b=0.0, c=0.0, d=1.0, e=0.0, f=0.0):
        self.a, self.b, self.c, self.d, self.e, self.f = a, b, c, d, e, f

    def mul(self, o: "_Affine") -> "_Affine":
        """Return self ∘ o (apply o first, then self)."""
        return _Affine(
            self.a * o.a + self.c * o.b,
            self.b * o.a + self.d * o.b,
            self.a * o.c + self.c * o.d,
            self.b * o.c + self.d * o.d,
            self.a * o.e + self.c * o.f + self.e,
            self.b * o.e + self.d * o.f + self.f,
        )

    def apply(self, x: float, y: float) -> Tuple[float, float]:
        return (self.a * x + self.c * y + self.e,
                self.b * x + self.d * y + self.f)

    def scale_factor(self) -> float:
        """Uniform-ish linear scale (sqrt|det|) -- used to scale stroke width."""
        det = self.a * self.d - self.b * self.c
        return math.sqrt(abs(det)) if det else 1.0


def _parse_transform(s: str) -> _Affine:
    m = _Affine()
    if not s:
        return m
    for name, argstr in re.findall(r"(\w+)\s*\(([^)]*)\)", s):
        v = _nums(argstr)
        if name == "matrix" and len(v) == 6:
            t = _Affine(*v)
        elif name == "translate":
            t = _Affine(e=v[0], f=(v[1] if len(v) > 1 else 0.0))
        elif name == "scale":
            sx = v[0]
            sy = v[1] if len(v) > 1 else sx
            t = _Affine(a=sx, d=sy)
        elif name == "rotate":
            ang = math.radians(v[0])
            ca, sa = math.cos(ang), math.sin(ang)
            r = _Affine(ca, sa, -sa, ca)
            if len(v) == 3:               # rotate about (cx, cy)
                cx, cy = v[1], v[2]
                r = _Affine(e=cx, f=cy).mul(r).mul(_Affine(e=-cx, f=-cy))
            t = r
        elif name in ("skewX", "skewY"):
            tn = math.tan(math.radians(v[0]))
            t = _Affine(c=tn) if name == "skewX" else _Affine(b=tn)
        else:
            continue
        m = m.mul(t)
    return m


# --- CSS class -> style resolution -------------------------------------------
def _parse_css(style_text: str) -> Dict[str, Dict[str, str]]:
    classes: Dict[str, Dict[str, str]] = {}
    for sel, body in re.findall(r"\.([A-Za-z0-9_\-]+)\s*\{([^}]*)}", style_text):
        props: Dict[str, str] = {}
        for decl in body.split(";"):
            if ":" in decl:
                k, val = decl.split(":", 1)
                props[k.strip().lower()] = val.strip().lower()
        classes.setdefault(sel, {}).update(props)
    return classes


def _style_for(elem, css: Dict[str, Dict[str, str]],
               inherited: Dict[str, str]) -> Dict[str, str]:
    """Resolve effective style: inherited < class < presentation attr < inline."""
    style = dict(inherited)
    for cls in (elem.get("class") or "").split():
        style.update(css.get(cls, {}))
    for k in ("fill", "stroke", "stroke-width", "fill-rule"):
        v = elem.get(k)
        if v is not None:
            style[k] = v.strip().lower()
    inline = elem.get("style")
    if inline:
        for decl in inline.split(";"):
            if ":" in decl:
                k, val = decl.split(":", 1)
                style[k.strip().lower()] = val.strip().lower()
    return style


# --- path data -> Part edges -------------------------------------------------
def _arc_points(p0, rx, ry, phi_deg, large, sweep, p1, segments):
    """SVG elliptical-arc endpoint parameterisation -> sampled XY points
    (excluding the start point). Returns [] for a degenerate arc."""
    x0, y0 = p0
    x1, y1 = p1
    if rx == 0 or ry == 0 or (x0 == x1 and y0 == y1):
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg)
    cphi, sphi = math.cos(phi), math.sin(phi)
    dx, dy = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cphi * dx + sphi * dy
    y1p = -sphi * dx + cphi * dy
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    co = math.sqrt(max(num / den, 0.0)) if den else 0.0
    if large == sweep:
        co = -co
    cxp = co * rx * y1p / ry
    cyp = -co * ry * x1p / rx
    cx = cphi * cxp - sphi * cyp + (x0 + x1) / 2.0
    cy = sphi * cxp + cphi * cyp + (y0 + y1) / 2.0

    def ang(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        ln = math.hypot(ux, uy) * math.hypot(vx, vy)
        a = math.acos(max(-1.0, min(1.0, dot / ln))) if ln else 0.0
        if ux * vy - uy * vx < 0:
            a = -a
        return a

    th0 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dth = ang((x1p - cxp) / rx, (y1p - cyp) / ry,
              (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dth > 0:
        dth -= 2 * math.pi
    elif sweep and dth < 0:
        dth += 2 * math.pi
    n = max(2, int(segments * abs(dth) / (2 * math.pi)) + 1)
    pts = []
    for k in range(1, n + 1):
        t = th0 + dth * k / n
        px = (cphi * rx * math.cos(t) - sphi * ry * math.sin(t)) + cx
        py = (sphi * rx * math.cos(t) + cphi * ry * math.sin(t)) + cy
        pts.append((px, py))
    return pts


def _subpaths_to_wires(d: str, tf: _Affine, flip_h: float,
                       arc_segments: int) -> List[Part.Wire]:
    """Convert a path ``d`` string into closed Part.Wires (one per subpath).

    ``tf`` is the composed SVG transform; ``flip_h`` is the viewBox height used
    to flip SVG's y-down into FreeCAD's y-up (so glyphs are upright, not
    mirrored). Bézier poles are transformed directly (affine-invariant)."""

    def pt(x: float, y: float) -> Vec:
        ux, uy = tf.apply(x, y)
        return Vec(ux, flip_h - uy, 0.0)

    wires: List[Part.Wire] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    prev_cubic_ctrl: Optional[Tuple[float, float]] = None
    prev_quad_ctrl: Optional[Tuple[float, float]] = None
    edges: List[Part.Edge] = []

    def flush(closed: bool):
        if not edges:
            return
        try:
            if closed and (abs(cur[0] - start[0]) > 1e-7
                           or abs(cur[1] - start[1]) > 1e-7):
                edges.append(Part.LineSegment(pt(*cur), pt(*start)).toShape())
            w = Part.Wire(edges)
            if w.isClosed():
                wires.append(w)
        except Exception as exc:  # pragma: no cover - defensive
            FreeCAD.Console.PrintWarning(f"[svg_logo] wire build skipped: {exc}\n")

    def line_to(nx, ny):
        nonlocal cur
        if abs(nx - cur[0]) > 1e-9 or abs(ny - cur[1]) > 1e-9:
            edges.append(Part.LineSegment(pt(*cur), pt(nx, ny)).toShape())
        cur = (nx, ny)

    def cubic_to(x1, y1, x2, y2, nx, ny):
        nonlocal cur, prev_cubic_ctrl
        bc = Part.BezierCurve()
        bc.setPoles([pt(*cur), pt(x1, y1), pt(x2, y2), pt(nx, ny)])
        edges.append(bc.toShape())
        prev_cubic_ctrl = (x2, y2)
        cur = (nx, ny)

    def quad_to(x1, y1, nx, ny):
        nonlocal cur, prev_quad_ctrl
        bc = Part.BezierCurve()
        bc.setPoles([pt(*cur), pt(x1, y1), pt(nx, ny)])
        edges.append(bc.toShape())
        prev_quad_ctrl = (x1, y1)
        cur = (nx, ny)

    for cmd, v in _tokenize_path(d):
        rel = cmd.islower()
        C = cmd.upper()
        if C != "C":
            pass
        if C == "M":
            # first pair = moveto, rest = implicit lineto
            if edges:
                flush(closed=False)
                edges = []
            i = 0
            first = True
            while i + 1 < len(v):
                x, y = v[i], v[i + 1]
                if rel:
                    x, y = cur[0] + x, cur[1] + y
                if first:
                    cur = (x, y)
                    start = (x, y)
                    first = False
                else:
                    line_to(x, y)
                i += 2
            prev_cubic_ctrl = prev_quad_ctrl = None
        elif C == "L":
            for i in range(0, len(v) - 1, 2):
                x, y = v[i], v[i + 1]
                if rel:
                    x, y = cur[0] + x, cur[1] + y
                line_to(x, y)
            prev_cubic_ctrl = prev_quad_ctrl = None
        elif C == "H":
            for x in v:
                nx = cur[0] + x if rel else x
                line_to(nx, cur[1])
            prev_cubic_ctrl = prev_quad_ctrl = None
        elif C == "V":
            for y in v:
                ny = cur[1] + y if rel else y
                line_to(cur[0], ny)
            prev_cubic_ctrl = prev_quad_ctrl = None
        elif C == "C":
            for i in range(0, len(v) - 5, 6):
                x1, y1, x2, y2, nx, ny = v[i:i + 6]
                if rel:
                    x1, y1 = cur[0] + x1, cur[1] + y1
                    x2, y2 = cur[0] + x2, cur[1] + y2
                    nx, ny = cur[0] + nx, cur[1] + ny
                cubic_to(x1, y1, x2, y2, nx, ny)
            prev_quad_ctrl = None
        elif C == "S":
            for i in range(0, len(v) - 3, 4):
                x2, y2, nx, ny = v[i:i + 4]
                if rel:
                    x2, y2 = cur[0] + x2, cur[1] + y2
                    nx, ny = cur[0] + nx, cur[1] + ny
                if prev_cubic_ctrl is not None:
                    x1 = 2 * cur[0] - prev_cubic_ctrl[0]
                    y1 = 2 * cur[1] - prev_cubic_ctrl[1]
                else:
                    x1, y1 = cur
                cubic_to(x1, y1, x2, y2, nx, ny)
            prev_quad_ctrl = None
        elif C == "Q":
            for i in range(0, len(v) - 3, 4):
                x1, y1, nx, ny = v[i:i + 4]
                if rel:
                    x1, y1 = cur[0] + x1, cur[1] + y1
                    nx, ny = cur[0] + nx, cur[1] + ny
                quad_to(x1, y1, nx, ny)
            prev_cubic_ctrl = None
        elif C == "T":
            for i in range(0, len(v) - 1, 2):
                nx, ny = v[i], v[i + 1]
                if rel:
                    nx, ny = cur[0] + nx, cur[1] + ny
                if prev_quad_ctrl is not None:
                    x1 = 2 * cur[0] - prev_quad_ctrl[0]
                    y1 = 2 * cur[1] - prev_quad_ctrl[1]
                else:
                    x1, y1 = cur
                quad_to(x1, y1, nx, ny)
            prev_cubic_ctrl = None
        elif C == "A":
            for i in range(0, len(v) - 6, 7):
                rx, ry, rot, large, sweep, nx, ny = v[i:i + 7]
                if rel:
                    nx, ny = cur[0] + nx, cur[1] + ny
                for (px, py) in _arc_points(cur, rx, ry, rot,
                                            int(large), int(sweep),
                                            (nx, ny), arc_segments):
                    line_to(px, py)
            prev_cubic_ctrl = prev_quad_ctrl = None
        elif C == "Z":
            flush(closed=True)
            edges = []
            cur = start
            prev_cubic_ctrl = prev_quad_ctrl = None

    if edges:
        flush(closed=False)
    return wires


# --- SVG document parsing ----------------------------------------------------
def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _shape_to_d(elem) -> Optional[str]:
    """Convert a basic SVG shape (``rect`` / ``polygon`` / ``polyline`` /
    ``circle`` / ``ellipse`` / ``line``) into equivalent path ``d`` data so it
    flows through the SAME path -> wire pipeline (and inherits the same
    transform + fill/stroke handling). Returns ``None`` for ``<path>`` (read
    directly) or any unsupported tag.

    WHY THIS EXISTS (a real, painful bug): real-world logo exports freely mix
    primitives with ``<path>``. The AMD Instinct wordmark authors INSTINCT's
    straight glyphs (I / N / T) as ``<rect>`` + ``<polygon>`` and only the
    curved letters (S / C ...) as ``<path>``. Reading ONLY ``<path>`` silently
    dropped every rect/polygon glyph, so the engraved FreeCAD solid was missing
    most of "INSTINCT" -- it rendered as just the first letter or two. Handling
    every shape primitive here guarantees the FreeCAD model carries the whole
    wordmark before it is ever tessellated/rendered."""
    tag = _localname(elem.tag)

    def f(name: str, default: float = 0.0) -> float:
        v = _nums(elem.get(name, "") or "")
        return v[0] if v else default

    if tag == "rect":
        x, y = f("x"), f("y")
        w, h = f("width"), f("height")
        if w <= 0 or h <= 0:
            return None
        has_rx, has_ry = elem.get("rx") is not None, elem.get("ry") is not None
        rx = f("rx") if has_rx else (f("ry") if has_ry else 0.0)
        ry = f("ry") if has_ry else (f("rx") if has_rx else 0.0)
        rx = min(max(rx, 0.0), w / 2.0)
        ry = min(max(ry, 0.0), h / 2.0)
        if rx <= 0 or ry <= 0:                       # square corners
            return f"M {x},{y} h {w} v {h} h {-w} Z"
        # rounded rectangle: straight runs joined by elliptical-arc corners
        return (f"M {x + rx},{y} h {w - 2 * rx} a {rx},{ry} 0 0 1 {rx},{ry} "
                f"v {h - 2 * ry} a {rx},{ry} 0 0 1 {-rx},{ry} "
                f"h {-(w - 2 * rx)} a {rx},{ry} 0 0 1 {-rx},{-ry} "
                f"v {-(h - 2 * ry)} a {rx},{ry} 0 0 1 {rx},{-ry} Z")
    if tag in ("polygon", "polyline"):
        pts = _nums(elem.get("points", "") or "")
        if len(pts) < 4:
            return None
        d = f"M {pts[0]},{pts[1]}"
        for i in range(2, len(pts) - 1, 2):
            d += f" L {pts[i]},{pts[i + 1]}"
        return d + (" Z" if tag == "polygon" else "")
    if tag == "circle":
        cx, cy, r = f("cx"), f("cy"), f("r")
        if r <= 0:
            return None
        return (f"M {cx - r},{cy} A {r},{r} 0 1 0 {cx + r},{cy} "
                f"A {r},{r} 0 1 0 {cx - r},{cy} Z")
    if tag == "ellipse":
        cx, cy, rx, ry = f("cx"), f("cy"), f("rx"), f("ry")
        if rx <= 0 or ry <= 0:
            return None
        return (f"M {cx - rx},{cy} A {rx},{ry} 0 1 0 {cx + rx},{cy} "
                f"A {rx},{ry} 0 1 0 {cx - rx},{cy} Z")
    if tag == "line":
        return f"M {f('x1')},{f('y1')} L {f('x2')},{f('y2')}"
    return None


def _viewbox_height(root) -> float:
    vb = root.get("viewBox")
    if vb:
        v = _nums(vb)
        if len(v) == 4:
            return v[3]
    h = root.get("height")
    if h:
        n = _nums(h)
        if n:
            return n[0]
    return 0.0


def _is_filled(style: Dict[str, str]) -> bool:
    fill = style.get("fill", "black")        # SVG default fill is black
    return fill not in ("none", "transparent")


def _is_stroked(style: Dict[str, str]) -> bool:
    stroke = style.get("stroke", "none")     # SVG default stroke is none
    return stroke not in ("none", "transparent", "")


def _collect_paths(root):
    """Walk the SVG tree; yield (path_d, effective_style, composed_affine).
    Composes ancestor <g> transforms and resolves CSS classes."""
    css: Dict[str, Dict[str, str]] = {}
    for el in root.iter():
        if _localname(el.tag) == "style" and el.text:
            css.update(_parse_css(el.text))

    results = []

    def walk(elem, tf: _Affine, style: Dict[str, str]):
        tf = tf.mul(_parse_transform(elem.get("transform", "")))
        style = _style_for(elem, css, style)
        if _localname(elem.tag) == "path" and elem.get("d"):
            results.append((elem.get("d"), dict(style), tf))
        else:
            # rect / polygon / polyline / circle / ellipse / line -> path data
            d = _shape_to_d(elem)
            if d:
                results.append((d, dict(style), tf))
        for child in elem:
            walk(child, tf, style)

    walk(root, _Affine(), {})
    return css, results


# --- public API --------------------------------------------------------------
def _all_wires(path: str, *, arc_segments: int):
    tree = ET.parse(path)
    root = tree.getroot()
    flip_h = _viewbox_height(root)
    css, paths = _collect_paths(root)
    filled: List[Part.Wire] = []
    stroked: List[Tuple[Part.Wire, float]] = []
    for d, style, tf in paths:
        wires = _subpaths_to_wires(d, tf, flip_h, arc_segments)
        if not wires:
            continue
        if _is_filled(style):
            filled.extend(wires)
        elif _is_stroked(style):
            sw = _nums(style.get("stroke-width", "1"))
            sw = (sw[0] if sw else 1.0) * tf.scale_factor()
            for w in wires:
                stroked.append((w, sw))
    return filled, stroked, flip_h


def _ribbon_face(wire: Part.Wire, half_w: float) -> Optional[Part.Shape]:
    """Thin ribbon face following ``wire``, total width ``2*half_w``.

    Glyph silhouettes have sharp corners and thin stems, so a naive
    centred offset (out +hw / in -hw) self-intersects or collapses on the
    skinny strokes. We cascade through progressively more robust strategies
    and repair each candidate, so an engraved OUTLINE letter always yields a
    valid face:

      1. centred ring: ``offset(+hw)`` cut ``offset(-hw)`` (round joins),
      2. outward ring: ``offset(+2hw)`` cut the filled silhouette,
      3. inward ring: the filled silhouette cut ``offset(-2hw)``,
      4. last resort: the filled silhouette itself (renders as a solid
         glyph rather than vanishing).
    """
    base = dxf_logo._resolved_contour_face(wire)

    def _clean(shape):
        """removeSplitter + per-face ShapeFix; return (shape, n_invalid)."""
        if shape is None or not shape.Faces:
            return None, 1 << 30
        s = shape.removeSplitter()
        fixed: List[Part.Face] = []
        bad = 0
        for f in s.Faces:
            if f.isValid():
                fixed.append(f)
                continue
            try:
                g = f.copy()
                g.fix(1e-5, 1e-5, 1e-4)
                if g.isValid():
                    fixed.append(g)
                    continue
            except Exception:
                pass
            fixed.append(f)
            bad += 1
        comp = Part.makeCompound(fixed)
        return (comp if comp.Faces else None), bad

    best = None
    best_bad = 1 << 30

    def _consider(shape):
        nonlocal best, best_bad
        cand, bad = _clean(shape)
        if cand is not None and bad < best_bad:
            best, best_bad = cand, bad
        return best_bad == 0

    # 1. centred ring (round joins = 0 to survive convex corners)
    try:
        outer = Part.Face(wire.makeOffset2D(half_w, 0))
        inner = Part.Face(wire.makeOffset2D(-half_w, 0))
        big, small = (outer, inner) if outer.Area >= inner.Area else (inner, outer)
        if _consider(big.cut(small)):
            return best
    except Exception:
        pass
    # 2. outward ring: grow by the full width, subtract the body
    try:
        grown = Part.Face(wire.makeOffset2D(2.0 * half_w, 0))
        if _consider(grown.cut(base)):
            return best
    except Exception:
        pass
    # 3. inward ring: body minus a shrunk copy
    try:
        shrunk = Part.Face(wire.makeOffset2D(-2.0 * half_w, 0))
        if _consider(base.cut(shrunk)):
            return best
    except Exception:
        pass
    if best is not None:
        return best
    # 4. last resort: the solid glyph (better than a missing letter)
    FreeCAD.Console.PrintWarning(
        "[svg_logo] stroke ribbon offset failed; using solid glyph face\n")
    return base


def make_logo_faces(path: str, *, arc_segments: int = 32) -> Part.Compound:
    """Filled glyph faces (counters cut) from all FILLED ``<path>``s.

    Drop-in analog of ``dxf_logo.make_logo_faces``: same return type and same
    hole handling (it calls ``dxf_logo.build_faces_from_wires``). Raises if the
    SVG has no filled paths -- use ``make_stroke_outlines`` for an
    outline-only logo, or ``load_svg_logo`` for a mixed file."""
    filled, _stroked, _h = _all_wires(path, arc_segments=arc_segments)
    if not filled:
        raise RuntimeError(
            f"No filled <path> found in {path} (fill:none everywhere). "
            "Use make_stroke_outlines() or load_svg_logo() for outline art.")
    return dxf_logo.build_faces_from_wires(filled)


def make_stroke_outlines(path: str, *, arc_segments: int = 32,
                         width_override: Optional[float] = None,
                         width_scale: float = 1.0) -> Optional[Part.Compound]:
    """Ribbon faces tracing every STROKED (``fill:none``) ``<path>``.

    The ribbon width is the SVG ``stroke-width`` (already scaled by any
    element transform) times ``width_scale``, or ``width_override`` if given
    (both in the SVG's native units -- scale the result like the faces).
    Returns ``None`` if the SVG has no stroked paths."""
    _filled, stroked, _h = _all_wires(path, arc_segments=arc_segments)
    if not stroked:
        return None
    faces: List[Part.Shape] = []
    for wire, sw in stroked:
        hw = (width_override if width_override is not None else sw) * width_scale
        rib = _ribbon_face(wire, max(hw, 1e-4) / 2.0)
        if rib is not None:
            faces.extend(rib.Faces)
    return Part.makeCompound(faces) if faces else None


def load_svg_logo(path: str, *, arc_segments: int = 32,
                  width_override: Optional[float] = None,
                  width_scale: float = 1.0) -> dict:
    """One-pass reader returning BOTH treatments for a mixed logo.

    Returns a dict::

        {
          "filled":  Part.Compound | None,   # faces (counters cut)
          "stroked": Part.Compound | None,   # outline ribbon faces
          "viewbox_h": float,
          "n_filled_wires": int,
          "n_stroked_wires": int,
        }
    """
    filled, stroked, flip_h = _all_wires(path, arc_segments=arc_segments)
    filled_comp = (dxf_logo.build_faces_from_wires(filled) if filled else None)
    stroked_faces: List[Part.Shape] = []
    for wire, sw in stroked:
        hw = (width_override if width_override is not None else sw) * width_scale
        rib = _ribbon_face(wire, max(hw, 1e-4) / 2.0)
        if rib is not None:
            stroked_faces.extend(rib.Faces)
    return {
        "filled": filled_comp,
        "stroked": Part.makeCompound(stroked_faces) if stroked_faces else None,
        "viewbox_h": flip_h,
        "n_filled_wires": len(filled),
        "n_stroked_wires": len(stroked),
    }

