"""Refresh ONLY the PCB and PCIe_GoldFingers features in an existing
GPU_HyperCard assembly .FCStd, without re-running the (slow) full
component placement.

This is useful when you've tweaked the PCISIG dimensions in
``build_gpu_hypercard.py`` (chamfer angle, finger length, pad width,
plating thickness, etc.) and want to see the result in seconds
instead of waiting ~100 seconds for the full procedural rebuild.

How it works
------------
The assembly's PCB lives as a baked ``Part::Feature`` (the shape was
copied from ``docs/GPU HyperCard PCB.FCStd`` and chamfered in-process
at build time -- it is NOT an ``App::Link`` to the source PCB). So
to update it we:

  1. Open the source PCB and re-run the same re-orient + chamfer
     pipeline used by ``build_gpu_hypercard._import_pcb`` to produce
     the new PCB shape.
  2. Open the existing assembly ``.FCStd`` (which already has all
     the MI350/VSVJ link groups and component compounds in place).
  3. Replace the ``PCB`` feature's ``Shape`` and re-generate the
     ``PCIe_GoldFingers`` feature's ``Shape`` using the same helpers.
  4. Save the assembly back to disk.

All other top-level objects (LinkGroups, SMT compounds, materials,
visibility, face colors) survive untouched. When the user reopens
the file in FreeCAD the new PCB geometry shows immediately.

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python refresh_pcb_only.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
import zipfile
from typing import Dict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part

import build_gpu_hypercard as bh
import project_paths


# GUI/visibility-related zip entries we must preserve across the
# headless save (which would otherwise drop them).
_GUI_ENTRY_NAMES = ("GuiDocument.xml",)
_GUI_ENTRY_PREFIXES = ("DiffuseColor_", "PlacementList")


def _is_gui_entry(name: str) -> bool:
    return (name in _GUI_ENTRY_NAMES
            or any(name.startswith(p) for p in _GUI_ENTRY_PREFIXES))


def _snapshot_gui_artifacts(fcstd_path: str) -> Dict[str, bytes]:
    """Read every GUI-related blob (GuiDocument.xml + DiffuseColor_*
    + PlacementList*) out of an existing .FCStd so we can re-inject
    them after the headless save clobbers them."""
    preserved: Dict[str, bytes] = {}
    if not os.path.exists(fcstd_path):
        return preserved
    try:
        with zipfile.ZipFile(fcstd_path, "r") as zin:
            for info in zin.infolist():
                if _is_gui_entry(info.filename):
                    preserved[info.filename] = zin.read(info.filename)
    except zipfile.BadZipFile:
        pass
    return preserved


def _restore_gui_artifacts(fcstd_path: str,
                           preserved: Dict[str, bytes]) -> None:
    """After ``asm.save()`` has overwritten the .FCStd (and stripped
    its GuiDocument.xml), re-inject the preserved GUI blobs in place."""
    if not preserved:
        return
    tmp_path = fcstd_path + ".gui_restore.tmp"
    try:
        with zipfile.ZipFile(fcstd_path, "r") as zin, \
             zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            existing = set(zin.namelist())
            for info in zin.infolist():
                # Skip any entry we're about to replace with a preserved version.
                if info.filename in preserved:
                    continue
                zout.writestr(info, zin.read(info.filename))
            for name, blob in preserved.items():
                zout.writestr(name, blob)
        shutil.move(tmp_path, fcstd_path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def refresh(assembly_path: str, pcb_src_path: str) -> None:
    if not os.path.exists(assembly_path):
        raise FileNotFoundError(
            f"Assembly file not found: {assembly_path}\n"
            f"Run run_gpu_hypercard.py once first to create it."
        )
    if not os.path.exists(pcb_src_path):
        raise FileNotFoundError(f"Source PCB not found: {pcb_src_path}")

    t0 = time.time()

    # --- 1) Read + re-orient the source PCB shape -----------------
    src = FreeCAD.openDocument(pcb_src_path)
    try:
        src_obj = None
        for o in src.Objects:
            shp = getattr(o, "Shape", None)
            if shp is not None and len(getattr(shp, "Solids", [])) > 0:
                src_obj = o
                break
        if src_obj is None:
            raise RuntimeError(f"No solid found in {pcb_src_path}")
        shape = src_obj.Shape.copy()
    finally:
        FreeCAD.closeDocument(src.Name)

    # Native (X length / Y thickness / Z height) -> XY plane / Z up
    rot = FreeCAD.Placement(
        FreeCAD.Vector(0, 0, 0),
        FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90.0),
    )
    shape = shape.transformed(rot.toMatrix())

    bb_pre = shape.BoundBox
    pcie_y_edge = bb_pre.YMin
    pcie_top_z  = bb_pre.ZMax
    pcie_bot_z  = bb_pre.ZMin
    pcie_x_min  = -28.52 - 1.0
    pcie_x_max  =  54.78 + 1.0

    # --- 2) Apply the PCISIG chamfer ------------------------------
    shape = bh._chamfer_pcie_edge(
        shape,
        y_edge=pcie_y_edge,
        x_min=pcie_x_min, x_max=pcie_x_max,
        board_top_z=pcie_top_z,
        board_bottom_z=pcie_bot_z,
    )
    print(f"[refresh_pcb_only] PCISIG card-edge chamfered "
          f"({bh.PCIE_CHAMFER_ANGLE} deg, "
          f"{bh.PCIE_CHAMFER_INLAND} mm inland)")

    # --- 3) Build the gold fingers shape --------------------------
    gold_shape = bh._build_pcie_fingers(
        y_edge=pcie_y_edge,
        board_top_z=pcie_top_z,
        board_bottom_z=pcie_bot_z,
    )
    print(f"[refresh_pcb_only] PCIe gold fingers: "
          f"{len(gold_shape.Solids)} pads "
          f"(near_off={bh.PCIE_FINGER_NEAR_OFF} mm, "
          f"len={bh.PCIE_FINGER_LEN} mm, "
          f"w={bh.PCIE_FINGER_W} mm, "
          f"pitch={bh.PCIE_FINGER_PITCH} mm)")

    # --- 4) Open the assembly and swap in the new shapes ---------
    asm = FreeCAD.openDocument(assembly_path)
    try:
        pcb_obj = asm.getObject("PCB")
        gold_obj = asm.getObject("PCIe_GoldFingers")
        if pcb_obj is None:
            raise RuntimeError("PCB feature not found in assembly")
        if gold_obj is None:
            # The original build may have failed to add the fingers;
            # add them now if missing.
            gold_obj = asm.addObject("Part::Feature", "PCIe_GoldFingers")
            print("[refresh_pcb_only] PCIe_GoldFingers feature added")

        pcb_obj.Shape = shape
        gold_obj.Shape = gold_shape
        asm.recompute()
        # Headless saves with GuiUp==False would DROP the existing
        # GuiDocument.xml (no ViewObjects in memory to serialise). To
        # preserve all the visibility / materials / face-colors from
        # the original build, snapshot the GUI artefacts from the
        # source zip BEFORE save, then re-inject them afterwards.
        _preserved = _snapshot_gui_artifacts(assembly_path)
        asm.save()
        _restore_gui_artifacts(assembly_path, _preserved)
        bb = pcb_obj.Shape.BoundBox
        gb = gold_obj.Shape.BoundBox
        print(f"[refresh_pcb_only] PCB  bbox X[{bb.XMin:7.2f},{bb.XMax:7.2f}] "
              f"Y[{bb.YMin:7.2f},{bb.YMax:7.2f}] Z[{bb.ZMin:5.2f},{bb.ZMax:5.2f}]")
        print(f"[refresh_pcb_only] Gold bbox X[{gb.XMin:7.2f},{gb.XMax:7.2f}] "
              f"Y[{gb.YMin:7.2f},{gb.YMax:7.2f}] Z[{gb.ZMin:5.2f},{gb.ZMax:5.2f}]")
    finally:
        # Close every still-open doc (the assembly opens any docs its
        # cross-document App::Link instances reference).
        for d in list(FreeCAD.listDocuments().values()):
            try:
                FreeCAD.closeDocument(d.Name)
            except Exception:
                pass

    print(f"[refresh_pcb_only] Done in {time.time() - t0:.1f}s -> "
          f"{assembly_path}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--assembly", "-a",
        default=project_paths.find_existing(
            "GPU_HyperCard.FCStd", parts=("gpu_hypercard",)),
        help="Path to the assembly .FCStd to refresh "
             "(default: projects/gpu_hypercard/output/GPU_HyperCard.FCStd)",
    )
    p.add_argument(
        "--pcb",
        default=project_paths.input_path("gpu_hypercard", "GPU HyperCard PCB.FCStd"),
        help="Path to the source PCB .FCStd",
    )
    args = p.parse_args()
    refresh(args.assembly, args.pcb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

