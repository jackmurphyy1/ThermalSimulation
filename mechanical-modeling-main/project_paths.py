"""project_paths.py -- per-part asset path resolution (3-stage pipeline).

The whole repo is organised as ONE folder per deliverable part/assembly
under ``parts/<name>/`` (see STRUCTURE.md). Each part separates its
*versioned source* from its *regenerable artifacts*:

    parts/<name>/
        inputs/              versioned, NON-regenerable source
                             (vendor STEP, logos, reference photos, datasheets)
        README.md            what it is + the 3 build commands     (versioned)
        RENDER_BRIEF.md      photoreal render spec                 (versioned)
        _artifacts/          GIT-IGNORED regenerable cache:
            cad/             stage 1 (FreeCAD)  -> <name>.FCStd assemblies
            renders/         stage 2 (Blender)  -> .blend + .png
            anim/            stage 3 (Blender)  -> frame sequence + .mp4

So "output of what?" is answered by the folder itself: ``_artifacts/cad``
is the FreeCAD model, ``renders`` is the rendered images, ``anim`` is the
animation. Nothing under ``_artifacts/`` is committed -- it is rebuilt by
``build_<part>.py`` / ``render_<part>.py`` / ``animate_<part>.py``.

Builders address assets by *(part, filename)* and never hard-code paths,
e.g. ``output_path("mi350", "MI350.FCStd")`` ->
``parts/mi350/_artifacts/cad/MI350.FCStd``. Every resolver keeps LEGACY
FALLBACKS (the old ``projects/``, ``models/``, ``output/``, ``docs/``
locations) so a half-migrated checkout still finds its files.

Everything returns an absolute string path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

HERE = Path(__file__).resolve().parent

# --- Go-forward layout ------------------------------------------------
PARTS_DIR = HERE / "parts"
SHARED_DIR = PARTS_DIR / "_shared"
DOCS_DIR = HERE / "docs"                 # legacy vendor inputs (still versioned)

# --- Legacy locations, kept for FALLBACK resolution only --------------
_LEGACY_PROJECTS = HERE / "projects"
_LEGACY_MODELS = HERE / "models"
_LEGACY_OUTPUT = HERE / "output"
_LEGACY_SHARED = _LEGACY_PROJECTS / "_shared"

# --- Back-compat aliases (some modules import these names directly) ----
PROJECTS_DIR = PARTS_DIR          # old name -> new home
MODELS_DIR = _LEGACY_MODELS
OUTPUT_DIR = _LEGACY_OUTPUT


# ======================================================================
#  Directory helpers
# ======================================================================
def part_dir(part: str) -> str:
    """``parts/<part>`` (not created here)."""
    return str(PARTS_DIR / part)


def inputs_dir(part: str, *, create: bool = False) -> str:
    """``parts/<part>/inputs`` (versioned source assets)."""
    d = PARTS_DIR / part / "inputs"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return str(d)


def artifacts_dir(part: str, kind: str, *, create: bool = True) -> str:
    """``parts/<part>/_artifacts/<kind>`` (git-ignored regenerable cache).

    ``kind`` is one of ``cad`` (stage 1), ``renders`` (stage 2),
    ``anim`` (stage 3).
    """
    d = PARTS_DIR / part / "_artifacts" / kind
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return str(d)


def output_dir(part: str, *, create: bool = True) -> str:
    """Stage-1 (FreeCAD) output dir: ``parts/<part>/_artifacts/cad``."""
    return artifacts_dir(part, "cad", create=create)


def renders_dir(part: str, *, create: bool = True) -> str:
    """Stage-2 (Blender) output dir: ``parts/<part>/_artifacts/renders``."""
    return artifacts_dir(part, "renders", create=create)


def anim_dir(part: str, *, create: bool = True) -> str:
    """Stage-3 (Blender) output dir: ``parts/<part>/_artifacts/anim``."""
    return artifacts_dir(part, "anim", create=create)


# ======================================================================
#  File-path resolvers
# ======================================================================
def input_path(part: str, name: str) -> str:
    """Resolve an INPUT asset for ``part`` (versioned, non-regenerable).

    Prefers ``parts/<part>/inputs/<name>``; falls back through the
    legacy ``projects/<part>/inputs``, ``docs/`` and shared dirs so an
    un-migrated asset is still found. If none exist, returns the
    canonical (new) path so the caller's open() raises a clear error.
    """
    candidates = [
        PARTS_DIR / part / "inputs" / name,
        _LEGACY_PROJECTS / part / "inputs" / name,
        DOCS_DIR / name,
        SHARED_DIR / name,
        _LEGACY_SHARED / name,
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return str(candidates[0])


def output_path(part: str, name: str, *, create: bool = True) -> str:
    """Stage-1 OUTPUT path ``parts/<part>/_artifacts/cad/<name>`` (mkdir)."""
    return str(Path(output_dir(part, create=create)) / name)


def render_path(part: str, name: str, *, create: bool = True) -> str:
    """Stage-2 RENDER path ``parts/<part>/_artifacts/renders/<name>``."""
    return str(Path(renders_dir(part, create=create)) / name)


def anim_path(part: str, name: str, *, create: bool = True) -> str:
    """Stage-3 ANIMATION path ``parts/<part>/_artifacts/anim/<name>``."""
    return str(Path(anim_dir(part, create=create)) / name)


def find_existing(name: str, parts: Iterable[str] = ()) -> str:
    """Locate an already-built artifact named ``name``.

    Searches each candidate part's new ``_artifacts/cad`` dir, then the
    legacy ``projects/<part>/output`` and ``models/<part>`` dirs, then
    the legacy flat ``output/<name>``. Returns the first that exists,
    else the legacy flat path (a stable "build if missing" target).
    """
    for p in parts:
        for c in (
            PARTS_DIR / p / "_artifacts" / "cad" / name,
            _LEGACY_PROJECTS / p / "output" / name,
            _LEGACY_MODELS / p / name,
        ):
            if c.exists():
                return str(c)
    return str(_LEGACY_OUTPUT / name)


def shared_path(name: str) -> str:
    """Resolve a cross-part shared asset under ``parts/_shared/<name>``,
    falling back to the legacy ``projects/_shared`` then ``docs/``."""
    for c in (SHARED_DIR / name, _LEGACY_SHARED / name, DOCS_DIR / name):
        if c.exists():
            return str(c)
    return str(SHARED_DIR / name)


# ======================================================================
#  MODEL aliases -- there is no separate ``models/`` home any more; a
#  "model" is just the stage-1 (cad) artifact of a part. Kept so existing
#  callers (build_oriole_loaded, prep_oriole_*) keep working unchanged.
# ======================================================================
def model_dir(model: str, *, create: bool = True) -> str:
    """Alias of :func:`output_dir` -- ``parts/<model>/_artifacts/cad``."""
    return output_dir(model, create=create)


def model_path(model: str, name: str, *, create: bool = True) -> str:
    """Alias of :func:`output_path` -- a model is a stage-1 cad artifact."""
    return output_path(model, name, create=create)
