#!/usr/bin/env python
"""Build every sketched IC library part by running each
``library/build_<pkg>.py``'s ``build()``. Writes library/parts/<NAME>.FCStd.

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_all_ics.py
"""
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()
from library._scaffold_ic_scripts import SPECS  # noqa: E402

NAMES = ["vqfn64"] + sorted(n.lower() for n in SPECS)


def main():
    ok, fail = [], []
    for nm in NAMES:
        try:
            mod = importlib.import_module("library.build_%s" % nm)
            mod.build()
            ok.append(nm)
            print("OK  ", nm)
        except Exception as e:  # noqa: BLE001
            fail.append((nm, repr(e)))
            print("FAIL", nm, repr(e))
    print("built %d / %d" % (len(ok), len(NAMES)))
    if fail:
        print("FAILURES:", [f[0] for f in fail])
    return 0 if not fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
