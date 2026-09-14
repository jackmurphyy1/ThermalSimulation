# VSVJ1760 — AMD Versal Premium Gen 2 FPGA package

40 × 40 mm flip-chip BGA package: green solder-mask substrate, nickel
stiffener ring, engraved silicon die (Versal wordmark), 4 decoupling-cap
rings, and a 1760-ball BGA field (42×42 minus 4 corners) at 0.92 mm pitch.

See AGENTS.md §19 (per-part layout) and §8.9b (rendering).

## Status
- [x] Geometry authored (`build_vsvj1760.py`)
- [x] Verified (`inspect_fcstd.py --bbox`): logo cut + 1760-ball link present
- [x] Migrated to `projects/vsvj1760/`

## Build
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_vsvj1760.py
# -> projects/vsvj1760/output/VSVJ1760.FCStd
```

## Render (photoreal)
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_vsvj1760.py --render hero --render-samples 256
# -> projects/vsvj1760/renders/VSVJ1760_hero.png
```
Fill in `RENDER_BRIEF.md` first.

## Inputs provenance
| File | Source | Used by |
|---|---|---|
| `inputs/Versal.dxf` | AMD Versal Premium wordmark (INSERT-wrapped DXF) | die logo engraving |
| `inputs/amd-header-logo.dxf` | simple "AMD" wordmark | alternate logo (reference) |
| `inputs/VP.png` | AMD Versal Premium reference photo | visual reference |
| `inputs/Versal.eps` | vector wordmark source | reference |

## Notes
- Logo is a document-level `Part::Cut` (`SiliconDie_Logo`) of the
  extruded DXF tool from the die body; the un-engraved `SiliconDie` is
  superseded/hidden.

