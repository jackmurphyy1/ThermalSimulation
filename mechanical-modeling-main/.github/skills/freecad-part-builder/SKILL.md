---
name: freecad-part-builder
description: >
  Use when the user asks to CREATE or MODIFY a 3D part/assembly in
  FreeCAD (a package, board, connector, socket, capacitor, etc.).
  Covers the canonical Sketch→Pad→Dress→Assemble recipe, Params-driven
  dimensions, App::Link instancing, and the assembly hierarchy contract.
  Do NOT use for rendering (see blender-render) or pure verification
  (see fcstd-verify).
---

# Skill: FreeCAD part builder

## When to apply
The user wants a new part/assembly authored, or an existing
`build_<part>.py` changed. Anything that produces or edits `.FCStd`
geometry.

## The recipe (always)
1. **Scaffold** if it's a new part:
   `python agent_tools.py new-part <name> --description "<title>"`
   This creates `projects/<name>/` (inputs/output/renders + README +
   RENDER_BRIEF) and a runnable `build_<name>.py` / `run_<name>.py`
   skeleton already following every rule below. Edit the skeleton; do
   not start from a blank file.
2. **Spreadsheet first.** Put EVERY dimension in the `Params` sheet via
   the `P(alias, value, desc)` helper. Derived values use `=expr`.
3. **One `PartDesign::Body` per physical sub-solid.** Sketch on a datum
   plane (look up `XY_Plane` by **name prefix**), build geometry with
   `freecad_sketch_helpers.add_rect_centered_sketch` /
   `add_circle_with_expr`, `Pad`/`Pocket` with `setExpression("Length", …)`.
   For a **freeform profile** (airfoil, hull/board outline, streamlined
   pod, cam, organic curve) NEVER bake a Python point list into the
   sketch — use
   `add_param_spline_profile(sketch, seed_points, pole_expr)`. It adds the
   B-spline, **exposes its poles as draggable construction geometry**, and
   pins each pole to a `Params` expression, so the sketch comes out
   `FullyConstrained` AND fully GUI-editable (drag a pole OR change a
   cell). A baked spline is a directive violation (`sketch_based` /
   `params_bound` will fail).
4. **Dress up** with Chamfer/Fillet whose edges are selected by GEOMETRY
   (Z-equality, shared XY, normal direction) — never `"Edge3"`. Promote
   `body.Tip` to the last feature.
5. **Assemble**: `Assembly::AssemblyObject` root → named `App::Part`
   containers (`Bare_PCB`, `Big_Chips`, `SMT_Top`, …) → `App::Link`
   arrays for repeats. Use `ball_array.build_ball_field(mode="link")`
   for 100s/1000s of identical solids and `pd_caps.build_pd_cap_rows`
   for small 1D rows. **Placements are Params too** — never
   `obj.Placement.Base = Vector(literals)`. Bind each axis with
   `freecad_sketch_helpers.bind_placement(obj, ss, {"z": "Params.alias"})`;
   for a part seated against a *measured* surface (a wing on a lofted pod,
   a lid on a measured boss) use `seat_measured_body(...)` — it measures the
   built solid, records the derived offset in `Params`, and binds in the
   recompute-safe order (avoiding the datum/tip-plane race a naive bind
   trips).
6. **Mechanical interference gate (before save):** call
   `interference_audit.assert_clean(doc, bbox=False, solid=True,
   require_connected=True, label="<Part>", raise_on_issue=True)` for any
   assembly whose parts mate (real solid booleans + floating-part check).
   For PCB-style boards use the bbox + outline form (see fcstd-verify).
7. **Save + visibility**: `doc.saveAs(path)` then
   `apply_default_visibility(doc, path, materials={Name: MATERIALS[key]})`.

## The three PRIME DIRECTIVES — Definition of Done
The model is NOT done until `agent_tools.py check <name> --regen` shows
ALL of these green (they are real checks, not advice):
- **`sketch_based`** — every body is `Sketch → features` (Directive 1).
- **`params_bound`** — every dimension is `setExpression`-bound and every
  sketch is `FullyConstrained`; `regen_proof` confirms editing a cell
  moves the solid (Directive 2).
- **`solid_interference`** — real boolean check: parts mate without
  interpenetration, nothing floats (Directive 3).
A green `tip_promoted`/`link_arrays`/`visible_solids` with a RED directive
check is **not done**. If a freeform profile genuinely cannot be made
parametric (or a part legitimately can't satisfy a directive), declare it
in the part README with a marker the tool reads —
`<!-- directive-exception: <check_name> -- <reason> -->` — which `check`
downgrades to a visible WAIVER. Never a silent baked-points shortcut.

## Hard constraints (violations are bugs)
- No `Part.makeBox/Sphere/Cylinder` added directly as a root
  `Part::Feature`. Author a Body, or use a `component_library` factory
  and instance it with `App::Link`.
- No numeric literal on a feature property — always `setExpression`.
- No baked/computed point list dumped into a sketch — use
  `add_param_spline_profile` so the curve is editable + parametric.
- No flat list of root siblings; no baked `Part::Compound` of N copies.
- Imported BReps: re-orient so Z = thickness and ASSERT it; rebuild arcs
  from 3 points. (AGENTS.md §2.6, §8.5)

## Logos / engravings
Import vector logos with **`svg_logo`** (preferred) or `dxf_logo` — both
pure-Python, never `importSVG`/`importDXF` (they pull PySide2). **Prefer
SVG**: a DXF stores filled glyphs as `HATCH` (which `dxf_logo` skips), so
glyph counters (A/D/R/O holes) are lost and letters fill solid. Tell the
user to export text→outlines; `svg_logo.load_svg_logo()` then gives
`["filled"]` (solid glyph faces, holes cut) and `["stroked"]` (outline
ribbons) — respect which the file declares. When stamping onto a lid/cover,
size to the **flat-top envelope** and run a recess-aware overhang check, not
a bbox check. (AGENTS.md §6)

## Finish
Run the verification gate (see the `fcstd-verify` skill / constitution §3):
`python agent_tools.py check <name> --regen` must be `"ok": true` — with
`sketch_based`, `params_bound`, `regen_proof`, and `solid_interference`
all green — before you tell the user it's done.

## Reference (load on demand, do not memorise)
AGENTS.md §2.5 (philosophy), §3 (PartDesign + datums), §4 (Params),
§7 (edge selection), §8.7 (App::Link arrays), §8.10 (cap rows),
§16/§17 (component library / library-grade parts).

