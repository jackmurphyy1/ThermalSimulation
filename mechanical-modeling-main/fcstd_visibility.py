"""Post-process a saved .FCStd to inject a GuiDocument.xml controlling
the per-object default visibility, shape color, full PBR material, and
optional per-face DiffuseColor blobs.

Background: when FreeCAD is run headlessly (``FreeCAD.GuiUp == False``,
which is the case in our venv on macOS), ``doc.saveAs()`` writes only
``Document.xml`` plus the geometry .brp files into the FCStd zip. The
companion ``GuiDocument.xml`` is missing, so when the user opens the
file in the GUI, FreeCAD synthesises fresh ViewObjects with default
visibility -- which for PartDesign features defaults to HIDDEN. This
makes the model look empty until the user manually toggles each
top-level item's eye.

We work around this by appending a minimal ``GuiDocument.xml`` to the
zip after ``doc.saveAs()``. The XML can carry:

  * ``Visibility`` (App::PropertyBool)
  * ``ShapeColor`` (App::PropertyColor)            -- uniform legacy color
  * ``DiffuseColor`` (App::PropertyColorList)      -- one color per face
  * ``ShapeMaterial`` (App::PropertyMaterial)      -- legacy 6-tuple PBR

For per-face colors a binary blob file is added next to
``GuiDocument.xml`` in the same zip. The byte layout was derived from
FreeCAD 1.1's ``Mod/BIM/OfflineRenderingUtils.py`` to stay forward-
compatible.

Three helpers are provided:

  * :func:`write_gui_visibility` -- low-level: explicit per-object
    visibility / color / material / face-color settings.
  * :func:`build_default_visibility` -- inspect a live FreeCAD document
    and produce sensible default visibility & colors.
  * :func:`apply_default_visibility` -- one-shot convenience wrapper.
"""

from __future__ import annotations

import os
import shutil
import struct
import tempfile
import xml.sax.saxutils as _sx
import zipfile
from typing import Mapping, Optional, Tuple, Dict, Sequence, Any


Color = Tuple[float, float, float]


# ----------------------------------------------------------------------
#  Color encoding helpers
# ----------------------------------------------------------------------
def _color_attr(rgb: Color) -> str:
    """Convert (r, g, b) floats in [0,1] to FreeCAD's RGBA-packed uint."""
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    a = 0  # opaque
    packed = (r << 24) | (g << 16) | (b << 8) | a
    return str(packed)


def _color_attr_rgbaf(rgb: Color, alpha: float = 1.0) -> str:
    """Encode (r,g,b) + alpha as an unsigned int in FreeCAD's
    PropertyMaterial sub-color format (same RGBA packing)."""
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    a = max(0, min(255, int(round(alpha * 255))))
    return str((r << 24) | (g << 16) | (b << 8) | a)


def _diffuse_color_blob(colors: Sequence[Color]) -> bytes:
    """Build the binary blob for an App::PropertyColorList. The layout
    (verified against FreeCAD 1.1 BIM OfflineRenderingUtils) is:

        uint32 LE  : number of colors
        for each color:
            byte A, byte B, byte G, byte R    -- ABGR order

    ``A`` is the "transparency" byte (0 = opaque).
    """
    buf = bytearray(struct.pack("<I", len(colors)))
    for c in colors:
        r = max(0, min(255, int(round(c[0] * 255))))
        g = max(0, min(255, int(round(c[1] * 255))))
        b = max(0, min(255, int(round(c[2] * 255))))
        a = 0  # opaque
        buf += bytes([a, b, g, r])
    return bytes(buf)


# ----------------------------------------------------------------------
#  GuiDocument.xml generation
# ----------------------------------------------------------------------
def _material_xml(mat: Any) -> str:
    """Render an ``App::PropertyMaterial`` entry from a
    ``materials.Material`` instance OR a 6-tuple
    ``(ambient, diffuse, specular, emissive, shininess, transparency)``.
    """
    if hasattr(mat, "as_property_material_tuple"):
        amb, dif, spc, emi, shn, trn = mat.as_property_material_tuple()
    else:
        amb, dif, spc, emi, shn, trn = mat  # raw 6-tuple
    return (
        '<Property name="ShapeMaterial" type="App::PropertyMaterial">'
        '<PropertyMaterial'
        f' ambientColor="{_color_attr_rgbaf(amb)}"'
        f' diffuseColor="{_color_attr_rgbaf(dif)}"'
        f' specularColor="{_color_attr_rgbaf(spc)}"'
        f' emissiveColor="{_color_attr_rgbaf(emi)}"'
        f' shininess="{float(shn):.6f}"'
        f' transparency="{float(trn):.6f}"'
        '/>'
        '</Property>'
    )


def write_gui_visibility(
    fcstd_path: str,
    visibility: Mapping[str, bool],
    colors: Optional[Mapping[str, Color]] = None,
    materials: Optional[Mapping[str, Any]] = None,
    face_colors: Optional[Mapping[str, Sequence[Color]]] = None,
) -> None:
    """Inject/replace ``GuiDocument.xml`` (and any color blobs) inside an
    .FCStd zip so the listed objects get the desired visibility, shape
    color, PBR material, and per-face DiffuseColor on next GUI open.

    Args:
        fcstd_path:  path to the .FCStd file (modified in place).
        visibility:  ``{obj_name: True|False}``. Drives which ViewProvider
            entries are emitted; any other objects fall back to type
            defaults at GUI open time.
        colors:      ``{obj_name: (r, g, b)}`` uniform ShapeColor in [0..1].
        materials:   ``{obj_name: Material | 6-tuple}`` full PBR material.
        face_colors: ``{obj_name: [(r,g,b), ...]}`` per-face DiffuseColor.
            Length must equal ``len(obj.Shape.Faces)`` for the override
            to render correctly.
    """
    colors = dict(colors or {})
    materials = dict(materials or {})
    face_colors = dict(face_colors or {})

    all_names = set(visibility) | set(colors) | set(materials) | set(face_colors)
    color_blobs: Dict[str, bytes] = {}

    vp_entries = []
    for name in sorted(all_names):
        vis = visibility.get(name, True)
        props: list[str] = [
            '<Property name="Visibility" type="App::PropertyBool">'
            f'<Bool value="{"true" if vis else "false"}"/>'
            '</Property>'
        ]
        if name in colors:
            props.append(
                '<Property name="ShapeColor" type="App::PropertyColor">'
                f'<PropertyColor value="{_color_attr(colors[name])}"/>'
                '</Property>'
            )
        if name in materials:
            props.append(_material_xml(materials[name]))
        if name in face_colors:
            blob_name = f"DiffuseColor_{name}"
            color_blobs[blob_name] = _diffuse_color_blob(face_colors[name])
            props.append(
                '<Property name="DiffuseColor" type="App::PropertyColorList">'
                f'<ColorList file="{blob_name}"/>'
                '</Property>'
            )
        vp_entries.append(
            f'<ViewProvider name="{_sx.escape(name)}" expanded="0">'
            f'<Properties Count="{len(props)}">{"".join(props)}</Properties>'
            f'</ViewProvider>'
        )

    gui_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE FreeCAD>\n'
        '<Document SchemaVersion="1">\n'
        '  <Properties Count="0"/>\n'
        f'  <ViewProviderData Count="{len(vp_entries)}">\n'
        + "\n".join(f"    {e}" for e in vp_entries) + "\n"
        '  </ViewProviderData>\n'
        '  <Camera settings=""/>\n'
        '</Document>\n'
    )

    src = fcstd_path
    original_mode = os.stat(src).st_mode
    tmp_fd, tmp_path = tempfile.mkstemp(
        suffix=".FCStd", dir=os.path.dirname(src) or ".",
    )
    os.close(tmp_fd)
    regen_names = {"GuiDocument.xml"} | set(color_blobs)
    try:
        with zipfile.ZipFile(src, "r") as zin, \
             zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in regen_names:
                    continue
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("GuiDocument.xml", gui_xml)
            for blob_name, blob in color_blobs.items():
                zout.writestr(blob_name, blob)
        os.chmod(tmp_path, original_mode)
        shutil.move(tmp_path, src)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ============================================================
#  Auto-defaults driven by a live FreeCAD document
# ============================================================
_ALWAYS_HIDDEN_TYPES = {
    "Sketcher::SketchObject",
    "PartDesign::Plane",
    "PartDesign::Line",
    "PartDesign::Point",
    "PartDesign::CoordinateSystem",
    "App::Origin",
    "App::Plane",
    "App::Line",
}

# Pure container types -- they own children but don't carry their own
# renderable Shape. For visibility purposes, an object nested inside one
# of these is still "logically top-level" (its only parent is structural,
# not a geometric consumer like a Part::Cut or PartDesign::Body).
_CONTAINER_TYPES = {
    "App::Part",
    "App::DocumentObjectGroup",
    "App::LinkGroup",
    "Assembly::AssemblyObject",
    "Assembly::AssemblyLink",
}


def _is_logical_root(obj) -> bool:
    """True if ``obj``'s only parents are pure containers (or it has no
    parents). This is what we want for "should this be visible by
    default?" -- being grouped under an App::Part / Assembly does NOT
    mean the object is consumed by a feature; it's just structural."""
    if not obj.InList:
        return True
    return all(p.TypeId in _CONTAINER_TYPES for p in obj.InList)



def build_default_visibility(
    doc,
    *,
    superseded: Optional[Mapping[str, str]] = None,
    extra_colors: Optional[Mapping[str, Color]] = None,
) -> Tuple[Dict[str, bool], Dict[str, Color]]:
    """Inspect a FreeCAD document and produce sensible default visibility
    and color maps for :func:`write_gui_visibility`.

    Rules:
      * Every ``PartDesign::Body``: visible. Its *Tip*: visible. Every
        other feature in the body: hidden. Sketches/datum planes: hidden.
      * "Logically top-level" (no parents OR only container parents like
        ``App::Part`` / ``Assembly::AssemblyObject`` / ``App::LinkGroup``)
        ``Part::Feature``/``Part::Cut``/``Part::Fuse``/``Part::Compound``/
        ``App::Link``: visible.
      * Pure container types (``App::Part``, ``App::LinkGroup``,
        ``Assembly::AssemblyObject``, ...): visible so the whole subtree
        renders. Their children's visibility is decided by the rules
        above (so an App::Part full of App::Links works correctly).
      * ``Spreadsheet::Sheet``: visible.
      * If a body is *superseded* by another object (e.g. ``SiliconDie``
        is replaced by ``Part::Cut`` ``SiliconDie_Logo``), the underlying
        body is hidden so we don't render duplicate geometry on top.
    """
    superseded = dict(superseded or {})
    extra_colors = dict(extra_colors or {})

    visibility: Dict[str, bool] = {}
    colors: Dict[str, Color] = {}

    for o in doc.Objects:
        tid = o.TypeId
        if tid in _ALWAYS_HIDDEN_TYPES:
            visibility[o.Name] = False
            continue
        if tid == "Spreadsheet::Sheet":
            visibility[o.Name] = True
            continue
        if tid in _CONTAINER_TYPES:
            # Container itself is always visible; its children are
            # visited independently below.
            visibility[o.Name] = True
            continue
        if tid == "PartDesign::Body":
            visibility[o.Name] = True
            tip = getattr(o, "Tip", None)
            tip_name = tip.Name if tip is not None else None
            for f in o.Group:
                if f.TypeId in _ALWAYS_HIDDEN_TYPES:
                    visibility[f.Name] = False
                else:
                    visibility[f.Name] = (f.Name == tip_name)
            continue
        # Logically top-level Part::* and App::Link become visible
        # (an object whose only parents are containers counts as top-level
        # for rendering purposes).
        if _is_logical_root(o) and (tid.startswith("Part::")
                                    or tid.startswith("App::Link")):
            visibility[o.Name] = True
            continue
        if o.Name not in visibility:
            visibility[o.Name] = False


    for hidden_name, visible_name in superseded.items():
        if doc.getObject(visible_name) is not None and \
           doc.getObject(hidden_name) is not None:
            visibility[hidden_name] = False
            visibility[visible_name] = True

    colors.update(extra_colors)
    return visibility, colors


def apply_default_visibility(
    doc,
    output_path: str,
    *,
    superseded: Optional[Mapping[str, str]] = None,
    extra_colors: Optional[Mapping[str, Color]] = None,
    materials: Optional[Mapping[str, Any]] = None,
    face_colors: Optional[Mapping[str, Sequence[Color]]] = None,
) -> None:
    """One-shot convenience: build defaults from ``doc`` and inject them
    into ``output_path``. Recommended entry point for builders.

    Args:
        doc, output_path: usual.
        superseded:  ``{hidden_body_name: visible_replacement_name}``.
        extra_colors: ``{obj_name: (r,g,b)}`` uniform ShapeColor overrides.
        materials:   ``{obj_name: materials.Material | 6-tuple}`` for PBR.
            When a material is provided we ALSO emit a derived ShapeColor
            (= material.diffuse) so non-1.1 viewers still display the
            right hue.
        face_colors: ``{obj_name: [(r,g,b), ...]}`` per-face DiffuseColor.
            Length must equal ``len(obj.Shape.Faces)``.

    Example::

        apply_default_visibility(
            doc, output_path,
            superseded={"SiliconDie": "SiliconDie_Logo"},
            materials={
                "Substrate":       MATERIALS["solder_mask_green"],
                "StiffenerRing":   MATERIALS["nickel_steel"],
                "SiliconDie_Logo": MATERIALS["silicon_die"],
                "DecouplingCaps":  MATERIALS["mlcc_ceramic"],
                "BgaBalls":        MATERIALS["sac305_solder"],
            },
        )
    """
    visibility, colors = build_default_visibility(
        doc, superseded=superseded, extra_colors=extra_colors,
    )
    merged_colors = dict(colors)
    if materials:
        for name, mat in materials.items():
            if name in merged_colors:
                continue
            if hasattr(mat, "diffuse"):
                merged_colors[name] = mat.diffuse
            elif isinstance(mat, (list, tuple)) and len(mat) >= 2:
                merged_colors[name] = mat[1]
    write_gui_visibility(
        output_path, visibility, merged_colors,
        materials=materials, face_colors=face_colors,
    )

