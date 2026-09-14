#!/usr/bin/env python3
"""Export the optimized-heatsinks FCStd to per-object STL meshes + a colour
manifest, for the Blender product-preview render.

Run under FreeCADCmd:
  /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
      scripts/render_optimized_heatsinks_export.py

Writes:
  ThermalSimExpansion11/renders/_meshes/<Name>.stl   (one per visible solid)
  ThermalSimExpansion11/renders/_meshes/manifest.json  (name -> stl + rgb + metallic)

Colours are assigned by a keyword map (independent of a GUI ViewObject, which
does not exist under headless FreeCADCmd), so the preview is faithful without a
live Gui document.
"""
import json
import os
import sys

import FreeCAD as App
import Mesh
import MeshPart

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "ThermalSimExpansion11", "Heatsinks_Optimized_1200LFM.FCStd")
OUTDIR = os.path.join(ROOT, "ThermalSimExpansion11", "renders", "_meshes")

CU = (0.85, 0.55, 0.25)     # copper
GREY = (0.55, 0.57, 0.60)   # brushed metal (cage)
PCB_GREEN = (0.06, 0.30, 0.12)
DIE = (0.12, 0.13, 0.16)    # dark silicon
STIFF = (0.30, 0.30, 0.33)  # stiffener rings
TIM = (0.55, 0.55, 0.58)
BGA = (0.20, 0.20, 0.22)
DEFAULT = (0.45, 0.45, 0.48)

DEFLECTION = 0.08   # mm, tessellation chord tolerance (fine for thin fins)


def color_for(name, label):
    s = (name + " " + label).lower()
    if "finarray" in s or "cageheatsink" in s or "vaporchamber" in s:
        return CU, 1.0
    if "cage4transceivers" in s or "4 cage" in s:
        return GREY, 1.0
    if "pcb" in s:
        return PCB_GREEN, 0.0
    if "die" in s or "gpu" in s or "fpga" in s:
        return DIE, 0.0
    if "stiff" in s or "ring" in s:
        return STIFF, 0.6
    if "tim" in s:
        return TIM, 0.2
    if "bga" in s or "ball" in s:
        return BGA, 0.4
    return DEFAULT, 0.3


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    doc = App.openDocument(TARGET)
    manifest = []
    for o in doc.Objects:
        shape = getattr(o, "Shape", None)
        if shape is None:
            continue
        try:
            if shape.isNull() or len(shape.Solids) == 0:
                continue
        except Exception:
            continue
        try:
            mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=DEFLECTION,
                                          AngularDeflection=0.5, Relative=False)
        except Exception:
            verts, facets = shape.tessellate(DEFLECTION)
            mesh = Mesh.Mesh([[v.x, v.y, v.z] for v in verts])  # fallback (rare)
            mesh = Mesh.Mesh()
            tri = []
            for f in facets:
                tri.append(verts[f[0]]); tri.append(verts[f[1]]); tri.append(verts[f[2]])
            mesh = Mesh.Mesh([(p.x, p.y, p.z) for p in tri])
        stl = os.path.join(OUTDIR, o.Name + ".stl")
        mesh.write(stl)
        rgb, metallic = color_for(o.Name, o.Label)
        manifest.append({"name": o.Name, "label": o.Label, "stl": stl,
                         "rgb": rgb, "metallic": metallic,
                         "ntri": mesh.CountFacets})
    with open(os.path.join(OUTDIR, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)
    print("exported %d meshes to %s" % (len(manifest), OUTDIR))
    for m in manifest:
        print("  %-20s %-30s tris=%-7d rgb=%s metal=%.1f"
              % (m["name"], m["label"], m["ntri"], m["rgb"], m["metallic"]))
    App.closeDocument(doc.Name)


if __name__ in ("__main__", "render_optimized_heatsinks_export"):
    main()
