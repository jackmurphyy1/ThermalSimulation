"""run_oriole_nocover_render.py -- one-shot: build the Oriole NO-COVER render
copy, then render it photorealistically in Blender with the SAME studio
camera/lighting that produced the reference hero (``renders/
Oriole_GPU_Hypercard_hero.blend``), and the correct per-object materials for
the now-exposed populated board.

This is the no-cover sibling of ``run_oriole_render.py``. It reuses that file's
proven ``clear`` BRIGHT-studio rig verbatim (the AMD MI350P look: graded
reflector + frontal softbox + big soft key + crisp sun, ``hero_blue`` low 3/4
view, long lens, Standard view transform, transparent film) so the framing and
lighting match the reference .blend. The ONLY differences are:

  * the source is the no-cover model (``prep_oriole_nocover_render``), whose
    prep exposes the full board as ~19 descriptively-named material groups;
  * the ``material_map`` is keyed to those board groups (PCB black, ENIG gold
    fingers, green package substrate, nickel stiffener rings, silicon dies,
    MLCC + IC + power + inductor + tantalum SMT, green DDR modules), with no
    cover/logo accents (the cover -- and its etched logos -- is gone);
  * the default output is a 4K TRANSPARENT PNG into ``renders/``.

Usage::

    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py            # 4K hero, 384 spp
    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py --draft     # fast 1400x875 / 64 spp
    ~/.venvs/freecad-parametric-3.11/bin/python run_oriole_nocover_render.py --no-prep    # reuse existing render copy
"""

from __future__ import annotations

import argparse
import sys
from typing import Dict

import freecad_runtime
freecad_runtime.ensure_freecad()

import project_paths
import prep_oriole_nocover_render as prep
from blender_render import render_blender

# Object Name -> materials.MATERIALS key. The prep already emits descriptive
# group names mapped to the right material; the Blender bridge is one-material-
# per-object, so this dict IS that mapping (Name -> registry key string).
MATERIAL_MAP: Dict[str, str] = dict(prep.GROUP_MATERIAL)

# --- Studio rig from run_oriole_render's `clear`/`blue` hero, adapted for the
#     FLAT (lying on the bottom cover) pose viewed from a top-down 3/4 camera ----
# NOTE on exposure: with the cover removed the camera sees bright nickel/silver
# metal (faceplate, cage, rings) + the populated board, which BLOW OUT under the
# reference rig's absolute intensities (a draft at reflector 6.5 / sun 4.5 was
# ~12% blown). Same rig family + lens; the reflector + key + sun are trimmed so
# the exposed metals read bright-but-detailed, not clipped white.
BLUE_VIEW = "iso"                  # top-down 3/4: looks DOWN onto the flat,
                                   # board-up open chassis (reveals the seated
                                   # MI350/VSVJ1760 packages a low view hid)
BLUE_YAW = 0.0                     # clean 3/4 (the card no longer stands)
BLUE_LENS_MM = 115.0               # long lens -> gentle perspective
BLUE_KEY_OFFSET = [-1.25, -2.4, 1.35]   # big soft key, upper-front-left
BLUE_KEY_WORLD_Z = None            # let the rig place the key above the flat board
BLUE_KEY_SIZE_R = 2.2              # large softbox
BLUE_SUN_ENERGY = 3.6              # crisp glints + contact shadow
BLUE_REFLECTOR_STRENGTH = 7.5      # graded reflector sheen
BLUE_FILL_MULT = 2.6               # lift the predominantly-DARK board out of shadow
BLUE_KEY_ENERGY_MULT = 1.55        # the flat board is mostly black/dark grey now
                                   # (black PCB/DDR, dark substrate/silicon), so the
                                   # rig must light it MORE, not less -- the bright
                                   # metals are only a small fraction of the frame


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-prep", action="store_true",
                   help="skip rebuilding the render copy; render the existing one")
    p.add_argument("--draft", action="store_true",
                   help="fast preview: 1400x875 @ 64 spp (overrides res/samples)")
    p.add_argument("--view", default=BLUE_VIEW,
                   choices=("hero", "hero_blue", "iso", "iso_left",
                            "front", "right", "top"))
    p.add_argument("--yaw", type=float, default=BLUE_YAW)
    p.add_argument("--samples", type=int, default=384)
    p.add_argument("--width", type=int, default=3840)
    p.add_argument("--height", type=int, default=2400)   # 16:10, matches the hero framing
    p.add_argument("--lin-defl", type=float, default=0.02, dest="lin_defl")
    p.add_argument("--ang-defl", type=float, default=0.08, dest="ang_defl")
    p.add_argument("--no-blend", action="store_true",
                   help="do NOT save the reusable .blend next to the render")
    p.add_argument("--timeout", type=float, default=2400.0,
                   help="Blender subprocess timeout in seconds (4K finals are slow)")
    p.add_argument("--output", default=None, help="output PNG path")
    args = p.parse_args(argv)

    if args.draft:
        args.width, args.height, args.samples = 1400, 875, 64

    fcstd = project_paths.output_path(
        "oriole_gpu_hypercard", "Oriole_GPU_Hypercard_nocover_render.FCStd")
    if not args.no_prep:
        fcstd = prep.build()

    png = args.output or project_paths.render_path(
        "oriole_gpu_hypercard", "Oriole_GPU_Hypercard_nocover_hero.png")

    ok = render_blender(
        fcstd, png,
        material_map=MATERIAL_MAP,
        view=args.view, view_yaw_deg=args.yaw,
        samples=args.samples, width=args.width, height=args.height,
        lin_defl=args.lin_defl, ang_defl=args.ang_defl,
        background="clear",            # TRANSPARENT 4K cutout (drop on any slide)
        lighting="studio",             # the MI350P bright-studio rig
        lens_mm=BLUE_LENS_MM,
        key_offset=BLUE_KEY_OFFSET,
        key_world_z=BLUE_KEY_WORLD_Z,
        key_size_r=BLUE_KEY_SIZE_R,
        sun_energy=BLUE_SUN_ENERGY,
        fill_energy_mult=BLUE_FILL_MULT,
        key_energy_mult=BLUE_KEY_ENERGY_MULT,
        reflector_strength=BLUE_REFLECTOR_STRENGTH,
        save_blend=not args.no_blend,
        timeout=args.timeout,
    )
    if ok:
        print(f"[run_oriole_nocover_render] wrote {png}")
        return 0
    print("[run_oriole_nocover_render] render failed (best-effort).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

