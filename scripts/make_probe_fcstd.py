"""Add two probe-marker spheres to a meshed convection FCStd and save a deliverable.

Runs under freecadcmd. Env:
  THERMAL_SIM_SRC_FCSTD  : runs/<case>/fem/<case>.FCStd  (geometry + mesh)
  THERMAL_SIM_OUT_FCSTD  : project-root deliverable path
  THERMAL_SIM_HS_XYZ     : "x,y,z" mm  heatsink-top probe
  THERMAL_SIM_PCB_XYZ    : "x,y,z" mm  PCB-bottom probe
  THERMAL_SIM_FRD        : optional .frd to import as a coloured temperature field
"""
import os
import sys
import FreeCAD as App


def vec(s):
    x, y, z = (float(t) for t in s.split(","))
    return App.Vector(x, y, z)


def main():
    src = os.environ["THERMAL_SIM_SRC_FCSTD"]
    out = os.environ["THERMAL_SIM_OUT_FCSTD"]
    hs = vec(os.environ["THERMAL_SIM_HS_XYZ"])
    pcb = vec(os.environ["THERMAL_SIM_PCB_XYZ"])
    frd = os.environ.get("THERMAL_SIM_FRD")

    doc = App.openDocument(src)
    print("opened", src, "objects:", [o.Name for o in doc.Objects], flush=True)

    for label, center in (("Probe_HeatsinkTop", hs), ("Probe_PCBbottom", pcb)):
        sph = doc.addObject("Part::Sphere", label)
        sph.Label = label
        sph.Radius = 1.5
        sph.Placement.Base = center
        print(f"added {label} at {tuple(center)}", flush=True)

    result_imported = False
    if frd and os.path.exists(frd):
        try:
            import feminout.importCcxFrdResults as frdimp
            frdimp.importFrd(frd, doc)
            result_imported = True
            print("imported FRD result field from", frd, flush=True)
        except Exception as exc:  # noqa
            print("FRD import skipped (non-fatal):", repr(exc), flush=True)

    doc.recompute()
    doc.saveAs(out)
    print("saved", out, "result_imported=", result_imported, flush=True)


if __name__ in ("__main__", os.path.splitext(os.path.basename(__file__))[0]):
    main()
    sys.stdout.flush()
    os._exit(0)
