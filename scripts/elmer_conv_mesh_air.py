#!/usr/bin/env python3
"""Build the AIR-ONLY Elmer CFD mesh, refined near the block.

For extracting the air-side convective coefficient h we only need the FLUID
domain: the block is a fixed-temperature wall, not a conducting body. So we
mesh air = duct MINUS block (a rectangular notch on the floor) and grade the
element size DOWN near the block wetted surface so the thermal boundary layer
(~1 mm near the leading edge, growing downstream) is resolved. gmsh's
BoundaryLayer field is 2D-only in this build, so we use a graded ISOTROPIC
refinement (Distance + Threshold) rather than anisotropic prisms.

Geometry (SI metres, flow +X):
  * air duct      340 x 120 x 45 mm
  * block notch   210 x 80 x 27 mm on the floor, 50 mm from inlet, centred in Y

Surface tagging is by Z-EXTENT (robust; the duct-floor-with-hole centroid falls
inside the block footprint, so a centroid test is unreliable):
  inlet(1)  x~0
  outlet(2) x~Lx
  walls(3)  duct top/sides/floor  (reach z~0.045 or lie at z~0)
  interface(4) block top + 4 sides (top of face reaches z~0.027, never 0.045)"""
import sys
import gmsh

DUCT = (0.340, 0.120, 0.045)
BLK = (0.210, 0.080, 0.027)
BLK_X0 = 0.050
BLK_Y0 = 0.5 * (DUCT[1] - BLK[1])          # 0.020
BLK_Z0 = 0.0
BLK_TOP = BLK_Z0 + BLK[2]                   # 0.027
DUCT_TOP = DUCT[2]                          # 0.045
EPS = 1e-6


def build(out_msh, lc_global=0.006, lc_block=0.003, dist_max=0.035):
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 1)
    gmsh.model.add("duct_air")
    occ = gmsh.model.occ

    duct = occ.addBox(0, 0, 0, *DUCT)
    block = occ.addBox(BLK_X0, BLK_Y0, BLK_Z0, *BLK)
    air, _ = occ.cut([(3, duct)], [(3, block)])   # air = duct - block
    occ.synchronize()
    vol_air = air[0][1]

    # ---- classify surfaces by z-extent -----------------------------------
    inlet, outlet, walls, interface = [], [], [], []
    for dim, tag in gmsh.model.getEntities(2):
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(dim, tag)
        if x1 < BLK_X0 * 0.5:                       # x ~ 0
            inlet.append(tag)
        elif x0 > DUCT[0] - 1e-4:                   # x ~ Lx
            outlet.append(tag)
        elif z1 > DUCT_TOP - 1e-4:                  # reaches duct ceiling
            walls.append(tag)                       # duct top or y-side walls
        elif z1 < 1e-4:                             # flat on the floor z~0
            walls.append(tag)                       # duct floor (with hole)
        elif abs(z1 - BLK_TOP) < 1e-4:              # top reaches block height
            interface.append(tag)                   # block top + 4 sides
        else:
            walls.append(tag)

    def pg(dim, tags, name, num):
        gmsh.model.addPhysicalGroup(dim, tags, num)
        gmsh.model.setPhysicalName(dim, num, name)

    pg(3, [vol_air], "air", 1)
    pg(2, inlet, "inlet", 1)
    pg(2, outlet, "outlet", 2)
    pg(2, walls, "walls", 3)
    pg(2, interface, "interface", 4)
    print("ZZZ volume: air=%s" % vol_air)
    print("ZZZ surfaces: inlet=%d outlet=%d walls=%d interface=%d"
          % (len(inlet), len(outlet), len(walls), len(interface)))

    # ---- size field: fine near the block, coarse far away -----------------
    # (gmsh's BoundaryLayer field is 2D-only in this build, so we resolve the
    #  near-wall thermal layer with a graded ISOTROPIC refinement instead.)
    fld = gmsh.model.mesh.field
    fld.add("Distance", 1)
    fld.setNumbers(1, "SurfacesList", interface)
    fld.add("Threshold", 2)
    fld.setNumber(2, "InField", 1)
    fld.setNumber(2, "SizeMin", lc_block)
    fld.setNumber(2, "SizeMax", lc_global)
    fld.setNumber(2, "DistMin", 0.0)
    fld.setNumber(2, "DistMax", dist_max)
    fld.setAsBackgroundMesh(2)

    gmsh.option.setNumber("Mesh.MeshSizeMin", lc_block)
    gmsh.option.setNumber("Mesh.MeshSizeMax", lc_global)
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
    out = sys.argv[1] if len(sys.argv) > 1 else "duct_air.msh"
    lcg = float(sys.argv[2]) if len(sys.argv) > 2 else 0.006
    lcb = float(sys.argv[3]) if len(sys.argv) > 3 else 0.003
    dmax = float(sys.argv[4]) if len(sys.argv) > 4 else 0.035
    build(out, lcg, lcb, dmax)
