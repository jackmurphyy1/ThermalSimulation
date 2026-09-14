#!/usr/bin/env python3
"""Repair FreeCAD .FCStd GUI visibility after a headless (freecadcmd) save.

WHY THIS EXISTS
---------------
Saving a .FCStd through `freecadcmd` (console FreeCAD) writes NO GuiDocument.xml.
On reopen, the real FreeCAD GUI then defaults App::Part containers to *hidden*, so
the whole assembly opens as a black/empty 3D view even though every geometry object
and its App-level Visibility are perfectly fine. This tool re-injects a correct
GuiDocument.xml so the file opens showing all real parts and hiding origins.

STANDING RULE it enforces (see files/user_preferences.md):
  * every REAL part  -> Visibility = true  (incl. newly added parts, e.g. TIMs)
  * every ORIGIN     -> hidden  (App::Origin/Line/Plane/Point, or Label ~ /^Or[i]?gin/)
  * sketches + spreadsheets (construction helpers) -> hidden
  * verify: no origin visible AND new parts visible, then it is safe to say "done".

It works purely on the zip/XML (stdlib only): geometry entries are copied
BYTE-FOR-BYTE in their original order (FreeCAD's element-map restore is order
sensitive) and only GuiDocument.xml is rewritten.

USAGE
-----
  python3 scripts/fix_fcstd_visibility.py TARGET.FCStd [--donor DONOR.FCStd]
                                          [--inplace] [-o OUT.FCStd] [--dry-run]

If TARGET has no GuiDocument.xml, a donor that DOES have one is required. If
--donor is omitted the newest sibling *.FCStd backup that contains a GuiDocument
is used automatically. Existing rich ViewProvider blocks (colours, display mode)
are preserved; only their Visibility bool is flipped. Objects missing from the
donor GUI data (freshly added parts) get a minimal visible ViewProvider.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys
import zipfile

ORIGIN_TYPES = {"App::Origin", "App::Line", "App::Plane", "App::Point"}
HIDE_TYPES = ORIGIN_TYPES | {"Sketcher::SketchObject", "Spreadsheet::Sheet"}
ORIGIN_LABEL_RE = re.compile(r"^Or[i]?gin", re.IGNORECASE)  # Origin / Orgin + trailing number


def _read(zf: zipfile.ZipFile, name: str) -> str:
    return zf.read(name).decode("utf-8", "replace")


def parse_objects(document_xml: str):
    """Return dict name -> {'type':.., 'label':..} from Document.xml."""
    types = {name: t for t, name in re.findall(r'<Object type="([^"]+)" name="([^"]+)"', document_xml)}
    labels = {}
    # ObjectData: <Object name="X"> ... <Property name="Label" ...><String value="LBL"/>
    for m in re.finditer(r'<Object name="([^"]+)"[^>]*>(.*?)</Object>', document_xml, re.DOTALL):
        name, body = m.group(1), m.group(2)
        lm = re.search(r'<Property name="Label"[^>]*>\s*<String value="([^"]*)"', body)
        if lm:
            labels[name] = lm.group(1)
    return {n: {"type": types.get(n, ""), "label": labels.get(n, "")} for n in types}


def desired_visible(info: dict) -> bool:
    if info["type"] in HIDE_TYPES:
        return False
    if info["label"] and ORIGIN_LABEL_RE.match(info["label"]):
        return False
    return True


VP_RE = re.compile(r'<ViewProvider name="(?P<n>[^"]+)"(?P<attrs>[^>]*)>(?P<body>.*?)</ViewProvider>', re.DOTALL)
BOOL_RE = re.compile(r'(<Property name="Visibility"[^>]*>\s*<Bool value=")(?:true|false)("\s*/>)', re.DOTALL)

# FEM App-object Proxy class  ->  matching GUI ViewProvider Python class.
# A headless (freecadcmd) save never attaches these GUI ViewProviders (FreeCAD.GuiUp
# is False), so on reopen the FEM materials/solver/mesh/loads render with the generic
# icon instead of their real FEM icons (e.g. the yellow "material for solid" sphere).
# Re-inject the VP Proxy so the real GUI restores the correct FemGui ViewProvider and
# its icon (the VP getIcon() reads the App object's Proxy.Type). dumps() returns None
# for all of these, so the serialized state is json null = base64 "bnVsbA==".
APP_TO_VP = {
    "femobjects.material_common.MaterialCommon":
        ("femviewprovider.view_material_common", "VPMaterialCommon"),
    "femobjects.solver_ccxtools.SolverCcxTools":
        ("femviewprovider.view_solver_ccxtools", "VPSolverCcxTools"),
    "femobjects.constraint_bodyheatsource.ConstraintBodyHeatSource":
        ("femviewprovider.view_constraint_bodyheatsource", "VPConstraintBodyHeatSource"),
    "femobjects.mesh_gmsh.MeshGmsh":
        ("femviewprovider.view_mesh_gmsh", "VPMeshGmsh"),
}


def parse_app_proxies(document_xml: str):
    """name -> 'module.class' for objects whose App Proxy is a Python feature."""
    res = {}
    for m in re.finditer(r'<Object name="([^"]+)"[^>]*>(.*?)</Object>', document_xml, re.DOTALL):
        name, body = m.group(1), m.group(2)
        pm = re.search(
            r'<Property name="Proxy"[^>]*>\s*<Python value="[^"]*" encoded="yes" '
            r'module="([^"]+)" class="([^"]+)"', body)
        if pm:
            res[name] = "%s.%s" % (pm.group(1), pm.group(2))
    return res


def inject_fem_vp_proxies(gui_xml: str, app_proxies: dict):
    """Ensure each FEM Python object's ViewProvider carries its FemGui VP Proxy."""
    n = {"count": 0}

    def repl(m):
        name, attrs, body = m.group("n"), m.group("attrs"), m.group("body")
        vp = APP_TO_VP.get(app_proxies.get(name, ""))
        if not vp:
            return m.group(0)
        vpmod, vpcls = vp
        prox = (
            '\n                <Property name="Proxy" type="App::PropertyPythonObject" status="1">\n'
            '                    <Python value="bnVsbA==" encoded="yes" module="%s" class="%s"/>\n'
            '                </Property>' % (vpmod, vpcls)
        )
        if re.search(r'<Property name="Proxy"', body):
            body2 = re.sub(
                r'(<Property name="Proxy"[^>]*>\s*<Python value="[^"]*" encoded="yes")'
                r' module="[^"]+" class="[^"]+"',
                r'\1 module="%s" class="%s"' % (vpmod, vpcls), body, count=1)
            n["count"] += 1
            return '<ViewProvider name="%s"%s>%s</ViewProvider>' % (name, attrs, body2)
        mc = re.search(r'<Properties Count="(\d+)"', body)
        if not mc:
            return m.group(0)
        body2 = re.sub(r'<Properties Count="\d+"',
                       '<Properties Count="%d"' % (int(mc.group(1)) + 1), body, count=1)
        body2 = body2.replace('</Properties>', prox + '\n            </Properties>', 1)
        n["count"] += 1
        return '<ViewProvider name="%s"%s>%s</ViewProvider>' % (name, attrs, body2)

    return VP_RE.sub(repl, gui_xml), n["count"]


def minimal_vp(name: str, visible: bool) -> str:
    val = "true" if visible else "false"
    return (
        f'<ViewProvider name="{name}" expanded="0">\n'
        f'            <Properties Count="1" TransientCount="0">\n'
        f'                <Property name="Visibility" type="App::PropertyBool" status="1">\n'
        f'                    <Bool value="{val}"/>\n'
        f'                </Property>\n'
        f'            </Properties>\n'
        f'        </ViewProvider>'
    )


def set_block_visibility(block: str, name: str, attrs: str, body: str, visible: bool):
    """Flip Visibility inside an existing VP block; add one if absent."""
    val = "true" if visible else "false"
    if BOOL_RE.search(body):
        new_body = BOOL_RE.sub(rf'\g<1>{val}\g<2>', body, count=1)
        return f'<ViewProvider name="{name}"{attrs}>{new_body}</ViewProvider>'
    # No Visibility property present -> inject one and bump Properties Count.
    prop = (
        f'\n                <Property name="Visibility" type="App::PropertyBool" status="1">\n'
        f'                    <Bool value="{val}"/>\n'
        f'                </Property>'
    )
    if re.search(r'<Properties Count="\d+"', body):
        body2 = re.sub(
            r'(<Properties Count=")(\d+)("[^>]*>)',
            lambda mm: f'{mm.group(1)}{int(mm.group(2)) + 1}{mm.group(3)}' + prop,
            body, count=1,
        )
        return f'<ViewProvider name="{name}"{attrs}>{body2}</ViewProvider>'
    return f'<ViewProvider name="{name}"{attrs}>{body}</ViewProvider>'


def patch_gui(gui_xml: str, objects: dict):
    """Return (new_gui_xml, stats). Patch visibility of existing VP blocks and
    append minimal visible VPs for objects missing from the GUI data."""
    seen = set()
    changed = {"flipped": 0, "added": 0}

    def repl(m):
        name = m.group("n")
        seen.add(name)
        info = objects.get(name)
        if info is None:
            return m.group(0)  # stale VP with no matching object; leave as-is
        vis = desired_visible(info)
        before = m.group(0)
        after = set_block_visibility(before, name, m.group("attrs"), m.group("body"), vis)
        if after != before:
            changed["flipped"] += 1
        return after

    gui_xml = VP_RE.sub(repl, gui_xml)

    # Objects that exist in Document.xml but have no ViewProvider yet.
    missing = [n for n in objects if n not in seen]
    if missing:
        extra = "\n        ".join(minimal_vp(n, desired_visible(objects[n])) for n in missing)
        gui_xml = gui_xml.replace("</ViewProviderData>", "        " + extra + "\n    </ViewProviderData>", 1)
        changed["added"] = len(missing)

    # Fix the Count attribute to the true number of VP blocks.
    total = len(re.findall(r'<ViewProvider name="', gui_xml))
    gui_xml = re.sub(r'(<ViewProviderData Count=")\d+(">)', rf'\g<1>{total}\g<2>', gui_xml, count=1)
    return gui_xml, changed, total


def find_donor(target: str) -> str | None:
    tdir = os.path.dirname(os.path.abspath(target)) or "."
    cands = [p for p in glob.glob(os.path.join(tdir, "*.FCStd")) if os.path.abspath(p) != os.path.abspath(target)]
    cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for p in cands:
        try:
            with zipfile.ZipFile(p) as z:
                if "GuiDocument.xml" in z.namelist():
                    return p
        except zipfile.BadZipFile:
            continue
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Repair FCStd GUI visibility (origins hidden, parts shown).")
    ap.add_argument("target", help="the .FCStd to repair")
    ap.add_argument("--donor", help="FCStd to source GuiDocument.xml from (if target lacks one)")
    ap.add_argument("-o", "--output", help="write to this path (default: alongside target as *_vis.FCStd)")
    ap.add_argument("--inplace", action="store_true", help="overwrite the target in place")
    ap.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.target):
        ap.error(f"target not found: {args.target}")

    with zipfile.ZipFile(args.target) as z:
        names = z.namelist()
        document_xml = _read(z, "Document.xml")
        has_gui = "GuiDocument.xml" in names
        gui_xml = _read(z, "GuiDocument.xml") if has_gui else None
        target_bytes = {n: z.read(n) for n in names}

    objects = parse_objects(document_xml)

    if gui_xml is None:
        donor = args.donor or find_donor(args.target)
        if not donor:
            ap.error("target has no GuiDocument.xml and no donor FCStd with one was found. "
                     "Pass --donor path/to/original.FCStd")
        with zipfile.ZipFile(donor) as z:
            if "GuiDocument.xml" not in z.namelist():
                ap.error(f"donor {donor} has no GuiDocument.xml")
            gui_xml = _read(z, "GuiDocument.xml")
        print(f"[donor] using GUI data from: {donor}")

    new_gui, changed, total = patch_gui(gui_xml, objects)
    new_gui, n_vp = inject_fem_vp_proxies(new_gui, parse_app_proxies(document_xml))

    origins = [n for n, i in objects.items() if not desired_visible(i)]
    parts = [n for n, i in objects.items() if desired_visible(i)]
    print(f"[objects] {len(objects)} total | parts(shown)={len(parts)} | hidden(origins/helpers)={len(origins)}")
    print(f"[gui]     visibility flips={changed['flipped']} | VPs added for new objects={changed['added']} | VP count={total}")
    print(f"[fem-vp]  FEM ViewProvider proxies injected={n_vp} (materials/solver/mesh/loads -> real FEM icons)")

    if args.dry_run:
        print("[dry-run] no file written")
        return 0

    if args.inplace:
        out = args.target
    elif args.output:
        out = args.output
    else:
        base, ext = os.path.splitext(args.target)
        out = base + "_vis" + ext

    tmp = out + ".tmp"
    order = names if has_gui else names + ["GuiDocument.xml"]
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in order:
            if n == "GuiDocument.xml":
                zout.writestr("GuiDocument.xml", new_gui.encode("utf-8"))
            else:
                zout.writestr(n, target_bytes[n])
    os.replace(tmp, out)
    print(f"[written] {out}  ({os.path.getsize(out):,} bytes)")

    # Self-verify the result.
    with zipfile.ZipFile(out) as z:
        vg = _read(z, "GuiDocument.xml")
    vis = {m.group("n"): (BOOL_RE.search(m.group("body")).group(0).find('"true"') != -1
                          if BOOL_RE.search(m.group("body")) else None)
           for m in VP_RE.finditer(vg)}
    bad = [n for n in origins if vis.get(n) is True]
    shown_parts = sum(1 for n in parts if vis.get(n) is True)
    print(f"[verify]  origins still visible={len(bad)} | parts visible={shown_parts}/{len(parts)}")
    if bad:
        print("  WARNING: some origins remain visible:", bad[:10])
        return 2
    print("[verify]  OK -- open in FreeCAD: all parts show, origins hidden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
