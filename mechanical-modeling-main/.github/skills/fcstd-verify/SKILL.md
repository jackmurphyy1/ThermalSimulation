---
name: fcstd-verify
description: >
  Use to VERIFY a built FreeCAD model before declaring success or before
  asking the user to open it: the three PRIME DIRECTIVES (sketch-based
  features, all dimensions tabulated, real interference verification) plus
  structured PASS/FAIL checks, world-bbox placement sanity, PartDesign Tip
  promotion, and App::Link array consistency. Apply after every build.
---

# Skill: FreeCAD model verification

## When to apply
After ANY build or geometry change, and ALWAYS before telling the user
to open the file in FreeCAD. "It built without error" is not "it's
correct" — geometry can be the right shape in the wrong place, two parts
can occupy the same space, or a dimension can look bound but be inert.

## The PRIME DIRECTIVES (non-negotiable — the gate enforces them)
A 3D CAD model is NOT done until all three are machine-verified green:

1. **Built from a sketch with features added on.** Every part is a
   `PartDesign::Body` of `Sketch → Pad/Pocket/Revolution/Loft → Chamfer/
   Fillet`. No `Part.makeBox/Sphere/Cylinder` as a root feature. Even a
   freeform profile (airfoil, board outline, pod silhouette) is a real
   editable **sketch B-spline**, authored with
   `freecad_sketch_helpers.add_param_spline_profile` (exposes the poles +
   pins them to spreadsheet expressions → `FullyConstrained` AND
   GUI-draggable). A Python-computed, baked point list is a **bug** — a
   human could not edit it in FreeCAD.
   → check: `sketch_based`.
2. **Every dimension tabulated as a variable.** Each feature length /
   pocket depth / revolution angle / chamfer size / fillet radius / datum
   offset / non-zero body placement is `setExpression`-bound to a `Params`
   alias, and **every sketch is `FullyConstrained`**. Editing the
   spreadsheet + Ctrl+Shift+R must regenerate the geometry.
   → checks: `params_bound` (always) and `regen_proof` (`--regen`, the
   strongest proof — it perturbs a cell and confirms the solid moves).
3. **Interference + overhang verified with REAL solids.** Mating parts
   touch but must not interpenetrate; no part may float free. A
   bounding-box overlap count of 0 is **NOT sufficient** (bboxes of a
   wing and a fuselage always overlap even when the solids only touch).
   Use the boolean test.
   → check: `solid_interference`; and call `assert_clean(solid=True, ...)`
   inside the builder.

## The gate (in order)
1. **Structured check (the one-shot):**
   ```bash
   python agent_tools.py check <part> --json            # fast
   python agent_tools.py check <part> --regen           # + regeneration proof
   python agent_tools.py check <part> --regen --profile mechanical  # mating assembly
   ```
   Must return `"ok": true`. It folds in the three directives above PLUS:
   - `gui_visibility` — `GuiDocument.xml` present (else model opens hidden).
   - `visible_solids` — ≥1 visible top-level solid root.
   - `tip_promoted` — every `PartDesign::Body` renders its full Tip.
   - `link_arrays` — every `App::Link` has `ElementCount == len(PlacementList)`.
   - `interference` — cheap cross-array bbox/overhang (PCB-style layouts).
   It then prints a **PRIME DIRECTIVES** roll-up (✓ / ~ waived / ✗ violation)
   so the three directives are never buried in the per-check list.
   A non-zero exit code = failure; treat it like a Python exception.
   **`ok:true` WITHOUT the directive checks green is not "done".**

   **`--profile {auto,mechanical,pcb}`** controls Directive 3:
   - `mechanical` — parts MATE, so the solid check is always run and
     **connectivity is REQUIRED** (a `FLOATING` part fails). Use for a
     hydrofoil, bracket stack, gearbox, any "parts touch" assembly.
   - `pcb` — non-touching SMT parts are normal; only interpenetration is
     flagged (no connectivity requirement).
   - `auto` (default) — runs the solid check but skips it on >40 parts and
     does not require connectivity.

   **Declared exceptions (visible, never silent).** If a part genuinely
   cannot satisfy a directive, declare it in the part README
   (`projects/<part>/README.md`) or a `DIRECTIVE_EXCEPTIONS.md` sidecar:
   ```
   <!-- directive-exception: solid_interference -- rudder ships loose by design -->
   ```
   `check` reads the marker, downgrades that ONE check from FAIL to a
   printed **WAIVER** carrying the reason (so the gate can still go green),
   and surfaces it in the PRIME DIRECTIVES block as `~ WAIVED`. An
   *undeclared* red directive still fails — an exception can never hide in
   a silent code comment.

2. **Placement eyeball (anything patterned/placed):**
   ```bash
   python agent_tools.py inspect <part> --bbox --filter <Prefix>
   ```
   For a row of N at pitch P: the **pattern-axis** span is `(N-1)·P`; the
   perpendicular axis = the part footprint; Z = the part height. A
   0.5 mm-tall cap row printing `Z[0,21]` is patterned up Z — wrong axis.

3. **Interference in the builder (authoritative):**
   ```python
   from interference_audit import assert_clean
   # Mechanical assembly (parts mate) -- REAL solid booleans + connectivity:
   assert_clean(doc, bbox=False, solid=True, require_connected=True,
                connect_tol=2.0, label="<Builder>", raise_on_issue=True,
                allow_pairs=[("PartA", "PartB")])   # intended bonded joints
   # PCB-style board (non-touching SMT) -- bbox + outline overhang:
   assert_clean(doc, pcb_outline_face=geom["outline_face"], edge_pad=1.0,
                raise_on_issue=True, label="<Builder>",
                skip_arrays=("PCB", "GoldFingers", "MountingHolePads"))
   ```
   Call it between `apply_default_visibility(...)` and the preview.

## Reading failures
- `sketch_based` fail → a body has no sketch (raw primitive). Re-author it
  as `Sketch → Pad`; for freeform curves use `add_param_spline_profile`.
- `params_bound` fail → list of `Obj.Prop` that are unbound or
  `Sk_*(under-constrained)`. `setExpression` the property; fully constrain
  the sketch (pole-pin freeform splines via `add_param_spline_profile`).
- `regen_proof` fail → a dimension is bound "on paper" but inert/baked.
- `solid_interference` `SOLID-OVERLAP A <-> B` → parts interpenetrate;
  seat them tangent or move one. `FLOATING X` → a part is disconnected.
- `tip_promoted` fail → `body.Tip = <last feature>` then recompute (§8.10).
- `link_arrays` EC=0 → assign `PlacementList` first OR re-set
  `ElementCount` after; recompute (§8.7).
- `gui_visibility` fail → builder forgot `apply_default_visibility` (§2).

## Reference
AGENTS.md §2.5 (design philosophy / directives), §11 (workflow), §11.5
(placement), §11.6 (interference), §12 (inspector). Helper:
`freecad_sketch_helpers.add_param_spline_profile`.


