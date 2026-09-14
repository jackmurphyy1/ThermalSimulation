#!/usr/bin/env python3
"""Mandatory save wrapper for FreeCAD .FCStd files.

WHY THIS EXISTS
---------------
`doc.saveAs(path)` under **FreeCADCmd / freecadcmd** (FreeCAD.GuiUp == False)
writes **no GuiDocument.xml**. On reopen in the real FreeCAD GUI the assembly
then defaults its App::Part containers to *hidden*, so the file opens as an
empty / black 3D view even though every object's App-level `Visibility` is
True. Setting `o.Visibility = True` does NOT fix this — the GUI reads the
ViewProvider Visibility in GuiDocument.xml, which the headless save omitted.

STANDING RULE (see AGENTS_FreeCAD_Thermal_Simulation_4558.md §2.6 and
files/user_preferences.md):
  Every time you MODIFY and SAVE a .FCStd, you MUST return it with proper GUI
  visibility: every real part visible, origins / sketches / spreadsheets
  hidden, and a valid GuiDocument.xml present. Never hand back a headless-saved
  FCStd without restoring its GUI visibility.

HOW IT ENFORCES THE RULE
------------------------
`save_fcstd(doc, path)` does the whole thing atomically:
  1. If `path` already exists, its current GuiDocument.xml is stashed as a
     donor BEFORE saveAs overwrites it (so colours / display modes survive).
  2. `doc.saveAs(path)` writes the geometry (no GUI data, headless).
  3. scripts/fix_fcstd_visibility.py re-injects a correct GuiDocument.xml:
     parts shown, origins hidden, minimal visible ViewProviders added for any
     newly created objects, FEM view-provider icons restored.
  4. The result is self-verified (0 origins visible, all parts visible).

USE IT INSTEAD OF doc.saveAs / doc.save IN EVERY FreeCADCmd SCRIPT:
  from fcstd_save import save_fcstd
  save_fcstd(doc, "/abs/path/Model.FCStd")

CLI (repair an already-saved file):
  python scripts/fcstd_save.py TARGET.FCStd [--donor DONOR.FCStd]
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fix_fcstd_visibility as _fx  # noqa: E402  (pure-stdlib, safe under FreeCADCmd)

_HERE = os.path.dirname(os.path.abspath(__file__))
_MAKE_VISIBLE = os.path.join(_HERE, "make_visible.py")
# The authoritative visibility gate must run under a real FreeCAD binary.
FREECADCMD = os.environ.get(
    "FREECADCMD", "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"
)


def enforce_visible(path: str) -> None:
    """Run the authoritative make_visible gate; raise unless it prints PASS.

    This is the SINGLE point of truth for GUI visibility. It spawns a fresh
    FreeCAD process (make_visible.py needs FreeCADGui.showMainWindow, which
    cannot run inside an already-live FreeCADCmd interpreter), applies the
    hide-Origin/Sk_ rule, re-reads the saved file, and prints
    `[verify] PASS/FAIL`. We refuse to return unless we SEE PASS and a zero
    exit code -- narration is never trusted, only the [verify] line.
    """
    path = os.path.abspath(path)
    if not os.path.isfile(FREECADCMD):
        raise RuntimeError(
            "cannot run visibility gate: freecadcmd not found at %s "
            "(set FREECADCMD env var to your freecadcmd path)" % FREECADCMD
        )
    proc = subprocess.run(
        [FREECADCMD, _MAKE_VISIBLE, path],
        capture_output=True,
        text=True,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    gate_lines = "\n".join(
        ln for ln in out.splitlines() if ln.startswith(("[apply]", "[verify]"))
    )
    sys.stderr.write(gate_lines + ("\n" if gate_lines else ""))
    if proc.returncode != 0 or "[verify] PASS" not in out:
        raise RuntimeError(
            "VISIBILITY GATE FAILED for %s (rc=%s). The file would open "
            "INVISIBLE in the FreeCAD GUI. Build aborted.\n%s"
            % (path, proc.returncode, gate_lines or out)
        )


def _has_gui(path: str) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return "GuiDocument.xml" in z.namelist()
    except (zipfile.BadZipFile, FileNotFoundError):
        return False


def repair_visibility(path: str, donor: str | None = None) -> None:
    """Ensure `path` has a correct GuiDocument.xml (in place). Raises on failure."""
    path = os.path.abspath(path)
    argv = [path, "--inplace"]
    if donor:
        argv += ["--donor", os.path.abspath(donor)]
    try:
        rc = _fx.main(argv)
    except SystemExit as e:  # argparse ap.error() path (e.g. no donor found)
        rc = e.code if isinstance(e.code, int) else 1
    if rc not in (0, None):
        raise RuntimeError(
            "GUI-visibility repair failed (rc=%s) for %s. "
            "Pass an explicit donor .FCStd that contains a GuiDocument.xml." % (rc, path)
        )


def save_fcstd(doc, path: str, donor: str | None = None) -> str:
    """Save a FreeCAD document AND restore GUI visibility. Returns abs path.

    `doc`  : an open FreeCAD document (App.Document), used under FreeCADCmd.
    `path` : destination .FCStd (absolute path recommended).
    `donor`: optional .FCStd to source GuiDocument.xml from. If omitted and the
             target already exists with a GuiDocument, that pre-save file is
             used as the donor automatically.
    """
    path = os.path.abspath(path)
    tmp_donor = None
    if donor is None and os.path.isfile(path) and _has_gui(path):
        fd, tmp_donor = tempfile.mkstemp(suffix=".FCStd")
        os.close(fd)
        shutil.copyfile(path, tmp_donor)  # capture GUI data before overwrite
        donor = tmp_donor

    doc.saveAs(path)
    try:
        repair_visibility(path, donor=donor)
    finally:
        if tmp_donor and os.path.exists(tmp_donor):
            os.remove(tmp_donor)
    return path


def save_and_verify(doc, path: str, donor: str | None = None) -> str:
    """THE mandatory save entrypoint for every build script.

    Saves the document, restores GUI visibility, then runs the authoritative
    `make_visible.py` gate and RAISES unless it prints `[verify] PASS`. Because
    a failed gate raises, a build that used this function CANNOT silently hand
    back an invisible FCStd -- it crashes with a non-zero exit instead.

    Use this instead of `doc.saveAs(...)` everywhere:
        from fcstd_save import save_and_verify
        save_and_verify(doc, "/abs/path/Model.FCStd")
    """
    path = save_fcstd(doc, path, donor=donor)
    enforce_visible(path)
    return path


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(
        description="Repair GUI visibility of an already-saved .FCStd (parts shown, origins hidden)."
    )
    ap.add_argument("target", help="the .FCStd to repair in place")
    ap.add_argument("--donor", help="FCStd to source GuiDocument.xml from")
    args = ap.parse_args(argv)
    repair_visibility(args.target, donor=args.donor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
