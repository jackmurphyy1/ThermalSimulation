# Agent setup — wiring this repo into Copilot's "Agent Customizations"

This folder is **Axis 1**: configuring the assistant you already use
inside GitHub Copilot. It pairs with **Axis 2** — the deterministic
tools in `agent_tools.py` at the repo root — which the agent *invokes*
instead of re-reading the whole repo every session.

## What was created

| Copilot setting | File(s) here | Purpose |
|---|---|---|
| **Define custom agents** | `.github/agents/freecad-builder.agent.md`, `.github/agents/blender-builder.agent.md` | The personas/system prompts that "already know" our conventions (model is chosen in Copilot's picker, not pinned). `freecad-builder` authors+verifies parametric geometry; `blender-builder` only renders an already-built `.FCStd` (stills + turntables). |
| **Create reusable skills** | `.github/skills/<name>/SKILL.md` (`freecad-part-builder`, `fcstd-verify`, `blender-render`, `blender-animation`*) | On-demand playbooks the agent pulls in **only when relevant** — the fix for loading 2,300 lines every time. *`blender-animation` is a documented placeholder; the animation pipeline isn't built yet. |
| **Set always-on instructions** | `../AGENT_CONSTITUTION.md` (repo root) | The ~80-line constitution applied to **every** request. |
| **Prompts** | `.github/prompts/new-part.prompt.md` | A canned task you trigger (`/new-part`) for the scaffold→build→verify loop. |

## How the pieces relate
- **Agent** = WHO is working (persona + model + allowed tools).
- **Skills** = WHAT specialised playbooks it loads, on demand.
- **Always-on instructions** = the RULES that apply to everything.
- **Prompts** = canned TASKS you trigger.
- All of them ultimately call **`agent_tools.py`** (build / check / render
  / scaffold) so conventions are *executed*, not rediscovered.

## Wiring it up (in Copilot's Agent Customizations panel)
As of mid-2026 the JetBrains/PyCharm Copilot plugin supports everything
this folder uses, all in **public preview** and only in **agent mode**:
custom agents (`.github/agents/*.agent.md`, preview since Nov 2025), agent
skills (`.github/skills/<name>/SKILL.md`, preview since Dec 2025), the
repo-wide `.github/copilot-instructions.md`, native `AGENTS.md`/`CLAUDE.md`
reading, and prompt files. Update the plugin to a current build and enable
agent mode first. (One thing JetBrains does NOT support: path-scoped
`.github/instructions/*.instructions.md` with `applyTo:` globs — that's
VS Code / Visual Studio only, so we keep all deep guidance in skills.)
Field names still vary slightly by plugin version; the file bodies are the
portable part. Conceptually:

1. **Always-on instructions →** `AGENT_CONSTITUTION.md` (~80 lines).
   - **Done already:** `.github/copilot-instructions.md` is now a symlink
     to `../AGENT_CONSTITUTION.md` (it previously pointed at the giant
     `AGENTS.md`, loading 2,300+ lines every session). `AGENTS.md` stays as
     the on-demand reference the skills cite by section number. To re-point
     it again if needed:
     ```bash
     cd .github && ln -sf ../AGENT_CONSTITUTION.md copilot-instructions.md
     ```
2. **Skills →** register/enable the four folders under `.github/skills/`:
   `freecad-part-builder`, `fcstd-verify`, `blender-render`, and
   `blender-animation` (the last is a documented placeholder — the
   animation pipeline isn't built yet). The `description:` frontmatter is
   what tells the agent *when* to load each one.
3. **Custom agents →** create/import `freecad-builder` and
   `blender-builder` from `.github/agents/*.agent.md` and confirm the tool
   list (codebase/search/edit/terminal). Use `freecad-builder` to author +
   verify parametric geometry; switch to `blender-builder` when you have a
   finished `.FCStd` and only want a photoreal render or a turntable. They
   share the `blender-render` / `blender-animation` skills, so a render
   request gets the same playbook from either. **Model:** neither agent
   pins a model — choose it (we recommend the latest Claude Opus) in
   Copilot's model selector and the agent inherits it. Adjust frontmatter
   keys only if your build's schema differs — the body (system prompt) is
   the portable part.
4. **Prompt →** `new-part` should appear as `/new-part` in chat.

## Local vs Copilot CLI
- **Local** = these customizations apply to Copilot **inside PyCharm** —
  your interactive sessions. This is what you want day-to-day.
- **Copilot CLI** = GitHub's headless/terminal agent. The same
  `agent_tools.py` commands work there unchanged, which makes the CLI the
  stepping stone toward your end goal (other users / automation). For a
  real multi-user "describe a part → get a render" product, wrap
  `agent_tools.py` behind the **Claude Agent SDK** (full control over the
  loop, cost caps, hosting with FreeCAD + Blender installed).

## Smoke test (already verified)
```bash
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py list
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py new-part demo --description "Demo"
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py make demo      # build + check
~/.venvs/freecad-parametric-3.11/bin/python agent_tools.py check demo --json
```
`check` returns a non-zero exit code on failure, so the agent (and CI,
and the future app) can gate on it.

