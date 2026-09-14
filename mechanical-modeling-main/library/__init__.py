"""Library-grade parametric parts (AGENTS.md section 17).

Every reusable physical part lives here as a standalone ``.FCStd``
file under ``library/parts/<NAME>.FCStd``, authored as proper
``PartDesign::Body`` features (Sketch -> Pad/Pocket -> Chamfer/Fillet)
with a ``Params`` spreadsheet driving every dimension. Assemblies
reference these parts via cross-document ``App::Link`` so:

  * the source sketches stay editable in the GUI,
  * the BRep is stored once on disk and instanced N times in the
    assembly (one Link per occurrence, or one Link with
    ``ElementCount=N`` for big arrays),
  * a user can fork a library part by File -> SaveAs and editing
    its ``Params`` spreadsheet.

Builders under ``build_*.py`` MUST use ``loader.load_part(...)`` to
instance these parts -- they MUST NOT bake the same geometry into a
local ``Part.makeBox`` compound (AGENTS.md sections 2.5 + 16 + 17).
"""

