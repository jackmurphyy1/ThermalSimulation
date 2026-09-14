# CalculiX Thermal Simulation Results

Solved with CalculiX (`ccx`) via the FreeCAD/Gmsh pipeline. Steady-state, pure
heat transfer.

## GPU stack (300 W, block-top convection h = 3500 W/(m²·K) to 0 °C)

| Case | Folder | Junction Tmax | Tmin | Energy balance |
|------|--------|---------------|------|----------------|
| GPU + PCB + Al block, **100 µm graphite** (meshed volume, kz=5) | `gpu_h3500_graphite_100um/` | **41.15 °C** (field max 41.28) | 2.38 °C | 300 W in = 300 W out ✓ |
| GPU + PCB + Al block, **no graphite**     | `gpu_h3500_no_graphite/`    | **37.91 °C** | 2.34 °C | 300 W in = 300 W out ✓ |
| GPU + PCB + Al block, **graphite as orthotropic shell** (kx=ky=1500, kz=10) | `gpu_h3500_graphite_shell/` | **37.33 °C** | 2.35 °C | 300 W in = 300 W out ✓ |
| GPU + PCB + Al block, **graphite as extruded prism** (4× C3D6 layers, kx=ky=1500, kz=5) | `gpu_h3500_graphite_prism/` | **41.86 °C** | 2.35 °C | 300.0000 W in = 300.0000 W out ✓ |

The 100 µm graphite **meshed as a volume** raises the junction ~3.4 °C here: with a
single element through its 0.1 mm thickness its very low through-plane conductivity
(kz = 5 W/(m·K)) adds series resistance that outweighs the in-plane spreading for this
single-block-sink geometry.

### Graphite as an orthotropic 2D shell (no meshed volume)

Meshing a 0.1 mm sheet inside a ~1.5 mm mesh gives one layer of high-aspect-ratio
sliver tets (2nd-order tets on them fail with a *non-positive Jacobian*). The
alternative is to represent the sheet as a **CalculiX shell** on the shared block/TIM
interface instead of a solid:

1. Build the **no-graphite** geometry (aluminium block meets the TIM at z = −33.1 mm).
2. On the 4066 conformal interface triangles (area 3396 mm², the pole footprint
   excluded exactly as the real sheet is bored around it), emit `*ELEMENT, TYPE=S3`
   shell elements **reusing the existing solid node IDs** → node-continuous with the
   surrounding tets.
3. Give them an orthotropic card and a thickness:
   ```
   *MATERIAL, NAME=GraphitePGS
   *CONDUCTIVITY, TYPE=ORTHO
   1500, 1500, 10          ← kx, ky (in-plane), kz (through-plane)  [W/m·K]
   *SHELL SECTION, ELSET=GraphiteShell, MATERIAL=GraphitePGS
   0.1                     ← thickness in mm
   ```
CalculiX expands each S3 into a 0.1 mm-thick prism (local 1,2 = in-plane, 3 =
through-thickness), so the shell conducts laterally at kx=ky=1500 and adds the sheet's
mass without the sliver mesh. Result: **37.33 °C** — *below* the bare 37.91 °C because
the graphite now **spreads heat in-plane** over the block base.

**Physics of this model (validated by parameter sweeps):**

| Variant | Junction Tmax | What it shows |
|---------|---------------|---------------|
| kx=ky=1500, kz=10 (nominal) | 37.33 °C | graphite spreads heat in-plane |
| kx=ky=1500, kz=**1000** (×100) | 37.36 °C | through-plane kz is **bypassed** (+0.03 °C only) |
| kx=ky=**1**, kz=10 (spreading off) | 37.79 °C | removing in-plane k returns it toward bare 37.91 °C |

Because the shell shares the interface nodes with **both** solids, the aluminium and
TIM are in near-ideal contact there, so the through-plane resistance (kz) is essentially
short-circuited — the shell acts as a pure in-plane spreader. This is the **opposite**
idealisation to the Elmer virtual-shell / Heat-Gap model (`../Elmer/gpu_h3500_graphite_virtualshell/`,
42.81 °C), which captures through-plane resistance **only** (no spreading). The
fully-meshed volume (41.28 °C) is the one model that carries both effects at once.
The four treatments therefore bracket the true behaviour:

```
shell spreader 37.33  <  bare 37.91  <  meshed volume 41.28  <  extruded prism 41.86  <  Elmer gap resistance 42.81
```

### Graphite as an extruded prism layer (4 through-thickness C3D6 wedges)

The meshed-volume model resolves the 0.1 mm sheet with only **one** sliver element
through its thickness. To resolve the through-plane gradient properly without
re-meshing the whole assembly, the conformal no-graphite mesh is edited directly
(`scripts/graphite_prism_surgery.py`) to insert a **structured prism stack**:

1. Start from `gpu_h3500_no_graphite` where the block seats on the TIM at z = −33.1 mm
   (2110 shared nodes, 4066 shared triangles).
2. **Split** those interface nodes: the TIM keeps the originals; the block gets copies
   lifted to z = −33.0 mm. Every other block/pole node with z ≥ −33.1 is rigidly lifted
   +0.1 mm (the pole stretches 0.1 mm, the block translates up).
3. **Fill** the 0.1 mm gap over the 4066 block↔TIM triangles with **4 stacked C3D6
   wedge layers** that share interior nodes (node "ladders"), giving continuous,
   node-conformal prisms — the pole footprint is bored, exactly as the real sheet.
4. Assign the orthotropic card (in GLOBAL axes: in-plane = x,y; through-plane = z):
   ```
   *ELEMENT, TYPE=C3D6, ELSET=EgraphitePrism   ← 16 264 wedges (4066 × 4 layers)
   *MATERIAL, NAME=graphite_pgs
   *CONDUCTIVITY, TYPE=ORTHO
   1500, 1500, 5           ← kx, ky (in-plane), kz (through-plane)  [W/m·K]
   *SOLID SECTION, ELSET=EgraphitePrism, MATERIAL=graphite_pgs
   ```

Unlike the shell, the prism layers put **separate node sets** on either face of the
sheet, so heat is forced *through* the graphite thickness — the through-plane kz = 5 is
**not** short-circuited. Result: **41.86 °C**, just above the single-element volume model
(41.28 °C) because the 4-layer stack resolves slightly more of the through-plane
constriction, and below the Elmer gap (42.81 °C) because the in-plane kx=ky=1500 still
spreads heat laterally. The through-thickness temperature drop under the hottest die is
≈6.6 °C across the 0.1 mm layer (monotonic across the 4 levels), confirming the gradient
is resolved. Energy balance closes to **300.0000 W** (3748 convective block-top facets).

Reproduce (pure-Python surgery + direct `ccx`, ~3 s solve):
```bash
python3 scripts/graphite_prism_surgery.py \
  --in  Calculix/gpu_h3500_no_graphite/case/thermal.inp \
  --out Calculix/gpu_h3500_graphite_prism/case/thermal.inp \
  --layers 4 --thickness 0.1 --kip 1500 --kz 5
cd Calculix/gpu_h3500_graphite_prism/case && ccx -i thermal
```

Reproduce the shell case:
```bash
THERMAL_SIM_CONFIG=configs/h3500_no_graphite.yaml \
THERMAL_SIM_OUTPUT_DIR=runs/h3500_graphite_shell \
THERMAL_SIM_CASE_NAME=h3500_graphite_shell THERMAL_SIM_GPU_W=300 \
THERMAL_SIM_PREPARE_ONLY=0 THERMAL_SIM_GRAPHITE_SHELL=0.1 \
THERMAL_SIM_SHELL_KIP=1500 THERMAL_SIM_SHELL_KZ=10 \
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd scripts/build_gpu_to_block.py
```

Key files per case:
- `case/thermal.frd` — temperature field (ParaView/FreeCAD)
- `case/thermal.inp` — CalculiX deck
- `post/*_temperature.vtu` — temperature field (ParaView)
- `fem/*_manifest.json` — solved manifest: junction, per-interface hotspots, energy-balance gate
- `*.FCStd` — inspectable model with hotspot probe markers

## Graphite thickness sweep on the REAL GPU model — no optimum (best = 0 mm)

`../runs/graphite_gpu_thickness_sweep/` sweeps the graphite layer thickness on
the **actual** `gpu_h3500_no_graphite` model — same GPU, same 28 mm aluminium
block, same 300 W / h = 3500 load — varying only the graphite thickness via mesh
surgery (`../scripts/graphite_prism_surgery.py`, which rigidly lifts the block by
t_g so the GPU and block geometry are unchanged). Each case re-solves in ≈ 3 s.

| t_g (mm) | 0 (bare) | 0.1 | 0.2 | 0.5 | 1.0 | 1.5 |
|---|---|---|---|---|---|---|
| junction Tmax, k_z = 5 | **37.91** | 41.86 | 44.83 | 51.31 | 60.10 | 68.53 |
| junction Tmax, k_z = 15 | **37.91** | 39.00 | 39.86 | 41.90 | 44.73 | — |

**The curve is monotonic — there is no optimal thickness; the best design uses no
graphite.** The 28 mm aluminium block already out-spreads a 0.1 mm graphite sheet
~38:1, so the graphite's weak in-plane benefit (isolated isotropic limit: only
−0.5 °C at 0.1 mm, −2.5 °C at 1 mm) is always beaten by its through-plane penalty
(+4.4 °C at 0.1 mm). Net effect is positive at every thickness. Figure +
decomposition: `gpu_thickness_sweep.png`; VTUs: `vtu/gpu_bare|graphite_0p1mm|graphite_1p0mm.vtu`.
Full write-up: `../runs/graphite_gpu_thickness_sweep/summary.md`.

## Graphite-spreader thickness optimization (idealized abstraction — NOT this board)

> ⚠️ This study uses a **separate simplified geometry**, not the GPU model above.
> It exists to demonstrate *where* an optimal graphite thickness can exist; it is
> **not** representative of the real GPU board (see the real-model result above,
> which has no optimum).

A parametric FE study (`../runs/graphite_spreader_study/`,
`../scripts/spreader_opt.py`) asks whether an *optimal* graphite thickness
exists — thin enough for in-plane spreading to help, thick enough that
through-plane k_z has not yet taken over — and what makes graphite stop being
useful. Model: structured C3D8 hex, SI-metre units, chip flux → orthotropic
graphite → aluminium heatsink → back-face convection. All 130 runs pass the
energy-balance gate (|Qin − Qout|/Q = 0), mesh-converged (N = 40/60/80).

Baseline: 20×20 mm plate, 4×4 mm chip, 0.5 mm Al sink, k_xy=1500/k_z=5, h=2000, 30 W.

| Finding | Result |
|---------|--------|
| **Optimal thickness** | t\* ≈ **0.20 mm** → Tmax 79.3 °C vs 89.3 °C bare (**−10 °C / −11 %**); U-curve between spreading- and through-plane-limited regimes |
| **Power sweep** | optimum and %-benefit are **power-independent** (linear model: T_rise/Q collapses); Q = 10/30/100 W all optimum at 0.20 mm |
| **Heatsink thickness** | optimum only exists for a **thin** sink; break-even ≈ **0.65 mm** Al — thicker sinks out-spread graphite (pure penalty) |
| **Plate area** | optimum shifts thicker with size: L = 15 mm → 0.10 mm, 20 mm → 0.20 mm, ≥30 mm → beyond 1.5 mm |

Figures: `optimum_thickness.png`, `power_independence.png`,
`heatsink_thickness.png`, `area.png`. Full write-up: `../runs/graphite_spreader_study/summary.md`.

## Two-block benchmarks (verification)

| Case | Folder | Notes |
|------|--------|-------|
| Convection benchmark | `benchmark_two_block_convection/` | 10 W, 15,588-node mesh, all checks pass |
| Refined interface     | `benchmark_two_block_refined/`     | 49,072-node mesh, 0.1 mm interface refinement; interface ΔT error 0.011% |

## View results

```bash
open -a ParaView Calculix/gpu_h3500_graphite_100um/post/h3500_graphite_100um_temperature.vtu
open -a ParaView Calculix/gpu_h3500_graphite_prism/post/h3500_graphite_prism_temperature.vtu
```

## Cross-check

The GPU cases were independently re-solved with Elmer v9.0 (see `../Elmer/`) on
the same mesh and inputs; junction temperatures agree to ≤0.01 °C.
