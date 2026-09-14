"""Load the CalculiX .frd result into the saved geometry FCStd and add a
FemPostPipeline, producing the FreeCAD-openable deliverable with a smooth
temperature gradient over the real finned heatsink + package."""
import os, sys
import FreeCAD as App

RUN = os.environ.get("THERMAL_SIM_RUN", "/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation/runs/gpu_pcb_heatsink_realgeo")
CASE = os.environ.get("THERMAL_SIM_CASE", "gpu_pcb_heatsink_realgeo")
fcstd = f"{RUN}/fem/{CASE}.FCStd"
frd = f"{RUN}/case/thermal.frd"

doc = App.openDocument(fcstd)

# find the analysis + mesh (the build script saved geometry + mesh; add an analysis)
import ObjectsFem
analysis = None
mesh_obj = None
for o in doc.Objects:
    if o.isDerivedFrom("Fem::FemAnalysis"):
        analysis = o
    if o.isDerivedFrom("Fem::FemMeshObject") or o.TypeId == "Fem::FemMeshObjectPython":
        mesh_obj = o
if analysis is None:
    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")
if mesh_obj is not None and analysis is not None:
    try:
        analysis.addObject(mesh_obj)
    except Exception:
        pass

from feminout import importCcxFrdResults
importCcxFrdResults.importFrd(frd, analysis, "CCX_")
doc.recompute()

result = None
for o in doc.Objects:
    if o.isDerivedFrom("Fem::FemResultObject"):
        result = o
        break
print("result object:", result.Name if result else None, flush=True)
if result is not None:
    temps = list(getattr(result, "Temperature", []) or [])
    if temps:
        print("temperature range K: %.2f .. %.2f" % (min(temps), max(temps)), flush=True)

# build a post pipeline for a smooth gradient view
try:
    pipeline = doc.addObject("Fem::FemPostPipeline", "Pipeline_CCX_Results")
    pipeline.load(result)
    doc.recompute()
    print("pipeline created:", pipeline.Name, flush=True)
except Exception as e:
    print("pipeline WARN:", e, flush=True)

doc.saveAs(f"{RUN}/fem/{CASE}_fem.FCStd")
print("saved:", f"{RUN}/fem/{CASE}_fem.FCStd", flush=True)
sys.stdout.flush()
os._exit(0)
