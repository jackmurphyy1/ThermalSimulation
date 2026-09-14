#!/usr/bin/env python3
"""Write a ParaView .vtu (linear hexahedra, C3D8) for the PCB-expansion run.

The repo frd_to_vtu.py only handles C3D4 tets; this split-die stack is a
structured C3D8 hex mesh, so we rebuild the exact mesh deterministically and
attach the CalculiX nodal temperatures (converted Kelvin-rise -> absolute degC).
"""
import sys
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S          # noqa: E402

AMBIENT_C = 25.0
VTK_HEX = 12


def write_vtu(mesh, temps, out, ambient_C=AMBIENT_C):
    """Write a linear-hex (C3D8) .vtu from a built mesh + nodal Kelvin-rise temps."""
    nid = [n[0] for n in mesh["nodes"]]
    idx = {n: i for i, n in enumerate(nid)}
    coord = {n[0]: (n[1], n[2], n[3]) for n in mesh["nodes"]}

    layer_names = list(mesh["elems_by_layer"].keys())
    lid = {nm: i for i, nm in enumerate(layer_names)}

    cells = []
    for nm, elist in mesh["elems_by_layer"].items():
        for e in elist:
            conn = [idx[n] for n in e[1:9]]
            cells.append((conn, lid[nm]))

    npts = len(nid)
    ncell = len(cells)

    L = []
    A = L.append
    A('<?xml version="1.0"?>')
    A('<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">')
    A('  <UnstructuredGrid>')
    A('    <Piece NumberOfPoints="%d" NumberOfCells="%d">' % (npts, ncell))

    A('      <Points>')
    A('        <DataArray type="Float32" NumberOfComponents="3" format="ascii">')
    for n in nid:
        x, y, z = coord[n]
        A("          %.6g %.6g %.6g" % (x * 1e3, y * 1e3, z * 1e3))
    A('        </DataArray>')
    A('      </Points>')

    A('      <PointData Scalars="Temperature_C">')
    A('        <DataArray type="Float32" Name="Temperature_C" format="ascii">')
    for n in nid:
        A("          %.6g" % (temps.get(n, 0.0) + ambient_C))
    A('        </DataArray>')
    A('        <DataArray type="Float32" Name="Trise_K" format="ascii">')
    for n in nid:
        A("          %.6g" % temps.get(n, 0.0))
    A('        </DataArray>')
    A('      </PointData>')

    A('      <CellData Scalars="layer_id">')
    A('        <DataArray type="Int32" Name="layer_id" format="ascii">')
    for _, li in cells:
        A("          %d" % li)
    A('        </DataArray>')
    A('      </CellData>')

    A('      <Cells>')
    A('        <DataArray type="Int64" Name="connectivity" format="ascii">')
    for conn, _ in cells:
        A("          " + " ".join(str(c) for c in conn))
    A('        </DataArray>')
    A('        <DataArray type="Int64" Name="offsets" format="ascii">')
    off = 0
    for _ in cells:
        off += 8
        A("          %d" % off)
    A('        </DataArray>')
    A('        <DataArray type="UInt8" Name="types" format="ascii">')
    for _ in cells:
        A("          %d" % VTK_HEX)
    A('        </DataArray>')
    A('      </Cells>')
    A('    </Piece>')
    A('  </UnstructuredGrid>')
    A('</VTKFile>')

    Path(out).write_text("\n".join(L) + "\n")
    tvals = [temps.get(n, 0.0) + ambient_C for n in nid]
    return dict(vtu=str(out), n_points=npts, n_cells=ncell,
                layers={nm: len(mesh["elems_by_layer"][nm]) for nm in layer_names},
                Tmin_C=round(min(tvals), 4), Tmax_C=round(max(tvals), 4),
                size_MB=round(Path(out).stat().st_size / 1e6, 2))


def main():
    import solve_pcb_expansion as P             # noqa: E402
    run = HERE.parent / "ThermalSimExpansion4_PCB" / "thermal_runs" \
        / "hypercard_gpu_pcb_expansion_300W"
    frd = run / "hypercard_gpu_pcb_expansion_300W.frd"
    out = run / "hypercard_gpu_pcb_expansion_300W.vtu"

    case = P.case_pcb_expansion(P.POWER_W)
    mesh = S.build_mesh(case)
    temps = S.parse_frd_temps(frd)
    info = write_vtu(mesh, temps, out)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
