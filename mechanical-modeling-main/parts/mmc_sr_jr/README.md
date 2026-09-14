# MMC Sr/Jr adapters (4-port & 6-port)

Derived from the imported 2-port MMC Sr-to-Jr reference solid via the
**slice/repeat BRep workflow** (AGENTS.md §8.5): slice a 3.90 mm pitch
cell from the 2-port source, repeat it to the requested port count, move
the right end cap, and fuse into one `Part::Feature`. No fake PartDesign
history — the exact imported features are preserved.

Both the 4-port and 6-port builders share the **one** 2-port source, so
they live under this single `mmc_sr_jr` part folder.

See AGENTS.md §19 (layout) and §8.5 (slice/repeat).

## Status
- [x] 4-port + 6-port builders (`build_mmc_sr_jr_4port.py` / `_6port.py`)
- [x] Verified: 1 fused valid solid each
- [x] Migrated to `projects/mmc_sr_jr/`

## Build
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_4port.py
# -> projects/mmc_sr_jr/output/MMC_Sr-Jr_4port.FCStd
~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_6port.py
# -> projects/mmc_sr_jr/output/MMC_Sr-Jr_6port.FCStd
```

## Render
```bash
~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_4port.py --render hero
# -> projects/mmc_sr_jr/renders/MMC_Sr-Jr_4port_hero.png
```

## Inputs provenance
| File | Source | Used by |
|---|---|---|
| `inputs/2-port MMC Sr-Jr.FCStd` | imported 2-port reference solid (`23151_2port`, ~1500 faces, no PartDesign history) | both 4-port and 6-port builders |

## Notes
- Measured port pitch = 3.90 mm (port centers at X=1.95 and X=5.85 in
  the source). Verify the fused result is exactly 1 solid + `isValid()`.

