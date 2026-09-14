"""Probe the heatsink FCStd: raw shape bbox, placement, faces, base identification."""
import FreeCAD as App
import Part

doc = App.openDocument("/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation/GPU_PCB_Heatsink.FCStd")
print("DOC OBJECTS:")
for o in doc.Objects:
    print("  ", o.Name, "|", getattr(o, "Label", ""), "|", o.TypeId)

# find the heat sink part
target = None
for o in doc.Objects:
    if o.TypeId.startswith("Part::") and hasattr(o, "Shape") and o.Shape and o.Shape.Solids:
        lbl = getattr(o, "Label", "")
        if "Heat" in lbl or "Sink" in lbl or "sink" in lbl:
            target = o
            break
if target is None:
    # fallback: biggest solid
    best = None
    for o in doc.Objects:
        if hasattr(o, "Shape") and o.Shape and o.Shape.Solids:
            v = o.Shape.Volume
            if best is None or v > best[1]:
                best = (o, v)
    target = best[0]

print("\nTARGET:", target.Name, "|", target.Label)
pl = target.Placement
print("PLACEMENT base:", pl.Base, "rot axis:", pl.Rotation.Axis, "angle deg:", pl.Rotation.Angle*180/3.141592653589793)

sh = target.Shape
bb = sh.BoundBox
print("\nRAW obj.Shape BoundBox (local frame):")
print("  X[%.3f,%.3f] Y[%.3f,%.3f] Z[%.3f,%.3f]" % (bb.XMin,bb.XMax,bb.YMin,bb.YMax,bb.ZMin,bb.ZMax))
print("  dims: %.3f x %.3f x %.3f" % (bb.XLength, bb.YLength, bb.ZLength))
print("  Volume mm^3: %.1f  Area m^2: %.4f  nFaces: %d  nSolids: %d" % (
    sh.Volume, sh.Area*1e-6, len(sh.Faces), len(sh.Solids)))
fill = sh.Volume / (bb.XLength*bb.YLength*bb.ZLength)
print("  fill fraction: %.3f" % fill)

# Global (placed) bbox for comparison
gsh = sh.copy(); gsh.Placement = pl
gbb = gsh.BoundBox
print("\nGLOBAL (placement applied) BoundBox:")
print("  X[%.3f,%.3f] Y[%.3f,%.3f] Z[%.3f,%.3f]" % (gbb.XMin,gbb.XMax,gbb.YMin,gbb.YMax,gbb.ZMin,gbb.ZMax))

# Identify horizontal faces (normal ~ +/-Z) in raw local frame
print("\nHorizontal faces (|nz|~1) in RAW local frame:")
tol=1e-6
zmin_area=0.0; zmax_area=0.0
for i,f in enumerate(sh.Faces):
    u0,u1,v0,v1=f.ParameterRange
    n=f.normalAt((u0+u1)/2,(v0+v1)/2)
    if abs(abs(n.z)-1.0)<1e-3:
        fbb=f.BoundBox
        com=f.CenterOfMass
        if abs(fbb.ZMin-bb.ZMin)<1e-3:
            zmin_area+=f.Area
        if abs(fbb.ZMax-bb.ZMax)<1e-3:
            zmax_area+=f.Area
print("  total horizontal-at-Zmin area cm^2: %.2f" % (zmin_area*1e-2))
print("  total horizontal-at-Zmax area cm^2: %.2f" % (zmax_area*1e-2))
print("  (base = flat side; fins create many faces at the finned side)")

# count faces by orientation
from collections import Counter
c=Counter()
for f in sh.Faces:
    u0,u1,v0,v1=f.ParameterRange
    n=f.normalAt((u0+u1)/2,(v0+v1)/2)
    if abs(abs(n.z)-1.0)<1e-3: c['Z']+=1
    elif abs(abs(n.x)-1.0)<1e-3: c['X']+=1
    elif abs(abs(n.y)-1.0)<1e-3: c['Y']+=1
    else: c['other']+=1
print("  face normal histogram:", dict(c))
