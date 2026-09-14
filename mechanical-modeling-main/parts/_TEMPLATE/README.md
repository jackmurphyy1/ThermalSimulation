# <PART NAME> — <one-line description>

> Copy this whole folder to start a new part:
> `cp -R projects/_TEMPLATE projects/<new_part>`
> Then drop reference material into `inputs/`, author
> `build_<new_part>.py` at the repo root, and fill in this file.

See **AGENTS.md section 19** for the per-part folder standard and
**section 8.9b** for the photoreal render flow.

---

## What this is

<Describe the real-world part/assembly: vendor, package, what it
models, the reference (datasheet / photo / source CAD).>

## Status

- [ ] Geometry authored (`build_<part>.py`)
- [ ] Geometry verified (`inspect_fcstd.py … --bbox`)
- [ ] Interference / overhang audit clean (section 11.6, if a board)
- [ ] Preview PNG (`render_preview.py`)
- [ ] Photoreal render (`blender_render.py`) — see `RENDER_BRIEF.md`

## Folder contents

| Folder | Holds |
|---|---|
| `inputs/`  | User-supplied source material: datasheets, reference photos, DXF logos/outlines, source STEP/.FCStd the builder imports or extends |
| `output/`  | Generated `.FCStd`, STEP export, `freecadcmd` preview PNG, TechDraw `.svg` |
| `renders/` | Photoreal Blender PNGs (hero / iso / top …) |

## How to build

```bash
# from the repo root, with the FreeCAD venv:
~/.venvs/freecad-parametric-3.11/bin/python run_<part>.py \
    --output projects/<part>/output/<part>.FCStd
```

## How to verify

```bash
~/.venvs/freecad-parametric-3.11/bin/python inspect_fcstd.py \
    projects/<part>/output/<part>.FCStd --bbox
```

## How to render (photoreal)

Fill in `RENDER_BRIEF.md` first, then:

```bash
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    projects/<part>/output/<part>.FCStd \
    -o projects/<part>/renders/<part>_hero.png \
    --view hero --samples 256
```

## Inputs provenance

<List each file in inputs/, where it came from, and what it feeds.>

| File | Source | Used by |
|---|---|---|
| `inputs/<file>` | <where it came from> | <builder / step> |

## Gotchas / notes

<Anything non-obvious: axis re-orient needed on an imported BRep,
units, a tricky material override, etc.>

