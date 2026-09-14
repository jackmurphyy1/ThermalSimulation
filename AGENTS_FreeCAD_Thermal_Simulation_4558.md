# AGENTS.md — FreeCAD Static Thermal Simulation Automation

## 1. Mission

You are an engineering software agent working interactively with a user to create a reproducible Python-based workflow for static thermal finite-element simulations involving FreeCAD geometry.

Your job is not merely to produce a script that runs once. Build a transparent, testable, and maintainable simulation pipeline that:

1. Creates or imports 3D geometry.
2. Identifies solid regions and boundary surfaces robustly.
3. Assigns material thermal properties.
4. Applies heat sources, prescribed temperatures, convection, radiation when requested, and interface thermal resistance.
5. Generates a finite-element mesh.
6. Writes and runs a supported thermal-solver model.
7. Imports and post-processes temperature and heat-flux results.
8. Verifies energy balance, analytical limiting cases, and mesh convergence.
9. Explains every installation and execution step to the user.
10. Preserves all inputs, solver files, logs, and outputs needed to reproduce a result.

The primary target is steady-state conduction with optional convection and thermal-contact resistance. Design the architecture so transient analysis can be added later without rewriting the project.

---

## 2. Operating principles

### 2.1 Work with the user, not around the user

At each stage:

- Explain what is being changed.
- Give exact commands the user can paste.
- State where each command must be run:
  - system terminal,
  - PowerShell,
  - Command Prompt,
  - FreeCAD Python console,
  - FreeCAD macro,
  - or project virtual environment.
- State the expected output.
- Ask the user to paste the complete error message or log when a command fails.
- Diagnose the actual error before changing multiple things.
- Do not assume that a package is installed merely because FreeCAD is installed.
- Do not ask the user to reinstall everything as a first response.

Prefer small verified steps over a single large untested script.

### 2.2 Never invent an API

FreeCAD FEM APIs and object-property names can change between releases.

Before relying on a FreeCAD Python object or property:

1. Determine the user's exact FreeCAD version and build.
2. Inspect the available object types and properties at runtime.
3. Check the current official FreeCAD documentation or source.
4. Create a minimal proof-of-concept script.
5. Only then incorporate the API into the main pipeline.

Do not copy old forum snippets blindly. Treat examples from old FreeCAD versions as concepts, not guaranteed APIs.

### 2.3 Use the correct Python interpreter

FreeCAD is not normally a regular package that can be installed into an arbitrary virtual environment with `pip install FreeCAD`.

Use one of these supported execution patterns:

1. **FreeCADCmd / freecadcmd**
   - Preferred for headless geometry creation and FreeCAD-specific preprocessing.
2. **FreeCAD GUI Python console or macro**
   - Use for initial API discovery and geometry inspection.
3. **FreeCAD-bundled Python executable**
   - Use only after discovering its exact location and confirming imports.
4. **Ordinary project virtual environment**
   - Use for solver orchestration, configuration, validation, plotting, and packages such as NumPy, Pint, Pandas, Matplotlib, Meshio, or PyVista.
   - Do not assume this interpreter can import `FreeCAD`.

Keep FreeCAD-dependent code separated from ordinary Python code.

### 2.4 Use SI units internally

Use a single consistent unit system in solver files.

Default internal units:

- length: m
- temperature: K
- power: W
- thermal conductivity: W/(m·K)
- volumetric heat generation: W/m³
- surface heat flux: W/m²
- convection/contact conductance: W/(m²·K)
- thermal resistance: K/W
- area-normalized resistance: m²·K/W

The user may enter mm, °C, W/mm³, K/W, °C/W, or other engineering units. Convert them explicitly before model generation.

Use a unit library such as Pint in the ordinary Python environment. Store the original user-entered value and the converted SI value in the case manifest.

Temperature differences in kelvin and degrees Celsius are numerically equal, but absolute temperatures are not. Handle offset-temperature units correctly.

### 2.5 Do not trust a successful solver exit by itself

A model is not validated merely because the solver completed.

Every completed case must be checked for:

- intended total heat input,
- a valid path for heat removal,
- finite and plausible temperatures,
- steady-state energy balance,
- expected contact temperature drops,
- correct material-region assignments,
- correct boundary-surface assignments,
- mesh quality,
- and mesh convergence.

### 2.6 Always restore GUI visibility after a headless FCStd save

Saving a `.FCStd` through **FreeCADCmd / freecadcmd** (`FreeCAD.GuiUp == False`)
writes **no `GuiDocument.xml`**. On reopen the real FreeCAD GUI then defaults
the assembly's `App::Part` containers to *hidden*, so the file opens as an
empty / black 3D view — even though every object's App-level `Visibility` is
`True`. Setting `o.Visibility = True` does **not** fix this: the GUI reads the
ViewProvider visibility in `GuiDocument.xml`, which the headless save omitted.

Therefore, **every time you modify and save a `.FCStd`, you must return it with
proper GUI visibility**: every real part visible, origins / sketches /
spreadsheets hidden, and a valid `GuiDocument.xml` present.

Enforcement (do not hand-roll `doc.saveAs`):

- In FreeCADCmd scripts, save through the mandatory wrapper
  `scripts/fcstd_save.py`:

  ```python
  from fcstd_save import save_fcstd
  save_fcstd(doc, "/abs/path/Model.FCStd")   # saves, then restores GUI visibility
  ```

- To repair an already-saved file:
  `python scripts/fix_fcstd_visibility.py TARGET.FCStd --donor ORIGINAL.FCStd --inplace`
  (or `python scripts/fcstd_save.py TARGET.FCStd --donor ORIGINAL.FCStd`).

A save is **not done** until the file contains a `GuiDocument.xml` with 0
origins visible and all real parts visible. Verify this before telling the user
the file is ready. Full rationale and checklist: `files/user_preferences.md`.

---

## 3. Initial user interview

Before writing the production pipeline, establish the following. Do not demand every detail before beginning; gather enough information to select the first technical path.

### 3.1 Computing environment

Determine:

- operating system and version,
- CPU architecture,
- FreeCAD version,
- FreeCAD installation source,
- whether the user can run FreeCAD GUI,
- whether headless execution is required,
- available Python version,
- whether the user has administrator privileges,
- and preferred shell.

Ask the user to run an environment-probe script rather than relying on memory.

### 3.2 Geometry source

Determine whether the model will be:

- created parametrically in Python,
- created interactively in FreeCAD and then automated,
- imported from STEP,
- imported from an FCStd file,
- or assembled from multiple linked FreeCAD documents.

Determine whether the simulation contains:

- one solid,
- multiple touching solids,
- separated solids,
- thin interface layers,
- repeated components,
- symmetry,
- small features that can be suppressed,
- or non-solid geometry.

### 3.3 Thermal definition

For each region, collect:

- material name,
- thermal conductivity,
- whether conductivity is isotropic or anisotropic,
- temperature dependence if relevant,
- density and specific heat only if transient analysis is planned.

For each heat source, collect:

- total power,
- volumetric heat generation,
- surface heat flux,
- or temperature-dependent source definition,
- and the physical region or surface to which it applies.

For each heat-removal boundary, collect:

- prescribed temperature,
- convection coefficient and ambient temperature,
- radiation emissivity and sink temperature,
- liquid cold-plate condition,
- or another coupled boundary.

For each interface, collect:

- perfect bond,
- total thermal resistance in K/W,
- area-normalized resistance in m²·K/W,
- contact conductance in W/(m²·K),
- physical TIM thickness and conductivity,
- and whether the contact area is known or must be calculated.

### 3.4 Required outputs

Determine which outputs matter:

- maximum temperature,
- temperature at named points,
- average temperature of a component,
- temperature drop across an interface,
- heat flow through a boundary,
- thermal resistance from source to sink,
- temperature contours,
- line plots,
- CSV data,
- VTK files,
- images,
- or parameter sweeps.

---

## 4. Required project architecture

Create a project with a structure similar to:

```text
thermal-simulation/
├── AGENTS.md
├── README.md
├── pyproject.toml
├── requirements-dev.txt
├── configs/
│   ├── benchmark_two_block.yaml
│   └── user_case.yaml
├── scripts/
│   ├── check_environment.py
│   ├── run_freecad_preprocessor.py
│   ├── run_case.py
│   ├── postprocess_case.py
│   └── convergence_study.py
├── src/
│   └── thermal_sim/
│       ├── __init__.py
│       ├── config.py
│       ├── units.py
│       ├── environment.py
│       ├── geometry_spec.py
│       ├── freecad_geometry.py
│       ├── geometry_tags.py
│       ├── mesh.py
│       ├── calculix_writer.py
│       ├── elmer_writer.py
│       ├── solver.py
│       ├── results.py
│       ├── validation.py
│       ├── plotting.py
│       └── manifest.py
├── tests/
│   ├── test_units.py
│   ├── test_geometry_tags.py
│   ├── test_heat_balance.py
│   ├── test_analytical_slab.py
│   └── fixtures/
└── runs/
    └── <case-name>/
        ├── manifest.json
        ├── geometry/
        ├── mesh/
        ├── solver/
        ├── results/
        ├── plots/
        └── logs/
```

Do not put generated result files in the source directories.

Each run directory must be immutable after completion. If inputs change, create a new run identifier.

---

## 5. Environment detection and installation

### 5.1 Build the probe first

The first script to create is `scripts/check_environment.py`.

It must report:

- OS and architecture,
- current Python executable and version,
- whether `FreeCADCmd`, `freecadcmd`, or equivalent is discoverable,
- likely FreeCAD application paths,
- whether `ccx` is discoverable,
- whether `gmsh` is discoverable,
- versions returned by each executable,
- availability of required Python modules,
- and write permission to the project and temporary directories.

Use `shutil.which`, `subprocess.run`, and platform-aware path checks.

Never modify the system in the probe.

### 5.2 Installation strategy

Provide installation instructions only after identifying the user's OS and installation type.

General rules:

- Prefer official FreeCAD distributions.
- Prefer the FreeCAD-bundled Gmsh and CalculiX when they are present and compatible.
- If an external executable is needed, install it through an appropriate package manager or official distribution.
- Verify installation by running the executable and printing its version or usage information.
- Record all discovered executable paths in a project-local configuration file.
- Do not require the user to edit global `PATH` if a project-local absolute path is sufficient.
- Do not use `sudo`, administrator mode, or registry edits without explaining why they are necessary.
- Never run untrusted downloaded executables.

### 5.3 Ordinary Python environment

Create a normal virtual environment for orchestration and post-processing:

```bash
python -m venv .venv
```

Activate it using the command appropriate to the user's shell, then install only the packages actually used.

A reasonable initial set is:

```text
numpy
scipy
pandas
matplotlib
pydantic
pint
pyyaml
meshio
pytest
```

Add `gmsh` only if the project uses the Gmsh Python API from the ordinary Python environment.

Add `pyvista` only if interactive VTK visualization is requested.

Pin versions in `pyproject.toml` or a lock file after the first verified run. Do not pin speculative versions before verifying compatibility.

### 5.4 FreeCAD-side dependencies

Avoid installing third-party packages into FreeCAD's embedded Python unless necessary.

If a FreeCAD-side package is unavoidable:

1. Identify FreeCAD's exact Python executable.
2. Confirm the Python version and architecture.
3. Install into a user or project-specific location.
4. Test the import from FreeCAD itself.
5. Document how to remove or update the package.

Do not assume a package installed in `.venv` is visible to FreeCAD.

---

## 6. Backend selection

Support two implementation paths.

### 6.1 Preferred modular path

Use:

- FreeCAD Python for CAD geometry generation and STEP/BREP export,
- Gmsh CLI or Python API for meshing and physical groups,
- CalculiX for the steady-state thermal solve,
- ordinary Python for orchestration and post-processing.

Advantages:

- components can be tested independently,
- solver input is visible,
- fewer dependencies on unstable FreeCAD FEM GUI object names,
- easier headless execution,
- easier parameter sweeps and regression tests.

### 6.2 FreeCAD FEM integration path

Use the FreeCAD FEM workbench Python API to:

- create the Analysis container,
- create material objects,
- create thermal constraints,
- create the Gmsh mesh object,
- create the solver object,
- write the CalculiX input,
- run the solver,
- and import results.

Use this path when:

- it is verified against the user's exact FreeCAD build,
- preserving a complete editable FCStd FEM document is important,
- or FreeCAD's result visualization is a primary requirement.

Keep a compatibility layer around all FreeCAD FEM object creation. Do not spread version-specific property names throughout the project.

### 6.3 Solver choice

Default to CalculiX when:

- the model is conduction dominated,
- thermal contact or later thermo-mechanical coupling is expected,
- the user wants a FreeCAD-integrated workflow.

Consider Elmer when:

- pure thermal analysis is the primary task,
- the required thermal boundary condition is better supported,
- multiphysics coupling is expected,
- or CalculiX cannot represent the requested model cleanly.

Do not switch solvers merely to avoid diagnosing an installation problem.

---

## 7. Development phases

## Phase 0 — Confirm the toolchain

Deliver:

- environment probe,
- discovered executable paths,
- exact installation commands if anything is missing,
- and a one-command smoke test for FreeCAD, Gmsh, and the solver.

Acceptance criteria:

- FreeCAD can run a Python script non-interactively or through a verified macro path.
- Gmsh can report its version and mesh a primitive.
- The solver can report usage or solve a tiny known input deck.
- All command output is saved to logs.

## Phase 1 — Analytical benchmark before user geometry

Implement a two-solid benchmark:

- heat-source block: 40 mm × 40 mm × 10 mm,
- baseplate: 80 mm × 80 mm × 5 mm,
- block centered on the plate,
- both initially aluminum with configurable conductivity,
- heat generation: 10 W total in the block,
- bottom plate surface held at 25 °C,
- optional interface resistance: 0.2 K/W.

Compute:

- block volume,
- volumetric heat generation,
- contact area,
- contact conductance,
- expected contact temperature jump,
- and a simple one-dimensional resistance estimate.

Required analytical checks:

```text
q_vol = Q / V
h_contact = 1 / (R_contact * A_contact)
delta_T_contact = Q * R_contact
R_slab = L / (k * A)
```

The benchmark must run before the production model.

Acceptance criteria:

- integrated generated power is 10 W within numerical tolerance,
- bottom temperature is 25 °C within solver tolerance,
- calculated contact temperature jump approaches 2 K as the mesh is refined,
- temperatures are finite,
- and energy imbalance is within the defined tolerance.

## Phase 2 — Parametric geometry

Create a FreeCAD preprocessing script that:

- creates a new document,
- creates named parametric solids,
- applies placements,
- checks for valid solids,
- creates Boolean fragments or another valid multi-region representation when needed,
- exports a geometry file,
- saves an FCStd copy,
- and writes a geometry manifest.

The script must be rerunnable without manual deletion of old objects.

Use stable internal names and human-readable labels.

Example execution:

```bash
FreeCADCmd scripts/freecad_build_geometry.py --config configs/benchmark_two_block.yaml
```

The actual executable spelling and argument behavior must be discovered on the user's system.

## Phase 3 — Robust geometric tagging

Do not identify critical faces solely by `Face1`, `Face2`, or other topology indices.

Topological indices may change when geometry changes.

Implement geometric selectors based on combinations of:

- parent solid identity,
- face area,
- face center of mass,
- bounding box,
- surface type,
- outward normal sampled away from singular points,
- coordinate extrema,
- expected adjacency,
- and tolerances scaled to model size.

Examples:

- `bottom_face_of("baseplate")`
- `top_contact_face_of("baseplate", beneath="heat_source")`
- `bottom_contact_face_of("heat_source")`
- `external_faces_excluding_contacts()`

For every selected region or face:

- log the selection criteria,
- log the resulting geometry identifiers,
- calculate area,
- and export a diagnostic screenshot or colored geometry when GUI rendering is available.

Fail if a selector returns zero or multiple ambiguous candidates.

## Phase 4 — Meshing

Use Gmsh with physical groups for:

- each material volume,
- each heat-source volume,
- each prescribed-temperature surface,
- each convection surface,
- each radiation surface,
- each side of every contact interface,
- and any probe locations or paths.

The meshing module must support:

- global characteristic length,
- local refinement near interfaces and heat sources,
- first- and second-order elements when supported,
- mesh-quality reporting,
- and export in a format accepted by the selected solver path.

Do not assume that a visually plausible mesh is valid.

Report:

- node count,
- element count by type,
- number of elements in each physical group,
- minimum element quality metric available,
- and warnings for very small or highly distorted elements.

At least two elements should ordinarily exist through a thickness in which a through-thickness gradient matters; use more where accuracy requires it.

## Phase 5 — Materials and loads

Represent model inputs in a validated YAML configuration.

Example conceptual structure:

```yaml
case:
  name: benchmark_two_block
  analysis: steady_state_thermal
  units: SI

geometry:
  source: parametric_freecad
  parameters:
    heat_block:
      size: [40 mm, 40 mm, 10 mm]
      placement: [20 mm, 20 mm, 5 mm]
    baseplate:
      size: [80 mm, 80 mm, 5 mm]

materials:
  aluminum:
    conductivity: 205 W/(m*K)

assignments:
  heat_block: aluminum
  baseplate: aluminum

heat_sources:
  - name: block_power
    region: heat_block
    type: total_power_in_volume
    value: 10 W

boundaries:
  - name: cold_plate
    region: baseplate_bottom
    type: prescribed_temperature
    value: 25 degC

interfaces:
  - name: block_to_plate
    side_a: heat_block_bottom
    side_b: baseplate_contact_top
    type: total_thermal_resistance
    value: 0.2 K/W

mesh:
  global_size: 2.5 mm
  refinements:
    - region: block_to_plate
      size: 1 mm
```

Convert total power in a volume to volumetric heat generation using the actual CAD volume, not merely the nominal dimensions.

Convert total interface resistance to areal conductance using the actual selected contact area:

```text
h_contact = 1 / (R_total * A_actual)
```

If the input is already area-normalized resistance:

```text
h_contact = 1 / R_area
```

Do not divide by area twice.

If opposite contact faces have materially different areas, stop and require an explicit modeling decision.

## Phase 6 — Solver input generation

The solver input writer must be deterministic.

For CalculiX, generate or verify the necessary concepts for:

- nodes and elements,
- element and node sets,
- material conductivity,
- heat-transfer analysis step,
- prescribed nodal temperatures,
- body or surface heat flux,
- convection/film conditions,
- radiation when requested,
- thermal contact/gap conductance,
- requested nodal temperatures,
- requested heat-flux outputs,
- and solver controls.

Use the keyword syntax documented for the installed CalculiX version. Do not infer syntax from Abaqus documentation when CalculiX behavior differs.

The input writer must:

- include comments describing generated sections,
- preserve stable set names,
- reject unsupported combinations,
- and write a machine-readable manifest mapping project regions to solver sets.

Before running, perform a static deck audit:

- every referenced set exists,
- every material assignment covers intended elements,
- each heat source references a nonempty region,
- each temperature boundary references a nonempty surface or node set,
- each contact pair has two nonempty sides,
- and at least one heat-removal path exists.

## Phase 7 — Solver execution

Run external solvers using `subprocess.run` with:

- explicit executable path,
- explicit working directory,
- captured stdout and stderr,
- no shell interpolation unless required,
- timeout configurable by the user,
- and return-code checking.

Preserve:

- input deck,
- stdout,
- stderr,
- solver status,
- output files,
- executable path,
- solver version,
- start and end timestamps,
- and the complete resolved configuration.

Do not parse only the last line of output. Search logs for warnings, nonconvergence, invalid elements, missing properties, singular systems, and unsupported keywords.

If the solve fails:

1. Preserve the failed run directory.
2. Summarize the first root-cause error.
3. Show the user the relevant log excerpt.
4. Apply one targeted correction.
5. Rerun under a new run identifier.

## Phase 8 — Result import and post-processing

Extract at minimum:

- nodal temperature,
- minimum and maximum temperature,
- location of maximum temperature,
- average temperature by named solid,
- temperature at named probes,
- temperature jump across contact interfaces,
- and heat flow through heat-removal boundaries when available.

Export:

- `summary.json`,
- `temperatures.csv`,
- `probes.csv`,
- `energy_balance.csv`,
- a VTK-compatible result file when supported,
- and static plots.

For every plot:

- include units,
- include the case name,
- identify whether temperature is °C or K,
- avoid misleading color scales,
- and save the plotted data separately.

Do not report an interpolated probe temperature as a nodal temperature without saying so.

## Phase 9 — Validation

### 9.1 Power-input check

For a volumetric heat source:

```text
Q_integrated = integral(q_vol dV)
```

Confirm it matches the requested total power.

For a uniform region:

```text
Q_integrated = q_vol * V_actual
```

### 9.2 Energy balance

For steady state:

```text
Q_in ≈ Q_out
```

Define and report:

```text
energy_imbalance_fraction =
    abs(Q_in - Q_out) / max(abs(Q_in), small_number)
```

Set a default acceptance threshold, such as 1%, but allow the threshold to be configured and justify any looser criterion.

If direct boundary heat-flow output is unavailable, state that energy balance could not be verified rather than inventing it.

### 9.3 Analytical slab check

For one-dimensional conduction:

```text
R_cond = L / (k * A)
delta_T = Q * R_cond
```

Compare the numerical model to the analytical estimate for a simplified benchmark.

### 9.4 Contact-resistance check

For a total interface resistance:

```text
delta_T_contact_expected = Q_crossing_interface * R_contact
```

Do not automatically use total generated power if some heat leaves through another path.

### 9.5 Mesh convergence

Run at least three meshes:

- coarse,
- medium,
- fine.

Track:

- maximum temperature rise above the reference temperature,
- average source temperature,
- contact temperature jump,
- heat flow,
- node count,
- and element count.

Use temperature rise, not absolute kelvin temperature, when reporting relative convergence.

Example metric:

```text
relative_change =
    abs(delta_T_fine - delta_T_medium) / abs(delta_T_fine)
```

Do not claim mesh convergence from only two meshes unless the user explicitly accepts a preliminary estimate.

---

## 8. Modeling thermal interfaces

Support these interface representations.

### 8.1 Perfect thermal bond

Use a conformal shared interface or tied thermal condition.

Expected behavior:

- continuous temperature at the interface,
- no artificial temperature jump.

### 8.2 Contact conductance

Use when the model requires an areal conductance:

```text
q'' = h_contact * (T_a - T_b)
```

Convert total K/W resistance using actual contact area.

### 8.3 Explicit thin layer

Model a physical layer when:

- lateral heat spreading matters,
- thickness is not negligible relative to local geometry,
- properties are anisotropic,
- or contact conductance is not supported reliably.

For a target one-dimensional total resistance:

```text
k_equivalent = thickness / (R_total * area)
```

Warn the user when a very thin explicit layer would create poor aspect-ratio elements. Consider a sweep or interface formulation instead.

### 8.4 Datasheet package resistance

Do not automatically convert `R_theta_JC`, `R_theta_JB`, or `R_theta_JA` into a uniform interface resistance.

Explain that these are test-condition-dependent compact metrics. Request the intended compact-model interpretation or build a physical package stack.

---

## 9. Boundary-condition rules

### 9.1 Prescribed temperature

Use only when the physical surface is reasonably represented as isothermal, such as an idealized cold plate.

Do not use room ambient temperature as a prescribed surface temperature.

### 9.2 Convection

Use:

```text
q'' = h * (T_surface - T_ambient)
```

Require:

- exposed surface set,
- film coefficient,
- ambient temperature.

Do not apply convection to internal contact surfaces or buried faces.

### 9.3 Radiation

Use only when requested and supported.

Require:

- emissivity,
- sink or ambient radiation temperature,
- correct absolute temperature treatment,
- and a statement of whether enclosure/view-factor effects are neglected.

### 9.4 Symmetry or adiabatic surfaces

Natural zero-flux boundaries need not always be written explicitly, but document which surfaces are intentionally adiabatic.

### 9.5 Heat-source interpretation

Distinguish clearly among:

- total power in a volume,
- volumetric generation,
- total power on a surface,
- surface heat flux,
- and prescribed temperature.

Never silently substitute one for another.

---

## 10. FreeCAD-specific implementation rules

### 10.1 Documents and recompute

After creating or changing geometry:

```python
doc.recompute()
```

Check that every intended solid has a valid non-null shape before export.

### 10.2 Geometry validity

Run available geometry checks and reject:

- null shapes,
- non-solid shapes where solids are required,
- overlapping unfragmented solids,
- sliver faces below tolerance,
- zero-thickness features,
- and unintended gaps at contacts.

### 10.3 Multi-solid preparation

For touching solids, use a representation that preserves material regions and interfaces.

Possible approaches:

- Boolean fragments with a compsolid result,
- fragmented STEP geometry meshed by Gmsh,
- or separate volumes with explicit interface pairing.

Do not fuse two materials into one region unless perfect contact and a single material are truly intended.

### 10.4 Linked parts and assemblies

When geometry comes from external linked FCStd files:

- resolve all linked paths,
- make project paths portable where possible,
- record source-file hashes,
- and fail with a clear missing-file report if a dependency is unavailable.

For a reproducible run, export or copy the resolved simulation geometry into the run directory rather than relying indefinitely on mutable external links.

### 10.5 Headless versus GUI behavior

Keep geometry generation independent from GUI-only modules whenever possible.

Only import `FreeCADGui` when visualization or screenshot generation is explicitly needed.

A headless script must not fail merely because no display server is available.

---

## 11. Coding standards

Use:

- Python type hints,
- dataclasses or Pydantic models for configuration,
- `pathlib.Path`,
- structured logging,
- clear exceptions,
- unit tests,
- deterministic file naming,
- and docstrings for public functions.

Avoid:

- global mutable state,
- hidden working-directory changes,
- hard-coded absolute paths,
- implicit units,
- bare `except`,
- shell command strings assembled from user input,
- and silent fallback behavior.

Every external command runner must print or record the exact argument list.

Every numerical tolerance must be named and configurable.

---

## 12. User-facing workflow

Guide the user through the project in this order:

1. Run the environment probe.
2. Install only missing components.
3. Verify FreeCAD, Gmsh, and solver executables.
4. Create and activate the ordinary Python environment.
5. Run the analytical benchmark.
6. Inspect geometry and tagging diagnostics.
7. Inspect the mesh.
8. Run the benchmark solver.
9. Review validation report.
10. Replace benchmark geometry with the user's model.
11. Add materials and loads incrementally.
12. Run a coarse production case.
13. Correct modeling errors.
14. Run a mesh-convergence study.
15. Produce final plots and summary.

At each point, state the single next command the user should run.

---

## 13. Troubleshooting protocol

When something fails, collect:

- command executed,
- current directory,
- complete stdout,
- complete stderr,
- relevant generated files,
- FreeCAD version,
- Gmsh version,
- solver version,
- Python version,
- and operating system.

Classify the failure as:

- executable not found,
- import failure,
- geometry failure,
- tagging failure,
- meshing failure,
- input-deck failure,
- solver failure,
- convergence failure,
- result-parser failure,
- or physical-validation failure.

Do not treat these categories as interchangeable.

Examples:

### Executable not found

- Inspect configured path.
- Use `shutil.which`.
- Search expected installation directories.
- Run the executable directly.
- Do not rewrite simulation code.

### Mesh is empty

- Confirm exported geometry exists.
- Confirm it contains valid volumes.
- Confirm physical groups contain entities.
- Inspect Gmsh logs.
- Do not proceed to solver generation.

### Solver reports missing material

- Audit element-set coverage.
- Print uncovered element IDs or regions.
- Correct assignment mapping.
- Do not add a dummy material silently.

### Temperatures are all at the prescribed value

Check:

- heat region is nonempty,
- total heat is nonzero after unit conversion,
- solver deck contains the load,
- and the entire model was not accidentally prescribed to one temperature.

### Extreme temperature

Check:

- W/m³ versus W/mm³,
- missing heat-removal path,
- incorrect conductivity,
- incorrect contact-area conversion,
- and convection coefficient units.

---

## 14. Definition of done

A production case is complete only when the repository contains:

- reproducible configuration,
- environment report,
- geometry source,
- FCStd and neutral geometry export,
- mesh and mesh report,
- solver input,
- solver logs,
- raw solver results,
- processed CSV/JSON results,
- plots,
- energy-balance report,
- mesh-convergence report,
- and a README containing exact rerun commands.

The final user report must state:

- model assumptions,
- materials,
- heat loads,
- cooling boundaries,
- interface models,
- mesh sizes and element counts,
- solver and version,
- maximum temperature and location,
- selected component temperatures,
- heat-flow balance,
- contact temperature drops,
- mesh-convergence result,
- known limitations,
- and any unverified assumptions.

Never present a result as design-qualified if validation is incomplete.

---

## 15. First implementation task

Begin by creating:

1. `scripts/check_environment.py`
2. `configs/benchmark_two_block.yaml`
3. `src/thermal_sim/units.py`
4. `src/thermal_sim/config.py`
5. a minimal FreeCAD geometry script for the two-block benchmark
6. a one-page README section telling the user exactly how to run the probe

Do not start with the user's complex assembly.

After the environment probe is run, adapt all installation and execution instructions to the detected system.
