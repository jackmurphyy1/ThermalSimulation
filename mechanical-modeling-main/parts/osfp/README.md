# OSFP front-panel I/O sub-assembly

2 lanes of (OSFP cage + SMT connector + transceiver) mounted on the GPU
HyperCard front edge, plus a quad (1×4) cage variant. Implemented in
`osfp_assembly.py` and consumed by `build_gpu_hypercard.py`. Captures the
"mount multiple external .FCStd parts" pattern (AGENTS.md §8.14b).

## Status
- [x] `osfp_assembly.py` rewired to `project_paths.input_path("osfp", …)`
- [ ] **Assets NOT yet moved** — still in `docs/` (resolve via fallback)

## Why the assets are still in `docs/`
`OSFP_TRANSCEIVER.FCStd` is an Assembly whose `LinkGroup` references
external part files in `docs/OSFP_TRANSCEIVER_parts/`. Moving an assembly
with external links risks breaking link resolution. The builder resolves
the sources via `project_paths.input_path("osfp", …)`, which falls back
to `docs/`, so everything keeps working today.

## To finish the migration
1. Move these **together** into `projects/osfp/inputs/`:
   `OSFP_CAGE.FCStd`, `OSFP_SMT_CONNECTOR.FCStd`,
   `OSFP_SMT_CONNECTOR_2.FCStd`, `OSFP_TRANSCEIVER.FCStd`,
   `OSFP_TRANSCEIVER_parts/`, `QUAD_OSFP_CAGE_c-2315853-4-b.stp.FCStd`.
2. Run the full assembly:
   `~/.venvs/freecad-parametric-3.11/bin/python run_gpu_hypercard.py`
3. Verify (AGENTS.md §8.14b):
   `inspect_fcstd.py projects/gpu_hypercard/output/GPU_HyperCard.FCStd --bbox --filter OSFP`
   — each lane link's `@(x,y,z)` and bbox must match the spreadsheet.
   If the transceiver imports empty, the external links broke during the
   move — re-open `OSFP_TRANSCEIVER.FCStd` in the GUI and re-point its
   linked parts to `projects/osfp/inputs/OSFP_TRANSCEIVER_parts/`.

## Inputs provenance (currently in `docs/`)
| File | Used by |
|---|---|
| `OSFP_CAGE.FCStd` | cage prototype |
| `OSFP_SMT_CONNECTOR.FCStd` / `_2.FCStd` | board connector prototype |
| `OSFP_TRANSCEIVER.FCStd` (+ `OSFP_TRANSCEIVER_parts/`) | transceiver prototype |
| `QUAD_OSFP_CAGE_c-2315853-4-b.stp.FCStd` | 1×4 cage variant |

