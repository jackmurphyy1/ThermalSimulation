# Render brief — Oriole GPU HyperCard

Photoreal render of `library/parts/Oriole_GPU_Hypercard.FCStd` (an AMD
GPU "HyperCard" in its enclosure/shroud, PCIe card-edge protruding).

> **NOTE — canonical project folder:** this is `projects/oriole_gpu_hypercard/`.
> The older `projects/gpu_hypercard/` folder is **deprecated**; all Oriole
> renders go here.

## Render log
- **2026-06-15c — NO-COVER hero v3: package-placement bug + realistic RDIMM
  (current).** User caught a REAL bug v2 missed: in the rendered `.blend` the
  MI350 (GPU) and VSVJ1760 (FPGA) were both **collapsed onto the board origin
  `(-76.7,-25.8)` and overlapping**, even though the FCStd had them placed
  correctly. Root cause: the prep read each package's child `App::Link`s
  (`MI350_pkg__Substrate`, …) whose `.Shape` is in the **LinkGroup-LOCAL** frame
  — `obj.Shape` bakes an object's own + descendant placements but NOT its
  ancestors'. The `MI350_pkg` / `VSVJ1760_pkg` LinkGroups carry the real
  on-board placements (`(125.9,26.7,1.54)` / `(54.1,18.7,1.54)`), so dropping
  them sent both packages to the group origin. (The v2 bbox "looked plausible"
  only because it was never compared to the ground-truth `Board_Big_Chips`
  world bbox `X[-42.6,84.9]`.) **Fix:** `_place(shape, parent_world_plc, offset)`
  re-applies the parent container's accumulated world placement before the mount
  offset; verified `Pkg_Substrate` now spans `X[-42.6,84.9]` = ground truth, with
  MI350 on +X and VSVJ1760 on −X, no overlap. The group `Z=1.54` already seats
  them, so the v2 manual seating lift was removed.
  - The same placement rule enabled splitting the **DDR5 RDIMM** (was one flat
    monolithic mesh → "no RDIMM in the world looks like this"). `_collect_rdimm`
    descends each `DDR5_RDIMM_*` App::Link (re-applying its upright placement)
    into realistic groups: **black PCB** (`pcb_black`), **gold edge fingers**
    (`gold_plating`, the signature feature — 576 pads), **dark DRAM** rows
    (`dram_black`), **tan MLCC caps** (`mlcc_ceramic`), **RCD/SPD/TS ICs**
    (`ic_epoxy_black`); sockets stay `matte_black`. (`C0201_/C0402_` aggregator
    `DocumentObjectGroup`s are skipped to avoid double-counting.) Verified in the
    `.blend`: DDR_PCB base 0.022, DDR_GoldFingers 0.95/0.78/0.30 at the bottom
    edge, DDR_DRAM 0.10, DDR_Caps 0.45/0.32/0.20 — distinct, not one grey blob.
  - Method note for future agents: when extracting a sub-part from a nested
    `App::Part`/`App::LinkGroup`/`App::Link` tree, you MUST re-apply every
    ancestor container's placement (`parent_world_plc.multiply(shape.Placement)`),
    and you MUST validate the result against a ground-truth lumped wrapper bbox —
    a "reasonable-looking" bbox is NOT proof of correct placement.
  Output (overwrites v2): 4K (3840×2400) TRANSPARENT
  `renders/Oriole_GPU_Hypercard_nocover_hero.png` (+ `.blend`). Verified:
  transparent corners; no green; mean 0.28 / p90 0.51; blown 1.5 %; gold 0.031,
  silver 0.100. Reproduce:
  ```bash
  ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py \
      --samples 256 --width 3840 --height 2400
  ```
- **2026-06-15b — NO-COVER hero v2: flat-on-bottom-cover + corrected materials
  (superseded).** User feedback on v1: (a) the MI350/VSVJ1760 packages looked
  missing/mislocated, (b) the GPU substrate must NOT be green and the bare
  silicon must read very dark grey, (c) the DDR5 sockets + RDIMM PCB + DRAM
  must all be black, (d) re-orient the part to lie FLAT on its bottom cover.
  Fixes (same files: `prep_oriole_nocover_render.py` / `run_oriole_nocover_render.py`
  / `materials.py`):
  1. **Flat orientation + top-down camera.** The packages were never actually
     mislocated — the v1 LOW standing-card camera saw the flat, board-seated
     MI350/VSVJ1760 edge-on, occluded behind the DDR DIMMs/SMT that jut ~33 mm
     toward the lens, so they read as "missing / at origin". v2 keeps the model
     in its NATIVE pose (lying FLAT on the bottom cover, board face up;
     `ORIENT_ROT = identity`, `$ORIOLE_NOCOVER_STAND=1` restores the standing
     pose) and shoots it from a top-down 3/4 `iso` camera, which looks down into
     the open chassis and reveals the seated packages. (They remain outlined by
     their bright nickel stiffener rings + tan decoupling-cap rings.)
  2. **GPU package materials.** New registry materials: `gpu_substrate_dark`
     (near-black dark charcoal organic substrate, NOT green) for the MI350 +
     VSVJ1760 substrate, and `gpu_silicon_dark` (very dark grey, low-metallic so
     it stays dark under the studio instead of mirroring to light grey) for the
     bare dies (XCDs / IOD / VSVJ die). Stiffener rings stay `nickel_steel`.
  3. **DDR5 all black.** The `DDR_RAM` group is split by name into
     `DDR_Sockets` (DDR5_Socket_* -> `matte_black`, black connector plastic) and
     `DDR_Modules` (DDR5_RDIMM_* -> `ic_epoxy_black`, black RDIMM PCB + black
     DRAM chips). No more green memory.
  4. **Exposure re-balanced for a DARK board.** With the cover-side bright metal
     mostly out of a top-down frame and the board now predominantly black
     (black PCB/DDR, dark substrate/silicon), the v1 trim was too dim. The rig
     is brightened (key ×1.55, fill ×2.6, reflector 7.5, sun 3.6); black diffuse
     can't be lifted further without blowing the metals, so the look is a moody
     dark-board hero where components pop via the nickel rings, ENIG gold
     fingers, and tan MLCC caps. Verified: transparent corners α=0; no green
     (greenish 0.000); luminance mean 0.29 / p90 0.50; blown 2.9 %, crushed 1.2 %.
  Output (overwrites v1): 4K (3840×2400) TRANSPARENT
  `renders/Oriole_GPU_Hypercard_nocover_hero.png` (+ reusable `.blend`).
  *NB: the dark substrate (~0.05) now sits close to the black PCB; the packages
  are distinguished by their nickel rings + relief. Say the word to nudge the
  substrate lighter or keep VSVJ1760's substrate green.* Reproduce:
  ```bash
  ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py \
      --samples 256 --width 3840 --height 2400
  ```
- **2026-06-15 — NO-COVER hero: the populated board EXPOSED (superseded).** New
  deliverable from the new input `inputs/OrioleGPUHyperCard_nocover.FCStd` (the
  enclosure with the TOP COVER removed), rendered with the SAME studio
  camera/lighting that produced `renders/Oriole_GPU_Hypercard_hero.blend`.
  Output: 4K (3840×2400) TRANSPARENT PNG
  `renders/Oriole_GPU_Hypercard_nocover_hero.png` (+ reusable `.blend`).
  New pipeline (kept separate from the with-cover `prep/run_oriole_render.py`):
  `prep_oriole_nocover_render.py` + `run_oriole_nocover_render.py`.
  1. **Source = the MODELING copy** `models/oriole_gpu_hypercard/
     OrioleGPUHyperCard_nocover.FCStd`, NOT the `inputs/` copy. The board is
     mounted as four cross-doc `App::Link`s (`Board_Bare_PCB/Big_Chips/SMT_Top/
     DDR_RAM`) into the sibling `_GPU_HyperCard_board.FCStd`; those links only
     RESOLVE next to that sibling (the `inputs/` copy is isolated → links BROKEN
     / board empty). Override via `$ORIOLE_NOCOVER_SRC`.
  2. **Materials for the now-exposed board** (the cover + its etched logos are
     gone). The prep descends the board doc and buckets leaf groups (translated
     into the enclosure world frame by the link mount offset) into ~19 named
     material groups: PCB `pcb_black`; PCIe fingers `gold_plating`; MI350 +
     VSVJ1760 packages split into substrate `solder_mask_green` / stiffener ring
     `nickel_steel` / dies `silicon_die` / decoupling caps `mlcc_ceramic`;
     top-side SMT cloud split into caps `mlcc_ceramic`, ICs + power
     `ic_epoxy_black`, inductors `inductor_ferrite`, crystals `tin_lead`,
     tantalum `tantalum_polymer`; standing DDR5 DIMMs `solder_mask_green`;
     enclosure tray `brushed_black_hero`, faceplate + OSFP cage `nickel_steel`,
     OSFP connectors `ic_epoxy_black`, screws `nickel_matte` / `matte_black`.
     The occluded under-package BGA balls are SKIPPED (hidden between substrate
     and PCB) to save ~7.7k spheres of tessellation.
  3. **Big-chips seating fix (render-prep, non-destructive).** The LOADED board
     seats the MI350 + VSVJ1760 packages at the PCB BOTTOM plane (the
     "Board_Big_Chips … lumped; refine later" artifact), so they sit BEHIND the
     PCB front face and are occluded from the hero camera. `SEAT_BIG_CHIPS`
     (default on; `ORIOLE_NOCOVER_SEAT_CHIPS=0` to disable) lifts the `Pkg_*`
     groups +1.54 mm so they sit proud of the board like real packages. The
     canonical model is untouched — the loaded board still needs the big chips
     re-seated on the TOP side upstream.
  4. **Camera = IDENTICAL to the reference hero** (verified by diffing the saved
     `.blend`s): `loc=(-752,-1062,84)`, `rot=(85.9,0,-34.6)`, `lens=115 mm`,
     `hero_blue` low 3/4, yaw −8, `film_transparent`, Standard view transform.
     The 4-light studio rig is the same; ONLY the broad Key (×0.45) + sun
     (4.5→2.6) are eased, because the reference faced a light-ABSORBING black
     COVER whereas the cover-off scene now exposes bright nickel/silver metal
     (faceplate, cage, rings) that the un-eased rig blew out (~12% → 2.6% blown).
  5. **Verified** (headless, no GUI): transparent corners α=0; coverage ~26 %;
     part luminance mean 0.37 / p50 0.25 / p90 0.81; blown 2.6 %, crushed 0.5 %;
     green substrate/DDR + gold fingers + silver metal all present.
  *Tunables: `run_oriole_nocover_render.py` (`BLUE_*` lighting, `--samples`,
  `--width/height`, `--draft`, `--timeout`); `prep_oriole_nocover_render.py`
  (`GROUP_MATERIAL`, `SEAT_BIG_CHIPS`, `_classify_smt`, `_pkg_group`).*
  Reproduce:
  ```bash
  ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py \
      --samples 256 --width 3840 --height 2400
  ```
- **2026-06-13 — NEW model (logos/screws/EMI built in) + shiny-black cover +
  no-shadow + oblique view (current).** Source is now the OrioleHypercard2.0
  family: `prep_oriole_render._resolve_src()` prefers the LOADED model
  `models/oriole_gpu_hypercard/OrioleGPUHyperCard_loaded.FCStd` (enclosure +
  populated board), falling back to `inputs/OrioleHypercard2.0.FCStd`; override
  with `$ORIOLE_RENDER_SRC`. **For the hero we render from the INPUTS model**
  (`ORIOLE_RENDER_SRC=inputs/OrioleHypercard2.0.FCStd`) because the loaded model
  currently LUMPS the PCIe gold fingers into the black PCB ("refine later"),
  which the hero needs gold. Five changes vs the prior hero:
  1. **Logos/marks/shelf are ETCHED into the new model's cover** (no SVG build).
     The cover is one solid w/ one material, so the prep EXTRACTS the recess
     floor faces by depth+region and caps them as coloured inlay objects
     (`_caps_from_faces`): AMD silver, Oriole orange, PRISM black, silver shelf.
     Screws split by Z: `FaceplateScrews` = `nickel_matte` (faceplate hue, less
     shiny), `BottomScrews` = `matte_black`. The cage (`nickel_steel`) now
     includes the EMI fingers. Gold fingers shown via the low camera.
  2. **Cover = SHINY BLACK + bump INDENTATIONS, not roughness streaks.** Per the
     user: "baseline perfect black and shiny, then the brush makes indentations
     that catch the light -- otherwise it's a dull grey with darker lines."
     `brushed_black_hero` is now a glossy near-mirror black (roughness ~0.09);
     `_add_brushed_grain` drives ONLY a BUMP (a steep ramp sharpens the irregular
     two-noise grain into crisp grooves), NO roughness modulation. The grooves
     glint as bright wavy brush lines in the lit sheen; flat areas stay black.
  3. **Black cover needs a DARK rig.** A shiny-black mirror reflects any bright
     light as grey, so the world is dim (0.11) and the Key/Fill/Rim area lights
     are dim; a CONCENTRATED graded `ReflectorCard` (size ~2.4 R) makes the sheen
     band + groove glints, a small `FrontSoftbox` lifts the silver, and a small
     `MarkLight` on the +X edge lights the Oriole/PRISM marks (else they go
     black). The base-colour gap keeps the silver bright while the cover is black.
  4. **NO baked shadow.** Blender can't give PowerPoint's parametric drop shadow
     (blur/offset/opacity); per the user the clear/blue presets now set
     `want_floor=False` -> a clean cutout, shadow added in post.
  5. **Oblique 3/4 view** (`BLUE_YAW = -8`) so the light catches the ENGRAVED
     logo SIDES (the user's chosen rotation); the AMD mark reads bright silver.
  *Tunables: `run_oriole_render.py` (`BLUE_YAW`, `BLUE_REFLECTOR_STRENGTH`);
  `materials.py` (`brushed_black_hero` gloss, `engraved_orange` darkness,
  `nickel_matte`); `blender_render_job.py` (`_add_brushed_grain` bump `strength`,
  `_build_studio_lighting` ReflectorCard/FrontSoftbox/MarkLight + dim area
  lights, the clear/blue `want_floor=False`); `prep_oriole_render.py`
  (`_resolve_src`, `_caps_from_faces`, `ETCH_*`, `SCREW_Z_SPLIT`).*
- **2026-06-13 — MI350P-match hero on a TRANSPARENT background (superseded).**
  Default is now `--background clear`: `run_oriole_render.py` →
  `renders/Oriole_GPU_Hypercard_hero.png` (+ a reusable `.blend`), a BRIGHT
  studio card matching the AMD MI350P product shot, on a TRANSPARENT background
  (drop on any slide — like the old hero_white, but the full studio look).
  `--background blue` renders the identical card over a solid azure backdrop;
  `--background all` does clear+blue+white+black. The moody black/white presets
  read flat/dark — this uses a dedicated bright studio path:
  1. **Studio rig** (`blender_render_job._build_studio_lighting`, via
     `lighting="studio"`): a bright GRADED reflector (the cover sheen sweep) + a
     small camera-invisible FRONTAL softbox (lifts the silver) + big soft key +
     broad fill + a crisp sun (chrome glint, the logo-engraving shadow, the
     contact shadow). A DIM world (strength 0.24) keeps the glossy black cover
     dark so it doesn't wash to grey.
  2. **"clear"/"blue" preset** (`blender_render_job` main): transparent film +
     shadow-catcher floor; `blue` composites over a solid azure, `clear` leaves
     it transparent. **Standard** view transform (AgX greyed the black cover +
     desaturated the blue). Blender-5.0 compositor bug fixed:
     `_setup_backdrop_composite` wires AlphaOver by socket NAME
     (`Background/Foreground`) — 5.0 reordered them, the old index code fed the
     render into *Factor* → grey background.
  3. **Materials** (the user's spec, via `BLUE_MATERIAL_MAP`): cover =
     `brushed_black_hero` — a GLOSSY TRUE-black metal (base ~0.05, roughness
     ~0.14): "black reflective otherwise; the matte look comes ONLY from the
     brush streaks". AMD wordmark + step-trim + PRISM shelf = `chrome_bright`
     (high-reflectivity silver). `Oriole` = `engraved_orange`, now a DEEP burnt
     orange (~#4d1805). The base-colour gap (black 0.05 vs silver 0.9) — not a
     dim world — separates cover from silver under the same light.
  4. **Brushed streaks** (`_add_brushed_grain`): the grain was INVISIBLE — its
     noise Mapping scale `(0.18, 55, 55)` runs on TexCoord *Object* coords that
     are in MM, so it oscillated every ~1/55 mm and averaged to smooth grey.
     Fixed + tuned to the user's "finer, longer, deeper": scale `(0.008, 1.0,
     1.1)` (near-constant along the length, ~1 mm period across), wide
     gloss→matte ramp, bump 0.20.
  5. **AMD wordmark is ENGRAVED** (`_engrave_and_inlay`, depth 0.55 / **lip
     0.26**): the user wants the light to catch the INDENTATION so it reads
     engraved. The bright silver inlay reflects the softbox; the tall recess
     wall (the lip is the lever) + a LOWERED, tight `KeySun` (`sun_energy` 4.5,
     grazing) throw a clean edge-shadow that frames each glyph. (`_build_proud_
     logo` / `LOGO_PROUD` remain as a raised alternative.) Oriole (orange-on-
     black) + PRISM 6.4Tbps (black-on-silver shelf) stay engraved per the brief.
  6. **Camera shows the GOLD FINGERS.** The `GoldFingers` sit at the card BACK
     (Y≈35) and BELOW the shroud (Z≈−60), so a from-above hero occludes them.
     The `hero_blue` view was LOWERED to `(-0.5, -1.0, 0.08)` (near eye-level) +
     115 mm lens, so the PCIe edge connector reads along the bottom like the
     MI350P shot.
  7. **Higher res + realism**: final `--samples 400`, **3840×2400**,
     `--lin-defl 0.018` (smoother curves). Defaults bumped to 2560×1600 / 384.
  *Tunables: `run_oriole_render.py` (`BLUE_*` studio params, `BLUE_MATERIAL_MAP`,
  `--background`/`--view`); `materials.py` (`brushed_black_hero`, `chrome_bright`,
  `engraved_orange`); `blender_render_job.py` (`_build_studio_lighting`,
  `clear`/`blue` preset, `_add_brushed_grain`, `_setup_backdrop_composite`,
  `_VIEW_DIRS["hero_blue"]`, `view_transform`); `prep_oriole_render.py`
  (`ENGRAVE_DEPTH`/`ENGRAVE_LIP`).*
- **2026-06-13 — FLAT metal cover fixed: shape it with REFLECTORS, not lamps
  (current).** The top cover read as one flat colour and the Fill "over-lit the
  top". Root cause: the lid is `brushed_black_aluminum` -- a METAL
  (`metallic=1.0`, roughness 0.38). Metal has almost no diffuse response, so a
  lamp shining on it cannot paint a bright pool; the cover shows the REFLECTION
  of whatever faces it. The old rig's big frontal **Fill** area light (size
  ~518 mm, dead in front of the cover) was mirrored as one uniform bright patch
  = the flat wash. (Confirmed by probing the saved `.blend`: its lights were
  `Fill/Key/KeySun/Rim` -- a previous "Softbox/KeySpot" code edit had NEVER been
  rendered.) Fix -- shape the metal like a STUDIO product shot, in
  `blender_render_job._build_lighting` (standing-card branch):
  1. **`ReflectorCard`** -- a big CAMERA-INVISIBLE emissive plane graded
     bright->dim across its face, parked +X / upper-front in the cover's
     reflection path. The cover mirrors it as a smooth diagonal bright->dark
     SWEEP. Camera-invisible (Cycles `visible_camera=False`) so it shapes the
     metal but never shows in frame.
  2. **`DarkFlag`** -- a big camera-invisible BLACK plane on the -X / lower
     front. The cover mirrors it as the DARK end of the sweep -- essential on
     the WHITE background, where the cover would otherwise mirror the bright
     world uniformly and go flat again.
  3. **Fill is now genuinely DIM + SMALL** (`e*0.05`, size 1.2 R, parked
     low-left aimed at the components) so it lifts component shadow without
     flooding the cover. The flat-washing frontal Fill is gone.
  4. **Key (small) + KeySun** retained only for crisp GLINTS on the polished
     silver AMD logo / step trim (lamps do glints well on metal; they can't
     shape the flat panel).
  New lever: **`ORIOLE_REFLECTOR_STRENGTH`** (`run_oriole_render.py`, forwarded
  via `render_blender(reflector_strength=...)` -> `cfg["reflector_strength"]`)
  sets the cover's brightness -- UP for brighter, DOWN for moodier; works the
  same on white OR black because the card is reflected directly, independent of
  the world. Verified by a **cover-only** alpha-masked render (other parts
  hidden, so the metric isn't polluted by the bright silver logo):
  | metric (cover only) | OLD flat | now (black bg) | now (white bg) |
  |---|---|---|---|
  | contrast (std/mean) | ~0 (flat) | **0.55** | **0.33** |
  | left/right ratio    | ~1.0      | **2.10** | **1.65** |
  | blown highlights    | --        | 0.000    | 0.000   |
  And on the FULL production renders: corners are clean background (black:
  lum 0.0003 / α 1.0; white: α 0.0 -- transparent cutout), **blown 0.0** (no
  overexposure), part coverage ~27-32 % -- i.e. the reflector/flag cards never
  leak into frame. Final `--samples 256`, 1920×1200:
  `renders/Oriole_GPU_Hypercard_hero_black.png`,
  `renders/Oriole_GPU_Hypercard_hero_white.png`. *Tunables:
  `run_oriole_render.py` (`ORIOLE_REFLECTOR_STRENGTH`, `ORIOLE_FILL_MULT`,
  `ORIOLE_KEY_SIZE_R`, `ORIOLE_SUN_ENERGY`); `blender_render_job.py`
  (`_add_reflector_card`, `_add_dark_flag`, `_set_cycles_invisible_to_camera`,
  `_build_lighting` standing-card branch).*
- **2026-06-12 — key light dropped to Z=75 + transparent PNG is now a CLEAN
  cutout (current).** Two user fixes:
  1. **Key light pinned LOW.** The key still sat at ~Z=266 mm (2.2 R up) and
     raked the THIN TOP EDGE of the standing card. Added `key_world_z` (an
     ABSOLUTE world-Z override for the Key light, keeping its X/Y) and set
     `ORIOLE_KEY_WORLD_Z = 75.0` — just above the card top (~56 mm), so the key
     hits the broad lid FACE nearly head-on. The soft overhead `Top` fill (which
     also lit the top edge) is auto-dropped + brought frontal when `key_world_z`
     is set: Z 542→163 mm, moved to −Y, energy 0.5→0.3. Verified in the saved
     `.blend`: `Key loc=(132.0, -756.8, 75.0)`, `Top loc=(-6.1, -238.8, 162.8)`.
  2. **Transparent PNG = a CLEAN cutout (no shadow blob).** The `white` preset
     used a shadow-catcher floor, which baked a semi-opaque contact shadow into
     the alpha (bottom-centre α≈0.27) — that grey blob read as "background not
     transparent". Dropped the floor entirely from the `white` preset, so the
     background is alpha **0 EVERYWHERE** except the part. Verified every sample
     (corners + bottom-centre) = α **0.0**, with `film_transparent=True`,
     `color_mode=RGBA`. The `<png>.blend` opens pre-configured for transparency,
     so File→Render→Save As gives a transparent PNG with no extra steps.
  *Tunables: `run_oriole_render.py` (`ORIOLE_KEY_WORLD_Z`); `blender_render_job.py`
  (`_build_lighting(key_world_z=...)`, `white` preset `want_floor=False`);
  `blender_render.py` (`key_world_z=`).*
- **2026-06-12 — background reliability fix (illumination-proof) + reusable
  `.blend` saved per render.** The previous "white = transparent /
  black = pure-black" still let the white read GREY in some viewers and the
  black pick up stray light, because both depended on the *renderer's* world/
  film state. Reworked so neither background can be touched by illumination,
  and so the Blender model never has to be rebuilt from FreeCAD to re-render:
  1. **White = a PURE TRANSPARENT PNG.** `film_transparent` + RGBA output
     (`image_settings.color_mode = "RGBA"`); the world is kept only for the
     part's *reflections* (camera never sees it). Empty regions are alpha **0**
     (verified corner samples `RGBA=(0,0,0,0.0)`), so dropped on a white slide
     it reads white and can never go the dull grey of an under-lit white world.
     A soft ~5 % contact shadow at the part's base (shadow-catcher floor)
     grounds it; everything else is fully transparent.
  2. **Black = a PERFECTLY ABSORBENT flat black.** The world now emits CONSTANT
     pure black to CAMERA rays (a fixed backdrop colour via the Light-Path
     "Is Camera Ray" mix — NOT a lit surface, so no light brightens it and
     nothing reflects into it), while reflection rays keep a dim gradient so
     the metals stay alive. No floor. Verified every background corner =
     **`RGBA=(0,0,0,1.0)`** (opaque, dead black).
     *(An optional after-render flat-colour compositor path exists too —
     `blender_render_job._setup_backdrop_composite`, rewritten for Blender 5.0's
     node-group compositor `scene.compositing_node_group` — but the presets use
     the version-robust camera-colour world by default.)*
  3. **A self-contained `.blend` is saved next to every render** (`<png>.blend`,
     ~18 MB) so the user can reopen in Blender and re-render / tweak WITHOUT
     rebuilding the model from FreeCAD. Verified: reopening the saved `.blend`
     after the temp meshes were deleted still has all 12 part meshes (real
     vertex data) and re-renders standalone. Toggle with `--no-blend`
     (`blender_render` / `render_blender(save_blend=...)`).
  Verified at `--samples 24` draft then re-rendered final `--samples 256`,
  1920×1200: `renders/Oriole_GPU_Hypercard_hero_white.png` (RGBA, transparent),
  `renders/Oriole_GPU_Hypercard_hero_black.png` (opaque pure black), plus the
  matching `.blend` files. *Tunables: `blender_render_job.py` (white/black
  presets, `_build_world(camera_black=...)`, `_setup_backdrop_composite`);
  `blender_render.py` (`save_blend` / `blend_path` / `backdrop_color`).*
- **2026-06-12 — back-edge marks + real-contour PRISM shelf + frontal key +
  pure-black / transparent backgrounds (current).** Four user fixes:
  1. **Oriole + PRISM now HUG the back (+X) edge.** They were sitting ~3.5 mm
     inboard. Measured the REAL lid ("Oriole Box"): flat top ends at X=151.05
     @ z=0, the perimeter step-ledge ring is at z=-1.0 with its outer edge at
     X=152.05. Pushed `OP_LINE_CENTER_X` 144.0 → **146.5** so the ~7 mm word
     band lands at X[143.0, 150.0] — outer edge ~1 mm inside the flat-top edge
     (Oriole stays on the flat black top, no overhang).
  2. **PRISM silver shelf is now a CONTINUATION of the real perimeter shelf
     contour, not a free-floating rectangle.** Repaired the broken build
     (`build()` was calling a non-existent `_build_prism_step`; the dead
     `_widen_shelf` referenced undefined constants — both removed/rewired) so
     it uses `_build_prism_edge_shelf` + `_prism_lozenge`, which WIDEN the
     existing +X pinstripe locally under PRISM and taper symmetrically back to
     the stock width. Set `PRISM_NARROW_X` 151.45 → **151.05** (the real
     flat-top edge) and confirmed `PRISM_EDGE_X` = **152.05** (the real outer
     edge). Verified: `PRISM_SilverPanel` X[140.46, **152.05**] (reaches the
     real back edge), `TopCover` still 1 solid. Tuned `OP_GAP_FRAC` 1.2 → 1.5
     and `PRISM_SHELF_MARGIN_Y` 2.0 → 1.5 so the Oriole word (Z[19.98, 45.0])
     clears the shelf's top taper (Z 15.87) by ~4 mm — no more overhang onto
     the shelf.
  3. **Key light rakes the broad lid FACE, from farther away.** The old key
     (`[0.6, -2.0, 3.2]`, mostly +Z) lit the card from straight ABOVE.
     `ORIOLE_KEY_OFFSET` → **`[0.8, -4.5, 1.6]`** (`run_oriole_render.py`):
     predominantly FRONTAL (-Y) so it strikes the standing card's broad top-
     cover face near-perpendicular, moderate elevation (+Z), a touch of back
     (+X) for the back-edge marks, and ~4.8 R distance (vs ~3.8 R) for softer
     coverage. Verified part exposure (white render, alpha≥200): median 42
     (lit brushed-black lid), p90 137 (silver/gold highlights), only 3.4 %
     very-dark — the broad face is lit, not shadowed.
  4. **Backgrounds: pure-black + truly-transparent.** `blender_render_job`:
     * **black** — the old preset left the floor lit to a grey band
       (~(78,80,79)) at the bottom and a faint grey world at the top. Now the
       world uses a Light-Path "Is Camera Ray" mix so CAMERA rays see PURE
       BLACK while reflection rays keep a dim gradient (metals stay alive),
       and the floor is DROPPED entirely (a glossy floor still caught a bright
       light reflection in one corner). Verified: every background sample =
       **(0,0,0,255)**.
     * **white** — confirmed it renders to a genuinely TRANSPARENT PNG
       (`film_transparent`): empty regions alpha **0**, RGB 0, with only a
       soft contact shadow at the part's base. "No background" satisfied.
  Final `--samples 256`, 1920×1200 (full prep rebuild + both backgrounds in
  ~64 s): `renders/Oriole_GPU_Hypercard_hero_white.png` (RGBA, transparent),
  `renders/Oriole_GPU_Hypercard_hero_black.png` (opaque, pure black).
  *Tunables: `prep_oriole_render.py` (`OP_LINE_CENTER_X`, `OP_GAP_FRAC`,
  `PRISM_NARROW_X`/`PRISM_EDGE_X`/`PRISM_SHELF_*`); `run_oriole_render.py`
  (`ORIOLE_KEY_OFFSET`); `blender_render_job.py` (black/white presets,
  `_build_world(camera_black=...)`).*
- **2026-06-12 — stand-up orientation + split Oriole/PRISM marks + dual
  backgrounds (DRAFT, current).** Four changes per the user:
  1. **Card now stands UP** like in a server (PCIe / gold-finger edge at the
     BOTTOM). `prep_oriole_render` does all feature work in the original frame
     then applies a single `+90°` axis rotation about X (`_stand_up`) to every
     final shape. This maps −Y (gold fingers) → −Z (floor) and the lid-top
     broad face (the marks) → faces −Y (toward the hero camera), while leaving
     the X (card-length) axis fixed so the brushed grain stays aligned.
     Verified: `TopCover` Z[−55.66, 55.66] (111 mm height vertical),
     `GoldFingers` Z[−64.68, −57.58] (connector edge at the bottom), card
     length 304 mm on X.
  2. **OriolePRISM split into two words read as one line.** "Oriole" =
     ORANGE (#f26436) engraved into the regular BLACK lid top (`Oriole_Logo`,
     `engraved_orange`); "PRISM" = BLACK on a SILVER step-down that exists
     ONLY under PRISM — a localized recessed pocket with SYMMETRIC sloped ends
     (`_build_prism_step`), lined by a silver panel (`PRISM_SilverPanel`,
     `brushed_silver`) with the PRISM glyphs engraved + black inlay
     (`PRISM_Logo`, `matte_black`). Both words share one X-band and one matched
     cap-height (`_layout_and_place_line`). The old silver PERIMETER pinstripe
     (Cover_StepTrim) is dropped — silver now appears ONLY at the PRISM step.
     Verified: Oriole 7 glyph solids (upper), PRISM 12 glyph solids (lower) on
     the 1-solid silver panel, both at X[112.3, 119.7].
  3. **Two background variants** (grey studio floor dropped). `blender_render`
     / `blender_render_job` gained a `background` preset: `"white"` = a bright
     near-white studio rendered to a TRANSPARENT PNG carrying ONLY the part +
     its own contact shadow (Cycles shadow-catcher floor + `film_transparent`,
     for PowerPoint), and `"black"` = black background + a dark glossy
     "black-glass" floor + brighter lights (`light_mult` 1.5). `run_oriole_render`
     renders BOTH by default → `*_hero_white.png` (RGBA, transparent) and
     `*_hero_black.png`. Other builders are unaffected (no `background` →
     legacy behaviour).
  4. **Key light lifted + pushed back.** `key_offset=[0.6, −2.0, 3.2]` (units
     of bounding-sphere R) lifts the key UP (+Z) and toward the BACK (+X) so
     the back-top Oriole/PRISM marks are no longer in shadow.
  Draft at `--samples 48`, 1920×1200:
  `renders/Oriole_GPU_Hypercard_hero_white.png` (RGBA, transparent),
  `renders/Oriole_GPU_Hypercard_hero_black.png`. *Tunables in
  `prep_oriole_render.py` (`OP_LINE_*`, `PRISM_POCKET_*`, `ORIOLE_/PRISM_ENGRAVE_*`,
  `STAND_UP_ROT`) and `run_oriole_render.py` (`ORIOLE_KEY_OFFSET`).*
- **2026-06-12 — second logo: OriolePRISM on the silver shelf (superseded).**
  Added a SECOND wordmark — **OriolePRISM** (orange `#f26436`, from
  `inputs/OriolePRISM.svg`, all `fill` → 14 filled glyph faces) — ENGRAVED
  into the silver perimeter shelf at the card's **back-top corner**
  (back edge = **+X**, faceplate is at −X; top corner = **+Y**, gold
  fingers at −Y). It is rotated **−90° (90° clockwise)** so it runs along
  the card-height (Y) axis, **perpendicular to the AMD wordmark**, and is
  sized to **half the cover height** (55.7 mm long × 8.4 mm wide). Because
  the stock shelf is only a ~0.6 mm pinstripe, the corner shelf is
  **widened into a lozenge** (lid top lowered to the shelf plane z=−1.0 over
  a 13 mm-wide footprint, top half Y∈[−8, 54]) with a **large fillet
  (r=7 mm) + in-plane slope** that tapers back to the normal pinstripe —
  exactly how an MI350P card carries its "MI350P" edge mark. The mark is
  engraved 0.30 mm into the widened shelf and back-filled with an **orange
  inlay** (`materials.engraved_orange`). All done in the FreeCAD model
  (`prep_oriole_render._widen_shelf` / `_prism_flat_faces` /
  `_place_logo_rotated`) and verified before rendering:
  `OriolePRISM_Logo` = **14 orange glyph solids**, bbox X[141.31, 149.69]
  (8.4 mm wide, on the +X shelf) Y[−4.16, 51.50] (55.7 mm = half the
  111.31 mm card height, top half) Z[−1.30, −1.05] (engraved into the
  z=−1.0 shelf); `TopCover` still **1 solid**; `Cover_StepTrim` now spans
  the widened shelf (6 silver solids, proud z[−1.0, −0.90]). Re-rendered
  hero + top at `--samples 256`, 1920 × 1200:
  `renders/Oriole_GPU_Hypercard_hero.png` (2.37 MB),
  `renders/Oriole_GPU_Hypercard_top.png` (2.19 MB). *Tunables in
  `prep_oriole_render.py`: `PRISM_*` constants (placement, shelf width,
  fillet, taper, engrave depth, `PRISM_LOGO_ROT_DEG` to flip orientation).*
- **2026-06-12 — logo size/position + silver & brushed-black tuning
  (current).** Three brief adjustments:
  1. **Logo ~10% bigger + moved down toward height-centre.** The lid/card
     height axis is **Y** (gold fingers on −Y); the lid spans Y[-55.7, 55.7]
     ≈ a PCIe full-height 111 mm card, so height-centre is Y=0. The old mark
     sat high at Y≈22.7 where only 66.5 mm fit (crowded by the +Y step
     ledge). Moved the placement to an explicit centre **(-96.73, 8.0)** —
     "almost centred, but not fully" — where ~106 mm of clear flat top
     opens up, and capped the auto-fit at **73 mm** (≈10% over 66.5). Result
     verified in the FreeCAD solid: `AMD_Logo` **73.0 × 39.3 mm** @
     (-96.73, 8.00), 27 solids (AMD=5, INSTINCT=8, HYPERCARD=14), 0
     zero-volume, overhang guard passed. (`prep_oriole_render`:
     `LOGO_CENTER_X/Y`, `LOGO_MAX_W=73`.)
  2. **Silver logo now polished/shiny.** `materials.engraved_silver` was
     deliberately low-metallic (0.40) for a deep recess; the inlay actually
     sits nearly flush (rises to 0.10 mm below the top), so it reflects the
     studio environment, not the pocket. Set **metallic=1.0, shininess=0.85**
     (matching the `nickel_steel` faceplate/cages) for crisp reflections.
  3. **Brushed black top cover — obvious brush lines.** Raised
     `brushed_black_aluminum` gloss (shininess 0.45→0.58) + anisotropy
     (0.5→0.8), and rewrote `blender_render_job._add_brushed_grain` to add
     **lengthwise roughness streaks** (remap the grain noise to roughness
     ±0.22 around base) on top of the directional bump — anisotropic
     roughness is the real "brushed" signature, so the lid now shows visible
     parallel brush lines instead of flat matte black.
  Re-rendered hero + top at `--samples 256`, 1920 × 1200:
  `renders/Oriole_GPU_Hypercard_hero.png` (2.36 MB),
  `renders/Oriole_GPU_Hypercard_top.png` (2.17 MB).
- **2026-06-11 — INSTINCT logo fixed in the FreeCAD model, re-rendered
  (superseded).** Root-caused the "only the first letters of INSTINCT appear"
  bug to the FreeCAD 3D model, not Blender. Two upstream importer bugs:
  1. `svg_logo` only read `<path>` elements; the AMD Instinct SVG authors
     INSTINCT's I/N/T glyphs as `<rect>`/`<polygon>`, so they were silently
     dropped. Fixed `svg_logo._shape_to_d` to convert rect/polygon/polyline/
     circle/ellipse/line into path data.
  2. The shared `dxf_logo._dedup_wires` keyed duplicate (double-traced)
     glyphs on polygonal *area*; the curved S/C were double-traced with
     slightly different sampling → different areas → not de-duped → the
     even-odd nesting cancelled them out. Re-keyed dedup on bbox
     centre+size (geometric footprint), which catches the mismatched
     double-traces while never merging distinct glyphs.
  Verified in the FreeCAD model BEFORE rendering: `AMD_Logo` = 27 glyph/
  outline solids, INSTINCT row now 8 solids (I-N-S-T-I-N-C-T) spanning the
  full width, 0 zero-volume solids. Re-rendered hero + top at `--samples 256`,
  1920 × 1200 from this verified model. Outputs:
  `renders/Oriole_GPU_Hypercard_hero.png` (2.34 MB) and
  `renders/Oriole_GPU_Hypercard_top.png` (2.12 MB). Logo auto-fit by the
  overhang guard to 66.5 × 35.8 mm, engraved 0.35 mm deep + silver inlay.
  MI350's DXF logo re-checked (22 faces, 0 degenerate) — no regression.
- **2026-06-11 — earlier hero/top renders (superseded).** Rendered before
  the INSTINCT importer fix; the wordmark's straight glyphs were incomplete.

## 1. Source model
- **Source:** `library/parts/Oriole_GPU_Hypercard.FCStd` (imported STEP
  assembly: `Oriole_Box_Assembly`, 171 solids, ~317 × 131 × 42 mm).
- **Render-prep copy:** `projects/oriole_gpu_hypercard/output/Oriole_GPU_Hypercard_render.FCStd`
  — flattened to top-level material groups so the Blender bridge can pick
  + material them, with the AMD logo rebuilt as a visible contrasting mark
  (see §6 + the AMD-logo note below).

## 2. Intended use
Marketing / hero product shot.

## 3. View / angle
`hero_blue` (default for `clear`/`blue`): a low, gentle-perspective 3/4 (view
dir `(-0.5,-1.0,0.08)`, ~115 mm lens, ~10° yaw) matching the AMD MI350P product
shot. The LOW elevation is deliberate — it reveals the PCIe GOLD FINGERS, which
sit at the card BACK (Y≈35) and below the shroud (Z≈−60) and are occluded by any
from-above hero. Must-show: the brushed shroud + AMD wordmark + gold fingers.

## 4. Background
**`clear` (default)** — TRANSPARENT (drop on any slide), the MI350P studio look.
`blue` — same card over a solid azure backdrop. `white`/`black` — legacy presets.

## 5. Resolution + quality
Final `--samples 400`, **3840 × 2400**, `--lin-defl 0.018`. Draft: `--no-prep
--samples 64 --width 1400 --height 875`. Defaults: 2560×1600 / 384 spp / 0.02.

## 6. Materials (MI350P-style enclosure — confirmed by the user)
The imported STEP carries no materials and objects are generically named.
`prep_oriole_render.py` flattens the 171 solids into descriptively-named
top-level objects (placed in WORLD coords via `getGlobalPlacement` — see
the placement note) and `run_oriole_render.py` renders them with an
explicit `material_map` (the Blender bridge is one-material-per-object):

| Object         | `materials.MATERIALS` key | Look |
|---|---|---|
The studio hero (`clear`/`blue`) uses `BLUE_MATERIAL_MAP` (the `clear`/`blue`
column below); the legacy `white`/`black` presets use `MATERIAL_MAP` (stock
`brushed_black_aluminum` cover + `polished_silver` accents).

| Object | `clear`/`blue` material | Look |
|---|---|---|
| TopCover (`Oriole Box`) | `brushed_black_hero` | GLOSSY true-black metal; matte comes only from the brush streaks |
| BottomCover (`Oriole Box Bottom`) | `brushed_black_hero` | same black-reflective shell |
| Faceplate (`Oriole Gate 2.0`) | `nickel_steel` | shiny metal PCIe bracket |
| Cage (`4 Cage 2.0`) | `nickel_steel` | shiny sheet metal |
| HeatSink (`Heat Sink * 2.0`) | `matte_black` | occluded fins, dead matte |
| PCB (`PCB_1`) | `pcb_black` | black solder mask (MI350P) |
| GoldFingers (`PCIe_GoldFingers_1`) | `gold_plating` | ENIG card edge (now shown — low camera) |
| **AMD_Logo** (rebuilt, ENGRAVED) | `chrome_bright` | high-reflectivity silver **AMD Instinct** wordmark, engraved into the lid (light catches the indentation) |
| **Oriole_Logo** (rebuilt, engraved) | `engraved_orange` | DEEP burnt-orange "Oriole" engraved into the black top, right edge |
| **PRISM_Logo** (rebuilt, engraved) | `matte_black` | black "PRISM 6.4Tbps" engraved into the silver shelf, continuing the Oriole line |
| **PRISM_SilverPanel** (widened shelf) | `chrome_bright` | high-reflectivity silver shelf carrying PRISM |
| **Cover_StepTrim** (perimeter ledge) | `chrome_bright` | high-reflectivity silver step ring around the lid top |
| Internals (`SMT Connection`, …) | `ic_epoxy_black` | dark, occluded |

The cover is a GLOSSY black metal: between the brush streaks it mirrors the
studio (black-reflective); the matte/satin look is carried ONLY by the
lengthwise streaks, which catch the light. The **AMD wordmark**, the **perimeter
step ledge**, and the **PRISM shelf** are the high-reflectivity silver accents;
the "Oriole" word is deep burnt orange on the black top. Heat sinks are matte
black (barely visible through the bracket).

## PLACEMENT FIX (the user's "floating PCB" — RESOLVED)
The `Bare_PCB.step` / gold fingers live under the `GPU Hypercard 2.0`
sub-container whose global placement is `(-76.73, -25.77, -36.8)`. The
old prep extracted `o.Shape.Solids` in *local* container coords, so the
PCB rendered ~37 mm above and ~77 mm off in X (it "floated"). Fixed by
placing every leaf in world coords via `o.getGlobalPlacement()`. Verified
with `inspect_fcstd.py --bbox`: PCB now `X[-150.25,150.25]
Z[-36.80,-35.30]` — centered and seated inside the shell, card edge +
gold fingers protruding on −Y as expected.

## AMD-logo note (the user's concern — CONFIRMED)
The lid top-left ships with an **"AMD" wordmark engraved only 0.010 mm
(10 µm)** deep — shallower than the tessellation deflection (0.03 mm), so
it both vanishes in the render AND can ghost as a faint recess outline.
We **replace it with the AMD Instinct wordmark**
(`projects/mi350/inputs/AMDInstinct.dxf`, the same DXF MI350 uses):

1. **Heal** the old engraving — `_heal_old_logo` extrudes the old recess
   floors up to the top plane and fuses them in, leaving `TopCover` a
   single solid with a flat top (verified: 1 solid, faces 1046→1035).
2. **Build** the new wordmark — `_build_dxf_logo` runs the proven
   `make_logo_faces` → centre/scale `Matrix` → extrude-proud pattern,
   producing a thin proud `AMD_Logo` solid (silver), centred where the
   old wordmark was and scaled to its width (~95.8 mm → 95.8 × 51.5 mm,
   0.16 mm proud).

The logo footprint/size is tunable in `prep_oriole_render.py`
(`LOGO_DXF_NAME`, `LOGO_PROUD`, and the `target_w`/`center_xy` in
`build()` — currently auto-matched to the old wordmark's width). The
canonical part is NOT modified; the swap lives entirely in the
render-prep so it's fast and reversible.

## 7. Curvature smoothness
`--lin-defl 0.03` for the full-card hero is fine.

## Final render command (reproducible)
```bash
# build the render-prep copy AND render the hero shot in one step
# (run_oriole_render passes the correct per-object material_map):
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py \
    --view hero --samples 256

# reuse the existing render copy for another angle:
~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py \
    --no-prep --view iso --samples 256
```

