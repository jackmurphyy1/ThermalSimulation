"""Parse a CalculiX .frd (nodes + C3D4 elements + nodal NDTEMP) and

  * write a ParaView-openable .vtu (UnstructuredGrid, linear tetra, Temperature
    point-data in degrees C), and
  * report the two standing temperature sensors (heatsink TOP plane = global z-max,
    PCB BOTTOM plane = global z-min), the hotspot, and Tmin/Tmax.

Pure-Python, no FreeCAD / no venv packages required -- runs under either interpreter.
Temperatures in the frd are Kelvin; everything reported/written here is degrees C.

Usage:  python scripts/frd_to_vtu.py <thermal.frd> <out.vtu> [--json <out.json>]
"""
import sys
import json
import struct
import base64


def parse_frd(path):
    nodes = {}      # nid -> (x, y, z)
    elems = {}      # eid -> (n1, n2, n3, n4)
    temps = {}      # nid -> T (Kelvin)
    mode = None
    pending_elem = None
    with open(path) as fh:
        for line in fh:
            s = line.rstrip("\n")
            st = s.strip()
            if "2C" in s[:10] and st.split()[0] == "2C":
                mode = "nodes"; continue
            if "3C" in s[:10] and st.split()[0] == "3C":
                mode = "elems"; continue
            if st.startswith("-4") and "NDTEMP" in s:
                mode = "temp"; continue
            if st.startswith("-4"):
                mode = None; continue
            if st.startswith("-3"):
                mode = None; pending_elem = None; continue
            if st.startswith("-5"):
                continue
            if mode == "nodes" and st.startswith("-1"):
                nid = int(s[3:13])
                nodes[nid] = (float(s[13:25]), float(s[25:37]), float(s[37:49]))
            elif mode == "elems":
                if st.startswith("-1"):
                    pending_elem = int(s[3:13])
                elif st.startswith("-2") and pending_elem is not None:
                    parts = st.split()[1:]
                    elems[pending_elem] = tuple(int(x) for x in parts)
                    pending_elem = None
            elif mode == "temp" and st.startswith("-1"):
                nid = int(s[3:13]); temps[nid] = float(s[13:25])
    return nodes, elems, temps


def write_vtu(path, nodes, elems, temps, offset=273.15):
    nid_list = sorted(nodes)
    idx = {nid: i for i, nid in enumerate(nid_list)}
    npts = len(nid_list)
    pts = []
    for nid in nid_list:
        pts.extend(nodes[nid])
    cell_ids = [e for e in sorted(elems) if len(elems[e]) in (4, 6, 8)]
    conn = []
    offsets = []
    off = 0
    types = []
    VTK = {4: 10, 6: 13, 8: 12}   # VTK_TETRA, VTK_WEDGE, VTK_HEXAHEDRON
    for e in cell_ids:
        en = elems[e]
        for n in en:
            conn.append(idx[n])
        off += len(en)
        offsets.append(off)
        types.append(VTK[len(en)])
    tvals = [(temps.get(nid, float("nan")) - offset) for nid in nid_list]

    def b64(fmt, seq):
        raw = struct.pack("<" + fmt * len(seq), *seq)
        header = struct.pack("<I", len(raw))
        return base64.b64encode(header).decode() + base64.b64encode(raw).decode()

    with open(path, "w") as f:
        f.write('<?xml version="1.0"?>\n')
        f.write('<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian" header_type="UInt32">\n')
        f.write('  <UnstructuredGrid>\n')
        f.write('    <Piece NumberOfPoints="%d" NumberOfCells="%d">\n' % (npts, len(cell_ids)))
        f.write('      <PointData Scalars="Temperature_C">\n')
        f.write('        <DataArray type="Float64" Name="Temperature_C" format="binary">\n')
        f.write('          ' + b64("d", tvals) + '\n')
        f.write('        </DataArray>\n')
        f.write('      </PointData>\n')
        f.write('      <Points>\n')
        f.write('        <DataArray type="Float64" NumberOfComponents="3" format="binary">\n')
        f.write('          ' + b64("d", pts) + '\n')
        f.write('        </DataArray>\n')
        f.write('      </Points>\n')
        f.write('      <Cells>\n')
        f.write('        <DataArray type="Int64" Name="connectivity" format="binary">\n')
        f.write('          ' + b64("q", conn) + '\n')
        f.write('        </DataArray>\n')
        f.write('        <DataArray type="Int64" Name="offsets" format="binary">\n')
        f.write('          ' + b64("q", offsets) + '\n')
        f.write('        </DataArray>\n')
        f.write('        <DataArray type="UInt8" Name="types" format="binary">\n')
        f.write('          ' + b64("B", types) + '\n')
        f.write('        </DataArray>\n')
        f.write('      </Cells>\n')
        f.write('    </Piece>\n')
        f.write('  </UnstructuredGrid>\n')
        f.write('</VTKFile>\n')
    return npts, len(cell_ids)


def sensors(nodes, temps, tol=0.20, offset=273.15):
    zs = [v[2] for v in nodes.values()]
    zmin, zmax = min(zs), max(zs)
    out = {}
    for name, zt in (("heatsink_top", zmax), ("pcb_bottom", zmin)):
        vals = [temps[n] - offset for n, v in nodes.items()
                if abs(v[2] - zt) < tol and n in temps]
        out[name] = {"z_mm": zt, "n": len(vals),
                     "mean_C": sum(vals) / len(vals) if vals else None,
                     "max_C": max(vals) if vals else None,
                     "min_C": min(vals) if vals else None}
    return out


def main():
    frd = sys.argv[1]
    vtu = sys.argv[2]
    json_out = None
    if "--json" in sys.argv:
        json_out = sys.argv[sys.argv.index("--json") + 1]
    offset = 273.15
    if "--offset" in sys.argv:
        offset = float(sys.argv[sys.argv.index("--offset") + 1])
    nodes, elems, temps = parse_frd(frd)
    npts, ncells = write_vtu(vtu, nodes, elems, temps, offset=offset)
    sen = sensors(nodes, temps, offset=offset)
    allc = [t - offset for t in temps.values()]
    hot = max(temps, key=temps.get)
    hx, hy, hz = nodes[hot]
    summary = {
        "frd": frd, "vtu": vtu, "vtu_points": npts, "vtu_cells": ncells,
        "n_nodes": len(nodes), "n_elems": len(elems), "n_temps": len(temps),
        "sensors": sen,
        "temperature_C": {"min": min(allc), "max": max(allc)},
        "hotspot": {"T_C": temps[hot] - offset, "xyz_mm": [hx, hy, hz]},
    }
    print("VTU  points=%d cells=%d -> %s" % (npts, ncells, vtu))
    for name, st in sen.items():
        print("SENSOR %-13s z=%.3f n=%d mean=%.4f C  max=%.4f C" %
              (name, st["z_mm"], st["n"], st["mean_C"], st["max_C"]))
    print("Tmin=%.4f C  Tmax=%.4f C   HOTSPOT %.4f C at (%.2f,%.2f,%.2f)" %
          (min(allc), max(allc), temps[hot] - offset, hx, hy, hz))
    if json_out:
        with open(json_out, "w") as f:
            json.dump(summary, f, indent=2)
    return summary


if __name__ == "__main__":
    main()
