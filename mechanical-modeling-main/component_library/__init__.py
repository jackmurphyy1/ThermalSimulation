"""Parametric PCB component primitives.

Builds realistic-looking SMT component bodies (MLCC capacitors,
QFN/QFP/LFPAK packages) directly from Part primitives, without
depending on imported reference .FCStd libraries. Each component
returns a single `Part.Shape` (Compound of body + pads + optional
pin1 marker) anchored at the world origin with:

  * the **bottom of the part touches Z=0** (so the caller can drop
    the part onto a board surface just by setting Placement.Base.z to
    the board top),
  * the part is **centered on (X, Y) = (0, 0)**,
  * the long axis runs along **X** (rotate by passing `rotation_deg`).

The companion ``COMPONENTS`` registry maps a friendly name (e.g.
``"C0402"`` or ``"VQFN64"``) to a zero-arg factory; new component
shapes are added by registering a new factory.

Materials are not assigned here -- the assembly builder picks the
material per component (ceramic for caps, epoxy black for ICs, etc.)
based on the body shape's name in its Compound.

Capacitor shapes are loaded from ``docs/capacitors_parts/C*.fcstd``
when available (more detailed, ~6 solids per cap including end-caps
and tiny chamfers). The library uses Y-up orientation and includes
a thin courtyard plate (Solid005) which we discard. If a library
file is missing the registry falls back to the simple parametric
``_make_mlcc`` block.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Dict, Tuple, Optional, List

import FreeCAD
import Part


HERE = os.path.dirname(os.path.abspath(__file__))
# Detailed MLCC body library (one .fcstd per EIA size). Historically the
# path was ``<component_library>/docs/capacitors_parts`` which did NOT
# exist -- so EVERY caller (GPU HyperCard included) silently fell back
# to the simple parametric ``_make_mlcc`` block and the boards lost the
# rounded end-cap detail. Search both the package-relative path AND the
# project-root ``docs/capacitors_parts`` directory (where the assets
# actually live), and honour an explicit override via the
# ``FREECAD_CAP_LIB_DIR`` environment variable.
def _resolve_cap_lib_dir() -> str:
    env = os.environ.get("FREECAD_CAP_LIB_DIR")
    if env and os.path.isdir(env):
        return env
    root = os.path.dirname(HERE)
    candidates = [
        # Preferred: cross-part shared asset under the parts/ layout.
        os.path.join(root, "parts", "_shared", "capacitors_parts"),
        # Legacy locations (kept so un-migrated checkouts still work).
        os.path.join(root, "projects", "_shared", "capacitors_parts"),
        os.path.join(HERE, "docs", "capacitors_parts"),
        os.path.join(root, "docs", "capacitors_parts"),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    # Return the package-relative path even if missing -- callers handle None.
    return candidates[0]


CAP_LIB_DIR = _resolve_cap_lib_dir()


# Tolerance (mm) for matching a parametric (L, W, H) request to a
# known EIA library size. EIA dimensions are themselves +/-0.05 mm
# manufacturing tolerance, so 0.06 mm covers spreadsheet round-trip
# losses without catching unrelated sizes.
_CAP_LIB_MATCH_TOL_MM = 0.06


def _match_cap_lib_name(L: float, W: float, H: float) -> Optional[str]:
    """If (L, W, H) is within tolerance of a known EIA cap size in
    ``_CAP_SPECS`` AND the library file for that size exists on disk,
    return the registry name (e.g. ``"C0402"``). Otherwise None.

    Used by ``make_mlcc`` / ``make_polymer_bulk`` / ``make_chip_resistor``
    so that builders calling the parametric factories with Params-
    driven sizes still get the high-detail library shape when the
    dimensions match an industry-standard size.
    """
    # Imported lazily to avoid forward-reference at module load time.
    for name, spec in _CAP_SPECS.items():
        if (abs(spec.L - L) <= _CAP_LIB_MATCH_TOL_MM
                and abs(spec.W - W) <= _CAP_LIB_MATCH_TOL_MM
                and abs(spec.H - H) <= _CAP_LIB_MATCH_TOL_MM):
            if os.path.exists(os.path.join(CAP_LIB_DIR, f"{name}.fcstd")):
                return name
    return None


# ----------------------------------------------------------------------
#  Geometry building blocks
# ----------------------------------------------------------------------
def _beveled_box(lx: float, ly: float, lz: float,
                 *, bevel: float = 0.0,
                 base_z: float = 0.0) -> Part.Shape:
    """Centered-on-XY box (X,Y centered on 0; Z runs base_z..base_z+lz)
    with an optional uniform chamfer ``bevel`` on every edge.
    """
    box = Part.makeBox(lx, ly, lz, FreeCAD.Vector(-lx / 2, -ly / 2, base_z))
    if bevel <= 0:
        return box
    # Chamfer every edge by bevel; clamp to avoid runaway
    b = min(bevel, min(lx, ly, lz) * 0.45)
    edges = box.Edges
    try:
        return box.makeChamfer(b, edges)
    except Exception:
        return box


# ----------------------------------------------------------------------
#  Capacitors  (MLCC, two terminations along the long axis)
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class _CapSpec:
    """Imperial EIA package size (length x width x typical height in mm)."""
    L: float
    W: float
    H: float
    # End-cap (termination) length as a fraction of L
    term_frac: float = 0.22


# Industry-standard MLCC sizes (mm). Heights are typical for X7R/X5R class.
_CAP_SPECS = {
    "C01005": _CapSpec(0.40, 0.20, 0.20),   # 0.4 x 0.2  (0.20 mm tall)
    "C0201":  _CapSpec(0.60, 0.30, 0.30),
    "C0402":  _CapSpec(1.00, 0.50, 0.50),
    "C0603":  _CapSpec(1.60, 0.80, 0.80),
    "C0805":  _CapSpec(2.00, 1.25, 1.10),
    "C1206":  _CapSpec(3.20, 1.60, 1.40),
    "C1210":  _CapSpec(3.20, 2.50, 1.40),
    "C1812":  _CapSpec(4.50, 3.20, 1.60),
    # Tantalum / bulk decap
    "TANT_B": _CapSpec(3.50, 2.80, 1.90, term_frac=0.18),
    "TANT_C": _CapSpec(6.00, 3.20, 2.50, term_frac=0.18),
    "TANT_D": _CapSpec(7.30, 4.30, 2.90, term_frac=0.18),
}


def _make_mlcc(spec: _CapSpec) -> Part.Shape:
    """Build an MLCC capacitor: ceramic body + 2 metallic end caps.

    Fallback when the high-detail library file is not available.
    """
    L, W, H, tf = spec.L, spec.W, spec.H, spec.term_frac
    term_L = L * tf
    body_L = L - 2 * term_L

    # Body: brown ceramic (matches MLCC look), tiny chamfer
    body = _beveled_box(body_L, W, H, bevel=min(0.05, H * 0.1))

    # End caps: slightly proud of body sides (real caps have rounded
    # terminations), small bevel
    term_h = H
    left = _beveled_box(term_L, W, term_h, bevel=min(0.04, term_h * 0.15))
    left.translate(FreeCAD.Vector(-(body_L / 2 + term_L / 2), 0, 0))
    right = left.copy()
    right.translate(FreeCAD.Vector(L - term_L, 0, 0))

    return Part.makeCompound([body, left, right])


# ----------------------------------------------------------------------
#  Detailed capacitor loader (docs/capacitors_parts/C*.fcstd)
# ----------------------------------------------------------------------
# Cache so we only open each library file once per process.
_CAP_LIB_CACHE: Dict[str, Optional[Part.Shape]] = {}


def _load_library_cap(name: str) -> Optional[Part.Shape]:
    """Load the high-detail capacitor shape from
    ``docs/capacitors_parts/<name>.fcstd``. Returns a Part.Compound
    of the body + end-cap solids in our standard frame:

      * X = long axis (terminations on +/-X),
      * Y = width axis (centered on 0),
      * Z = height axis (bottom at Z=0, top at Z=H).

    The library stores the part Y-up (Y=0 = PCB top, Y=+H = top of
    cap) with X = long axis, Z = width. We rotate +90 deg about the
    X-axis so Y -> -Z and Z -> Y, then translate Z so the bottom
    sits at Z=0. The library's Solid005 is a thin courtyard plate
    extending well beyond the part footprint -- we discard it.

    Returns ``None`` (silently) if the library file is missing so
    callers can fall back to ``_make_mlcc``.
    """
    if name in _CAP_LIB_CACHE:
        return _CAP_LIB_CACHE[name]
    path = os.path.join(CAP_LIB_DIR, f"{name}.fcstd")
    if not os.path.exists(path):
        _CAP_LIB_CACHE[name] = None
        return None
    try:
        d = FreeCAD.openDocument(path)
    except Exception as e:
        FreeCAD.Console.PrintWarning(
            f"[pcb_components] Could not open cap library {name}: {e}\n"
        )
        _CAP_LIB_CACHE[name] = None
        return None
    try:
        # Pick the top-level Compound (its Label is the part name) and
        # iterate its sub-solids. Drop Solid005 (the courtyard plate)
        # and any solid whose Y-extent is < 0.05 mm (these are the
        # PCB-side solder pads, which we don't want -- the assembly
        # already has its own pads/board).
        body_shapes: List[Part.Shape] = []
        for o in d.Objects:
            if o.TypeId not in ("Part::Feature",):
                continue
            if o.Name in ("Solid003", "Solid004", "Solid005"):
                # 003/004 are board-side pads, 005 is the courtyard plate.
                continue
            shp = getattr(o, "Shape", None)
            if shp is None or len(shp.Solids) == 0:
                continue
            body_shapes.append(shp.copy())
        if not body_shapes:
            FreeCAD.Console.PrintWarning(
                f"[pcb_components] {name}: no body solids found in library\n"
            )
            _CAP_LIB_CACHE[name] = None
            return None
        comp = Part.makeCompound(body_shapes)

        # Re-orient: rotate +90 deg about X so Y (height) becomes Z.
        rot = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0),
        )
        comp = comp.transformed(rot.toMatrix())
        # After rotation the bottom face may be at a small negative
        # Z (rounding of the 0.020 mm-thick library bevels). Snap it
        # to exactly Z=0.
        bb = comp.BoundBox
        if abs(bb.ZMin) > 1e-9:
            comp.translate(FreeCAD.Vector(0, 0, -bb.ZMin))
        _CAP_LIB_CACHE[name] = comp
        return comp
    finally:
        try:
            FreeCAD.closeDocument(d.Name)
        except Exception:
            pass


def _cap_factory(name: str) -> Callable[[], Part.Shape]:
    """Return a zero-arg factory that prefers the library version of
    ``name`` and falls back to the parametric ``_make_mlcc`` block."""
    spec = _CAP_SPECS[name]

    def _make() -> Part.Shape:
        lib = _load_library_cap(name)
        if lib is not None:
            # Library shapes are cached as a master Compound; always
            # return a fresh copy because callers translate them.
            return lib.copy()
        return _make_mlcc(spec)
    return _make


# ----------------------------------------------------------------------
#  QFN / QFP / LFPAK packages
# ----------------------------------------------------------------------
def _make_qfn(body_size: float, *, body_h: float = 0.90,
              pin_count: int = 64, pad_pitch: float = 0.50,
              pad_w: float = 0.25, pad_l: float = 0.40,
              has_exposed_pad: bool = True) -> Part.Shape:
    """QFN-style package: square molded body with leads on all 4 sides.

    ``pin_count`` is the TOTAL leads (must be divisible by 4).
    Leads are modelled as thin rectangular pads sitting on the board
    plane (z=0 .. 0.05 mm).
    """
    assert pin_count % 4 == 0
    per_side = pin_count // 4
    # Body sits ABOVE the lead plane (leads are 0.05 mm tall)
    lead_h = 0.05
    body = _beveled_box(body_size, body_size, body_h,
                        bevel=min(0.10, body_h * 0.20),
                        base_z=lead_h)
    shapes = [body]

    # Leads: per_side along each edge, centered, at the body perimeter
    half = body_size / 2.0
    # First lead offset from origin so the row is symmetric
    start = -((per_side - 1) / 2.0) * pad_pitch
    for s in range(per_side):
        off = start + s * pad_pitch
        # Bottom edge (Y = -half), pads extend INWARD along Y
        b = Part.makeBox(pad_w, pad_l, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        -half - pad_l * 0.30, 0))
        # Top edge (Y = +half)
        t = Part.makeBox(pad_w, pad_l, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        half - pad_l * 0.70, 0))
        # Left edge (X = -half)
        l = Part.makeBox(pad_l, pad_w, lead_h,
                         FreeCAD.Vector(-half - pad_l * 0.30,
                                        off - pad_w / 2, 0))
        # Right edge (X = +half)
        r = Part.makeBox(pad_l, pad_w, lead_h,
                         FreeCAD.Vector(half - pad_l * 0.70,
                                        off - pad_w / 2, 0))
        shapes += [b, t, l, r]

    if has_exposed_pad:
        # Big metal pad under the body (heatsink / GND)
        ep_size = body_size * 0.55
        ep = Part.makeBox(ep_size, ep_size, lead_h,
                          FreeCAD.Vector(-ep_size / 2, -ep_size / 2, 0))
        shapes.append(ep)

    # Pin-1 dimple (a tiny cylinder cut would be ideal but we keep it
    # purely additive: a small bevel cube near the pin1 corner of the body)
    dot_r = body_size * 0.04
    dot = Part.makeCylinder(dot_r, 0.02,
                            FreeCAD.Vector(-body_size * 0.35,
                                           -body_size * 0.35,
                                           lead_h + body_h - 0.02))
    shapes.append(dot)

    return Part.makeCompound(shapes)


def _make_qfp(body_size: float, *, body_h: float = 1.40,
              pin_count: int = 32, pad_pitch: float = 0.80,
              pin_extent: float = 1.30,
              pad_w: float = 0.40) -> Part.Shape:
    """Gull-wing QFP-style package. Leads extend ``pin_extent`` mm
    beyond the body footprint. Body is a beveled box; leads are
    flat pads of size pad_w x pin_extent x lead_h."""
    assert pin_count % 4 == 0
    per_side = pin_count // 4
    lead_h = 0.10
    body = _beveled_box(body_size, body_size, body_h,
                        bevel=min(0.15, body_h * 0.18),
                        base_z=lead_h)
    shapes = [body]
    half = body_size / 2.0
    start = -((per_side - 1) / 2.0) * pad_pitch
    for s in range(per_side):
        off = start + s * pad_pitch
        # Bottom edge: pads extend further outward
        b = Part.makeBox(pad_w, pin_extent, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        -half - pin_extent * 0.85, 0))
        t = Part.makeBox(pad_w, pin_extent, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        half - pin_extent * 0.15, 0))
        l = Part.makeBox(pin_extent, pad_w, lead_h,
                         FreeCAD.Vector(-half - pin_extent * 0.85,
                                        off - pad_w / 2, 0))
        r = Part.makeBox(pin_extent, pad_w, lead_h,
                         FreeCAD.Vector(half - pin_extent * 0.15,
                                        off - pad_w / 2, 0))
        shapes += [b, t, l, r]
    # Pin-1 indent dot (cylinder atop body)
    dot = Part.makeCylinder(body_size * 0.05, 0.04,
                            FreeCAD.Vector(-body_size * 0.30,
                                           -body_size * 0.30,
                                           lead_h + body_h - 0.04))
    shapes.append(dot)
    return Part.makeCompound(shapes)


def _make_lfpak(L: float = 3.30, W: float = 3.30, H: float = 1.00,
                *, drain_pad_frac: float = 0.55) -> Part.Shape:
    """Power-MOSFET LFPAK33-style: flat plastic body with a big
    drain pad on one side + two small source/gate pads on the other.
    """
    lead_h = 0.05
    body = _beveled_box(L, W, H, bevel=0.08, base_z=lead_h)
    shapes = [body]
    # Big drain pad (one whole side)
    dp_l = L * drain_pad_frac
    dp_w = W * 0.85
    drain = Part.makeBox(dp_l, dp_w, lead_h,
                         FreeCAD.Vector(-L / 2, -dp_w / 2, 0))
    shapes.append(drain)
    # Two source pads + one gate pad on the other side
    s_w = W * 0.35
    s_l = L * 0.20
    s_x = L / 2 - s_l
    s1 = Part.makeBox(s_l, s_w, lead_h,
                      FreeCAD.Vector(s_x, -W * 0.40, 0))
    s2 = Part.makeBox(s_l, s_w, lead_h,
                      FreeCAD.Vector(s_x, +W * 0.40 - s_w, 0))
    g_w = W * 0.20
    g = Part.makeBox(s_l * 0.7, g_w, lead_h,
                     FreeCAD.Vector(s_x, -g_w / 2, 0))
    shapes += [s1, s2, g]
    return Part.makeCompound(shapes)


# ----------------------------------------------------------------------
#  Additional realistic SMT body styles
# ----------------------------------------------------------------------
def _make_soic(L: float, W: float, H: float, *,
               pin_count: int, pad_pitch: float = 1.27,
               pin_extent: float = 0.80, pad_w: float = 0.45) -> Part.Shape:
    """Gull-wing SOIC / SO body: rectangular body with leads on the
    two long sides only. ``L`` is the long axis, ``W`` is the short
    axis (body footprint -- leads add ``pin_extent`` past the body).
    """
    assert pin_count % 2 == 0
    per_side = pin_count // 2
    lead_h = 0.10
    body = _beveled_box(L, W, H, bevel=min(0.12, H * 0.18),
                        base_z=lead_h)
    shapes = [body]
    half_w = W / 2.0
    start = -((per_side - 1) / 2.0) * pad_pitch
    for s in range(per_side):
        off = start + s * pad_pitch
        # Front edge (Y = -half_w)
        b = Part.makeBox(pad_w, pin_extent, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        -half_w - pin_extent * 0.80, 0))
        # Back edge
        t = Part.makeBox(pad_w, pin_extent, lead_h,
                         FreeCAD.Vector(off - pad_w / 2,
                                        half_w - pin_extent * 0.20, 0))
        shapes += [b, t]
    # Pin-1 dimple
    dot = Part.makeCylinder(min(L, W) * 0.045, 0.03,
                            FreeCAD.Vector(-L * 0.35, -W * 0.30,
                                           lead_h + H - 0.03))
    shapes.append(dot)
    return Part.makeCompound(shapes)


def _make_sot23(L: float = 2.90, W: float = 1.30, H: float = 1.10,
                *, pin_count: int = 3) -> Part.Shape:
    """SOT-23 / SOT-23-5 / SOT-23-6 small-signal package."""
    lead_h = 0.05
    body = _beveled_box(L, W, H, bevel=0.08, base_z=lead_h)
    shapes = [body]
    # Two pins on one edge, one or more on the other.
    if pin_count == 3:
        # Two pins on +Y edge, one on -Y edge (canonical SOT-23)
        for off in (-0.95, 0.95):
            p = Part.makeBox(0.40, 0.50, lead_h,
                             FreeCAD.Vector(off - 0.20,
                                            W / 2 - 0.10, 0))
            shapes.append(p)
        p = Part.makeBox(0.40, 0.50, lead_h,
                         FreeCAD.Vector(-0.20, -W / 2 - 0.40, 0))
        shapes.append(p)
    else:
        per_side = max(2, pin_count // 2)
        pitch = 0.95 if pin_count <= 6 else 0.65
        start = -((per_side - 1) / 2.0) * pitch
        for i in range(per_side):
            off = start + i * pitch
            b = Part.makeBox(0.30, 0.50, lead_h,
                             FreeCAD.Vector(off - 0.15,
                                            -W / 2 - 0.40, 0))
            t = Part.makeBox(0.30, 0.50, lead_h,
                             FreeCAD.Vector(off - 0.15,
                                            W / 2 - 0.10, 0))
            shapes += [b, t]
    return Part.makeCompound(shapes)


def _make_sot223(L: float = 6.50, W: float = 3.50, H: float = 1.80) -> Part.Shape:
    """SOT-223 small power package: 3 leads on one side, 1 wide tab on the other."""
    lead_h = 0.10
    body = _beveled_box(L, W, H, bevel=0.10, base_z=lead_h)
    shapes = [body]
    # 3 leads on the -Y side at 2.30 mm pitch
    for off in (-2.30, 0.0, 2.30):
        p = Part.makeBox(0.70, 1.40, lead_h,
                         FreeCAD.Vector(off - 0.35,
                                        -W / 2 - 1.10, 0))
        shapes.append(p)
    # Big drain/tab on +Y
    tab = Part.makeBox(3.50, 1.80, lead_h,
                       FreeCAD.Vector(-1.75, W / 2 - 0.45, 0))
    shapes.append(tab)
    return Part.makeCompound(shapes)


def _make_dpak(L: float = 6.60, W: float = 6.20, H: float = 2.30) -> Part.Shape:
    """DPAK / TO-252 power package: big drain tab on one side, 3 leads + body."""
    lead_h = 0.10
    body = _beveled_box(4.60, 6.20, H, bevel=0.10, base_z=lead_h)
    body.translate(FreeCAD.Vector(0.65, 0, 0))
    shapes = [body]
    # Drain pad under the body (big metal slug)
    drain = Part.makeBox(5.50, 6.20, lead_h,
                         FreeCAD.Vector(-0.20, -W / 2, 0))
    shapes.append(drain)
    # 3 gate/source/drain leads on -X end
    for off in (-2.30, 0.0, 2.30):
        p = Part.makeBox(1.50, 0.85, lead_h,
                         FreeCAD.Vector(-L / 2, off - 0.42, 0))
        shapes.append(p)
    return Part.makeCompound(shapes)


def _make_d2pak(L: float = 10.50, W: float = 9.50, H: float = 4.40) -> Part.Shape:
    """D2PAK / TO-263 larger power package."""
    lead_h = 0.10
    body = _beveled_box(8.50, 9.50, H, bevel=0.15, base_z=lead_h)
    body.translate(FreeCAD.Vector(0.70, 0, 0))
    shapes = [body]
    drain = Part.makeBox(9.00, 9.50, lead_h,
                         FreeCAD.Vector(-0.50, -W / 2, 0))
    shapes.append(drain)
    for off in (-2.54, 0.0, 2.54):
        p = Part.makeBox(2.00, 1.30, lead_h,
                         FreeCAD.Vector(-L / 2, off - 0.65, 0))
        shapes.append(p)
    return Part.makeCompound(shapes)


def _make_sod123(L: float = 2.80, W: float = 1.80, H: float = 1.20) -> Part.Shape:
    """SOD-123 small signal diode -- glass-like cylinder + 2 leads."""
    lead_h = 0.05
    body = _beveled_box(L * 0.65, W, H, bevel=0.08, base_z=lead_h)
    shapes = [body]
    for off in (-L / 2, L / 2 - 0.50):
        p = Part.makeBox(0.50, W * 0.80, lead_h,
                         FreeCAD.Vector(off, -W * 0.40, 0))
        shapes.append(p)
    # Cathode stripe (tiny block on +X end of body, visually)
    stripe = Part.makeBox(L * 0.08, W * 0.95, 0.02,
                          FreeCAD.Vector(L * 0.20, -W * 0.475,
                                         lead_h + H - 0.02))
    shapes.append(stripe)
    return Part.makeCompound(shapes)


def _make_inductor_smd(L: float = 4.80, W: float = 4.80, H: float = 2.50,
                       *, core: str = "shielded") -> Part.Shape:
    """SMT power inductor: dark ferrite block with two side terminations."""
    lead_h = 0.05
    body = _beveled_box(L, W, H, bevel=min(0.15, H * 0.10),
                        base_z=lead_h)
    shapes = [body]
    # End terminations (small metal pads under each short edge)
    pad_L = L * 0.18
    pad = Part.makeBox(pad_L, W * 0.90, lead_h,
                       FreeCAD.Vector(-L / 2, -W * 0.45, 0))
    shapes.append(pad)
    pad2 = Part.makeBox(pad_L, W * 0.90, lead_h,
                        FreeCAD.Vector(L / 2 - pad_L, -W * 0.45, 0))
    shapes.append(pad2)
    return Part.makeCompound(shapes)


def _make_inductor_big(L: float = 12.0, W: float = 12.0, H: float = 6.0) -> Part.Shape:
    """Big molded shielded inductor for VRM phases (e.g. SLF12565)."""
    return _make_inductor_smd(L, W, H)


def _make_bga(body_size: float = 12.0, *, body_h: float = 1.20,
              n_balls_per_side: int = 12,
              ball_pitch: float = 0.80,
              ball_r: float = 0.25) -> Part.Shape:
    """Small BGA package: square molded body + ball-grid array under it.

    Used as a generic "small chip" body (e.g. PMIC, FPGA, memory).
    """
    lead_h = 2 * ball_r * 0.80  # ball collapse height
    body = _beveled_box(body_size, body_size, body_h,
                        bevel=min(0.10, body_h * 0.15),
                        base_z=lead_h)
    shapes = [body]
    # Pin-1 dimple
    dot = Part.makeCylinder(body_size * 0.04, 0.03,
                            FreeCAD.Vector(-body_size * 0.35,
                                           -body_size * 0.35,
                                           lead_h + body_h - 0.03))
    shapes.append(dot)
    # Balls
    start = -((n_balls_per_side - 1) / 2.0) * ball_pitch
    sphere_proto = Part.makeSphere(ball_r)
    # Truncate so the bottom sits flush at Z=0
    cutter = Part.makeBox(4 * ball_r, 4 * ball_r, ball_r,
                          FreeCAD.Vector(-2 * ball_r, -2 * ball_r,
                                         -ball_r))
    sphere_proto = sphere_proto.cut(cutter)
    for ix in range(n_balls_per_side):
        for iy in range(n_balls_per_side):
            x = start + ix * ball_pitch
            y = start + iy * ball_pitch
            s = sphere_proto.copy()
            s.translate(FreeCAD.Vector(x, y, ball_r))
            shapes.append(s)
    return Part.makeCompound(shapes)


def _make_xtal_smd(L: float = 5.0, W: float = 3.2, H: float = 0.90) -> Part.Shape:
    """SMD crystal in a metal can package (5032 / 7050 footprint).

    The body is rendered as a metallic-looking box; assembly assigns
    the ``metal`` material category.
    """
    lead_h = 0.05
    body = _beveled_box(L, W, H, bevel=0.10, base_z=lead_h)
    shapes = [body]
    pad_L = 1.20
    for sx in (-1, 1):
        for sy in (-1, 1):
            x = sx * (L / 2 - pad_L / 2)
            y = sy * (W / 2 - 0.40)
            p = Part.makeBox(pad_L, 0.80, lead_h,
                             FreeCAD.Vector(x - pad_L / 2, y - 0.40, 0))
            shapes.append(p)
    return Part.makeCompound(shapes)


def _make_smt_connector(L: float = 12.0, W: float = 5.0, H: float = 4.50,
                        *, n_pins: int = 20) -> Part.Shape:
    """Generic SMT board-to-board / FFC connector: long plastic block
    with a row of small pads along the front and metal shell wrapping
    around the rear.
    """
    lead_h = 0.10
    body = _beveled_box(L, W, H, bevel=0.15, base_z=lead_h)
    shapes = [body]
    # Pad row along the front (-Y) edge
    pitch = L / (n_pins + 1)
    pad_w = pitch * 0.55
    for i in range(n_pins):
        x = -L / 2 + (i + 1) * pitch
        p = Part.makeBox(pad_w, 1.10, lead_h,
                         FreeCAD.Vector(x - pad_w / 2,
                                        -W / 2 - 0.80, 0))
        shapes.append(p)
    # Metal shell on top (subtle ridge across the back half)
    shell = _beveled_box(L * 0.92, W * 0.55, 0.20,
                         bevel=0.04, base_z=lead_h + H)
    shell.translate(FreeCAD.Vector(0, W * 0.20, 0))
    shapes.append(shell)
    return Part.makeCompound(shapes)



# ----------------------------------------------------------------------
#  Registry: { name -> (factory, body_color_hint) }
# ----------------------------------------------------------------------
ComponentFactory = Callable[[], Part.Shape]


@dataclass(frozen=True)
class ComponentSpec:
    """One entry in the COMPONENTS registry."""
    name: str
    factory: ComponentFactory
    # Material category, mapped to materials.MATERIALS at assembly time:
    #   "mlcc"       -> brown ceramic
    #   "tantalum"   -> dark orange polymer
    #   "ic_black"   -> matte black epoxy
    #   "metal"      -> nickel-plated power tab
    material: str
    # Bbox cache (populated lazily) so the placer can avoid overlaps
    # without rebuilding the shape every time.
    bbox_xy: Tuple[float, float] = (0.0, 0.0)


def _xy_extents(shp: Part.Shape) -> Tuple[float, float]:
    bb = shp.BoundBox
    return (bb.XMax - bb.XMin, bb.YMax - bb.YMin)


def _make_registry() -> Dict[str, ComponentSpec]:
    reg: Dict[str, ComponentSpec] = {}

    # Caps (use library-loaded shapes when available, fall back to
    # parametric `_make_mlcc` otherwise)
    for cn in _CAP_SPECS:
        factory = _cap_factory(cn)
        sample = factory()
        mat = "tantalum" if cn.startswith("TANT") else "mlcc"
        reg[cn] = ComponentSpec(cn, factory, mat, _xy_extents(sample))

    # ICs
    def reg_qfn(name, size, pins, pitch, h=0.90):
        f = lambda: _make_qfn(size, body_h=h, pin_count=pins, pad_pitch=pitch)
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))

    def reg_qfp(name, size, pins, pitch, extent=1.30, h=1.40):
        f = lambda: _make_qfp(size, body_h=h, pin_count=pins,
                              pad_pitch=pitch, pin_extent=extent)
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))

    reg_qfn("VQFN64", size=9.00, pins=64, pitch=0.50, h=0.90)
    reg_qfn("VQFN48", size=7.00, pins=48, pitch=0.50, h=0.90)
    reg_qfn("VQFN32", size=5.00, pins=32, pitch=0.50, h=0.90)
    reg_qfn("VQFN20", size=4.00, pins=20, pitch=0.50, h=0.90)
    reg_qfn("DFN8",   size=3.00, pins=8,  pitch=0.65, h=0.80)
    reg_qfp("LQFP32", size=7.00, pins=32, pitch=0.80, extent=1.30, h=1.40)
    reg_qfp("LQFP48", size=7.00, pins=48, pitch=0.50, extent=1.30, h=1.40)
    reg_qfp("LQFP64", size=10.00, pins=64, pitch=0.50, extent=1.30, h=1.40)
    reg_qfp("LQFP100", size=14.00, pins=100, pitch=0.50, extent=1.30, h=1.40)

    # SOIC / SO / TSSOP family (rectangular gull-wing, 2-side leads)
    def reg_soic(name, L, W, H, pins, pitch=1.27, extent=0.80):
        f = lambda: _make_soic(L, W, H, pin_count=pins,
                               pad_pitch=pitch, pin_extent=extent)
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))
    reg_soic("SOIC8",   L=4.90, W=3.90, H=1.50, pins=8,  pitch=1.27)
    reg_soic("SOIC14",  L=8.65, W=3.90, H=1.50, pins=14, pitch=1.27)
    reg_soic("SOIC16",  L=9.90, W=3.90, H=1.50, pins=16, pitch=1.27)
    reg_soic("MSOP10",  L=3.00, W=3.00, H=1.10, pins=10, pitch=0.50, extent=0.50)
    reg_soic("TSSOP20", L=6.50, W=4.40, H=1.20, pins=20, pitch=0.65, extent=0.70)
    reg_soic("TSSOP28", L=9.70, W=4.40, H=1.20, pins=28, pitch=0.65, extent=0.70)

    # SOT family (small signal transistors / dual diodes / single-gate logic)
    f_sot23 = lambda: _make_sot23(2.90, 1.30, 1.10, pin_count=3)
    reg["SOT23"]    = ComponentSpec("SOT23",   f_sot23, "ic_black", _xy_extents(f_sot23()))
    f_sot23_5 = lambda: _make_sot23(2.90, 1.60, 1.10, pin_count=5)
    reg["SOT23_5"]  = ComponentSpec("SOT23_5", f_sot23_5, "ic_black", _xy_extents(f_sot23_5()))
    f_sot23_6 = lambda: _make_sot23(2.90, 1.60, 1.10, pin_count=6)
    reg["SOT23_6"]  = ComponentSpec("SOT23_6", f_sot23_6, "ic_black", _xy_extents(f_sot23_6()))
    f_sot223 = lambda: _make_sot223()
    reg["SOT223"]   = ComponentSpec("SOT223",  f_sot223, "ic_black", _xy_extents(f_sot223()))

    # Power packages
    f_dpak = lambda: _make_dpak()
    reg["DPAK"]   = ComponentSpec("DPAK",   f_dpak, "metal", _xy_extents(f_dpak()))
    f_d2pak = lambda: _make_d2pak()
    reg["D2PAK"]  = ComponentSpec("D2PAK",  f_d2pak, "metal", _xy_extents(f_d2pak()))

    # Diodes
    f_sod123 = lambda: _make_sod123()
    reg["SOD123"] = ComponentSpec("SOD123", f_sod123, "ic_black", _xy_extents(f_sod123()))

    # Inductors -- shielded power inductors (rich VRM look)
    def reg_ind(name, L, W, H):
        f = lambda: _make_inductor_smd(L, W, H)
        reg[name] = ComponentSpec(name, f, "ind_dark", _xy_extents(f()))
    reg_ind("IND_4040",  4.00, 4.00, 1.80)   # 4x4 mm shielded
    reg_ind("IND_5050",  5.00, 5.00, 2.20)
    reg_ind("IND_7070",  7.00, 7.00, 3.20)
    reg_ind("IND_1010", 10.00, 10.00, 4.50)  # 10x10 mm bulk for VRMs
    reg_ind("IND_1212", 12.00, 12.00, 6.00)  # phase inductor

    # Crystals / oscillators
    f_xtal = lambda: _make_xtal_smd(5.0, 3.2, 0.90)
    reg["XTAL_5032"] = ComponentSpec("XTAL_5032", f_xtal, "metal", _xy_extents(f_xtal()))
    f_osc = lambda: _make_xtal_smd(7.0, 5.0, 1.40)
    reg["OSC_7050"]  = ComponentSpec("OSC_7050",  f_osc,  "ic_black", _xy_extents(f_osc()))

    # Small BGAs / "module" chips
    def reg_bga(name, size, h, npins, pitch, br):
        f = lambda: _make_bga(size, body_h=h, n_balls_per_side=npins,
                              ball_pitch=pitch, ball_r=br)
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))
    reg_bga("BGA_8x8",  size=8.0,  h=1.10, npins=8,  pitch=0.80, br=0.25)
    reg_bga("BGA_12x12", size=12.0, h=1.20, npins=12, pitch=0.80, br=0.25)

    # SMT connector (board-to-board / FFC)
    def reg_conn(name, L, W, H, pins):
        f = lambda: _make_smt_connector(L, W, H, n_pins=pins)
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))
    reg_conn("CONN_20", L=12.0, W=5.0, H=4.50, pins=20)
    reg_conn("CONN_40", L=22.0, W=5.0, H=4.50, pins=40)
    reg_conn("CONN_60", L=32.0, W=5.0, H=4.50, pins=60)

    # MOSFETs
    f_lfpak = lambda: _make_lfpak(3.30, 3.30, 1.00)
    reg["LFPAK33"] = ComponentSpec("LFPAK33", f_lfpak, "metal",
                                   _xy_extents(f_lfpak()))

    return reg


COMPONENTS: Dict[str, ComponentSpec] = _make_registry()


def list_components() -> Dict[str, Tuple[float, float]]:
    """Convenience: return {name: (xy_extent)} for all registered comps."""
    return {n: s.bbox_xy for n, s in COMPONENTS.items()}


# ----------------------------------------------------------------------
#  Public parametric helpers (DDR5 RDIMM + future builders use these
#  with their own Params-driven dimensions instead of the fixed-size
#  COMPONENTS registry entries above. Returned shapes follow the same
#  contract: centered on (0, 0), bottom at Z=0, long axis along X.)
# ----------------------------------------------------------------------
def beveled_box(L: float, W: float, H: float,
                *, bevel: float = 0.10) -> Part.Shape:
    """Public re-export of the internal ``_beveled_box`` helper.
    A centered (X, Y) box, Z = 0 .. H, with optional uniform chamfer."""
    return _beveled_box(L, W, H, bevel=bevel)


def make_mlcc(L: float, W: float, H: float,
              *, term_frac: float = 0.22,
              prefer_library: bool = True) -> Part.Shape:
    """MLCC capacitor body + 2 end caps. When ``prefer_library`` is
    True (default) AND (L, W, H) matches a known EIA cap size whose
    detailed body lives in ``docs/capacitors_parts/<name>.fcstd``,
    the high-detail library shape is returned (~6 solids incl.
    rounded end-cap fillets). Otherwise the simple parametric
    3-solid body is built. This is what keeps the DDR5 RDIMM and
    GPU HyperCard rendering the same cap geometry."""
    if prefer_library:
        match = _match_cap_lib_name(L, W, H)
        if match is not None:
            lib = _load_library_cap(match)
            if lib is not None:
                return lib.copy()
    return _make_mlcc(_CapSpec(L=L, W=W, H=H, term_frac=term_frac))


def make_polymer_bulk(L: float, W: float, H: float) -> Part.Shape:
    """Tantalum / polymer bulk capacitor body. Same factory as MLCC
    with a slightly larger end-cap fraction (real bulk caps have
    bigger metallised termination bands). Library shapes for the
    TANT_B/C/D sizes are picked up automatically when dims match."""
    match = _match_cap_lib_name(L, W, H)
    if match is not None:
        lib = _load_library_cap(match)
        if lib is not None:
            return lib.copy()
    return _make_mlcc(_CapSpec(L=L, W=W, H=H, term_frac=0.18))


def make_chip_resistor(L: float, W: float, H: float) -> Part.Shape:
    """Generic chip resistor: dark body in the centre, 2 light
    metallised end caps. Shape style is the same as an MLCC -- the
    body/end-cap split lets the renderer (or per-face DiffuseColor)
    paint the body matte-black and the terminations silver. Caller
    typically assigns ``ic_epoxy_black`` to the prototype and lets
    the GUI inherit; for true bicolor pass per-face colors via
    ``apply_default_visibility(face_colors=...)``.

    Note: chip resistors deliberately do NOT pull from the cap library
    (their body proportions differ from MLCCs -- shorter end caps,
    flatter top), so the parametric form is canonical."""
    spec = _CapSpec(L=L, W=W, H=H, term_frac=0.25)
    return _make_mlcc(spec)


def make_ic_block(L: float, W: float, H: float,
                  *, bevel: float = 0.10) -> Part.Shape:
    """Generic IC body (QFN/BGA/SPD/temp-sensor look) -- a bevelled
    box. Use this instead of raw ``Part.makeBox`` so the part picks
    up the same chamfer aesthetic as the rest of the library."""
    return _beveled_box(L, W, H,
                        bevel=min(bevel, 0.2 * min(L, W)))


def make_inductor_molded(L: float, W: float, H: float,
                         *, dome_frac: float = 0.30,
                         dome_h_frac: float = 0.15) -> Part.Shape:
    """Molded metal-alloy power inductor: bevelled body with a slightly
    raised central dome (the wire-bundle cap). Used for VRM phase
    inductors and DDR5 PMIC bucks. ``dome_frac`` controls dome radius
    as a fraction of ``min(L, W)``, ``dome_h_frac`` of body height."""
    body = _beveled_box(L, W, H, bevel=min(0.15, H * 0.15))
    dome_r = min(L, W) * dome_frac
    dome_h = H * dome_h_frac
    dome = Part.makeCylinder(dome_r, dome_h,
                             FreeCAD.Vector(0, 0, H),
                             FreeCAD.Vector(0, 0, 1))
    return body.fuse(dome)


def make_dram_fbga(L: float, W: float, H: float,
                   *, marking: bool = True) -> Part.Shape:
    """DDR5 / DDR4 DRAM FBGA package. Bevelled black body with an
    optional thin recessed marking plate on top (the visible
    laser-etched label area on real Samsung / Micron / SK Hynix
    DRAM). ``L`` is the long axis (typically vertical = "portrait"
    on a DIMM, so the caller may want to set the part's body width
    along PCB X and the part's body length along PCB Y -- this
    factory does NOT rotate; pass the dimensions in the orientation
    you want the long axis along the local X)."""
    body = _beveled_box(L, W, H, bevel=0.10)
    if marking:
        inset = 1.0
        if L > 2 * inset and W > 2 * inset:
            plate = Part.makeBox(
                L - 2 * inset, W - 2 * inset, 0.02,
                FreeCAD.Vector(-L / 2 + inset, -W / 2 + inset, H))
            body = body.fuse(plate)
    return body


# Register chip resistor and bulk polymer sizes in the COMPONENTS map
# so the GPU HyperCard placer can drop them by name too. (DDR5 builder
# calls the parametric factories directly because its sizes are in
# Params.)
def _register_extras(reg: Dict[str, ComponentSpec]) -> None:
    # Chip resistors -- standard EIA imperial sizes.
    _RES_SIZES = {
        "R0201": (0.60, 0.30, 0.30),
        "R0402": (1.00, 0.50, 0.40),
        "R0603": (1.60, 0.80, 0.45),
        "R0805": (2.00, 1.25, 0.55),
        "R1206": (3.20, 1.60, 0.55),
    }
    for name, (L, W, H) in _RES_SIZES.items():
        f = (lambda L=L, W=W, H=H: make_chip_resistor(L, W, H))
        reg[name] = ComponentSpec(name, f, "ic_black", _xy_extents(f()))

    # Polymer / tantalum bulk caps in addition to the existing
    # TANT_B/C/D entries: a "BULK_POLY" name that lines up with how
    # the DDR5 builder names its array (BulkPoly_Back).
    _BULK_SIZES = {
        "BULK_POLY_3216": (3.20, 1.60, 1.50),   # ~AVX TPS B-case style
        "BULK_POLY_6032": (6.00, 3.20, 2.50),
    }
    for name, (L, W, H) in _BULK_SIZES.items():
        f = (lambda L=L, W=W, H=H: make_polymer_bulk(L, W, H))
        reg[name] = ComponentSpec(name, f, "tantalum", _xy_extents(f()))

    # DDR5 DRAM FBGA -- one canonical 10.7 x 12.0 x 1.10 mm body so
    # the GPU HyperCard or any future board can drop a DDR5 die by
    # name. (Long axis = X; DIMM builders orient it portrait by
    # placing it with the long axis along world Y via rotation_deg=90.)
    f_dram = (lambda: make_dram_fbga(10.70, 12.00, 1.10))
    reg["DRAM_DDR5_FBGA"] = ComponentSpec(
        "DRAM_DDR5_FBGA", f_dram, "ic_black", _xy_extents(f_dram()))


_register_extras(COMPONENTS)


# ----------------------------------------------------------------------
#  Build a placed component (for the assembly builder)
# ----------------------------------------------------------------------
def build_placed(
    name: str,
    *,
    x: float, y: float, z_base: float = 0.0,
    rotation_deg: float = 0.0,
    flip: bool = False,
) -> Part.Shape:
    """Return a Part.Shape of component ``name`` translated to
    (x, y) and rotated by ``rotation_deg`` about Z. ``z_base`` is the
    world Z of the board surface (the bottom of the component will sit
    on that plane).

    When ``flip=True`` the part is reflected so its bottom is at
    ``+Z`` (component pointing down): use this for back-side
    placements where ``z_base`` is the PCB bottom Z and the component
    body extends to Z < z_base.
    """
    spec = COMPONENTS[name]
    shp = spec.factory()
    if flip:
        # Mirror about the XY plane: (x, y, z) -> (x, y, -z). Combined
        # with translate(z_base) this puts the bottom of the part AT
        # z_base and the body BELOW z_base -- correct for back-side.
        mflip = FreeCAD.Matrix()
        mflip.A33 = -1.0
        shp = shp.transformGeometry(mflip)
    if abs(rotation_deg) > 1e-9:
        rot = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rotation_deg),
        )
        shp = shp.transformed(rot.toMatrix())
    shp.translate(FreeCAD.Vector(x, y, z_base))
    return shp

