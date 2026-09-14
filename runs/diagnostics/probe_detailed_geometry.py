"""Probe: fused 15-box detailed geometry + exposed-face resolution.

Runs under FreeCADCmd. Reuses helper functions from run_freecad_fem_model.py.
Verifies:
  * 15 solids after generalFuse, total volume == sum of box volumes (no overlap)
  * ring bars do not overlap each other
  * every convection region resolves to its exposed external top face(s)
  * substrate_top / pcb_top split into multiple faces (imprinted) but the
    exposed-face filter keeps only the uncovered fragment(s)
"""
import os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import re
import yaml
import FreeCAD as App
import Part

_L = re.compile(r"^\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµ]*)\s*$")
_U = {"": 1.0, "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "µm": 1e-3}
def _triple(vals):
    out = []
    for v in vals:
        m = _L.match(v); out.append(float(m.group(1)) * _U[m.group(2)])
    return tuple(out)
def build_box(size, place):
    b = Part.makeBox(*size); b.translate(App.Vector(*place)); return b

cfg = yaml.safe_load(open(ROOT / "configs/gpu_pcb_detailed.yaml"))
params = cfg["geometry"]["parameters"]

named = {}
for name, spec in params.items():
    named[name] = build_box(_triple(spec["size"]), _triple(spec["placement"]))

names = list(named)
sum_vol = sum(named[n].Volume for n in names)

fused, _ = named[names[0]].generalFuse([named[n] for n in names[1:]])
print("n_solids fused =", len(fused.Solids), "expected", len(named))
print("sum box vol mm3 =", round(sum_vol, 3), " fused vol mm3 =", round(fused.Volume, 3),
      " diff =", round(abs(sum_vol - fused.Volume), 6))

# ring overlap check (pairwise common volume)
ring = ["ring_s", "ring_n", "ring_w", "ring_e"]
for i in range(len(ring)):
    for j in range(i + 1, len(ring)):
        common = named[ring[i]].common(named[ring[j]])
        v = common.Volume if common.Solids else 0.0
        print(f"ring overlap {ring[i]}&{ring[j]} vol={v:.6f}")

# die vs ring overlap
for d in [n for n in names if n.startswith("die_")]:
    for r in ring:
        c = named[d].common(named[r])
        v = c.Volume if c.Solids else 0.0
        if v > 1e-9:
            print(f"OVERLAP die/ring {d}&{r} = {v}")

thermal = fused

def exposed_top_faces(owning, side="top"):
    """Return list of FaceN that are external (uncovered) horizontal faces at the
    owning solid's Z extreme."""
    bbox = owning.BoundBox
    tol = 1e-6 * max(1.0, bbox.DiagonalLength)
    target_z = bbox.ZMax if side == "top" else bbox.ZMin
    want_nz = 1.0 if side == "top" else -1.0
    eps = 0.02
    hits = []
    for idx, face in enumerate(thermal.Faces):
        fbb = face.BoundBox
        if fbb.ZLength > tol or abs(fbb.ZMin - target_z) > tol:
            continue
        com = face.CenterOfMass
        if not (bbox.XMin - tol <= com.x <= bbox.XMax + tol and
                bbox.YMin - tol <= com.y <= bbox.YMax + tol):
            continue
        u0, u1, v0, v1 = face.ParameterRange
        n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
        if abs(abs(n.z) - 1.0) > 1e-3:
            continue
        # exposed test: point just outside the face along +/- z not inside any OTHER box
        probe = App.Vector(com.x, com.y, target_z + (eps if side == "top" else -eps))
        covered = False
        for nm, box in named.items():
            if box is owning:
                continue
            if box.isInside(probe, 1e-6, True):
                covered = True
                break
        if not covered:
            hits.append((idx + 1, round(face.Area, 2)))
    return hits

print("\n--- exposed top faces per convection region ---")
regions_top = (["substrate_top", "pcb_top"] +
               [f"die_{i}_top" for i in range(8)] +
               [f"ring_{s}_top" for s in ["s", "n", "w", "e"]])
for reg in regions_top:
    owner = reg.rsplit("_", 1)[0]
    hits = exposed_top_faces(named[owner], "top")
    print(f"{reg:18s} owner={owner:12s} exposed_faces={hits}")

print("pcb_bottom          owner=pcb          exposed_faces=", exposed_top_faces(named["pcb"], "bottom"))
sys.stdout.flush(); sys.stderr.flush()
os._exit(0)
