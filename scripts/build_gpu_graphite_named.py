"""Build a clean, human-readable .FCStd of the GPU package + 50 um flat graphite
spreader + heatsink, with EVERY part as its own individually show/hide-able
Part::Feature (clear labels: "XCD Die 1"... "Heat Sink").

This is a GEOMETRY DELIVERABLE only (no mesh, no solve). Each solid becomes its
own labelled Part::Feature so it can be toggled independently in the tree. The 8
GPU accelerator dies are split out of the source compound and numbered by
position (row-major: top rows first, then left->right).

Run headless:
  THERMAL_SIM_OUTPUT_FCSTD=/abs/path/out.FCStd \
  FreeCADCmd scripts/build_gpu_graphite_named.py

Env:
  THERMAL_SIM_OUTPUT_FCSTD  output path (default GPU_Heatsink_Graphite_50um/GPU_Heatsink_Graphite_50um.FCStd)
  THERMAL_SIM_GRAPHITE_UM   graphite thickness in microns (default 50)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import FreeCAD as App
import Part
from FreeCAD import Vector as V

from build_gpu_fpga_graphite import build_named_shapes, SRC

GPU_REGIONS = ["gpu_bga", "gpu_substrate", "gpu_ring", "gpu_iod", "gpu_dies", "gpu_filler"]

# region key -> clean display label (dies handled separately below)
LABELS = {
    "gpu_bga": "GPU BGA",
    "gpu_substrate": "GPU Substrate",
    "gpu_ring": "GPU Stiffener Ring",
    "gpu_iod": "IO Die (IOD)",
    "gpu_filler": "GPU TIM Filler",
    "heatsink": "Heat Sink",
}


def main():
    out = Path(os.environ.get(
        "THERMAL_SIM_OUTPUT_FCSTD",
        "GPU_Heatsink_Graphite_50um/GPU_Heatsink_Graphite_50um.FCStd"))
    out.parent.mkdir(parents=True, exist_ok=True)
    graphite_um = float(os.environ.get("THERMAL_SIM_GRAPHITE_UM", "50"))
    t_mm = graphite_um / 1000.0

    print("=== GPU + %g um graphite + heatsink named-parts deliverable ===" % graphite_um)
    srcdoc = App.openDocument(SRC)
    named = build_named_shapes(srcdoc)

    z_gpu_top = max(named[r].BoundBox.ZMax for r in GPU_REGIONS)
    print("z_gpu_top (flush plane) = %.4f mm" % z_gpu_top)

    # --- flat graphite sheet flush with GPU top, thickness t_mm ---
    bb = named["graphite"].BoundBox
    graphite_box = Part.makeBox(bb.XLength, bb.YLength, t_mm,
                                V(bb.XMin, bb.YMin, z_gpu_top))
    z_top = z_gpu_top + t_mm
    print("graphite sheet Z[%.4f, %.4f]  (%.3f mm = %g um)  footprint %.2f x %.2f mm"
          % (z_gpu_top, z_top, t_mm, graphite_um, bb.XLength, bb.YLength))

    # --- seat heatsink base on graphite top ---
    hs = named["heatsink"].copy()
    dz = z_top - hs.BoundBox.ZMin
    if abs(dz) > 1e-9:
        hs.translate(V(0.0, 0.0, dz))
    print("heatsink base seated on graphite top, dz=%+.4f" % dz)

    # --- split GPU dies into individually-labelled solids (row-major numbering) ---
    die_solids = list(named["gpu_dies"].Solids)
    # sort: top rows first (Y descending), then left->right (X ascending); 2 mm row band
    die_solids.sort(key=lambda s: (-round(s.CenterOfMass.y / 2.0),
                                   round(s.CenterOfMass.x, 3)))
    print("found %d XCD die solids" % len(die_solids))

    doc = App.newDocument("GPU_Heatsink_Graphite_50um")

    def add(shape, label):
        fo = doc.addObject("Part::Feature", "Part")
        fo.Label = label
        fo.Shape = shape
        fo.Visibility = True
        return fo

    for i, s in enumerate(die_solids, 1):
        c = s.CenterOfMass
        add(s, "XCD Die %d" % i)
        print("  XCD Die %d  centroid=(%.2f, %.2f, %.2f)" % (i, c.x, c.y, c.z))

    add(named["gpu_iod"], LABELS["gpu_iod"])
    add(named["gpu_ring"], LABELS["gpu_ring"])
    add(named["gpu_substrate"], LABELS["gpu_substrate"])
    add(named["gpu_bga"], LABELS["gpu_bga"])
    add(named["gpu_filler"], LABELS["gpu_filler"])
    add(graphite_box, "Graphite Spreader %g um" % graphite_um)
    add(hs, LABELS["heatsink"])

    doc.recompute()
    doc.saveAs(str(out))
    App.closeDocument(doc.Name)
    App.closeDocument(srcdoc.Name)
    print("SAVED ->", out)


import traceback
try:
    main()
except BaseException:
    traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
