"""
4-port MMC Sr-to-Jr Adapter — FreeCAD Generator
================================================

This builder derives a 4-port version from the supplied 2-port reference
FreeCAD solid in ``docs/2-port MMC Sr-Jr.FCStd``.

The reference file is an imported ``Part::Feature`` solid with no PartDesign
history. To preserve the exact port geometry and outline details, this script
uses a robust geometry-copy workflow:

  1. Open the 2-port source solid.
  2. Slice it along X into:
       * left end cap
       * one pitch-wide repeated port cell
       * right end cap
  3. Repeat the cell 4 times at the same center-to-center pitch as the
     source (3.90 mm, measured from the two source port centers at
     X=1.95 and X=5.85).
  4. Move the right cap to the new end.
  5. Fuse everything into one final solid.

This keeps the same features between ports and same end/outline features as
the source without trying to reverse-engineer 1500 imported faces into
PartDesign sketches.

Run:
    ~/.venvs/freecad-parametric-3.11/bin/python build_mmc_sr_jr_4port.py

Output:
    output/MMC_Sr-Jr_4port.FCStd
"""

from __future__ import annotations

import os
from pathlib import Path

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part


PROJECT_ROOT = Path(__file__).resolve().parent
# Per-part layout (projects/mmc_sr_jr/) with legacy docs/ + output/
# fallback -- see AGENTS.md section 19. The 2-port source is shared by
# the 4-port and 6-port builders, so it lives under one mmc_sr_jr part.
import project_paths
DEFAULT_SOURCE = Path(project_paths.input_path("mmc_sr_jr", "2-port MMC Sr-Jr.FCStd"))
DEFAULT_OUTPUT = Path(project_paths.output_path("mmc_sr_jr", "MMC_Sr-Jr_4port.FCStd"))


def _first_shape_object(doc):
    """Return the first document object with a non-empty solid shape."""
    for obj in doc.Objects:
        shp = getattr(obj, "Shape", None)
        if shp is not None and len(shp.Solids):
            return obj
    raise RuntimeError("No solid shape found in source FreeCAD document")


def _clip_shape_x(shape, x0: float, x1: float, yz_margin: float = 2.0):
    """Boolean-intersect ``shape`` with an X-aligned box [x0, x1].

    The Y/Z dimensions are expanded beyond the source shape's bounding box
    by ``yz_margin``. The resulting shape is a slice of the original solid.
    """
    if x1 <= x0:
        raise ValueError(f"Invalid X clip interval: {x0} .. {x1}")
    bb = shape.BoundBox
    box = Part.makeBox(
        x1 - x0,
        bb.YLength + 2 * yz_margin,
        bb.ZLength + 2 * yz_margin,
        FreeCAD.Vector(x0, bb.YMin - yz_margin, bb.ZMin - yz_margin),
    )
    clipped = shape.common(box)
    if not clipped.Solids:
        raise RuntimeError(f"X slice {x0:.3f}..{x1:.3f} produced no solid")
    return clipped


def _build_multi_port_shape(
    source_shape,
    *,
    source_port_count: int,
    target_port_count: int,
    first_port_center_x: float,
    port_pitch: float,
):
    """Build a target-port-count adapter by repeating the source pitch cell.

    For the supplied source:
      source_port_count = 2
      first_port_center_x = 1.95
      port_pitch = 3.90

    The first pitch cell spans from first_center - pitch/2 to
    first_center + pitch/2 (0.00 .. 3.90 in source coordinates). The left
    cap is everything before that, and the right cap is everything after the
    last source pitch cell.
    """
    if source_port_count < 2:
        raise ValueError("source_port_count must be at least 2")
    if target_port_count < source_port_count:
        raise ValueError("target_port_count must be >= source_port_count")
    if port_pitch <= 0:
        raise ValueError("port_pitch must be positive")

    bb = source_shape.BoundBox
    cell_x0 = first_port_center_x - port_pitch / 2.0
    cell_x1 = first_port_center_x + port_pitch / 2.0
    source_right_cell_end = first_port_center_x + (source_port_count - 0.5) * port_pitch

    # Slice the source once. The cell is then copied N times.
    left_cap = _clip_shape_x(source_shape, bb.XMin, cell_x0)
    pitch_cell = _clip_shape_x(source_shape, cell_x0, cell_x1)
    right_cap = _clip_shape_x(source_shape, source_right_cell_end, bb.XMax)

    pieces = [left_cap]
    for idx in range(target_port_count):
        c = pitch_cell.copy()
        c.translate(FreeCAD.Vector(idx * port_pitch, 0, 0))
        pieces.append(c)

    # Move the original right cap from the end of the source (2-port) to
    # the end of the new target count. For 4-port, shift by +2 pitches;
    # for 6-port, shift by +4 pitches.
    r = right_cap.copy()
    r.translate(FreeCAD.Vector((target_port_count - source_port_count) * port_pitch, 0, 0))
    pieces.append(r)

    fused = pieces[0].multiFuse(pieces[1:])
    if not fused.Solids:
        raise RuntimeError("Fusion produced no solid")
    if len(fused.Solids) != 1:
        FreeCAD.Console.PrintWarning(
            f"MMC {target_port_count}-port: fusion produced {len(fused.Solids)} solids; "
            "writing a compound fallback.\n"
        )
        return Part.makeCompound(pieces)
    if not fused.isValid():
        FreeCAD.Console.PrintWarning(
            f"MMC {target_port_count}-port: fused solid is not valid; "
            "writing anyway for inspection.\n"
        )
    return fused


def build(
    *,
    document_name: str = "MMC_Sr_Jr_4port",
    source_path: str | os.PathLike[str] = DEFAULT_SOURCE,
    output_path: str | os.PathLike[str] | None = DEFAULT_OUTPUT,
    target_port_count: int = 4,
    close_doc: bool = False,
):
    """Build an N-port MMC Sr-to-Jr adapter from the 2-port reference.

    Args:
        document_name: name of the FreeCAD document to create.
        source_path:   path to the 2-port reference .FCStd.
        output_path:   output .FCStd path; if None, document is not saved.
        target_port_count: number of ports to generate (4 or 6 are proven).
        close_doc:     close the document after saving.
    """
    source_path = Path(source_path).expanduser().resolve()
    if not source_path.exists():
        raise FileNotFoundError(source_path)

    doc = FreeCAD.newDocument(document_name)

    # Parameters are recorded in the document for provenance and future
    # iteration. The final generated solid is intentionally static because
    # the source reference is an imported BRep, not PartDesign history.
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

    P("source_file", str(source_path), "Reference 2-port FCStd used as source geometry")
    P("source_port_count", "2", "Ports in the source geometry")
    P("target_port_count", str(target_port_count), "Ports in the generated adapter")
    P("port_pitch", "3.90", "Center-to-center pitch measured from source (mm)")
    P("first_port_center_x", "1.95", "First source port center X (mm)")
    P("expected_x_length", "=9.69703 + (target_port_count - source_port_count) * port_pitch",
      "Approx output X length (source X length + added pitches)")
    ss.recompute()

    def V(alias):
        try:
            return float(ss.get(alias))
        except Exception:
            return float(str(ss.get(alias)))

    src_doc = FreeCAD.openDocument(str(source_path))
    try:
        src_obj = _first_shape_object(src_doc)
        src_shape = src_obj.Shape.copy()
    finally:
        FreeCAD.closeDocument(src_doc.Name)

    final_shape = _build_multi_port_shape(
        src_shape,
        source_port_count=int(V("source_port_count")),
        target_port_count=int(V("target_port_count")),
        first_port_center_x=V("first_port_center_x"),
        port_pitch=V("port_pitch"),
    )

    adapter_name = f"Adapter{target_port_count}Port"
    adapter = doc.addObject("Part::Feature", adapter_name)
    adapter.Label = f"{target_port_count}-port MMC Sr-Jr Adapter"
    adapter.Shape = final_shape
    doc.recompute()

    bb = final_shape.BoundBox
    FreeCAD.Console.PrintMessage(
        f"MMC {target_port_count}-port: generated solid "
        f"solids={len(final_shape.Solids)}, faces={len(final_shape.Faces)}, "
        f"X[{bb.XMin:.3f},{bb.XMax:.3f}], "
        f"Y[{bb.YMin:.3f},{bb.YMax:.3f}], "
        f"Z[{bb.ZMin:.3f},{bb.ZMax:.3f}]\n"
    )

    if output_path:
        output_path = Path(output_path).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.saveAs(str(output_path))
        FreeCAD.Console.PrintMessage(f"Saved: {output_path}\n")

        # Persist visibility/color defaults into the headless .FCStd.
        try:
            from fcstd_visibility import apply_default_visibility
            apply_default_visibility(
                doc, str(output_path),
                extra_colors={
                    adapter_name: (0.78, 0.78, 0.80),
                },
            )
            FreeCAD.Console.PrintMessage(
                "Injected GuiDocument.xml (default visibility + colors).\n"
            )
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"Could not inject visibility settings: {e}\n"
            )

    if close_doc:
        FreeCAD.closeDocument(doc.Name)
        return None
    return doc


if __name__ == "__main__":
    build(output_path=DEFAULT_OUTPUT, close_doc=True)
    print(f"[build_mmc_sr_jr_4port] Wrote: {DEFAULT_OUTPUT}")

