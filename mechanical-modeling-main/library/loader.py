"""Loader for library-grade parts (AGENTS.md section 17).

A library part is a standalone ``.FCStd`` under ``library/parts/``
authored as proper ``PartDesign::Body`` features (Sketch -> Pad ->
Chamfer/Fillet) with a ``Params`` spreadsheet driving every
dimension. Builders mount instances of these parts into their
assembly via cross-document ``App::Link``.

This module is intentionally tiny -- almost every reusable rule is
in AGENTS.md. The two functions here are the canonical mounting
helpers; everything else (placement, materials, hierarchy
containers) is the assembly builder's job.

The legacy ``component_library/`` module that returns baked
``Part.Shape`` compounds remains in use by builders that have not
yet been migrated, and will eventually be superseded one part at a
time. See AGENTS.md section 17 for the migration plan.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import FreeCAD


# Source-of-truth path for library .FCStd parts. Tests / non-default
# install layouts can override via the ``FREECAD_LIBRARY_PARTS_DIR``
# environment variable.
HERE = os.path.dirname(os.path.abspath(__file__))
PARTS_DIR = os.environ.get(
    "FREECAD_LIBRARY_PARTS_DIR",
    os.path.join(HERE, "parts"),
)


# Per-process cache: library document name -> opened FreeCAD.Document.
# Cross-document App::Link requires the source document to remain open
# in the same process; builders should call ``close_all_library_docs()``
# at the very end if they want a clean shutdown.
_OPEN_LIBRARY_DOCS: Dict[str, "FreeCAD.Document"] = {}


def part_path(name: str) -> str:
    """Return the absolute path of library part ``name``
    (e.g. ``"C0402"`` -> ``library/parts/C0402.FCStd``)."""
    return os.path.join(PARTS_DIR, f"{name}.FCStd")


def has_part(name: str) -> bool:
    """True iff ``library/parts/<name>.FCStd`` exists on disk."""
    return os.path.exists(part_path(name))


def open_library_part(name: str) -> "FreeCAD.Document":
    """Open (or return cached) the library document for part
    ``name``. The document is left OPEN -- cross-document App::Link
    instances in an assembly need the source to remain loaded in the
    same Python process."""
    if name in _OPEN_LIBRARY_DOCS:
        d = _OPEN_LIBRARY_DOCS[name]
        # Confirm it's still in FreeCAD's registry (user may have closed it).
        if d.Name in FreeCAD.listDocuments():
            return d
    path = part_path(name)
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Library part {name!r} not found at {path}. "
            f"Build it with library/build_{name.lower()}.py first.")
    d = FreeCAD.openDocument(path)
    _OPEN_LIBRARY_DOCS[name] = d
    return d


def close_all_library_docs() -> None:
    """Close every cached library document. Call at end-of-build to
    avoid leaking FreeCAD documents into subsequent test runs."""
    for d in list(_OPEN_LIBRARY_DOCS.values()):
        try:
            FreeCAD.closeDocument(d.Name)
        except Exception:
            pass
    _OPEN_LIBRARY_DOCS.clear()


def part_top_level_bodies(name: str) -> List[object]:
    """Return the visible top-level ``PartDesign::Body`` objects of
    library part ``name``, in document order. These are the objects
    an ``App::LinkGroup`` should link to in order to render the whole
    part."""
    d = open_library_part(name)
    out: List[object] = []
    for o in d.Objects:
        if o.TypeId != "PartDesign::Body":
            continue
        if getattr(o, "Visibility", True) is False:
            continue
        out.append(o)
    return out


def material_map_for(name: str) -> Dict[str, str]:
    """Return ``{objectName: materials-KEY}`` for library part ``name``, read
    from its ``RenderMat`` spreadsheet (written by
    ``build_helpers._write_render_mat``). Empty dict if the part predates the
    convention. This is how any consumer -- a single-part render OR an assembly
    that links this part -- pulls the part's AUTHORED appearance from the
    library, so it looks identical everywhere (AGENTS.md section 17)."""
    d = open_library_part(name)
    ss = next((o for o in d.Objects
               if getattr(o, "TypeId", "") == "Spreadsheet::Sheet"
               and o.Name == "RenderMat"), None)
    out: Dict[str, str] = {}
    if ss is None:
        return out
    i = 2
    while True:
        try:
            a = ss.get(f"A{i}")
        except Exception:
            break
        if not a:
            break
        try:
            out[str(a)] = str(ss.get(f"B{i}"))
        except Exception:
            pass
        i += 1
    return out


def link_part_into(
    asm_doc: "FreeCAD.Document",
    name: str,
    *,
    instance_name: str,
    placement: Optional["FreeCAD.Placement"] = None,
) -> object:
    """Mount one instance of library part ``name`` into ``asm_doc``.

    A library part may have multiple top-level bodies (e.g. an MLCC
    has a ceramic body + 2 end caps -- 3 PartDesign::Body roots).
    We wrap them in an ``App::LinkGroup`` so the whole part moves as
    a rigid unit. Each top-level body becomes one ``App::Link`` child.

    Returns the ``App::LinkGroup`` ready for the caller to nest under
    an ``App::Part`` container in its assembly hierarchy (AGENTS.md
    section 2.5 Rule 2).
    """
    bodies = part_top_level_bodies(name)
    if not bodies:
        raise RuntimeError(
            f"Library part {name!r} has no visible PartDesign::Body roots")

    grp = asm_doc.addObject("App::LinkGroup", instance_name)
    if placement is not None:
        grp.Placement = placement
    children = []
    for b in bodies:
        link = asm_doc.addObject(
            "App::Link", f"{instance_name}__{b.Name}")
        link.LinkedObject = b
        # An App::Link does NOT inherit the source object's local
        # Placement -- the linked geometry is re-anchored at the
        # link's own origin. Copy the source's Placement into the
        # link so multi-body parts (e.g. an MLCC with end caps
        # offset by +/-term_off) keep their internal layout intact.
        try:
            link.Placement = FreeCAD.Placement(b.Placement)
        except Exception:
            pass
        children.append(link)
    grp.ElementList = children
    return grp


def link_part_array(
    asm_doc: "FreeCAD.Document",
    name: str,
    *,
    instance_name: str,
    placements: List["FreeCAD.Placement"],
) -> Tuple[object, List[object]]:
    """Mount N instances of library part ``name`` into ``asm_doc``,
    one per ``placements`` entry. Returns (parent_container, links).

    Implementation note: a single ``App::Link`` with ``ElementCount=N``
    can only reference ONE source object. Multi-body library parts
    (like an MLCC's 3 bodies) need one Link-per-body, so for "N copies
    of a multi-body part" we need N LinkGroups, each with K child
    Links. The placements live on the LinkGroup. This is exactly the
    pattern from ``build_gpu_hypercard._materialise``.

    For SINGLE-body library parts (a one-piece IC body, a screw, a
    via), prefer wiring the caller to build a single ``App::Link``
    with ``ElementCount=N`` + ``PlacementList=...`` -- much smaller
    files. ``link_part_array`` here is the general fallback that
    always works.
    """
    parent = asm_doc.addObject("App::DocumentObjectGroup", instance_name)
    instances: List[object] = []
    for i, plc in enumerate(placements):
        grp = link_part_into(
            asm_doc, name,
            instance_name=f"{instance_name}_{i:04d}",
            placement=plc,
        )
        try:
            parent.addObject(grp)
        except Exception:
            parent.Group = list(parent.Group) + [grp]
        instances.append(grp)
    return parent, instances


#  Mounting a multi-root PACKAGE (FPGA / GPU) rather than a single part
# ----------------------------------------------------------------------
# A library *package* (VSVJ1760, MI350) is itself a feature-authored
# assembly with MANY top-level render roots: PartDesign bodies
# (Substrate, StiffenerRing, decoupling-cap rows), a Part::Cut (the
# logo-engraved die), and an App::Link (the BGA ball field). A single
# ``App::Link`` references only ONE source object, and ``link_part_into``
# only links ``PartDesign::Body`` roots -- so neither captures the whole
# package. We wrap every top-level solid root in one ``App::LinkGroup``
# (one ``App::Link`` per root) so the package moves as a rigid unit.
# This is the same pattern as ``build_ic_assembly._add_package`` /
# ``build_gpu_hypercard._place_package``, but sourced from
# ``library/parts/`` so the board links the canonical library copy.

# Top-level root TypeIds that carry renderable package geometry.
_PACKAGE_ROOT_TYPES = (
    "Part::Feature", "Part::Cut", "Part::Compound", "Part::Fuse",
    "PartDesign::Body", "App::Link",
)


def package_top_level_roots(name: str) -> List[object]:
    """Return the visible top-level render roots of library package
    ``name`` (bodies, booleans, ball-field links) -- everything an
    App::LinkGroup must link to render the whole package."""
    d = open_library_part(name)
    out: List[object] = []
    for o in d.Objects:
        # Skip objects owned by another object (sub-features, sketches).
        if getattr(o, "InList", None):
            continue
        if o.TypeId not in _PACKAGE_ROOT_TYPES:
            continue
        if getattr(o, "Visibility", True) is False:
            continue
        shp = getattr(o, "Shape", None)
        if shp is None or len(getattr(shp, "Solids", [])) == 0:
            # App::Link ball fields report Shape via the link; keep them.
            if o.TypeId != "App::Link":
                continue
        out.append(o)
    return out


def link_package_into(
    asm_doc: "FreeCAD.Document",
    name: str,
    *,
    instance_name: str,
    placement: Optional["FreeCAD.Placement"] = None,
) -> object:
    """Mount one instance of a multi-root library *package* (FPGA / GPU)
    into ``asm_doc`` as an ``App::LinkGroup`` placed at ``placement``.

    One ``App::Link`` child is created per top-level render root in the
    source package, so the whole package (substrate + frame + die +
    caps + BGA balls) moves rigidly. The source library document is
    left OPEN (cross-doc links need it loaded); call
    ``close_all_library_docs()`` at end-of-build.

    Returns the ``App::LinkGroup`` ready to nest under an ``App::Part``
    container in the assembly hierarchy (AGENTS.md section 2.5 Rule 2).
    """
    roots = package_top_level_roots(name)
    if not roots:
        raise RuntimeError(
            f"Library package {name!r} has no visible top-level roots")
    grp = asm_doc.addObject("App::LinkGroup", instance_name)
    try:
        grp.LinkMode = "Auto Delete"
    except Exception:
        pass
    if placement is not None:
        grp.Placement = placement
    children = []
    for r in roots:
        link = asm_doc.addObject("App::Link", f"{instance_name}__{r.Name}")
        link.LinkedObject = r
        children.append(link)
    grp.ElementList = children
    return grp


def list_parts() -> List[str]:
    """List every library part currently on disk (basenames without
    the .FCStd extension)."""
    if not os.path.isdir(PARTS_DIR):
        return []
    out = []
    for fn in sorted(os.listdir(PARTS_DIR)):
        if fn.lower().endswith(".fcstd"):
            out.append(os.path.splitext(fn)[0])
    return out

