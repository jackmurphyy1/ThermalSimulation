# Elmer Solver — GPU Stack Thermal Runs

Genuine, solved Elmer v9.0 steady-state heat runs on the GPU/PCB/aluminium-block
model, with and without the 100 µm pyrolytic-graphite sheet. Results match the
CalculiX solves of the same geometry to 0.01 °C (see the comparison below).

## Cases

| Case | Folder | Tmax (junction) | Tmin |
|------|--------|-----------------|------|
| GPU + PCB + Al block, **100 µm graphite** (meshed volume) | `gpu_h3500_graphite_100um/` | **41.28 °C** | 2.38 °C |
| GPU + PCB + Al block, **no graphite**     | `gpu_h3500_no_graphite/`    | **37.91 °C** | 2.34 °C |
| GPU + PCB + Al block, **graphite as virtual shell** (Heat Gap) | `gpu_h3500_graphite_virtualshell/` | **42.81 °C** | 2.34 °C |

Boundary/loads (all cases): 300 W on the GPU dies, block-top convection
h = 3500 W/(m²·K) to 0 °C air (sole heat sink), ideal (conformal) contact.
Meshed graphite is orthotropic (k = 1500/1500/5 W/(m·K)).

### Virtual-shell (Heat Gap) case — modelling graphite without meshing it

The 100 µm sheet is far thinner than the ~1.5 mm mesh size, so a meshed volume is a
**single layer of high-aspect-ratio sliver tets** (fine in-plane, one element through
thickness). Refining through-thickness with isotropic tets is infeasible (2 layers ⇒
~15 M elements per layer), and 2nd-order tets on those slivers give *non-positive
Jacobian* errors. The robust, more accurate alternative is to **not mesh the graphite
volume at all** and instead apply its through-plane resistance as a boundary condition:

- Use the **no-graphite** mesh (aluminium block directly meets the TIM at z = −33.1 mm).
- Tag that internal aluminium↔TIM interface and make it **discontinuous** (doubled
  nodes) with `ElmerGrid -discont`.
- Apply an Elmer **Heat Gap** BC there: heat flux `q = (k/t)·(T_a − T_b)` with
  conductance `k/t = 5 / 0.0001 = 50 000 W/(m²·K)` (R = t/k = 2×10⁻⁵ m²K/W).

This captures the graphite's through-plane series resistance **exactly** (analytical,
zero discretisation error) but, by design, ignores in-plane spreading (1500 W/m·K).
That is why the virtual shell (42.81 °C) runs *hotter* than the fully-meshed graphite
(41.28 °C): the 1.5 °C gap is precisely the benefit of in-plane heat spreading that a
pure through-plane resistance cannot represent. The physical ordering is consistent:

```
no graphite (37.91)  <  meshed graphite w/ spreading (41.28)  <  virtual shell, resistance only (42.81)
```

Validation of the Heat Gap solve:
- Genuine temperature **jump** across the interface: mean 1.73 K, max 10.06 K.
- Jump × conductance × area ≈ **293 W** of the 300 W passes through the graphite plane
  (the ~7 W remainder goes up the aluminium pole, which bypasses the sheet).
- **Global energy balance = 300.00 W** through the block-top convection sink (100 %).

Reproduce:
```bash
bash scripts/run_elmer_virtualshell.sh
```

## Pipeline (how these were produced)

1. **Geometry + mesh + CalculiX solve** — `scripts/build_gpu_to_block.py`
   (FreeCADCmd) builds the stack, meshes it, and solves with `ccx`
   (`THERMAL_SIM_PREPARE_ONLY=0`). This produces the `.FCStd` with the meshed
   `thermal` FemMesh and per-material volume groups.
2. **Mesh → clean Gmsh** — `scripts/fem_to_gmsh_for_elmer.py` (FreeCADCmd)
   extracts the linear-tet mesh and writes a minimal Gmsh 2.2 `.msh` with one
   physical volume per material plus a `block_top` surface group, scaled mm→m.
   The silicon group is split geometrically into the heated `gpu_dies` and the
   unheated IO-die remainder using the original `gpu_dies` shape.
3. **Convert + SIF + solve** — `scripts/run_elmer_pipeline.sh`:
   `ElmerGrid 14 2` → Elmer mesh (bodies/boundary IDs read back from
   `mesh.names`), `scripts/write_gpu_elmer_sif.py` writes a matching SIF
   (isotropic/orthotropic materials, volumetric die source P/V with Density = 1,
   convection Robin BC), then `ElmerSolver case.sif`.

Re-run a case end-to-end:
```bash
FC_IN=runs/h3500_graphite_100um/solve/h3500_graphite_100um.FCStd \
MSH_OUT=/tmp/g.msh META_OUT=/tmp/g.json TOP_Z_MM=-5.15 DIE_OBJ=gpu_dies \
/Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd scripts/fem_to_gmsh_for_elmer.py

./scripts/run_elmer_pipeline.sh /tmp/g.msh /tmp/g.json Elmer/gpu_h3500_graphite_100um
```

## Files per case

- `case.sif` — Elmer solver input (bodies, materials, body force, convection BC)
- `mesh/` — Elmer mesh (`mesh.nodes/elements/boundary/header/names`)
- `mesh/case_t0001.vtu` — temperature field (open in ParaView)
- `scalars.dat` — max / min / mean temperature (Kelvin)
- `elmer_solve.log` — full solver log
- `meta.json` — body-tag → material map and per-body volumes (m³)

## View the field

```bash
open -a ParaView Elmer/gpu_h3500_graphite_100um/mesh/case_t0001.vtu
```

## Elmer vs CalculiX (same geometry & mesh)

| Quantity | Elmer | CalculiX | Δ |
|----------|-------|----------|---|
| Graphite — junction Tmax | 41.28 °C | 41.28 °C (probe 41.15) | ~0 |
| Graphite — Tmin | 2.38 °C | 2.38 °C | 0 |
| No-graphite — junction Tmax | 37.91 °C | 37.91 °C | 0 |
| No-graphite — Tmin | 2.34 °C | 2.34 °C | 0 |

Both solvers use the identical FreeCAD tet mesh and the same SI inputs, giving a
cross-solver verification of the conduction+convection solution.

## Notes / caveats

- These h3500 cases use **ideal (conformal) contact** — no interface thermal
  resistance. A thin resistive *layer* (like the graphite sheet) can still be
  modelled without meshing its volume via the **Heat Gap** discontinuous-boundary
  approach used in `gpu_h3500_graphite_virtualshell/` (see above and
  `scripts/run_elmer_virtualshell.sh`). Elmer warns that its Heat Gap keyword is
  the "old way", but it solves correctly here (validated by a 300.00 W energy
  balance); the newer alternative is a mortar/contact BC.
- "Heat Source" is realised as W/m³ by setting `Density = 1.0` (Elmer computes
  Density × Heat Source). The die source is P/V over the true die volume.
