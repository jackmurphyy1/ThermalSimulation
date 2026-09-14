#!/usr/bin/env python3
"""Make an FCStd's assembly VISIBLE when opened in the FreeCAD GUI.

THE RULE (exactly what the user asked for)
------------------------------------------
Every object is VISIBLE, EXCEPT objects whose *Name* starts with "Origin"
or "Sk_" (datum origins/axes/planes and sketches), which are hidden.

WHY THIS EXISTS
---------------
A headless `freecadcmd` save writes NO usable GuiDocument.xml, so the file
opens as an empty 3D view. This tool opens the file WITH a real GUI context
(`FreeCADGui.showMainWindow()` builds true ViewObjects headlessly on macOS),
applies the rule, recomputes, and saves -- which writes a valid
GuiDocument.xml so the assembly actually shows on reopen.

It then RE-READS the saved file at the byte/XML level and prints PASS/FAIL,
exiting non-zero on FAIL. Never trust narration -- trust the [verify] line.

ONE DECLARED EXCEPTION
----------------------
PartDesign enforces exactly one visible feature per Body: the Tip. Any
non-tip feature in a Body (e.g. an intermediate Pad before a Pocket) is
force-hidden by the engine and CANNOT be shown without breaking the Body.
Those are WAIVED in verification -- their geometry is still shown via the
Body's tip.

USAGE (must run under FreeCAD, not plain python):
  /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd \
      scripts/make_visible.py path/to/file.FCStd
"""
import os
import re
import sys
import zipfile

# freecadcmd can exit without flushing Python's block-buffered stdout, and
# FreeCADGui.showMainWindow() swaps sys.stdout for its own buffered wrapper.
# Both silently swallow our report. Writing straight to fd 1 sidesteps every
# layer of buffering and survives os._exit.
def print(*args):  # noqa: A001 - deliberate shadow of the builtin
    os.write(1, ((" ".join(str(a) for a in args)) + "\n").encode("utf-8", "replace"))


def _rule_hidden(name: str) -> bool:
    """True if the object should be HIDDEN per the rule."""
    return name.startswith("Origin") or name.startswith("Sk_")


def apply_visibility(fcpath: str):
    """Open under a GUI context, apply the rule, recompute, save.

    Returns (flipped, nontip_names). nontip_names are PartDesign non-tip
    features the engine force-hides (the declared waiver)."""
    import FreeCAD as App
    import FreeCADGui as Gui

    Gui.showMainWindow()  # builds real ViewObjects headlessly (macOS)
    doc = App.openDocument(fcpath)
    doc.recompute()

    nontip = set()
    for o in doc.Objects:
        if o.isDerivedFrom("PartDesign::Body"):
            tip = getattr(o, "Tip", None)
            tip_name = tip.Name if tip is not None else None
            for f in getattr(o, "Group", []):
                if f.isDerivedFrom("PartDesign::Feature") and f.Name != tip_name:
                    nontip.add(f.Name)

    flipped = 0
    for o in doc.Objects:
        vo = getattr(o, "ViewObject", None)
        if vo is None:
            continue
        want = not _rule_hidden(o.Name)
        try:
            if bool(vo.Visibility) != want:
                vo.Visibility = want
                flipped += 1
        except Exception as e:  # noqa: BLE001
            print("  [warn] could not set %s: %s" % (o.Name, e))

    doc.recompute()
    doc.save()
    name = doc.Name
    App.closeDocument(name)
    return flipped, nontip


def verify(fcpath: str, nontip):
    """Re-read the saved FCStd and confirm the rule holds at file level."""
    with zipfile.ZipFile(fcpath) as z:
        names_in_zip = z.namelist()
        if "GuiDocument.xml" not in names_in_zip:
            print("[verify] FAIL: saved file has no GuiDocument.xml")
            return False
        doc_xml = z.read("Document.xml").decode("utf-8", "replace")
        gui_xml = z.read("GuiDocument.xml").decode("utf-8", "replace")

    obj_names = re.findall(r'<Object type="[^"]+" name="([^"]+)"', doc_xml)

    vis = {}
    for m in re.finditer(r'<ViewProvider name="([^"]+)"(.*?)</ViewProvider>', gui_xml, re.DOTALL):
        n, body = m.group(1), m.group(2)
        bm = re.search(r'<Property name="Visibility".*?<Bool value="(true|false)"', body, re.DOTALL)
        vis[n] = (bm.group(1) == "true") if bm else None

    required, waived, fails, stray = [], [], [], []
    for n in obj_names:
        should_show = not _rule_hidden(n)
        v = vis.get(n)
        if should_show:
            if n in nontip:
                waived.append(n)
            else:
                required.append(n)
                if v is not True:
                    fails.append((n, v))
        else:
            if v is True:
                stray.append(n)  # an Origin/Sk_ left visible (soft issue)

    shown = sum(1 for n in required if vis.get(n) is True)
    print("[verify] required-visible objects shown: %d/%d" % (shown, len(required)))
    print("[verify] waived (PartDesign non-tip, engine-hidden): %d %s"
          % (len(waived), sorted(waived) if waived else ""))
    if stray:
        print("[verify] note: Origin/Sk_ objects still visible: %d %s"
              % (len(stray), sorted(stray)[:8]))
    if fails:
        print("[verify] FAIL -- these should be VISIBLE but are not:")
        for n, v in fails:
            print("           %-24s visibility=%r" % (n, v))
        return False
    print("[verify] PASS -- every non-Origin/Sk_ object is visible on reopen.")
    return True


def main(argv):
    targets = [a for a in argv[1:] if a.endswith(".FCStd")]
    if not targets:
        print("usage: freecadcmd scripts/make_visible.py path/to/file.FCStd")
        return 2
    rc = 0
    for fcpath in targets:
        fcpath = os.path.abspath(fcpath)
        if not os.path.isfile(fcpath):
            print("[error] not found: %s" % fcpath)
            rc = 2
            continue
        print("[apply] %s" % fcpath)
        flipped, nontip = apply_visibility(fcpath)
        print("[apply] visibility flips=%d | non-tip waived=%d" % (flipped, len(nontip)))
        if not verify(fcpath, nontip):
            rc = 1
    return rc


def _run_entrypoint():
    rc = 3
    try:
        rc = main(sys.argv)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 0
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        rc = 3
    sys.stdout.flush()
    sys.stderr.flush()
    # freecadcmd segfaults in its C++ teardown when the embedded interpreter
    # exits normally, which would mask our real status. os._exit skips those
    # destructors and returns the true exit code straight to the shell.
    os._exit(rc if isinstance(rc, int) else 0)


# freecadcmd execs the script with __name__ set to the module basename (e.g.
# 'make_visible'), NOT '__main__', so the classic guard never fires. Detect
# direct invocation by looking for this script's name on the command line.
_invoked = (__name__ == "__main__") or any(
    os.path.basename(a) == "make_visible.py" for a in sys.argv
)
if _invoked:
    _run_entrypoint()
