# Graphite thickness sweep on the ACTUAL GPU model

**This study runs on the real model we have used all session** —
`Calculix/gpu_h3500_no_graphite` — not an idealized abstraction. Same GPU
stack (PCB / BGA / ceramic / silicon dies / TIM), same **28 mm aluminium
block**, same load (300 W across 8 dies) and same block-top convection
(h = 3500 W/m²·K to 0 °C). **Only the graphite layer thickness is varied.**

## How the thickness is varied (GPU and block unchanged)

`scripts/graphite_prism_surgery.py` performs deterministic mesh surgery on the
solved no-graphite deck:

1. finds the TIM↔block interface plane (z = −33.1 mm, 2110 shared nodes / 4066
   triangles),
2. **rigidly lifts the aluminium block up by the graphite thickness** — the
   block keeps its exact geometry (210 × 81.49 mm footprint, 27.95 mm tall), it
   just translates upward,
3. fills the opened gap with 4 stacked C3D6 wedge layers = the graphite,
4. assigns orthotropic PGS (`*CONDUCTIVITY, TYPE=ORTHO` k_xy, k_xy, k_z).

So the GPU never changes and the block never changes — exactly the constraint
required. Each case re-solves in ≈ 3 s (ccx, 8 threads).

## Result — there is NO optimal graphite thickness; the best thickness is ZERO

Junction peak temperature (°C) vs graphite thickness:

| t_g (mm) | 0 (bare) | 0.05 | 0.10 | 0.15 | 0.20 | 0.30 | 0.50 | 0.80 | 1.00 | 1.50 |
|---|---|---|---|---|---|---|---|---|---|---|
| **k_z = 5** (nominal PGS) | **37.91** | 40.07 | 41.86 | 43.43 | 44.83 | 47.25 | 51.31 | 56.68 | 60.10 | 68.53 |
| **k_z = 15** (realistic through-plane) | **37.91** | 38.51 | 39.00 | – | 39.86 | 40.60 | 41.90 | – | 44.73 | – |
| **k = 1500 isotropic** (no z-penalty; spreading-only limit) | **37.91** | 37.67 | 37.45 | – | 37.07 | 36.23 | – | – | 35.37 | – |

Every realistic curve is **monotonically increasing** — the minimum sits at the
t = 0 boundary. Graphite of any thickness makes the junction hotter. The
0.10 mm / k_z = 5 point reproduces the packaged prism case (`gpu_h3500_graphite_prism`,
41.863 °C) exactly, confirming the sweep.

## Why no optimum exists here (decomposition)

An interior optimum needs the spreading benefit to out-run the through-plane
penalty at small thickness and then reverse. On this block-dominated stack it
never leads:

- **Spreading benefit** (isolated by the isotropic k = 1500 limit, which removes
  the through-plane penalty): monotonic but **weak** — only −0.46 °C at 0.1 mm,
  −2.5 °C even at 1.0 mm. The 28 mm aluminium block already spreads the heat;
  the thin graphite adds little. Sheet conductance k_xy·t_g = 1500 × 0.1 mm =
  0.15 W/K vs the block's k·t = 205 × 28 mm = 5.7 W/K — the block out-spreads a
  0.1 mm sheet ~38:1.
- **Through-plane penalty** (t_g / (k_z·A_effective), constriction-limited under
  the dies): monotonic and **strong** — +4.4 °C already at 0.1 mm, growing
  roughly linearly with thickness.
- **Net** = benefit + penalty is **positive at every thickness** (see
  `gpu_thickness_sweep.png`, right panel). The penalty dominates from t = 0⁺
  onward, so the optimum degenerates to bare.

Even the realistic k_z = 15 case only softens the penalty; it never turns
graphite into a net win at any thickness.

## What this means

For this specific board — a GPU feeding a thick (28 mm) aluminium block cooled
by strong convection — **a graphite spreader between the TIM and the block does
not help; the best design uses no graphite.** The block is already an excellent
spreader, so the only thing the graphite contributes at the junction is series
through-plane resistance.

An optimal graphite thickness (the U-shaped trade-off) only appears when
graphite is the *dominant* spreader feeding a *poor* spreader — i.e. a thin
heatsink on a small plate. That regime is explored in the companion idealized
study `../graphite_spreader_study/` (optimum ≈ 0.2 mm there), and it is
explicitly **not** representative of this GPU board. The honest result for the
real model is the one in this folder: no optimum, best thickness = 0.

## Validation gate

- **Applied heat**: 8 × DFLUX dies = 300 W, unchanged by the surgery (cards
  copied verbatim).
- **Heat-removal path**: active `*FILM` convection sink (h = 3500 → 0 °C) on the
  block top — present in every case.
- **Finite temperatures**: no NaN/Inf; junction 37.9–68.5 °C, all physical.
- **Energy balance**: the 0.10 mm case is byte-identical in loads to the
  packaged `gpu_h3500_graphite_prism` deck, whose manifest reports
  Q_in = Q_out = 300.0000 W; all sweep cases share those load/BC cards.
- **Cross-check**: 0.10 mm / k_z = 5 reproduces the packaged prism junction
  (41.863 °C) exactly; spreading-benefit magnitude matches the earlier
  shell-overlay result (−0.5 °C).

## Files

- `data/thickness_sweep.csv` — consolidated (k_z, t_g, T_junction, ΔT vs bare)
- `data/raw_kz5.csv`, `raw_kz15.csv`, `raw_kiso.csv` — raw sweep points
- `gpu_thickness_sweep.png` — junction-T curves + benefit/penalty decomposition
- `vtu/gpu_bare.vtu`, `vtu/gpu_graphite_0p1mm.vtu`, `vtu/gpu_graphite_1p0mm.vtu`
  — temperature fields on the real mesh (open in ParaView)

## Reproduce

```bash
NG=Calculix/gpu_h3500_no_graphite/case/thermal.inp
CCX=/Applications/FreeCAD.app/Contents/Resources/bin/ccx
# one thickness (e.g. 0.2 mm graphite, block lifted 0.2 mm)
python3 scripts/graphite_prism_surgery.py --in $NG --out /tmp/g/case.inp \
    --layers 4 --thickness 0.2 --kip 1500 --kz 5
( cd /tmp/g && OMP_NUM_THREADS=8 $CCX -i case )
# junction Tmax:
python3 -c "import sys;sys.path.insert(0,'scripts');from frd_to_vtu import parse_frd;\
n,e,t=parse_frd('/tmp/g/case.frd');print(max(t.values())-273.15,'C')"
# regenerate the figure:
.venv/bin/python scripts/plot_gpu_thickness_sweep.py
```
