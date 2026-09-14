# FreeCAD Parameter-Driven FPGA Package Models

This project defines a professional Python structure for creating parameter-driven FreeCAD package models.
The first implemented model is **AMD VSVJ1760** for a **Versal Premium Gen 2 FPGA 2VP3202**, based on the package-level dimensions you provided:

- Body size: **40.0 mm x 40.0 mm**
- Ball pitch: **0.92 mm**

## What this project includes

- Clean `src/` package layout (`fc_parametric`) for maintainable code.
- Model-specific module for `VSVJ1760`.
- Shared parametric specification dataclass and geometry helpers.
- FreeCAD bridge layer to isolate CAD API calls.
- CLI runner in `main.py` for generation and dry-run validation.
- Unit tests for geometry and spec validation.

## Repository layout

- `main.py` - CLI entrypoint.
- `src/fc_parametric/params.py` - strongly typed package specification.
- `src/fc_parametric/geometry.py` - ball site and center coordinate logic.
- `src/fc_parametric/freecad_bridge.py` - FreeCAD document creation and export.
- `src/fc_parametric/models/vsvj1760.py` - VSVJ1760 defaults and CLI orchestration.
- `tests/test_geometry.py` - lightweight validation tests.

## Modeling assumptions for VSVJ1760

To match a 1760-ball package with a 0.92 mm pitch:

- The model uses a **42 x 42** nominal matrix (1764 sites).
- Four corner balls are depopulated to reach **1760**.
- Default ball diameter is set to **0.45 mm** (can be overridden).
- Body thickness defaults to **1.65 mm** (can be overridden).

> Note: exact escape/depopulation maps should be refined from full AMD package drawings when available.

## Python environment

This project drives FreeCAD from regular Python. To `import FreeCAD` you need:

1. A Python interpreter whose ABI matches the one FreeCAD was built against.
   FreeCAD 1.0.2 on macOS ships **Python 3.11.13 (conda-forge)**.
2. A way for Python to find FreeCAD's compiled modules
   (`FreeCAD.so`, `Part.so`, `Sketcher.so`, ...).

### Where the virtualenv lives

Keep the venv on a **local, non-synced disk** — not in iCloud. iCloud syncs
break venv symlinks, file permissions, and `.pyc` caches.

Recommended location:

```
~/.venvs/freecad-parametric-3.11
```

### One-shot setup (recommended)

```bash
./scripts/setup_venv.sh
```

What it does:

- Creates `~/.venvs/freecad-parametric-3.11` from
  `/Applications/FreeCAD.app/Contents/Resources/bin/python` (Python 3.11.13),
  guaranteeing ABI compatibility with `FreeCAD.so`.
- Writes a `freecad.pth` file into the venv's `site-packages` pointing at
  `/Applications/FreeCAD.app/Contents/Resources/lib`, so `import FreeCAD`
  works with **zero** `sys.path` boilerplate.
- Verifies `FreeCAD`, `Part`, and `Sketcher` import.

Override via env vars if your install differs:

```bash
FREECAD_APP=/Applications/FreeCAD.app \
VENV_DIR="$HOME/.venvs/freecad-parametric-3.11" \
./scripts/setup_venv.sh
```

### Activate and use

```bash
source ~/.venvs/freecad-parametric-3.11/bin/activate
python run_vsvj1760.py
# -> output/VSVJ1760.FCStd
python run_mi350.py
# -> output/MI350.FCStd
python run_mmc_sr_jr_4port.py
# -> output/MMC_Sr-Jr_4port.FCStd
python run_mmc_sr_jr_6port.py
# -> output/MMC_Sr-Jr_6port.FCStd
```

### Why not a generic Python 3.11 (pyenv/brew)?

You can — but FreeCAD's `.so` files are linked against a specific Python
build. Using FreeCAD's bundled `python` as the venv's base interpreter
eliminates ABI risk entirely. If you must use a different 3.11, you may
need to set `DYLD_LIBRARY_PATH` to FreeCAD's lib dir as well.

### IDE / PyCharm

Point the project interpreter at:

```
~/.venvs/freecad-parametric-3.11/bin/python
```

FreeCAD modules will then resolve in autocomplete and Run/Debug.

---

## Quick start

### 0) Headless generation from Python (recommended, no manual macro execution)

This drives FreeCAD's Python API directly and writes a `.FCStd` to disk —
no need to open FreeCAD and click "Execute Macro".

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python run_vsvj1760.py
# -> output/VSVJ1760.FCStd
```

Options:

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python run_vsvj1760.py \
    --output output/VSVJ1760.FCStd --no-balls --keep-open
```

How it works:

- `freecad_runtime.ensure_freecad()` injects FreeCAD's lib dir
  (e.g. `/Applications/FreeCAD.app/Contents/Resources/lib`) into `sys.path`
  so `import FreeCAD`, `import Part`, `import Sketcher` succeed.
- `build_vsvj1760.build(...)` creates the document, the `Params` spreadsheet,
  the parametric package body via `PartDesign`, and the BGA ball field as a
  fast `Part::Feature` compound of true spheres.
- The document is saved (`doc.saveAs`) and closed.

Why use the bundled `python`? On macOS, FreeCAD 1.0.2 ships Python 3.11.
The `FreeCAD.so` module is ABI-locked to that interpreter, so use FreeCAD's
own `python` binary at `/Applications/FreeCAD.app/Contents/Resources/bin/python`.
If you need a different interpreter, set `FREECAD_LIB_DIR` and ensure the
ABI matches.

### 0b) Optional: run inside FreeCAD as a Macro

You can still execute `build_vsvj1760.py` from `Macro -> Macros... -> Execute`
if you want the result visible interactively. The same `build()` function is
called either way.

### 1) Dry-run validation (no FreeCAD required)

```bash
python3 main.py --dry-run
```

### 2) Generate FreeCAD package body only

Run this in a Python environment where `FreeCAD` and `Part` modules are available:

```bash
python3 main.py --output output/VSVJ1760.FCStd
```

### 3) Generate package body + balls

```bash
python3 main.py --with-balls --output output/VSVJ1760_with_balls.FCStd
```

## Run tests

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## Recommended next refinements

- Replace the provisional depopulation with the exact AMD ball map.
- Add pin naming and exported CSV/JSON pin map artifacts.
- Extend with additional Versal package variants as separate modules.

### Additional builders

```bash
# AMD Instinct MI350 approximate packaged die
~/.venvs/freecad-parametric-3.11/bin/python run_mi350.py

# 4-port MMC Sr-to-Jr adapter derived from docs/2-port MMC Sr-Jr.FCStd
~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_4port.py

# 6-port MMC Sr-to-Jr adapter using the same pitch/cell repeat workflow
~/.venvs/freecad-parametric-3.11/bin/python run_mmc_sr_jr_6port.py
```

The MMC adapter builder preserves the exact imported BRep features by slicing
the measured 3.90 mm center-to-center pitch, moving the right end cap, and
one pitch-wide source cell from the 2-port file, repeating it to the requested
port count at the measured 3.90 mm center-to-center pitch, moving the right
end cap, and fusing everything into one final `Part::Feature`.

## Previews and photoreal renders

Two renderers ship with the project:

- **Workbench preview** (`render_preview.py`) — fast, flat-shaded PNG via
  FreeCAD's bundled `freecadcmd`. Good for confirming geometry/visibility.
  Builders call it automatically; disable with `--no-preview`.
- **Photoreal render** (`blender_render.py`) — a marketing-grade product
  shot with PBR materials, soft studio lighting, and GPU ray tracing via a
  headless **Blender** (Cycles, Metal on Apple silicon). Requires Blender
  installed (`/Applications/Blender.app`, or set `BLENDER=/path/to/blender`).

```bash
# fast workbench preview
~/.venvs/freecad-parametric-3.11/bin/python render_preview.py \
    output/MI350.FCStd -o output/MI350_top.png --view top

# photoreal hero render (GPU Cycles, denoised)
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    output/MI350.FCStd -o output/MI350_hero.png --view hero --samples 256
```

The **Oriole GPU HyperCard** has a dedicated, art-directed hero
(`run_oriole_render.py`) matching the AMD MI350P product shot — a black
brushed-metal cover with light-catching streaks, a bright silver AMD INSTINCT
wordmark, the orange "Oriole" → black "PRISM 6.4Tbps" edge marks, and the gold
PCIe fingers, lit by a bright studio rig:

```bash
# default: transparent background (drop on any slide), 3840x2400 final
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py
# same card over a solid azure backdrop, or all four backgrounds:
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py --background blue
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py --background all
# fast draft while tuning:
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py \
    --no-prep --background blue --samples 64 --width 1400 --height 875
```

See `projects/oriole_gpu_hypercard/RENDER_BRIEF.md` for the full recipe and
AGENTS.md §8.9b for the bright-studio "hero" lessons (dark-metal-vs-bright-metal
base colours, the mm-scale brushed grain, the Blender-5.0 compositor fix).

Before a photoreal render the agent will confirm a short **render brief**
(intended use, view/angle, background, resolution/quality, material
overrides) — see `projects/_TEMPLATE/RENDER_BRIEF.md` and AGENTS.md
section 8.9b.

## Per-part project layout (`projects/`)

New parts/assemblies use a self-contained folder so a part's **inputs**
(datasheets, reference photos, source DXF/STEP) and **outputs**
(`.FCStd`, STEP, previews, photoreal renders) live together:

```
projects/<part>/
├── README.md          # what it is, build command, inputs provenance
├── RENDER_BRIEF.md    # the render Q&A, filled in
├── inputs/            # user-supplied source material
├── output/            # generated .FCStd / .step / preview .png
└── renders/           # photoreal Blender PNGs
```

Start a new part by copying the template:

```bash
cp -R projects/_TEMPLATE projects/<new_part>
```

The legacy shared `docs/` (inputs) and `output/` (outputs) folders remain
valid for parts not yet migrated. See AGENTS.md section 19 for the full
standard and migration note.

