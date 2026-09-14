#!/usr/bin/env python3
"""Deterministic mesh surgery: insert an extruded prism (C3D6) graphite layer
into an existing conformal no-graphite CalculiX deck.

Starting point: the block (aluminium) sits directly on the TIM at the interface
plane z = zp (== -33.1 mm), sharing ~2110 nodes / ~4066 triangular facets.

Surgery:
  1. Split the interface nodes: TIM keeps the originals at zp; the block gets
     copies lifted to zp + thk.
  2. Rigidly lift every other block/pole node with z >= zp by +thk so the block
     translates up by `thk` mm and the pole extends by `thk` mm.
  3. Fill the new zp .. zp+thk gap over the block<->TIM interface with N stacked
     C3D6 wedge layers per interface triangle, sharing interior nodes between
     layers (node "ladders").
  4. Assign an orthotropic graphite material (kx=ky in-plane, kz through-plane).

The pole (which does not touch the TIM) is bored -- no prisms there -- exactly
as in the meshed-volume model.

Units are FreeCAD's mm-t-s: length mm, conductivity numeric == W/m/K.

Usage:
  python3 scripts/graphite_prism_surgery.py \
      --in Calculix/gpu_h3500_no_graphite/case/thermal.inp \
      --out /tmp/prism/case.inp \
      --layers 4 --thickness 0.1 --kip 1500 --kz 5 [--dry-run]
"""
import argparse
import sys


def parse_deck(path):
    with open(path) as fh:
        lines = fh.readlines()

    nodes = {}          # nid -> [x, y, z]
    node_hdr_idx = None  # index of the "*Node" header line
    node_end_idx = None  # index one past the last node data line
    elems = {}          # eid -> [n1, n2, n3, n4]
    elem_hdr_idx = None
    elem_end_idx = None
    elsets = {}         # name -> set(eid)
    step_idx = None

    section = None
    cur_elset = None
    for i, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            continue
        if s.startswith('*'):
            low = s.lower()
            if low.startswith('*node') and 'nset=nall' in low and node_hdr_idx is None:
                section = 'node'
                node_hdr_idx = i
            elif low.startswith('*element') and 'c3d4' in low and 'evolumes' in low:
                section = 'elem'
                elem_hdr_idx = i
            elif low.startswith('*elset'):
                section = 'elset'
                cur_elset = s.split('ELSET=')[-1].split(',')[0].strip()
                elsets.setdefault(cur_elset, set())
            elif low.startswith('*step') and step_idx is None:
                step_idx = i
                section = None
            else:
                section = None
            # mark ends of node/elem data blocks when we leave them
            if section != 'node' and node_hdr_idx is not None and node_end_idx is None:
                node_end_idx = i
            if section != 'elem' and elem_hdr_idx is not None and elem_end_idx is None:
                elem_end_idx = i
            continue
        # data line
        if section == 'node':
            parts = [p for p in s.replace(',', ' ').split() if p]
            nid = int(parts[0])
            nodes[nid] = [float(parts[1]), float(parts[2]), float(parts[3])]
        elif section == 'elem':
            parts = [p for p in s.replace(',', ' ').split() if p]
            eid = int(parts[0])
            elems[eid] = [int(x) for x in parts[1:5]]
        elif section == 'elset':
            for tok in s.replace(',', ' ').split():
                try:
                    elsets[cur_elset].add(int(tok))
                except ValueError:
                    pass  # nested elset reference (name) -- ignored

    return {
        'lines': lines,
        'nodes': nodes,
        'node_hdr_idx': node_hdr_idx,
        'node_end_idx': node_end_idx,
        'elems': elems,
        'elem_hdr_idx': elem_hdr_idx,
        'elem_end_idx': elem_end_idx,
        'elsets': elsets,
        'step_idx': step_idx,
    }


def tri_normal_z(a, b, c):
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = c[0] - a[0], c[1] - a[1]
    return ux * vy - uy * vx  # z-component of (b-a) x (c-a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp', required=True)
    ap.add_argument('--out', dest='out', required=True)
    ap.add_argument('--layers', type=int, default=4)
    ap.add_argument('--thickness', type=float, default=0.1, help='mm')
    ap.add_argument('--kip', type=float, default=1500.0, help='in-plane W/mK')
    ap.add_argument('--kz', type=float, default=5.0, help='through-plane W/mK')
    ap.add_argument('--alu-elset', default='aluminiumSolid')
    ap.add_argument('--tim-elset', default='tim_cr910Solid')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    N = args.layers
    thk = args.thickness

    d = parse_deck(args.inp)
    nodes, elems, elsets = d['nodes'], d['elems'], d['elsets']
    print(f"parsed: {len(nodes)} nodes, {len(elems)} tets, "
          f"elsets={sorted(elsets)}")

    if args.alu_elset not in elsets or args.tim_elset not in elsets:
        sys.exit(f"missing elset(s): {args.alu_elset} / {args.tim_elset}")

    alu_e = elsets[args.alu_elset]
    tim_e = elsets[args.tim_elset]

    alu_nodes = set()
    for e in alu_e:
        alu_nodes.update(elems[e])
    tim_nodes = set()
    for e in tim_e:
        tim_nodes.update(elems[e])

    iface_nodes = alu_nodes & tim_nodes
    # interface plane z
    zs = sorted(nodes[n][2] for n in iface_nodes)
    zp = zs[len(zs) // 2]
    tol = 1e-4
    # keep only nodes actually on the plane (guard against strays)
    iface_nodes = {n for n in iface_nodes if abs(nodes[n][2] - zp) < 1e-3}
    print(f"interface plane z = {zp:.4f} mm; interface nodes = {len(iface_nodes)}")

    # interface tris: faces of TIM tets whose 3 nodes are all interface nodes
    tri_set = {}
    for e in tim_e:
        n = elems[e]
        for combo in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)):
            f = tuple(n[c] for c in combo)
            if all(x in iface_nodes for x in f):
                key = tuple(sorted(f))
                tri_set[key] = f
    tris = list(tri_set.values())
    print(f"interface tris = {len(tris)}")

    if args.dry_run:
        # verify winding fix and wedge volume sign on a sample
        neg = 0
        for f in tris:
            a, b, c = (nodes[f[0]], nodes[f[1]], nodes[f[2]])
            if tri_normal_z(a, b, c) < 0:
                neg += 1
        print(f"tris needing winding flip for +z normal: {neg}/{len(tris)}")
        lift_nodes = {n for n in alu_nodes
                      if nodes[n][2] >= zp - tol and n not in iface_nodes}
        print(f"lift nodes (block/pole, moved +{thk}) = {len(lift_nodes)}")
        print(f"new interior+copy nodes = {len(iface_nodes) * N}")
        print(f"new C3D6 wedges = {len(tris) * N}")
        return

    # ---- build new geometry ----
    next_nid = max(nodes) + 1
    next_eid = max(elems) + 1

    # ladders: for each interface node, levels[0]=original (TIM, z=zp),
    # levels[1..N-1]=new interior, levels[N]=block copy (z=zp+thk)
    ladder = {}
    new_nodes = []  # (nid, x, y, z)
    for n in iface_nodes:
        x, y, _ = nodes[n]
        lv = [n]
        for j in range(1, N + 1):
            nid = next_nid
            next_nid += 1
            z = zp + thk * (j / N)
            new_nodes.append((nid, x, y, z))
            lv.append(nid)
        ladder[n] = lv  # length N+1

    # lift all other block/pole nodes with z >= zp by +thk
    lift_nodes = {n for n in alu_nodes
                  if nodes[n][2] >= zp - tol and n not in iface_nodes}
    for n in lift_nodes:
        nodes[n][2] += thk

    # rewire aluminium elements: interface node -> its block copy (ladder top)
    for e in alu_e:
        conn = elems[e]
        elems[e] = [ladder[c][N] if c in iface_nodes else c for c in conn]

    # emit wedges
    wedges = []  # (eid, [b1,b2,b3,t1,t2,t3])
    for f in tris:
        a, b, c = f
        if tri_normal_z(nodes[a], nodes[b], nodes[c]) < 0:
            b, c = c, b  # ensure bottom-face normal points +z
        for j in range(N):
            eid = next_eid
            next_eid += 1
            bot = (ladder[a][j], ladder[b][j], ladder[c][j])
            top = (ladder[a][j + 1], ladder[b][j + 1], ladder[c][j + 1])
            wedges.append((eid, list(bot) + list(top)))

    print(f"new nodes = {len(new_nodes)}, new wedges = {len(wedges)}")

    # ---- rewrite deck ----
    lines = d['lines']
    out = []
    i = 0
    L = len(lines)
    node_hdr, node_end = d['node_hdr_idx'], d['node_end_idx']
    elem_hdr, elem_end = d['elem_hdr_idx'], d['elem_end_idx']
    step_idx = d['step_idx']

    def emit_node_block():
        out.append(lines[node_hdr])  # keep original header
        for nid in sorted(nodes):
            x, y, z = nodes[nid]
            out.append(f"{nid}, {x:.6f}, {y:.6f}, {z:.6f}\n")
        for nid, x, y, z in new_nodes:
            out.append(f"{nid}, {x:.6f}, {y:.6f}, {z:.6f}\n")

    def emit_elem_block():
        out.append(lines[elem_hdr])
        for eid in sorted(elems):
            n = elems[eid]
            out.append(f"{eid}, {n[0]}, {n[1]}, {n[2]}, {n[3]}\n")

    def emit_graphite_block():
        out.append("\n***********************************************************\n")
        out.append("** Extruded graphite prism layer (mesh surgery)\n")
        out.append("*ELEMENT, TYPE=C3D6, ELSET=EgraphitePrism\n")
        for eid, n in wedges:
            out.append(f"{eid}, {n[0]}, {n[1]}, {n[2]}, {n[3]}, {n[4]}, {n[5]}\n")
        out.append("*MATERIAL, NAME=graphite_pgs\n")
        out.append("*CONDUCTIVITY, TYPE=ORTHO\n")
        out.append(f"{args.kip:g},{args.kip:g},{args.kz:g}\n")
        out.append("*SOLID SECTION, ELSET=EgraphitePrism, MATERIAL=graphite_pgs\n")

    while i < L:
        if i == node_hdr:
            emit_node_block()
            i = node_end
            continue
        if i == elem_hdr:
            emit_elem_block()
            i = elem_end
            continue
        if i == step_idx:
            emit_graphite_block()
            out.append(lines[i])
            i += 1
            continue
        out.append(lines[i])
        i += 1

    import os
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w') as fh:
        fh.writelines(out)
    print(f"wrote {args.out} ({len(out)} lines)")


if __name__ == '__main__':
    main()
