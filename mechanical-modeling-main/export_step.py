"""
export_step.py -- robust, verified STEP export for the parametric packages.
=============================================================================
Headless STEP exporter that produces SolidWorks-friendly files and then
*re-reads its own output* to prove nothing was dropped, shrunk, or
mis-placed. Use this instead of FreeCAD's GUI "File -> Export" so the
result is reproducible and audited.

WHY THIS EXISTS
---------------
FreeCAD's GUI STEP export of these packages produces a deep STEP
*assembly*: one root product with N child products, and the BGA field
exported as ~6000 ``NEXT_ASSEMBLY_USAGE_OCCURRENCE`` instances of one
shared ball brep. That file is geometrically perfect (verified by
re-import), but some downstream CAD tools -- notably SolidWorks via
its "3D Interconnect" translator -- mis-resolve specific components of
a large instanced FreeCAD assembly, dropping or mis-displaying parts
even though the data is valid.

This tool offers two output structures so you can pick what the
consuming CAD reads most reliably:

* ``--structure assembly`` (default): one STEP product per top-level
  part; the BGA field stays instanced (small file). Matches the GUI
  export but WITHOUT the hidden-prototype leak.

* ``--structure flat``: every solid is baked into a SINGLE product as
  a multi-body part (no assembly component resolution at all). This is
  the most robust thing to hand SolidWorks. The trade-off is file size:
  the BGA field is no longer instanced, so the file is large. Use
  ``--no-balls`` for a lightweight mechanical-envelope export.

Both structures exclude hidden helper objects (e.g. ``BgaBalls_Proto``,
the superseded un-engraved ``IOD`` body) so no stray duplicate solids
land in the STEP.

USAGE
-----
    ~/.venvs/freecad-parametric-3.11/bin/python export_step.py \
        output/MI350.FCStd

    # SolidWorks-robust single multibody part, no BGA field:
    python export_step.py output/MI350.FCStd --structure flat --no-balls \
        -o output/MI350_solid.step

    # Force the older AP203 schema (sometimes imports cleaner in
    # legacy SolidWorks translators):
    python export_step.py output/MI350.FCStd --scheme AP203

NOTE ON SCHEMA: headless FreeCAD (both ``Import.export`` and
``ImportGui.export``) ALWAYS writes AP242 -- verified on 1.1.1. The
AP214/AP203 dropdown lives only in the GUI's interactive export task
dialog. If AP242 is the problem for your SolidWorks, re-export from the
GUI: Edit > Preferences > Import-Export > STEP > Scheme = AP214, then
File > Export. The ``--scheme`` flag here is informational only and the
verifier reports the schema actually written.
"""

from __future__ import annotations

import argparse
import os
import sys

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD          # noqa: E402
import Part             # noqa: E402
import Import           # noqa: E402


# Object types that hold renderable solid geometry at the top level.
_SOLID_TYPES = (
    "Part::Feature", "Part::Cut", "Part::Compound", "Part::Fuse",
    "Part::MultiFuse", "Part::MultiCommon",
    "PartDesign::Body", "App::Link",
)

# Names we always treat as "is the BGA ball field" so --no-balls can
# drop them regardless of structure.
_BALL_NAME_HINTS = ("bgaballs", "ballfield", "bga_balls")


def _has_solids(obj) -> bool:
    shp = getattr(obj, "Shape", None)
    if shp is None:
        return False
    try:
        return len(shp.Solids) > 0
    except Exception:
        return False


def _is_ball_field(obj) -> bool:
    nm = (obj.Name + getattr(obj, "Label", "")).lower()
    return any(h in nm for h in _BALL_NAME_HINTS)


# Pure-container types: objects nested ONLY inside these are still logical
# render roots (the section-2.5 assembly hierarchy). Mirrors
# fcstd_visibility._CONTAINER_TYPES.
_CONTAINER_TYPES = (
    "App::Part", "App::LinkGroup", "Assembly::AssemblyObject",
    "App::DocumentObjectGroup",
)


def pick_export_sources(doc, *, include_balls: bool = True):
    """Top-level, *visible* objects that carry solids.

    Mirrors ``techdraw_datasheet._pick_drawable_sources``: hidden helper
    objects (the BGA prototype, the superseded un-engraved die) have
    ``Visibility == False`` set by ``apply_default_visibility`` and are
    therefore excluded -- which is exactly what keeps stray duplicate
    solids out of the STEP.
    """
    out = []
    for o in doc.Objects:
        # Skip only objects OWNED by a real geometry object (a body/boolean/
        # link sub-feature). Objects nested purely inside CONTAINERS (App::Part
        # etc. -- the section-2.5 assembly hierarchy) are still logical render
        # roots, so a container-nested board renders, not just flat layouts.
        parents = getattr(o, "InList", None) or []
        if any(getattr(p, "TypeId", "") not in _CONTAINER_TYPES for p in parents):
            continue
        if not getattr(o, "Visibility", True):
            continue
        if o.TypeId not in _SOLID_TYPES:
            continue
        if not _has_solids(o):
            continue
        if not include_balls and _is_ball_field(o):
            continue
        out.append(o)
    return out


def _set_scheme(scheme: str | None):
    """Best-effort attempt to set the STEP export schema preference.

    IMPORTANT (verified on FreeCAD 1.1.1): the headless exporters
    (``Import.export`` AND ``ImportGui.export``) ignore every schema
    preference and ALWAYS write **AP242**. The schema dropdown only
    exists in the GUI's interactive ``File -> Export`` task dialog,
    which sets OCCT's ``write.step.schema`` static directly -- a static
    that FreeCAD does NOT expose to Python. So this function is a no-op
    placeholder kept for forward-compatibility; ``_read_schema`` reports
    what was actually written and the CLI warns when it differs from the
    request. To get AP214/AP203 you must export from the FreeCAD GUI.
    """
    pg = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Step")
    prev = pg.GetString("scheme", "AP242")
    if scheme:
        pg.SetString("scheme", scheme)
    return prev


def _read_schema(step_path: str) -> str:
    """Read the FILE_SCHEMA token from a STEP header."""
    import re
    try:
        head = open(step_path, encoding="latin-1").read(2000)
    except Exception:
        return "??"
    m = re.search(r"FILE_SCHEMA\s*\(\(([^)]*)\)\)", head, re.S)
    if not m:
        return "??"
    tok = m.group(1).strip().replace("\n", " ")
    for fam in ("AP242", "AP214", "AP203"):
        if fam in tok:
            return fam
    return tok[:32]


def _flatten_to_single_part(doc, sources, *, part_name: str):
    """Bake every source's (globally-placed) Shape into ONE Part::Feature
    holding a compound of all solids -> exported as a single multibody
    STEP part. App::Link.Shape already expands the instanced field."""
    solids = []
    for o in sources:
        shp = o.Shape
        for s in shp.Solids:
            solids.append(s.copy())
    feat = doc.addObject("Part::Feature", part_name)
    feat.Shape = Part.makeCompound(solids)
    doc.recompute()
    return feat


def _verify(out_path, sources):
    """Re-read the freshly written STEP and confirm solid count, overall
    bbox and validity match the source objects. Returns a report dict."""
    src_solids = 0
    bb = FreeCAD.BoundBox()
    for o in sources:
        shp = o.Shape
        src_solids += len(shp.Solids)
        bb.add(shp.BoundBox)

    rs = Part.Shape()
    rs.read(out_path)
    rb = rs.BoundBox
    inv = sum(0 if s.isValid() else 1 for s in rs.Solids)

    def close(a, b, tol=1e-3):
        return abs(a - b) <= tol

    bbox_ok = (close(bb.XMin, rb.XMin) and close(bb.XMax, rb.XMax) and
               close(bb.YMin, rb.YMin) and close(bb.YMax, rb.YMax) and
               close(bb.ZMin, rb.ZMin) and close(bb.ZMax, rb.ZMax))

    return {
        "src_solids": src_solids,
        "step_solids": len(rs.Solids),
        "solids_match": src_solids == len(rs.Solids),
        "invalid_solids": inv,
        "overall_valid": rs.isValid(),
        "bbox_ok": bbox_ok,
        "src_bbox": (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax),
        "step_bbox": (rb.XMin, rb.XMax, rb.YMin, rb.YMax, rb.ZMin, rb.ZMax),
        "size_bytes": os.path.getsize(out_path),
        "schema": _read_schema(out_path),
    }


def export_step(
    fcstd_path: str,
    out_path: str | None = None,
    *,
    structure: str = "assembly",      # "assembly" | "flat"
    include_balls: bool = True,
    scheme: str | None = "AP214CD",
    verify: bool = True,
):
    """Export ``fcstd_path`` to STEP. Returns (out_path, report|None)."""
    fcstd_path = os.path.abspath(os.path.expanduser(fcstd_path))
    if not os.path.exists(fcstd_path):
        raise FileNotFoundError(fcstd_path)

    base = os.path.splitext(fcstd_path)[0]
    if out_path is None:
        suffix = "" if structure == "assembly" else f"_{structure}"
        if not include_balls:
            suffix += "_noballs"
        out_path = base + suffix + ".step"
    out_path = os.path.abspath(os.path.expanduser(out_path))

    doc = FreeCAD.openDocument(fcstd_path)
    prev_scheme = _set_scheme(scheme)
    try:
        sources = pick_export_sources(doc, include_balls=include_balls)
        if not sources:
            raise RuntimeError("no exportable solids found")

        if structure == "flat":
            feat = _flatten_to_single_part(
                doc, sources, part_name=os.path.basename(base) + "_Solid")
            export_objs = [feat]
            verify_sources = [feat]
        else:
            export_objs = sources
            verify_sources = sources

        Import.export(export_objs, out_path)

        report = _verify(out_path, verify_sources) if verify else None

        FreeCAD.Console.PrintMessage(
            f"export_step: wrote {out_path}\n"
            f"  structure={structure} balls={include_balls} "
            f"scheme={scheme} parts={len(sources)}\n")
        if report:
            FreeCAD.Console.PrintMessage(
                f"  VERIFY solids src={report['src_solids']} "
                f"step={report['step_solids']} "
                f"match={report['solids_match']} "
                f"invalid={report['invalid_solids']} "
                f"valid={report['overall_valid']} bbox_ok={report['bbox_ok']} "
                f"schema={report['schema']} "
                f"size={report['size_bytes']/1e6:.2f}MB\n")
        return out_path, report
    finally:
        _set_scheme(prev_scheme)
        FreeCAD.closeDocument(doc.Name)


def _format_report(out_path, report) -> str:
    if report is None:
        return f"Wrote {out_path} (verification skipped)"
    sb = report["src_bbox"]; tb = report["step_bbox"]
    ok = (report["solids_match"] and report["invalid_solids"] == 0 and
          report["overall_valid"] and report["bbox_ok"])
    lines = [
        f"Wrote: {out_path}  ({report['size_bytes']/1e6:.2f} MB)",
        f"  solids: source={report['src_solids']}  "
        f"step={report['step_solids']}  match={report['solids_match']}",
        f"  invalid solids in step: {report['invalid_solids']}  "
        f"overall valid: {report['overall_valid']}",
        f"  schema written: {report['schema']}",
        f"  src  bbox X[{sb[0]:.2f},{sb[1]:.2f}] Y[{sb[2]:.2f},{sb[3]:.2f}] "
        f"Z[{sb[4]:.2f},{sb[5]:.2f}]",
        f"  step bbox X[{tb[0]:.2f},{tb[1]:.2f}] Y[{tb[2]:.2f},{tb[3]:.2f}] "
        f"Z[{tb[4]:.2f},{tb[5]:.2f}]  match={report['bbox_ok']}",
        f"  RESULT: {'OK' if ok else 'MISMATCH -- investigate'}",
    ]
    if report["schema"] == "AP242":
        lines.append(
            "  NOTE: headless export is always AP242. If SolidWorks imports "
            "this incompletely, re-export AP214 from the FreeCAD GUI "
            "(Edit > Preferences > Import-Export > STEP > Scheme = AP214).")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Verified STEP exporter.")
    ap.add_argument("fcstd", help="input .FCStd path")
    ap.add_argument("-o", "--output", default=None, help="output .step path")
    ap.add_argument("--structure", choices=("assembly", "flat"),
                    default="assembly",
                    help="assembly: one product per part (default); "
                         "flat: single multibody part (most SolidWorks-robust)")
    ap.add_argument("--no-balls", action="store_true",
                    help="exclude the BGA ball field")
    ap.add_argument("--scheme", default="AP242",
                    help="requested STEP schema (informational). NOTE: "
                         "headless FreeCAD always writes AP242; use the GUI "
                         "export dialog to actually choose AP214/AP203.")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the re-read verification")
    args = ap.parse_args(argv)

    out_path, report = export_step(
        args.fcstd, args.output,
        structure=args.structure,
        include_balls=not args.no_balls,
        scheme=args.scheme,
        verify=not args.no_verify,
    )
    print(_format_report(out_path, report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

