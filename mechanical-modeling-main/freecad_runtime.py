"""Bootstrap FreeCAD's Python modules into the current interpreter.

Designed for FreeCAD 1.0.x on macOS but searches common locations on
macOS / Linux / Windows. Once imported successfully, `FreeCAD`, `Part`,
`Sketcher`, etc. become regular imports.

Typical usage:

    from freecad_runtime import ensure_freecad
    ensure_freecad()  # may raise RuntimeError with a clear message
    import FreeCAD
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Iterable


def _candidate_lib_dirs() -> Iterable[Path]:
    # Explicit override wins.
    env = os.environ.get("FREECAD_LIB_DIR")
    if env:
        yield Path(env)

    system = platform.system()

    if system == "Darwin":
        # FreeCAD 1.x .app bundle on macOS
        yield Path("/Applications/FreeCAD.app/Contents/Resources/lib")
        # User-installed variants
        home = Path.home()
        yield home / "Applications/FreeCAD.app/Contents/Resources/lib"
        # Homebrew (cask) typically symlinks into /Applications too
        for app_root in Path("/Applications").glob("FreeCAD*.app"):
            yield app_root / "Contents/Resources/lib"

    elif system == "Linux":
        for p in [
            "/usr/lib/freecad/lib",
            "/usr/lib/freecad-python3/lib",
            "/usr/local/lib/freecad/lib",
        ]:
            yield Path(p)

    elif system == "Windows":
        for env_root in (
            os.environ.get("FREECAD_HOME"),
            r"C:\Program Files\FreeCAD 1.0",
            r"C:\Program Files\FreeCAD",
        ):
            if env_root:
                yield Path(env_root) / "bin"


def find_freecad_lib_dir() -> Path | None:
    for cand in _candidate_lib_dirs():
        if cand and cand.is_dir() and (cand / "FreeCAD.so").exists() or (
            cand and cand.is_dir() and (cand / "FreeCAD.pyd").exists()
        ):
            return cand
        # Some installs expose FreeCAD.py shim
        if cand and cand.is_dir() and (cand / "FreeCAD.py").exists():
            return cand
    return None


def ensure_freecad() -> Path:
    """Ensure FreeCAD modules are importable. Returns the lib dir used."""
    try:
        import FreeCAD  # noqa: F401
        # Already importable -> nothing to do.
        return Path(getattr(FreeCAD, "__file__", "")).parent
    except Exception:
        pass

    lib_dir = find_freecad_lib_dir()
    if lib_dir is None:
        raise RuntimeError(
            "Could not locate FreeCAD's Python module. "
            "Set FREECAD_LIB_DIR to the folder containing FreeCAD.so / FreeCAD.pyd, "
            "or install FreeCAD in a standard location."
        )

    sys.path.insert(0, str(lib_dir))
    try:
        import FreeCAD  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            f"Found FreeCAD lib at {lib_dir} but import failed: {exc}.\n"
            "Tip: on macOS, run with FreeCAD's bundled Python at\n"
            "  /Applications/FreeCAD.app/Contents/Resources/bin/python"
        ) from exc
    return lib_dir

