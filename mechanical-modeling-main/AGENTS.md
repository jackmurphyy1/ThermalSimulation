# Agent Instructions — FreeCAD Parametric Models

You are working on a Python-driven, **headless** FreeCAD pipeline that generates
parametric IC/MCAD models on macOS. This file captures hard-won knowledge from
building the AMD Versal Premium `VSVJ1760` package model. **Read this fully
before writing any FreeCAD code.**

---

## 1. Environment (non-negotiable)

| Item | Value |
|---|---|
| Project root | `/Users/nicklize/Documents/Documents - ylize-mac01/Python_Depot/Python_Depot/FreeCAD` (iCloud — do NOT put venvs or scratch files here) |
| Python venv | `~/.venvs/freecad-parametric-3.11/bin/python` (Python **3.11.14**, ABI-matched to FreeCAD) |
| FreeCAD app | `/Applications/FreeCAD.app` (1.1.1, Git 0108fd4b4) |
| FreeCAD libs | `/Applications/FreeCAD.app/Contents/Resources/lib` (added to venv via a `.pth` file by `scripts/setup_venv.sh`) |
| Scratch files | Always `/tmp/` — NEVER the project folder |

**Why 3.11, not 3.12:** FreeCAD 1.1.x on macOS ships its own Python 3.11.
`import FreeCAD` only works in an interpreter with the matching ABI. Don't try
to use 3.12 or anything else.

**Run anything FreeCAD-related as:**
```bash
~/.venvs/freecad-parametric-3.11/bin/python <script>.py
```
(or after `source ~/.venvs/freecad-parametric-3.11/bin/activate`)

**To bootstrap from scratch:** `./scripts/setup_venv.sh`.

---

## 2. The headless invocation pattern

We do NOT use FreeCAD Macros. Everything runs as a plain Python script that
imports `FreeCAD` directly:

```python
import freecad_runtime
freecad_runtime.ensure_freecad()   # injects FreeCAD's lib dir into sys.path
import FreeCAD
import Part
import Sketcher
```

- `freecad_runtime.ensure_freecad()` is idempotent and required for any script
  that doesn't live inside the FreeCAD Macro environment.
- `FreeCAD.GuiUp` is `False` headlessly. Always guard GUI code:
  ```python
  if getattr(FreeCAD, "GuiUp", False):
      obj.ViewObject.ShapeColor = (...)
  ```
- Save with `doc.saveAs(path)`. Close with `FreeCAD.closeDocument(doc.Name)`.

### Default visibility on file open — IMPORTANT
Headless saves (`doc.saveAs(path)` with `GuiUp == False`) write only
`Document.xml` and the geometry .brp files into the .FCStd zip. There is
**no** `GuiDocument.xml`. When the user opens the file in the FreeCAD GUI,
fresh ViewObjects are synthesised with type-default visibility, which for
most PartDesign features is **hidden**. The model looks empty.

Worse: even when the top-level Body is marked visible, **its Tip feature
must also be marked visible** for the body to actually render any
geometry. A PartDesign Body shows the solid associated with whichever
feature is currently visible inside it; if the Tip (the green-arrow
item) is hidden, the body renders empty.

**Always use the high-level helper** -- it walks the document and does
all of this automatically (Body visible + Tip visible + intermediate
features hidden + sketches/datums hidden + colors applied):

```python
from fcstd_visibility import apply_default_visibility

doc.saveAs(output_path)
apply_default_visibility(
    doc, output_path,
    # When a body is replaced by a document-level boolean (e.g. the
    # die's logo cut), hide the original and show the boolean result:
    superseded={"SiliconDie": "SiliconDie_Logo"},
    extra_colors={
        "Substrate":       (0.20, 0.45, 0.20),
        "StiffenerRing":   (0.72, 0.72, 0.74),
        "SiliconDie_Logo": (0.18, 0.18, 0.22),
        "DecouplingCaps":  (0.45, 0.32, 0.20),
        "BgaBalls":        (0.80, 0.78, 0.55),
    },
)
```

The low-level `write_gui_visibility(path, visibility, colors)` is still
exported for callers that need explicit per-object control, but
`apply_default_visibility` is what every new builder should call.

Both `build_vsvj1760.py` and `build_mi350.py` call this right after
`saveAs`. Do the same for every new builder. The persisted visibility
overrides FreeCAD's defaults so the user sees what we want without
manually toggling 30 visibility eyes.

The user invokes `build_vsvj1760.py` (or `run_vsvj1760.py` for the CLI flag
version) from PyCharm's ▶ button or terminal. The script must:
1. Build the model
2. Save it to `output/<name>.FCStd`
3. Inject GuiDocument.xml for default visibility (via `apply_default_visibility`)
4. Exit clean

If `__main__` and no output is written, the user opens FreeCAD and sees
nothing → frustration. **Always write the file when invoked as `__main__`.**

After regenerating, the user must `File → Close` then `File → Open` in FreeCAD.
**FreeCAD does NOT auto-refresh files changed on disk.** Tell users this.

---

## 2.5 Design philosophy — proper parts, proper assemblies (READ THIS FIRST)

This is the most important contract in the project. Every builder MUST
follow these two rules; pretty much every other section is a
specialisation of them.

### The default workflow (memorise this)

**Every part in this project is built by the same four-step recipe:**

1. **Sketch** the 2D profile on a datum plane (Sketcher constraints
   bound to `Params` aliases).
2. **Extrude** that sketch as a `PartDesign::Pad` (or `Pocket` to
   subtract) -- length bound to `Params`.
3. **Dress up** with `Chamfer` / `Fillet` features -- edges picked by
   geometric criteria (section 7), sizes bound to `Params`.
4. **Assemble** parts into the final model by wrapping them in an
   `Assembly::AssemblyObject` tree with named `App::Part` containers,
   and instancing every repeated part via `App::Link` arrays (Rule 2).

When asked to "build a part", this is the workflow. Not
`Part.makeBox`. Not a baked `Part::Compound` of primitives at
document root. **Sketch -> Extrude -> Dress -> Assemble.** Every
canonical builder in this repo (`build_vsvj1760.py`,
`build_mi350.py`, `build_mmc_sr_jr_*.py`, `build_ddr5_rdimm.py`,
`build_gpu_hypercard.py`) follows it; copy whichever is closest to
what you're building.

The only documented exceptions are (a) imported BRep references
extended via the slice/repeat workflow in section 8.5, and
(b) procedurally-placed SMT primitives from the shared component
library (section 16) -- and those library parts are themselves
parametric solids returned by a single factory function, not
arbitrary `makeBox` calls scattered through the builder.

### Rule 1 — Design *parts* as proper parametric parts

A "part" means a single physical object (a die, a stiffener ring, a
connector housing, a capacitor). Build it the way a real mechanical
engineer would, NOT as a baked solid:

* **Use `PartDesign::Body` + `Sketch` + `Pad/Pocket/Chamfer/Fillet`
  features**, not raw `Part.makeBox` glued together. Every feature
  edits the body's current solid. Section 3 has the canonical recipe.
* **EVERY SINGLE DIMENSION must be driven by a `Params` spreadsheet
  alias** -- no exceptions, no "this one's obvious", no "it's just
  a chamfer". Pad lengths, pocket depths, sketch radii, sketch
  distances, datum-plane offsets, body Placement offsets, chamfer
  sizes, fillet radii, pattern pitches, pattern counts, ball
  truncation depths, logo depths -- all of them. Every property
  binding uses ``obj.setExpression("PropertyPath", "Params.alias")``
  or ``"Params.alias * <expr>"``. The ONLY numeric literals allowed
  inside a builder are:
    1. The Spreadsheet rows themselves (the source of truth).
    2. Sketcher geometry *construction* coordinates that get
       *immediately* replaced by an expression-bound constraint
       (and even then, prefer a `Params.alias`-driven helper). Raw
       coordinates of `0` must be substituted with `0.001` per
       section 8.
    3. Indexing and counters in pure Python control flow
       (`for i in range(n_pads):`) where `n_pads = V("pad_count")`
       was pulled from `Params` first.
  Section 4 covers the spreadsheet contract. If you can't justify a
  literal under (1)/(2)/(3), it's a bug -- move it to `Params`.
* **No hard-coded numbers in feature `.PropertyName = value`
  assignments either** -- use `obj.setExpression(...)` so users can
  edit `Params` in the GUI and `Ctrl+Shift+R` to regenerate. A
  property assigned a plain Python float will NOT update when the
  spreadsheet changes; only expression-bound properties do.
* **Sketches attach to datum planes**, never to named faces
  (`"Face5"`). Datum planes survive feature reordering; face indices
  don't. Section 3 ("Datum planes are your friend").
* **Edge selection for chamfer/fillet** classifies edges by geometric
  criteria (Z equality, normal direction), not by index
  (`"Edge3"`). Section 7.
* When you need 100s/1000s of identical small features (BGA balls,
  test pads, decoupling caps), use the *instancing* helpers
  (`ball_array.build_ball_field(mode="link", ...)` /
  `pd_caps.build_pd_cap_rows(...)`), NOT a hand-rolled
  `Part.makeCompound([primitive.copy()...])`. Sections 8.7 and 8.10.

The ONLY acceptable exceptions to "feature-authored part" are:

* **Imported BRep references** that the user has explicitly told you
  to extend without re-authoring (use the slice/repeat workflow in
  section 8.5).
* **Procedurally-placed SMT primitives** on a board (capacitors,
  QFNs, etc.) where the part itself is defined by a parametric
  factory in `pcb_components.py`. These are still proper
  parametric shapes -- they just live in a function instead of a
  Body. They MUST then be instanced via `App::Link` (rule 2 below),
  not baked into a Compound.

If you find yourself writing `Part.makeBox / makeCylinder / makeSphere`
at module scope and adding it directly into a document as a
`Part::Feature`, you are almost certainly violating Rule 1. Stop and
either author it as a Body, or wrap it in a factory in
`pcb_components.py` and use it via an App::Link.

### Rule 2 — Design *assemblies* as proper assemblies with hierarchy

An "assembly" means anything that combines multiple parts into a
larger thing (a package = substrate + die + balls + caps; a board =
PCB + packages + SMT cloud). Assemblies MUST:

1. **Have an `Assembly::AssemblyObject` root** (or `App::Part` if the
   Assembly workbench is unavailable) so the FreeCAD GUI Assembly
   workbench can attach joints/mates on top of the layout.
2. **Group related children into `App::Part` containers** with names
   that reflect physical sub-assemblies, e.g. `Bare_PCB`,
   `Big_Chips`, `SMT_Top`, `SMT_Bottom`. **Never** dump everything
   at document root as a flat list of siblings. A capacitor and a
   PCB should not be peers in the tree.
3. **Instance every repeated part via `App::Link`**, not via copies
   of its geometry. One prototype (hidden `Part::Feature` or
   `PartDesign::Body`) + N `App::Link` instances with
   `ShowElement=False`, `ElementCount=N`, `PlacementList=[...]`. See
   ``build_gpu_hypercard._materialise`` and ``ball_array.py``.
4. **Use `App::LinkGroup`** to mount externally-built packages as
   rigid sub-assemblies (one `App::Link` per top-level solid in the
   source; section 8.12).

This is non-negotiable. The canonical reference is
``build_gpu_hypercard._build_hierarchy`` (section 8.14). Concretely,
the GPU HyperCard tree looks like::

    GPU_HyperCard_Assembly  (Assembly::AssemblyObject)
    +-- Bare_PCB                  (App::Part)
    |   +-- PCB                       (Part::Feature)
    |   +-- PCIe_GoldFingers          (Part::Feature)
    +-- Big_Chips                 (App::Part)
    |   +-- MI350_pkg                 (App::LinkGroup wrapping 9 Links)
    |   +-- VSVJ1760_pkg              (App::LinkGroup wrapping 12 Links)
    +-- SMT_Top                   (App::Part)
    |   +-- C0402_top                 (App::Link  EC=318  -> Proto_C0402)
    |   +-- C0201_top                 (App::Link  EC=200  -> Proto_C0201)
    |   +-- ... (one Link per footprint)
    +-- SMT_Bottom                (App::Part)
    |   +-- C0402_bottom              (App::Link  EC=240  -> Proto_C0402)
    |   +-- ... (one Link per footprint, both sides share prototypes)
    +-- Prototypes                (App::Part, hidden helper)
        +-- Proto_C0402               (Part::Feature  Visibility=False)
        +-- ...

### Why this matters concretely (measured)

Rules 1+2 are not aesthetic. On the GPU HyperCard (1576 components +
two big packages with 1760+5925 BGA balls), switching from the
"baked Compound of independent solids" pattern to "App::Link
instancing + Assembly hierarchy" produced:

| Metric | Flat + baked | Proper assembly + linked | Improvement |
|---|---|---|---|
| `.FCStd` size | 70 MB | 760 KB | **96 times smaller** |
| STEP export | 256 MB | 12.5 MB | **20 times smaller** |
| Build time | ~100 s | 3.3 s | **30 times faster** |
| Selectable objects | flat list of 11 (5 of which are 100s of unrelated solids fused into one feature) | hierarchical tree with one Link per footprint | per-component selection |

The STEP shrinks because FreeCAD's AP214 exporter emits real STEP
assembly structure (``MAPPED_ITEM`` / shared
``SHAPE_REPRESENTATION``) when the source is an Assembly tree with
App::Links -- the BRep is written once and instanced. Bake the same
geometry into a `Part::Compound` and you get N independent BReps.

### Forbidden patterns

* Top-level `Part::Compound` of 100s of disjoint solids built from
  copies of a primitive. (Use `App::Link` arrays.)
* Two unrelated objects sitting as document-root siblings just
  because they're "both parts". (Wrap them in App::Part containers
  by sub-assembly.)
* `Part::Feature` whose `Shape` is built by `Part.makeBox / Sphere /
  Cylinder` directly inside a builder script. (Author the body
  parametrically, or register a factory in `pcb_components.py`.)
* Hard-coded `0.5`, `1.27`, `40.0`, etc. anywhere in a feature
  assignment -- e.g. ``pad.Length = 0.5``, ``chamfer.Size = 0.3``,
  ``body.Placement.Base.z = 1.5``, ``sketch.setDatum(c_idx, 12.7)``,
  ``dp.AttachmentOffset.Base.z = 0.4``. Every one of these must be
  ``setExpression("...", "Params.alias")``. A property assigned a
  plain Python number is **inert** -- editing the spreadsheet in the
  GUI will not propagate to it. Treat any numeric literal outside
  the `Params` spreadsheet rows themselves as a code smell. The
  ``--no-expr`` inspector view (section 12) makes the audit easy:
  every feature property whose value can vary MUST appear in the
  ExpressionEngine listing.

### Verification before declaring success

Run after EVERY build (sections 11 + 11.5)::

    python inspect_fcstd.py output/<name>.FCStd --no-zip --no-expr

and confirm:

* Top-level objects list contains ONE assembly root (or a tiny
  number of container parts), NOT a flat list of dozens of siblings.
* App::Link arrays show ``EC=N pls=N ShowElement=False`` with N
  matching the number of placements.
* Prototype features are present and ``[hidden]``.
* Every patterned/placed object's bbox matches what you computed
  from Params (use ``--bbox``).
* **Every feature property that holds a dimension shows up in the
  ExpressionEngine listing** (no ``--no-expr`` -- you WANT to see
  the binding). If a Pad, Pocket, Chamfer, Fillet, datum plane,
  LinearPattern length/occurrences, or body Placement is missing
  from that list, it was assigned a raw number and silently became
  inert. Move it to `Params` and re-bind via `setExpression`.

---

## 2.6 Axis orientation — VERIFY Z = thickness/height on every imported part (MANDATORY)

Imported BReps (PCB exports, connector/socket/cage STEP files) almost
never land in FreeCAD with the axes we want. The most common case:
**a PCB / flat board arrives with its thickness on Y** (the board face
spans X+Z) instead of Z. If you author or extend a part from that raw
shape without re-orienting it, two things break:

1. **In-plane arcs get authored in the wrong plane.** Reconstructing
   an outline Sketch by dropping the wrong coordinate turns a clean
   half-circle (e.g. a PCIe key-notch fillet) into a jagged / 90°-
   rotated arc that is *not physically possible*. (This exact bug
   shipped on the GPU HyperCard PCB: the notch between the x1 and x16
   PCIe lobes had its half-circles rotated 90°.)
2. **Every downstream `z = board_top` placement is silently wrong**,
   so packages float in space (section 8.14 covers the re-orient).

### The rule

For any part whose canonical frame should be "XY = the broad face,
Z = thickness/height", **re-orient the source and then ASSERT it**
before authoring anything on top:

```python
# Re-orient (compose axis rotations -- never a raw 3x3, see 8.14b):
rot = FreeCAD.Placement(FreeCAD.Vector(0, 0, 0),
                        FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90.0))
shape = shape.transformed(rot.toMatrix())

bb = shape.BoundBox
ext = sorted([("X", bb.XLength), ("Y", bb.YLength), ("Z", bb.ZLength)],
             key=lambda t: t[1])
if ext[0][0] != "Z":                     # thinnest axis MUST be Z
    raise RuntimeError(
        f"axis check FAILED: thinnest axis is {ext[0][0]}, expected Z. "
        f"Fix the re-orient rotation. Extents: {ext}")
```

``library/build_gpu_hypercard_pcb.py`` does exactly this and prints
``axis check OK: Z is thickness (1.50 mm); plane = X(300.5) x Y(118.1)``.
Copy that assertion into every builder that imports a flat part.

### Arc reconstruction — use 3-point arcs, NEVER reused parameters

When you rebuild an imported outline into a `Sketcher::SketchObject`,
do **NOT** reconstruct an arc with
``Part.ArcOfCircle(Part.Circle(center, +Z, r), edge.FirstParameter,
edge.LastParameter)``. The edge's First/LastParameter are measured
against the *original* circle's XAxis; a fresh `Part.Circle` gets the
default XAxis (1,0,0), so the same parameters sweep a **different
angular segment** -> the arc comes out rotated (the jagged-notch bug).
Always reconstruct from THREE POINTS sampled on the real edge:

```python
p_start = _project(e.firstVertex().Point)
p_end   = _project(e.lastVertex().Point)
p_mid   = _project(e.valueAt(0.5*(e.FirstParameter + e.LastParameter)))
sk.addGeometry(Part.ArcOfCircle(p_start, p_mid, p_end), False)
```

`Part.ArcOfCircle(v_start, v_mid, v_end)` is parameter- and axis-
independent, so it always reproduces the true arc. Verify by
comparing the rebuilt outline's face area + perimeter to the source
top face -- they must match to <1% (the only legitimate delta is a
chamfer that trims the edge).

### The orientation in the ASSEMBLY must track the part

Because the library part is authored Z-up, the assembly mounts it at
**identity placement** (the assembly's Z is the world Z and never
changes). If a part's canonical frame ever needs a non-identity mount,
compose axis rotations (8.14b) and re-verify the mounted bbox with
``inspect_fcstd.py --bbox``. Never bake the re-orient into the
assembly instead of the part -- the part is the reusable unit.

---

## 3. PartDesign mental model (critical to internalize)

A `PartDesign::Body` has exactly **one current solid**, called the **Tip**.
Each feature in the body's tree (`Sketch`, `Pad`, `Pocket`, `Chamfer`, `Fillet`,
`Plane`, etc.) is a **snapshot of the body at one point in its construction
history**. Toggling visibility on `Pocket_Foo` shows the body "as of that
feature", which hides any other displayed snapshot of the same body — there
is only one solid to render. This often confuses users.

Implications:
- The "final" displayed part is always the **Tip** (green dot in tree). Make
  sure your last meaningful feature is the Tip.
- Multiple "real" objects in the same scene require **separate bodies**
  (`PartDesign::Body`) or **separate `Part::Feature`** objects. Pattern after
  the architecture in `build_vsvj1760.py`: `Substrate`, `StiffenerRing`,
  `SiliconDie` are three different bodies plus two `Part::Feature` compounds.

### Feature recipe (canonical)
```python
body = doc.addObject("PartDesign::Body", "MyPart")
body.setExpression("Placement.Base.z", "Params.some_offset")  # optional stack-up

# Sketch on a datum
sk = body.newObject("Sketcher::SketchObject", "Sk_Foo")
sk.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]   # XY plane
sk.MapMode = "FlatFace"
# ... add geometry & expression-linked constraints ...
doc.recompute()

pad = body.newObject("PartDesign::Pad", "Pad_Foo")
pad.Profile = sk
pad.setExpression("Length", "Params.foo_height")   # bind to spreadsheet
doc.recompute()
```

`body.Origin.OriginFeatures` indexing (verified empirically on FreeCAD 1.1.1):
- `[0]` `X_Axis`, `[1]` `Y_Axis`, `[2]` `Z_Axis`,
- `[3]` `XY_Plane`, `[4]` `XZ_Plane`, `[5]` `YZ_Plane`,
- `[6]` `Origin` (the point).

**Warning -- when multiple Bodies live in the same document, FreeCAD
suffixes duplicate names** (`X_Axis001`, `XY_Plane001`, ...). Match by
**name prefix**, never by hard index alone if you're going to do
anything other than the universal "XY_Plane for sketches" pattern.
See ``pd_caps._origin_axis`` / ``_origin_xy_plane`` for the canonical
lookup pattern. We were bitten by indexing `[1]` thinking it was X
when it was actually Y -- LinearPattern then patterned along the wrong
axis (and along Z for index `[2]`), making caps float.

### Datum planes are your friend
NEVER reference a face by name (`"Face5"`). Datum planes survive feature reordering; face indices don't. Section 3 ("Datum planes are your friend").
Always create a `PartDesign::Plane` with an expression-driven offset:
```python
dp = body.newObject("PartDesign::Plane", "DP_Top")
dp.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]
dp.MapMode = "FlatFace"
dp.setExpression("AttachmentOffset.Base.z", "Params.body_z")
```
Then attach sketches to `dp`. This is how we avoid the FreeCAD "topological
naming problem" reliably.

### Pad / Pocket direction
- `Reversed = False`: pad/pocket goes along the sketch normal (typically +Z for
  XY-attached sketches, +Y for XZ, +X for YZ).
- `Reversed = True`: opposite direction.
- `Type = 1` = "Through All".
- **Always verify**: a silently-empty pocket is the #1 cause of "I see no
  changes". Check `pocket.Shape.BoundBox` or `len(pocket.Shape.Faces)` after
  recompute — if it matches the pad's BoundBox/faces exactly, the pocket
  didn't cut anything. We hit this with `Pocket_RingOpening`; fix was to
  flip `Reversed = True`.

---

## 4. Spreadsheet-driven parameters (the project's contract)

Every dimension lives in a `Spreadsheet::Sheet` named `Params`, with cell
aliases. Use `setExpression()` to bind every feature length, distance, radius:

```python
ss = doc.addObject("Spreadsheet::Sheet", "Params")
ss.set("A1", "Parameter"); ss.set("B1", "Value"); ss.set("C1", "Description")
row = [1]
def P(alias, val, desc=""):
    row[0] += 1; r = row[0]
    ss.set(f"A{r}", alias); ss.set(f"B{r}", str(val)); ss.set(f"C{r}", desc)
    ss.setAlias(f"B{r}", alias)

P("body_x", "40.0", "Package size X (mm)")
P("derived_thing", "=body_x / 2", "...")    # expressions OK
ss.recompute()

def V(alias):
    return float(ss.get(alias))
```

Then in features:
```python
pad.setExpression("Length", "Params.body_z")            # name is alias
chamfer.setExpression("Size", "Params.ring_fillet_h")
```

Group parameters by purpose. Add derived expressions (`=expr`) at the end so
the user can override base dimensions and have derived ones follow.

The user can edit `Params` in FreeCAD's GUI and press `Ctrl+Shift+R` to
regenerate — keep this contract intact.

---

## 5. Big arrays: PartDesign vs Part::Compound

**Use `Part::Compound` of scripted primitives** when you need hundreds or
thousands of small disjoint solids (BGA balls, decoupling caps, vias).

### Why NOT PartDesign LinearPattern for 1000+ instances
We tested it. Verified:
- `PartDesign::LinearPattern` is **boolean-additive** to the body — patterning
  N disjoint instances forces an N-way OCCT boolean fuse.
- 42 × 42 = 1764 instances of a tiny pad: the X-axis pattern succeeded in
  ~0.03 s; the Y-axis pattern applied to it returned `solids=0` (silent
  failure). Even when it works, you get **one fused solid**, which is
  conceptually wrong for separate physical objects.
- A `Sketcher::SketchObject` with 1760 expression-bound circles freezes the
  Sketcher constraint solver (minutes to hours).

### The pattern that works
```python
# Build a prototype shape with Part primitives + optional booleans:
proto = Part.makeSphere(r)
cutter = Part.makeBox(3*r, 3*r, r, FreeCAD.Vector(-1.5*r, -1.5*r, r - trunc))
truncated_ball = proto.cut(cutter)   # truncated sphere (real BGA shape)

# Copy + translate into a list, then makeCompound:
solids = []
for iy in range(ny):
    for ix in range(nx):
        if (ix, iy) in excluded:
            continue
        s = truncated_ball.copy()
        s.translate(FreeCAD.Vector(fx0 + ix*pitch, fy0 + iy*pitch, ball_z))
        solids.append(s)

feat = doc.addObject("Part::Feature", "BgaBalls")
feat.Shape = Part.makeCompound(solids)
doc.recompute()
```

Speed: 1760 balls in < 1 second. Re-runs regenerate from current `Params` so
it stays "parametric in spirit" even though it's not a PartDesign feature.

---

## 6. Logo import (SVG preferred; DXF supported)

We import 2D vector logos with a **pure-Python** path so we don't need
PySide2 (which can't install in this venv on macOS ARM + Python 3.11).
Two importers exist, both returning `Part` geometry in the XY plane at the
file's native coordinates (you then scale/translate via
`Part.Shape.transformGeometry()`):

| Module | Reads | Public entry points |
|---|---|---|
| `svg_logo.py` (**preferred**) | SVG `<path>` (stdlib `xml.etree`, no deps) | `make_logo_faces` / `make_stroke_outlines` / `load_svg_logo` |
| `dxf_logo.py` | DXF SPLINE/LWPOLYLINE/LINE/ARC/CIRCLE/ELLIPSE via `ezdxf` | `make_logo_faces` / `load_dxf_shape` / `build_faces_from_wires` |

- **DO NOT** `import importDXF` / `import importSVG` — they pull Draft →
  PySide2 → fail headlessly.
- **DO NOT** `import Import` — that module is for STEP/IGES, not DXF/SVG.

### SVG vs DXF — use SVG, and why (verified on AMDInstinct)

**SVG is the more robust logo format. Recommend it to users.** The reason is
concrete, not aesthetic — it's the root cause of the AMD Instinct wordmark
rendering wrong:

A vector logo exported to **DXF** stores filled glyphs as **`HATCH`
entities**, and `dxf_logo` (correctly, by design) **skips `HATCH`** — it then
reconstructs fills from the leftover *outline* splines. Two failure modes
follow, both verified on `projects/mi350/inputs/AMDInstinct.dxf`:

1. The standalone outline splines for the filled rows contain only the
   **outer** contour (nesting depth 0 everywhere) — the glyph **counters
   (holes in A / D / R / O) live only inside the discarded `HATCH`**. So the
   "A" fills to a solid trapezoid, the "D" has no hole, "M"/"N" become blocks.
2. The `HATCH` here is `hatch_style = 2` (**IGNORE islands**, i.e. "fill the
   counters solid") — so even honouring the hatch as-authored fills the holes.
   The same file also **double-traces** each filled glyph (outline spline AND
   hatch boundary), so any naive "read everything" doubles geometry.
   Meanwhile the one row authored as **plain stroked outlines** (no hatch)
   imported perfectly — that's exactly the geometry the importer wants.

**SVG has no `HATCH` concept.** A glyph is EITHER filled
(`fill:<color>` + a `fill-rule`) OR an outline (`fill:none` + `stroke`), with
counters as plain subpaths. That maps 1:1 to "outer contour + holes → face
with holes", is deterministic, has no double-tracing, and — critically — lets
the file ITSELF declare which rows are filled vs engraved-outline (see the
filled-vs-outline rule below). DXF's only advantage is "we already read it";
that's a code gap, not a reason to prefer the format.

### Export instructions to give the user (golden rule)

Whatever the format, the art must be **text → outlines/curves, counters as
closed compound subpaths, authored consistently across all rows**. That is
the ONLY way HYPERCARD (the working row) was stored.

**SVG (recommended):**
1. Convert ALL text to outlines (Illustrator `Type ▸ Create Outlines` ⇧⌘O;
   Inkscape `Path ▸ Object to Path` ⇧⌘C). No live text must remain.
2. Mark intent per glyph/row explicitly:
   * **filled** glyphs → `fill:<solid>`, `stroke:none` (counters stay
     subpaths of a compound path),
   * **outline/engraved** glyphs → `fill:none`, `stroke:<color>` with a real
     `stroke-width` (that width is the engraved-line width).
3. Don't give one glyph both a fill and a stroke unless you want both.
4. Expand/flatten appearance; remove clip masks/effects; don't embed fonts.
5. Save Plain SVG (Inkscape) or SVG 1.1 with **Presentation Attributes**
   (Illustrator). One artwork = the whole wordmark, laid out as desired.

**DXF (only if you must):** convert text to outlines, **use NO `HATCH` /
`SOLID`** (every glyph = closed outline contour(s), counters = separate closed
contours), no duplicate/double-traced paths, flat R2018, no nested blocks.
Because a hatch-free DXF can no longer say "filled vs outline", you'd have to
tell the builder per row — which is the whole reason SVG wins.

- **Library:** `ezdxf` (DXF only, in `requirements.txt`); SVG needs no deps.
- **Helper:** `dxf_logo.py` — converts SPLINE, LWPOLYLINE, LINE, ARC, CIRCLE
  into `Part.Shape`, builds closed wires, detects nested wires as holes,
  returns a `Part.Compound` of faces.

### Critical DXF spline gotcha (we got bit by this)
DXF stores SPLINE entities with `closed=True` when the first/last control
points coincide — but the **NURBS basis is still clamped (non-periodic)**.
AutoCAD ships clamped knot vectors with `nKnots = nCP + degree + 1`. If you
pass `periodic=spline.closed` to FreeCAD's `BSplineCurve.buildFromPolesMultsKnots()`,
you get `# Poles and degree mismatch` because periodic basis expects
`nKnots = nCP + 1`.

**Always pass `periodic=False` for DXF splines.** Geometric closure is encoded
by coincident endpoints, not by the NURBS basis.

### INSERT (block reference) expansion
Many DXFs (especially exports from Illustrator/CorelDraw) wrap all geometry
in a single `INSERT` entity that references a named BLOCK. The DXF model
space then contains zero direct primitives. `load_dxf_shape()` recursively
expands `INSERT` entities via `ezdxf.entities.Insert.virtual_entities()`,
which yields the underlying geometry with the INSERT's transform
(translate / scale / rotate) already applied. Nested INSERTs are handled.
If a new DXF returns "No supported geometry found", check the entity types
first; INSERTs need this expansion.

### How we engrave a logo
1. `make_logo_faces(dxf_path)` → flat compound of filled glyphs.
2. Compute scale factor from `bbox.Width` → `Params.logo_width`.
3. Build a `FreeCAD.Matrix()` that centers, scales, and translates the
   compound onto the die top.
4. `compound.transformGeometry(m)` to apply.
5. `compound.extrude(FreeCAD.Vector(0, 0, -depth))` to make a solid tool.
6. Store as `Part::Feature` named `*_Tool`, then `Part::Cut` from the die.
   The boolean lives at the document level, not inside the die's body.
7. Hide both the un-engraved die and the tool; show only the `Part::Cut`.

This sidesteps having to put B-splines inside a `Sketcher::SketchObject`
(which is fragile) while keeping the result parametric.

### SVG import (`svg_logo.py`) — the preferred path

`svg_logo` is a self-contained, stdlib-only SVG reader (full path-data
grammar: `M/L/H/V/C/S/Q/T/A/Z`, relative + absolute; `transform` matrix/
translate/scale/rotate/skew; CSS `<style>` class resolution; viewBox y-flip
so glyphs are upright, not mirrored). Béziers convert to `Part.BezierCurve`
edges directly (affine-invariant poles), arcs are sampled.

It reuses `dxf_logo.build_faces_from_wires` for the hole/counter logic, so
**SVG and DXF holes behave identically** (even-odd nesting by true geometric
containment). Entry points:

```python
import svg_logo
# Filled glyphs -> faces with counters cut (drop-in analog of
# dxf_logo.make_logo_faces); raises if the SVG has no filled paths:
faces  = svg_logo.make_logo_faces("…/AMDInstinct.svg")
# Stroked (fill:none) glyphs -> thin ribbon faces tracing each contour:
ribbon = svg_logo.make_stroke_outlines("…/AMDInstinct.svg")     # or None
# Mixed file (both) in one pass:
res = svg_logo.load_svg_logo("…/AMDInstinct.svg")
#   res["filled"]  : Part.Compound | None   (faces, counters cut)
#   res["stroked"] : Part.Compound | None   (outline ribbon faces)
#   res["viewbox_h"], res["n_filled_wires"], res["n_stroked_wires"]
```

Verified on the user's `AMDInstinct.svg` (the `fill:#0b1012` AMD+INSTINCT row
+ the `fill:none;stroke` HYPERCARD row): 14 filled faces with **exactly the
A and D counters cut**, 14 HYPERCARD outline ribbons, aspect ratio identical
to the viewBox (no mirror/skew), all extrude to valid solids.

### Filled-vs-outline rule (respect what the file declares)

Mirror the source authoring into geometry:

* a **filled** path (`fill` != `none`) → proud/recessed **solid glyphs**
  (`load_svg_logo()["filled"]`),
* an **outline** path (`fill:none` + `stroke`) → an **outline ribbon**
  following the stroke (`load_svg_logo()["stroked"]`), width = the SVG
  `stroke-width` (override via `width_override` / `width_scale`).

Both then extrude + get the silver material, exactly like the DXF engrave
recipe above. Don't fill an outline row or outline a filled row — the file
already says which is which.

### Logo placement — size to the lid FLAT-TOP envelope + recess-aware check

A multi-row wordmark is much TALLER than an old single-line logo. Scaling the
new art to the *old* logo's width (so it matches in X) blows it up in Y and it
**overhangs into recessed pockets** of a lid/cover, sitting proud over empty
air. (This shipped on the Oriole lid: a ~96 mm-wide / ~51 mm-tall wordmark
spilled past the lid's flat band into the step recesses.)

Rules when stamping a logo onto an imported lid/cover:
1. **Measure the lid's actual flat-top envelope** in the logo region — the
   contiguous up-facing top face at the logo's Z, NOT the part bbox — and
   size the logo to fit inside it (both W and H), centred on that face.
2. **Add a recess-aware overhang check**: sample the lid's top surface on a
   grid under the logo's XY footprint (`face.isInside` on the up-facing
   top faces at the expected Z) and fail/auto-shrink if any sample point is
   over a recess or off the flat. A bounding-box check is NOT enough — the
   logo can sit inside the bbox yet over a pocket (same idea as the
   non-rectangular PCB-overhang check in section 11.6).

---

## 7. Edge selection for Chamfer / Fillet (the right way)

Edge indices (`"Edge3"`) shift after every dress-up feature is applied. Don't
hard-code them. Classify edges by **geometric criteria** every time you select:

```python
EPS = 1e-3
horiz_edges = []
for i, e in enumerate(prev_feature.Shape.Edges, start=1):
    v0, v1 = e.Vertexes[0], e.Vertexes[-1]
    if abs(v0.Z - v1.Z) < EPS:           # both endpoints at same Z
        horiz_edges.append(f"Edge{i}")
```

If you apply multiple fillet/chamfer passes, **re-classify against
`last.Shape` before each pass**, since the previous pass renumbered the
edges. See the 3-pass stiffener-ring fillet code in `build_vsvj1760.py` for
the canonical pattern.

### Apply fillets in order: largest first, then smaller, then unifying
For "smooth formed metal" look (real sheet metal stamping):
1. Large vertical-corner fillets first (they reshape the body's silhouette).
2. Smaller secondary corner fillets.
3. Horizontal rim fillets last — they blend across the previously-curved
   surfaces and produce continuous tangent transitions.

OCCT can fail or produce ugly results if you try to fillet a 3 mm radius onto
an edge that's already been rounded to 1 mm. Keep the order: dominant
geometry first.

---

## 8. Sketcher helpers (what works)

Borrowed pattern from `connectx8_housing_v8.py` (the original working macro):
- Build all geometry with `Part.LineSegment` / `Part.Circle` / `Part.Arc`.
- Constrain endpoints with `Coincident` between consecutive geometries.
- Bind positions with `DistanceX` / `DistanceY` (not `Distance`) and
  `Constraint('Radius', g, r)`. Then `sketch.setExpression(f'Constraints[{ci}]', expr)`.
- Avoid the value `0` for `DistanceX/Y` constraints — use `0.001` instead. The
  Sketcher solver degenerates at exactly 0.

See `freecad_sketch_helpers.py` for ready-to-copy helpers. Builders should
import helpers from that module instead of copy-pasting local definitions.

**Do NOT** try to put 1000+ circles in a single sketch. Hard cap is around
50 expression-bound geometries before solver time gets miserable.

---

## 8.5 Imported BRep references: slice/repeat workflow

Sometimes the only source is an imported `.FCStd` containing a single
`Part::Feature` solid with **no PartDesign history**. Example:
`docs/2-port MMC Sr-Jr.FCStd` has one object (`Solid`, label
`23151_2port`) with ~1500 faces and no sketches/bodies.

Do **not** try to reverse-engineer every face into sketches unless the user
explicitly asks for a clean-room redesign. If the task is to extend an
existing part while preserving exact features (e.g. make a 4-port version
from a 2-port adapter), use a geometry-preserving BRep workflow:

1. Open the reference file headlessly with `FreeCAD.openDocument(path)`.
2. Identify a repeating pitch cell by measurement/inspection.
   - For the MMC adapter, major conical port features are centered at
     `X=1.95` and `X=5.85`, so pitch is `3.90 mm`.
3. Slice the source solid with `shape.common(Part.makeBox(...))` into:
   - left end cap
   - one pitch-wide repeated cell
   - right end cap
4. Copy/translate the repeated cell N times.
5. Move the right end cap to the new end.
6. Fuse with `pieces[0].multiFuse(pieces[1:])` and verify:
   - `len(shape.Solids) == 1`
   - `shape.isValid() == True`
   - expected bbox length = source length + added pitch count * pitch
7. Save one final `Part::Feature` object and call
   `apply_default_visibility()`.

This pattern is implemented in `build_mmc_sr_jr_4port.py` and reused by
`build_mmc_sr_jr_6port.py`. It preserves the same outline, same between-port
details, and same port pitch without creating a fake/incorrect PartDesign
history.

---

## 8.6 PBR materials (FreeCAD 1.1+) -- always use the registry

FreeCAD 1.1 introduced a real material system (``App::PropertyMaterial`` /
``ShapeAppearance``). Headlessly we can't construct a ``Gui`` ViewObject,
but we **can** persist materials by injecting them into ``GuiDocument.xml``
the same way we inject visibility. The whole pipeline already does this:

```python
from materials import MATERIALS
from fcstd_visibility import apply_default_visibility

apply_default_visibility(
    doc, output_path,
    superseded={"SiliconDie": "SiliconDie_Logo"},
    materials={
        "Substrate":       MATERIALS["solder_mask_green"],
        "StiffenerRing":   MATERIALS["nickel_steel"],
        "SiliconDie_Logo": MATERIALS["silicon_die"],
        "DecouplingCaps":  MATERIALS["mlcc_ceramic"],
        "BgaBalls":        MATERIALS["sac305_solder"],
    },
)
```

Rules:

* **Use the registry, never hard-code RGB.** `materials.py` defines every
  IC-packaging material with PBR-correct ambient/specular/shininess. Add
  new ones there.
* `apply_default_visibility` automatically emits a fallback ``ShapeColor``
  equal to ``material.diffuse``. This means even FreeCAD <1.1 viewers
  display the right color, and 1.1+ upgrades it to the full PBR
  appearance.
* ``Material.tweak(diffuse=..., shininess=...)`` returns a shallow copy
  if a builder needs a one-off variant; do not mutate the registry.

XML serialisation lives in ``fcstd_visibility._material_xml`` and matches
the format from ``Mod/BIM/OfflineRenderingUtils.py`` (a 6-tuple
``App::PropertyMaterial`` with RGBA-packed sub-colors and float
shininess/transparency).

---

## 8.7 Big arrays the right way: ``App::Link`` with ElementCount + PlacementList

For BGA balls and any other "many copies of one shape" array, use the
shared helper in ``ball_array.py``:

```python
from ball_array import build_ball_field

balls, proto = build_ball_field(
    doc, mode="link",            # default; "compound" still available
    nx=42, ny=42, pitch=0.92,
    radius=0.30, truncation=0.10,
    excluded={(0,0), (0,41), (41,0), (41,41)},
    feature_name="BgaBalls",
)
```

What ``mode="link"`` does internally:

1. Build the prototype once as a `Part::Feature` named `BgaBalls_Proto`.
2. Create an `App::Link` named `BgaBalls` whose `LinkedObject` is the
   prototype, with:
   * `ShowElement = False` (single drawable, not N sub-objects),
   * `ElementCount = N`,
   * `PlacementList = [Placement(...), ...]`.
3. Mark the prototype hidden; the link is the visible object.

Why this matters:

* **File size:** for VSVJ1760 the .FCStd dropped from ~430 KB to
  ~210 KB; for MI350 (5925 balls) it went from ~940 KB to ~220 KB.
  The BRep is stored once. The `PlacementList` blob is a separate
  zip entry (compact binary).
* **GUI parametric:** users can change `ElementCount` or edit any single
  placement in the GUI without touching Python.
* **Selection:** the link counts as ONE selectable object, which is
  almost always what the user wants for a ball field.

Caveats:

* Some downstream consumers (importers, mesh exporters) require
  `ShowElement = True` so they can iterate elements. Toggle it then.
* `Part::Compound` mode is preserved (`build_ball_field(..., mode="compound")`)
  for the rare case a consumer can't handle links. Use the
  `--ball-mode {link,compound}` CLI flag.
* **Do NOT** try to use `Draft.makeArray` headlessly -- it pulls
  `PySide6` which isn't installable in the FreeCAD-bundled venv. Use
  raw `App::Link` exactly like `ball_array.py` does.

The visibility writer already recognises top-level `App::Link` objects
and marks them visible, and it hides the `_Proto` helper because its
`Visibility` was set to `False` during construction.

---

## 8.8 Per-face colors (DiffuseColor / App::PropertyColorList)

When a single uniform color isn't enough -- e.g. the **recessed logo
floor on the silicon die should look matte etched, while the rest of
the die stays polished** -- pass a `face_colors` mapping to
`apply_default_visibility`:

```python
# Classify each face of the engraved die: recess floor vs everything else.
polished = MATERIALS["silicon_die"].diffuse
etched   = MATERIALS["silicon_etched"].diffuse
target_z = substrate_z + die_z - logo_depth         # world Z of recess floor
tol = max(logo_depth * 0.5, 1e-3)

per_face = []
for face in logo_cut.Shape.Faces:
    n = face.normalAt(0, 0)
    cog_z = face.CenterOfMass.z
    is_recess = n.z > 0.5 and abs(cog_z - target_z) < tol
    per_face.append(etched if is_recess else polished)

apply_default_visibility(
    doc, output_path,
    materials={...},
    face_colors={"SiliconDie_Logo": per_face},
)
```

Rules:

* `len(per_face) MUST equal len(obj.Shape.Faces)` or FreeCAD will fall
  back to a single color. Verify with the inspector.
* Classify by **geometric criteria** (normal direction, CoM position),
  not face index. Face indices are unstable across recomputes.
* The visibility writer serialises the list to a separate zip entry
  named `DiffuseColor_<ObjectName>` in ABGR byte order with a 4-byte
  little-endian count header. This format was copied from
  `Mod/BIM/OfflineRenderingUtils.py` and is forward-compatible with
  FreeCAD 1.1's ShapeAppearance upgrade.
* Both VSVJ1760 (`SiliconDie_Logo`) and MI350 (`IOD_Logo`) use this
  pattern -- copy it verbatim for any other engraved face.

---

## 8.9 Auto-generated preview PNG

Every builder calls `render_preview()` after `apply_default_visibility`
to drop a 1600x1000 PNG next to the .FCStd. The renderer subprocess-
launches FreeCAD's bundled `freecadcmd` because the Coin offscreen
renderer needs a Qt/Gui-side `View3DInventor`, which the pure-Python
venv can't construct.

```python
from render_preview import render_preview
render_preview(
    "output/VSVJ1760.FCStd",
    "output/VSVJ1760.png",
    width=1600, height=1000, view="isometric",
)
```

`view` can be `"isometric" | "top" | "front" | "right" | "bottom"`.

Builder integration: there is a `write_preview=True` kwarg on `build()`
in both VSVJ1760 and MI350 builders, and a `--no-preview` flag on the
matching `run_*.py` CLI wrappers. Treat preview generation as
**best-effort** -- if `freecadcmd` is missing or GL init fails, the
build still succeeds and just skips the PNG.

`render_preview.py` is also runnable as a standalone CLI:
```bash
~/.venvs/freecad-parametric-3.11/bin/python render_preview.py \
    output/MI350.FCStd -o output/MI350_top.png --view top
```

The `freecadcmd` preview is the *workbench* render -- fast, flat-shaded,
good enough to confirm geometry/visibility. For a **marketing-grade,
photoreal** image (PBR materials, soft studio lighting, GPU ray
tracing) use the Blender bridge in section 8.9b.

---

## 8.9b Photorealistic Blender renders (the `blender_render` bridge)

`render_preview.py` answers "did the geometry build correctly?".
`blender_render.py` answers "what does it look like as a product
shot?". It bridges the FreeCAD venv to a headless **Blender** the same
way `render_preview` bridges to `freecadcmd`: it subprocess-launches
``blender --background --factory-startup --python blender_render_job.py
-- <config.json>``. **Verified working** on Blender 5.0.1 with Cycles
on the **GPU (Metal)** on Apple silicon.

### The two-file architecture (why it is split)

| File | Runs in | Responsibility |
|---|---|---|
| ``blender_render.py`` | the FreeCAD venv (`python 3.11`) | open the .FCStd, pick parts, **tessellate to meshes**, map materials, write a JSON job, launch Blender, verify the PNG |
| ``blender_render_job.py`` | **inside Blender** (`bpy`) | wipe scene, import meshes, build Principled-BSDF materials, build the studio rig (world + lights + floor + camera), render Cycles/GPU + denoise |

They CANNOT be merged: `bpy` is only importable inside Blender, and
`FreeCAD` / `MeshPart` are only importable in the FreeCAD-ABI venv.
The JSON config is the only thing that crosses the boundary.

### Pipeline (what happens on every render)

1. **Pick the same parts the user ships.** Reuses
   ``export_step.pick_export_sources(doc, include_balls=True)`` so
   hidden prototypes / superseded bodies are excluded -- the render
   shows exactly the visible top-level solids (section 8.16).
2. **Tessellate each source to a real mesh** with
   ``MeshPart.meshFromShape(LinearDeflection=lin_defl,
   AngularDeflection=ang_defl)`` and write one ``NNN__<Name>.ply``
   per object. **Why .ply, not glb/glTF:** FreeCAD's headless glTF
   export writes only node transforms -- the tessellation is done by
   the *GUI* ViewObject, which doesn't exist headlessly, so a glb
   imports into Blender as **empty nodes**. ``MeshPart`` always
   produces real triangles regardless of GUI state. The per-object
   filename preserves the Name, which is how Blender knows which
   material to apply to which part.
3. **Resolve a PBR material per object.** Each object Name is matched
   (case-insensitive substring) against ``DEFAULT_MATERIAL_RULES`` in
   ``blender_render.py`` (e.g. ``"substrate"->solder_mask_green``,
   ``"ball"->sac305_solder``, ``"die"->silicon_die``), overridable per
   call via ``material_map={"ObjName": "registry_key"}``. The chosen
   ``materials.MATERIALS[key]`` is converted with
   ``Material.as_pbr()`` -> ``{base_color, metallic, roughness,
   transmission}``. **This is why `materials.py` carries a `metallic`
   field** that FreeCAD's legacy ``App::PropertyMaterial`` ignores --
   it exists purely for this Principled-BSDF mapping (metals reflect
   the environment; dielectrics don't). ``roughness`` is derived from
   ``shininess`` (``1 - shininess``, floored at 0.04).
4. **Build a scale-invariant studio rig** (in `blender_render_job.py`):
   a vertical-gradient world for ambient + reflections, key/fill/rim/top
   area lights with energies scaled to ``R^2`` of the model's bounding
   sphere, and a soft floor at the model's Z-min. Because everything is
   sized relative to the bounding sphere it works for a 2 mm cap or a
   300 mm board with **no tuning**.
5. **Frame a hero camera** on the bounding box (lens-driven distance so
   the part fills the frame) and **render Cycles on the GPU** (Metal /
   OPTIX / CUDA / HIP / oneAPI auto-detected, CPU fallback) with
   OpenImageDenoise.

Best-effort, exactly like `render_preview`: returns ``False`` (and logs
to stderr) if Blender or the mesh export is unavailable, so a build
never crashes on a missing renderer.

### Entry points

```python
from blender_render import render_blender
render_blender(
    "output/MI350.FCStd", "output/MI350_hero.png",
    view="hero",          # hero | iso | iso_left | front | right | top
    samples=160,          # Cycles samples (quality vs time)
    width=1920, height=1200,
    material_map={"IOD_Logo": "silicon_etched"},   # optional per-object override
    lin_defl=0.03, ang_defl=0.25,                  # tessellation smoothness
    film_transparent=False, floor=True,
)
```

CLI:

```bash
# product hero shot (GPU Cycles, denoised):
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    output/MI350.FCStd -o output/MI350_hero.png --view hero --samples 256

# transparent background, no floor (for compositing):
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    output/VSVJ1760.FCStd -o output/VSVJ1760_cutout.png --transparent
```

Locating Blender: ``blender_render._find_blender()`` checks
``$BLENDER``, then ``/Applications/Blender.app/...``, then ``$PATH``.
Set ``BLENDER=/path/to/blender`` if it lives elsewhere.

### Verify the render landed (do this, like every other output)

A finished render is a **non-empty PNG**. The bridge already asserts
``returncode == 0 and os.path.getsize(png) > 0`` and prints the size.
To debug a *bad-looking* render (wrong material, black image, empty
frame), re-run with ``--keep-temp`` and invoke Blender directly on the
kept ``job.json`` so you see the in-Blender log (it prints
``imported N part meshes (M unique materials)``, the scene
``bounds center/radius``, and ``cycles device: GPU|CPU``):

```bash
~/.venvs/freecad-parametric-3.11/bin/python blender_render.py \
    output/VSVJ1760.FCStd -o /tmp/probe.png --samples 16 --keep-temp
# note the "kept temp: /var/.../blendrender_XXXX" line, then:
/Applications/Blender.app/Contents/MacOS/Blender --background \
    --factory-startup --python blender_render_job.py -- \
    /var/.../blendrender_XXXX/job.json
```

If the log shows ``cycles device: CPU`` the GPU wasn't enabled (slow
but still correct). ``imported 0 mesh objects`` means tessellation
failed (check the .FCStd has visible solids). A flat-grey part means
its Name didn't match any material rule -- add a ``material_map``
override.

### Common Blender artifacts on CAD imports (MUST prevent -- verified)

Tessellated CAD has hard edges and NO UV maps. Three artifacts WILL
appear unless prevented; all three are handled in
``blender_render_job.py`` -- recognise the *symptom -> cause* so you
don't chase the (almost always correct) FreeCAD geometry:

| Symptom in the render | Cause | Fix (in ``blender_render_job``) |
|---|---|---|
| Flat faces look **dished/curved** (e.g. a lid bows toward a recessed logo); boxes (PCB edge, BGA, fingers) look **bulging/swollen** | Blanket ``polygon.use_smooth = True`` averages normals across EVERY edge -- rounding 90° box edges and blending flat-face normals into recess walls | ``_auto_smooth(obj, angle_deg=30)`` -- smooth shading **with an angle threshold** via an ``EDGE_SPLIT`` modifier (``split_angle=30°``, pure data-API so it works headless). Coplanar faces stay flat; ≥30° edges stay crisp; balls/fillets stay smooth. |
| Brushed/anodized metal reads as **flat satin paint**, or the brush is **completely invisible** | A metallic BSDF on a bare flat face has nothing to streak the highlight; AND `_add_brushed_grain`'s Noise runs on TexCoord **Object** coords that are in **MILLIMETRES** (a ~300 mm card), so a large Mapping scale (the old `(0.18, 55, 55)`) oscillates every ~1/55 mm → sub-pixel → averages to smooth grey | ``materials.py`` carries ``anisotropic`` + ``brushed`` hints; ``_add_brushed_grain`` drives Object-coords Noise at scale **~`(0.008, 1.0, 1.1)`** (near-constant along the brush X, ~1 mm period across Y/Z) into BOTH a roughness ColorRamp (glossy↔matte streak bands) AND a lengthwise bump, plus the BSDF Anisotropic input. **Scale is in mm, not 0..1** — that was a real bug. |
| A bright/dark **star or cross radiating from the part's centre** (dark fore/aft, bright left/right) on anisotropic metal | Anisotropy needs a tangent; with no UV map the BSDF defaults to a **RADIAL tangent pinwheeling around the object origin** | ``_set_axis_tangent`` feeds the BSDF Tangent a **uniform world-axis vector** (CombineXYZ ``(1,0,0)``) so the highlight streaks along a fixed brush axis. Keep anisotropy moderate (~0.4-0.5); a real tangent reads far stronger than the broken radial default. |

**Rules of thumb:** never shade-smooth a mechanical mesh without an
angle threshold (smooth-all only suits organic/all-curved meshes), and
never enable anisotropy on UV-less CAD without pinning the tangent.
The canonical worked example is the Oriole GPU HyperCard
(``prep_oriole_render.py`` + ``run_oriole_render.py``); see the
``blender-render`` skill for the same table.

### Bright-studio "hero" renders (the Oriole MI350P look) — hard-won lessons

The Oriole hero (`run_oriole_render.py`, default `--background clear`; also
`blue`) is the worked example of a BRIGHT product-shot on a transparent (or
colour) backdrop — distinct from the moody `black`/`white` presets. Five
non-obvious things, all in `blender_render_job.py` / `materials.py`:

- **Dark metal vs bright metal = base_color, not lighting.** A metal renders
  `base_color × environment`. Put the black cover and the silver accents under
  the SAME medium world: the cover (`brushed_black_hero`, base ~0.05) reads
  black, the silver (`chrome_bright`, base ~0.9) reads bright. Don't try to
  darken the cover with a dim world — that just darkens the silver too.
- **"Black reflective, matte only from the streaks."** Keep the cover base
  GLOSSY (low roughness); let `_add_brushed_grain`'s ColorRamp cut the matte
  streak bands. A dim, concentrated environment (dim world + one bright graded
  reflector) keeps the dark mirror dark with a bright sheen sweep; a big bright
  world/softbox floods it to flat grey.
- **Flat chrome facing the camera reads DARK** (it mirrors the dark space
  behind the lens) and an **engraved** inlay mirrors its dark pocket. Fixes: a
  camera-invisible **FrontSoftbox** in the broad face's reflection cone, and/or
  make the mark **proud** (`_build_proud_logo`) instead of recessed. To show an
  engraving, a crisp **sun** catches the recess walls.
- **Backdrop compositor — Blender 5.0 renamed the AlphaOver sockets** to
  `Background/Foreground/Factor`. Wire by NAME (`_setup_backdrop_composite`);
  the old index code fed the render into *Factor* → solid-grey background.
- **View transform.** AgX (the 4.x/5.0 default) greys a true-black cover and
  desaturates a vivid backdrop. The hero sets `view_settings.view_transform =
  "Standard"` (via `cfg["view_transform"]`) for punchy blacks + saturated colour.
- **Occluded edge features (e.g. PCIe gold fingers) need the right camera.**
  On this model the `GoldFingers` sit at the card BACK (Y≈35) and below the
  shroud (Z≈−60); a from-above hero hides them. The `hero_blue` view is LOW
  (`z≈0.08`) so they show, matching the MI350P shot.

See `projects/oriole_gpu_hypercard/RENDER_BRIEF.md` for the full current recipe.

### Questions to ask the user BEFORE producing a render (the render brief)

`render_preview` needs nothing; a **photoreal** render is a creative
deliverable, so confirm the brief first. Ask (and record the answers
in the part's ``RENDER_BRIEF.md`` -- section 19):

1. **Which model / file?** The exact ``.FCStd`` (and has it been
   rebuilt since the last geometry change?).
2. **Intended use?** Datasheet figure, marketing hero, web thumbnail,
   slide deck, print? This drives resolution + aspect ratio +
   transparent-vs-floor.
3. **View / angle?** ``hero`` (3/4) by default, or a specific
   ``iso / front / top / right``? Any "must show this face" (e.g. the
   logo, the BGA side)?
4. **Background?** Soft studio floor (default), pure transparent
   cutout for compositing (``--transparent``), or a specific color?
5. **Resolution + quality?** Default 1920x1200 @ 160 samples. Print
   needs higher (e.g. 3840x2400 @ 256+); thumbnails can drop to
   1280x800 @ 64.
6. **Material overrides?** Are the auto-mapped materials right, or does
   a specific part need a different finish (matte vs polished, a
   colored anodize, a custom label)? Anything to add to
   ``materials.MATERIALS`` first?
7. **Curvature smoothness?** Balls / fillets look faceted if
   ``lin_defl`` is too coarse for a close-up. Lower it (e.g. 0.01) for
   hero close-ups; the default 0.03 is fine for full-board shots.
8. **Where should the output go?** Per the section-19 layout, into
   ``projects/<part>/renders/<name>_<view>.png``.

When in doubt, render a fast low-sample draft (``--samples 32``) first,
show the user, iterate on the brief, then render the final at full
quality.

---

## 8.10 PartDesign-native arrays via Sketch + Pad + LinearPattern

For small/medium 1D arrays of identical features (decoupling-cap rows,
test points, alignment holes), use the helper in ``pd_caps.py`` instead
of hand-rolling a `Part::Compound` of boxes:

```python
from pd_caps import build_pd_cap_rows
bodies = build_pd_cap_rows(
    doc,
    name_prefix="DecouplingCaps",
    sub_z=0.30,
    cap_x=1.0, cap_y=0.5, cap_z=0.5,
    rows=[
        dict(side="top",    along="x", n=20, pitch=1.30, center_off=12.4),
        dict(side="bottom", along="x", n=20, pitch=1.30, center_off=12.4),
        dict(side="right",  along="y", n=20, pitch=1.30, center_off=12.4),
        dict(side="left",   along="y", n=20, pitch=1.30, center_off=12.4),
    ],
)
```

Internally each entry becomes a **PartDesign::Body** with
``Sketch_Cap_<side>`` + ``Pad_Cap_<side>`` + ``LP_Cap_<side>``, and the
helper **explicitly sets ``body.Tip = lp``**. Without that, the body's
rendered Shape stays at the single Pad and only one cap shows up --
even though `lp.Shape.Solids` already contains the full array.

Rules:

* **Use this helper for any new array of small features <= ~100/row.**
  PartDesign LinearPattern of a few hundred works fine; the failure
  threshold is 1000+ disjoint instances (use `App::Link` for those --
  see section 8.7).
* **Never nest LinearPatterns** (2D grid). It silently produces 0
  solids on current OCCT. Use *one row per LinearPattern* and stack
  them with separate Bodies.
* Builders should expose a `--caps-mode {partdesign,compound}` CLI
  flag. Default to `partdesign` because that's the GUI-editable
  variant; `compound` is kept for regression/comparison only.
* Material assignment must enumerate every cap-side Body explicitly,
  because there is now one Body per side (and per radial row) rather
  than one flat `DecouplingCaps` feature. The builders construct a
  `materials_map` dict in a loop -- copy that pattern.

### LinearPattern.Direction -- the sub-element token matters

The `Direction` property is a **(reference, [sub-element])** pair. The
sub-element token MUST match the reference type:

| Reference type | Sub-element token | Behaviour |
|---|---|---|
| `App::Line` (e.g. `body.Origin.X_Axis`) | `[""]` | direction = the line itself |
| `Sketcher::SketchObject` | `["H_Axis"]` / `["V_Axis"]` / `["N_Axis"]` | direction = sketch's local axis |
| `Sketcher::SketchObject` | `["Edge<N>"]` | direction = that sketched edge |

Passing `"H_Axis"` together with an App::Line reference does NOT raise
-- FreeCAD silently picks the wrong axis (often Z) and your pattern
ends up perpendicular to where you wanted it. Verified the right
syntax against ``Mod/PartDesign/PartDesignTests/TestLinearPattern.py``
in the FreeCAD source; ``pd_caps.py`` uses the App::Line + `[""]`
form throughout.

### MANDATORY post-build verification

After adding or modifying any LinearPattern-driven row, **always**:

```bash
python inspect_fcstd.py output/<name>.FCStd --no-zip --no-gui --no-expr \
    --bbox --filter <PatternedObjectPrefix>
```

and confirm that for every cap-row body:

* `Z[zmin, zmax]` matches the cap-height range you computed from
  `Params` (a row that prints `Z[0,21]` is patterned along Z and is
  invisible-but-wrong);
* the **pattern-axis span equals ``(N-1) * pitch``** and the
  perpendicular axis equals the cap footprint;
* the centerline is where you expect (centered on origin OR offset
  by your computed `center_off`).

This is the canonical check that would have caught the bug we shipped
in May 2026 where every cap row floated in the air. The check is
non-optional -- see section 11.5 for the worked example.

---

## 8.11 Cross-document shared params (``IC_Common.FCStd``)

Common JEDEC-class constants (default ball pitch, solder-mask
thickness, ENIG finish, PCB thickness) live in
``output/IC_Common.FCStd`` (built by ``build_ic_common.py``). Any
package or assembly document references the aliases via FreeCAD's
cross-document expression syntax:

```python
obj.setExpression("Length", "<<IC_Common>>#Globals.ball_pitch_jedec * 10")
```

**Mandatory order of operations** -- otherwise FreeCAD raises
``RuntimeError: Owner document not saved``:

1. ``FreeCAD.openDocument("output/IC_Common.FCStd")``
2. Create the new document and call ``doc.saveAs(...)``.
3. *Only then* add features and call ``setExpression`` referencing
   ``<<IC_Common>>``.

The reference resolves by **document name**, not file path, so
``IC_Common`` must already be loaded in the same process. The
assembly builder (``build_ic_assembly.py``) opens it first.

To add a new shared global:
1. Add a row to the ``GLOBALS`` table in ``build_ic_common.py``.
2. Rebuild ``output/IC_Common.FCStd``.
3. Update any downstream builder that should use it.

---

## 8.12 Board-level assemblies (FreeCAD 1.1 Assembly workbench)

``build_ic_assembly.py`` produces a multi-package board (``IC_Board.FCStd``)
that *links* (not copies) the per-package .FCStd files. Each package is
mounted under an ``App::LinkGroup`` so it moves as a rigid body.

**NOTE -- ``build_ic_assembly.py`` predates the section 2.5 hierarchy
contract**: it places everything at document root. The canonical
modern pattern is ``build_gpu_hypercard._build_hierarchy`` (section
8.14) -- a single ``Assembly::AssemblyObject`` root with named
``App::Part`` containers per sub-assembly. New assembly builders MUST
follow that pattern.

The ``App::LinkGroup`` pattern itself is still right -- it's how you
wrap a multi-root package (Substrate + StiffenerRing + Die + caps +
BgaBalls + ...) so it moves as one rigid body:

```python
grp = asm_doc.addObject("App::LinkGroup", "VSVJ1760_pkg")
grp.Placement.Base = FreeCAD.Vector(x, y, z)
children = []
for src in top_level_solids_of(vsvj_doc):
    sub = asm_doc.addObject("App::Link", f"VSVJ1760_pkg__{src.Name}")
    sub.LinkedObject = src
    children.append(sub)
grp.ElementList = children
# Then nest grp under the Big_Chips App::Part container.
```

Why one Link per top-level solid (instead of one master Link per
package):

* Each package has **many** top-level "roots" (Substrate, StiffenerRing,
  the engraved Die, one Body per cap-row side, the BgaBalls App::Link,
  ...). A single ``App::Link`` only references one source object.
* Wrapping them in an ``App::LinkGroup`` gives us a single Placement
  to translate everything together.
* Geometry stays in the source `.FCStd` -- the assembly is < 15 KB
  for both VSVJ1760 + MI350 on a board (vs ~500 KB of geometry).

The assembly's Spreadsheet (``Board``) holds the per-package X/Y
offsets bound to ``Placement.Base.x|y`` expressions, so users can
nudge package locations from the GUI without editing Python.

Materials work transparently: the ``App::Link`` instances inherit
their source object's ShapeMaterial / DiffuseColor on render.

Note: real Assembly workbench *joints* (mating constraints) are not
authored headlessly here. They can be added in the GUI on top of this
layout; the link groups remain valid.

---

## 8.14 PCB-level assemblies (procedural SMT placement)

For a *board-level* assembly that drops parametric IC packages onto a
real PCB STEP/.FCStd along with a realistic cloud of discrete
components (caps, MOSFETs, QFNs, QFPs), see
``build_gpu_hypercard.py`` + ``pcb_components.py``.

Key patterns:

### Re-orient an imported PCB so XY = plane, Z = up

Most PCB exports from EDA tools land in FreeCAD with the **thickness
on Y** (1.5 mm spans Y=-1.5..0) and the board face spanning X+Z. The
GPU HyperCard reference PCB is exactly that shape. **Always
re-orient** before placing components -- otherwise your "z_base =
board_top" math is silently wrong and packages float in space.

```python
shape = src_obj.Shape.copy()
rot = FreeCAD.Placement(
    FreeCAD.Vector(0, 0, 0),
    FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), -90.0),  # X-axis -90 deg
)
shape = shape.transformed(rot.toMatrix())
# Now: Y_old=0 (top) -> Z_new=0 ; Z_old (PCB length axis) -> Y_new
```

Verify with ``inspect_fcstd.py --bbox``: the PCB bbox should show
``Z[0.00, 1.50]`` (board thickness) and the long axes on X+Y.

### Mounting an existing package .FCStd onto the board

A FreeCAD ``App::Link`` references exactly ONE source object. A
PartDesign package has many top-level roots (Substrate, StiffenerRing,
multiple cap-row Bodies, BgaBalls link, ...). Wrap them all in an
``App::LinkGroup`` so the whole package moves as a rigid body:

```python
src = FreeCAD.openDocument(pkg_path)  # leave OPEN; links need it
grp = asm_doc.addObject("App::LinkGroup", "MI350_pkg")
grp.Placement.Base = FreeCAD.Vector(x, y, board_top_z)
children = []
for o in src.Objects:
    if o.InList: continue                              # owned -> skip
    if not o.Shape.Solids: continue                    # no geometry
    if getattr(o, "Visibility", True) is False: continue
    link = asm_doc.addObject("App::Link", f"MI350_pkg__{o.Name}")
    link.LinkedObject = o
    children.append(link)
grp.ElementList = children
```

**Do NOT close the source doc** -- cross-doc App::Link needs it loaded
in the same process when the assembly opens. The build_gpu_hypercard
builder closes every still-open doc only at the very end.

### Procedural component placement (the ``_Placer`` pattern)

``build_gpu_hypercard._Placer`` is a small overlap-checking placer
that exposes `try_place`, `place_row`, `place_ring`, and `sprinkle`.
It uses axis-aligned bbox rectangles + a clearance pad and a list of
forbidden rectangles (the big packages reserve theirs first). Tuning
is in ``_place_components()`` -- copy & adapt for any new board:

```python
placer = _Placer(work_bbox, board_top_z, edge_margin=5.0, pcie_margin=14.0)
placer.reserve(mi350_x0, mi350_y0, mi350_x1, mi350_y1, pad=2.5)
placer.place_ring("C0402", cx, cy, half_w=39, half_h=39, pitch=2.4, offset=2.5)
placer.place_row("LFPAK33", cx, vrm_cy, n=14, pitch=4.0, axis="x")
placer.sprinkle("C0402", n_target=200, rng=random.Random(7))
```

After placement, ``_materialise()`` builds **one hidden
``Part::Feature`` prototype per unique footprint** (``Proto_C0402``,
``Proto_VQFN64``, ...) and **one ``App::Link`` instance array per
(footprint, side)** (``C0402_top``, ``C0402_bottom``, ...) with
``ShowElement=False``, ``ElementCount=N`` and a ``PlacementList`` of
all the per-instance placements. The link inherits its prototype's
material on render.

Bottom-side instances rotate the link 180 deg around X so the body
hangs below the PCB bottom face -- this lets a SINGLE prototype
serve both sides::

    r = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rot_z)
    if side == "bottom":
        r = r.multiply(FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 180.0))
    z_anchor = z_top if side == "top" else z_bot
    plc = FreeCAD.Placement(FreeCAD.Vector(cx, cy, z_anchor), r)

**Do NOT** bake placements into a ``Part::Compound`` (the old
``_materialise`` did this). On the GPU HyperCard (1576 SMT parts +
the two big packages), switching from baked Compound to App::Link
instancing reduced the ``.FCStd`` from 70 MB to 760 KB and the
STEP export from 256 MB to 12.5 MB. See section 2.5 for the full
numbers and why.

### Assembly hierarchy (the ``_build_hierarchy`` pattern)

After ``_materialise`` produces the link arrays + prototypes,
``_build_hierarchy(asm_doc, ...)`` re-parents everything into a
proper Assembly tree (see the diagram in section 2.5). The
implementation has two small helpers worth copying:

* ``_new_part_container(asm_doc, name)`` -- wraps
  ``doc.addObject("App::Part", name)``. Use App::Part (not bare
  DocumentObjectGroup) so the container is a GeoFeatureGroup and the
  Assembly workbench treats it as a true sub-assembly.
* ``_add_to_container(container, child)`` -- handles the API
  variation between ``container.addObject(child)`` (App::Part,
  Assembly::AssemblyObject) and ``container.Group = [...]``
  (DocumentObjectGroup).

For the Assembly root, **try ``Assembly::AssemblyObject`` first** and
fall back to ``App::Part`` if the workbench isn't registered::

    try:
        asm = asm_doc.addObject("Assembly::AssemblyObject",
                                "GPU_HyperCard_Assembly")
    except Exception:
        asm = asm_doc.addObject("App::Part", "GPU_HyperCard_Assembly")

Reasons it must be ``Assembly::AssemblyObject`` when available:

* The GUI Assembly workbench can attach joints/mates to children
  of this root, but only of this root.
* The STEP exporter, when given an AssemblyObject, emits proper
  STEP AP214 mapped items -- which is what produces the 20x file
  size reduction.

Containers we always create::

    bare_pcb   = App::Part "Bare_PCB"      # PCB + PCIe_GoldFingers
    big_chips  = App::Part "Big_Chips"     # the App::LinkGroups
    smt_top    = App::Part "SMT_Top"       # per-footprint App::Links (top)
    smt_bottom = App::Part "SMT_Bottom"    # per-footprint App::Links (bottom)
    proto_grp  = App::Part "Prototypes"    # hidden Part::Feature prototypes

Children's placements remain WORLD coordinates because every
container has identity placement. Users can still grab a container
in the tree and translate the whole sub-assembly at once.

### Visibility writer handles container nesting

``fcstd_visibility.build_default_visibility`` (and therefore
``apply_default_visibility``) recognises a fixed set of pure-container
types (``App::Part``, ``App::LinkGroup``, ``Assembly::AssemblyObject``,
``App::DocumentObjectGroup``) and treats their children as "logically
top-level" for visibility purposes. An object whose only parents are
containers still gets marked visible -- you don't have to special-case
anything when you nest. Same for materials: pass
``materials={"C0402_top": MATERIALS["mlcc_ceramic"], ...}`` and it
works regardless of where the link sits in the tree.

### The component library (``pcb_components.py``)

Parametric primitives, NOT imported BRep:

* MLCC capacitor sizes: C01005, C0201, C0402, C0603, C0805, C1206,
  C1210, C1812 (industry-standard L x W x H).
* Tantalum/polymer bulk caps: TANT_B / TANT_C / TANT_D.
* QFN family: VQFN20 / VQFN32 / VQFN48 / VQFN64 with pin leads on
  4 sides + exposed-pad heatsink + pin1 dot.
* QFP family: LQFP32 / LQFP48 / LQFP64 with gull-wing leads.
* Power MOSFET: LFPAK33 with the typical big drain pad + 2 source +
  1 gate pad.

Each entry registers a zero-arg factory ``() -> Part.Shape`` returning
a Compound anchored at world origin (long axis = X, bottom = Z=0).
``build_placed(name, x=..., y=..., z_base=..., rotation_deg=...)``
returns a translated/rotated shape ready to drop into a Compound.

**Why parametric primitives, not the docs/ Link library:** the
``docs/capacitors.FCStd`` library references external
``docs/capacitors_parts/C*.fcstd`` files that don't ship in this
project, so the Link shapes resolve empty. The parametric primitives
are sized to the same EIA codes and render correctly without any
external dependency. They also let us procedurally place hundreds
without needing a working DXF/STEP cap library.

### PCISIG PCIe card-edge (chamfer + gold fingers)

``build_gpu_hypercard.py`` adds a spec-correct PCI Express CEM 5.0
card edge to the imported PCB. Two helpers in the same module:

* ``_chamfer_pcie_edge(pcb_shape, y_edge, x_min, x_max, board_top_z,
  board_bottom_z)`` -- cuts the 20 deg / 1.40 mm-inland lead-in
  chamfer on BOTH top and bottom faces along the card edge. Returns
  the chamfered PCB shape (replaces the ``PCB`` feature's ``Shape``).
* ``_build_pcie_fingers(y_edge, board_top_z, board_bottom_z)`` --
  emits one ``Part::Feature`` named ``PCIe_GoldFingers`` holding the
  gold-plated pads for both the x1 and x16 contact lobes, top + bottom.

Tunables are module-level constants (``PCIE_CHAMFER_INLAND``,
``PCIE_CHAMFER_ANGLE``, ``PCIE_FINGER_NEAR_OFF``, ``PCIE_FINGER_LEN``,
``PCIE_FINGER_W``, ``PCIE_FINGER_PITCH``, ``PCIE_FINGER_PLATE_T``).
Edit these in ``build_gpu_hypercard.py`` and use ``refresh_pcb_only.py``
(below) to see the result in seconds rather than re-running the full
~100 s procedural placement.

The fingers get the ``MATERIALS["gold_plating"]`` material via the
builder's `materials_map`.

### Fast iteration: ``refresh_pcb_only.py``

When you change ONLY the PCB shape (chamfer, fingers, plating
thickness) on an already-built ``output/GPU_HyperCard.FCStd``, do
NOT rebuild the whole assembly. Run:

```bash
~/.venvs/freecad-parametric-3.11/bin/python refresh_pcb_only.py
```

This opens the existing assembly, re-runs the PCB re-orient +
chamfer pipeline and the gold-finger generator, swaps the two
features' ``Shape`` in place, and saves. All MI350/VSVJ LinkGroups,
SMT component compounds, materials, visibility, and face colors
survive untouched. Use ``--assembly`` / ``--pcb`` to override
defaults. If ``PCIe_GoldFingers`` is missing from an older assembly,
the refresh adds it.

**GUI artifact preservation -- always snapshot + restore.** A
headless ``asm.save()`` (with ``GuiUp == False``) **drops** the
``GuiDocument.xml`` and any ``DiffuseColor_*`` / ``PlacementList``
zip entries, because no Gui ViewObjects exist in memory to
re-serialise. Any "refresh" script that opens an existing .FCStd,
edits an in-place Shape, and saves MUST snapshot those entries from
the source zip BEFORE the save and re-inject them AFTER. The
canonical pattern is the ``_snapshot_gui_artifacts`` /
``_restore_gui_artifacts`` pair in ``refresh_pcb_only.py``::

    preserved = _snapshot_gui_artifacts(path)   # read from old zip
    asm.save()                                  # clobbers GUI blobs
    _restore_gui_artifacts(path, preserved)     # re-inject

The entries to preserve are ``GuiDocument.xml`` plus everything
beginning with ``DiffuseColor_`` (per-face colors) and
``PlacementList`` (App::Link placement arrays). Without this round-
trip, a 5-second refresh silently destroys the materials / visibility
/ face-colors the original build spent hundreds of MB and minutes
producing.

---

## 8.14b OSFP-style front-panel sub-assembly (mount external .FCStd parts)

When mounting **multiple externally-authored .FCStd parts** onto a
board (OSFP cages + SMT connectors + transceivers, MiniSAS adapters,
DisplayPort connectors, etc.), use the pattern in
``osfp_assembly.py``. It packages every lesson from sections 2.5
and 8.14 into a single self-contained helper. The example builds
2 lanes of (cage + SMT connector + transceiver) on the GPU
HyperCard, but the same skeleton works for any "N copies of M
external part-FCStds at parametrically-placed positions".

Skeleton::

    def add_<thing>(asm_doc, *, board_xmax, board_top_z, board_ymid):
        ss = _add_spreadsheet(asm_doc, ...)             # every coord here
        proto_a = _copy_source_to_prototype(asm_doc, src_a, ...)
        proto_b = _copy_source_to_prototype(asm_doc, src_b, ...)
        rot = _src_to_world_rotation()                  # see below
        lanes = {}
        for lane_id, y_expr in (("A", "Sheet.lane_a_y"),
                                ("B", "Sheet.lane_b_y")):
            link = _make_lane_link(asm_doc, name=..., proto=proto_a,
                                   rot=rot,
                                   expr_x="Sheet.proto_a_x_world",
                                   expr_y=y_expr,
                                   expr_z="Sheet.z_baseline")
            ...
        return {"spreadsheet": ss, "protos": {...}, "lanes": lanes}

Five rules this captures (each one was a real bug we hit):

### (1) COPY shapes from source .FCStd into local hidden prototypes -- don't cross-doc-link them

A cross-document ``App::Link`` requires the source ``.FCStd`` to stay
loaded in the same Python process AND to remain at the same path
when the user later opens the assembly. For one-off parts (mounted
once or twice, not a whole package), this is fragile. Instead, do
``shape = src.Shape.copy(); shape.transformShape(src.Placement.toMatrix())``
to bake the source's Placement into the geometry, drop it into a
local ``Part::Feature`` prototype with ``Visibility=False``, and
close the source doc. The assembly is then **self-contained**.

For multi-object source assemblies (e.g. OSFP_TRANSCEIVER.FCStd is
an ``Assembly::AssemblyObject`` wrapping a ``LinkGroup`` of 17
solids), copy the ``LinkGroup``'s resolved ``Shape`` -- it already
fuses the children into one combined shape ready for instancing.

(Distinction from section 8.12: keep the cross-doc Link approach
for FULL PACKAGES that are themselves regenerated -- MI350.FCStd,
VSVJ1760.FCStd. Use the copy-to-prototype approach for STATIC
external models from ``docs/``.)

### (2) Every Placement.Base.{x,y,z} bound via setExpression to a Spreadsheet alias

Not just dimensions of features -- placement coords too. The OSFP
helper has 18 expression bindings (3 axes x 3 parts x 2 lanes), all
pointing into ``OSFP_Params``. The user can then drag the lane
pitch / face offset / insertion depth in the GUI and ``Ctrl+Shift+R``
re-evaluates everything. **Never** assign ``link.Placement.Base =
Vector(x, y, z)`` with literal numbers -- those become inert.

Pattern::

    plc = FreeCAD.Placement()
    plc.Rotation = rot                          # fixed; not a dimension
    plc.Base = FreeCAD.Vector(0, 0, 0)          # placeholder; expressions overwrite
    link.Placement = plc
    link.setExpression("Placement.Base.x", "OSFP_Params.cage_x_world")
    link.setExpression("Placement.Base.y", "OSFP_Params.lane_a_y")
    link.setExpression("Placement.Base.z", "OSFP_Params.z_baseline")

### (3) Source-frame -> world rotations: ALWAYS compose axis rotations, NEVER build a raw 3x3 matrix

We hit this hard. The intuitive way to express "src-X -> world-Y,
src-Y -> world-Z, src-Z -> world-(-X)" is to write a 3x3 column
matrix with the basis-vector mappings and feed it to
``FreeCAD.Placement(m).Rotation``. **DO NOT DO THIS.** That matrix
has determinant -1 (it's a reflection, not a proper rotation), and
``FreeCAD.Placement`` silently drops the reflection part and
produces a different rotation than you intended -- the cage ends up
pointing the WRONG direction along the world axis.

Always build the rotation as a composition of explicit axis
rotations::

    rx = FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0)
    rz = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 90.0)
    rot = rz.multiply(rx)              # R = R_z(90 deg) * R_x(90 deg)

The composition is guaranteed proper-orthogonal (det = +1). Verify
with ``rot.multVec(Vector(0,0,1))`` -- this MUST give you the world
direction you intended for the source +Z axis.

If your desired src-to-world basis change is geometrically only
achievable via a reflection (rare; happens when both your chosen
faceplate side and your "up" convention are constrained), then
you must either (a) flip the faceplate side, (b) flip one of the
"design" axes in the source, or (c) accept the reflection by
running ``shape.transformShape(mirror_matrix)`` on the prototype
BEFORE creating the App::Link (then use a proper rotation on the
Link itself). Never let ``FreeCAD.Placement`` silently mangle a
reflection matrix for you.

### (4) Reserve the sub-assembly's footprint in the SMT placer BEFORE _place_components

If the procedurally-placed SMT components run BEFORE the OSFP
cages are added (which they do, because cages depend on the board
bbox computed earlier), the SMT placer doesn't know about the cage
keep-out. Result: 90+ capacitors / QFNs land underneath where the
cages will sit, then the cages get layered on top and clip into
them. Geometrically the file is "valid", visually it's a mess.

Solution: expose a ``cage_reservation_rect(board_xmax,
board_ymid, ...)`` helper in your sub-assembly module that returns
the world-frame keep-out rectangle from the SAME defaults the
spreadsheet uses. Call it from the board builder before
``_place_components`` and feed the rectangle into
``placer.reserve(..., side="top")`` AND ``placer.reserve(...,
side="bottom")``. Document the shared default constants
(``DEFAULT_LANE_PITCH_Y``, ``DEFAULT_EMI_PROTRUSION``, ...) at
module scope so the helper and the spreadsheet stay in sync.

### (5) Hierarchy: per-lane App::Part containers under a Front_Panel_IO part

Even within a sub-assembly, **don't dump all the links as flat
siblings**. Group each "logical instance" into its own
``App::Part``::

    Front_Panel_IO (App::Part)
    +-- OSFP_Lane_A (App::Part)
    |   +-- OSFP_SMT_Connector_A (App::Link)
    |   +-- OSFP_Cage_A          (App::Link)
    |   +-- OSFP_Transceiver_A   (App::Link)
    +-- OSFP_Lane_B (App::Part)
        +-- ...

This lets the user grab "OSFP_Lane_A" in the tree and translate
all three parts together as a rigid stack. The prototypes go under
the same shared ``Prototypes`` container as the SMT footprint
prototypes (NOT inside Front_Panel_IO -- they belong to the
"hidden helpers" group). ``build_gpu_hypercard._build_hierarchy``
shows the pattern; the per-sub-assembly container is added to
``containers`` if the corresponding ``osfp_data`` (or
``<thing>_data``) is present.

### Verification recipe

After adding a new sub-assembly of this kind, run::

    python inspect_fcstd.py output/GPU_HyperCard.FCStd \
        --no-zip --no-gui --no-expr --bbox --filter OSFP

and confirm for every App::Link:

* ``@(x, y, z)`` matches what the spreadsheet defaults compute
  (cross-check by hand from the source bbox + the spreadsheet
  derived expressions).
* The bbox extent along each world axis equals the source bbox
  extent along the corresponding src axis (per the rotation).
* The lane containers' bbox spans BOTH the protruding bits
  (transceiver pull-tab beyond faceplate) AND the inboard
  parts (SMT connector deep inside the card).

Then run the ExpressionEngine listing (without ``--no-expr``) and
confirm that EVERY Placement.Base.x / y / z appears as a bound
expression -- per AGENTS.md section 2.5 Rule 1.

---

## 8.13 TechDraw datasheet auto-export

``techdraw_datasheet.py`` generates a 4-view drawing
(iso/top/front/right) for any saved package .FCStd and exports both
the drawing as a sister .FCStd AND a standalone SVG (1100+ lines of
real geometry per package, ready for inclusion in a datasheet PDF):

```bash
~/.venvs/freecad-parametric-3.11/bin/python techdraw_datasheet.py \
    output/MI350.FCStd
# -> output/MI350_drawing.FCStd
# -> output/MI350_drawing.svg
```

Or via the per-package CLI: `run_vsvj1760.py --with-drawing` /
`run_mi350.py --with-drawing` produces the drawing right after the
model.

Implementation notes:

* Drawing views must live in the **same document** as their source
  (`TechDraw::DrawViewPart.Source`). We add the page to the open
  package doc, then save it under ``<basename>_drawing.FCStd`` so we
  don't clobber the original.
* The shipped A4 landscape template
  ``share/Mod/TechDraw/Templates/Default_Template_A4_Landscape.svg``
  is used as the page frame. Override via the ``--template`` CLI flag
  if you need a custom title block.
* SVG export uses ``TechDraw.writeSVGPage()`` if available, else falls
  back to per-view ``TechDraw.viewPartAsSvg()`` concatenated under a
  297x210 mm root SVG.
* ``_pick_drawable_sources`` skips any object whose ``Visibility`` was
  set to False by ``apply_default_visibility`` -- this naturally
  excludes the BgaBalls *prototype* (we draw the link instead) and
  the un-engraved Die that the logo Cut supersedes.
* The auto-fit scale targets a 120 mm view width, clamped to
  [0.25, 4.0]; pass ``--scale`` to override.

---

## 8.16 STEP export for downstream CAD (SolidWorks) -- VERIFY, don't trust

When a user reports "the STEP looks wrong in SolidWorks" (parts
missing, shrunk, or floating), **do not assume the model or the export
is broken.** The FreeCAD geometry is almost always correct. The bug is
usually downstream (the consuming CAD's importer). Bisect the pipeline
in this exact order, proving each stage before moving on.

### Stage 1+2 -- prove the STEP itself is correct (do this FIRST)

Re-import the *exact* .step the user shipped back into FreeCAD and
compare to the source .FCStd. This is the single most important check
and it takes seconds:

```python
import Part
shp = Part.Shape(); shp.read("output/MI350.step")
print(len(shp.Solids), shp.isValid(),
      sum(0 if s.isValid() else 1 for s in shp.Solids), shp.BoundBox)
```

If the solid count, overall bbox, and per-solid validity match the
source (use ``export_step.py``'s built-in verifier -- it does exactly
this), then **the STEP is correct and the problem is 100% on the
consuming-CAD side.** On the MI350 we proved: 6160 solids, overall
valid, 0 invalid, full 71.5 mm substrate present, full-size ring, all
mm units -- yet SolidWorks still showed the substrate missing and the
ring shrunk. The data was flawless; SolidWorks mis-imported it.

Counter-intuitive but verified: **geometry health does NOT correlate
with which parts a strict importer drops.** On the MI350 the two
*cleanest* solids (the 6-face substrate box and the filleted ring,
both passing ``Shape.check(True)``) were the ones SolidWorks dropped,
while ``IOD_Logo`` -- which has 36 ``BOPAlgo GeomAbs_C0`` warnings from
the DXF logo cut -- imported fine. So "fix the geometry" is the wrong
instinct; the problem is import resolution, not validity.

### The headless schema is ALWAYS AP242 (cannot be changed in Python)

Verified on FreeCAD 1.1.1: both ``Import.export`` and
``ImportGui.export`` (even after ``FreeCADGui.setupWithoutGUI()``)
**always write AP242** (``AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF``).
The AP203/AP214 schema dropdown exists ONLY in the GUI's interactive
``File -> Export`` task dialog, which sets OCCT's ``write.step.schema``
static directly -- a static FreeCAD does not expose to Python, and no
``Mod/Step`` / ``Mod/Import`` preference key changes it headlessly
(brute-forced; none work). **Never fake AP214 by editing the
FILE_SCHEMA header string** -- AP242 MIM_LF and AP214 use different
entities, so a header swap yields a malformed file.

To actually get AP214/AP203 (a common SolidWorks-compatibility lever):
the user must export from the FreeCAD GUI -- ``Edit > Preferences >
Import-Export > STEP > Scheme = AP214``, then ``File > Export``.

### ``export_step.py`` -- the verified exporter (use it, not GUI export)

```bash
# clean assembly (one product per part, balls stay instanced; small):
python export_step.py output/MI350.FCStd -o output/MI350_clean.step

# SolidWorks-robust single multibody PART (no assembly resolution):
python export_step.py output/MI350.FCStd --structure flat \
    -o output/MI350_flat.step
# lightweight mechanical envelope (drops the BGA field):
python export_step.py output/MI350.FCStd --structure flat --no-balls
```

It picks visible top-level solids (so hidden helpers are excluded --
see the leak below), then **re-reads its own output** and reports
solid-count match, invalid-solid count, overall validity, the schema
actually written, and source-vs-step bbox match. Treat a ``MISMATCH``
line like a Python exception.

* ``--structure assembly`` (default): mirrors the GUI export but
  cleaned -- one product per part, the BGA field kept as an instanced
  sub-assembly (~5 MB for MI350).
* ``--structure flat``: bakes every solid into ONE product as a
  multi-body part. This removes *all* STEP assembly-component
  resolution, which is the most robust thing to hand SolidWorks when a
  deep instanced assembly imports wrong. Trade-off: the BGA field is no
  longer instanced, so the file grows (MI350: ~12 MB with balls, ~1.6
  MB with ``--no-balls``).

### The hidden-prototype leak (``ExportHiddenObject = True``)

``Mod/Import`` defaults ``ExportHiddenObject = True``, so a GUI
``File -> Export`` of "everything" drags hidden helpers into the STEP
-- e.g. ``BgaBalls_Proto`` showed up as an extra stray ball product on
the MI350. ``export_step.pick_export_sources`` filters by
``Visibility`` (same rule as ``techdraw_datasheet._pick_drawable_sources``),
so the cleaned export omits it. If you must use the GUI, either turn
that preference off or select only the visible parts.

### SolidWorks-side levers to suggest (in priority order)

1. **Disable 3D Interconnect** (``Tools > Options > System Options >
   Import > uncheck "Enable 3D Interconnect"``) and re-import via the
   legacy translator. This is the #1 fix for large FreeCAD instanced
   assemblies importing with parts missing/mis-resolved.
2. **Import the ``--structure flat`` STEP** (single multibody part) --
   sidesteps assembly resolution entirely.
3. **Re-export AP214 from the GUI** (schema lever above).
4. **Bisect with isolated parts**: ``export_step`` each suspect part to
   its own .step (or use ``Import.export([obj], path)``) and import
   those individually. If a part imports fine alone but vanishes in the
   full file, it's an assembly-resolution issue (-> use flat). What is
   NOT the cause (all ruled out on MI350): geometry validity, units
   (all ``MILLI METRE``), negative-zero directions (9134 of them,
   ubiquitous and harmless), duplicate products.

---

## 9. Project file layout


```
/                            <- iCloud-synced project root
├── AGENTS.md                <- this file
├── README.md                <- user-facing docs
├── build_vsvj1760.py        <- AMD Versal Premium VSVJ1760 builder
├── run_vsvj1760.py          <- CLI wrapper for the VSVJ1760 builder
├── build_mi350.py           <- AMD Instinct MI350 builder (multi-die: IOD + 8 XCDs)
├── run_mi350.py             <- CLI wrapper for the MI350 builder
├── build_mmc_sr_jr_4port.py <- derives 4-port MMC Sr/Jr adapter from 2-port reference BRep
├── run_mmc_sr_jr_4port.py   <- CLI wrapper for the MMC adapter builder
├── build_mmc_sr_jr_6port.py <- derives 6-port MMC Sr/Jr adapter via same slice/repeat core
├── run_mmc_sr_jr_6port.py   <- CLI wrapper for the 6-port MMC adapter builder
├── build_ic_common.py       <- writes output/IC_Common.FCStd (shared globals spreadsheet)
├── build_ic_assembly.py     <- multi-package board assembly demo (links VSVJ1760 + MI350)
├── build_gpu_hypercard.py   <- GPU HyperCard PCB assembly (PCB + dies + ~1000 procedural SMT components)
├── run_gpu_hypercard.py     <- CLI wrapper for the GPU HyperCard builder
├── pcb_components.py        <- parametric SMT component library (MLCC / QFN / QFP / LFPAK)
├── osfp_assembly.py         <- OSFP front-panel I/O sub-assembly helper (2x cage + connector + transceiver)
├── refresh_pcb_only.py      <- fast PCB+gold-finger refresh on an existing GPU_HyperCard.FCStd
├── techdraw_datasheet.py    <- 4-view datasheet generator (.FCStd + SVG)
├── export_step.py           <- verified STEP exporter (assembly/flat, schema readout) for downstream CAD
├── inspect_fcstd.py         <- headless inspector CLI (objects, zip, GUI, faces, exprs)
├── interference_audit.py    <- cross-array overlap + PCB-edge overhang checker (section 11.6)
├── freecad_runtime.py       <- bootstrap shim (ensure_freecad)
├── freecad_sketch_helpers.py <- shared rect/circle sketch helpers
├── fcstd_visibility.py      <- post-save GuiDocument.xml injector (visibility + colors + materials + face colors)
├── materials.py             <- PBR material registry (FreeCAD 1.1 ShapeAppearance / 6-tuple)
├── ball_array.py            <- ball-field helper (Compound or App::Link backend)
├── pd_caps.py               <- PartDesign-native cap row helper (Sketch + Pad + LinearPattern)
├── render_preview.py        <- auto preview PNG via freecadcmd subprocess
├── blender_render.py        <- photoreal render bridge (FreeCAD venv side): mesh + materials -> Blender job
├── blender_render_job.py    <- runs INSIDE Blender (bpy): import + studio rig + Cycles/GPU render
├── project_paths.py         <- per-part input/output/render path resolver (legacy docs/+output/ fallback) -- section 19
├── render_cli.py            <- shared --render flag wiring for the run_*.py wrappers (section 8.9b)
├── connectx8_housing_v8.py  <- reference: working Macro that proved the API
├── dxf_logo.py              <- pure-Python DXF -> Part.Shape (logo glyphs)
├── svg_logo.py              <- pure-Python SVG -> Part faces/ribbons (preferred logo path; section 6)
├── main.py                  <- secondary CLI for the src/ package (older API)
├── requirements.txt
├── pyproject.toml
├── projects/                <- GO-FORWARD per-part layout (section 19); inputs+outputs together
│   └── _TEMPLATE/           <- copy this to start a new part (inputs/ output/ renders/ + README + RENDER_BRIEF)
├── docs/                    <- LEGACY shared input/asset dump (being migrated into projects/)
│   ├── VP.png               <- AMD Versal Premium reference photo
│   ├── amd-header-logo.dxf  <- simple "AMD" wordmark (139.72 x 33.33 native)
│   ├── Versal.dxf           <- full Versal Premium wordmark (INSERT-wrapped)
│   └── 2-port MMC Sr-Jr.FCStd <- imported reference solid for MMC adapter
├── output/                  <- LEGACY flat output dir (.FCStd + .png + .svg); new parts use projects/<name>/output/
├── scripts/
│   └── setup_venv.sh        <- recreates the FreeCAD-compatible venv
├── src/fc_parametric/       <- legacy module-style API (still works)
└── tests/                   <- unit tests
```

### Adding a new package builder
1. **Re-read section 2.5 (design philosophy)**. Every new builder
   must produce a proper parametric part OR a proper Assembly tree
   with `App::Link` instancing -- not a baked Compound at document
   root.
2. Copy `build_mi350.py` as your template for feature-authored packages
   (substrate + stiffener-ring + N dies + caps + BGA + logo recipe), or copy
   `build_mmc_sr_jr_4port.py` / `build_mmc_sr_jr_6port.py` for imported-BRep
   slice/repeat tasks.
2. Import sketch helpers from `freecad_sketch_helpers`, never copy-paste them.
3. Reuse the 3-pass fillet pattern verbatim for any stiffener frame.
4. Use `ball_array.build_ball_field(mode="link", ...)` for any large
   array -- do NOT inline `Part.makeCompound([sphere.copy()...])`.
5. Use `pd_caps.build_pd_cap_rows(...)` for small/medium 1D arrays
   (caps, vias, test points). Remember to set `body.Tip = lp` -- the
   helper does this for you.
6. Assign materials from `materials.MATERIALS` via the `materials=` kwarg
   of `apply_default_visibility`, NOT hard-coded RGB. When you have
   many bodies (e.g. one per cap-row side), build the materials dict
   in a loop so every Body gets a material.
7. Always provide a `run_<name>.py` CLI wrapper exposing
   `--no-balls --ball-mode {link,compound} --caps-mode {partdesign,compound} --no-preview --with-drawing --output PATH`.
8. If the package needs values from `IC_Common.FCStd`, open that
   document FIRST and call `doc.saveAs()` BEFORE adding cross-doc
   expressions -- see section 8.11.
9. **VERIFY THE GEOMETRY LANDED CORRECTLY.** Once the build succeeds,
   immediately run
   ``python inspect_fcstd.py output/<name>.FCStd --bbox --filter <prefix>``
   and confirm the world bbox of every patterned / placed body matches
   what `Params` says. ``solids=N`` is not enough -- see section 11.5
   for the recipe and the worked example of the cap-floating bug.
   Treat this as part of the build, not as optional QA.
10. **RUN THE INTERFERENCE / OVERHANG AUDIT (section 11.6).** Call
    ``interference_audit.assert_clean(doc, pcb_outline_face=...,
    raise_on_issue=True, ...)`` immediately before the preview step.
    This is the ONLY check that catches cross-array placement
    collisions (e.g. cap row sitting inside a DRAM body, polymer
    cap sitting inside a bulk MLCC, resistor row sitting inside
    the SPD hub) and components that overhang the PCB outline.
    The auditor expands every ``App::Link`` array into per-instance
    bounding boxes and pairwise-tests them in XY+Z. Treat any
    ``OVERLAP`` or ``OVERHANG`` line the same as a Python exception
    -- the build is wrong and MUST NOT be shipped.

---

## 10. Common pitfalls cheat-sheet

| Symptom | Likely cause | Fix |
|---|---|---|
| Script exits 0, no file written | Builder called with `output_path=None` | Always pass a path when invoked as `__main__` |
| FreeCAD shows empty model | Reopened the wrong file, or didn't `File → Close` first | Close + reopen the file in FreeCAD |
| "I see one thing but the other disappeared" | User toggled visibility on an intermediate PartDesign feature | Explain Tip semantics; show only the Tip |
| Pocket has no effect on the shape | Wrong `Reversed` direction | Toggle `pocket.Reversed`; verify `Shape.Volume` decreased |
| Sketcher hangs / freezes | Too many expression-bound constraints in one sketch | Use `Part::Compound` of primitives instead |
| LinearPattern returns 0 solids | OCCT can't boolean-fuse N disjoint instances | Use scripted `Part::Compound`, not LinearPattern |
| `ModuleNotFoundError: PySide2` | You imported a Draft-dependent module | Use pure `Part` / `ezdxf` paths instead |
| `# Poles and degree mismatch` on DXF spline | Passed `periodic=spline.closed` | Always `periodic=False` for DXF |
| DXF loader returns "No supported geometry found" | All geometry is wrapped in an INSERT (block reference) | `load_dxf_shape` already auto-expands INSERTs via `virtual_entities()`; if you wrote your own loader, do the same |
| Logo letters fill solid / counters missing (A = trapezoid, D = no hole, M/N = blocks) | Filled glyphs were exported as DXF `HATCH` (which `dxf_logo` skips); the standalone outline splines have only outer contours, counters live in the discarded hatch | Re-export as **SVG** (text→outlines, `fill` for filled rows, `fill:none`+`stroke` for outline rows) and import with `svg_logo`; or re-export a hatch-free DXF (closed compound outlines, counters as subpaths). See section 6 |
| One logo row renders filled when it should be an engraved outline (or vice-versa) | Importer ignored the file's fill-vs-stroke intent | Use `svg_logo.load_svg_logo()`: `["filled"]` → solid glyphs, `["stroked"]` → outline ribbons; respect what the SVG declares (section 6 "filled-vs-outline rule") |
| Multi-row logo overhangs a recessed pocket on a lid/cover | Logo scaled to the OLD single-line width → too tall; placed by bbox with no recess check | Size to the lid's measured **flat-top envelope** and add a recess-aware overhang check (`face.isInside` grid sample on the up-facing top face), not a bbox check. Section 6 |
| Opening generated .FCStd shows empty tree / all features hidden | Headless save didn't write a GuiDocument.xml | Call `fcstd_visibility.apply_default_visibility(doc, path, ...)` after `doc.saveAs()` |
| Body is visible in tree but renders empty | Body's Tip feature has Visibility=false | Use `apply_default_visibility` (handles this); or set `<TipName>.ViewObject.Visibility = True` explicitly |
| Chamfer/fillet picks wrong edges after a previous dress-up | Hard-coded `"Edge3"` from before the previous feature | Re-classify edges against `last_feature.Shape` |
| Imported reference part has no sketches/bodies | It is a BRep `Part::Feature`, not a feature-authored model | Use the slice/repeat workflow from `build_mmc_sr_jr_4port.py`; don't invent fake sketches |
| Boolean slice/fuse creates multiple solids | Slices don't overlap/touch cleanly, or pitch/cell boundaries are wrong | Verify slice boxes, pitch, bbox, and use `multiFuse`; inspect `len(shape.Solids)` and `shape.isValid()` |
| `_add_circle_with_expr` errors near origin | DistanceX/Y constraint value is exactly 0 | Substitute `0.001` for zero values |
| Multiple tool calls produce mangled output in zsh | Heredoc with embedded multi-line strings | Write to a `/tmp/*.py` file and `python /tmp/x.py` |
| Colors look right but specular highlights are missing | Used `extra_colors=` instead of `materials=` | Switch to `materials={obj: MATERIALS[...]}` for full PBR ShapeAppearance |
| Material legacy GUI shows wrong color but 1.1 GUI looks right | Old viewer ignores `ShapeMaterial` | `apply_default_visibility` already emits the diffuse as fallback `ShapeColor`; if a builder set `extra_colors` AND `materials`, the explicit color wins -- prefer materials alone |
| Per-face DiffuseColor ignored | `len(face_colors[name])` != `len(obj.Shape.Faces)` | Recount faces after every dress-up; classify by geometry (normal, CoM) not Face index |
| Huge .FCStd from BGA balls | Using `mode="compound"` for >>500 instances | Switch to `ball_array.build_ball_field(..., mode="link")` (default) -- 50-80% smaller |
| `App::Link` array renders as one box | `ShowElement=True` but `ElementCount=0` | Set `ElementCount` BEFORE assigning `PlacementList`; recompute |
| Preview PNG empty / 0 bytes | `freecadcmd` failed to init GL on this host | Check `render_preview` stderr; fall back to `--no-preview` and render in the GUI |
| Materials don't appear in the GUI | Builder forgot `materials=` kwarg | Always pass the materials dict; do not rely on per-builder `ShapeColor` |
| PartDesign LinearPattern shows only the prototype | Body Tip wasn't promoted to the LP | Explicitly set `body.Tip = lp` after creating the LinearPattern; `pd_caps.build_pd_cap_rows` does this |
| 2D nested LinearPattern returns 0 solids | Known OCCT issue with PartDesign LP-of-LP | Use one 1D LinearPattern per row, stack them with separate Bodies; for true 2D grids use `App::Link` (`ball_array.build_ball_field`) |
| `RuntimeError: Owner document not saved` on `setExpression` | Cross-document `<<Doc>>#Sheet.alias` expression added before `doc.saveAs()` | Save the new doc FIRST, then add the expression (see section 8.11) |
| `<<IC_Common>>#...` resolves to NaN | The referenced doc isn't loaded in this process | `FreeCAD.openDocument("output/IC_Common.FCStd")` before opening / building the dependent doc |
| Link in assembly shows only Substrate (1 solid) | One `App::Link` only references a SINGLE source object | Use `App::LinkGroup` containing one `App::Link` per top-level solid in the source (see `build_ic_assembly._add_package`) |
| TechDraw view is empty / 0 paths | `Source` was set to a hidden object or one with no `Shape.Solids` | Use `_pick_drawable_sources` from `techdraw_datasheet.py`; it filters by `Visibility` and `Solids` |
| TechDraw drawing won't save | Page added in a new doc but views reference objects in a different doc | Drawing pages MUST live in the same document as their `Source`; save the host doc as `<base>_drawing.FCStd` instead of creating a fresh document |
| Inspector shows ``no GuiDocument.xml`` | Builder forgot ``apply_default_visibility`` after ``saveAs`` | Add the call; the model will otherwise open with everything hidden |
| Inspector shows ``Body.solids=1`` but ``<TIP> LP_*.solids=N`` | ``body.Tip`` is still the Pad, not the LinearPattern | Set ``body.Tip = lp`` explicitly (the ``pd_caps`` helper already does this) |
| Components visually clash in FreeCAD (one cap inside another, resistors inside a DRAM body, polymer cap on top of a bulk MLCC) | Cross-array placements were each "correct" in isolation but collide in world space; bbox / spreadsheet checks miss this | Wire up ``interference_audit.assert_clean(doc, pcb_outline_face=...)`` before the preview step. The auditor expands every App::Link array into per-instance bboxes and pairwise-tests them. See section 11.6 + ``build_ddr5_rdimm.py`` for the canonical integration. |
| Component body hangs off the PCB outline / overlaps a notch / sits inside the gold-finger band | Placement keep-out was rectangular and missed an edge case (e.g. left-side R0402 column at x=55.5 sat inside U5's bbox) | Same: run ``assert_clean(..., edge_pad=1.0)`` -- it flags every instance whose XY footprint extends past the PCB outline rectangle shrunk by ``edge_pad`` mm. |
| Inspector shows ``EC=0`` on an ``App::Link`` array | ``ElementCount`` got clobbered when ``PlacementList`` was assigned | Assign ``PlacementList`` first OR re-set ``ElementCount`` after; recompute || Inspector shows ``X-DOC`` expression but value is NaN at runtime | Referenced doc not loaded in the same Python process | ``FreeCAD.openDocument(common_path)`` BEFORE opening / building the dependent doc |
| LinearPattern array runs along the WRONG axis (often Z) | Used `(App::Line, ["H_Axis"])`; the token only applies to sketches | Use `(body.Origin.X_Axis, [""])` for App::Line refs -- see "LinearPattern.Direction" subsection of 8.10 |
| Caps / patterned features stick out into the air or float in Z | Same as above (Direction patterned along Z), or used `OriginFeatures[1]/[2]` assuming `[1]`=X but it's Y | Look up axes by **name prefix** (`X_Axis` / `Y_Axis`), not numeric index; FreeCAD suffixes duplicates `X_Axis001` when multiple Bodies exist |
| Second `PartDesign::Body` raises `no XY_Plane` lookup error | Hard-coded name match (`f.Name == "XY_Plane"`) misses the auto-suffixed `XY_Plane001` | Match by prefix: `f.Name.startswith("XY_Plane")` -- see `pd_caps._origin_xy_plane` |
| STEP export is huge (>>100 MB for a board) | Components are baked into `Part::Compound`s of independent solids; STEP duplicates BRep per instance | Refactor to one hidden prototype `Part::Feature` per footprint + one `App::Link` array per use (`ShowElement=False`, `ElementCount=N`, `PlacementList=[...]`). Wrap the whole thing in an `Assembly::AssemblyObject`; STEP AP214 will then emit mapped items. Section 2.5 measured 256 MB -> 12.5 MB on the GPU HyperCard. |
| `.FCStd` is huge (tens of MB) for a board with many SMT parts | Same root cause: baked Compound duplicates geometry | Same fix: App::Link instancing per footprint, see `build_gpu_hypercard._materialise` |
| Document tree shows a flat list of unrelated objects at root | Assembly was not built per section 2.5 Rule 2 | Wrap children in `App::Part` containers grouped by sub-assembly under an `Assembly::AssemblyObject` root; see `build_gpu_hypercard._build_hierarchy` |
| Nested object inside an `App::Part` is rendered hidden | Pre-2026-05 visibility writer used `not o.InList` and missed container children | Update to current `fcstd_visibility.py`; `_CONTAINER_TYPES` + `_is_logical_root` handle this. No builder-side change needed. |
| Sub-assembly cage / connector points the WRONG way after a frame rotation | Built a raw 3x3 matrix and called `FreeCAD.Placement(m).Rotation` -- the matrix had determinant -1 (a reflection), and Placement silently dropped the reflection part | NEVER build source->world rotations from raw matrices. Compose axis rotations: `rot = R_z.multiply(R_x)`. See section 8.14b. |
| `refresh_pcb_only.py` (or any in-place refresh script) silently destroys visibility / materials | Headless `asm.save()` with `GuiUp==False` drops `GuiDocument.xml` and `DiffuseColor_*` blobs because no ViewObjects exist in memory | Snapshot the GUI zip entries from the source file BEFORE save and re-inject AFTER. See `refresh_pcb_only._snapshot_gui_artifacts` / `_restore_gui_artifacts`. |
| Front-panel parts (OSFP cages, etc.) overlap with procedurally-placed SMT components | Sub-assembly was added AFTER `_place_components` ran, so the placer didn't know about the keep-out | Expose a `<thing>_reservation_rect(...)` helper alongside `add_<thing>(...)`, and reserve BOTH sides in the placer BEFORE `_place_components`. See `osfp_assembly.cage_reservation_rect`. |
| STEP looks wrong in SolidWorks (parts missing / shrunk / floating) but fine in FreeCAD | The FreeCAD geometry + STEP are almost always correct; the consuming CAD mis-imports the deep instanced assembly. Geometry validity does NOT predict which parts drop (the cleanest box can vanish; a part with BOP warnings imports fine) | First re-import the .step into FreeCAD and verify (``export_step.py`` does this). If solids/bbox/validity match, it's SolidWorks: (1) disable 3D Interconnect, (2) import the ``--structure flat`` single-multibody STEP, (3) re-export AP214 from the GUI. See section 8.16. |
| Headless STEP export is always AP242; ``--scheme AP214`` ignored | Both `Import.export` and `ImportGui.export` ignore every schema preference; the AP214/203 dropdown is GUI-only (sets OCCT `write.step.schema` static, not exposed to Python) | Export AP214 from the FreeCAD GUI (Edit > Preferences > Import-Export > STEP > Scheme). Do NOT hand-edit the FILE_SCHEMA header -- AP242 MIM_LF and AP214 use different entities. See section 8.16. |
| Stray duplicate solid in exported STEP (e.g. extra BGA ball) | `Mod/Import` `ExportHiddenObject = True` drags hidden helpers (`BgaBalls_Proto`) into a GUI export | Use `export_step.py` (filters by `Visibility`), or turn the preference off / select only visible parts. See section 8.16. |

---

## 11. Verification workflow (do this after every change)

The golden rule: **never ask the user to "open it in FreeCAD" until you
have inspected the file headlessly and the numbers match expectations.**

1. **Rebuild:**
   ```bash
   cd "$PROJECT" && rm -f output/VSVJ1760.FCStd
   ~/.venvs/freecad-parametric-3.11/bin/python run_vsvj1760.py
   ```
   Use the `run_*.py` CLI wrapper (not the bare `build_*.py`) because
   it surfaces flags and runs the full pipeline (visibility +
   materials + preview + optional drawing).

2. **Inspect with the canonical tool** -- never roll a one-off
   inspector when ``inspect_fcstd.py`` covers the case:

   ```bash
   ~/.venvs/freecad-parametric-3.11/bin/python inspect_fcstd.py \
       output/VSVJ1760.FCStd
   ```

   The default output covers:
   * **ZIP inventory** -- file sizes + annotated tags for
     ``GuiDocument.xml``, ``Document.xml``, every
     ``DiffuseColor_<Name>`` blob (with face count), every
     ``PlacementList`` (App::Link arrays), and every ``.brp``
     geometry file.
   * **GuiDocument.xml summary** -- counts ViewProvider entries and
     flags which ones carry ``ShapeColor`` / ``ShapeMaterial`` /
     ``DiffuseColor`` (per-face). If this section says
     ``no GuiDocument.xml``, the build forgot
     ``apply_default_visibility``.
   * **Top-level Objects** -- one line per render root, with
     ``solids / faces / edges / volume`` and a ``[hidden]`` marker.
     For each ``PartDesign::Body`` the inner features are listed and
     **the Tip is marked with ``<TIP>``**. If a body shows 1 solid
     but its LinearPattern child shows 17, the Tip wasn't promoted
     (see section 8.10).
   * **ExpressionEngine bindings** -- every property that uses an
     expression, with cross-document refs tagged ``[X-DOC]``. Useful
     to verify ``Placement.Base.x = Board.vsvj_offset_x``-style
     bindings made it onto the right object.

3. **Targeted dives:**

   * **Filter by name** when a model has many objects::

       python inspect_fcstd.py output/VSVJ1760.FCStd --filter cap

   * **Per-face normal + center-of-mass** dump (essential before
     designing a ``face_colors`` palette per section 8.8)::

       python inspect_fcstd.py output/VSVJ1760.FCStd \\
           --no-zip --no-gui --no-expr \\
           --faces SiliconDie_Logo

     A face whose ``normal(z) == +1.000`` AND
     ``CoM.z == die_top - logo_depth`` is a recess floor; everything
     else is regular silicon.

   * **Geometry only** (skip XML / zip sections) when you only care
     about solids/faces::

       python inspect_fcstd.py output/MI350.FCStd --no-zip --no-gui

4. **Compare numbers to expectations BEFORE asking the user to look in
   FreeCAD.** Wrong-by-design geometry (missing solids, off-by-N face
   counts, wrong bbox) should be caught here.

5. **Always run with ``--bbox`` after any change involving
   LinearPattern, datum-plane attachment, body-Placement.Base
   assignment, or any feature whose final WORLD position you can
   compute from spreadsheet values.** ``solids=17 faces=102`` is not
   enough -- features can build correctly and still land in the wrong
   place. See section 11.5 for the canonical recipe.

6. **Then** ask the user to ``File → Close`` + reopen.

### Mini inline inspector (for one-off probes)

If you need a more bespoke dump than ``inspect_fcstd.py`` provides,
the canonical 8-line headless probe is:

```python
import sys
sys.path.insert(0, '<project-root>')
import freecad_runtime; freecad_runtime.ensure_freecad()
import FreeCAD
d = FreeCAD.openDocument('output/VSVJ1760.FCStd')
for o in d.Objects:
    shp = getattr(o, 'Shape', None)
    if shp and len(shp.Solids):
        bb = shp.BoundBox
        print(f'{o.Name:25s} solids={len(shp.Solids):>4} '
              f'faces={len(shp.Faces):>3} '
              f'Z[{bb.ZMin:6.2f},{bb.ZMax:6.2f}]')
```

Write to ``/tmp/inspect_*.py`` (NEVER the project folder) and delete
it when done.

---

## 11.5 Geometric placement verification (CATCH FLOATING / WRONG-AXIS BUGS)

`solids=17 faces=102` looks healthy. The geometry was built. The Body
recomputed without error. **It can still be entirely in the wrong
place.** This section exists because we shipped a release where the
decoupling caps were patterned along the **Z axis** (sticking 20 mm
straight up into the air) and every "is the build OK?" check passed
because the *shapes* were correct -- only the *positions* were wrong.

### The mandatory check

After any change that touches: ``PartDesign::LinearPattern``,
``PartDesign::Mirrored``, datum-plane attachment, ``body.Placement``,
or anything else whose final world position you can compute from
spreadsheet values, run:

```bash
~/.venvs/freecad-parametric-3.11/bin/python inspect_fcstd.py \
    output/VSVJ1760.FCStd --no-zip --no-gui --no-expr --bbox \
    --filter Cap
```

You will see one line per top-level body PLUS a second line with the
WORLD-frame bounding box. **Compare every Z range and every X/Y span
to what you computed from `Params`.** A single misplaced bbox catches:

* features patterned along the wrong axis (a "row" with `Z[0,21]` is
  always wrong if your design says caps are 0.5 mm tall),
* features built at body-local origin but never translated to their
  intended site (bbox stuck around `(0,0,0)`),
* features with the wrong sign (left row at `+X` instead of `-X`),
* and any datum plane that drifted because its `AttachmentOffset`
  expression didn't recompute.

### Worked example -- the cap-floating bug we shipped (and how it should have been caught)

The buggy build of `output/VSVJ1760.FCStd` with `--bbox --filter Cap`
gave (excerpt):

```
DecouplingCaps_top_r0      Body  solids=17 ...   @(0.00,0.00,0.30)
                                                  bbox X[ -10.90,  -9.90] Y[ 12.70, 34.00] Z[ 0.30,  0.80]
DecouplingCaps_right_r0    Body  solids=17 ...   @(0.00,0.00,0.30)
                                                  bbox X[  12.70,  13.20] Y[-10.90, -9.90] Z[ 0.30, 21.60]
```

Two red flags an agent should have caught immediately:

1. **`top_r0` row Y spans 21 mm** but a row of 17 caps at 1.3 mm pitch
   should span ~21 mm along **X**, not Y. The pattern ran on the
   perpendicular axis.
2. **`right_r0` Z spans 21 mm** -- caps are 0.5 mm tall! Pattern ran
   along Z (straight up).

Both originate from the same root cause documented in section 8.10
(LinearPattern.Direction sub-element token mismatch + wrong
``OriginFeatures`` index). After the fix the same probe shows:

```
DecouplingCaps_top_r0      bbox X[ -10.90,  10.90] Y[ 12.70, 13.20] Z[ 0.30, 0.80]   # OK
DecouplingCaps_right_r0    bbox X[  12.70,  13.20] Y[-10.90, 10.90] Z[ 0.30, 0.80]   # OK
```

### Quick mental model for "is this bbox right?"

For an N-instance LinearPattern at pitch P, the pattern axis span is
exactly ``(N-1) * P``. Everything else (Z, perpendicular axis) should
match the single-instance footprint. Write the expected values down
**before** opening the inspector output -- it is far easier to spot a
wrong number when you already know what the right one is.

### What this check does NOT catch

* Intersections / overlaps between objects (the bbox doesn't say
  whether caps clip into the die). For overlap checks use
  ``Part.Shape.common(other)`` and look at ``common.Volume``.
* Visibility (a perfectly-placed object set to `Visibility=False`
  still won't render). The GuiDocument.xml summary in section 12
  catches that.
* Per-face coloring (the bbox doesn't reveal whether the etched
  recess faces got their matte material). Use ``--faces OBJ`` for
  that, per section 8.8.

---

## 11.6 Component interference and overhang verification (CATCH PLACEMENT BUGS)

### Prime Directives + how they're enforced (read this first)

The whole verification stack exists to enforce THREE machine-checked
PRIME DIRECTIVES. `agent_tools.py check <name> --regen` runs them and
prints a **PRIME DIRECTIVES** roll-up (✓ pass / ~ waived / ✗ violation):

1. **Sketch-based features** — every body is `Sketch → Pad/Pocket/
   Revolution/Loft → Chamfer/Fillet`; even freeform profiles are editable
   sketch B-splines (`add_param_spline_profile`), never baked point lists.
   → check `sketch_based`.
2. **Every dimension tabulated + GUI-regenerable** — each feature dim and
   non-zero placement is `setExpression`-bound to a `Params` alias and
   every sketch is `FullyConstrained`; placements seated on measured
   surfaces use `bind_placement` / `seat_measured_body` so the derived
   value is still tabulated. → checks `params_bound` + `regen_proof`
   (the latter perturbs a `Params` cell and confirms the solid MOVES).
3. **Real solid interference** — mating parts touch but don't
   interpenetrate, and (for `--profile mechanical`) nothing floats. A
   bbox-overlap count of 0 is NOT proof. → check `solid_interference`
   (and the builder-side `assert_clean(solid=True, ...)` below).

`--profile {auto,mechanical,pcb}` tunes Directive 3: `mechanical` requires
full connectivity (a floating part fails) and always runs the solid check;
`pcb` allows non-touching SMT parts (interpenetration only); `auto` skips
the solid check on >40 parts.

**Exceptions are declared, never silent.** A deliberate departure from a
directive is recorded in the part README (or a `DIRECTIVE_EXCEPTIONS.md`
sidecar) with a marker `check` reads:
`<!-- directive-exception: <check_name> -- <reason> -->`. That one check is
downgraded to a printed WAIVER (visible in the roll-up with its reason);
an *undeclared* red directive still fails the build. A green
`tip_promoted`/`visible_solids` with a RED directive is NOT done.

---

Section 11.5 catches features built in the wrong place (wrong axis,
floating in Z). It does NOT catch the next class of bug: every
individual component builds at a correct world (x, y, z) but two of
them *occupy the same physical space* or one of them *hangs off the
PCB edge*. A cap at (66.5, 25) with bbox X[66, 67] Y[24.875, 25.125]
is "correct" by every single-object check, yet if another cap landed
at (66.5, 25.0) the two interpenetrate and the file is wrong.

This bit us hard on the DDR5 RDIMM (May 2026): two `BulkCaps_Back`
sat physically inside a `BulkPoly_Back` polymer cap; a row of
`R0402_Back` resistors sat *inside* the back-side DRAM U15/U16
bodies; the front `C0402` cap row around the SPD hub had two caps
sitting *inside* the SPD body. None of these were visible in the
bbox / spreadsheet / GuiDocument inspection -- the individual
positions were each "valid", just colliding with one another.

### The mandatory check (every builder, every rebuild)

Use the shared helper. It walks every visible solid in the document,
expands `App::Link` arrays into per-instance bboxes, and flags every
cross-array XY+Z bbox intersection plus every instance that hangs
past the PCB outline:

```python
from interference_audit import assert_clean
assert_clean(
    doc,
    pcb_outline_face=geom["outline_face"],   # the loaded PCB outline
    edge_pad=1.0,                            # mm of board-edge keep-out
    skip_arrays=("PCB", "GoldFingers", "MountingHolePads"),
    label="<MyBuilder>",
    raise_on_issue=True,   # build aborts on any new collision
)
```

Call it **between** `apply_default_visibility(...)` and `render_preview(...)`.
It runs in ~1 s for a 150-instance board.

Output on the DDR5_RDIMM build:

```
[interference_audit:DDR5_RDIMM] clean: 0 overlaps, 0 overhangs
```

Or, on regression:

```
[interference_audit:DDR5_RDIMM] 15 issue(s):
  OVERLAP U15_DRAM_B   <-> R0402_Back[0]      XY=(0.50x1.00) mm  Z=0.40 mm
  OVERLAP U_SPD        <-> C0402_Front[31]    XY=(0.50x0.50) mm  Z=0.50 mm
  OVERLAP BulkCaps_Back[1] <-> BulkPoly_Back[0] XY=(0.80x1.22) mm Z=0.85 mm
  ...
```

The line tells you exactly which two instances clash and by how
much, so you can move one side a millimetre and re-run.

### Non-rectangular boards — the overhang check tests the REAL outline

PCBs are almost never rectangles (PCIe brackets, side notches,
mounting scallops). A component can sit **inside the board's bounding
rectangle yet hang over a cut-out** — e.g. a 143 mm DDR5 socket whose
left end lands in a side notch where the board edge steps inward. A
bbox-only overhang test MISSES this. ``interference_audit`` therefore
tests every instance's four XY footprint corners for **actual
containment in the PCB outline face** (``Face.isInside``), not just
the face's bounding box. Pass the real top face:

```python
assert_clean(doc, pcb_outline_face=top_face, edge_pad=0.5, ...)
```

When you place any large part near a board edge (sockets, connectors,
brackets), probe the real outline FIRST to find the valid window —
don't trust the bbox:

```python
# Is a candidate footprint fully on-board?
def corners_ok(cx, cy, halfx, halfy, face, face_z):
    pts = [(cx-halfx, cy-halfy), (cx+halfx, cy-halfy),
           (cx+halfx, cy+halfy), (cx-halfx, cy+halfy)]
    return all(face.isInside(FreeCAD.Vector(x, y, face_z), 1e-4, True)
               for (x, y) in pts)
```

Intended edge protrusions (a panel-mount OSFP cage bezel that
overhangs the bracket edge by ~1 mm by design) go in ``skip_arrays=``
so they don't raise a false overhang. Everything else that prints
``OVERHANG ... off-board corner (x, y)`` is a real bug — move the part
inboard until the corners are contained.

### What gets checked, what doesn't

| Checked | Skipped (intentionally) |
|---|---|
| All visible top-level `Part::Feature` solids | Containers (`App::Part`, `App::LinkGroup`, `Assembly::AssemblyObject`, `App::DocumentObjectGroup`) |
| Every per-instance placement in an `App::Link` array | `Visibility = False` prototypes |
| Cross-array XY-projected bbox intersection (with Z gate) | Intra-array pairs (the generator's deterministic loop is trivially reviewable) |
| Per-instance overhang vs the PCB outline rectangle, shrunk by `edge_pad` | Anything listed in `skip_arrays=` (typically the PCB itself, the gold fingers, mounting-hole pads) |

The pair check is bbox-based: it can have false positives if two
parts share a face *exactly* tangentially (e.g. a cap sitting on
the PCB top edge), and false negatives if two parts overlap purely
along curved profiles inside their bboxes. Both cases are rare on
PCB layouts; for the cases that do occur, use ``ignore_pairs=()`` to
silence known-safe pairs.

### When you hit issues

1. Read each line: `OVERLAP A <-> B  XY=(w x h) mm  Z=z mm`. The
   array names tell you which generator placed each side; the XY
   overlap tells you which axis to move things on; the Z overlap
   tells you they're on the same face (vs front/back).
2. Move **one** of the two arrays (the one with more freedom -- a
   resistor row is easier to move than a DRAM bank).
3. Re-run the build. The auditor regenerates from the new
   placements, so any new collisions surface immediately.
4. Once clean, flip the audit to `raise_on_issue=True` so any
   regression aborts the build.

### Forbidden patterns the audit catches

* "I placed a 4-cap row inside a chip's footprint without checking
  the chip's bbox" -- e.g. R0402 strips at the X centre of a DRAM.
* "I placed an 8-cap grid that overlaps the polymer caps I also
  placed at the same Y." -- the BulkCaps/BulkPoly clash above.
* "I built a cap row outside the PCB outline because my keep-out
  rectangle was a millimetre too big." -- caught as OVERHANG.
* "I forgot a side-retention notch is a real cutout, not just a
  band of green." -- the `edge_pad` rectangle doesn't include
  notches; for tighter checks reduce `edge_pad` to 0.5 mm AND
  add manual rectangular keep-outs in the placer.

### Updating the checklist (section 9)

Every new builder MUST add `assert_clean(...)` immediately before
the preview step, with the `pcb_outline_face` (if any),
appropriate `skip_arrays`, and `raise_on_issue=True`. Treat audit
failures the same as Python exceptions -- they stop the build.

---

## 12. Inspection toolkit reference

A summary of every diagnostic capability available in this repo.

### 12.1 ``inspect_fcstd.py`` -- the workhorse

| Flag | Effect |
|---|---|
| (positional) | Path to the .FCStd to inspect |
| ``--filter STR`` | Only show objects whose Name or Label contains STR (case-insensitive). Applies to both objects + expressions. |
| ``--faces OBJ`` | Per-face dump (normal-z, CoM xyz, area) for the named object. Repeatable. |
| ``--bbox`` | Print the WORLD bounding box (X/Y/Z min..max) under every top-level object that has solids. Critical for catching mis-placed geometry (see section 11.5). |
| ``--no-zip`` | Skip ZIP inventory section |
| ``--no-gui`` | Skip GuiDocument.xml summary |
| ``--no-expr`` | Skip ExpressionEngine listing |

The inspector loads each document in a clean FreeCAD process (via
``freecad_runtime.ensure_freecad()``) and closes it on exit, so you
can run it in a loop without leaking state.

### 12.2 Quick probes you should always know

* **How many top-level visible solids does a doc have?**

  ```bash
  python inspect_fcstd.py output/MI350.FCStd --no-zip --no-gui --no-expr \
    | grep -E '^[A-Z].* solids='
  ```

* **Does the file have a GuiDocument.xml at all?**

  ```bash
  unzip -l output/VSVJ1760.FCStd | grep -E 'GuiDocument|DiffuseColor'
  ```

* **Are cross-document expressions actually persisted?**

  ```bash
  python inspect_fcstd.py output/IC_Board.FCStd --no-zip --no-gui \
    | grep X-DOC
  ```

* **Did the App::Link array land at the right placements?**

  ```bash
  python inspect_fcstd.py output/VSVJ1760.FCStd --filter BgaBalls
  # look at: EC=1760  pls=1760  ShowElement=False
  ```

* **Are the materials really in the zip and assigned per object?**

  ```bash
  python inspect_fcstd.py output/VSVJ1760.FCStd --no-zip --no-expr \
    | grep -E 'vis=|material'
  ```

* **Did every patterned body land at its computed world position?**
  (See section 11.5 for the full recipe.)

  ```bash
  python inspect_fcstd.py output/VSVJ1760.FCStd \
    --no-zip --no-gui --no-expr --bbox --filter Cap
  ```

  For every row, check that the Z-bbox equals the feature's height
  (not the row length!) and that the pattern axis spans
  ``(N-1) * pitch``.

### 12.3 Live (interactive) probing

When you need to poke at the FreeCAD Python API (e.g. "what
properties does ``Assembly::AssemblyObject`` expose?"), write the
script into ``/tmp/probe_*.py`` and run it; do NOT use a here-doc
in zsh (it mangles multi-line strings):

```python
# /tmp/probe_props.py
import sys
sys.path.insert(0, '<project-root>')
from freecad_runtime import ensure_freecad; ensure_freecad()
import FreeCAD
doc = FreeCAD.newDocument("Probe")
o = doc.addObject("Assembly::AssemblyObject", "T")
print(sorted(p for p in o.PropertiesList if not p.startswith('_')))
```

Then:

```bash
~/.venvs/freecad-parametric-3.11/bin/python /tmp/probe_props.py
```

### 12.4 Catching the five most common silent failures

| Symptom in inspector output | What it means |
|---|---|
| Body line says ``solids=1`` but ``<TIP>`` line says ``solids=N`` (N>1) | The LinearPattern is computed but ``body.Tip`` is still the Pad. The body will render as one cap in FreeCAD. Fix: ``body.Tip = lp`` after creating the LinearPattern. |
| ``no GuiDocument.xml`` in the GUI section | Builder didn't call ``apply_default_visibility``. The model will open with everything hidden. |
| ``ShowElement=False`` + ``EC=0`` on an ``App::Link`` | ``ElementCount`` was set BEFORE ``PlacementList`` and got clobbered. Set ``PlacementList`` first OR explicitly re-set ``ElementCount`` after. |
| ``X-DOC`` expression present but value resolves to NaN at runtime | The referenced doc isn't loaded in this Python process. Always ``FreeCAD.openDocument("output/IC_Common.FCStd")`` before opening / building the dependent doc. |
| ``--bbox`` shows the wrong axis spans the pattern length (e.g. ``Z[0,21]`` on a 0.5 mm-tall cap row) | LinearPattern picked the wrong axis. Either the sub-element token mismatches the reference type (see section 8.10 "LinearPattern.Direction"), or ``OriginFeatures`` was indexed by number assuming the wrong layout. Look axes up by **Name prefix**. |

---

## 13. Helper-module API reference (cheat sheet)

Every public helper and its canonical signature.

### ``freecad_runtime``
```python
ensure_freecad() -> Path
```
Inject FreeCAD's lib dir into ``sys.path`` if ``import FreeCAD``
isn't already working. Idempotent. Returns the lib dir. Searches
``$FREECAD_LIB_DIR``, ``/Applications/FreeCAD.app/...``, Linux/
Windows defaults.

### ``freecad_sketch_helpers``
```python
add_rect_centered_sketch(sketch, w, h, expr_w=None, expr_h=None)
add_circle_with_expr(sketch, cx, cy, r, expr_cx, expr_cy, expr_r)
```
Build expression-bound primitives in an existing Sketch. ALWAYS
substitute ``0.001`` for raw zero coordinates (Sketcher solver
degenerates at exactly 0).

### ``dxf_logo``
```python
load_dxf_shape(path) -> Part.Compound        # all entities as wires/curves
make_logo_faces(path) -> Part.Compound       # filled glyph faces (with holes)
build_faces_from_wires(wires) -> Part.Compound  # dedup + even-odd holes
```
Pure-Python (``ezdxf``) DXF loader. Auto-expands INSERT/BLOCK
references and uses ``periodic=False`` for splines (see section 6).
``build_faces_from_wires`` is the shared contour→faces core (even-odd
nesting by true containment, counter cut); ``svg_logo`` reuses it so DXF
and SVG holes behave identically. NOTE: `dxf_logo` **skips `HATCH`**, so a
DXF whose filled glyphs are hatched loses its counters — prefer SVG.

### ``svg_logo`` (preferred logo importer)
```python
make_logo_faces(path) -> Part.Compound          # FILLED glyph faces (holes cut)
make_stroke_outlines(path, *, width_override=None, width_scale=1.0)
    -> Part.Compound | None                     # fill:none stroke -> ribbons
load_svg_logo(path) -> dict                     # both in one pass:
#   {"filled": Compound|None, "stroked": Compound|None,
#    "viewbox_h": float, "n_filled_wires": int, "n_stroked_wires": int}
```
Stdlib-only SVG reader (no deps, no Draft/PySide). Full path grammar
(`M L H V C S Q T A Z`, rel+abs), `transform` + CSS class resolution,
viewBox y-flip (upright, not mirrored). Honours the file's fill-vs-stroke
intent: `fill` != none → solid glyph faces; `fill:none`+`stroke` → outline
ribbons. See section 6.

### ``materials``
```python
MATERIALS: Dict[str, Material]               # canonical registry
Material(name, diffuse, ambient=..., specular=..., emissive=...,
         shininess=0.20, transparency=0.0)
Material.tweak(**overrides) -> Material      # shallow copy
Material.as_property_material_tuple() ->
    (ambient, diffuse, specular, emissive, shininess, transparency)
get(name) -> Material                        # raises KeyError with list
```
Pre-defined keys: ``solder_mask_green``, ``nickel_steel``,
``silicon_die``, ``silicon_etched``, ``mlcc_ceramic``,
``sac305_solder``, ``copper``, ``tantalum_polymer``,
``ic_epoxy_black``, ``tin_lead``, ``pcb_solder_mask``,
``inductor_ferrite``, ``gold_plating``, ``cage_nickel``,
``anodized_aluminum``.

### ``fcstd_visibility``
```python
apply_default_visibility(
    doc, output_path, *,
    superseded=None,      # {hidden_name: visible_replacement_name}
    extra_colors=None,    # {name: (r,g,b)}  -- uniform ShapeColor
    materials=None,       # {name: Material | 6-tuple}  -- PBR
    face_colors=None,     # {name: [(r,g,b), ...]}  -- per-face DiffuseColor
)
build_default_visibility(doc, *, superseded=None, extra_colors=None)
    -> (visibility_dict, colors_dict)
write_gui_visibility(path, visibility, colors=None,
                     materials=None, face_colors=None)
```
``apply_default_visibility`` is the recommended one-shot. The lower-
level ``write_gui_visibility`` is for callers needing manual
visibility control. ``len(face_colors[name])`` MUST equal
``len(obj.Shape.Faces)`` -- verify with the inspector.

**Container-aware:** the writer recognises pure container types
(``App::Part``, ``App::LinkGroup``, ``Assembly::AssemblyObject``,
``App::DocumentObjectGroup``) and treats objects nested inside them
as "logically top-level" for the default-visible rule. Builders that
follow section 2.5's hierarchy contract do not need to special-case
visibility for nested objects -- pass the materials/colors map keyed
by object name and it works regardless of nesting depth.

### ``ball_array``
```python
build_ball_field(
    doc, *,
    mode="link",          # "link" | "compound"
    nx, ny, pitch,
    radius, truncation,
    excluded=None,        # iterable of (ix, iy) tuples to skip
    feature_name="BgaBalls",
) -> (main_feature, prototype_or_None)
```
Defaults to ``mode="link"`` (App::Link with ElementCount +
PlacementList), 50-80% smaller than baked compound. The prototype
helper is auto-hidden via the visibility writer.

### ``pd_caps``
```python
build_pd_cap_rows(
    doc, *,
    name_prefix, sub_z, cap_x, cap_y, cap_z,
    rows=[
        dict(side="top", along="x", n=20, pitch=1.3, center_off=12.4),
        ...
    ],
) -> [PartDesign::Body, ...]
cap_ring_rows(
    *, half_die_x, half_die_y, cap_y, cap_gap, cap_pitch,
    die_count_x, die_count_y,
) -> [dict, ...]           # ready to pass as `rows=`
```
Each row becomes one Body (``<prefix>_<side>``) with Sketch + Pad +
LinearPattern. The helper **always** sets ``body.Tip = lp`` so the
body renders the whole array, not just the prototype.

### ``render_preview``
```python
render_preview(
    fcstd_path, png_path, *,
    width=1600, height=1000,
    view="isometric",     # | "top" | "bottom" | "front" | "right"
    timeout=90.0,
) -> bool
```
Subprocess-launches ``freecadcmd``. Returns True on success;
returns False (and prints stderr) on any failure (no GL, missing
``freecadcmd``, etc.). Best-effort -- callers should not crash if
this returns False.

### ``blender_render``
```python
render_blender(
    fcstd_path, png_path, *,
    material_map=None,    # {ObjName-or-substring: MATERIALS key} overrides
    width=1920, height=1200,
    samples=160,          # Cycles samples
    engine="CYCLES",      # | "BLENDER_EEVEE"
    view="hero",          # hero | iso | iso_left | front | right | top
    lens_mm=80.0,
    film_transparent=False,
    floor=True,
    lin_defl=0.03, ang_defl=0.25,   # MeshPart tessellation tolerances
    blender_bin=None,     # else $BLENDER -> /Applications/Blender.app -> $PATH
    timeout=600.0,
    keep_temp=False,
) -> bool
```
Photoreal render via a headless Blender subprocess (section 8.9b).
Tessellates the visible solids to ``.ply`` with ``MeshPart``, maps each
object Name to a ``materials.MATERIALS`` PBR material (substring rule
table + ``material_map`` overrides), and renders Cycles on the GPU.
Best-effort: returns False if Blender is missing. Requires
``Material.as_pbr()`` and the ``metallic`` field in ``materials.py``.
The companion ``blender_render_job.py`` runs *inside* Blender and must
NOT be imported by the FreeCAD venv.

### ``techdraw_datasheet``
```python
build_datasheet(
    fcstd_path, *,
    out_dir=None, title=None,
    template=None,        # defaults to FreeCAD's A4 landscape SVG
    overall_scale=None,   # None = auto-fit ~120mm view width
) -> (drawing_fcstd_path, svg_path_or_None)
```
Adds a TechDraw page (iso/top/front/right) to the source document
and saves a ``<basename>_drawing.FCStd``. Also writes
``<basename>_drawing.svg`` (1100+ lines of real geometry).

### ``build_ic_common``
```python
build(*, output_path=None, close_doc=True) -> str  # path written
```
Writes ``output/IC_Common.FCStd`` holding a ``Globals`` spreadsheet
of JEDEC-style shared constants. Adding a new shared value: append
a row to the ``GLOBALS`` table at the top of ``build_ic_common.py``
and rebuild.

### ``build_ic_assembly``
```python
build(*, output_path=None, write_preview=True, close_doc=True) -> str
```
Multi-package board demo. Opens ``IC_Common.FCStd``,
``VSVJ1760.FCStd``, ``MI350.FCStd`` (building them if missing) and
creates an ``IC_Board.FCStd`` that ``App::Link``s their top-level
solids inside per-package ``App::LinkGroup`` containers. Adds a
``Board`` spreadsheet whose aliases drive the link group
placements via ``setExpression``.

### ``inspect_fcstd``
```python
inspect(
    fcstd_path, *,
    show_zip=True, show_gui=True, show_expr=True,
    show_bbox=False,              # print WORLD bbox per top-level body
    name_filter=None,             # case-insensitive substring
    face_targets=(),              # iterable of object names
) -> None
```
Headless inspector. Also runnable as a CLI -- see section 12. **Pass
``show_bbox=True`` (or ``--bbox`` on the CLI) after any LinearPattern
or datum-attachment change** -- this is the only check that catches
correctly-built-but-wrong-place geometry. See section 11.5.

---

## 13.5 CLI reference (every entry point)

| Command | Purpose | Key flags |
|---|---|---|
| ``run_vsvj1760.py`` | Build VSVJ1760 package | ``--output PATH`` ``--no-balls`` ``--ball-mode {link,compound}`` ``--caps-mode {partdesign,compound}`` ``--no-preview`` ``--with-drawing`` ``--keep-open`` |
| ``run_mi350.py`` | Build MI350 package | same as above plus ``--no-logo`` |
| ``run_mmc_sr_jr_4port.py`` | Derive 4-port MMC adapter | ``--output PATH`` |
| ``run_mmc_sr_jr_6port.py`` | Derive 6-port MMC adapter | ``--output PATH`` |
| ``build_ic_common.py`` | Write ``IC_Common.FCStd`` | (no flags; rebuild before any cross-doc work) |
| ``build_ic_assembly.py`` | Board-level assembly demo | (no flags; rebuilds dependencies if missing) |
| ``run_gpu_hypercard.py`` | GPU HyperCard PCB assembly | ``--output PATH`` ``--pcb PATH`` ``--seed N`` ``--no-components`` ``--no-preview`` ``--with-drawing`` ``--keep-open`` |
| ``refresh_pcb_only.py`` | Swap in fresh PCB + PCIe gold fingers on an existing assembly | ``--assembly PATH`` ``--pcb PATH`` |
| ``techdraw_datasheet.py FCSTD`` | Generate 4-view drawing | ``-o DIR`` ``--title STR`` ``--template SVG`` ``--scale FLOAT`` |
| ``export_step.py FCSTD`` | Verified STEP export for downstream CAD (SolidWorks) | ``-o PATH`` ``--structure {assembly,flat}`` ``--no-balls`` ``--no-verify`` (``--scheme`` informational: headless is AP242-only) |
| ``render_preview.py FCSTD`` | Standalone PNG render | ``-o PNG`` ``--width N`` ``--height N`` ``--view {isometric,top,bottom,front,right}`` |
| ``blender_render.py FCSTD`` | Photoreal Blender render (section 8.9b) | ``-o PNG`` ``--view {hero,iso,iso_left,front,right,top}`` ``--samples N`` ``--width N`` ``--height N`` ``--engine {CYCLES,BLENDER_EEVEE}`` ``--lens MM`` ``--lin-defl MM`` ``--ang-defl RAD`` ``--transparent`` ``--no-floor`` ``--keep-temp`` |
| ``inspect_fcstd.py FCSTD`` | Headless inspector | ``--filter STR`` ``--faces OBJ`` ``--bbox`` ``--no-zip`` ``--no-gui`` ``--no-expr`` |

All ``run_<part>.py`` wrappers additionally accept the shared
``--render [VIEW]`` family (``--render-samples`` ``--render-width``
``--render-height`` ``--render-transparent`` ``--render-output``) which
fires a best-effort photoreal Blender render into
``projects/<part>/renders/`` after the build -- see section 8.9b and
``render_cli.py``. Their ``--output`` defaults now point at
``projects/<part>/output/`` (section 19); pass ``--output`` to override.

All commands are launched with the FreeCAD-compatible venv:

```bash
~/.venvs/freecad-parametric-3.11/bin/python <command> [args]
```

---

## 13.6 FreeCAD source code landmarks

When the wiki is wrong or unclear, the shipped FreeCAD source is the
ground truth. Useful files for this project:

| Path under ``/Applications/FreeCAD.app/Contents/Resources/`` | What's in it |
|---|---|
| ``Mod/BIM/OfflineRenderingUtils.py`` | Canonical headless serialiser for ``GuiDocument.xml``, ``ShapeColor``, ``DiffuseColor`` (ABGR blob format), and ``App::PropertyMaterial``. **Our ``fcstd_visibility.py`` mirrors this format**. |
| ``Mod/Part/parttests/ColorTransparencyTest.py`` | Working example of ``obj.ViewObject.ShapeAppearance[0].DiffuseColor`` (FreeCAD 1.1 new material API). |
| ``Mod/TechDraw/TechDrawTools/`` | TechDraw helper modules; reference for ``DrawViewPart`` / ``DrawPage`` construction. |
| ``share/Mod/TechDraw/Templates/Default_Template_A4_Landscape.svg`` | The default page template the datasheet generator uses. Drop in a custom title-block SVG to override. |
| ``Mod/Spreadsheet/`` | Spreadsheet alias + expression engine internals. |
| ``Mod/Assembly/`` | ``Assembly::AssemblyObject`` definitions; check property names if joints break headlessly. |
| ``lib/FreeCAD.so`` | The core extension module; verifies the venv is ABI-matched (``otool -L`` to confirm Python version). |

Use grep to find an exact symbol::

    grep -rn "ShapeAppearance" /Applications/FreeCAD.app/Contents/Resources/Mod/ \\
      | head -20

---

## 14. Style & conventions

- Keep `build_vsvj1760.py` as one cohesive script. The fancy `src/fc_parametric/`
  module layout exists for reference but the user runs the flat script. Don't
  refactor into a package without asking.
- Add cosmetic params (chamfer sizes, fillet radii, colors) as spreadsheet
  aliases so the user can tweak them live.
- Color real-material families consistently -- but **always go through
  the `materials` registry**, not raw RGB tuples (see section 8.6 and
  the API reference in section 13):
  - Substrate: `MATERIALS["solder_mask_green"]`
  - Stiffener metal: `MATERIALS["nickel_steel"]`
  - Silicon: `MATERIALS["silicon_die"]` (or `silicon_etched` for matte recesses)
  - MLCC caps: `MATERIALS["mlcc_ceramic"]`
  - Solder: `MATERIALS["sac305_solder"]`
- Comment **why**, not what. Especially explain non-obvious `Reversed=True`,
  unusual offsets, and any workaround for an OCCT/FreeCAD quirk — the next
  agent (or future you) will thank you.
- Never invent FreeCAD API. If unsure, write a `/tmp/probe_*.py`, run it
  against the venv, and copy the working pattern.
- After EVERY material/visibility change, re-run
  ``inspect_fcstd.py <output>.FCStd`` and confirm the GUI section shows
  the expected ``material`` / ``face-colors`` flags. Don't assume --
  verify.

---

## 15. When you're stuck

Reference files in this order:
1. **`inspect_fcstd.py <suspect>.FCStd`** — run this FIRST. Most "FreeCAD
   shows nothing / wrong" bugs are visible in the inspector output
   (missing GuiDocument.xml, Tip not promoted, EC=0, etc.).
2. **`connectx8_housing_v8.py`** — the proven, working Macro that established
   the PartDesign + Spreadsheet idioms.
3. **`build_vsvj1760.py`** — the current canonical example covering bodies,
   datums, fillets/chamfers, DXF logo cut, large compounds, App::Link
   arrays, PartDesign cap rows, materials, face colors, preview, and
   `--with-drawing` integration.
4. **`build_mi350.py`** — canonical multi-die IC package builder.
5. **`build_mmc_sr_jr_4port.py` / `build_mmc_sr_jr_6port.py`** — canonical
   imported-BRep slice/repeat workflow for extending an existing solid without
   source sketches.
6. **`build_ic_assembly.py`** — canonical board-level assembly + `App::LinkGroup`
   of `App::Link`s pattern.
7. **`techdraw_datasheet.py`** — canonical headless TechDraw + SVG export.
8. **FreeCAD source landmarks** -- see section 13.6 for the file-by-file
   map. ``Mod/BIM/OfflineRenderingUtils.py`` in particular is where
   the GuiDocument.xml + DiffuseColor blob format comes from.
9. `https://wiki.freecad.org` for API reference — note that examples often
   assume GUI is up; adapt for headless.

If you must experiment, do it in `/tmp/probe_*.py` files. Clean them up when done.
Never leave scratch in the iCloud project folder.

---

## 16. The shared component library (`component_library/`) — USE IT

Every reusable SMT part type (MLCC capacitors, chip resistors, QFN /
QFP / SOIC / SOT / DPAK / D2PAK / SOD / BGA / XTAL / connector / MOSFET
packages, molded power inductors, DDR5 DRAM FBGA, tantalum / polymer
bulk caps) lives in **one** place: the `component_library/` Python
package at the project root. Both `build_gpu_hypercard.py` and
`build_ddr5_rdimm.py` import from it -- the DDR5 caps and the GPU
HyperCard caps are now literally the SAME body shape.

### Why this matters (the bug this section exists to prevent)

Before this library existed, the DDR5 builder defined its own local
`make_mlcc` that returned a **plain `Part.makeBox`** -- no
metallised end caps, no chamfer, 1 solid / 6 faces per cap. The GPU
HyperCard, using `pcb_components.py`, made the *same EIA size cap*
with **3 solids + 78 chamfered faces** (body + 2 end caps + bevels).
The two boards visually disagreed on what a "0402 capacitor" looks
like. Same physical part, two completely different renderings.

A second, subtler instance of the same bug shipped briefly: even
after both builders called `component_library`, the GPU HyperCard
loaded the high-detail shape from
`docs/capacitors_parts/C0402.fcstd` (rounded end-cap fillets, ~78
faces, 0.524 mm true measured height) via the named-registry
factory, while the DDR5 builder -- which calls `make_mlcc(L, W, H)`
with Params-driven sizes -- got only the parametric 3-box approx.
The fix was twofold:

* `component_library.CAP_LIB_DIR` now resolves to the project's
  `docs/capacitors_parts/` directory (the original path inside the
  package didn't exist, so EVERY caller silently fell back to the
  parametric shape -- the GPU HyperCard had been rendering plain
  boxes too, nobody noticed because it had no DDR5 next to it for
  comparison).
* `make_mlcc(L, W, H)` / `make_polymer_bulk(L, W, H)` now auto-
  match the (L, W, H) to a known EIA spec (tolerance 0.06 mm) and
  return the library shape when one exists -- so Params-driven
  callers like the DDR5 builder get the same detailed body as the
  named-lookup callers like the GPU HyperCard. Pass
  `prefer_library=False` to force the parametric form (regression
  tests, debugging).

**Forbidden:** re-defining the same shape locally in a builder. If
you find yourself writing `make_mlcc`, `make_chip_resistor`,
`make_qfn`, `make_dram`, `make_inductor`, etc. inside a `build_*.py`
file, STOP. The shape already exists in the library, or it belongs
in the library if it doesn't.

**Also forbidden:** using `make_mlcc(...)` for chip resistors or
bulk polymer caps just because the call signature looks similar.
Those have their own factories (`make_chip_resistor`,
`make_polymer_bulk`) that pick the right body proportions, the right
end-cap fraction, and -- critically -- the right material category
in the registry. Cross-wiring them was an early DDR5 bug.

### Public API surface

```python
from component_library import (
    # Parametric factories -- caller supplies (L, W, H) in mm.
    # Returned shape: centered on (X=0, Y=0), bottom at Z=0,
    # long axis along +X.
    beveled_box,            # generic centered box with optional chamfer
    make_mlcc,              # MLCC: ceramic body + 2 metallic end caps
    make_polymer_bulk,      # tantalum / polymer bulk cap (wider end caps)
    make_chip_resistor,     # chip resistor: dark body + 2 light end caps
    make_ic_block,          # generic IC body (QFN/BGA/SPD/TS) -- bevelled
    make_inductor_molded,   # molded power inductor with raised dome
    make_dram_fbga,         # DDR5/DDR4 DRAM FBGA + recessed marking plate

    # Fixed-size registry for the GPU HyperCard procedural placer.
    # COMPONENTS["C0402"] / ["R0402"] / ["VQFN64"] / ... -> ComponentSpec
    # with a zero-arg factory, material hint, and bbox_xy cache.
    COMPONENTS, ComponentSpec,
    list_components,
    build_placed,           # registry-based: drop a named part at (x, y, z)
)
```

### When to use parametric factories vs the COMPONENTS registry

| Use case | API | Example |
|---|---|---|
| Builder has its own `Params` spreadsheet driving sizes (DDR5, future RAM modules) | parametric factory | `make_chip_resistor(L, W, H)` with `L = float(ss.get("res_0402_l"))` |
| Procedural board placer picks parts by EIA name (GPU HyperCard `_Placer`) | `COMPONENTS[name].factory()` via `build_placed("C0402", x=..., y=..., z_base=...)` | drops a per-instance shape into a `Part::Compound` (or, preferably, an `App::Link` array using the same factory once for the prototype) |

Both paths return the SAME geometry style. The split exists so the
parametric factories can be Params-driven for builders that want
GUI-editable sizes, while the registry gives the procedural placer
a stable name -> shape lookup with a cached bbox for overlap tests.

### Adding a new part to the library

1. Add a parametric `make_<thing>(L, W, H, ...)` function in
   `component_library/__init__.py` next to the existing `make_*`
   helpers. Follow the contract: centered on (X, Y), bottom at Z=0,
   long axis on +X.
2. If the part has standardised sizes (EIA, JEDEC, ...), register
   each variant in the `_register_extras(reg)` block at the bottom
   so it shows up in `COMPONENTS` with a stable name.
3. Add a `--filter` probe with `inspect_fcstd.py` to confirm the
   shape: `solids=N`, bbox matches the catalog dimensions, sits at
   `Z[0, H]`.
4. Update this section's API surface table if you added a new
   public helper.
5. If a builder used to inline that same shape, **delete the inline
   copy** and call the library factory instead. Do not leave both --
   that's how the DDR5/GPU HyperCard divergence happened.

### Backward compatibility -- `pcb_components.py`

The old `pcb_components.py` module is now a 3-line shim that
re-exports everything from `component_library`. Existing builders
that say `from pcb_components import COMPONENTS, build_placed`
keep working unchanged. New code should import directly from
`component_library` for clarity, but both names point at the same
module-level objects (`pcb_components.COMPONENTS is
component_library.COMPONENTS == True`).

### What lives in the library vs in a builder

| Belongs in `component_library/` | Belongs in `build_<thing>.py` |
|---|---|
| Reusable SMT part body shapes (MLCC, resistor, QFN, ...) | The whole-package geometry recipe (substrate + die + stiffener + balls) |
| EIA / JEDEC / industry-standard sizes | Application-specific dimensions from this board's `Params` |
| Anything that already exists in another builder or could plausibly be reused | One-off features unique to this product (logo cut, PCIe card-edge chamfer, mounting-hole layout) |

If a "one-off" feature later gets reused, **move it to the library
at that point** -- duplicating it is the bug.

---

## 17. Library-grade parts (THE UNIVERSAL STANDARD)

This section supersedes the older "parametric factory returns a baked
``Part.Compound``" pattern in section 16 wherever the two conflict.
Section 16 describes the *legacy* component library that still ships
in `component_library/__init__.py`; section 17 describes the
*standard going forward* and the migration path. **Every new
reusable part MUST be authored per section 17**; the old factories
remain only until the corresponding library-grade `.FCStd` exists.

### The one-line rule

Every reusable physical part lives on disk as a standalone
``library/parts/<NAME>.FCStd`` authored as proper
``PartDesign::Body`` features (Sketch -> Pad / Pocket / Chamfer /
Fillet) with a ``Params`` spreadsheet driving every dimension.
Assemblies mount instances of these parts via cross-document
``App::Link``. NEVER bake the same geometry into a builder-local
``Part.makeBox`` / ``Part.makeCompound``.

### Why this is the standard (the user's words)

A PCB capacitor is the same physical thing whether it sits on a
DDR5 RDIMM or on a GPU HyperCard. There MUST be **one** definition
of "C0402" in the project, defined the way a real mechanical engineer
would design it -- from a sketch -- and **every assembly that needs
a C0402 links to that one definition**. Three consequences this
gives the user:

1. **Edit-once propagation.** Open ``library/parts/C0402.FCStd`` in
   the GUI, change ``Params.cap_h`` from 0.50 to 0.55 mm,
   ``Ctrl+Shift+R``, save. Every board that links it (DDR5 RDIMM,
   GPU HyperCard, future modules) gets the taller cap the next
   time it's opened. No code change, no rebuild.
2. **Variant by SaveAs.** Need an XL-end-cap variant for a wider-
   termination cap family? File -> SaveAs ``C0402_XL.FCStd``,
   edit Params, done. The new part is automatically discoverable
   by ``library.loader.list_parts()`` and instantly usable in any
   assembly.
3. **One BRep on disk.** On the test assembly above, 5 cap
   instances + a 43 KB source produced a **6.7 KB** assembly file.
   The same five caps baked into ``Part::Compound``s would have
   produced a ~210 KB file with 5 independent BReps. Multiply by
   the 1500+ components on the GPU HyperCard and you see why
   section 2.5 measured the 96x .FCStd shrink.

### The canonical recipe (Sketch -> Pad -> Chamfer -> Save -> Link)

A library part is built by **exactly the same four-step recipe** in
section 2.5:

1. **Spreadsheet.** Add a ``Spreadsheet::Sheet`` named ``Params``
   with one aliased row per dimension (length, width, height,
   chamfer size, derived offsets via ``=expr``). EVERY numeric
   constant in the part lives here.
2. **Body per sub-solid.** Create one ``PartDesign::Body`` per
   physically distinct piece (an MLCC has 3: ceramic body + 2 end
   caps). Each body's ``Placement.Base`` is expression-bound to a
   ``Params`` alias so the pieces stay laid out correctly when
   dimensions change.
3. **Sketch -> Pad -> Dressup, per body.** Each body uses
   ``add_rect_centered_sketch`` (or ``add_circle_with_expr``) from
   ``freecad_sketch_helpers.py`` on the body's XY datum, padded
   with ``Length`` bound to a ``Params`` alias, then chamfered or
   filleted with ``Size`` / ``Radius`` bound to a ``Params``
   alias. The Tip auto-promotes to the last dressup feature.
4. **Save + apply visibility/materials.** ``doc.saveAs(out_path)``
   then ``apply_default_visibility(doc, out_path, materials={...})``
   so the library file opens in the GUI with the right colors and
   the right things visible.

The reference implementation is ``library/build_c0402.py``. Copy
it, change the ``PART_NAME`` + ``PARAMS`` table + the body
definitions, and you have a new library part. Verified output for
``C0402.FCStd``::

    Ceramic_Body                   PartDesign::Body  solids=1 faces=26
              Sk_Body                Sketcher::SketchObject
              Pad_Body               PartDesign::Pad         [hidden]
        <TIP> Cham_Body              PartDesign::Chamfer
    EndCap_Left                    PartDesign::Body  solids=1 faces=26  @(-0.39,0,0)
              Sk_LeftCap             Sketcher::SketchObject
              Pad_LeftCap            PartDesign::Pad         [hidden]
        <TIP> Cham_LeftCap           PartDesign::Chamfer
    EndCap_Right                   PartDesign::Body  solids=1 faces=26  @(+0.39,0,0)
              ...

Three bodies, one sketch + pad + chamfer each, body placement
expression-bound, total file 43 KB.

### Mounting a library part into an assembly (``library.loader``)

Builders import from ``library.loader``:

```python
from library.loader import (
    link_part_into,         # 1 instance  -> one App::LinkGroup
    link_part_array,        # N instances -> N App::LinkGroups in a group
    open_library_part,      # advanced; usually not needed directly
    close_all_library_docs, # call at end of build()
    has_part, list_parts,
)
```

The two key calls:

```python
# Single instance at a known placement
plc = FreeCAD.Placement(FreeCAD.Vector(x, y, board_top_z),
                        FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), rot_deg))
cap = link_part_into(asm_doc, "C0402",
                     instance_name="C_R0123", placement=plc)
# `cap` is an App::LinkGroup wrapping one App::Link per body in the
# library part. Nest it under your hierarchy:
smt_top.addObject(cap)

# N copies of the same part (a cap row, a DRAM bank, ...)
parent, instances = link_part_array(
    asm_doc, "C0402",
    instance_name="C0402_top_row",
    placements=[plc_0, plc_1, plc_2, ...],
)
smt_top.addObject(parent)
```

**Critical caveats** (each one was a real bug we hit):

* **Save the assembly document BEFORE adding any cross-doc Link.**
  Otherwise FreeCAD raises ``RuntimeError: Owner document not saved``
  on the first ``link.LinkedObject = ...``. The build order is:
  (a) ``asm_doc = FreeCAD.newDocument(...)`` ->
  (b) ``asm_doc.saveAs(out_path)`` ->
  (c) THEN call ``link_part_into`` / ``link_part_array``.
  This is the same constraint as section 8.11.
* **Library docs must stay OPEN for the lifetime of the build.** A
  cross-doc Link resolves by document NAME, not file path. The
  loader caches the opened library docs in
  ``_OPEN_LIBRARY_DOCS``; call ``close_all_library_docs()`` only
  at the very end, after the assembly's final ``save()``.
* **App::Link does NOT inherit the source body's Placement.** A
  multi-body part (MLCC = 3 bodies with the end caps offset by
  +/- ``Params.term_off``) needs the loader to copy each body's
  Placement onto its Link. The shipped ``link_part_into`` already
  does this; if you ever roll a manual Link, remember to write
  ``link.Placement = FreeCAD.Placement(source.Placement)``
  yourself or the part collapses to origin.
* **The library file MUST exist** (``has_part(name)`` returns
  True) before the assembly references it. Builders should fail
  fast with a clear "build library/build_<name>.py first" message
  rather than silently fall back to a baked primitive.

### Hierarchy in the assembly (same rules as section 2.5 Rule 2)

Library-mounted parts are App::LinkGroups; nest them under
``App::Part`` containers grouped by sub-assembly, with
``Assembly::AssemblyObject`` as the root. The hierarchy for a board
assembly looks identical to the GPU HyperCard tree in section 2.5;
the only difference is that what used to be
``App::Link  EC=318 -> Proto_C0402`` becomes a group of 318
``App::LinkGroup`` instances each linking to the library
``C0402.FCStd``::

    Board_Assembly  (Assembly::AssemblyObject)
    +-- Bare_PCB
    |   +-- PCB                (App::LinkGroup -> library/parts/PCB_<sku>.FCStd)
    +-- Big_Chips
    |   +-- MI350_pkg          (App::LinkGroup -> library/parts/MI350.FCStd)
    +-- SMT_Top
    |   +-- C0402_top_row_001  (App::LinkGroup -> library/parts/C0402.FCStd)
    |   +-- C0402_top_row_002  (App::LinkGroup -> library/parts/C0402.FCStd)
    |   +-- ...
    +-- SMT_Bottom
        +-- ...

The PCB itself is a library part too (sketch of the outline ->
Pad to the right thickness, with pockets for notches / key slot /
mounting holes). DDR5 PCB, GPU HyperCard PCB, future boards each
get their own ``library/parts/<SKU>_PCB.FCStd``; the assembly
links it the same way it links a cap. **No PCB-shape regeneration
inside the assembly builder.**

### File layout under ``library/``

```
library/
+-- __init__.py
+-- loader.py                <- App::Link mounting helpers
+-- build_c0402.py           <- canonical reference part builder
+-- build_<other>.py         <- one builder per library part
+-- parts/                   <- generated .FCStd files (checked in)
    +-- C0402.FCStd
    +-- C0603.FCStd
    +-- VQFN64.FCStd
    +-- DRAM_DDR5_FBGA.FCStd
    +-- DDR5_RDIMM_PCB.FCStd
    +-- GPU_HyperCard_PCB.FCStd
    +-- MI350.FCStd
    +-- VSVJ1760.FCStd
    +-- ...
```

The ``parts/`` directory is the source of truth -- check the
``.FCStd`` files into git so collaborators don't each need to
re-run every part builder. (They're parametric files; diffs on the
``Params`` spreadsheet are reviewable.)

### Adding a new library part (5-step recipe)

1. Decide a name (e.g. ``"C0603"``).
2. Copy ``library/build_c0402.py`` to ``library/build_c0603.py``.
3. Edit ``PART_NAME``, the ``PARAMS`` table (industry-standard
   dimensions), and the body definitions if the topology differs
   from an MLCC (e.g. a chip resistor has dark body + light end
   caps; a QFN has body + leads + heatsink pad + pin-1 dot;
   each is a separate body driven by its own sketch).
4. Run ``~/.venvs/freecad-parametric-3.11/bin/python library/build_c0603.py``.
5. Verify with::

       python inspect_fcstd.py library/parts/C0603.FCStd \
           --no-zip --no-gui --no-expr --bbox

   Confirm: one PartDesign::Body per sub-solid; each body shows
   ``<TIP>`` on the LAST feature (chamfer/fillet/pad); world bbox
   matches the EIA spec; ``solids=1`` per body.

Then in a builder that wants to use it::

    from library.loader import link_part_into
    cap = link_part_into(asm_doc, "C0603", instance_name="C42",
                         placement=plc)

### Migration plan for existing component library

The legacy ``component_library/__init__.py`` (section 16) still
exports ``make_mlcc / make_chip_resistor / make_qfn / ...``
returning baked ``Part.Shape`` compounds. It remains in use by:

* ``build_ddr5_rdimm.py`` (caps, resistors, polymer bulks,
  inductors, DRAM, ICs)
* ``build_gpu_hypercard.py`` (the full COMPONENTS registry)

These need to be migrated one part-class at a time. The migration
order is dictated by frequency of use:

| Priority | Part class | Library file(s) to author |
|---|---|---|
| 1 | MLCC capacitors | ``C01005`` ``C0201`` ``C0402`` ``C0603`` ``C0805`` ``C1206`` ``C1210`` ``C1812`` |
| 2 | Chip resistors | ``R0201`` ``R0402`` ``R0603`` ``R0805`` ``R1206`` |
| 3 | Polymer / tantalum bulks | ``TANT_B`` ``TANT_C`` ``TANT_D`` ``BULK_POLY_3216`` ``BULK_POLY_6032`` |
| 4 | DRAM FBGA | ``DRAM_DDR5_FBGA`` |
| 5 | Power inductors | ``IND_4040`` .. ``IND_1212`` |
| 6 | QFN / QFP / SOIC | ``VQFN20`` .. ``VQFN64``, ``LQFP32`` .. ``LQFP100``, ``SOIC8`` .. ``TSSOP28`` |
| 7 | Power MOSFET / DPAK | ``LFPAK33`` ``DPAK`` ``D2PAK`` ``SOT223`` |
| 8 | Crystals / oscillators | ``XTAL_5032`` ``OSC_7050`` |
| 9 | Boards as library parts | ``DDR5_RDIMM_PCB`` ``GPU_HyperCard_PCB`` |
| 10 | Existing IC packages | wrap ``output/VSVJ1760.FCStd`` / ``output/MI350.FCStd`` as ``library/parts/VSVJ1760.FCStd`` / ``library/parts/MI350.FCStd`` so assemblies link by the same mechanism as a cap |

For each migrated part class, also flip the corresponding
``component_library.make_*`` factory to prefer the library version
(``library.loader.has_part(name)`` then ``link_part_into`` if a
``doc`` context is available; otherwise it remains the baked
fallback for non-Document callers like unit tests). The factories
themselves stay as thin shims until every assembly builder has
been migrated to call ``link_part_into`` directly.

### Forbidden patterns (section-17-specific)

In addition to every forbidden pattern in sections 2.5 + 16:

* **No ``Part.makeBox / Sphere / Cylinder`` inside a library part
  builder.** Every solid comes from a Sketch + Pad/Pocket. The
  whole point is editable history; ``makeBox`` has none.
* **No multi-part library files.** Each ``.FCStd`` under
  ``library/parts/`` defines ONE part (which may have multiple
  PartDesign::Body sub-solids, e.g. an MLCC). Do not combine "all
  the EIA caps" into one file; each part needs its own SaveAs-able
  unit.
* **No hard-coded numbers in the library part builder either.**
  Same Params rule as everywhere else -- even the chamfer bevel.
  Run ``inspect_fcstd.py library/parts/<NAME>.FCStd`` (without
  ``--no-expr``) and confirm every Pad.Length, Chamfer.Size, and
  Body.Placement.Base.* shows up in the ExpressionEngine listing.
* **No baking the library shape into the assembly.** If an
  assembly builder calls ``COMPONENTS[name].factory()`` to get a
  ``Part.Shape`` and then drops it into a ``Part::Compound``,
  that's the section-16-legacy path. The section-17 path is
  ``link_part_into(asm_doc, name, instance_name=..., placement=...)``
  -- always.

### Verification checklist (every library part, every commit)

After ``build_<name>.py``::

    python inspect_fcstd.py library/parts/<NAME>.FCStd \
        --no-zip --no-gui --bbox

Pass criteria:

* One ``PartDesign::Body`` per sub-solid, each with at least
  Sketch + Pad + (Chamfer or Fillet) inside.
* Tip marker ``<TIP>`` on the LAST feature of each body (not on
  the Pad).
* Body Placement that is non-zero is **expression-bound** (shows
  up in the ExpressionEngine listing, not in the ``--no-expr``
  output).
* World bbox of the whole document matches the catalog
  (L x W x H) dimensions within Sketcher solver precision
  (typically <0.005 mm).
* ``GuiDocument.xml`` summary shows ``material`` flag on every
  body whose ShapeMaterial was set in ``apply_default_visibility``.

For the assembly that mounts it::

    python inspect_fcstd.py output/<assembly>.FCStd --filter <PartName>

Pass criteria:

* Each instance is an ``App::LinkGroup`` with one ``App::Link``
  child per source body.
* ``link.LinkedObject`` shows ``X-DOC`` (cross-doc reference) in
  the ExpressionEngine listing.
* Per-instance bbox matches the source bbox translated by
  ``LinkGroup.Placement.Base`` (= placement check, section 11.5).
* No baked ``Part::Compound`` exists at document root for that
  part class.

---

## 18. AGENTS.md vs CLAUDE.md vs Copilot instructions

This project keeps **one** instructions file: ``AGENTS.md`` at the
project root. Every other agent-instruction file is a symlink to
it, so an edit in one place propagates everywhere:

    AGENTS.md       (real file, source of truth)
    CLAUDE.md  -> AGENTS.md   (Anthropic Claude Code reads this)
    .github/copilot-instructions.md  -> ../AGENTS.md  (if/when added)

The convention adopted by different tools:

| Tool | Conventional filename | Behavior in this repo |
|---|---|---|
| OpenAI Codex / Codex CLI | ``AGENTS.md`` | reads directly |
| GitHub Copilot (JetBrains) | none required | the IDE plugin attaches ``AGENTS.md`` when it's at the project root |
| GitHub Copilot (VS Code) | ``.github/copilot-instructions.md`` | symlink it to ``../AGENTS.md`` when you start using VS Code |
| Anthropic Claude Code | ``CLAUDE.md`` | symlinked here so Claude reads the same rules |
| Cursor | ``.cursor/rules/*.md`` or ``.cursorrules`` | not present; add a symlink if/when adopted |
| Aider | ``CONVENTIONS.md`` | not present; add a symlink if/when adopted |

**Rule:** when adding a new tool, NEVER duplicate the contents of
``AGENTS.md`` into the tool's preferred file. Always symlink. The
file is 2300+ lines; the duplication tax (drift between copies) is
the single biggest source of "the agent ignored rule X" complaints.

Verification::

    ls -l AGENTS.md CLAUDE.md
    # AGENTS.md  -rw-r--r--   (real file)
    # CLAUDE.md  lrwxr-xr-x -> AGENTS.md

---

## 19. Project & asset organization (per-part folders) -- GO-FORWARD STANDARD

### The problem this solves

Historically every part dumped its **inputs** into a shared ``docs/``
folder and its **outputs** into a shared ``output/`` folder. With ~10
parts (VSVJ1760, MI350, MMC adapters, DDR5 RDIMM, GPU HyperCard, OSFP
cage/connector/transceiver, capacitor library, ...) those two folders
became an undifferentiated pile: a user can no longer tell which DXF
feeds which builder, or which ``.step`` / ``.png`` came out of which
model. Inputs and their outputs are nowhere near each other.

### The target layout: one folder per part/assembly

Each part or assembly gets a self-contained directory under
``projects/`` where **inputs, build script reference, outputs, and
renders live together**:

```
projects/
+-- _TEMPLATE/                <- copy this to start a new part
|   +-- README.md                 <- what this part is, status, how to build
|   +-- RENDER_BRIEF.md            <- the section-8.9b render Q&A, filled in
|   +-- inputs/                    <- user-supplied source material
|   |   +-- (datasheets, reference photos, DXF logos, STEP/FCStd refs)
|   +-- output/                    <- generated .FCStd / .step / preview .png
|   +-- renders/                   <- photoreal Blender PNGs
+-- mi350/
|   +-- README.md
|   +-- RENDER_BRIEF.md
|   +-- inputs/   (AMDInstinct.dxf, reference photos, ...)
|   +-- output/   (MI350.FCStd, MI350.png, MI350.step, MI350_drawing.svg)
|   +-- renders/  (MI350_hero.png, MI350_top.png)
+-- ddr5_rdimm/
|   +-- ...
+-- gpu_hypercard/
    +-- ...
```

Rules:

* **Inputs go in ``projects/<part>/inputs/``** -- the DXF outline, the
  reference photo the user wants matched, the source STEP/.FCStd a
  builder imports/extends, the datasheet. Anything the agent was
  *given* to build the part.
* **Outputs go in ``projects/<part>/output/``** -- the ``.FCStd``, the
  STEP export, the freecadcmd preview PNG, the TechDraw ``.svg``.
* **Photoreal renders go in ``projects/<part>/renders/``** -- the
  Blender hero/iso/etc. PNGs (section 8.9b).
* **``README.md``** captures: what the part is, its real-world
  reference, current status, the exact build command, and any
  gotchas. **``RENDER_BRIEF.md``** captures the answers to the
  section-8.9b render questions so a render is reproducible.
* The build script itself (``build_<part>.py`` / ``run_<part>.py``)
  stays at the **repo root** for now (see migration note) -- only the
  *assets* move into the per-part folder.

### Starting a new part

```bash
cp -R projects/_TEMPLATE projects/<new_part>
# drop the user's reference material into projects/<new_part>/inputs/
# fill in projects/<new_part>/README.md and RENDER_BRIEF.md
```

Then author ``build_<new_part>.py`` per section 2.5, and resolve every
asset through ``project_paths`` (next) instead of hard-coding
``docs/``/``output/`` strings.

### ``project_paths.py`` -- the path backbone (USE IT for all assets)

Builders MUST address assets by *part name + filename*, not by
hard-coded ``docs/<x>`` / ``output/<x>`` strings. ``project_paths``
resolves them and **falls back to the legacy shared folders** so the
repo is never half-broken while parts migrate:

```python
import project_paths
dxf  = project_paths.input_path("mi350", "AMDInstinct.dxf")   # projects/mi350/inputs -> docs fallback
out  = project_paths.output_path("mi350", "MI350.FCStd")      # projects/mi350/output (auto-mkdir)
png  = project_paths.render_path("mi350", "MI350_hero.png")   # projects/mi350/renders (auto-mkdir)
dep  = project_paths.find_existing("MI350.FCStd", ("mi350",)) # locate a built artifact (per-part -> legacy)
cap  = project_paths.shared_path("capacitors_parts")          # projects/_shared -> docs fallback
```

* ``input_path(part, name)`` -> ``projects/<part>/inputs/<name>`` if it
  exists, else ``docs/<name>``, else ``projects/_shared/<name>``. This
  fallback is why a builder can be rewired to ``project_paths``
  **before** its assets are physically moved -- nothing breaks at any
  intermediate step.
* ``output_path`` / ``render_path`` always return the canonical
  per-part location and create the directory.
* ``find_existing(name, parts)`` is for assembly dependency lookups
  (search each candidate part's ``output/`` then legacy ``output/``).

### ``--render`` is wired into every ``run_*.py`` (section 8.9b)

``render_cli.add_render_args(parser)`` + ``render_cli.run_render(args,
fcstd_path, part="...")`` give every wrapper an optional, best-effort
photoreal render after the build:

```bash
~/.venvs/freecad-parametric-3.11/bin/python run_mi350.py --render hero --render-samples 256
# -> builds projects/mi350/output/MI350.FCStd, then renders
#    projects/mi350/renders/MI350_hero.png
```

``--render`` takes an optional VIEW (default ``hero``). The PNG lands
in the part's ``renders/`` folder. Other flags: ``--render-samples``,
``--render-width/height``, ``--render-transparent``, ``--render-output``.

### Migration status (June 2026)

The path backbone + ``--render`` are implemented, and the independent /
fast-building parts have been MIGRATED and re-verified
(``inspect_fcstd.py`` bbox + logo/solid checks match pre-migration):

| Part | Project folder | Assets moved | Verified |
|---|---|---|---|
| VSVJ1760 | ``projects/vsvj1760/`` | Versal.dxf, amd-header-logo.dxf, Versal.eps, VP.png | yes (logo cut + 1760 balls) |
| MI350 | ``projects/mi350/`` | AMDInstinct.dxf | yes (IOD_Logo cut) |
| MMC Sr/Jr (4+6 port) | ``projects/mmc_sr_jr/`` | 2-port MMC Sr-Jr.FCStd | yes (1 fused solid each) |
| DDR5 RDIMM | ``projects/ddr5_rdimm/`` | DXF outline + DDR5_SOCKET + test board + assembly STEP | yes (audit clean, 20 DRAM) |
| GPU HyperCard | ``projects/gpu_hypercard/`` | GPU HyperCard PCB.FCStd | PCB library part verified |
| Shared caps | ``projects/_shared/capacitors_parts/`` | 16 EIA cap .fcstd | yes (component_library resolves) |
| OSFP | ``projects/osfp/`` | **rewired only** -- assets still in ``docs/`` | resolves via docs fallback |

**OSFP assets were intentionally NOT moved** yet: ``OSFP_TRANSCEIVER.FCStd``
references external part files in ``docs/OSFP_TRANSCEIVER_parts/`` and
moving an assembly with external links risks breaking link resolution.
``osfp_assembly`` is already rewired to ``project_paths.input_path("osfp",
...)``, so it keeps working via the ``docs/`` fallback. To finish: move
``OSFP_*.FCStd`` **and** ``OSFP_TRANSCEIVER_parts/`` together into
``projects/osfp/inputs/``, then run the full ``run_gpu_hypercard.py`` and
confirm the OSFP lanes still resolve (section 8.14b verification recipe).

### Migrating a not-yet-moved part (the safe recipe)

Because ``project_paths.input_path`` falls back to ``docs/``, migration is
a two-step that is safe in any order:

1. **Rewire** the builder's input/output references to
   ``project_paths.input_path(part, name)`` /
   ``project_paths.output_path(part, name)`` (and the ``run_*.py``
   ``--output`` default). Build still works -- assets resolve via the
   legacy fallback.
2. **Move** the assets from ``docs/`` into ``projects/<part>/inputs/``.
   ``input_path`` now finds them in the new location.
3. **Re-verify** with ``inspect_fcstd.py --bbox`` (bbox + solids must
   match the pre-migration build) and the section-11.6 audit for boards.

Never delete a ``docs/`` asset until every code reference to it has been
rewired to ``project_paths`` (grep for the filename first).

### Shared assets that are NOT part-specific

Genuinely cross-part assets live under ``projects/_shared/``:

* ``projects/_shared/capacitors_parts/`` -- the detailed MLCC BReps
  loaded by ``component_library`` (``_resolve_cap_lib_dir`` prefers this
  path, falling back to the legacy ``docs/capacitors_parts``).
* ``output/IC_Common.FCStd`` -- the cross-document globals doc stays in
  ``output/`` (it is code-owned shared infrastructure, not a part).

Assorted reference / scratch ``.FCStd`` files (``capacitors.FCStd``,
``lfpak33.FCStd``, ``lqfp32.FCStd``, ``vqfn64.FCStd``, ``rack.FCStd``,
...) remain in ``docs/`` -- they are not referenced by code. Move them to
``projects/_shared/reference/`` when convenient to finish decluttering.



