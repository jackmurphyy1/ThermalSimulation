#!/usr/bin/env python3
"""Air-only Elmer CFD mesh for the OPTIMIZED plate-fin heat sink, single-pitch cell.

Fresh unit-cell mesh for the vapor-chamber optimum (ThermalSimExpansion9): copper
plate fins 0.5 mm thick on a 1.0 mm pitch (0.5 mm channel), 42 mm tall, 210 mm long
along the flow, on an 8 mm base. The 115-fin array is periodic in Y, so we model ONE
pitch (fin + gap) with SYMMETRY planes at the two Y edges (fin/channel mid-planes)
and scale the result x N_fin. This is the same infinite-array unit-cell method used
for the 5-mph anchor, now at the real design geometry and 1000 ft/min (5.08 m/s).

Geometry (SI metres, flow +X), infinite array in Y (symmetry), real duct top:
  * unit cell   pitch 1.0 mm wide, duct height 53 mm (base 8 + fin 42 + 3 clearance)
  * base block  210(X) x pitch(Y) x 8(Z) mm, X0 from inlet, on floor
  * one fin     210(X) x 0.5(Y) x 42(Z) mm, centred in the pitch, on the base

Surface tags (contiguous, ElmerGrid renumbers to match):
  inlet(1)  x~0
  outlet(2) x~L
  symmetry(3) the two y=0 / y=pitch planes (mirror; Velocity 2 = 0)
  walls(4)  duct top ceiling (z~DUCT_H) + duct floor (z~0)
  interface(5) base top (gap floor) + base front/back + fin faces/top/ends
"""
import sys
import gmsh

# --- OPTIMIZED fin-sink spec (matches build_vaporchamber_fcstd.py) ---
FIN_T = 0.0005      # 0.5 mm fin thickness
GAP = 0.0005        # 0.5 mm channel
PITCH = FIN_T + GAP  # 1.0 mm
FIN_H = 0.042       # 42 mm tall fins
FIN_L = 0.210       # 210 mm long (= base length, along flow)
BLK_H = 0.008       # 8 mm vapor-chamber base height
TOP_CLR = 0.003     # 3 mm clearance fin-tip -> duct ceiling

X_UP = 0.030        # upstream padding
X_DN = 0.090        # downstream tail (clear the wake)
L = X_UP + FIN_L + X_DN
DUCT_H = BLK_H + FIN_H + TOP_CLR   # 0.053

X0 = X_UP                     # base/fin leading edge
FIN_Y0 = 0.5 * (PITCH - FIN_T)  # 0.00025 -> fin centred in pitch
FIN_Y1 = FIN_Y0 + FIN_T
BLK_TOP = BLK_H
FIN_TOP = BLK_H + FIN_H       # 0.050
EPS = 1e-7


def build(out_msh, lc_far=0.0025, lc_chan=0.00010, lc_wall=0.0003, dist_max=0.008):
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 1)
    gmsh.model.add("finned_air_1000fpm")
    occ = gmsh.model.occ

    slab = occ.addBox(0, 0, 0, L, PITCH, DUCT_H)
    block = occ.addBox(X0, 0, 0, FIN_L, PITCH, BLK_H)
    fin = occ.addBox(X0, FIN_Y0, BLK_TOP, FIN_L, FIN_T, FIN_H)
    air, _ = occ.cut([(3, slab)], [(3, block), (3, fin)])
    occ.synchronize()
    vol_air = air[0][1]

    inlet, outlet, sym, walls, interface = [], [], [], [], []
    for dim, tag in gmsh.model.getEntities(2):
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(dim, tag)
        if x1 < EPS + 1e-4 and x1 < X0 * 0.5:          # x ~ 0
            inlet.append(tag)
        elif x0 > L - 1e-4:                            # x ~ L
            outlet.append(tag)
        elif y1 < 1e-5 or y0 > PITCH - 1e-5:           # y=0 or y=pitch plane
            sym.append(tag)
        elif z0 > DUCT_H - 1e-5:                        # duct ceiling
            walls.append(tag)
        elif z1 < 1e-5:                                 # duct floor (z~0)
            walls.append(tag)
        else:
            interface.append(tag)                       # base+fin wetted walls

    def pg(dim, tags, name, num):
        gmsh.model.addPhysicalGroup(dim, tags, num)
        gmsh.model.setPhysicalName(dim, num, name)

    pg(3, [vol_air], "air", 1)
    pg(2, inlet, "inlet", 1)
    pg(2, outlet, "outlet", 2)
    pg(2, sym, "symmetry", 3)
    pg(2, walls, "walls", 4)
    pg(2, interface, "interface", 5)
    print("ZZZ volume air=%d" % vol_air)
    print("ZZZ surfaces: inlet=%d outlet=%d sym=%d walls=%d interface=%d"
          % (len(inlet), len(outlet), len(sym), len(walls), len(interface)))

    # fine mesh in the channel (near the fin walls), coarse in the open duct
    fld = gmsh.model.mesh.field
    fld.add("Distance", 1)
    fld.setNumbers(1, "SurfacesList", interface)
    fld.add("Threshold", 2)
    fld.setNumber(2, "InField", 1)
    fld.setNumber(2, "SizeMin", lc_chan)
    fld.setNumber(2, "SizeMax", lc_far)
    fld.setNumber(2, "DistMin", 0.0)
    fld.setNumber(2, "DistMax", dist_max)
    fld.setAsBackgroundMesh(2)

    gmsh.option.setNumber("Mesh.MeshSizeMin", lc_chan)
    gmsh.option.setNumber("Mesh.MeshSizeMax", lc_far)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)

    gmsh.model.mesh.generate(3)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.write(out_msh)
    ne = gmsh.model.mesh.getElements(3)
    print("ZZZ 3D elements: %d" % sum(len(t) for t in ne[1]))
    gmsh.finalize()


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "finned_air_1000fpm.msh"
    lc_far = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0025
    lc_chan = float(sys.argv[3]) if len(sys.argv) > 3 else 0.00010
    dist_max = float(sys.argv[4]) if len(sys.argv) > 4 else 0.008
    build(out, lc_far, lc_chan, dist_max=dist_max)
