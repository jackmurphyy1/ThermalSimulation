"""render_cli.py -- shared ``--render`` wiring for the run_*.py wrappers.

Lets every ``run_<part>.py`` offer an optional, best-effort photoreal
Blender render (AGENTS.md section 8.9b) after the model builds, without
duplicating the argparse + dispatch logic in each wrapper::

    from render_cli import add_render_args, run_render
    ...
    add_render_args(parser)
    ...
    run_render(args, out_path, part="mi350")

``--render`` takes an optional VIEW (default ``hero``). The render PNG
lands in the part's ``projects/<part>/renders/`` folder when ``part`` is
given (section 19), else next to the .FCStd. Rendering is best-effort:
if Blender is missing it logs and the build still succeeds.
"""

from __future__ import annotations

import os
from pathlib import Path

_VIEWS = ("hero", "iso", "iso_left", "front", "right", "top")


def add_render_args(parser) -> None:
    """Add the ``--render`` family of flags to an argparse parser."""
    parser.add_argument(
        "--render", nargs="?", const="hero", default=None, metavar="VIEW",
        choices=(None, *_VIEWS),
        help="After building, produce a photoreal Blender render "
             "(section 8.9b). Optional VIEW (default 'hero'): "
             + " | ".join(_VIEWS) + ". Needs Blender installed.",
    )
    parser.add_argument(
        "--render-samples", type=int, default=160,
        help="Cycles samples for --render (default 160; print 256+, draft 32).",
    )
    parser.add_argument(
        "--render-width", type=int, default=1920,
        help="Render width px (default 1920).",
    )
    parser.add_argument(
        "--render-height", type=int, default=1200,
        help="Render height px (default 1200).",
    )
    parser.add_argument(
        "--render-transparent", action="store_true",
        help="Render with a transparent background (no studio floor).",
    )
    parser.add_argument(
        "--render-output", default=None,
        help="Explicit render PNG path (overrides the per-part default).",
    )


def _default_render_path(fcstd_path: str, view: str, part: str | None) -> str:
    stem = Path(fcstd_path).stem
    fname = f"{stem}_{view}.png"
    if part:
        from project_paths import render_path
        return render_path(part, fname)
    # No part context: drop it in a sibling renders/ dir if one exists,
    # otherwise next to the .FCStd.
    base = Path(fcstd_path).resolve().parent
    sib = base.parent / "renders"
    target_dir = sib if sib.is_dir() else base
    return str(target_dir / fname)


def run_render(args, fcstd_path: str, part: str | None = None) -> bool:
    """If ``--render`` was passed, render ``fcstd_path``. Best-effort:
    returns True on success, False otherwise (never raises)."""
    view = getattr(args, "render", None)
    if not view:
        return False
    view = str(view)
    out = str(args.render_output or _default_render_path(fcstd_path, view, part))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    try:
        from blender_render import render_blender
    except Exception as e:  # pragma: no cover - import guard
        print(f"[render_cli] could not import blender_render: {e}")
        return False
    print(f"[render_cli] rendering {fcstd_path} -> {out} "
          f"(view={view}, samples={args.render_samples})")
    ok = render_blender(
        fcstd_path, out,
        view=view,
        samples=args.render_samples,
        width=args.render_width,
        height=args.render_height,
        film_transparent=args.render_transparent,
        floor=not args.render_transparent,
    )
    if ok:
        print(f"[render_cli] render OK: {out}")
    else:
        print("[render_cli] render skipped/failed (best-effort) -- "
              "is Blender installed? set $BLENDER or install Blender.app")
    return ok

