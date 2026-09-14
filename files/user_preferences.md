# User preferences — standing rules for this repository

These are hard rules the user has stated. Treat them as authoritative.

## FCStd GUI visibility (MANDATORY on every save)

**Rule:** Every time an `.FCStd` file is modified and saved, it MUST be returned
with proper GUI visibility. When the user opens the file in the FreeCAD GUI the
*entire model* must be visible — never an empty / black 3D view.

**Why it breaks:** Saving through `FreeCADCmd` / `freecadcmd`
(`FreeCAD.GuiUp == False`) writes **no `GuiDocument.xml`**. On reopen the GUI
defaults `App::Part` containers to hidden, so the assembly looks empty. Setting
`o.Visibility = True` does NOT fix it — that sets the App-level flag in
`Document.xml`, but the GUI reads ViewProvider visibility from
`GuiDocument.xml`, which the headless save omitted.

**What "proper visibility" means:**
- every real part -> visible (including newly added parts, e.g. copper channels, TIMs);
- every origin (`App::Origin/Line/Plane/Point`, or label matching `^Or[i]?gin`) -> hidden;
- sketches and spreadsheets (construction helpers) -> hidden;
- a valid `GuiDocument.xml` is present in the saved zip.

**How to comply (do this, do not hand-roll `doc.saveAs`):**
- In FreeCADCmd scripts, save via the wrapper:
  ```python
  from fcstd_save import save_fcstd
  save_fcstd(doc, "/abs/path/Model.FCStd")
  ```
  It calls `doc.saveAs`, then re-injects a correct `GuiDocument.xml`
  (`scripts/fix_fcstd_visibility.py`) and self-verifies.
- To repair a file that was already saved headless:
  ```bash
  python scripts/fix_fcstd_visibility.py TARGET.FCStd --donor ORIGINAL.FCStd --inplace
  # or:  python scripts/fcstd_save.py TARGET.FCStd --donor ORIGINAL.FCStd
  ```

**Definition of done (verify before saying the file is ready):**
- the saved `.FCStd` contains a `GuiDocument.xml`;
- `[verify] origins still visible=0 | parts visible=N/N`;
- render / confirm the *whole* model is present (nothing dropped or hidden),
  not just that the solver ran.

## Editing rules
- Modify the **named file the user points at, in place**. Do not spawn variant
  files (e.g. `*_CuChannels.FCstd`); keep a `*.bak_*` backup instead.
- When the user says "don't do anything" / "no", STOP immediately. Do not
  launch solves or background agents without an explicit go-ahead.

## Enforcement pointers
- Governing spec: `AGENTS_FreeCAD_Thermal_Simulation_4558.md` §2.6.
- Save wrapper: `scripts/fcstd_save.py` (use for every FCStd save).
- Visibility repair tool: `scripts/fix_fcstd_visibility.py`.
