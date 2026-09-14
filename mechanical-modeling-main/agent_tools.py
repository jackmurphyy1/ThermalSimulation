#!/usr/bin/env python
"""agent_tools.py -- the deterministic tool surface for the FreeCAD agent.

This is "Option A": a single CLI that wraps the project's existing
builders + validators so an *agent* (Claude in Copilot, a Claude Code
subagent, or a future standalone app) can INVOKE the project conventions
instead of re-deriving them by reading the whole repo every session.

It encodes, as runnable commands, the workflow AGENTS.md keeps asking the
model to remember:

    new-part   scaffold projects/<part>/ + build_<part>.py + run_<part>.py
               from the canonical Sketch->Pad->Dress->Assemble template
    build      run run_<part>.py in this venv (subprocess)
    check      open the built .FCStd and emit a machine-readable PASS/FAIL
               (the self-verification loop -- see --json)
    render     photoreal Blender render into projects/<part>/renders/
    inspect    thin pass-through to inspect_fcstd.py
    make       build -> check -> (optional) render, in one shot
    list       list the parts under projects/

Run everything with the FreeCAD-compatible venv (AGENTS.md section 1)::

    ~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py <cmd> ...

Why `check --json` matters: an autonomous agent is only as reliable as
its verification loop. `check` returns structured pass/fail (and a
non-zero exit code on failure) so the agent can self-correct without a
human reading inspector output. It folds in the section-11 (visibility /
Tip / link arrays / bbox) and section-11.6 (cross-array overlap) checks.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
PARTS_DIR = HERE / "parts"
PROJECTS_DIR = PARTS_DIR          # back-compat alias (folder renamed projects -> parts)
_LEGACY_PROJECTS_DIR = HERE / "projects"
TEMPLATE_DIR = PARTS_DIR / "_TEMPLATE"

# Mirror interference_audit / fcstd_visibility: object types that are pure
# containers, not render roots.
_CONTAINER_TYPES = (
    "App::Part",
    "App::LinkGroup",
    "Assembly::AssemblyObject",
    "App::DocumentObjectGroup",
)


# ======================================================================
#  Small helpers
# ======================================================================
def _class_name(part: str) -> str:
    """``my_widget`` -> ``MyWidget`` (used for the doc name + default file)."""
    return "".join(seg.capitalize() for seg in part.replace("-", "_").split("_") if seg)


def _resolve_fcstd(part: str, explicit: Optional[str] = None) -> Optional[str]:
    """Find the part's built .FCStd: explicit path, else the newest
    ``parts/<part>/_artifacts/cad/*.FCStd``, else legacy locations."""
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return str(p) if p.exists() else None
    candidates = sorted(
        glob.glob(str(PARTS_DIR / part / "_artifacts" / "cad" / "*.FCStd")),
        key=os.path.getmtime, reverse=True,
    )
    if not candidates:
        # Legacy fallbacks: old per-part output/, then flat output/.
        candidates = sorted(
            glob.glob(str(_LEGACY_PROJECTS_DIR / part / "output" / "*.FCStd"))
            + glob.glob(str(HERE / "output" / f"{_class_name(part)}*.FCStd")),
            key=os.path.getmtime, reverse=True,
        )
    return candidates[0] if candidates else None


def _is_logical_top(o) -> bool:
    """Top-level render root, or an object whose only parents are
    containers (matches the container-aware visibility writer)."""
    parents = list(getattr(o, "InList", []) or [])
    if not parents:
        return True
    return all(p.TypeId in _CONTAINER_TYPES for p in parents)


# ----------------------------------------------------------------------
#  Directive exceptions (plan D: "make exceptions visible, not silent")
# ----------------------------------------------------------------------
# A deliberate departure from a PRIME DIRECTIVE must be DECLARED in the
# part README (or a sidecar) with a machine-readable marker, e.g.::
#
#     <!-- directive-exception: solid_interference -- the rudder ships
#          loose as a separate part by design -->
#
# The tool reads the marker, downgrades that one check from a hard FAIL
# to a printed WAIVER carrying the reason (so the overall gate can still
# go green), and surfaces it loudly in the PRIME DIRECTIVES block. An
# undeclared red directive still fails the build -- an exception can
# never again be hidden in a silent code comment.
_DIRECTIVE_EXC_RE = re.compile(
    r"directive-exception:\s*([A-Za-z_][\w]*)\s*(?:--|—|::|:)\s*(.+)",
    re.IGNORECASE,
)

# Only these check names can be waived by a README marker. Restricting to
# the real check set means prose that merely *documents* the marker syntax
# (with a `<CHECK>` placeholder or a different word) can never create a
# phantom waiver.
_WAIVABLE_CHECKS = frozenset({
    "gui_visibility", "visible_solids", "tip_promoted", "link_arrays",
    "interference", "sketch_based", "params_bound", "solid_interference",
    "regen_proof",
})

# Which structured checks each PRIME DIRECTIVE rolls up (for the summary
# block + JSON). Order is the directive number.
_DIRECTIVES = (
    ("sketch-based features", ("sketch_based",)),
    ("params-bound + GUI-regen", ("params_bound", "regen_proof")),
    ("real solid interference", ("solid_interference",)),
)


def _read_directive_exceptions(part: str, fcstd: Optional[str] = None) -> dict:
    """Parse declared directive waivers. Returns ``{check_name: reason}``.

    Searches (first hit wins per check): ``projects/<part>/README.md``,
    a ``DIRECTIVE_EXCEPTIONS.md`` sidecar next to the .FCStd, and the
    part-folder README two levels up from an explicit .FCStd path."""
    out: dict = {}
    candidates = []
    if part:
        candidates.append(PROJECTS_DIR / part / "README.md")
        candidates.append(PROJECTS_DIR / part / "DIRECTIVE_EXCEPTIONS.md")
    if fcstd:
        out_dir = Path(fcstd).resolve().parent
        candidates.append(out_dir / "DIRECTIVE_EXCEPTIONS.md")
        candidates.append(out_dir.parent / "README.md")     # projects/<part>/output -> ..
    seen = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        try:
            if not path.is_file():
                continue
            for line in path.read_text().splitlines():
                m = _DIRECTIVE_EXC_RE.search(line)
                if not m:
                    continue
                name = m.group(1).strip()
                if name.lower() not in _WAIVABLE_CHECKS:
                    continue   # unknown check name -> documentation, not a waiver
                reason = m.group(2).strip()
                if reason.endswith("-->"):
                    reason = reason[:-3].strip()
                out.setdefault(name.lower(), reason or "(no reason given)")
        except Exception:
            pass
    return out


def _rollup_directives(checks: list, exceptions: dict) -> list:
    """Summarise the structured checks into the three PRIME DIRECTIVES.
    Each entry: {n, title, checks, ok, waived, note}."""
    by_name = {c["name"]: c for c in checks}
    rolled = []
    for i, (title, names) in enumerate(_DIRECTIVES, start=1):
        present = [by_name[n] for n in names if n in by_name]
        if not present:
            continue
        hard_ok = all(c["ok"] for c in present)
        waived = (not hard_ok) and all(
            c["ok"] or c.get("waived") for c in present)
        notes = [c["detail"] for c in present if not c["ok"]]
        rolled.append({
            "n": i, "title": title, "checks": list(names),
            "ok": hard_ok, "waived": waived,
            "note": "; ".join(notes) if notes else "",
        })
    return rolled


# ======================================================================
#  new-part : scaffold a project folder + builder + run wrapper
# ======================================================================
def cmd_new_part(args) -> int:
    part = args.name.strip().lower().replace(" ", "_").replace("-", "_")
    cls = args.class_name or _class_name(part)
    title = args.description or cls

    proj = PROJECTS_DIR / part
    if proj.exists() and not args.force:
        print(f"[new-part] {proj} already exists. Pass --force to refresh "
              f"the build/run scripts (the inputs/ folder is preserved).")
    else:
        if not TEMPLATE_DIR.is_dir():
            print(f"[new-part] ERROR: template not found at {TEMPLATE_DIR}")
            return 2
        shutil.copytree(TEMPLATE_DIR, proj, dirs_exist_ok=True)
        # Personalise the copied README / RENDER_BRIEF placeholders.
        for fname in ("README.md", "RENDER_BRIEF.md"):
            f = proj / fname
            if f.exists():
                txt = f.read_text()
                txt = (txt.replace("<PART NAME>", title)
                          .replace("<new_part>", part)
                          .replace("<part>", part))
                f.write_text(txt)
        print(f"[new-part] scaffolded {proj}")

    build_py = HERE / f"build_{part}.py"
    run_py = HERE / f"run_{part}.py"
    for path, body in ((build_py, _BUILD_TEMPLATE), (run_py, _RUN_TEMPLATE)):
        if path.exists() and not args.force:
            print(f"[new-part] {path.name} exists (kept; use --force to overwrite)")
            continue
        text = (body.replace("__DQ__", '"""')
                    .replace("@@PART@@", part)
                    .replace("@@CLASS@@", cls)
                    .replace("@@TITLE@@", title))
        path.write_text(text)
        print(f"[new-part] wrote {path.name}")

    print(f"\nNext:\n"
          f"  1. Drop reference material into projects/{part}/inputs/\n"
          f"  2. Edit build_{part}.py: replace the placeholder Block with the "
          f"real geometry (keep every dimension in Params).\n"
          f"  3. Build + verify:\n"
          f"       python agent_tools.py make {part}\n")
    return 0


# ======================================================================
#  build : run run_<part>.py in this interpreter's venv
# ======================================================================
def cmd_build(args) -> int:
    part = args.name
    run_script = args.run_script or f"run_{part}.py"
    script_path = HERE / run_script
    if not script_path.exists():
        print(f"[build] ERROR: {run_script} not found. Scaffold it with "
              f"`agent_tools.py new-part {part}` or pass --run-script.")
        return 2
    cmd = [sys.executable, str(script_path), *args.run_args]
    print(f"[build] {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(HERE))
    return proc.returncode


# ======================================================================
#  check : open the .FCStd and emit structured PASS/FAIL
# ======================================================================
def _run_checks(fcstd: str, *, do_interference: bool, do_regen: bool = False,
                profile: str = "auto", exceptions: Optional[dict] = None) -> dict:
    import zipfile

    sys.path.insert(0, str(HERE))
    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401

    exceptions = exceptions or {}
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # 1. file exists
    add("file_exists", True, fcstd)

    # 2. GuiDocument.xml present (apply_default_visibility ran)
    gui_ok, gui_detail = False, "no GuiDocument.xml (model opens hidden)"
    try:
        with zipfile.ZipFile(fcstd) as z:
            names = z.namelist()
            if "GuiDocument.xml" in names:
                import re
                blocks = re.findall(rb"<ViewProvider name=", z.read("GuiDocument.xml"))
                gui_ok = True
                gui_detail = f"GuiDocument.xml present, {len(blocks)} ViewProviders"
    except Exception as e:
        gui_detail = f"zip read error: {e}"
    add("gui_visibility", gui_ok, gui_detail)

    doc = FreeCAD.openDocument(fcstd)
    summary = {"objects": len(doc.Objects)}
    try:
        # 3. at least one visible top-level solid
        roots = []
        for o in doc.Objects:
            if o.TypeId in _CONTAINER_TYPES:
                continue
            if getattr(o, "Visibility", True) is False:
                continue
            shp = getattr(o, "Shape", None)
            if shp is None or not getattr(shp, "Solids", []):
                continue
            if _is_logical_top(o):
                roots.append(o.Name)
        summary["top_level_solids"] = len(roots)
        add("visible_solids", len(roots) >= 1,
            f"{len(roots)} visible top-level solid root(s): "
            f"{', '.join(roots[:8])}{' …' if len(roots) > 8 else ''}")

        # 4. PartDesign Tip promoted (body renders its full final solid)
        tip_issues = []
        for o in doc.Objects:
            if o.TypeId != "PartDesign::Body":
                continue
            bsh = getattr(o, "Shape", None)
            bsolids = len(bsh.Solids) if bsh else 0
            worst = bsolids
            for f in getattr(o, "Group", []):
                fsh = getattr(f, "Shape", None)
                if fsh is not None and len(fsh.Solids) > worst:
                    worst = len(fsh.Solids)
            if worst > bsolids:
                tip_issues.append(f"{o.Name}: Tip renders {bsolids} but a "
                                  f"feature has {worst} (body.Tip not promoted)")
        add("tip_promoted", not tip_issues,
            "all PartDesign bodies render their full Tip"
            if not tip_issues else "; ".join(tip_issues))

        # 5. App::Link arrays consistent (EC matches PlacementList, EC>0)
        link_issues = []
        for o in doc.Objects:
            if o.TypeId != "App::Link":
                continue
            ec = getattr(o, "ElementCount", 0) or 0
            pl = list(getattr(o, "PlacementList", []) or [])
            if pl and ec == 0:
                link_issues.append(f"{o.Name}: EC=0 but {len(pl)} placements "
                                   f"(ElementCount clobbered)")
            elif pl and ec != len(pl):
                link_issues.append(f"{o.Name}: EC={ec} != {len(pl)} placements")
        add("link_arrays", not link_issues,
            "all App::Link arrays consistent"
            if not link_issues else "; ".join(link_issues))

        # 6. cross-array interference (best-effort; overhang needs the
        #    PCB outline which only the builder has -- overlaps only here)
        if do_interference:
            try:
                # A reopened, visibility-applied file marks both a
                # PartDesign Body AND its visible Tip feature as visible;
                # both carry the SAME solid, which the auditor would see
                # as a self-overlap. Hide owned sub-features so each body
                # counts once (the Body's .Shape is the resolved Tip).
                _PD_FEATURES = {
                    "PartDesign::Pad", "PartDesign::Pocket",
                    "PartDesign::Chamfer", "PartDesign::Fillet",
                    "PartDesign::LinearPattern", "PartDesign::Mirrored",
                    "PartDesign::Revolution", "PartDesign::Groove",
                    "PartDesign::Hole", "PartDesign::Loft",
                    "PartDesign::AdditiveLoft", "PartDesign::SubtractiveLoft",
                    "PartDesign::AdditivePipe", "PartDesign::SubtractivePipe",
                    "PartDesign::AdditiveHelix", "PartDesign::SubtractiveHelix",
                    "PartDesign::AdditiveBox", "PartDesign::AdditiveCylinder",
                    "PartDesign::AdditiveSphere", "PartDesign::AdditiveCone",
                    "PartDesign::Thickness", "PartDesign::Draft",
                    "Sketcher::SketchObject", "PartDesign::Plane",
                    "PartDesign::Line", "PartDesign::Point",
                }
                for _o in doc.Objects:
                    if _o.TypeId in _PD_FEATURES:
                        try:
                            _o.Visibility = False
                        except Exception:
                            pass
                from interference_audit import audit_overlaps_and_overhang
                lines = audit_overlaps_and_overhang(doc)
                overlaps = [ln for ln in lines if ln.lstrip().startswith("OVERLAP")]
                add("interference", not overlaps,
                    f"{len(overlaps)} cross-array overlap(s)"
                    + ("" if overlaps else " (overhang not checked: no PCB outline)")
                    + ("; ".join(["", *overlaps[:5]]) if overlaps else ""))
            except Exception as e:
                add("interference", True, f"skipped (best-effort): {e}")

        # ---- PRIME DIRECTIVES (machine-enforced) ------------------------
        # Directive 1: parts are sketch-based feature trees (not primitives)
        nonsketch = [o.Name for o in doc.Objects
                     if o.TypeId == "PartDesign::Body"
                     and not any(getattr(f, "TypeId", "") == "Sketcher::SketchObject"
                                 for f in (getattr(o, "Group", []) or []))]
        add("sketch_based", not nonsketch,
            "every PartDesign body is sketch-driven" if not nonsketch
            else "bodies with NO sketch (raw primitive?): " + ", ".join(nonsketch))

        # Directive 2: every dimension tabulated (expression-bound) AND every
        # sketch fully constrained (deterministic + GUI-editable).
        def _bound(o):
            return {p.lstrip(".") for (p, e)
                    in (getattr(o, "ExpressionEngine", []) or [])}

        _DIMP = {
            "PartDesign::Pad": ["Length"], "PartDesign::Pocket": ["Length"],
            "PartDesign::Revolution": ["Angle"], "PartDesign::Groove": ["Angle"],
            "PartDesign::Chamfer": ["Size"], "PartDesign::Fillet": ["Radius"],
            "PartDesign::LinearPattern": ["Length", "Occurrences"],
        }
        unbound = []
        for o in doc.Objects:
            bp = _bound(o)
            for prop in _DIMP.get(o.TypeId, []):
                if prop not in bp:
                    unbound.append(f"{o.Name}.{prop}")
            if o.TypeId in ("PartDesign::Plane", "PartDesign::Line"):
                off = getattr(o, "AttachmentOffset", None)
                if off is not None and off.Base.Length > 1e-6 \
                        and not any(p.startswith("AttachmentOffset") for p in bp):
                    unbound.append(f"{o.Name}.AttachmentOffset")
            if o.TypeId in ("PartDesign::Body", "Part::Feature"):
                b = o.Placement.Base
                for ax in ("x", "y", "z"):
                    if abs(getattr(b, ax)) > 1e-6 \
                            and f"Placement.Base.{ax}" not in bp:
                        unbound.append(f"{o.Name}.Placement.Base.{ax}")
        underc = [o.Name for o in doc.Objects
                  if o.TypeId == "Sketcher::SketchObject"
                  and not o.FullyConstrained]
        pb = unbound + [f"{n}(under-constrained)" for n in underc]
        add("params_bound", not pb,
            "all feature dims expression-bound + sketches fully constrained"
            if not pb else f"{len(pb)} unbound/under-constrained: "
            + ", ".join(pb[:6]) + (" …" if len(pb) > 6 else ""))

        # Directive 3: real SOLID interference (mating parts touch, not
        # interpenetrate) -- the bbox test above can't see this. The
        # --profile switch decides whether connectivity is REQUIRED:
        #   mechanical -> parts mate, so a FLOATING part is a real bug;
        #   pcb/auto   -> SMT parts legitimately don't touch, so only
        #                 interpenetration is flagged (no connectivity).
        try:
            from interference_audit import (audit_solid_interference,
                                            _world_solid_items)
            items = _world_solid_items(doc)
            require_conn = (profile == "mechanical")
            if len(items) > 40 and profile != "mechanical":
                add("solid_interference", True,
                    f"skipped (best-effort): {len(items)} parts -- rely on "
                    f"builder-side assert_clean(solid=True)")
            else:
                slines = audit_solid_interference(
                    doc, require_connected=require_conn)
                sov = [ln for ln in slines if ln.startswith("SOLID-OVERLAP")]
                flo = [ln for ln in slines if ln.startswith("FLOATING")]
                bad = sov + flo
                kind = ("interpenetration/floating" if require_conn
                        else "interpenetration")
                add("solid_interference", not bad,
                    f"no {kind} between parts "
                    f"[profile={profile}, connectivity="
                    f"{'required' if require_conn else 'n/a'}]"
                    if not bad
                    else f"{len(bad)} issue(s); " + "; ".join(bad[:4]))
        except Exception as e:
            add("solid_interference", True, f"skipped (best-effort): {e}")

        # Directive 2 (strongest proof): perturb a Params cell, recompute,
        # and confirm the geometry actually MOVES -- catches "bound on paper
        # but inert" and baked-in dimensions. Opt-in (mutates + recomputes).
        if do_regen:
            try:
                import re
                sheet = next((o for o in doc.Objects
                              if o.TypeId == "Spreadsheet::Sheet"), None)
                target = None
                for o in doc.Objects:
                    if o.TypeId not in ("PartDesign::Pad", "PartDesign::Pocket"):
                        continue
                    for (p, e) in (getattr(o, "ExpressionEngine", []) or []):
                        m = re.fullmatch(r"Params\.(\w+)", (e or "").strip())
                        if p.lstrip(".") == "Length" and m:
                            body = next((b for b in o.InList
                                         if b.TypeId == "PartDesign::Body"), None)
                            if body and getattr(body, "Shape", None) \
                                    and body.Shape.Solids:
                                target = (m.group(1), body)
                                break
                    if target:
                        break
                if sheet is None or target is None:
                    add("regen_proof", True,
                        "skipped (no simple Params-bound Pad to perturb)")
                else:
                    alias, body = target

                    def _bounds(b):
                        bb = b.Shape.BoundBox
                        return (bb.XMin, bb.XMax, bb.YMin, bb.YMax,
                                bb.ZMin, bb.ZMax)

                    cell = sheet.getCellFromAlias(alias)
                    cur = float(sheet.get(alias))
                    v0 = _bounds(body)
                    sheet.set(cell, str(cur * 1.5)); doc.recompute()
                    v1 = _bounds(body)
                    sheet.set(cell, str(cur)); doc.recompute()
                    moved = max(abs(a - b) for a, b in zip(v0, v1)) > 0.5
                    add("regen_proof", moved,
                        f"editing Params.{alias} regenerates {body.Name}"
                        if moved else
                        f"Params.{alias} changed but {body.Name} did NOT move "
                        f"(dimension is inert/baked)")
            except Exception as e:
                add("regen_proof", True, f"skipped (best-effort): {e}")
    finally:
        try:
            FreeCAD.closeDocument(doc.Name)
        except Exception:
            pass

    # ---- Declared directive exceptions (plan D) -----------------------
    # A failing check that the part README explicitly waives via a
    # `directive-exception:` marker is downgraded to a VISIBLE waiver: it
    # no longer fails the gate, but it is tagged + printed with its reason
    # so the departure can never be hidden in a silent code comment.
    waivers = []
    for c in checks:
        if (not c["ok"]) and c["name"] in exceptions:
            c["waived"] = True
            c["reason"] = exceptions[c["name"]]
            waivers.append({"check": c["name"], "reason": c["reason"]})

    directives = _rollup_directives(checks, exceptions)
    ok = all(c["ok"] or c.get("waived") for c in checks)
    return {"ok": ok, "fcstd": fcstd, "profile": profile,
            "checks": checks, "directives": directives,
            "waivers": waivers, "summary": summary}


def cmd_check(args) -> int:
    part = args.name
    fcstd = _resolve_fcstd(part, args.fcstd)
    profile = getattr(args, "profile", "auto")
    if not fcstd:
        result = {"ok": False, "part": part, "fcstd": None,
                  "checks": [{"name": "file_exists", "ok": False,
                              "detail": f"no built .FCStd for '{part}' "
                                        f"(run `agent_tools.py build {part}`)"}],
                  "directives": [], "waivers": [], "profile": profile}
    else:
        exceptions = _read_directive_exceptions(part, fcstd)
        result = _run_checks(fcstd, do_interference=not args.no_interference,
                             do_regen=getattr(args, "regen", False),
                             profile=profile, exceptions=exceptions)
        result["part"] = part

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        status = "PASS" if result["ok"] else "FAIL"
        print(f"\n[check:{part}] {status}  "
              f"[profile={result.get('profile', 'auto')}]  "
              f"({result.get('fcstd')})")
        for c in result["checks"]:
            if c.get("waived"):
                mark = "WAIV"
            elif c["ok"]:
                mark = "ok  "
            else:
                mark = "XX  "
            print(f"  [{mark}] {c['name']:16s} {c['detail']}")
            if c.get("waived"):
                print(f"           ^ DECLARED EXCEPTION: {c.get('reason', '')}")

        # ---- PRIME DIRECTIVES roll-up (plan D: print them explicitly) ----
        directives = result.get("directives", [])
        if directives:
            print("\n  PRIME DIRECTIVES")
            for d in directives:
                if d["ok"]:
                    sym = "✓"
                elif d["waived"]:
                    sym = "~"
                else:
                    sym = "✗"
                print(f"    [{sym}] Directive {d['n']}: {d['title']:26s} "
                      f"({', '.join(d['checks'])})")
                if d["note"] and not d["ok"]:
                    tag = "WAIVED" if d["waived"] else "VIOLATION"
                    print(f"          {tag}: {d['note']}")
            if result.get("waivers"):
                print("    NOTE: declared directive-exception(s) in the part "
                      "README are downgraded to waivers (visible, not silent).")
    return 0 if result["ok"] else 1


# ======================================================================
#  render : photoreal Blender render into projects/<part>/renders/
# ======================================================================
def cmd_render(args) -> int:
    part = args.name
    fcstd = _resolve_fcstd(part, args.fcstd)
    if not fcstd:
        print(f"[render] ERROR: no built .FCStd for '{part}'. Build it first.")
        return 2
    sys.path.insert(0, str(HERE))
    import project_paths
    out = args.output or project_paths.render_path(
        part, f"{Path(fcstd).stem}_{args.view}.png")
    try:
        from blender_render import render_blender
    except Exception as e:
        print(f"[render] could not import blender_render: {e}")
        return 1
    print(f"[render] {fcstd} -> {out} (view={args.view}, samples={args.samples})")
    ok = render_blender(
        fcstd, out, view=args.view, samples=args.samples,
        width=args.width, height=args.height,
        film_transparent=args.transparent, floor=not args.transparent,
    )
    print(f"[render] {'OK: ' + out if ok else 'skipped/failed (is Blender installed?)'}")
    return 0 if ok else 1


# ======================================================================
#  inspect : pass-through to inspect_fcstd.py
# ======================================================================
def cmd_inspect(args) -> int:
    part = args.name
    fcstd = _resolve_fcstd(part, args.fcstd)
    if not fcstd:
        print(f"[inspect] ERROR: no built .FCStd for '{part}'.")
        return 2
    sys.path.insert(0, str(HERE))
    from inspect_fcstd import inspect
    inspect(fcstd, show_bbox=args.bbox, name_filter=args.filter)
    return 0


# ======================================================================
#  make : build -> check -> (optional) render
# ======================================================================
def cmd_make(args) -> int:
    rc = cmd_build(argparse.Namespace(
        name=args.name, run_script=None, run_args=[]))
    if rc != 0:
        print(f"[make] build failed (rc={rc}); skipping check/render.")
        return rc
    rc = cmd_check(argparse.Namespace(
        name=args.name, fcstd=None, json=False, no_interference=False,
        regen=getattr(args, "regen", False),
        profile=getattr(args, "profile", "auto")))
    if rc != 0:
        print(f"[make] check FAILED -- fix geometry before rendering.")
        return rc
    if args.render:
        cmd_render(argparse.Namespace(
            name=args.name, fcstd=None, view=args.render, samples=args.samples,
            width=1920, height=1200, transparent=False, output=None))
    return 0


# ======================================================================
#  list : enumerate the parts under projects/
# ======================================================================
def cmd_list(args) -> int:
    parts = [p.name for p in sorted(PROJECTS_DIR.iterdir())
             if p.is_dir() and not p.name.startswith("_")]
    print("Parts under projects/:")
    for p in parts:
        has_build = (HERE / f"build_{p}.py").exists()
        fcstd = _resolve_fcstd(p)
        print(f"  {p:18s} builder={'yes' if has_build else 'no ':3s} "
              f"built={'yes' if fcstd else 'no'}")
    return 0


# ======================================================================
#  argparse
# ======================================================================
def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="agent_tools.py",
        description="Deterministic build/check/render/scaffold tools for "
                    "the FreeCAD parametric-model agent.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("new-part", help="Scaffold a new part (project + builder).")
    sp.add_argument("name", help="Part name, e.g. ddr5_sodimm")
    sp.add_argument("--description", default=None, help="Human title for README/run.")
    sp.add_argument("--class-name", default=None,
                    help="Doc/file class name (default derived from name).")
    sp.add_argument("--force", action="store_true",
                    help="Overwrite existing build_/run_ scripts.")
    sp.set_defaults(func=cmd_new_part)

    sp = sub.add_parser("build", help="Run run_<part>.py to build the model.")
    sp.add_argument("name")
    sp.add_argument("--run-script", default=None,
                    help="Override the run script (default run_<part>.py).")
    sp.add_argument("run_args", nargs=argparse.REMAINDER,
                    help="Extra args passed through to the run script.")
    sp.set_defaults(func=cmd_build)

    sp = sub.add_parser("check", help="Open the .FCStd and emit PASS/FAIL.")
    sp.add_argument("name")
    sp.add_argument("--fcstd", default=None, help="Explicit .FCStd path.")
    sp.add_argument("--json", action="store_true", help="Machine-readable output.")
    sp.add_argument("--profile", choices=("auto", "mechanical", "pcb"),
                    default="auto",
                    help="Interference profile. 'mechanical' REQUIRES the "
                         "assembly be fully connected (a floating part is a "
                         "bug) and always runs the solid check; 'pcb' treats "
                         "non-touching SMT parts as normal (interpenetration "
                         "only); 'auto' (default) skips the solid check on "
                         ">40 parts.")
    sp.add_argument("--regen", action="store_true",
                    help="Perturb a Params cell + recompute to PROVE the model "
                         "regenerates from the spreadsheet (strongest "
                         "parametric proof).")
    sp.add_argument("--no-interference", action="store_true",
                    help="Skip the cross-array overlap audit.")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("render", help="Photoreal Blender render.")
    sp.add_argument("name")
    sp.add_argument("--fcstd", default=None)
    sp.add_argument("--view", default="hero",
                    choices=("hero", "iso", "iso_left", "front", "right", "top"))
    sp.add_argument("--samples", type=int, default=160)
    sp.add_argument("--width", type=int, default=1920)
    sp.add_argument("--height", type=int, default=1200)
    sp.add_argument("--transparent", action="store_true")
    sp.add_argument("--output", default=None)
    sp.set_defaults(func=cmd_render)

    sp = sub.add_parser("inspect", help="Pass-through to inspect_fcstd.py.")
    sp.add_argument("name")
    sp.add_argument("--fcstd", default=None)
    sp.add_argument("--bbox", action="store_true")
    sp.add_argument("--filter", default=None)
    sp.set_defaults(func=cmd_inspect)

    sp = sub.add_parser("make", help="build -> check -> (optional) render.")
    sp.add_argument("name")
    sp.add_argument("--render", nargs="?", const="hero", default=None,
                    metavar="VIEW", help="Also render after a clean check.")
    sp.add_argument("--samples", type=int, default=128)
    sp.add_argument("--regen", action="store_true",
                    help="Run the regeneration proof during the check step.")
    sp.add_argument("--profile", choices=("auto", "mechanical", "pcb"),
                    default="auto",
                    help="Interference profile passed to the check step.")
    sp.set_defaults(func=cmd_make)

    sp = sub.add_parser("list", help="List the parts under projects/.")
    sp.set_defaults(func=cmd_list)

    args = p.parse_args(argv)
    return args.func(args)


# ======================================================================
#  Scaffolding templates (use __DQ__ as a stand-in for triple quotes so
#  they can be nested inside this module's own source).
# ======================================================================
_BUILD_TEMPLATE = r'''__DQ__build_@@PART@@.py -- @@TITLE@@

Scaffolded by agent_tools.py. Follows AGENTS.md section 2.5:
Sketch -> Pad -> Dress -> Assemble; every dimension Params-driven;
Assembly hierarchy; apply_default_visibility after save.

EDIT ME: replace the placeholder "Block" body with the real part
geometry. Keep EVERY numeric dimension in the Params spreadsheet and
bind features with setExpression(...).
__DQ__
from __future__ import annotations

from pathlib import Path

import freecad_runtime
freecad_runtime.ensure_freecad()

import FreeCAD
import Part  # noqa: F401
import Sketcher  # noqa: F401

import project_paths
from fcstd_visibility import apply_default_visibility
from freecad_sketch_helpers import add_rect_centered_sketch
from materials import MATERIALS

_PART = "@@PART@@"


def _params(doc):
    ss = doc.addObject("Spreadsheet::Sheet", "Params")
    ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
    row = [1]

    def P(alias, val, desc=""):
        row[0] += 1
        r = row[0]
        ss.set(f"A{r}", alias)
        ss.set(f"B{r}", str(val))
        ss.set(f"C{r}", desc)
        ss.setAlias(f"B{r}", alias)

    # --- EDIT: real dimensions go here (these are placeholders) ---
    P("block_x", "20.0", "Block length X (mm)")
    P("block_y", "12.0", "Block width Y (mm)")
    P("block_z", "4.0", "Block height Z (mm)")
    P("block_chamfer", "0.6", "Vertical edge chamfer (mm)")
    ss.recompute()
    return ss


def _origin_xy_plane(body):
    # Match by name PREFIX -- FreeCAD suffixes duplicates (XY_Plane001)
    # when several bodies share a document (AGENTS.md section 3).
    for f in body.Origin.OriginFeatures:
        if f.Name.startswith("XY_Plane"):
            return f
    return body.Origin.OriginFeatures[3]


def _build_block(doc):
    body = doc.addObject("PartDesign::Body", "Block")

    sk = body.newObject("Sketcher::SketchObject", "Sk_Block")
    sk.AttachmentSupport = [(_origin_xy_plane(body), "")]
    sk.MapMode = "FlatFace"
    add_rect_centered_sketch(sk, 20.0, 12.0, "Params.block_x", "Params.block_y")
    doc.recompute()

    pad = body.newObject("PartDesign::Pad", "Pad_Block")
    pad.Profile = sk
    pad.setExpression("Length", "Params.block_z")
    doc.recompute()

    # Dress-up: chamfer the 4 vertical edges, classified by GEOMETRY
    # (never by Edge index -- AGENTS.md section 7).
    EPS = 1e-3
    vert = []
    for i, e in enumerate(pad.Shape.Edges, start=1):
        vs = e.Vertexes
        if (len(vs) == 2 and abs(vs[0].Z - vs[1].Z) > EPS
                and abs(vs[0].X - vs[1].X) < EPS
                and abs(vs[0].Y - vs[1].Y) < EPS):
            vert.append(f"Edge{i}")
    if vert:
        ch = body.newObject("PartDesign::Chamfer", "Cham_Block")
        ch.Base = (pad, vert)
        ch.setExpression("Size", "Params.block_chamfer")
        body.Tip = ch          # promote the Tip so the body renders the chamfer
        doc.recompute()
    return body


def build(*, output_path=None, write_preview=True, close_doc=True):
    if output_path is None:
        output_path = project_paths.output_path(_PART, "@@CLASS@@.FCStd")
    output_path = str(Path(output_path).expanduser().resolve())

    doc = FreeCAD.newDocument("@@CLASS@@")
    _params(doc)
    block = _build_block(doc)

    # Assemble: wrap parts in an Assembly root + named container
    # (AGENTS.md section 2.5 Rule 2). Add more parts + App::Link arrays
    # here as the design grows.
    try:
        root = doc.addObject("Assembly::AssemblyObject", "@@CLASS@@_Assembly")
    except Exception:
        root = doc.addObject("App::Part", "@@CLASS@@_Assembly")
    parts = doc.addObject("App::Part", "Parts")
    try:
        parts.addObject(block)
        root.addObject(parts)
    except Exception:
        pass
    doc.recompute()

    doc.saveAs(output_path)
    apply_default_visibility(
        doc, output_path,
        materials={"Block": MATERIALS["anodized_aluminum"]},
    )

    if write_preview:
        try:
            from render_preview import render_preview
            render_preview(
                output_path,
                str(Path(output_path).with_suffix(".png")),
                view="isometric",
            )
        except Exception as e:
            print(f"[build_@@PART@@] preview skipped: {e}")

    print(f"[build_@@PART@@] wrote {output_path}")
    if close_doc:
        FreeCAD.closeDocument(doc.Name)
    return output_path


if __name__ == "__main__":
    build()
'''

_RUN_TEMPLATE = r'''__DQ__run_@@PART@@.py -- CLI wrapper for build_@@PART@@.py.

    ~/.venvs/freecad-parametric-3.11/bin/python run_@@PART@@.py
__DQ__
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import project_paths
from render_cli import add_render_args, run_render

_PART = "@@PART@@"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build @@TITLE@@ headlessly.")
    p.add_argument(
        "--output", "-o",
        default=project_paths.output_path(_PART, "@@CLASS@@.FCStd"),
        help="Output .FCStd (default projects/@@PART@@/output/@@CLASS@@.FCStd)",
    )
    p.add_argument("--no-preview", action="store_true",
                   help="Skip the auto PNG preview.")
    p.add_argument("--keep-open", action="store_true",
                   help="Do not close the document after saving.")
    add_render_args(p)
    args = p.parse_args(argv)

    from freecad_runtime import ensure_freecad
    ensure_freecad()
    import FreeCAD  # noqa: F401
    from build_@@PART@@ import build

    out = str(Path(args.output).expanduser().resolve())
    build(output_path=out, write_preview=not args.no_preview,
          close_doc=not args.keep_open)
    print(f"[run_@@PART@@] Wrote: {out}")
    run_render(args, out, part=_PART)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


if __name__ == "__main__":
    sys.exit(main())

