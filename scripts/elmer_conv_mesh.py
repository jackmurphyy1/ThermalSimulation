#!/usr/bin/env python3
"""Build the Elmer CFD mesh: air duct over the Expansion8 combined block.

Geometry (SI metres, Elmer-native):
  * air duct  340 x 120 x 45 mm  (flow +X)
  * combined block 210 x 80 x 27 mm resting on the duct floor (z=0), 50 mm from
    the inlet, centred in Y. This is the Expansion8 CombinedHeatsink footprint.

The duct and block are OCC-fragmented so they share a CONFORMAL interface (one
mesh, two bodies) -> proper conjugate heat transfer. Volumes and surfaces are
tagged by GEOMETRY (centre of mass / bounding box / #adjacent volumes), never by
fragile auto-numbers:

  Physical Volume : air(1)  block(2)
  Physical Surface: inlet(1) outlet(2) walls(3) block_base(4) interface(5)

Writes a gmsh msh2 file; ElmerGrid then converts it to an Elmer mesh dir.
"""
import sys
import gmsh

# ---- duct + block geometry (metres) ----------------------------------------
DUCT = (0.340, 0.120, 0.045)               # Lx, Ly, Lz
BLK = (0.210, 0.080, 0.027)                 # block dims
BLK_X0 = 0.050                              # block start from inlet
BLK_Y0 = 0.5 * (DUCT[1] - BLK[1])           # centred in Y  -> 0.020
BLK_Z0 = 0.0                                # on the floor
EPS = 1e-6


def build(out_msh, lc_global=0.005, lc_block=0.0025):
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 1)
    gmsh.model.add("duct_block")
    occ = gmsh.model.occ

    duct = occ.addBox(0, 0, 0, *DUCT)
    block = occ.addBox(BLK_X0, BLK_Y0, BLK_Z0, *BLK)
    # fragment -> conformal shared interface; both volumes preserved
    occ.fragment([(3, duct)], [(3, block)])
    occ.synchronize()

    # ---- classify volumes by MASS (block is the smaller, known volume) -----
    blk_mass = BLK[0] * BLK[1] * BLK[2]
    vol_air = vol_block = None
    for dim, tag in gmsh.model.getEntities(3):
        m = gmsh.model.occ.getMass(dim, tag)
        if abs(m - blk_mass) < 1e-8:
            vol_block = tag
        else:
            vol_air = tag
    assert vol_air and vol_block, (vol_air, vol_block)

    # ---- classify surfaces -------------------------------------------------
    inlet, outlet, walls, base, interface = [], [], [], [], []
    for dim, tag in gmsh.model.getEntities(2):
        up, _ = gmsh.model.getAdjacencies(dim, tag)
        internal = len(up) == 2                     # shared by 2 volumes
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(dim, tag)
        cx, cy, cz = 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)
        if internal:
            interface.append(tag)                   # block <-> air (CHT)
        elif x1 < BLK_X0 * 0.5:                      # x ~ 0
            inlet.append(tag)
        elif x0 > DUCT[0] - EPS - 1e-4:              # x ~ Lx
            outlet.append(tag)
        elif z1 < EPS + 1e-4:                        # z ~ 0 floor
            in_fp = (BLK_X0 - EPS < cx < BLK_X0 + BLK[0] + EPS and
                     BLK_Y0 - EPS < cy < BLK_Y0 + BLK[1] + EPS)
            (base if in_fp else walls).append(tag)
        else:                                        # top + two sides
            walls.append(tag)

    def pg(dim, tags, name, num):
        gmsh.model.addPhysicalGroup(dim, tags, num)
        gmsh.model.setPhysicalName(dim, num, name)

    pg(3, [vol_air], "air", 1)
    pg(3, [vol_block], "block", 2)
    pg(2, inlet, "inlet", 1)
    pg(2, outlet, "outlet", 2)
    pg(2, walls, "walls", 3)
    pg(2, base, "block_base", 4)
    pg(2, interface, "interface", 5)

    print("ZZZ volumes: air=%s block=%s" % (vol_air, vol_block))
    print("ZZZ surfaces: inlet=%d outlet=%d walls=%d base=%d interface=%d"
          % (len(inlet), len(outlet), len(walls), len(base), len(interface)))

    # ---- mesh sizing: finer on the block + its interface ------------------
    gmsh.option.setNumber("Mesh.MeshSizeMin", lc_block)
    gmsh.option.setNumber("Mesh.MeshSizeMax", lc_global)
    fld = gmsh.model.mesh.field
    fld.add("Distance", 1)
    fld.setNumbers(1, "SurfacesList", interface + base)
    fld.add("Threshold", 2)
    fld.setNumber(2, "InField", 1)
    fld.setNumber(2, "SizeMin", lc_block)
    fld.setNumber(2, "SizeMax", lc_global)
    fld.setNumber(2, "DistMin", 0.004)
    fld.setNumber(2, "DistMax", 0.030)
    fld.setAsBackgroundMesh(2)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)

    gmsh.model.mesh.generate(3)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.write(out_msh)
    ne = gmsh.model.mesh.getElements(3)
    print("ZZZ 3D elements: %d" % sum(len(t) for t in ne[1]))
    gmsh.finalize()


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "duct_block.msh"
    lcg = float(sys.argv[2]) if len(sys.argv) > 2 else 0.005
    lcb = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0025
    build(out, lcg, lcb)
