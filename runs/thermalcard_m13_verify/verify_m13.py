#!/usr/bin/env python3
import csv, math, os, subprocess, sys
from pathlib import Path

CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"
ROOT = Path(__file__).resolve().parent
H = 1200.0
TAMB = 0.0
Q_TOTAL = 300.0
DX = DY = 0.002
XS = [(-0.050 + i*DX) for i in range(51)]
YS = [(-0.050 + j*DY) for j in range(51)]
N = 50
Q_VOL = Q_TOTAL / (40e-3 * 40e-3 * 1.0e-3)

MATS = {
    'pcb': ('EPCB', 'fr4', 0.3),
    'die': ('EDIE', 'silicon', 150.0),
    'graphite': ('EGR', 'graphite', None),
    'heatsink': ('EHS', 'alu', 205.0),
}

def chunks(seq, n=8):
    for i in range(0, len(seq), n):
        yield seq[i:i+n]

def parse_frd(path):
    nodes, elems, temps = {}, {}, {}
    mode = None
    pending = None
    with open(path) as fh:
        for line in fh:
            s = line.rstrip('\n'); st = s.strip()
            if st.startswith('2C'):
                mode = 'nodes'; continue
            if st.startswith('3C'):
                mode = 'elems'; continue
            if st.startswith('-4') and 'NDTEMP' in s:
                mode = 'temp'; continue
            if st.startswith('-4'):
                mode = None; continue
            if st.startswith('-3'):
                mode = None; pending = None; continue
            if st.startswith('-5'):
                continue
            if mode == 'nodes' and st.startswith('-1'):
                nodes[int(s[3:13])] = (float(s[13:25]), float(s[25:37]), float(s[37:49]))
            elif mode == 'elems':
                if st.startswith('-1'):
                    pending = int(s[3:13])
                elif st.startswith('-2') and pending is not None:
                    elems[pending] = tuple(int(x) for x in st.split()[1:])
                    pending = None
            elif mode == 'temp' and st.startswith('-1'):
                temps[int(s[3:13])] = float(s[13:25])
    return nodes, elems, temps

def build_case(tg_mm, top_film_face='F2'):
    tg = tg_mm / 1000.0
    layers = []
    z = 0.0
    # name, z0, z1, footprint halfwidth m, number layers
    specs = [('pcb', 0.0016, 0.050, 2), ('die', 0.0010, 0.020, 2)]
    if tg > 0:
        specs.append(('graphite', tg, 0.040, max(1, round(tg_mm/0.5))))
    specs.append(('heatsink', 0.0030, 0.042, 4))
    zlev = [0.0]
    layer_mats = []
    for name, th, half, nz in specs:
        z0 = zlev[-1]
        for k in range(nz):
            zlev.append(z0 + th*(k+1)/nz)
            layer_mats.append((name, half))
    nz_total = len(layer_mats)
    def nid(i,j,k): return 1 + i + j*(N+1) + k*(N+1)*(N+1)
    used_nodes = set()
    el_lines = []
    mat_ids = {k: [] for k in MATS}
    elem_meta = {}
    eid = 1
    for k, (mat, half) in enumerate(layer_mats):
        for j in range(N):
            cy = (YS[j] + YS[j+1]) / 2.0
            if abs(cy) > half + 1e-12: continue
            for i in range(N):
                cx = (XS[i] + XS[i+1]) / 2.0
                if abs(cx) > half + 1e-12: continue
                conn = (nid(i,j,k), nid(i+1,j,k), nid(i+1,j+1,k), nid(i,j+1,k),
                        nid(i,j,k+1), nid(i+1,j,k+1), nid(i+1,j+1,k+1), nid(i,j+1,k+1))
                used_nodes.update(conn)
                el_lines.append(f"{eid}, " + ", ".join(str(n) for n in conn))
                mat_ids[mat].append(eid)
                elem_meta[eid] = (mat, i, j, k, half)
                eid += 1
    node_lines = []
    for k, z in enumerate(zlev):
        for j, y in enumerate(YS):
            for i, x in enumerate(XS):
                n = nid(i,j,k)
                if n in used_nodes:
                    node_lines.append(f"{n}, {x:.8g}, {y:.8g}, {z:.8g}")
    zmax = zlev[-1]
    film_eids = [e for e,(mat,i,j,k,half) in elem_meta.items() if mat == 'heatsink' and k == nz_total-1]
    film_lines = [f"{e}, {top_film_face}, {TAMB:.8g}, {H:.8g}" for e in film_eids]
    out = []
    out.append(f"** M13 nested-box thermal verification tg={tg_mm:g} mm (SI metres)")
    out.append("*NODE, NSET=Nall")
    out.extend(node_lines)
    out.append("*ELEMENT, TYPE=C3D8, ELSET=Eall")
    out.extend(el_lines)
    for mat in ('pcb','die','graphite','heatsink'):
        ids = mat_ids[mat]
        if ids:
            out.append(f"*ELSET, ELSET={MATS[mat][0]}")
            out.extend(",".join(map(str, c)) for c in chunks(ids, 8))
    out.append("*MATERIAL, NAME=fr4")
    out.append("*CONDUCTIVITY")
    out.append("0.3")
    out.append("*SOLID SECTION, ELSET=EPCB, MATERIAL=fr4")
    out.append("*MATERIAL, NAME=silicon")
    out.append("*CONDUCTIVITY")
    out.append("150")
    out.append("*SOLID SECTION, ELSET=EDIE, MATERIAL=silicon")
    if mat_ids['graphite']:
        out.append("*MATERIAL, NAME=graphite")
        out.append("*CONDUCTIVITY, TYPE=ORTHO")
        out.append("1500,1500,5")
        out.append("*SOLID SECTION, ELSET=EGR, MATERIAL=graphite")
    out.append("*MATERIAL, NAME=alu")
    out.append("*CONDUCTIVITY")
    out.append("205")
    out.append("*SOLID SECTION, ELSET=EHS, MATERIAL=alu")
    out.append("*INITIAL CONDITIONS, TYPE=TEMPERATURE")
    out.append("Nall, 0")
    out.append("*STEP")
    out.append("*HEAT TRANSFER, STEADY STATE")
    out.append("*DFLUX")
    out.append(f"EDIE, BF, {Q_VOL:.12g}")
    out.append("*FILM")
    out.extend(film_lines)
    out.append("*NODE FILE")
    out.append("NT")
    out.append("*END STEP")
    deck = "\n".join(out) + "\n"
    meta = dict(tg_mm=tg_mm, zlev=zlev, zmax=zmax, mat_ids=mat_ids, n_elem=len(elem_meta),
                film_eids=film_eids, elem_meta=elem_meta, nid=nid, face=top_film_face,
                material_counts={m:len(ids) for m,ids in mat_ids.items() if ids})
    return deck, meta

def solve_case(case, tg_mm, face='F2'):
    deck, meta = build_case(tg_mm, face)
    inp = ROOT / f"deck_{case}.inp"
    inp.write_text(deck)
    env = dict(os.environ, OMP_NUM_THREADS='8')
    log_path = ROOT / f"{case}_ccx.log"
    with open(log_path, 'w') as log:
        r = subprocess.run([CCX, case], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
    # ccx expects basename.inp; create matching copy/name if needed
    return r.returncode, meta, inp, log_path

def run_named(case, tg_mm, face='F2'):
    deck, meta = build_case(tg_mm, face)
    (ROOT / f"{case}.inp").write_text(deck)
    # required deliverable name too
    # If case already carries the deck_ prefix, this rewrites the same deliverable path.
    deliverable = ROOT / (f"{case}.inp" if case.startswith('deck_') else f"deck_{case}.inp")
    deliverable.write_text(deck)
    env = dict(os.environ, OMP_NUM_THREADS='8')
    log_path = ROOT / f"{case}_ccx.log"
    with open(log_path, 'w') as log:
        r = subprocess.run([CCX, case], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
    frd = ROOT / f"{case}.frd"
    if r.returncode != 0 or not frd.exists() or frd.stat().st_size == 0:
        msg = log_path.read_text(errors='replace')[:4000]
        raise RuntimeError(f"ccx failed for {case} rc={r.returncode}\n{msg}")
    nodes, elems, temps = parse_frd(frd)
    if not temps:
        raise RuntimeError(f"no temperatures parsed for {case}")
    vals = list(temps.values())
    finite = all(math.isfinite(v) for v in vals)
    Tmax = max(vals); Tmin = min(vals)
    Qout = 0.0
    for e in meta['film_eids']:
        mat,i,j,k,half = meta['elem_meta'][e]
        ns = [meta['nid'](i,j,k+1), meta['nid'](i+1,j,k+1), meta['nid'](i+1,j+1,k+1), meta['nid'](i,j+1,k+1)]
        try:
            tavg = sum(temps[n] for n in ns) / 4.0
        except KeyError as exc:
            raise RuntimeError(f"missing film node temp {exc} for element {e}")
        Qout += H * DX * DY * (tavg - TAMB)
    applied = Q_VOL * (40e-3 * 40e-3 * 1.0e-3)
    imb = 100.0 * (Qout - applied) / applied
    coverage_sum = sum(meta['material_counts'].values())
    sane = finite and (0.0 < Tmax < 1000.0)
    return dict(case=case, t_g_mm=tg_mm, Tmax_K=Tmax, Tmin_K=Tmin, n_elem=meta['n_elem'],
                applied_W=applied, removed_W=Qout, imbalance_pct=imb, finite=finite, sane=sane,
                coverage_sum=coverage_sum, material_counts=meta['material_counts'], face=face,
                frd=str(frd), log=str(log_path), deck=str(ROOT / (f"{case}.inp" if case.startswith('deck_') else f"deck_{case}.inp")))

def main():
    rows = []
    for case, tg in [('deck_tg1', 1.0), ('deck_tg0', 0.0)]:
        res = run_named(case, tg, 'F2')
        rows.append(res)
    with open(ROOT / 'results.csv', 'w', newline='') as f:
        fields = ['case','t_g_mm','Tmax_K','n_elem','applied_W','removed_W']
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k:r[k] for k in fields})
    for r in rows:
        print(f"{r['case']}: tg={r['t_g_mm']}mm Tmax={r['Tmax_K']:.6g}K Tmin={r['Tmin_K']:.6g}K elems={r['n_elem']} face={r['face']}")
        print(f"  applied={r['applied_W']:.9g}W removed={r['removed_W']:.9g}W imbalance={r['imbalance_pct']:.4f}% finite={r['finite']} sane={r['sane']}")
        print(f"  material_counts={r['material_counts']} coverage_sum={r['coverage_sum']}")
    delta = rows[0]['Tmax_K'] - rows[1]['Tmax_K']
    print(f"Delta Tmax tg1-tg0 = {delta:.6g} K")
    bad = [r for r in rows if abs(r['imbalance_pct']) > 5 or not r['sane'] or r['coverage_sum'] != r['n_elem']]
    if bad:
        return 2
    return 0
if __name__ == '__main__':
    sys.exit(main())
