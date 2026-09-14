"""Build the 3 convection sweep PNGs + linearity check + sweep table.

Reads each sweep frd for both cases, extracts the heatsink-top / PCB-bottom /
junction(max die) temperatures, verifies linearity T(Q) ~= 25degC + (Q/300)*(T(300)-25degC)
in Kelvin, and writes:
  runs/conv_heatsink_top_vs_Q.png
  runs/conv_PCBbottom_vs_Q.png
  runs/conv_junction_vs_Q.png
"""
from __future__ import annotations
import sys, json
from pathlib import Path
sys.path.insert(0, 'scripts'); sys.path.insert(0, 'src')
from conv_analysis import parse_inp, derive_probes, junction_node
from thermal_sim.results import parse_frd_temperatures

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

TAMB_K = 298.15
QS = [275, 300, 325, 350, 375]
CASES = {
    'filler': Path('runs/gpu_pcb_heatsink_filler_conv'),
    'graphite': Path('runs/gpu_pcb_heatsink_graphite_conv'),
}

# derive probes: filler sets xy, graphite reuses it
meshF = parse_inp(CASES['filler'] / 'case' / 'thermal.inp')
probesF = derive_probes(meshF)
xy = probesF['target_xy']
meshG = parse_inp(CASES['graphite'] / 'case' / 'thermal.inp')
probesG = derive_probes(meshG, xy_override=xy)
MESH = {'filler': meshF, 'graphite': meshG}
PROBES = {'filler': probesF, 'graphite': probesG}

data = {}  # data[case][metric] = {Q: T_K}
for case, root in CASES.items():
    mesh = MESH[case]
    hn = PROBES[case]['heatsink_top']['node']
    pn = PROBES[case]['pcb_bottom']['node']
    d = {'heatsink_top': {}, 'pcb_bottom': {}, 'junction': {}}
    for q in QS:
        frd = root / 'sweep' / f'Q{q}' / 'thermal.frd'
        T = parse_frd_temperatures(frd)
        d['heatsink_top'][q] = T[hn]
        d['pcb_bottom'][q] = T[pn]
        _, jt = junction_node(mesh, T)
        d['junction'][q] = jt
    data[case] = d

# linearity check
lin = {}
for case in CASES:
    lin[case] = {}
    for metric in ('heatsink_top', 'pcb_bottom', 'junction'):
        t300 = data[case][metric][300]
        maxdev = 0.0
        for q in QS:
            pred = TAMB_K + (q / 300.0) * (t300 - TAMB_K)
            dev = abs(data[case][metric][q] - pred)
            maxdev = max(maxdev, dev)
        lin[case][metric] = maxdev

STYLE = {'filler': dict(color='tab:red', marker='o'),
         'graphite': dict(color='tab:blue', marker='s')}
LABEL = {'filler': 'filler (no graphite)', 'graphite': 'graphite (1.5 mm PGS)'}


def make_plot(metric, title, fname):
    fig, ax = plt.subplots(figsize=(7, 5))
    for case in CASES:
        ys = [data[case][metric][q] for q in QS]
        ax.plot(QS, ys, label=LABEL[case], **STYLE[case])
        t300 = data[case][metric][300]
        ax.annotate(f'{t300:.4f} K\n({t300 - 273.15:.4f} °C)',
                    xy=(300, t300), xytext=(6, 8), textcoords='offset points',
                    fontsize=8, color=STYLE[case]['color'])
        ax.scatter([300], [t300], s=80, facecolors='none',
                   edgecolors=STYLE[case]['color'], zorder=5)
    ax.axvline(300, color='gray', ls=':', lw=0.8)
    ax.set_xlabel('Total die power Q (W)')
    ax.set_ylabel('Temperature (K)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    out = Path('runs') / fname
    fig.savefig(out, dpi=140)
    plt.close(fig)
    print('wrote', out)


make_plot('heatsink_top', 'Top-of-heatsink probe temperature vs die power (convection only)',
          'conv_heatsink_top_vs_Q.png')
make_plot('pcb_bottom', 'PCB-bottom probe temperature vs die power (convection only)',
          'conv_PCBbottom_vs_Q.png')
make_plot('junction', 'Hottest die (junction) temperature vs die power (convection only)',
          'conv_junction_vs_Q.png')

# combined
fig, axs = plt.subplots(1, 3, figsize=(16, 5))
for ax, metric, ttl in zip(axs, ('heatsink_top', 'pcb_bottom', 'junction'),
                           ('Heatsink-top', 'PCB-bottom', 'Junction (max die)')):
    for case in CASES:
        ys = [data[case][metric][q] for q in QS]
        ax.plot(QS, ys, label=LABEL[case], **STYLE[case])
    ax.axvline(300, color='gray', ls=':', lw=0.8)
    ax.set_xlabel('Q (W)'); ax.set_ylabel('T (K)'); ax.set_title(ttl)
    ax.grid(True, alpha=0.3); ax.legend()
fig.suptitle('MI350 convection-only sweep: filler vs 1.5 mm graphite')
fig.tight_layout()
fig.savefig('runs/conv_combined_vs_Q.png', dpi=140)
plt.close(fig)
print('wrote runs/conv_combined_vs_Q.png')

summary = {'QS': QS, 'data': data, 'linearity_maxdev_K': lin,
           'probes': {'filler': {k: PROBES['filler'][k] for k in ('heatsink_top', 'pcb_bottom')},
                      'graphite': {k: PROBES['graphite'][k] for k in ('heatsink_top', 'pcb_bottom')},
                      'target_xy': xy}}
Path('runs/conv_sweep_summary.json').write_text(json.dumps(summary, indent=2))
print(json.dumps({'linearity_maxdev_K': lin, 'data': data}, indent=2))
