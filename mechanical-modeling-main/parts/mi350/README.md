# MI350 — AMD Instinct MI350X (CDNA4) package

Large multi-die OAM-class package: substrate + nickel stiffener ring +
multi-die (IOD + XCDs) with an engraved AMD Instinct logo, decoupling
caps, and a large BGA field. Logo can be engraved or embossed.

See AGENTS.md §19 (layout) and §8.9b (rendering).

## Status
- [x] Geometry authored (`build_mi350.py`)
- [x] Verified: `IOD_Logo` cut present, balls + caps correct
- [x] Migrated to `projects/mi350/`

## Build
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_mi350.py
# -> projects/mi350/output/MI350.FCStd
# options: --no-logo --logo-mode {engrave,emboss} --ball-mode {link,compound}
```

## Render (photoreal)
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_mi350.py --render hero --render-samples 256
# -> projects/mi350/renders/MI350_hero.png
```

## Inputs provenance
| File | Source | Used by |
|---|---|---|
| `inputs/AMDInstinct.dxf` | AMD Instinct wordmark DXF | die logo (`IOD_Logo`) |

## Notes
- For a SolidWorks-robust STEP, prefer `--logo-mode emboss` (raised
  marking imports more reliably than the engraved cut). See AGENTS.md §8.16.

