# Graphite-spreader thickness optimization study

> ⚠️ **Scope note.** This study uses a **deliberately simplified, standalone
> geometry** (a small aluminium plate with a chip-sized flux patch), *not* the
> project's GPU board. It answers "under what conditions can an optimal graphite
> thickness exist?" in the abstract. For the **actual GPU model** (same GPU +
> 28 mm aluminium block used all session) the answer is different — there is **no
> optimum, best thickness = 0** — see `../graphite_gpu_thickness_sweep/`.

**Question.** Is there an *optimal graphite thickness* — thin enough that in-plane
spreading dominates, thick enough that through-plane resistance has not yet taken
over — and what power / heatsink-area / heatsink-thickness makes graphite stop
being useful?

**Answer.** Yes, an optimum exists, but only inside a specific regime: a
**concentrated heat source feeding a poorly-spreading (thin) heatsink on a
small plate.** Outside that regime the graphite is either always-helpful
(monotonic) or always-harmful. The optimum thickness is **power-independent**;
what moves or kills it is heatsink thickness, plate area, and k_z.

## Model

Parametric structured C3D8 hex FE (`scripts/spreader_opt.py`), pure SI-metre
units, solved with CalculiX 2.23. Ambient = 0, so nodal T = temperature **rise**.

| Quantity | Baseline value |
|---|---|
| Plate (heatsink footprint) | 20 × 20 mm |
| Chip / heat source patch | 4 × 4 mm, centered (25× area concentration) |
| Heatsink | aluminium, k = 205 W/m·K, thickness 0.5 mm |
| Graphite (PGS) | k_xy = 1500, k_z = 5 W/m·K (orthotropic) |
| Back-face convection | h = 2000 W/m²·K to ambient 0 °C |
| Power | 30 W (surface flux on the chip patch) |

Stack (bottom → top): convection film → aluminium heatsink → graphite → chip
flux. Graphite spreads laterally (k_xy) then dumps down through k_z into the
sink, which rejects to air by convection.

**Validation gate (all 130 runs):** applied heat = requested, energy balance
|Qin − Qout|/Q = 0 to machine precision, no NaN/Inf, mesh-converged (below).

## Result 1 — the optimum  (`optimum_thickness.png`)

| t_g (mm) | 0 (bare) | 0.05 | 0.10 | 0.15 | **0.20** | 0.30 | 0.50 | 1.0 |
|---|---|---|---|---|---|---|---|---|
| Tmax (°C) | 89.33 | 82.69 | 80.41 | 79.53 | **79.34** | 79.76 | 81.07 | 83.50 |

**Optimal thickness t\* ≈ 0.20 mm**, Tmax 79.34 °C vs 89.33 °C bare → **−10.0 °C
(11.2 %)**. Below t\*, heat has not spread laterally (spreading-limited); above
t\*, k_z adds vertical resistance faster than extra spreading helps
(through-plane-limited). Fine sweep pins the flat minimum to 0.18–0.22 mm.

**Physics.** In-plane sheet conductance grows as k_xy·t_g (helps), while
through-plane resistance grows as t_g/(k_z·A_chip) (hurts). The optimum is where
d(Tmax)/d(t_g) = 0 — the lateral spreading length λ ≈ √(k_xy·t_g·R″_sink) has
just reached the plate half-width, so further thickness only adds k_z drop.

**Mesh convergence** (N = 40/60/80 in-plane, extra through-thickness layers):
optimum stays at 0.20 mm; benefit 10.00 → 9.86 → 9.80 °C. Converged.

## Result 2 — power sweep: optimum is POWER-INDEPENDENT  (`power_independence.png`)

The model is linear (Fourier conduction + linear convection, constant
properties) ⇒ Tmax_rise = Q · R(geometry, materials). R is independent of Q.

| Q (W) | bare (°C) | opt t\* | Tmax at t\* | benefit |
|---|---|---|---|---|
| 10 | 29.78 | 0.20 mm | 26.45 | 3.33 °C (11.2 %) |
| 30 | 89.33 | 0.20 mm | 79.34 | 9.99 °C (11.2 %) |
| 100 | 297.76 | 0.20 mm | 264.47 | 33.29 °C (11.2 %) |

Normalized T_rise/Q curves collapse onto one line. **There is no power at which
graphite "stops being useful"** — power scales the absolute °C saving but never
moves the optimum or the useful/harmful boundary. Power would only matter with
nonlinearity (temperature-dependent k, radiation ∝ T⁴, or natural convection
h ∝ ΔT^0.25); those are not in this constant-property model.

## Result 3 — heatsink thickness: what KILLS the optimum  (`heatsink_thickness.png`)

Best-case graphite benefit (bare Tmax − min over t_g) vs aluminium heatsink
thickness:

| t_hs (mm) | 0.5 | 0.6 | 0.7 | 1.0 | 2.0 | 4.0 | 8.0 |
|---|---|---|---|---|---|---|---|
| benefit (°C) | **+10.0** | **+2.8** | −2.1 | −7.1 | −12.0 | −13.3 | −13.5 |
| verdict | useful (U-curve) | useful | harmful | harmful | harmful | harmful | harmful |

**Break-even heatsink thickness ≈ 0.65 mm.** A ≥ ~0.7 mm aluminium plate already
out-spreads the graphite (Al sheet conductance k·t ≫ graphite k_xy·t_g), so the
graphite only adds through-plane resistance — pure penalty, no optimum, bare is
best. Graphite as a spreader is worthwhile **only on a thin, spreading-starved
sink.**

## Result 4 — plate area: the optimum shifts  (`area.png`)

| Plate L (mm) | 15 | 20 | 30 | 50 |
|---|---|---|---|---|
| bare Tmax (°C) | 109.6 | 89.3 | 79.0 | 76.6 |
| optimal t\* | 0.10 mm | 0.20 mm | > 1.5 mm | > 1.5 mm |
| best benefit (°C) | 3.9 | 10.0 | 22.6 (rising) | 34.5 (rising) |

Small plate → spreading saturates at a small half-width → thin optimum, modest
benefit. Larger plate → more area to fill → optimum moves thicker and the
benefit keeps growing (graphite stays helpful out to > 1.5 mm; no interior
optimum within the practical range). Chip/heatsink area concentration is the
lever that sets where t\* lands.

## Bottom line

- **Optimal graphite thickness exists** ≈ 0.20 mm for the baseline (20 mm plate,
  4 mm chip, 0.5 mm sink, k_z = 5, h = 2000): −10 °C / −11 %.
- It sits between a **spreading-limited** (too thin) and a **through-plane-limited**
  (too thick) regime — exactly the trade-off asked for.
- **Power does not change it** (linear model). The optimum and the
  useful/harmful boundary are set by geometry + conductivities, not by Q.
- Graphite **stops being useful** when the heatsink is thick enough to
  out-spread it (break-even ≈ 0.65 mm Al here) — that, not power, is the real
  "graphite no longer helps" boundary. Low k_z and a small/concentrated
  footprint sharpen the optimum; a large plate pushes it thicker.

## Reproduce

```bash
# single point
python3 scripts/spreader_opt.py --L 0.020 --Ls 0.004 --t_hs 0.0005 --nz_hs 3 \
    --t_g 0.0002 --N 40 --kxy 1500 --kz 5 --h 2000 --Q 30 \
    --tag opt --csv /tmp/out.csv
# regenerate all figures from the packaged CSVs
.venv/bin/python scripts/plot_spreader_study.py
```

Data: `data/sweep_*.csv` (thickness-fine, power, heatsink, break-even, area,
mesh-convergence) and consolidated `data/master_sweeps.csv`.

## The continuous "back-away" (answer to: where does graphite stop helping?)

Method: start in the regime where graphite clearly helps (thin heatsink, a real
optimal thickness exists), then thicken the heatsink continuously and watch the
best-case benefit fall through zero into harmful. Idealized deck: L=20 mm plate,
4 mm source, K_xy=1500 / K_z=5, h=2000, Q=30 W. Data: `data/backaway_heatsink.csv`,
figure: `backaway_regime.png`.

| t_hs (mm) | optimal t_g (mm) | best-case benefit (°C) | verdict |
|-----------|------------------|------------------------|---------|
| 0.25 | 0.30 | +51.29 | USEFUL |
| 0.35 | 0.20 | +28.23 | USEFUL |
| 0.45 | 0.20 | +14.80 | USEFUL |
| 0.50 | 0.20 |  +9.99 | USEFUL |
| 0.60 | 0.15 |  +2.75 | USEFUL |
| **0.65** | ~0.10 | **≈0** | **BREAK-EVEN** |
| 0.70 | — | −2.10 | useless |
| 1.00 | — | −7.09 | useless |
| 2.00 | — | −12.04 | useless |
| 8.00 | — | −13.52 | useless |

Key reading of the crossover:
- **Heatsink thickness is the dominant knob.** Below ~0.65 mm the graphite is the
  better spreader and a genuine optimal graphite thickness exists (spreading vs
  K_z penalty). Above it the sink out-spreads the graphite and any graphite only
  adds K_z resistance → best thickness is zero.
- The optimal graphite thickness **shrinks** as the sink thickens (0.30 → 0.15 mm)
  and degenerates to 0 at break-even — the two competing effects meet.
- **Power is neutral** in this linear model: T_rise = Q·R(geometry), so the optimum
  and the %-benefit are power-independent (verified Q=10/30/100 W). There is no
  power at which graphite "turns off"; only nonlinearity (radiation, natural
  convection, T-dependent k) could give power a role.
- **Area** (with a thin sink) makes graphite help *more*, not less — it does not
  independently create a useless boundary.
- The **real GPU board** has a 28 mm aluminium block ≈ 43× past the 0.65 mm
  break-even → deep in the harmful region, matching the measured +3.95 °C penalty
  at 100 µm. "Graphite never helps here" is now believable because we traced the
  continuous path from where it *does* help and backed away.
