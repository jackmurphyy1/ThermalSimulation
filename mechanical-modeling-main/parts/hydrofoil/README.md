# Hydrofoil Surfboard

A complete, physically-laid-out **surf hydrofoil** (a.k.a. "foilboard") built
as a parametric FreeCAD assembly. Every part a rider would see is modelled:
the short stubby board, the EVA traction pad, the mounting baseplate, the
mast, the slim fuselage pod, the high-aspect front (lifting) wing, the rear
(stabiliser) wing, and the fastener hardware.

![isometric](renders/Hydrofoil_iso.png)

## Build & verify

```bash
~/.venvs/freecad-parametric-3.11/bin/python run_hydrofoil.py            # build + preview PNG
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py check hydrofoil --regen --profile mechanical   # PASS/FAIL directive gate
```

Output: `projects/hydrofoil/output/Hydrofoil.FCStd`
(then in FreeCAD: **File → Close**, **File → Open** — FreeCAD does not
auto-refresh files changed on disk).

Run flags: `--no-preview`, `--keep-open`, `--output PATH`, plus the shared
`--render [VIEW]` photoreal-Blender family.

## What's in the model

| Part | How it's built | Material |
|---|---|---|
| `Board` | 3-section ruled loft (tucked hull → full rail apex → wide deck) of a **short modern foilboard** outline: blunt round nose, near-parallel rails, wide round-squash tail | white epoxy |
| `DeckPad` | filleted pad **fitted to the measured deck** (never overhangs the rails) | EVA foam (dark grey) |
| `MastPlate` | filleted baseplate, tangent under the board bottom | anodized aluminium |
| `Mast` | thin constant-NACA airfoil strut (Pad), hangs to −mast_height | carbon fibre |
| `Fuselage` | **slim needle pod** — streamlined body of **revolution**, seated tangent to the mast crown | anodized aluminium |
| `FrontWing` | 3-section ruled loft of cambered NACA sections — **high aspect (~10)**, thin, swept, tapered | carbon fibre |
| `RearWing` | small, thin, swept symmetric ruled-loft stabiliser | carbon fibre |
| `MountBolts` (×4) | `App::Link` array — board ↔ plate fasteners | stainless |
| `FuseBolts` (×2) | `App::Link` array — mast ↔ fuselage fasteners | stainless |
| `WingScrews` (×4) | `App::Link` array — wing ↔ fuselage fasteners | stainless |

Hierarchy: `Hydrofoil_Assembly` (Assembly root) → `Board_Group`,
`Foil_Assembly`, `Fasteners`, `Prototypes` (hidden) — all `App::Part`
containers.

## Coordinate frame & stack-up

* **X** = span (left/right), **Y** = fore/aft (+Y = nose), **Z** = up.
* Board bottom sits at **Z = 0**; deck top at Z = 115 mm.
* Board plan: ~560 mm wide × ~1.29 m long (stubby ≈ 2.3 : 1) — a short
  foilboard, not a long pointy surfboard.
* Mast hangs from Z = 0 down to Z = −760 mm; the slim pod is seated tangent
  just below it; the wings sit ~1 mm under the pod. Total height ≈ 930 mm.

Every interface mates **face-to-face (tangent)** and every fastener head is
**flush-seated** — so the geometry is honest *and* the cross-array
interference auditor stays clean (verified: 0 overlaps).

## Parametric — edit in the GUI

Every dimension lives in the `Params` spreadsheet and is bound with
`setExpression`, so you can change a value and press **Ctrl+Shift+R** to
regenerate. Key knobs for the "optimise the shape" phase:

* **Front wing**: `front_span`, `front_root_chord`, `front_tip_chord`,
  `front_sweep`, `foil_front_camber`, `foil_front_thick`.
* **Rear wing**: `rear_span`, `rear_root_chord`, `rear_tip_chord`,
  `rear_sweep`, `foil_rear_thick`.
* **Mast / fuselage**: `mast_height`, `mast_chord`, `foil_mast_thick`,
  `fuse_radius`, `fuse_front`, `fuse_rear`.
* **Board**: `board_len`, `board_width`, `board_thick`, `board_tail_w`,
  `board_nose_w`.

## Design notes (for the next iteration)

* **Airfoils** are generated as NACA 4-digit profiles from the camber /
  thickness / chord Params — the surface we expect to optimise. The
  wings/board use **ruled** lofts so the solid keeps the true section
  dimensions (a smooth loft bulges ~30–50% past the profiles). Moving to a
  smooth, higher-section-count loft is a natural refinement once the
  planform is locked.
* **Wing placement** is a *derived assembly position*: the wing is built
  at identity, its top is measured, and `freecad_sketch_helpers.
  seat_measured_body` records the resulting chord-line Z in `Params`
  (`front_z` / `rear_z`) and binds `Placement.Base.z` to it in the
  recompute-safe order. So the placement is fully expression-bound *and*
  honours the as-built (lofted) pod underside — editing the spreadsheet
  still regenerates the layout. The optimisable wing dimensions drive the
  geometry on every rebuild.
* **Pod seating** uses the same `seat_measured_body` helper: the slim pod is
  built at identity, then seated so its measured crown is tangent to the
  mast bottom (`fuse_axis_z` is derived + recorded). This removed the old
  fragile reliance on B-spline radius overshoot to bridge the pod↔mast gap.
* **Deck pad fit + containment check.** The solid-interference directive
  proves parts don't interpenetrate or float, but it does NOT prove the
  traction pad stays within the deck footprint — so the pad earlier
  *overhung the rails* while the gate was green. The builder now (a) FITS
  the pad to the measured deck face (`_fit_deckpad_to_board`, with rail/end
  margins, written back to `Params`) and (b) VERIFIES containment by
  sampling the pad's whole footprint perimeter against the real deck face
  (`_assert_pad_on_board`) — the build aborts on any off-deck sample. The
  overhang is now caught geometrically, not assumed.
* The fasteners are modelled as flush socket-head **heads** (the visible
  hardware); add full threaded shanks if a section/exploded view is needed.

## Directive compliance

This part satisfies all three PRIME DIRECTIVES with **no waivers** — it is
verified, not asserted:

```bash
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py check hydrofoil --regen --profile mechanical
```

The three directives cover sketch-based features, Params-bound +
GUI-regenerable dimensions, and real solid interference (no interpenetration,
nothing floating). They are necessary but **not sufficient** for "looks
right": the deck-pad-on-deck containment check above is a part-specific
geometric verification layered on top, added precisely because the pad once
overhung the rails while all three directives were green.

> If a future variant ever needs a declared exception (e.g. a part that
> ships loose), add a marker the tool reads, e.g.
> `<!-- directive-exception: <CHECK> -- <reason> -->` (with `<CHECK>` one of
> `solid_interference` / `params_bound` / `regen_proof` / …), and `check`
> downgrades that one directive to a visible WAIVER instead of a silent
> failure.

## Status

✅ Built and verified — `agent_tools.py check hydrofoil --regen --profile
mechanical` → all checks PASS and all THREE PRIME DIRECTIVES green
(`sketch_based`, `params_bound` + `regen_proof`, `solid_interference` with
connectivity required), plus GUI visibility, 10 visible top-level solids,
Tips promoted, and consistent link arrays.

