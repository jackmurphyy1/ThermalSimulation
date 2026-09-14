# DDR5 ECC RDIMM (32GB 2Rx8)

133.35 × 31.25 × 1.27 mm registered DIMM: sketch-derived PCB outline
(from the DXF) with gold-finger banks, 20 DRAM FBGAs, an RCD/SPD hub,
and ~117 passives (MLCC caps, chip resistors, polymer bulks) — all
**library-linked** from `component_library` / `library/parts`. Passes
the cross-array interference + overhang audit (§11.6).

See AGENTS.md §19 (layout), §11.6 (audit), §16/§17 (component library).

## Status
- [x] Geometry authored (`build_ddr5_rdimm.py`)
- [x] Verified: interference audit clean, 20 DRAM, 117 passives
- [x] Migrated to `projects/ddr5_rdimm/`

## Build
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_ddr5_rdimm.py
# -> projects/ddr5_rdimm/output/DDR5_RDIMM_32GB_2Rx8.FCStd
```

## Render
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_ddr5_rdimm.py --render hero --render-samples 256
# -> projects/ddr5_rdimm/renders/DDR5_RDIMM_32GB_2Rx8_hero.png
```

## Inputs provenance
| File | Source | Used by |
|---|---|---|
| `inputs/DDR5_RDIMM_32GB_2Rx8_1.dxf` | board outline (OUTLINE-layer spline) | PCB outline face + `library/build_ddr5_rdimm_pcb.py` |
| `inputs/DDR5_SOCKET.FCStd` | DDR5 socket reference solid | `ddr_assembly.py` (socketed-DIMM assembly) |
| `inputs/DDR5_SOCKET.step` | socket STEP source | reference |
| `inputs/DDR5_RDIMM_32GB_2Rx8-DDR5_RDIMM_Assembly.step` | vendor assembly STEP | dimensional reference |
| `inputs/DDR5_TEST_BOARD.FCStd` | test-board reference | reference |

## Notes
- The detailed MLCC caps come from `projects/_shared/capacitors_parts/`
  (shared across boards). Resistors / polymer bulks use their own
  `component_library` factories — do NOT cross-wire them (§16).

