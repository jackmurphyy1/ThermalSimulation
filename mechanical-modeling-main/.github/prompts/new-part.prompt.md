---
mode: agent
description: Scaffold and build a brand-new parametric part end-to-end.
---

# New part

Create a new FreeCAD parametric part following the project conventions
(AGENT_CONSTITUTION.md + the `freecad-part-builder` skill).

Ask me for the part name and a one-line description if I didn't give
them, then:

1. Scaffold it:
   `python agent_tools.py new-part ${input:name} --description "${input:description}"`
2. Open `build_${input:name}.py` and replace the placeholder `Block`
   body with the real geometry I describe — Sketch → Pad/Pocket → Dress,
   every dimension in the `Params` spreadsheet, bound via
   `setExpression`. Use `App::Link` arrays for any repeats and wrap
   everything in the `Assembly::AssemblyObject` → `App::Part` hierarchy.
3. Build + verify in one shot:
   `python agent_tools.py make ${input:name}`
4. If `check` reports `"ok": false`, read each failing line, fix the
   builder, and re-run `make` until it passes. Do NOT ask me to open
   FreeCAD until `check` is green.
5. Summarise: what was built, the world bbox of each part vs the
   `Params` values, and the path to the `.FCStd`.

Reference material I provide goes in `projects/${input:name}/inputs/`;
resolve it with `project_paths.input_path("${input:name}", "<file>")`.

