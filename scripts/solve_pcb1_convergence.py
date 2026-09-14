#!/usr/bin/env python3
"""Mesh-convergence study for ThermalSimExpansion4_PCB (PCB_1 + repositioned GPU).

Geometry matches the FCStd built in this folder: the split-die HyperCard GPU
package seated on the real PCB_1.step at its measured on-board location
(die centre = 111.727, 26.731 mm; die Z[1.9,2.75]; PCB_1 top at 1.5 mm).

A single refinement level drives BOTH:
  * in-plane target cell size  h_xy          (Sxx.MAX_CELL)
  * a per-material through-thickness target  target_z
    -> each solid layer gets nz = ceil(t_layer / target_z), so the mesh density
       through each material scales with that material's own thickness.

We start very coarse and refine until the junction temperature flattens.
Power = 300 W total (150 W/die), matching the earlier runs.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S          # noqa: E402
from solve_stack_case import MM                 # noqa: E402
import frd_hex_to_vtu as V                       # noqa: E402

# --- die-stack placement on PCB_1 (measured from GPU_PCB_Heatsink / our FCStd) ---
DX, DY = 111.727, 26.731

# --- real PCB_1.step footprint (bounding rectangle) and thickness ---
PCB1 = (-73.523 * MM, 226.977 * MM, -40.306 * MM, 77.768 * MM)
PCB_T = 1.5 * MM

# --- orthotropic low-loss NIC PCB ---
K_PCB_XY, K_PCB_Z = 65.0, 0.5

POWER_W = 300.0


def rect_at(cx, cy, hx, hy):
    return ((cx - hx) * MM, (cx + hx) * MM, (cy - hy) * MM, (cy + hy) * MM)


# split-die footprints relative to die-stack centre, then shifted to (DX,DY)
_DIE_REL = [(-21.8, 21.8, -22.3, -12.3), (-21.8, 21.8, 12.3, 22.3)]
DIES = [((x0 + DX) * MM, (x1 + DX) * MM, (y0 + DY) * MM, (y1 + DY) * MM)
        for (x0, x1, y0, y1) in _DIE_REL]


def _nz(t_m, target_z_m):
    return max(1, int(math.ceil(t_m / target_z_m - 1e-9)))


def case_pcb1(power_W, target_z_mm):
    tz = target_z_mm * MM
    return dict(
        name="pcb1_conv",
        fcstd="ThermalSimExpansion4_PCB/thermal_hypercard_gpu_ceramic_pcb_expansion.FCStd",
        layers=[
            dict(kind="solid", name="pcb", regions=[PCB1],
                 t=PCB_T, nz=_nz(PCB_T, tz), mat=("ortho", K_PCB_XY, K_PCB_Z)),
            dict(kind="iface", name="substrate_to_pcb",
                 regions=[rect_at(DX, DY, 35.75, 35.75)], h=20000.0),
            dict(kind="solid", name="substrate",
                 regions=[rect_at(DX, DY, 35.75, 35.75)],
                 t=0.4 * MM, nz=_nz(0.4 * MM, tz), mat=("iso", 230.0)),
            dict(kind="iface", name="gpu_to_substrate", regions=DIES, h=10000.0),
            dict(kind="solid", name="gpu", regions=DIES,
                 t=0.85 * MM, nz=_nz(0.85 * MM, tz), mat=("iso", 130.0),
                 power=power_W),
            dict(kind="iface", name="gpu_to_spreader", regions=DIES, Rp=S.TIM_RP),
            dict(kind="solid", name="spreader", regions=[rect_at(DX, DY, 40, 40)],
                 t=1.5 * MM, nz=_nz(1.5 * MM, tz), mat=("ortho", 1500.0, 10.0)),
            dict(kind="iface", name="spreader_to_heatsink",
                 regions=[rect_at(DX, DY, 40, 40)], h=20000.0),
            dict(kind="solid", name="heatsink", regions=[rect_at(DX, DY, 42, 42)],
                 t=3.0 * MM, nz=_nz(3.0 * MM, tz), mat=("iso", 201.0)),
        ],
        films=[dict(at="zmax", h=1200.0), dict(at="zmin", h=15.0)],
        ambient_C=25.0,
        source_W=power_W,
    )


# refinement ladder: (label, h_xy_mm, target_z_mm)
LADDER = [
    ("L0", 12.0, 2.00),
    ("L1", 8.0, 1.20),
    ("L2", 6.0, 0.80),
    ("L3", 4.0, 0.60),
    ("L4", 3.0, 0.45),
    ("L5", 2.5, 0.35),
    ("L6", 2.0, 0.28),
    ("L7", 1.7, 0.22),
    ("L8", 1.5, 0.18),
]


def nz_map(target_z_mm):
    c = case_pcb1(POWER_W, target_z_mm)
    return {L["name"]: L.get("nz") for L in c["layers"] if L["kind"] == "solid"}


def dry_counts():
    print("%-4s %6s %8s | %-40s | %10s %10s" %
          ("lvl", "h_xy", "tgt_z", "nz per material", "n_nodes", "n_elem"))
    for lbl, h, tz in LADDER:
        S.MAX_CELL = h * MM
        c = case_pcb1(POWER_W, tz)
        m = S.build_mesh(c)
        ne = sum(len(v) for v in m["elems_by_layer"].values())
        nn = len(m["nodes"])
        print("%-4s %6.1f %8.2f | %-40s | %10d %10d" %
              (lbl, h, tz, str(nz_map(tz)), nn, ne))


OUT_ROOT = HERE.parent / "ThermalSimExpansion4_PCB" / "thermal_runs" / "convergence"

_LADDER_MAP = {lbl: (h, tz) for lbl, h, tz in LADDER}


def harvest():
    """Rebuild the full ordered row set from every per-level result.json on disk."""
    rows = []
    for lbl, h, tz in LADDER:
        rj = OUT_ROOT / ("pcb1_conv_%s" % lbl) / "result.json"
        if not rj.exists():
            continue
        d = json.loads(rj.read_text())
        rows.append(dict(level=lbl, h_xy_mm=h, target_z_mm=tz,
                         nz=nz_map(tz), n_nodes=d["n_nodes"], n_elem=d["n_elem"],
                         Tj_rise_K=d["Tjunction_rise_K"], Tj_abs_C=d["Tjunction_abs_C"],
                         Tmax_abs_C=d["Tmax_abs_C"],
                         energy_imbalance_frac=d["energy_imbalance_frac"]))
    return rows


def run_ladder(labels):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for lbl, h, tz in LADDER:
        if labels and lbl not in labels:
            continue
        S.MAX_CELL = h * MM
        case = case_pcb1(POWER_W, tz)
        case["name"] = "pcb1_conv_%s" % lbl
        print("[%s] h_xy=%.2f target_z=%.2f  solving..." % (lbl, h, tz), flush=True)
        r = S.run_one(case, OUT_ROOT)
        if r is None:
            print("[%s] SOLVE FAILED" % lbl)
            break
        print("[%s] n_elem=%d Tj_abs=%.4f C imbalance=%.2e"
              % (lbl, r["n_elem"], r["Tjunction_abs_C"], r["energy_imbalance_frac"]),
              flush=True)
    rows = harvest()
    _write(rows)
    return rows


def _write(rows):
    (OUT_ROOT / "convergence_summary.json").write_text(json.dumps(rows, indent=2))
    with open(OUT_ROOT / "convergence_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["level", "h_xy_mm", "target_z_mm", "n_nodes", "n_elem",
                    "Tj_rise_K", "Tj_abs_C", "Tmax_abs_C", "energy_imbalance_frac"])
        for r in rows:
            w.writerow([r["level"], r["h_xy_mm"], r["target_z_mm"], r["n_nodes"],
                        r["n_elem"], r["Tj_rise_K"], r["Tj_abs_C"], r["Tmax_abs_C"],
                        r["energy_imbalance_frac"]])


def _plateau(rows, tol=0.15):
    """First level whose Tj is within tol of the finest AND stays within tol after."""
    Tfine = rows[-1]["Tj_abs_C"]
    for i, r in enumerate(rows):
        if all(abs(rr["Tj_abs_C"] - Tfine) <= tol for rr in rows[i:]):
            return r
    return rows[-1]


def plot(rows=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if rows is None:
        rows = harvest()
    rows = sorted(rows, key=lambda r: r["n_elem"])
    ne = [r["n_elem"] for r in rows]
    Tj = [r["Tj_abs_C"] for r in rows]
    Tfine = Tj[-1]
    knee = _plateau(rows)

    fig, ax = plt.subplots(figsize=(9, 5.6))

    ax.plot(ne, Tj, "o-", color="#c0392b", lw=2, ms=7, zorder=3)
    ax.axhline(Tfine, ls="--", color="gray", lw=1,
               label="finest = %.3f C" % Tfine)
    ax.fill_between([min(ne), max(ne)], Tfine - 0.15, Tfine + 0.15,
                    color="green", alpha=0.12, label="+/- 0.15 K band")
    ax.axvline(knee["n_elem"], ls=":", color="#2980b9", lw=1.5,
               label="plateau @ %s (%d elem)" % (knee["level"], knee["n_elem"]))

    ax.set_xlabel("number of elements")
    ax.set_ylabel("junction temperature  Tj  [degC]")
    ax.set_title("Mesh convergence - PCB_1 + repositioned GPU @ 300 W")
    for r in rows:
        ax.annotate(r["level"], (r["n_elem"], r["Tj_abs_C"]),
                    textcoords="offset points", xytext=(5, 6), fontsize=8)
    ax.grid(True, which="major", alpha=0.35)
    ax.grid(True, which="minor", alpha=0.12)
    ax.legend(fontsize=9, loc="lower right")

    fig.tight_layout()
    out = OUT_ROOT / "convergence_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)

    print("\n=== convergence table ===")
    print("%-4s %8s %8s %10s %10s %10s" %
          ("lvl", "h_xy", "tgt_z", "n_elem", "Tj_abs_C", "dTj_K"))
    prev = None
    for r in rows:
        d = "" if prev is None else "%+.3f" % (r["Tj_abs_C"] - prev)
        print("%-4s %8.2f %8.2f %10d %10.4f %10s" %
              (r["level"], r["h_xy_mm"], r["target_z_mm"], r["n_elem"],
               r["Tj_abs_C"], d))
        prev = r["Tj_abs_C"]
    print("\nRecommended (plateau) mesh: %s  h_xy=%.2f mm  target_z=%.2f mm  "
          "n_elem=%d  Tj=%.3f C  (within %.3f K of finest)"
          % (knee["level"], knee["h_xy_mm"], knee["target_z_mm"], knee["n_elem"],
             knee["Tj_abs_C"], abs(knee["Tj_abs_C"] - Tfine)))
    print("Per-material nz at plateau: %s" % knee["nz"])


def write_vtus(labels=None):
    """Rebuild each level's exact mesh + temps and write a viewable .vtu beside its .frd."""
    for lbl, h, tz in LADDER:
        if labels and lbl not in labels:
            continue
        d = OUT_ROOT / ("pcb1_conv_%s" % lbl)
        frd = d / ("pcb1_conv_%s.frd" % lbl)
        if not frd.exists():
            continue
        S.MAX_CELL = h * MM
        mesh = S.build_mesh(case_pcb1(POWER_W, tz))
        temps = S.parse_frd_temps(frd)
        info = V.write_vtu(mesh, temps, d / ("pcb1_conv_%s.vtu" % lbl))
        print("[%s] %s  cells=%d  Tmax=%.3f C  %.1f MB"
              % (lbl, info["vtu"], info["n_cells"], info["Tmax_C"], info["size_MB"]))


if __name__ == "__main__":
    if "--dry" in sys.argv:
        dry_counts()
    elif "--vtu" in sys.argv:
        labels = [a for a in sys.argv[1:] if a.startswith("L")]
        write_vtus(labels or None)
    elif "--plot" in sys.argv or "--rebuild" in sys.argv:
        rows = harvest()
        _write(rows)
        plot(rows)
    else:
        labels = [a for a in sys.argv[1:] if a.startswith("L")]
        rows = run_ladder(labels)
        if rows:
            plot(rows)
