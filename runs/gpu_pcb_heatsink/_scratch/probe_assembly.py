"""Assembly probe: build package boxes + pads + seated heatsink, fuse, count solids, coarse mesh."""
import os, sys
import FreeCAD as App
import Part
import ObjectsFem

HS_FILE = "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation/GPU_PCB_Heatsink.FCStd"

def box(sx,sy,sz, px,py,pz):
    b = Part.makeBox(sx,sy,sz); b.translate(App.Vector(px,py,pz)); return b

# ---- package boxes (from gpu_pcb_detailed.yaml) ----
named = {}
named["pcb"]          = box(300.5,118.07,1.5, -150.25,-66.08,0.0)
named["copper_plate"] = box(71.5,71.5,0.45,   -0.75,-34.79,1.5)
named["substrate"]    = box(71.5,71.5,0.40,   -0.75,-34.79,1.95)
dies = {"die_0":(13.2,-21.24),"die_1":(24.4,-21.24),"die_2":(35.6,-21.24),"die_3":(46.8,-21.24),
        "die_4":(13.2,13.16),"die_5":(24.4,13.16),"die_6":(35.6,13.16),"die_7":(46.8,13.16)}
for n,(x,y) in dies.items():
    named[n] = box(10,10,0.85, x,y,2.35)
named["ring_s"] = box(69.74,8,1.4, 0.13,-33.91,2.35)
named["ring_n"] = box(69.74,8,1.4, 0.13,27.83,2.35)
named["ring_w"] = box(8,53.74,1.4, 0.13,-25.91,2.35)
named["ring_e"] = box(8,53.74,1.4, 61.87,-25.91,2.35)
# ---- 8 bridge pads: die tops (3.20) -> heatsink base (3.75), 0.55 thick ----
for n,(x,y) in dies.items():
    named["pad_"+n] = box(10,10,0.55, x,y,3.20)

# ---- import + seat heatsink ----
doc0 = App.openDocument(HS_FILE)
target = None
for o in doc0.Objects:
    if getattr(o,"Label","")=="Heat Sink Long 2.0":
        target=o; break
hs = target.Shape.copy()
bb = hs.BoundBox
print("raw hs bbox Z:", bb.ZMin, bb.ZMax)
# translate: base Zmin -> 3.75 ; center footprint to (35.0,0.96)
cx = (bb.XMin+bb.XMax)/2.0; cy=(bb.YMin+bb.YMax)/2.0
T = App.Vector(35.0-cx, 0.96-cy, 3.75-bb.ZMin)
hs.translate(T)
sbb = hs.BoundBox
print("seated hs bbox: X[%.2f,%.2f] Y[%.2f,%.2f] Z[%.2f,%.2f]"%(sbb.XMin,sbb.XMax,sbb.YMin,sbb.YMax,sbb.ZMin,sbb.ZMax))
print("seated hs faces:", len(hs.Faces), "solids:", len(hs.Solids), "area m2 %.4f"%(hs.Area*1e-6))
named["heatsink"] = hs

App.closeDocument(doc0.Name)

doc = App.newDocument("probe_asm")
names = list(named)
print("total solids to fuse:", len(names))
base = named[names[0]]
fused, _m = base.generalFuse([named[n] for n in names[1:]])
print("fused solids:", len(fused.Solids), "expected:", len(named))
print("fused faces:", len(fused.Faces), " valid:", fused.isValid())

# quick coarse mesh test
feat = doc.addObject("Part::Feature","G"); feat.Shape=fused; doc.recompute()
mesh = ObjectsFem.makeMeshGmsh(doc,"m"); mesh.Shape=feat
mesh.CharacteristicLengthMax=4.0; mesh.CharacteristicLengthMin=0.0
from femmesh.gmshtools import GmshTools
try:
    GmshTools(mesh).create_mesh()
    print("MESH OK nodes:", mesh.FemMesh.NodeCount, "vol elems:", mesh.FemMesh.VolumeCount)
except Exception as e:
    print("MESH FAILED:", type(e).__name__, e)
os._exit(0)
