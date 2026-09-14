# ThermalSimulation

## Installation

The orchestration environment (the ordinary PyCharm virtualenv, **not** FreeCAD's
interpreter) uses pinned dependencies:

```bash
python -m pip install -r requirements-dev.txt   # runtime pins + pytest
python -m pip install -e .                       # editable install of thermal_sim
```

FreeCAD is installed separately and is **not** pip-installable. The Gmsh and
CalculiX (`ccx`) executables bundled inside FreeCAD are discovered automatically
at run time; run the environment probe below to see the resolved paths.

## Environment probe

Run the environment probe first. It does not install or modify anything; it writes a JSON report under `runs/diagnostics/`.

### From the system terminal

From the project root:

```bash
./.venv/bin/python scripts/check_environment.py
```

### From PyCharm

Create a Run Configuration that points to `scripts/check_environment.py`, sets the working directory to the project root, and uses the project venv interpreter.

The script prints the report path when it finishes.

## Two-block benchmark workflow

The benchmark is an aluminum heat block (40×40×10 mm, 10 W) centered on an
aluminum baseplate (80×80×5 mm) with its bottom held at 25 °C and a 0.2 K/W
thermal-contact resistance at the interface. All generated files land under
`runs/benchmark_two_block/` — never in the source tree.

Two interpreters are involved:

* **FreeCAD's bundled Python** (via `FreeCADCmd`) builds the geometry. It cannot
  import the project's `pydantic`/`pint`, so paths are passed through environment
  variables.
* **The project venv** (`.venv/bin/python`, has `gmsh`, `meshio`, `matplotlib`,
  …) runs meshing, deck writing, solving, results parsing, validation, and the
  convergence study. `ccx` is discovered automatically from the FreeCAD bundle.

Run the stages in order from the project root (system terminal or a PyCharm
run configuration using the venv interpreter):

```bash
# 1. Geometry (FreeCAD interpreter) -> STEP + geometry_manifest.json
THERMAL_SIM_CONFIG=configs/benchmark_two_block.yaml \
THERMAL_SIM_OUTPUT_DIR=runs/benchmark_two_block/geometry \
/Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd scripts/run_freecad_preprocessor.py

# 2. Mesh (venv) -> coarse/medium/fine .msh + manifests
./.venv/bin/python scripts/run_mesh.py \
    --config configs/benchmark_two_block.yaml \
    --geometry-dir runs/benchmark_two_block/geometry \
    --output-dir runs/benchmark_two_block/mesh

# 3. Single case (venv): deck -> solve -> results -> validation
./.venv/bin/python scripts/run_case.py \
    --config configs/benchmark_two_block.yaml \
    --geometry-dir runs/benchmark_two_block/geometry \
    --mesh runs/benchmark_two_block/mesh/mesh_medium.msh \
    --output-dir runs/benchmark_two_block/case_medium \
    --jobname thermal_medium

# 4. Mesh-convergence study (venv): solves coarse/medium/fine and checks convergence
./.venv/bin/python scripts/convergence_study.py \
    --config configs/benchmark_two_block.yaml \
    --geometry-dir runs/benchmark_two_block/geometry \
    --mesh-dir runs/benchmark_two_block/mesh \
    --output-dir runs/benchmark_two_block/convergence
```

`run_case.py` writes `<jobname>_case_report.json` with the writer audit, solver
report, extracted results, and every validation check. It exits non-zero if any
physics check fails. It also writes `<jobname>_run_manifest.json` — a
run-provenance record capturing the raw + SI-resolved inputs, SHA-256 hashes of
every input/output artifact, detected tool versions (FreeCAD/Gmsh/CalculiX), and
the region → CalculiX set mapping. The convergence study additionally writes
`convergence_report.json` and `mesh_convergence_max_temp.png`.

Individual stages are also available: `scripts/write_calculix.py` (deck only) and
`scripts/run_solver.py` (solve an existing deck).

### Power sweep (hotspot ΔT vs component power)

`scripts/power_sweep.py` sweeps the heat-block power and plots the hotspot
temperature rise above the 25 °C thermal ground against power. The mesh is
power-independent, so it reuses one mesh and only rescales the volumetric load
per point:

```bash
./.venv/bin/python scripts/power_sweep.py \
    --config configs/benchmark_two_block.yaml \
    --geometry-dir runs/benchmark_two_block/geometry \
    --mesh runs/benchmark_two_block/mesh/mesh_medium.msh \
    --output-dir runs/benchmark_two_block/power_sweep \
    --powers 2 4 6 8 10 12 15 20
```

It writes `power_sweep.json`, `power_sweep.csv`, and
`power_sweep_delta_t.png`. Steady conduction is linear, so both the hotspot rise
and the interface jump are straight lines through the origin: the benchmark fits
`0.2288 K/W` (hotspot) with the interface contributing exactly `Q·R = 0.2 K/W`.
At the 10 W design point the hotspot sits ≈ 2.29 K above ground and the contact
interface accounts for ≈ 2.00 K of that.

### Analytical quantities from CAD

Every quantity the benchmark requires to be *calculated from the actual CAD
geometry* — solid volume, contact area, volumetric heat generation, interface
conductance, expected contact temperature jump, and the simple analytical
conduction resistance `R = L/(k·A)` — is computed by `src/thermal_sim/analytical.py`
and embedded in each `<jobname>_case_report.json` under `analytical`. It can also
be reported on its own, without meshing or solving:

```bash
./.venv/bin/python scripts/analytical_summary.py \
    --config configs/benchmark_two_block.yaml \
    --geometry-dir runs/benchmark_two_block/geometry
```

For the benchmark this yields `q''' = 6.25e5 W/m³`, `h_c = 3125 W/(m²·K)`,
expected interface jump `Q·R = 2 K`, block/plate conduction resistances
`0.0305 / 0.0152 K/W`, all derived from the FreeCAD-measured volumes and contact
area.

### Boundary-condition variants

Beyond the base benchmark (volumetric generation + prescribed cold plate), two
variant configs exercise the other heat paths and are verified against analytical
values:

* `configs/benchmark_two_block_flux.yaml` — drives the block by a **surface heat
  flux** (`6250 W/m²` on `heat_block_top`, `*DFLUX` face load) instead of
  volumetric generation. Re-mesh required (tags `heat_block_top`).
* `configs/benchmark_two_block_convection.yaml` — rejects heat by **convection**
  (`h = 500 W/(m²·K)`, 25 °C ambient on `baseplate_bottom`, `*FILM`) instead of a
  fixed temperature. Reuses the base benchmark mesh. Mean bottom temperature
  matches the analytical `T = T_amb + Q/(h·A) = 28.125 °C`.

### Viewing and running the model inside FreeCAD

The deck-based workflow above writes materials and boundary conditions straight
into the CalculiX `.inp` file, so the geometry `.FCStd` contains only shapes —
opening it in FreeCAD shows no materials or loads. To get a model you can
inspect and run inside FreeCAD's **FEM workbench**, generate a FEM-annotated
document:

```bash
THERMAL_SIM_CONFIG=configs/benchmark_two_block.yaml \
    THERMAL_SIM_OUTPUT_DIR=runs/benchmark_two_block/fem \
    /Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd \
    scripts/run_freecad_fem_model.py
```

This writes `runs/benchmark_two_block/fem/benchmark_two_block_fem.FCStd` with a
full `Analysis` container: a Gmsh mesh object, one aluminum material per solid
(`Material_Baseplate_Aluminum`, `Material_HeatBlock_Aluminum`, k = 205 W/(m·K)),
the 10 W body heat source, the 25 °C prescribed cold plate, an initial
temperature, a thermal **contact constraint** for the interface resistance, and
a CalculiX solver. By default the script also meshes and solves the model
headlessly and **embeds the temperature results** (`CCX_Results`,
`Pipeline_CCX_Results`) into the document, so you can just open it and toggle
`Pipeline_CCX_Results` visible to see the field — no meshing or solving clicks
required. Pass `--no-solve` to build the model only.

Key modelling choices (all FreeCAD APIs verified against the installed build
first; solid/face references resolved with geometric selectors, never `FaceN`
indices):

* The solver runs `AnalysisType = thermomech`, `ThermoMechType = pure heat
  transfer`, which emits a CalculiX `*HEAT TRANSFER, STEADY STATE` step — a
  temperature-only solve needing just conductivity, with no mechanical
  singularity. This matches the guide's "select pure thermal where available".
* When the config specifies a finite interface resistance (the default for the
  benchmark), the geometry keeps the two solids **independent** (a plain
  compound, not a boolean fuse) so the coincident interface faces stay distinct.
  Gmsh then meshes each solid with its own interface nodes (a non-conformal
  mesh), and a CalculiX **contact pair with a finite `*GAP CONDUCTANCE`** is the
  only thermal path across the interface. FreeCAD 1.1's `ConstraintContact`
  exposes this via `EnableThermalContact` + `ThermalContactConductance`, exactly
  as the guide's §11 describes. The conductance is derived from the actual CAD
  contact area — `h_c = 1/(R·A) = 1/(0.2 × 1.6e-3) = 3125 W/(m²·K)` — and
  converted to FreeCAD's mm/mW units (`3.125 mW/(mm²·K)`). The solved model
  reproduces the ≈ 2 K interface jump (block ≈ 2.4 K above the cold plate),
  matching the deck-based workflow.
* Pass `--ideal-contact` to instead fuse the solids into shared (conformal)
  topology, giving a zero-resistance interface (block ≈ 0.29 K above the cold
  plate) for comparison. Nominal aluminum density/specific-heat/mechanical
  properties are written purely to satisfy FreeCAD's deck writer; none affect the
  steady temperature.



A run is only considered valid when all checks pass: applied power equals the
requested 10 W, the steady-state energy balance closes (heat out = −heat in;
convective films are integrated from the solved field), every meshed region has a
material, every boundary/interface was applied, all temperatures are finite and
≥ the coldest sink, the interface jump matches the analytical `ΔT = Q·R = 2.0 K`,
the convective surface temperature matches `T_amb + Q/(h·A)`, the temperature span
lies inside an analytical conduction bracket, and the peak temperature is
mesh-converged.

### Elmer SIF writer (experimental, unverified)

`src/thermal_sim/elmer_writer.py` emits a steady-state Heat Equation SIF for
Elmer. **Elmer is not installed in this environment**, so the writer is checked
only for deterministic, structurally-correct output — never a successful solve.
CalculiX remains the default, verified solver. Before trusting a generated SIF,
work through `elmer_writer.VERIFICATION_NOTES` (body/boundary numbering from
`ElmerGrid`, `Heat Source` unit convention, contact-resistance representation).

### Tests

```bash
./.venv/bin/python -m pytest            # unit tests
./.venv/bin/python -m pytest -m integration   # includes real mesh/solve runs
```


---

# GPU + FPGA Vapor-Chamber Heatsink Studies

Beyond the two-block benchmark framework above, this repository contains the
production **heatsink optimization studies** for a data-center accelerator card:
a GPU (300 W) + FPGA (50 W) + transceiver cage (80 W) on a shared PCB, cooled by
a **vapor-chamber heatsink** in forced air (reversed data-center airflow, up to
1200 LFM / 6.096 m/s, 45 °C inlet). Unlike the CalculiX-only benchmark, these
studies add an **Elmer air-side CFD** stage and couple the two solvers.

## Two-scale decoupled coupling (Elmer air + CalculiX solid)

The air and the solid are solved **separately** and linked by a **single scalar**
— the convective film coefficient `h_top` — rather than by a monolithic
conjugate-heat-transfer (CHT) solve.

```
  FreeCAD (.FCStd)  ── measured ONCE, up front (die centres, PCB bbox, BGA,
   author + measure     stiffener ring) → baked into Python constants
        │
        ▼   shared parameter set (geometry + materials + BCs + powers)
        ├───────────────────────────────┬───────────────────────────────┐
        ▼                                                                ▼
   AIR side (Elmer)                                          SOLID side (CalculiX)
   gmsh unit-cell of ONE fin channel                structured C3D8 hex grid
   Navier–Stokes + heat, isothermal wall            die → TIM → vapor-chamber → fins
        │  Python enthalpy balance:                                      ▲
        │  G_eff = N·ṁ·cp·ΔT_bulk / ΔT_wall                              │
        └──────────  h_top = G_eff / A  ─────────────►  *FILM  ──────────┘
                                    │
                                    ▼   junction temperatures T_j → verify → PASS/ITERATE
```

- **Elmer** solves the airflow, treating the fin surface as a fixed-temperature
  (95 °C) wall, and yields the air-side conductance `G_eff` (W/K) and film
  coefficient `h_top` (W/m²K) via an enthalpy balance across the inlet/outlet
  planes (computed in Python, not read from the solver).
- **CalculiX** solves the solid stack with `h_top` applied as a `*FILM` boundary
  condition and returns the junction temperatures `T_j`.

**Simplified, not conjugate:** the isothermal-wall assumption keeps each solve
small and fast (air unit-cell ~50k cells) but makes the cooling estimate slightly
optimistic (a few %) and misses spanwise wall-temperature feedback. This is
acceptable here because the copper / vapor-chamber sink is nearly isothermal
(base-top spread ~1–3 K).

## Key scripts

```
scripts/fin_density_sweep.py           THE shared Elmer CFD engine
                                        (air params, SIF builder, gmsh mesh, G_eff post)
scripts/solve_vaporchamber_1000fpm.py  CalculiX vapor-chamber driver (*FILM top, k_eff base)
scripts/base_thickness_sweep.py        original base/fin-height split optimization
ThermalSimExpansion11/scripts/
  drive_cfd_1200lfm.py                 fin-density sweep driver (defines the PITCHES list)
  base_thickness_sweep_1200lfm.py      vapor-chamber re-optimization at the 1200 LFM op point
  sweep_fin_density_highfill.py        high-fill-factor extension of the density sweep
  plot_*.py                            figure generation
```

Every fin-density study routes through `scripts/fin_density_sweep.py`; the driver
scripts just `import` it, override a parameter or two (velocity, output path, fin
thickness), and call its `sweep()` / `run_one()`.

## Parameter set

Everything downstream is generated from Python constants of two kinds:

- **Measured from FreeCAD (fixed — real hardware):** GPU die centre
  (111.727, 26.731 mm), FPGA centre (36.727, 26.731 mm), PCB bbox + 1.5 mm
  thickness, stiffener ring (outer half 34.625 mm, window half 28.625 mm), BGA
  arrays (GPU 5925 × 0.45 mm, FPGA 1760 × 0.60 mm), powers (GPU 300 W, FPGA 50 W,
  cage 80 W). Reference model: `GPU_PCB_Heatsink.FCStd`.
- **Design variables (swept):** fin pitch/count, fin thickness `FIN_T`, fin
  height `FIN_H`, vapor-chamber base thickness `BASE_H`, inlet velocity `U_INLET`.

Air / physics (`scripts/fin_density_sweep.py`, ~lines 50–76): `RHO=1.164`,
`CP=1007`, `K_AIR=0.0265`, `MU=1.9e-5`, `K_FIN=390` (Cu), vapor-chamber
`k_eff=8000`. Operating point: `U_INLET=6.096` m/s (1200 LFM), 45 °C inlet
(`_AMB_K=318.15`), fixed 95 °C wetted wall (`ΔT_wall = 50 K`).

## Running the heatsink studies

Requires the venv (`gmsh`, `meshio`, `numpy`, `matplotlib`) **and** `ElmerSolver`
/ `ElmerGrid` (this project: `/opt/local/bin`) in addition to `ccx`.

```bash
# Fin-density CFD sweep at 1200 LFM (each pitch = one full Elmer solve → G_eff, h_top)
./.venv/bin/python ThermalSimExpansion11/scripts/drive_cfd_1200lfm.py

# Ad-hoc single point / arbitrary pitches (mm) through the shared engine
./.venv/bin/python scripts/fin_density_sweep.py one 1.1
./.venv/bin/python scripts/fin_density_sweep.py sweep 2.0 1.4 1.0 0.8

# Vapor-chamber base-thickness re-optimization (Elmer h_top → CalculiX T_j)
./.venv/bin/python ThermalSimExpansion11/scripts/base_thickness_sweep_1200lfm.py run
./.venv/bin/python ThermalSimExpansion11/scripts/base_thickness_sweep_1200lfm.py plot
```

Each sweep point runs the whole pipeline from scratch: `build_mesh(pitch)` (gmsh)
→ `run_elmer()` → `post()` (enthalpy balance → `G_eff`, `h_top`) → JSON. Only the
swept variable changes between points.

## Verification (coupled pipeline)

Checks are computed and reported at both ends of the handoff. They are
**reported/recorded, not auto-enforced** — a failing check is written to JSON and
printed; a human reads it and decides whether to re-parametrize and re-run.

- **Air side (before handoff):** mass conservation `mass_err_pct` (< ~8 %),
  physical heat ceiling `ceiling_frac` (< 1), finite fields, cross-sweep
  monotonicity of `G_eff`.
- **Solid side (after handoff):** energy balance `|Q_out − Q_in|/Q_in`
  (~1e-8), applied heat = 350 W, material coverage (every element has a
  material), finite temperatures, correct heat-removal path.
- **Cross-pipeline:** `R_film = 1/G_eff`; the base-top rise CalculiX solves
  (`q_top · R_film`) must match the analytical prediction (`rel_err < 5 %`) — the
  direct Elmer-vs-CalculiX reconciliation.

## Caveats

- **Simplified, not conjugate** heat transfer (isothermal-wall CFD → slightly
  optimistic conductance).
- The vapor chamber is an effective-`k` (8000 W/m·K) slab — no wick / capillary
  limit / dry-out physics.
- Very tight channels (gap < ~0.1 mm) under-resolve on the continuum mesh; those
  points are treated as unreliable and handled with a separate solid-block limit
  case rather than trusted directly.
