# Repository structure & what is (not) versioned

This repo follows one rule: **version SOURCE, not generated artifacts.**
Anything a script can recreate is a local *cache*, not source, and is
kept out of git so the repo stays small and fast to clone for the whole
team. (See `.gitignore`.)

## The pipeline — 3 stages, outputs become the next stage's inputs

```
   Stage 1: FreeCAD            Stage 2: Blender render        Stage 3: Blender animation
   ----------------            ----------------------         --------------------------
   build_<part>.py    ──▶      render_<part>.py      ──▶      animate_<part>.py
   (sketch→pad→...)            (.FCStd → .blend/.png)         (.blend → frames → .mp4)

   inputs:  vendor STEP,       inputs:  stage-1 .FCStd        inputs:  stage-2 .blend
            logos, library              + user brief                   + user brief
   output:  .FCStd assembly    output:  .blend + .png         output:  frames + .mp4
```

Each stage's **script** is the deliverable we version. Each stage's
**binary output** is regenerable and therefore a cache.

## What IS versioned (committed to git, large ones via Git LFS)

| Kept in git | Where | Why |
|---|---|---|
| All Python (the IP) | repo root, `library/`, `src/` | the actual value |
| Shared component library | `library/parts/*.FCStd` | every assembly links these; a common, reusable baseline |
| Non-regenerable inputs | `projects/<part>/inputs/`, `projects/_shared/`, `docs/` (vendor parts) | source material that no script can recreate (vendor STEP, logos, reference photos, datasheets) |
| Per-part docs | `projects/<part>/README.md`, `RENDER_BRIEF.md` | how to build/render the part |

## What is NOT versioned (git-ignored; regenerate or pull from a Release)

| Ignored | Pattern | Recreate with |
|---|---|---|
| Generated assemblies / models | `/output/`, `/models/`, `projects/*/output/`, `parts/*/_artifacts/` | `build_<part>.py` |
| Render scenes & images | `projects/*/renders/`, `*.blend`, `*.blend1` | `render_<part>.py` |
| Animation frames & movies | `**/turntable_frames/`, `*.mp4` | `animate_<part>.py` |
| FreeCAD autosave backups | `*.FCBak`, `*.bak`, `*.FCStd1` | (transient) |
| STEP/STP exchange files | `*.step`, `*.stp` | `export_step.py` |
| Third-party texture packs | `projects/_textures/` | re-download (licensed) |

These files still live on your disk after a build — they are just not
tracked. A teammate who needs a built assembly either runs the build
script or downloads the official artifact from a GitHub Release.

## Per-part layout

```
projects/<part>/
├── README.md            # what it is, build command, gotchas      [versioned]
├── RENDER_BRIEF.md      # the photoreal render spec                [versioned]
├── inputs/              # vendor STEP, logos, photos, datasheets   [versioned]
├── output/    ─┐
├── renders/    ├─ generated → GIT-IGNORED (regenerable cache)
└── _artifacts/ ┘  (go-forward consolidated home: cad/ renders/ anim/)
```

`project_paths.py` resolves every asset by *(part, filename)*, so
builders never hard-code paths and the ignored/kept split is enforced
centrally.

## Why this layout (measured)

The first import tracked ~395 MB (472 files) because it included
generated `.blend` (208 MB) and assembly `.FCStd` duplicated 3× across
`output/`, `models/`, and `projects/<part>/output/`. Removing the
regenerable artifacts dropped the tracked tree to **~47 MB (310
files)** with no loss of source — every binary that left the repo is
reproducible from a versioned script.

## Sharing built deliverables with non-builders

For people who need the final renders/models without running FreeCAD or
Blender, publish them on a **GitHub Release** (or an external artifact
bucket / DVC remote) rather than committing them. This keeps clone size
small while still distributing the deliverables.
