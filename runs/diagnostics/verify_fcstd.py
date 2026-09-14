import os,sys
from pathlib import Path
import FreeCAD as App
ROOT=Path(os.environ["ROOT"])
doc=App.openDocument(str(ROOT/"runs/gpu_pcb_detailed/fem/gpu_pcb_detailed_fem.FCStd"))
res=doc.getObject("CCX_Results")
pipe=doc.getObject("Pipeline_CCX_Results")
temps=list(getattr(res,"Temperature",[]) or [])
print("CCX_Results present:",res is not None,"n_temps",len(temps),"min",round(min(temps),2),"max",round(max(temps),2))
print("Pipeline present:",pipe is not None, "type", pipe.TypeId if pipe else None)
mesh=doc.getObject("gpu_pcb_detailed_mesh")
print("mesh nodes",mesh.FemMesh.NodeCount,"vols",mesh.FemMesh.VolumeCount)
sys.stdout.flush(); os._exit(0)
