# ThermalSimExpansion11 — Fin-density optimization at 1200 LFM (reversed airflow)

Re-run of the GPU+FPGA vapor-chamber heat-sink fin-density study at **1200 LFM
(6.096 m/s) data-center air**, with the airflow in the **reversed** direction
(-X, GPU upstream / FPGA downstream), compared against the original 400 LFM
(2.032 m/s) baseline.

Sink: 28 mm total (8 mm k=8000 vapor-chamber base + 20 mm, 0.4 mm copper plate
fins), 210 x 115 mm footprint.  Load: 300 W GPU + 50 W FPGA.

## Headline result

| quantity                | 400 LFM        | 1200 LFM        |
|-------------------------|----------------|-----------------|
| optimal fin count       | 58 fins        | **~105 fins**   |
| peak G_eff              | 7.9 W/K        | **23.0 W/K**    |
| min GPU Tj (reversed)   | 86.0 C @ 58    | **59.5 C @ 96** |
| min FPGA Tj (reversed)  | ~73 C          | **~46 C**       |

Tripling the approach velocity keeps the air far from thermal saturation, so
much more fin area stays effective before tip bypass dominates: the Bejan
optimal spacing shifts denser (~U^-1/2), roughly doubling the optimal fin count
(58 -> ~105) and tripling the sink conductance, while dropping the GPU junction
~26 C.  The 1200 LFM Tj curve is broad/flat from ~82-115 fins (59.5-60.1 C).

Caveat: assumes the fan can actually push 1200 LFM through ~1.1 mm channels; the
channel pressure drop rises steeply as fins narrow, so real fan-curve headroom
is the practical limit on going denser.

## Method (all actual solves, no correlations)

1. **CFD (Elmer):** steady laminar Navier-Stokes + heat on a one-fin-pitch
   conjugate unit cell (symmetry planes, 3 mm fin-tip-to-shroud clearance so
   bypass is captured), per pitch -> G_eff, h_top, mdot.
2. **Junction (CalculiX):** full conduction path die -> TIM -> vapor chamber ->
   fin film -> air, per fin count -> GPU/FPGA Tj (uniform-ambient).
3. **Reversed airflow (streamwise preheat):** 1-D mdot*cp air energy balance
   coupled to CalculiX, local film coefficient recovered from the CFD
   conductance via the NTU relation, run in the reversed (-X) direction.

8 pitches solved (2.5 -> 0.9 mm, Nf 46 -> 128), bracketing the peak.

## Layout

```
thermal_runs/fin_density_sweep_1200lfm/
  cfd/p0XX/                     Elmer conjugate-CFD unit-cell runs
  calculix/cx_p0XX/             CalculiX junction-temperature solves
  fin_density_summary.json      aggregated CFD + junction temps (uniform ambient)
  airflow_direction_reversed/
    airflow_direction_reversed_1200lfm.json   reversed-airflow GPU/FPGA Tj
  fin_density_optimization_1200_vs_400_reversed.png   the comparison figure
scripts/
  drive_cfd_1200lfm.py          stage 1: Elmer CFD sweep at 6.096 m/s
  drive_junction_1200lfm.py     stage 2: CalculiX junction temps
  drive_reversed_1200lfm.py     stage 3: reversed-airflow preheat solve
  plot_1200_vs_400_reversed.py  build the 400-vs-1200 comparison figure
```

## Reproduce

```
.venv/bin/python ThermalSimExpansion11/scripts/drive_cfd_1200lfm.py
.venv/bin/python ThermalSimExpansion11/scripts/drive_junction_1200lfm.py
.venv/bin/python ThermalSimExpansion11/scripts/drive_reversed_1200lfm.py
.venv/bin/python ThermalSimExpansion11/scripts/plot_1200_vs_400_reversed.py
```

The drivers reuse the shared solver library in the repo `scripts/` directory
(`fin_density_sweep.py`, `fin_density_finish.py`, `airflow_direction_preheat.py`)
and compare against the 400 LFM baseline under
`ThermalSimExpansion9/thermal_runs/vc_1000fpm/`.
