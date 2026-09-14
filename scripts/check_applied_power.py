import sys, json
from pathlib import Path
sys.path.insert(0, 'scripts'); sys.path.insert(0, 'src')
from conv_analysis import parse_inp

QVOL = 441.1764705882  # mW/mm^3 at 300 W (same both cases)
H = 50.0
TAMB = 298.15

def tet_vol(nodes, nn):
    p = [nodes[i] for i in nn]
    ax,ay,az = p[1][0]-p[0][0], p[1][1]-p[0][1], p[1][2]-p[0][2]
    bx,by,bz = p[2][0]-p[0][0], p[2][1]-p[0][1], p[2][2]-p[0][2]
    cx,cy,cz = p[3][0]-p[0][0], p[3][1]-p[0][1], p[3][2]-p[0][2]
    det = ax*(by*cz-bz*cy) - ay*(bx*cz-bz*cx) + az*(bx*cy-by*cx)
    return abs(det)/6.0

for name, cdir in [('filler','runs/gpu_pcb_heatsink_filler_conv/case'),
                   ('graphite','runs/gpu_pcb_heatsink_graphite_conv/case')]:
    mesh = parse_inp(Path(cdir)/'thermal.inp')
    nodes = mesh['nodes']; en = mesh['elem_nodes']
    total_die_vol = 0.0
    per = {}
    for i in range(8):
        v = sum(tet_vol(nodes, en[e]) for e in mesh['elsets'][f'E_die_{i}'])
        per[i] = v
        total_die_vol += v
    # applied power (W) = qvol[mW/mm3] * vol[mm3] / 1000
    applied_W = QVOL * total_die_vol / 1000.0
    print(f'== {name} ==')
    print(f'  meshed total die volume mm3 = {total_die_vol!r}')
    print(f'  per-die mm3 = {[round(per[i],6) for i in range(8)]}')
    print(f'  APPLIED POWER W = {applied_W!r}')
