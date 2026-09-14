"""One-shot driver: build every library part listed in ``specs.py``.

For each entry in ``CAP_SPECS`` / ``BLOCK_SPECS`` this calls the
corresponding generic builder in ``build_helpers`` and writes a
parametric .FCStd to ``library/parts/<NAME>.FCStd`` following the
AGENTS.md section-17 contract:

    * a ``Params`` spreadsheet with every dimension as an aliased row,
    * one ``PartDesign::Body`` per physically distinct sub-solid,
    * each body = Sketch (centered, expression-bound) -> Pad -> Chamfer,
    * body Placement.Base.* expression-bound where non-zero,
    * GuiDocument.xml + per-body PBR material persisted via
      ``apply_default_visibility``.

If a target file already exists it is backed up to
``<NAME>.FCStd.bak`` before regenerating so a botched run doesn't
destroy a working library file.

Run::

    ~/.venvs/freecad-parametric-3.11/bin/python library/build_all.py
    ~/.venvs/freecad-parametric-3.11/bin/python library/build_all.py --only C0402 R0402
    ~/.venvs/freecad-parametric-3.11/bin/python library/build_all.py --skip TANT_D
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# build_helpers also bootstraps freecad_runtime so we don't have to.
from library.build_helpers import (  # noqa: E402
    PARTS_DIR, build_cap_part, build_block_part,
)
from library.specs import CAP_SPECS, BLOCK_SPECS  # noqa: E402


def _backup(path: Path) -> None:
    """Move an existing .FCStd to <NAME>.FCStd.bak (best-effort)."""
    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak")
        try:
            shutil.move(str(path), str(bak))
        except OSError:
            pass


def _should_build(name: str, *, only: set[str], skip: set[str]) -> bool:
    if only and name not in only:
        return False
    if name in skip:
        return False
    return True


def build_caps(*, only: set[str], skip: set[str]) -> list[str]:
    out: list[str] = []
    for spec in CAP_SPECS:
        name, L, W, H, term_frac, body_mat, cap_mat = spec
        if not _should_build(name, only=only, skip=skip):
            continue
        target = PARTS_DIR / f"{name}.FCStd"
        _backup(target)
        t0 = time.time()
        path = build_cap_part(
            name=name, L=L, W=W, H=H, term_frac=term_frac,
            body_material=body_mat, cap_material=cap_mat,
        )
        out.append(path)
        print(f"  [cap]   {name:18s}  {time.time() - t0:5.2f}s  {path}")
    return out


def build_blocks(*, only: set[str], skip: set[str]) -> list[str]:
    out: list[str] = []
    for spec in BLOCK_SPECS:
        name = spec["name"]
        if not _should_build(name, only=only, skip=skip):
            continue
        target = PARTS_DIR / f"{name}.FCStd"
        _backup(target)
        t0 = time.time()
        path = build_block_part(**spec)
        out.append(path)
        print(f"  [block] {name:18s}  {time.time() - t0:5.2f}s  {path}")
    return out


# Standalone "special" library-part builders: parts that aren't a generic
# cap/block (DXF-driven outlines + LinearPattern fingers, etc.). Each is a
# module exposing ``build()`` and a ``PART_NAME``, mirroring
# ``library/build_gpu_hypercard_pcb.py``. Registered here so a single
# ``build_all.py`` regenerates the WHOLE library (AGENTS.md section 17).
def _special_builders():
    import importlib
    mods = []
    for modname in ("library.build_ddr5_rdimm_pcb",):
        try:
            mods.append(importlib.import_module(modname))
        except Exception as e:  # pragma: no cover - missing optional dep
            print(f"  [special] SKIP {modname}: {e}")
    return mods


def build_specials(*, only: set[str], skip: set[str]) -> list[str]:
    out: list[str] = []
    for mod in _special_builders():
        name = getattr(mod, "PART_NAME", mod.__name__)
        if not _should_build(name, only=only, skip=skip):
            continue
        target = PARTS_DIR / f"{name}.FCStd"
        _backup(target)
        t0 = time.time()
        path = mod.build()
        out.append(path)
        print(f"  [special] {name:16s}  {time.time() - t0:5.2f}s  {path}")
    return out


def build_all(*, only: set[str] | None = None,
              skip: set[str] | None = None) -> list[str]:
    only = only or set()
    skip = skip or set()
    print(f"[build_all] PARTS_DIR = {PARTS_DIR}")
    if only:
        print(f"[build_all] --only filter: {sorted(only)}")
    if skip:
        print(f"[build_all] --skip filter: {sorted(skip)}")
    written: list[str] = []
    written += build_caps(only=only, skip=skip)
    written += build_blocks(only=only, skip=skip)
    written += build_specials(only=only, skip=skip)
    print(f"[build_all] wrote {len(written)} part(s)")
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", nargs="*", default=[],
                    help="Only build these part names (e.g. C0402 R0402)")
    ap.add_argument("--skip", nargs="*", default=[],
                    help="Skip these part names")
    args = ap.parse_args(argv)
    build_all(only=set(args.only), skip=set(args.skip))
    return 0


if __name__ == "__main__":
    sys.exit(main())

