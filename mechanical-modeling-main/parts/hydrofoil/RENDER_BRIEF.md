# Render brief — Hydrofoil Surfboard (board + mast + fuselage + front/rear wings + fasteners)

The photoreal render (`blender_render.py`, AGENTS.md section 8.9b) is a
creative deliverable, so the agent confirms this brief with the user
BEFORE rendering, and records the answers here so the render is
reproducible. Re-run the exact command in the last section to
regenerate.

> Tip: render a fast low-sample draft (`--samples 32`) first, show the
> user, iterate on this brief, then render the final at full quality.

---

## 1. Source model
- **File:** `projects/hydrofoil/output/hydrofoil.FCStd`
- **Rebuilt since last geometry change?** <yes/no>

## 2. Intended use
<datasheet figure | marketing hero | web thumbnail | slide | print>
(drives resolution, aspect ratio, transparent-vs-floor)

## 3. View / angle
- **View:** <hero (3/4, default) | iso | iso_left | front | right | top>
- **Must-show face(s):** <e.g. logo up, BGA side visible, none>

## 4. Background
<soft studio floor (default) | transparent cutout (`--transparent`) |
specific color>

## 5. Resolution + quality
- **Resolution:** <1920x1200 default | 3840x2400 print | 1280x800 thumb>
- **Samples:** <160 default | 256+ print | 64 thumb>

## 6. Material overrides
Auto-mapping uses the `DEFAULT_MATERIAL_RULES` substring table against
each object Name. List any object that needs a different finish:

| Object Name (or substring) | Material (materials.MATERIALS key) | Why |
|---|---|---|
| <ObjName> | <registry_key> | <matte vs polished / color / label> |

New material needed in `materials.py`? <no | describe>

## 7. Curvature smoothness
<`--lin-defl` default 0.03 fine for full-board; lower to ~0.01 for
hero close-ups of balls/fillets>

## 8. Output path
`projects/hydrofoil/renders/hydrofoil_<view>.png`

---

## Final render command (the reproducible recipe)

```bash
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    projects/hydrofoil/output/hydrofoil.FCStd \
    -o projects/hydrofoil/renders/hydrofoil_hero.png \
    --view hero --samples 256 --width 1920 --height 1200
```

