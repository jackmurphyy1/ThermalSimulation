"""run_oriole_render.py -- one-shot: build the Oriole render-prep copy, then
render it photorealistically in Blender with the correct per-object
materials.

Why a dedicated runner (instead of ``blender_render.py`` directly):

  * the Blender bridge assigns ONE material per object by Name, and its
    default substring rule table would mis-route this enclosure -- e.g.
    ``PCB`` -> green ``pcb_solder_mask`` (we want black), ``AMD_Logo`` ->
    ``silicon_die`` (we want silver), ``TopCover`` / ``Faceplate`` ->
    nothing. So we pass an EXPLICIT ``material_map`` keyed to the exact
    object Names that ``prep_oriole_render`` emits;
  * keeps the whole brief reproducible from a single command.

Usage::

    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py            # hero, 256 spp
    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py --samples 96 --view iso
    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_render.py --no-prep  # reuse existing render copy
"""

from __future__ import annotations

import argparse
import sys
from typing import Dict

import freecad_runtime
freecad_runtime.ensure_freecad()

import project_paths
import prep_oriole_render as prep
from blender_render import render_blender

# Object Name -> materials.MATERIALS key. Mirrors prep's grouping; the
# silver/orange/black accents are their own objects because the Blender
# bridge is one-material-per-object (no per-face colour).
#   * AMD Instinct wordmark   -> high-reflection polished silver inlay,
#   * lid perimeter step-down  -> high-reflection polished silver contour,
#   * "Oriole" (orange-on-black lid top) -> orange inlay,
#   * "PRISM"  (black-on-silver step-down) -> black inlay + a silver panel.
# Object Name -> material key. The prep emits the etched marks as their own
# capped objects (AMD_Logo, Oriole_Logo, PRISM_Logo, Shelf) and splits the
# screws into FaceplateScrews / BottomScrews (both already in GROUP_MATERIAL).
MATERIAL_MAP: Dict[str, str] = dict(prep.GROUP_MATERIAL)
MATERIAL_MAP["AMD_Logo"] = prep.LOGO_SILVER_KEY
MATERIAL_MAP["Oriole_Logo"] = prep.ORIOLE_LOGO_KEY
MATERIAL_MAP["PRISM_Logo"] = prep.PRISM_LOGO_KEY
MATERIAL_MAP["Shelf"] = prep.SHELF_KEY

# BLUE/CLEAR marketing hero materials (per the user's spec):
#   * cover stays BLACK but uses ``brushed_black_hero`` (a GLOSSY true-black
#     metal): black-reflective between the streaks, matte only from the brush;
#   * the AMD wordmark + the PRISM shelf are HIGH-REFLECTIVITY silver
#     (``chrome_bright``), so black "PRISM 6.4Tbps" reads on a bright mirror
#     shelf and the AMD mark reads bright silver in its etched recess.
BLUE_MATERIAL_MAP: Dict[str, str] = dict(MATERIAL_MAP)
BLUE_MATERIAL_MAP["TopCover"] = "brushed_black_hero"
BLUE_MATERIAL_MAP["BottomCover"] = "brushed_black_hero"
BLUE_MATERIAL_MAP["AMD_Logo"] = "chrome_bright"
BLUE_MATERIAL_MAP["Shelf"] = "chrome_bright"

# The card stands UP (gold-finger edge at the bottom) with the AMD / Oriole /
# PRISM marks on the broad lid face, which after the stand-up rotation faces
# -Y (toward the hero camera). The OLD key (mostly +Z) raked the card from
# straight ABOVE, so it lit the top edge and left the broad face flat. Keep the
# key predominantly FRONTAL (-Y) so it strikes the broad top-cover face
# near-perpendicular, with a touch of BACK (+X) to catch the back-edge
# Oriole/PRISM marks and throw its glint toward the -X hero camera. Units are
# model bounding-sphere radii (the rig pins Z via ORIOLE_KEY_WORLD_Z below).
ORIOLE_KEY_OFFSET = [0.8, -4.5, 1.0]

# Pin the key to an ABSOLUTE world Z at the broad-face MID-HEIGHT (the card
# top is ~111 mm; ~55 mm is dead-centre on the face) so it lights the FACE
# near head-on instead of raking the thin top edge. The standing-card rig
# also drops the fill/rim ~3x and adds a crisp front sun, so the top stops
# being the hotspot. (Was 75 mm; lowered per "all lights too high, 3x down".)
ORIOLE_KEY_WORLD_Z = 55.0

# --- Break the FLAT cover: shape the METAL with REFLECTORS, not lamps --------
# The lid is brushed-black aluminium -- a METAL. A lamp shining on metal does
# NOT paint a bright pool; the cover shows the (slightly blurred) REFLECTION of
# whatever faces it. A big frontal Fill was therefore mirrored as one uniform
# bright patch -> the "completely flat colour" + "Fill over-lighting the top".
# Real product shots of black-anodised metal shape it like a studio: a bright
# softbox on one side + a black flag on the other, so the panel mirrors a smooth
# bright->dark SWEEP. The standing-card rig now builds the digital equivalent --
# two CAMERA-INVISIBLE cards in the cover's reflection path (never seen in
# frame, only in the metal): a graded EMISSIVE "ReflectorCard" (bright side) and
# a black "DarkFlag" (dark side). These tune that rig:
#   * ORIOLE_REFLECTOR_STRENGTH -- emission radiance of the reflector card; the
#     main lever for how bright the cover's sweep reads (UP = brighter cover,
#     DOWN = moodier). Works the same on white OR black backgrounds because the
#     card is reflected directly, independent of the world brightness.
#   * ORIOLE_KEY_SIZE_R -- key area-light size in bounding-sphere radii; SMALL
#     so its reflection is a crisp GLINT on the polished silver, not a soft blob.
#   * ORIOLE_SUN_ENERGY -- the crisp front sun's irradiance (sparkle + the hard,
#     realistic shadow on the 3D components).
ORIOLE_KEY_SIZE_R = 0.15
ORIOLE_SUN_ENERGY = 4.0
ORIOLE_REFLECTOR_STRENGTH = 11.0

# --- Keep the rest of the rig from flattening the cover ------------------------
# The cover gradient comes from the reflector/flag cards (above). The lamps only
# do crisp GLINTS + light the 3D components. The Fill in particular must stay
# DIM and SMALL -- the old big frontal Fill was the thing flooding the cover
# flat. Raise ORIOLE_FILL_MULT only if the lower COMPONENTS (not the cover)
# crush to black. The ORIOLE_SPOT_* values are retained for API back-compat
# (the standing-card rig no longer uses a KeySpot -- the reflector card replaced
# it -- so changing them has no effect; tune ORIOLE_REFLECTOR_STRENGTH instead).
ORIOLE_SPOT_ENERGY_MULT = 1.0
ORIOLE_SPOT_DEG = 50.0
ORIOLE_SPOT_BLEND = 0.55
ORIOLE_FILL_MULT = 0.6

# Turn the standing card slightly to the LEFT about its HEIGHT axis (world Z,
# per the PCIe full-/half-height convention) so it is seen three-quarter
# rather than dead head-on. Positive yaws the camera so the part appears to
# rotate to the left; done on the camera (not the model) so the brushed grain
# stays aligned to the card-length axis. Tunable via ``--yaw``.
ORIOLE_VIEW_YAW = 18.0

# --- BLUE marketing hero (AMD MI350P look) ----------------------------------
# A BRIGHT, evenly-lit studio card composited over a solid azure backdrop with
# a soft contact shadow -- not the moody black/transparent product shots above.
# It uses the dedicated studio rig (``lighting="studio"`` ->
# ``blender_render_job._build_studio_lighting``): a bright graded reflector for
# the cover's sheen sweep + a big soft key + broad fill + a crisp sun for the
# chrome-logo glint and the contact shadow, all over a bright neutral world.
BLUE_VIEW = "hero_blue"            # flatter, lower 3/4 (see _VIEW_DIRS)
BLUE_YAW = -8.0                    # oblique 3/4 so the engraved logo SIDES catch
                                   # the light (the user's chosen rotation)
BLUE_LENS_MM = 115.0              # long lens -> gentle perspective like the shot
BLUE_KEY_OFFSET = [-1.25, -2.4, 1.35]   # big soft key, upper-front-left
BLUE_KEY_SIZE_R = 2.2             # large softbox (NOT the tiny moody glint key)
BLUE_SUN_ENERGY = 4.5            # chrome glint + the engraving edge-shadow rake
BLUE_REFLECTOR_STRENGTH = 6.5   # brightness of the cover's sheen sweep
BLUE_FILL_MULT = 1.0
BLUE_BACKDROP = [0.06, 0.26, 0.64]      # linear azure (Standard view transform)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-prep", action="store_true",
                   help="skip rebuilding the render copy; render the existing one")
    p.add_argument("--view", default=None,
                   choices=("hero", "hero_blue", "iso", "iso_left",
                            "front", "right", "top"),
                   help="camera view (default: hero_blue for clear/blue, hero "
                        "else)")
    p.add_argument("--yaw", type=float, default=None,
                   help="rotate the view about the card-height (Z) axis, deg; "
                        "positive = part turns to the LEFT (default: 10 for "
                        "clear/blue, 18 otherwise)")
    p.add_argument("--background", default="clear",
                   choices=("clear", "blue", "white", "black", "both", "all"),
                   help="clear (default) = BRIGHT studio card (the AMD MI350P "
                        "look) on a TRANSPARENT background + soft contact shadow "
                        "(drop on any slide); blue = same studio card on a solid "
                        "azure backdrop; white = plain transparent cutout; black "
                        "= flat absorbent black; both = white+black; all = "
                        "clear+blue+white+black")
    p.add_argument("--samples", type=int, default=384)
    p.add_argument("--width", type=int, default=2560)
    p.add_argument("--height", type=int, default=1600)
    p.add_argument("--lin-defl", type=float, default=0.02, dest="lin_defl")
    # The cover is a CURVED multi-panel machined shroud (toroidal fillet blends
    # between panels). The render_blender default ang_defl=0.25 rad (~14 deg)
    # under-samples those narrow blends, so on the glossy black mirror they read
    # as hard "sheet-metal bend" creases instead of smooth rounded fillets.
    # 0.08 rad (~4.6 deg) gives the blends ~3x more facets -> they shade smooth.
    p.add_argument("--ang-defl", type=float, default=0.08, dest="ang_defl")
    p.add_argument("--no-blend", action="store_true",
                   help="do NOT save the reusable .blend next to each render")
    p.add_argument("--output", default=None,
                   help="output PNG path (single background only)")
    args = p.parse_args(argv)

    fcstd = project_paths.output_path(
        "oriole_gpu_hypercard", "Oriole_GPU_Hypercard_render.FCStd")
    if not args.no_prep:
        fcstd = prep.build()

    backgrounds = {
        "both": ["white", "black"],
        "all": ["clear", "blue", "white", "black"],
    }.get(args.background, [args.background])

    studio_bgs = ("clear", "blue")
    all_ok = True
    for bg in backgrounds:
        view = args.view or (BLUE_VIEW if bg in studio_bgs else "hero")
        yaw = (args.yaw if args.yaw is not None
               else (BLUE_YAW if bg in studio_bgs else ORIOLE_VIEW_YAW))
        if args.output and len(backgrounds) == 1:
            png = args.output
        else:
            png = project_paths.render_path(
                "oriole_gpu_hypercard",
                f"Oriole_GPU_Hypercard_{view}_{bg}.png")

        common = dict(
            view=view, samples=args.samples,
            width=args.width, height=args.height, lin_defl=args.lin_defl,
            ang_defl=args.ang_defl,
            background=bg, view_yaw_deg=yaw, save_blend=not args.no_blend,
        )
        if bg in studio_bgs:
            # BRIGHT studio rig (the AMD MI350P look): black-reflective brushed
            # cover, big soft key + broad fill + crisp sun (chrome glint +
            # contact shadow), bright graded reflector for the cover sweep +
            # frontal softbox, long lens. ``clear`` = transparent background;
            # ``blue`` = same card composited over a solid azure backdrop.
            kwargs = dict(
                common,
                material_map=BLUE_MATERIAL_MAP,
                lens_mm=BLUE_LENS_MM,
                lighting="studio",
                key_offset=BLUE_KEY_OFFSET,
                key_world_z=ORIOLE_KEY_WORLD_Z,
                key_size_r=BLUE_KEY_SIZE_R,
                sun_energy=BLUE_SUN_ENERGY,
                fill_energy_mult=BLUE_FILL_MULT,
                reflector_strength=BLUE_REFLECTOR_STRENGTH,
            )
            if bg == "blue":
                kwargs["backdrop_color"] = BLUE_BACKDROP
        else:
            # The Blender job derives the right film/backdrop from ``background``:
            #   white -> transparent film, NO floor -> a CLEAN transparent PNG
            #   black -> opaque film + constant pure-black camera backdrop
            kwargs = dict(
                common,
                material_map=MATERIAL_MAP,
                key_offset=ORIOLE_KEY_OFFSET,
                key_world_z=ORIOLE_KEY_WORLD_Z,
                key_size_r=ORIOLE_KEY_SIZE_R,
                sun_energy=ORIOLE_SUN_ENERGY,
                fill_energy_mult=ORIOLE_FILL_MULT,
                spot_energy_mult=ORIOLE_SPOT_ENERGY_MULT,
                spot_deg=ORIOLE_SPOT_DEG,
                spot_blend=ORIOLE_SPOT_BLEND,
                reflector_strength=ORIOLE_REFLECTOR_STRENGTH,
            )

        ok = render_blender(fcstd, png, **kwargs)
        all_ok = all_ok and ok
        if ok:
            print(f"[run_oriole_render] wrote {png} ({bg} background)")
        else:
            print(f"[run_oriole_render] render failed ({bg}, best-effort).",
                  file=sys.stderr)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

