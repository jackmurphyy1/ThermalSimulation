"""Export a FreeCAD FEM mesh to a clean Gmsh 2.2 .msh for Elmer.

Runs inside FreeCAD's interpreter (FreeCADCmd). Reads the solved/prepared
GPU-stack .FCStd, takes the linear-tet volume mesh and its per-material volume
groups (``*_Volumes``), and writes a minimal Gmsh mesh containing ONLY:

* one physical volume per material (so ElmerGrid makes one Elmer *body* each),
* one physical surface ``block_top`` = the aluminium tet faces lying on the
  block top plane (z = TOP_Z), used for the convection boundary.

Coordinates are converted mm -> m so downstream SI material/BC values are
consistent. A sidecar JSON records the body tag -> material map, per-body
volumes (m^3), and the silicon volume so the SIF writer can set the volumetric
heat source q = P / V_silicon.

Env vars: FC_IN (input .FCStd), MSH_OUT (output .msh), META_OUT (output .json),
TOP_Z_MM (block top plane, default -5.15), TOL_MM (plane tolerance, default 0.05).
"""

import json
import os

import FreeCAD as App

FC_IN = os.environ["FC_IN"]
MSH_OUT = os.environ["MSH_OUT"]
META_OUT = os.environ["META_OUT"]
TOP_Z_MM = float(os.environ.get("TOP_Z_MM", "-5.15"))
TOL_MM = float(os.environ.get("TOL_MM", "0.05"))

# SI thermal conductivities (W/(m*K)); graphite is orthotropic (in-plane, through).
# The "silicon" volume group is split into the heated dies (gpu_dies) and the
# unheated IO die remainder (silicon_other); both keep silicon conductivity.
MATERIAL_K = {
    "silicon": ("iso", 148.0),
    "gpu_dies": ("iso", 148.0),
    "silicon_other": ("iso", 148.0),
    "ceramic_alumina": ("iso", 24.0),
    "copper_bga_gpu": ("iso", 9.2376),
    "tim_cr910": ("iso", 9.2),
    "pyrolytic_graphite_sheet": ("ortho", (1500.0, 1500.0, 5.0)),
    "aluminium": ("iso", 237.0),
    "fr4_effective": ("iso", 1.0),
}

# Original Part::Feature whose shape defines the heated die region.
DIE_OBJ = os.environ.get("DIE_OBJ", "gpu_dies")

# Optional: emit the internal boundary shared by two material bodies as a named
# physical surface, so ElmerGrid can make it a discontinuous boundary for a
# thin-layer thermal-resistance (Heat Gap) BC. Used to model the graphite sheet
# as a virtual shell (through-plane resistance only) instead of a meshed volume.
INTERFACE_MATS = [m.strip() for m in os.environ.get("INTERFACE_MATS", "").split(",") if m.strip()]
INTERFACE_TAG = int(os.environ.get("INTERFACE_TAG", "200"))
INTERFACE_NAME = os.environ.get("INTERFACE_NAME", "graphite_interface")


def group_material(name):
    if not name.endswith("_Volumes"):
        return None
    base = name[: -len("_Volumes")]
    return base if base in MATERIAL_K else None


def main():
    doc = App.openDocument(FC_IN)
    fm = None
    for obj in doc.Objects:
        if hasattr(obj, "FemMesh"):
            try:
                if obj.FemMesh.NodeCount > 0:
                    fm = obj.FemMesh
                    break
            except Exception:
                pass
    if fm is None:
        raise RuntimeError("no FEM mesh with nodes found")

    nodes = fm.Nodes  # {id: Vector(mm)}

    # Shape that defines the heated die region (for splitting silicon).
    die_shape = None
    for obj in doc.Objects:
        if obj.Name == DIE_OBJ and hasattr(obj, "Shape"):
            die_shape = obj.Shape
            break

    # Material volume groups -> element id lists.
    mat_groups = {}
    for g in fm.Groups:
        nm = fm.getGroupName(g)
        mat = group_material(nm)
        if mat is not None and fm.getGroupElementType(g) == "Volume":
            mat_groups[mat] = list(fm.getGroupElements(g))

    # Split the silicon group into heated dies vs. the remainder.
    if "silicon" in mat_groups and die_shape is not None:
        dies, other = [], []
        for eid in mat_groups["silicon"]:
            en = fm.getElementNodes(eid)
            c = (nodes[en[0]] + nodes[en[1]] + nodes[en[2]] + nodes[en[3]]) * 0.25
            if die_shape.isInside(App.Vector(c.x, c.y, c.z), 1e-3, True):
                dies.append(eid)
            else:
                other.append(eid)
        del mat_groups["silicon"]
        mat_groups["gpu_dies"] = dies
        if other:
            mat_groups["silicon_other"] = other

    materials = sorted(mat_groups)  # deterministic body ordering
    body_tag = {mat: i + 1 for i, mat in enumerate(materials)}
    BLOCK_TOP_TAG = 100

    def tet_vol_m3(nids):
        a, b, c, d = (nodes[n] for n in nids[:4])
        v = abs((b - a).dot((c - a).cross(d - a))) / 6.0
        return v * 1e-9  # mm^3 -> m^3

    body_volume = {m: 0.0 for m in materials}

    # Collect volume elements with their body tag; collect block-top triangles.
    vol_elems = []  # (nid tuple, body_tag)
    top_tris = []   # (n1, n2, n3)
    iface_faces = {m: {} for m in INTERFACE_MATS}  # mat -> {sorted_key: (n1,n2,n3)}
    FACES = [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]

    for mat in materials:
        tag = body_tag[mat]
        is_al = mat == "aluminium"
        collect_iface = mat in INTERFACE_MATS
        for eid in mat_groups[mat]:
            en = fm.getElementNodes(eid)
            tet = en[:4]
            vol_elems.append((tet, tag))
            body_volume[mat] += tet_vol_m3(tet)
            if is_al:
                for f in FACES:
                    tri = [tet[f[0]], tet[f[1]], tet[f[2]]]
                    if all(abs(nodes[t].z - TOP_Z_MM) <= TOL_MM for t in tri):
                        top_tris.append(tri)
            if collect_iface:
                for f in FACES:
                    tri = (tet[f[0]], tet[f[1]], tet[f[2]])
                    iface_faces[mat][tuple(sorted(tri))] = tri

    # Faces shared by the two interface materials = the internal boundary between
    # them (each such face has one parent tet on each side).
    interface_tris = []
    interface_area_m2 = 0.0
    interface_z_mm = None
    if len(INTERFACE_MATS) == 2:
        a, b = INTERFACE_MATS
        shared = set(iface_faces[a]) & set(iface_faces[b])
        zvals = []
        for key in shared:
            tri = list(iface_faces[a][key])
            interface_tris.append(tri)
            p0, p1, p2 = (nodes[t] for t in tri)
            interface_area_m2 += 0.5 * (p1 - p0).cross(p2 - p0).Length * 1e-6
            zvals.extend(nodes[t].z for t in tri)
        if zvals:
            interface_z_mm = [min(zvals), max(zvals)]

    # Write Gmsh 2.2 ASCII.
    has_iface = len(interface_tris) > 0
    used_nodes = sorted(nodes.keys())
    with open(MSH_OUT, "w") as f:
        f.write("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n")
        f.write("$PhysicalNames\n")
        f.write("%d\n" % (len(materials) + 1 + (1 if has_iface else 0)))
        f.write('2 %d "block_top"\n' % BLOCK_TOP_TAG)
        if has_iface:
            f.write('2 %d "%s"\n' % (INTERFACE_TAG, INTERFACE_NAME))
        for mat in materials:
            f.write('3 %d "%s"\n' % (body_tag[mat], mat))
        f.write("$EndPhysicalNames\n")

        f.write("$Nodes\n%d\n" % len(used_nodes))
        for nid in used_nodes:
            v = nodes[nid]
            f.write("%d %.9g %.9g %.9g\n" % (nid, v.x * 1e-3, v.y * 1e-3, v.z * 1e-3))
        f.write("$EndNodes\n")

        n_elem = len(top_tris) + len(interface_tris) + len(vol_elems)
        f.write("$Elements\n%d\n" % n_elem)
        eid = 0
        for tri in top_tris:
            eid += 1
            f.write("%d 2 2 %d %d %d %d %d\n" % (eid, BLOCK_TOP_TAG, BLOCK_TOP_TAG, tri[0], tri[1], tri[2]))
        for tri in interface_tris:
            eid += 1
            f.write("%d 2 2 %d %d %d %d %d\n" % (eid, INTERFACE_TAG, INTERFACE_TAG, tri[0], tri[1], tri[2]))
        for tet, tag in vol_elems:
            eid += 1
            f.write("%d 4 2 %d %d %d %d %d %d\n" % (eid, tag, tag, tet[0], tet[1], tet[2], tet[3]))
        f.write("$EndElements\n")

    meta = {
        "source_fcstd": FC_IN,
        "materials": materials,
        "body_tag": body_tag,
        "block_top_tag": BLOCK_TOP_TAG,
        "body_volume_m3": body_volume,
        "silicon_volume_m3": body_volume.get("silicon"),
        "n_nodes": len(used_nodes),
        "n_tets": len(vol_elems),
        "n_top_tris": len(top_tris),
        "top_z_mm": TOP_Z_MM,
        "interface_tag": INTERFACE_TAG if has_iface else None,
        "interface_name": INTERFACE_NAME if has_iface else None,
        "interface_mats": INTERFACE_MATS if has_iface else None,
        "interface_n_tris": len(interface_tris),
        "interface_area_m2": interface_area_m2 if has_iface else None,
        "interface_z_mm": interface_z_mm,
        "material_k": {m: MATERIAL_K[m] for m in materials},
    }
    with open(META_OUT, "w") as f:
        json.dump(meta, f, indent=2)

    print("OK nodes=%d tets=%d top_tris=%d iface_tris=%d bodies=%d silicon_V=%.6e m3"
          % (len(used_nodes), len(vol_elems), len(top_tris), len(interface_tris),
             len(materials), body_volume.get("silicon", 0.0)))


main()
