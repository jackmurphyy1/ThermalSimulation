# gpu_pcb_detailed — MI350 GPU package on bare PCB (higher-fidelity steady thermal)

This run **replaces** the reduced 4-box `gpu_pcb_reduced` run. It is a
steady-state conduction + convection FE model of the AMD MI350 package on the
bare PCB, built from `configs/gpu_pcb_detailed.yaml`.

## What changed vs. the reduced model
| item | reduced (old) | detailed (this run) |
|------|---------------|---------------------|
| BGA layer | homogenised k=45.7 W/mK | **solid COPPER plate, k=385** |
| die | 1 lumped silicon block (300 W) | **8 separate XCD dies, 37.5 W each = 300 W** |
| stiffener ring | omitted | **stainless-steel ring (4 non-overlapping bars, k=16)** |
| substrate / PCB | ceramic / FR4 | unchanged (k=24 / k=1.0) |
| interfaces | 3 near-ideal contacts | **fused, native conduction (perfect bond)** |
| cooling | convection h=50, 25 °C + PCB conduction | same |

15 solids total: pcb, copper_plate, substrate, die_0..die_7, ring_{s,n,w,e}.

## Build path used: A — FUSED / conformal (native conduction)
`Part.generalFuse` welds the 15 boxes into one conformal, shared-node mesh, so
heat conducts across every layer natively (a perfect bond ≈ the reduced model's
near-ideal 1e-5 m²K/W contacts) and the FreeCAD `Pipeline_CCX_Results` view is a
genuinely smooth gradient.

**Why not Path B (compound + contacts):** with 12 stacked solids (8 dies + 4 ring
bars) sharing `substrate_top`, the deck writer would re-emit the `substrate_top`
element surface 12× (duplicate-surface CalculiX error) and the film would be
applied to the *full* substrate top, double-counting ~54 % of that area that sits
under the dies/ring. Path A avoids both: convection is applied only to the
**exposed** external top fragments.

**The imprint problem, solved:** fusing imprints each stacked footprint onto the
face it sits on, so `substrate_top` splits into 2 exposed fragments (Face17 +
Face28) and `pcb_top` becomes a face-with-hole. The FEM builder's new
`resolve_exposed_faces_region()` returns exactly the uncovered fragments (verified:
substrate exposed = 2336.6 mm² = 71.5² − 8·die − 4·ring; pcb_top = 30367.8 mm² =
full − copper footprint), so no convection face is dropped and none is
double-counted.

## Validation gate — ALL PASS
```
[PASS] applied_power        300.0000 W == requested 300 W (8 × 37.5)
[PASS] heat_removal_path    15 convection regions, 31402 filmed facets (active, non-singular)
[PASS] finite_temperatures  all 19662 nodal temps finite; 25.00 .. 596.01 °C
[PASS] temperature_floor    min 25.000 °C == 25 °C ambient sink
[PASS] bc_coverage          15/15 convection regions embedded (nothing dropped)
[PASS] material_coverage    all 66945 C3D4 elements in a material set
[PASS] energy_balance       out 300.000 W vs in 300 W, residual −3.6e-05 W (rel 1.2e-7)
[PASS] analytical_sanity    hotspot 596 °C ≥ convective floor 110 °C; 1-D one-die stack rise 571 K
[PASS] mesh_convergence     596.0 → 598.2 °C (+0.37%) at 2.5→1.8 mm (2× elements)
```

**Hotspot: 596.0 °C (869.16 K)** at a die top. Lower than the reduced 4-box
result (~630 °C native FEM / ~787 °C deck) — expected, because the **solid copper
plate** (k=385 vs the old homogenised 45.7) sharply lowers spreading resistance
under the dies. NOTE: k=385 for the plate is optimistic vs. the real ~12 %-fill
BGA ball array; it is the requested simplification.

### Per-surface heat split (of the 300 W convective sink)
| surface | W | % | area |
|---|---|---|---|
| pcb_bottom | 144.6 | 48.2 % | 354.8 cm² |
| substrate_top (exposed) | 60.0 | 20.0 % | 23.4 cm² |
| pcb_top (exposed) | 26.0 | 8.7 % | 303.7 cm² |
| ring tops (×4) | 47.4 | 15.8 % | 19.8 cm² |
| die tops (×8) | 22.0 | 7.3 % | 8.0 cm² |

The large, cool PCB underside dominates because the efficient copper plate spreads
heat laterally and down into the board; the small but hot exposed substrate top is
second. (Reduced model split was die 9.5 / substrate 29 / pcb_top 32 / pcb_bottom
30 %; the shift follows directly from the copper plate + the ring/8-dies covering
more of the substrate top.)

## Files
- **Open in FreeCAD:** `fem/gpu_pcb_detailed_fem.FCStd` — contains the fused
  geometry (copper plate, 8 dies, steel ring all visible), the FEM `Analysis`,
  `CCX_Results`, and `Pipeline_CCX_Results` (toggle it visible and colour by
  *Temperature* for the smooth gradient).
- **Open in ParaView:** `case/gpu_pcb_detailed_temperature.vtu` (fields
  `Temperature_C`, `Temperature_K`) and `case/gpu_pcb_detailed_gradient.vtu`
  (`gradient`, `gradT_mag_C_per_m`).
- `case/thermal.inp|.frd|.dat|.cvg|.sta` — CalculiX deck, results, logs.
- `case/thermal_gate_report.json` — full validation gate + per-surface split.
- `geometry/thermal_geometry_fused.step` + manifest — the 15-solid fused body.
- `mesh/gpu_pcb_detailed.vtk` + manifest — the conformal C3D4 mesh.
- `fem/solve/` — the authoritative solver working directory.
- `convergence/` — the 1.8 mm refinement run + `convergence_report.json`.

## Reproduce
```bash
# 1. build + mesh + solve the native FEM model (FreeCAD interpreter)
THERMAL_SIM_CONFIG=configs/gpu_pcb_detailed.yaml \
THERMAL_SIM_OUTPUT_DIR=runs/gpu_pcb_detailed/fem THERMAL_SIM_FEM_SOLVE=1 \
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd scripts/run_freecad_fem_model.py

# 2. post-process: VTUs + validation gate (venv)
.venv/bin/python scripts/postprocess_fem_thermal.py \
  --solve-dir runs/gpu_pcb_detailed/fem/solve \
  --fem-manifest runs/gpu_pcb_detailed/fem/gpu_pcb_detailed_fem_manifest.json \
  --config configs/gpu_pcb_detailed.yaml \
  --out-dir runs/gpu_pcb_detailed/case --jobname thermal
```

## Declared simplifications
- Copper plate as solid k=385 (optimistic vs. ~12 %-fill BGA array).
- Convection applied to exposed **top** faces + PCB bottom only; vertical side
  walls are not filmed (they are a small, mostly-shadowed area). Adding them would
  raise the convective area slightly and lower the hotspot a few K.
- FR4 as a single isotropic effective k=1.0 (dominant modelling knob: the 1-D
  through-PCB drop is ~570 K of the ~571 K junction rise).
