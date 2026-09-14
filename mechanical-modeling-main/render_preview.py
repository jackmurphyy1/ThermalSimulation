"""Generate a preview PNG of a saved .FCStd file.

The strategy: launch FreeCAD's own ``freecadcmd`` (which initialises Coin
+ a headless GL context) in a subprocess, open the document, and call
``Gui.ActiveDocument.ActiveView.saveImage()``. This is the only reliable
way to render on macOS without a desktop session, because the Coin
offscreen renderer needs the Qt/Gui side of FreeCAD to construct a
``Gui.View3DInventor``.

If the subprocess fails (no ``freecadcmd``, headless environment without
GL, etc.) we log a warning and return ``False``. Builders should treat
preview generation as a best-effort step.

Public entry point::

    from render_preview import render_preview
    render_preview(
        fcstd_path="output/VSVJ1760.FCStd",
        png_path="output/VSVJ1760.png",
        width=1600, height=1000,
        view="isometric",   # or "top", "front", "right"
    )
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional


# Standard FreeCAD.app layout on macOS; PRs welcome for other OSes.
_FREECADCMD_CANDIDATES = (
    "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd",
    "/Applications/FreeCAD.app/Contents/MacOS/freecadcmd",
)


def _find_freecadcmd() -> Optional[str]:
    """Locate the ``freecadcmd`` binary (the GUI-less FreeCAD shell).
    Returns the path or ``None``.
    """
    env = os.environ.get("FREECADCMD")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        return env
    for cand in _FREECADCMD_CANDIDATES:
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    found = shutil.which("freecadcmd")
    return found


# The macro that actually does the work, run *inside* freecadcmd. We
# write it to a temp file because freecadcmd's -c flag is fragile across
# versions.
_RENDER_MACRO = r"""
import sys
import FreeCAD
import FreeCADGui

FreeCADGui.showMainWindow()

fcstd_path = {fcstd_path!r}
png_path   = {png_path!r}
width      = {width}
height     = {height}
view       = {view!r}

try:
    doc = FreeCAD.openDocument(fcstd_path)
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(doc.Name)
    av = FreeCADGui.ActiveDocument.ActiveView
    if view == "top":
        av.viewTop()
    elif view == "front":
        av.viewFront()
    elif view == "right":
        av.viewRight()
    elif view == "bottom":
        av.viewBottom()
    else:
        av.viewIsometric()
    av.fitAll()
    av.saveImage(png_path, width, height, "White")
    FreeCAD.Console.PrintMessage(
        "[render_preview] wrote {{}}\n".format(png_path))
    sys.exit(0)
except Exception as e:
    FreeCAD.Console.PrintError("[render_preview] failed: {{}}\n".format(e))
    sys.exit(1)
"""


def render_preview(
    fcstd_path: str,
    png_path: str,
    *,
    width: int = 1600,
    height: int = 1000,
    view: str = "isometric",
    timeout: float = 90.0,
) -> bool:
    """Render ``fcstd_path`` to ``png_path``. Returns True on success.

    ``view`` is one of: ``isometric`` (default), ``top``, ``front``,
    ``right``, ``bottom``.
    """
    fcstd_path = str(Path(fcstd_path).expanduser().resolve())
    png_path = str(Path(png_path).expanduser().resolve())
    os.makedirs(os.path.dirname(png_path) or ".", exist_ok=True)

    cmd = _find_freecadcmd()
    if cmd is None:
        print("[render_preview] freecadcmd not found; skipping preview.",
              file=sys.stderr)
        return False

    macro_src = _RENDER_MACRO.format(
        fcstd_path=fcstd_path, png_path=png_path,
        width=int(width), height=int(height), view=view,
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".FCMacro", delete=False
    ) as fh:
        fh.write(macro_src)
        macro_path = fh.name

    try:
        proc = subprocess.run(
            [cmd, "--run-test", "0", macro_path],
            capture_output=True, text=True, timeout=timeout,
        )
        # freecadcmd prints to stdout/stderr; surface anything notable
        if proc.returncode != 0 or not os.path.exists(png_path):
            sys.stderr.write(
                f"[render_preview] freecadcmd rc={proc.returncode}\n"
                f"--- stdout ---\n{proc.stdout}\n"
                f"--- stderr ---\n{proc.stderr}\n"
            )
            return False
        return True
    except subprocess.TimeoutExpired:
        print(f"[render_preview] timed out after {timeout}s", file=sys.stderr)
        return False
    finally:
        try:
            os.unlink(macro_path)
        except OSError:
            pass


# CLI entry point: useful for re-rendering an existing .FCStd.
if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(
        description="Render a FreeCAD .FCStd to a PNG preview."
    )
    p.add_argument("fcstd", help="Path to the .FCStd file")
    p.add_argument(
        "-o", "--output", default=None,
        help="Output PNG (default: <fcstd>.png next to source)"
    )
    p.add_argument("--width", type=int, default=1600)
    p.add_argument("--height", type=int, default=1000)
    p.add_argument(
        "--view", default="isometric",
        choices=("isometric", "top", "bottom", "front", "right"),
    )
    args = p.parse_args()
    out = args.output or os.path.splitext(args.fcstd)[0] + ".png"
    ok = render_preview(args.fcstd, out, width=args.width,
                        height=args.height, view=args.view)
    sys.exit(0 if ok else 1)

