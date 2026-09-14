import sys, json
from pathlib import Path
sys.path.insert(0, 'scripts'); sys.path.insert(0, 'src')
from conv_analysis import parse_inp, derive_probes, junction_node, energy_balance
from thermal_sim.results import parse_frd_temperatures

fill_dir = Path('runs/gpu_pcb_heatsink_filler_conv/case')
grap_dir = Path('runs/gpu_pcb_heatsink_graphite_conv/case')

meshF = parse_inp(fill_dir / 'thermal.inp')
probesF = derive_probes(meshF)
xy = probesF['target_xy']
meshG = parse_inp(grap_dir / 'thermal.inp')
probesG = derive_probes(meshG, xy_override=xy)

out = {'filler': {'probes': probesF}, 'graphite': {'probes': probesG}, 'target_xy': xy}
for name, mesh, probes, cdir in [('filler', meshF, probesF, fill_dir),
                                 ('graphite', meshG, probesG, grap_dir)]:
    T = parse_frd_temperatures(cdir / 'thermal.frd')
    hn = probes['heatsink_top']['node']; pn = probes['pcb_bottom']['node']
    jn, jt = junction_node(mesh, T)
    eb = energy_balance(mesh, T)
    nan = [n for n, v in T.items() if v != v or abs(v) == float('inf')]
    rec = {
        'heatsink_top': {'node': hn, 'xyz': probes['heatsink_top']['xyz'], 'T_K': T[hn]},
        'pcb_bottom': {'node': pn, 'xyz': probes['pcb_bottom']['xyz'], 'T_K': T[pn]},
        'junction': {'node': jn, 'T_K': jt},
        'energy_balance': eb,
        'Tmin_K': min(T.values()), 'Tmax_K': max(T.values()),
        'n_nonfinite': len(nan),
        'elset_counts': {k: len(v) for k, v in mesh['elsets'].items()},
        'n_elements': len(mesh['elem_nodes']),
    }
    out[name].update(rec)
Path('runs/conv_report_300W.json').write_text(json.dumps(out, indent=2))
print(json.dumps(out, indent=2))
