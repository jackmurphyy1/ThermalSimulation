# GitHub Copilot setup for this repo — teammate quick start

This project ships its Copilot customizations **in the repo**, so a fresh
clone already has the specialized FreeCAD-modeling / Blender-rendering
assistant. Nothing to install beyond Copilot itself.

> **The full guide lives at [`.github/AGENT_SETUP.md`](../.github/AGENT_SETUP.md).**
> This page is just the pointer + the 60-second version.

## What you get (all committed, travels on clone)
- **Always-on rules** — [`.github/copilot-instructions.md`](../.github/copilot-instructions.md)
  → symlinked to the ~80-line [`AGENT_CONSTITUTION.md`](../AGENT_CONSTITUTION.md).
  The full 2,300-line [`AGENTS.md`](../AGENTS.md) stays as on-demand reference.
- **A custom agent** — `freecad-builder` (knows the build → verify → render loop).
- **Four skills** (loaded only when relevant): `freecad-part-builder`,
  `fcstd-verify`, `blender-render`, and `blender-animation`
  (⚠️ placeholder — the animation pipeline isn't built yet).
- **A `/new-part` prompt** for the scaffold → build → verify loop.

## Enable it in PyCharm (60 seconds)
1. Install/update the **GitHub Copilot** plugin and sign in.
2. Turn on **agent mode** in the Copilot chat panel. Custom agents and
   skills are in **public preview** for JetBrains — a current plugin is
   required.
3. Pick your model (recommended: the latest **Claude Opus**) in Copilot's
   model selector. The agent does not pin a model; it inherits your choice.
4. Confirm things loaded: the `freecad-builder` agent should be selectable
   (`/agent`), the skills should auto-discover (or list them), and
   `/new-part` should appear in chat.

## Try it end-to-end (one example part)
In an agent-mode chat:
```
/new-part demo --description "Demo block"
```
or just ask: *"Build me a demo part, then verify it."* The agent will
scaffold, author geometry (Sketch → Pad → Dress → Assemble, Params-driven),
and run the verification gate — all via `agent_tools.py` with the FreeCAD
venv (`~/.venvs/freecad-parametric-3.11/bin/python`). It won't tell you it's
done until `agent_tools.py check demo --json` returns `"ok": true`.

## Proposing changes (so improvements flow to everyone)
The customizations are normal files in the repo — edit them and open a PR:
- Tweak a workflow/persona → `.github/agents/freecad-builder.agent.md`
- Add/adjust a playbook → `.github/skills/<name>/SKILL.md`
- Change an always-on rule → `AGENT_CONSTITUTION.md` (keep it short; deep
  detail belongs in a skill or an `AGENTS.md` section it cites)
- Deep reference → `AGENTS.md` (the canonical source; **do not duplicate**
  its content into the skills — extract and cite by section, per its §18)
