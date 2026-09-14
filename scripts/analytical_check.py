import sys, json
from pathlib import Path
sys.path.insert(0, 'scripts'); sys.path.insert(0, 'src')
from conv_analysis import parse_inp, C3D4_FACE
from thermal_sim.results import parse_frd_temperatures

H = 50.0; TAMB = 298.15

def tri_area(p0,p1,p2):
    import math
    ax,ay,az=p1[0]-p0[0],p1[1]-p0[1],p1[2]-p0[2]
    bx,by,bz=p2[0]-p0[0],p2[1]-p0[1],p2[2]-p0[2]
    cx=ay*bz-az*by; cy=az*bx-ax*bz; cz=ax*by-ay*bx
    return 0.5*math.sqrt(cx*cx+cy*cy+cz*cz)

for name,cdir in [('filler','runs/gpu_pcb_heatsink_filler_conv/case'),
                  ('graphite','runs/gpu_pcb_heatsink_graphite_conv/case')]:
    mesh=parse_inp(Path(cdir)/'thermal.inp')
    nodes=mesh['nodes']; en=mesh['elem_nodes']
    T=parse_frd_temperatures(Path(cdir)/'thermal.frd')
    # area-weighted mean wetted-surface T
    Asum=0.0; ATsum=0.0
    for grp,facets in mesh['films'].items():
        for eid,fn in facets:
            nn=en[eid]; i0,i1,i2=C3D4_FACE[fn]
            a,b,c=nn[i0],nn[i1],nn[i2]
            A=tri_area(nodes[a],nodes[b],nodes[c])*1e-6
            Tm=(T[a]+T[b]+T[c])/3.0
            Asum+=A; ATsum+=A*Tm
    mean_surf=ATsum/Asum
    # simple node-mean solid T
    mean_node=sum(T.values())/len(T)
    Rconv=1.0/(H*Asum)
    print(f'== {name} ==')
    print(f'  A_wetted_m2 = {Asum!r}')
    print(f'  R_conv_K_per_W = {Rconv!r}')
    print(f'  dT_bulk_300W_K = {300.0*Rconv!r}  -> mean surf T = {TAMB+300.0*Rconv!r} K')
    print(f'  area-weighted mean wetted-surface T = {mean_surf!r} K  (rise {mean_surf-TAMB!r} K)')
    print(f'  node-mean solid T = {mean_node!r} K  (rise {mean_node-TAMB!r} K)')
