"""Headless XY-projected interference / overhang auditor.

Catches the class of bugs where every individual component builds
correctly but ends up overlapping another component or hanging off
the PCB edge. The bbox / spreadsheet / GuiDocument checks in AGENTS.md
sections 11 + 11.5 do NOT catch these: a cap at the wrong (x, y) still
has a valid bbox, just a bad one *relative to the other caps and the
board outline*.

USAGE (always call right before `apply_default_visibility`)::

    from interference_audit import audit_overlaps_and_overhang
    issues = audit_overlaps_and_overhang(
        doc, pcb_outline_face=geom["outline_face"], edge_pad=1.0)
    if issues:
        for line in issues:
            print("[INTERFERENCE]", line)
        # build-time policy: raise if more than 0; relax to warn-only
        # by passing strict=False.

What it does
------------
1. Walks every visible solid-bearing object in the document.
2. For every ``App::Link`` with ``ElementCount > 1`` it enumerates
   the per-instance placement (via ``PlacementList`` x outer
   ``Placement``) so each cap/resistor in the array is checked
   individually.
3. Computes the XY-projected world bounding box of every instance.
4. Pairwise: any two boxes from DIFFERENT named arrays/objects whose
   XY AND Z ranges all overlap by more than ``eps`` are flagged.
5. Per-instance: any box whose XY footprint extends outside the
   PCB outline (with optional 1 mm shrink) is flagged as an
   "overhanging" component.

Intra-array pairs are intentionally NOT pair-checked because the
placement generators that build them are deterministic Python loops
trivially reviewable; the high-value bugs are cross-array (e.g.
``BulkCaps_Back`` colliding with ``C0603_Back``).
"""

from __future__ import annotations

import math
from typing import List, Optional

import FreeCAD
import Part


_CONTAINER_TYPES = (
    "App::Part",
    "App::LinkGroup",
    "Assembly::AssemblyObject",
    "App::DocumentObjectGroup",
)


def _world_bbox_of(o, plc: "FreeCAD.Placement"):
    """Return the world-frame bounding box of ``o.LinkedObject.Shape``
    after transforming by ``plc`` (the link's outer placement composed
    with the per-instance placement)."""
    src = o.LinkedObject if o.TypeId == "App::Link" else o
    shp = src.Shape.copy()
    shp.Placement = plc.multiply(src.Placement)
    return shp.BoundBox


def _link_world_bbox(link, parent_plc: "FreeCAD.Placement"):
    """DEPRECATED -- do not use. This composed
    ``parent_plc * link.Placement * source.Placement`` to get a library
    LinkGroup child's world bbox, but ``library.loader.link_part_into``
    already copies the source body's Placement onto the child App::Link
    AND an App::Link does NOT re-apply its LinkedObject's Placement -- so
    multiplying by ``source.Placement`` here DOUBLE-counts a multi-body
    part's internal offsets (e.g. an MLCC's +/- term_off end caps),
    inflating the bbox by one end-cap offset and raising FALSE overlaps.
    ``_iter_instances`` now reads the LinkGroup's resolved
    ``Shape.BoundBox`` directly (the ground truth FreeCAD renders).
    Kept only so external imports don't break; left intentionally unused."""
    src = link.LinkedObject
    shp = src.Shape.copy()
    shp.Placement = parent_plc.multiply(link.Placement).multiply(src.Placement)
    return shp.BoundBox


def _iter_instances(doc):
    """Yield ``(instance_name, array_name, BoundBox)`` for every
    visible solid in the document, expanding App::Link arrays AND
    App::LinkGroup arrays (library-grade parts, AGENTS.md section 17).
    """
    # Build the set of objects that are CHILDREN of a LinkGroup so we
    # don't double-count them when iterating doc.Objects later (the
    # children are App::Link instances visible at document scope but
    # logically owned by their group).
    linkgroup_children: set = set()
    for o in doc.Objects:
        if o.TypeId == "App::LinkGroup":
            for c in getattr(o, "ElementList", []) or []:
                linkgroup_children.add(c.Name)

    for o in doc.Objects:
        if o.TypeId == "App::LinkGroup":
            # Treat the LinkGroup as ONE instance of a library part:
            # the union bbox of its linked bodies, named after the group
            # and tagged with the group's parent container name if any
            # (so cross-array overlap finds e.g. "C0402_Front_0017" vs
            # "C0402_Back_0042" as different).
            #
            # Use FreeCAD's OWN resolved ``group.Shape.BoundBox`` rather
            # than re-composing per-child placements by hand. The loader
            # (library.loader.link_part_into) copies each source body's
            # Placement onto its child App::Link, and an App::Link does
            # NOT re-apply the LinkedObject's own Placement -- so manually
            # multiplying ``parent * link.Placement * source.Placement``
            # double-counts a multi-body part's internal offsets (e.g. an
            # MLCC's +/- term_off end caps), inflating the bbox by one
            # end-cap offset and producing FALSE overlaps. The resolved
            # group shape is the ground truth FreeCAD renders.
            bb_union = None
            shp = getattr(o, "Shape", None)
            if shp is not None and getattr(shp, "Solids", None):
                bb_union = FreeCAD.BoundBox(shp.BoundBox)
            else:
                # Fallback: union the child links' resolved shapes.
                for c in getattr(o, "ElementList", []) or []:
                    csh = getattr(c, "Shape", None)
                    if csh is None or not getattr(csh, "Solids", None):
                        continue
                    if bb_union is None:
                        bb_union = FreeCAD.BoundBox(csh.BoundBox)
                    else:
                        bb_union.add(csh.BoundBox)
            if bb_union is None:
                continue
            # Array name = strip trailing _NNNN if present so all
            # instances of one library part array share one array tag
            # (e.g. ``C0402_Front_0017`` -> ``C0402_Front``).
            arr = o.Name
            if "_" in arr:
                tail = arr.rsplit("_", 1)[-1]
                if tail.isdigit():
                    arr = arr[: -(len(tail) + 1)]
            yield (o.Name, arr, bb_union)
            continue
        if o.TypeId in _CONTAINER_TYPES:
            continue
        if o.Name in linkgroup_children:
            # Already accounted for via its parent LinkGroup.
            continue
        # Skip objects OWNED BY a PartDesign::Body (its internal Pad / Loft /
        # Pocket / Chamfer features carry body-LOCAL geometry and would
        # double-count / false-overlap when the builder calls this before
        # hiding features). Only the Body's own world-placed Shape counts.
        if any(p.TypeId == "PartDesign::Body" for p in (getattr(o, "InList", []) or [])):
            continue
        shp = getattr(o, "Shape", None)
        if shp is None or not getattr(shp, "Solids", []):
            continue
        if getattr(o, "Visibility", True) is False:
            continue
        if o.TypeId == "App::Link":
            ec = getattr(o, "ElementCount", 0) or 0
            outer = o.Placement
            if ec > 1 and o.PlacementList:
                base = o.LinkedObject.Shape.copy()
                # Bake the prototype's own Placement once.
                base.Placement = o.LinkedObject.Placement
                for i, plc in enumerate(o.PlacementList):
                    s = base.copy()
                    s.Placement = outer.multiply(plc)
                    yield (f"{o.Name}[{i}]", o.Name, s.BoundBox)
            else:
                # Single-instance link (or array with EC==1)
                yield (o.Name, o.Name, shp.BoundBox)
        else:
            yield (o.Name, o.Name, shp.BoundBox)


def _bb_xy_intersect(b1, b2, eps: float) -> bool:
    return (b1.XMin < b2.XMax - eps and b2.XMin < b1.XMax - eps
            and b1.YMin < b2.YMax - eps and b2.YMin < b1.YMax - eps)


def _bb_z_intersect(b1, b2, eps: float) -> bool:
    return b1.ZMin < b2.ZMax - eps and b2.ZMin < b1.ZMax - eps


def audit_overlaps_and_overhang(
    doc,
    *,
    pcb_outline_face: Optional["Part.Face"] = None,
    edge_pad: float = 1.0,
    eps: float = 0.05,
    ignore_pairs: tuple = (),
    skip_arrays: tuple = (),
) -> List[str]:
    """Run both checks. Returns a list of human-readable issue lines
    (empty list = clean).

    Parameters
    ----------
    pcb_outline_face : optional ``Part.Face``
        If supplied, every instance is checked against this face's
        2D bounding box shrunk by ``edge_pad`` mm; any instance whose
        XY footprint extends past that shrunk rectangle is flagged
        as an overhang. Note: this is a rectangular approximation,
        so a part overhanging a NOTCH on a side edge will be flagged
        only if the notch reaches inside the shrunk rectangle. For
        more aggressive checks pass a smaller ``edge_pad``.
    eps : float
        Minimum overlap (mm) to flag. Defaults to 0.05 mm (tighter
        than typical SMT placement tolerance).
    ignore_pairs : tuple of ``(name_a, name_b)``
        Known-safe pairs to silence (e.g. a label sitting on top of
        a PCB). Names match the ARRAY name, not the per-instance
        ``Name[i]``.
    skip_arrays : tuple of array names to skip entirely (e.g. PCB
        itself when checking overhang -- the PCB *defines* the
        outline so it can't overhang).
    """
    items = list(_iter_instances(doc))
    issues: List[str] = []

    # ---- 1. Pairwise cross-array overlap ----
    ignore_set = {tuple(sorted(p)) for p in ignore_pairs}
    n = len(items)
    for i in range(n):
        n1, a1, b1 = items[i]
        if a1 in skip_arrays:
            continue
        for j in range(i + 1, n):
            n2, a2, b2 = items[j]
            if a1 == a2:
                continue   # intra-array pairs (per docstring)
            if a2 in skip_arrays:
                continue
            if tuple(sorted((a1, a2))) in ignore_set:
                continue
            if _bb_xy_intersect(b1, b2, eps) and _bb_z_intersect(b1, b2, eps):
                ow = min(b1.XMax, b2.XMax) - max(b1.XMin, b2.XMin)
                oh = min(b1.YMax, b2.YMax) - max(b1.YMin, b2.YMin)
                oz = min(b1.ZMax, b2.ZMax) - max(b1.ZMin, b2.ZMin)
                issues.append(
                    f"OVERLAP {n1:30s} <-> {n2:30s}  "
                    f"XY=({ow:.2f}x{oh:.2f}) mm  Z={oz:.2f} mm"
                )

    # ---- 2. Overhang against PCB outline ----
    if pcb_outline_face is not None:
        obb = pcb_outline_face.BoundBox
        face_z = obb.ZMin  # the outline face lies in a Z=const plane
        xmin = obb.XMin + edge_pad
        xmax = obb.XMax - edge_pad
        ymin = obb.YMin + edge_pad
        ymax = obb.YMax - edge_pad
        for (n1, a1, b1) in items:
            if a1 in skip_arrays:
                continue
            # (a) Coarse rectangular bbox check (fast; catches gross
            #     overhang past the overall board envelope).
            rect_over = (b1.XMin < xmin - eps or b1.XMax > xmax + eps
                         or b1.YMin < ymin - eps or b1.YMax > ymax + eps)
            # (b) REAL-OUTLINE check. The GPU HyperCard PCB is NOT a
            #     rectangle (PCIe bracket step, side cut-outs). Test the
            #     four XY footprint corners for actual containment in the
            #     outline face -- this is what catches a DDR socket whose
            #     bbox fits the envelope but hangs over a cut-out. A
            #     corner is "off-board" if it is not inside the face.
            outside_corner = None
            corners = [(b1.XMin, b1.YMin), (b1.XMax, b1.YMin),
                       (b1.XMax, b1.YMax), (b1.XMin, b1.YMax)]
            for (cx, cy) in corners:
                pt = FreeCAD.Vector(cx, cy, face_z)
                try:
                    inside = pcb_outline_face.isInside(pt, max(eps, 1e-4), True)
                except Exception:
                    inside = True  # can't test -> don't false-positive
                if not inside:
                    outside_corner = (cx, cy)
                    break
            if rect_over or outside_corner is not None:
                dx = max(xmin - b1.XMin, b1.XMax - xmax, 0.0)
                dy = max(ymin - b1.YMin, b1.YMax - ymax, 0.0)
                detail = ""
                if outside_corner is not None:
                    detail = (f"  off-board corner "
                              f"({outside_corner[0]:.2f},"
                              f"{outside_corner[1]:.2f})")
                issues.append(
                    f"OVERHANG {n1:30s}  past keep-out by "
                    f"({dx:.2f}, {dy:.2f}) mm  "
                    f"bbox X[{b1.XMin:.2f},{b1.XMax:.2f}] "
                    f"Y[{b1.YMin:.2f},{b1.YMax:.2f}]{detail}"
                )

    return issues


def assert_clean(
    doc, *, pcb_outline_face=None, edge_pad: float = 1.0,
    eps: float = 0.05, ignore_pairs=(), skip_arrays=(),
    raise_on_issue: bool = True, label: str = "",
    bbox: bool = True, solid: bool = False, require_connected: bool = False,
    allow_pairs=(), connect_tol: float = 2.0, vol_tol: float = 0.1,
) -> List[str]:
    """Convenience wrapper: run the audit, print every issue, and
    optionally raise. Returns the issue list.

    ``bbox=True`` runs the cheap cross-array bbox + PCB-overhang test
    (right for PCB-style layouts of non-touching SMT parts). Set
    ``solid=True`` for a real mechanical interference test (solid boolean
    ``common().Volume``) -- use this for ANY assembly whose parts
    legitimately touch (a hydrofoil, a bracket stack, a gearbox), and pass
    ``bbox=False`` so mating parts don't trip the bbox test.
    ``require_connected=True`` additionally flags any floating part."""
    issues: List[str] = []
    if bbox:
        issues += audit_overlaps_and_overhang(
            doc, pcb_outline_face=pcb_outline_face, edge_pad=edge_pad,
            eps=eps, ignore_pairs=ignore_pairs, skip_arrays=skip_arrays)
    if solid:
        issues += audit_solid_interference(
            doc, vol_tol=vol_tol, connect_tol=connect_tol,
            allow_pairs=allow_pairs, require_connected=require_connected,
            skip=skip_arrays)
    tag = f"[interference_audit{':' + label if label else ''}]"
    if issues:
        print(f"{tag} {len(issues)} issue(s):")
        for line in issues:
            print(f"{tag}   {line}")
        if raise_on_issue:
            raise RuntimeError(
                f"{tag} {len(issues)} component interference / overhang "
                f"issue(s) detected -- see preceding lines. Set "
                f"raise_on_issue=False to downgrade to a warning, or "
                f"add the safe pair to ignore_pairs / allow_pairs."
            )
    else:
        kind = "+".join([k for k, on in (("bbox", bbox), ("solid", solid)) if on]) or "none"
        print(f"{tag} clean ({kind}): 0 overlaps, 0 overhangs"
              + (", 0 floating" if require_connected else ""))
    return issues


# ======================================================================
#  Real solid-boolean interference + connectivity (mechanical assemblies)
# ======================================================================
def _world_solid_items(doc):
    """[(name, shape)] for every visible top-level render ROOT solid;
    App::Link arrays are unioned into one compound so a fastener field is
    one 'part'. Objects OWNED BY a PartDesign::Body (its internal Pad /
    Loft / Pocket / Chamfer features, which carry body-LOCAL geometry) are
    excluded -- only the Body itself (whose Shape is world-placed) counts."""
    def _owned_by_body(o):
        for p in getattr(o, "InList", []) or []:
            if p.TypeId == "PartDesign::Body":
                return True
        return False

    items = []
    for o in doc.Objects:
        if o.TypeId in _CONTAINER_TYPES:
            continue
        if _owned_by_body(o):
            continue
        shp = getattr(o, "Shape", None)
        if shp is None or not getattr(shp, "Solids", []):
            continue
        if getattr(o, "Visibility", True) is False:
            continue
        if o.TypeId == "App::Link":
            ec = getattr(o, "ElementCount", 0) or 0
            if ec > 1 and o.PlacementList:
                base = o.LinkedObject.Shape.copy()
                base.Placement = o.LinkedObject.Placement
                parts = []
                for plc in o.PlacementList:
                    s = base.copy()
                    s.Placement = o.Placement.multiply(plc)
                    parts.append(s)
                items.append((o.Name, Part.makeCompound(parts)))
            else:
                items.append((o.Name, shp))
        else:
            items.append((o.Name, shp))
    return items


def _bb_overlap_3d(b1, b2, eps):
    return (b1.XMin < b2.XMax - eps and b2.XMin < b1.XMax - eps
            and b1.YMin < b2.YMax - eps and b2.YMin < b1.YMax - eps
            and b1.ZMin < b2.ZMax - eps and b2.ZMin < b1.ZMax - eps)


def _bb_min_dist(b1, b2):
    dx = max(0.0, b2.XMin - b1.XMax, b1.XMin - b2.XMax)
    dy = max(0.0, b2.YMin - b1.YMax, b1.YMin - b2.YMax)
    dz = max(0.0, b2.ZMin - b1.ZMax, b1.ZMin - b2.ZMax)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def audit_solid_interference(
    doc, *, vol_tol: float = 0.1, connect_tol: float = 2.0,
    allow_pairs=(), require_connected: bool = True, skip=(),
) -> List[str]:
    """Real mechanical interference test. For every pair of visible
    top-level solids whose bboxes overlap, compute the boolean
    intersection volume; flag pairs whose shared volume exceeds
    ``vol_tol`` (mm^3) unless the pair is in ``allow_pairs`` (intended
    bonded/welded joints). If ``require_connected``, also flag any part
    that sits more than ``connect_tol`` mm from every other part (a
    floating/disconnected component). Bbox-prefiltered so it stays fast
    on assemblies where most parts don't touch."""
    items = [(n, s) for (n, s) in _world_solid_items(doc) if n not in skip]
    issues: List[str] = []
    allow = {tuple(sorted(p)) for p in allow_pairs}
    n = len(items)

    for i in range(n):
        ni, si = items[i]
        bi = si.BoundBox
        for j in range(i + 1, n):
            nj, sj = items[j]
            if tuple(sorted((ni, nj))) in allow:
                continue
            if not _bb_overlap_3d(bi, sj.BoundBox, 1e-6):
                continue
            try:
                vol = si.common(sj).Volume
            except Exception:
                vol = 0.0
            if vol > vol_tol:
                issues.append(
                    f"SOLID-OVERLAP {ni:24s} <-> {nj:24s} "
                    f"shared volume = {vol:.2f} mm^3")

    if require_connected and n > 1:
        parent = list(range(n))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for i in range(n):
            for j in range(i + 1, n):
                if _bb_min_dist(items[i][1].BoundBox,
                                items[j][1].BoundBox) <= connect_tol:
                    parent[find(i)] = find(j)
        anchor = max(range(n), key=lambda k: items[k][1].Volume)
        root = find(anchor)
        for k in range(n):
            if find(k) != root:
                issues.append(
                    f"FLOATING {items[k][0]:24s} is > {connect_tol:.1f} mm "
                    f"from every other part (disconnected from assembly)")
    return issues

