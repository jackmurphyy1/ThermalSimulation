# Agent Constitution — FreeCAD → Blender parametric-model pipeline

> **This is the small, ALWAYS-ON ruleset.** The full, on-demand reference
> is `AGENTS.md` (2,300+ lines) — do **not** load it wholesale. Pull in a
> *skill* (`.github/skills/`) only when the task touches that topic.
> Each rule below ends with the `AGENTS.md` section that expands it.

## 0. Environment (non-negotiable)
- Run everything with the FreeCAD venv:
  `~/.venvs/freecad-parametric-3.11/bin/python` (Python 3.11, ABI-matched).
- FreeCAD 1.1.1 at `/Applications/FreeCAD.app`. Headless: `FreeCAD.GuiUp == False`.
- Scratch files go in `/tmp/` — **never** the project folder. (§1)

## 1. The five rules (memorise these)
1. **Every part = Sketch → Pad/Pocket → Dress (Chamfer/Fillet) → Assemble.**
   Never `Part.makeBox` glued into a `Part::Feature` at document root.
   Freeform profiles (airfoils, hull/board outlines, pods, cams) are real
   **editable sketch B-splines** via
   `freecad_sketch_helpers.add_param_spline_profile` — never a baked
   Python point list (a human couldn't edit that in FreeCAD). (§2.5, §8)
2. **Every dimension is a `Params` spreadsheet alias**, bound with
   `obj.setExpression("Prop", "Params.alias")`, and **every sketch ends up
   `FullyConstrained`**. A raw Python number on a feature property is inert
   and is a bug; an under-constrained sketch is a bug. Only literals
   allowed: the spreadsheet rows, Sketcher seed coords immediately replaced
   by an expression (`0` → `0.001`), and pure-Python loop counters. Editing
   the spreadsheet + Ctrl+Shift+R MUST regenerate the geometry. (§2.5, §4)
3. **Assemblies = `Assembly::AssemblyObject` root → named `App::Part`
   containers → `App::Link` instancing** for every repeated part
   (`ShowElement=False`, `ElementCount=N`, `PlacementList=[...]`). Never a
   flat list of root siblings; never a baked `Part::Compound` of N copies. (§2.5, §8.7)
4. **Sketches attach to datum planes, never named faces.** Chamfer/fillet
   edges are picked by **geometry** (Z-equality, normal), never `"Edge3"`. (§3, §7)
5. **After save, call `apply_default_visibility(doc, path, materials={...})`.**
   Materials come from the `materials.MATERIALS` registry — never raw RGB. (§2, §8.6)

> **The three PRIME DIRECTIVES** behind these rules — now machine-enforced
> by `agent_tools.py check` (`sketch_based`, `params_bound`,
> `solid_interference`, `--regen`): (1) parts built from a sketch with
> features; (2) every dimension tabulated + every sketch fully constrained
> + GUI-regenerable; (3) interference verified with REAL solid booleans
> (mating parts touch, never interpenetrate; nothing floats). A green
> `tip_promoted`/`visible_solids` with a RED directive is NOT done.


## 2. Use the tools — do not re-derive conventions
Prefer invoking these over reading the repo to rediscover patterns:

| Need | Use |
|---|---|
| Scaffold a new part | `python agent_tools.py new-part <name>` |
| Build a part | `python agent_tools.py build <name>` (runs `run_<name>.py`) |
| **Verify** (PASS/FAIL, machine-readable) | `python agent_tools.py check <name> [--json]` |
| Build + verify (+ render) | `python agent_tools.py make <name> [--render hero]` |
| Photoreal render | `python agent_tools.py render <name> --view hero` |
| Deep dump | `python agent_tools.py inspect <name> --bbox` |
| Big arrays (balls, vias) | `ball_array.build_ball_field(mode="link", ...)` (§8.7) |
| Small 1D arrays (caps, pads) | `pd_caps.build_pd_cap_rows(...)` — sets `body.Tip` (§8.10) |
| Reusable SMT bodies | `component_library` / library-grade parts (§16, §17) |
| Rect/circle sketch geometry | `freecad_sketch_helpers` (§8) |
| **Freeform profile (airfoil/outline/pod)** | `freecad_sketch_helpers.add_param_spline_profile` — editable + parametric spline (§8) |
| **Expression-bound placement / seat on a measured surface** | `freecad_sketch_helpers.bind_placement` / `seat_measured_body` — Params-bound placement in the recompute-safe order |
| **Mechanical interference (parts mate)** | `interference_audit.assert_clean(doc, bbox=False, solid=True, require_connected=True)` |
| Asset paths | `project_paths.input_path/output_path/render_path` (§19) |

## 3. Verification gate (do this BEFORE saying "done")
1. `python agent_tools.py check <name> --regen` must return `"ok": true`.
   It folds in the THREE PRIME DIRECTIVES plus the structural checks, and
   prints a **PRIME DIRECTIVES** roll-up (✓ / ~ waived / ✗):
   - `sketch_based` — every body is `Sketch → features` (Directive 1).
   - `params_bound` — every feature dim `setExpression`-bound + every
     sketch `FullyConstrained`; `regen_proof` (with `--regen`) perturbs a
     `Params` cell and confirms the solid MOVES (Directive 2).
   - `solid_interference` — real boolean: parts mate without
     interpenetration, nothing floats (Directive 3). Add
     **`--profile mechanical`** for a mating assembly (requires full
     connectivity; a floating part fails); `--profile pcb` for
     non-touching SMT layouts; `auto` (default) otherwise.
   - plus GuiDocument present, ≥1 visible top-level solid, `body.Tip`
     promoted, App::Link `EC == len(PlacementList)`, bbox overlap audit.
   (§11, §11.5, §11.6)
   A deliberate departure must be DECLARED, not silent: put
   `<!-- directive-exception: <check> -- <reason> -->` in the part README
   and `check` downgrades that one check to a printed **WAIVER** (visible,
   reason recorded). An *undeclared* red directive still fails the gate.
2. For anything patterned/placed, also eyeball
   `agent_tools.py inspect <name> --bbox`: a row of N at pitch P spans
   `(N-1)·P` on the **pattern axis**, and Z equals the part height — a
   cap row showing `Z[0,21]` is patterned up the Z axis and is wrong. (§11.5)
3. **Inside the builder, before the preview**, call
   `interference_audit.assert_clean(...)`:
   - mechanical assembly (parts mate): `bbox=False, solid=True,
     require_connected=True, allow_pairs=[<intended bonded joints>]`;
   - PCB-style board: `pcb_outline_face=..., edge_pad=...,
     skip_arrays=(...)`. A bbox-overlap count of 0 is NOT proof of
     non-interference. (§11.6)
4. Only then tell the user to `File → Close` + reopen (FreeCAD does not
   auto-refresh files changed on disk). (§2)

## 4. Hard-won gotchas (the ones that bite every time)
- DXF splines: always `periodic=False` (geometric closure ≠ periodic basis). (§6)
- LinearPattern `Direction` on an `App::Line` ref uses sub-element `[""]`,
  NOT `["H_Axis"]` — wrong token silently patterns along Z. Look up origin
  axes by **name prefix** (`X_Axis`), never numeric index. (§8.10, §3)
- Cross-doc expressions: save the new doc FIRST, and keep the referenced
  doc OPEN in the same process, or you get "Owner document not saved" / NaN. (§8.11)
- Source→world rotations: compose axis rotations (`Rz.multiply(Rx)`),
  never a raw 3×3 (a reflection silently mangles it). (§8.14b)
- Any in-place "refresh" save drops `GuiDocument.xml` + `DiffuseColor_*` —
  snapshot and re-inject those zip entries. (§8.14)
- Don't import Draft / `importDXF` / PySide headlessly — use `ezdxf` /
  pure `Part`. (§6)

## 5. When you genuinely need more
Load the matching skill, or read the named `AGENTS.md` section — not the
whole file. If stuck, run `agent_tools.py inspect <name>` FIRST; most
"FreeCAD shows nothing/wrong" bugs are visible there. (§15)

