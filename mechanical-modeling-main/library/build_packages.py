"""Build the library-grade IC *package* parts (FPGA + GPU).

AGENTS.md section 17, migration priority 10:

    "wrap output/VSVJ1760.FCStd / output/MI350.FCStd as
     library/parts/VSVJ1760.FCStd / library/parts/MI350.FCStd so
     assemblies link by the same mechanism as a cap."

Unlike a single MLCC, an IC *package* is itself a multi-root
feature-authored assembly (substrate + stiffener-ring frame +
engraved die + decoupling-cap rows + BGA-ball App::Link). Those
roots are already proper PartDesign bodies / Part::Cut / App::Link
(NOT baked primitives), so the package files already satisfy the
section-17 "sketch -> feature" contract. This builder simply (re)emits
them straight into ``library/parts/`` so the board assembly can mount
them with the same cross-document App::Link mechanism it uses for
every other library part.

Each package is mounted into an assembly via
``library.loader.link_package_into`` (an App::LinkGroup wrapping one
App::Link per top-level solid/cut/body/link in the source) -- NOT
``link_part_into`` (which only links single-body PartDesign parts).

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_packages.py
    ~/.venvs/freecad-parametric-3.11/bin/python library/build_packages.py --only VSVJ1760
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import freecad_runtime  # noqa: E402
freecad_runtime.ensure_freecad()

import FreeCAD  # noqa: E402

PARTS_DIR = HERE / "parts"
PARTS_DIR.mkdir(exist_ok=True)

# name -> builder module. Each module exposes build(output_path=..., close_doc=...).
PACKAGES = {
    "VSVJ1760": "build_vsvj1760",
    "MI350":    "build_mi350",
}


def build_package(name: str) -> str:
    """Build one library package .FCStd into library/parts/<name>.FCStd."""
    import importlib
    mod = importlib.import_module(PACKAGES[name])
    out_path = str(PARTS_DIR / f"{name}.FCStd")
    # Packages are large; skip the per-part preview render (the board
    # assembly renders the whole thing). close_doc=True keeps the
    # process clean between successive package builds.
    mod.build(output_path=out_path, write_preview=False, close_doc=True)
    return out_path


def build_all(only: set[str] | None = None) -> list[str]:
    only = only or set()
    written: list[str] = []
    for name in PACKAGES:
        if only and name not in only:
            continue
        t0 = time.time()
        path = build_package(name)
        written.append(path)
        print(f"  [package] {name:12s}  {time.time() - t0:5.1f}s  {path}")
    print(f"[build_packages] wrote {len(written)} package(s)")
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", nargs="*", default=[],
                    help="Only build these package names (VSVJ1760 MI350)")
    args = ap.parse_args(argv)
    build_all(only=set(args.only))
    return 0


if __name__ == "__main__":
    sys.exit(main())

