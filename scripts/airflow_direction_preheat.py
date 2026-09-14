#!/usr/bin/env python3
"""Airflow-DIRECTION study for the 58-fin vapor-chamber GPU(300W)+FPGA(50W) sink.

The fin-density optimisation graph (fin_density_finish.py) solves the combined
dual-chip stack with a SINGLE uniform top-film sink temperature (ambient 25 C
everywhere).  That model is blind to flow direction: a straight plate-fin stack
has the same average h either way, and a uniform air reference temperature has
no upstream/downstream.

But the two chips sit INLINE with the flow -- FPGA at x=36.7 mm, GPU at
x=111.7 mm on the same span-line, 75 mm apart -- and share ONE air stream that
warms as it marches across the sink.  With m_dot*cp = 8.22 W/K (from the CFD
unit-cell mass flow) the ~340 W dumped into that stream warms it ~40 K from
inlet to outlet, so the DOWNSTREAM chip breathes hot air.  Which chip is
downstream depends on the flow direction.

This script couples a 1-D streamwise air energy balance to the SAME CalculiX
conduction solve.  The sink top is binned into N streamwise bands; the local
air temperature rise T_air(x) = (heat convected upstream of x)/(m_dot*cp) is fed
back as the per-face film sink temperature (rise coords), and the fixed point is
iterated to convergence.  We run it for both directions:

    +X : inlet at low x  -> FPGA upstream, GPU downstream   (baseline orientation)
    -X : inlet at high x -> GPU upstream, FPGA downstream   (reversed)

and compare GPU / FPGA junction temperatures against the no-preheat baseline.

Runs in the .venv world (CalculiX ccx via the existing pipeline; matplotlib).

Usage:
  .venv/bin/python scripts/airflow_direction_preheat.py run   # solve + plot
  .venv/bin/python scripts/airflow_direction_preheat.py plot  # redraw from json
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_pcb1_stiffener as P              # noqa: E402  (mesh + deck writer)
import solve_gpu_fpga_dualchip as D           # noqa: E402  (dual-chip case + chips)
import solve_splitdies_powersweep as S        # noqa: E402  (grid helper: MAX_CELL)
import solve_vaporchamber_1000fpm as VC       # noqa: E402  (combined vapor-chamber case)
from solve_stack_case import CCX, MM, parse_frd_temps  # noqa: E402

# --- optimum design point that produced the 58-fin graph marker --------------
G_EFF = 7.943826121578863        # W/K     CFD sink conductance at 58 fins
H_INLET = 328.9368994442593      # W/m2K   INLET-referenced footprint film (= G_eff/A_foot)
BASE_K = 8000.0                  # vapor-chamber effective conductivity
BASE_H_MM = 8.0
FOOT_L_MM, FOOT_W_MM = 210.0, 115.0
A_FOOT = (FOOT_L_MM * 1e-3) * (FOOT_W_MM * 1e-3)
TARGET_Z_MM, MAX_CELL_MM, BASE_TARGET_Z_MM = 0.30, 2.0, 1.0

# --- air stream (from the CFD unit-cell mass flow, self-consistent) ----------
MDOT_CP = 8.2164112153          # W/K   = m_dot(8.16 g/s) * cp(1007)  -> see summary
AMBIENT_C = 25.0

# The graph's h_top = G_eff/A_foot is INLET-referenced: G_eff already embeds the
# air-side effectiveness (the air warms up), so a uniform-ambient conduction
# solve with H_INLET reproduces the correct total heat for a near-isothermal
# surface (model A).  To resolve the STREAMWISE air temperature explicitly we
# must instead use the TRUE LOCAL footprint coefficient (referenced to LOCAL
# air), recovered by un-baking the effectiveness through the NTU relation:
#     eps = G_eff/(m_dot cp);  NTU = -ln(1-eps);  H_LOCAL = NTU*m_dot*cp / A_foot
# For an isothermal surface the marching model with H_LOCAL reproduces G_eff
# exactly -- no double counting -- while correctly letting downstream regions
# see pre-warmed air.
import math as _math  # noqa: E402
_EPS = G_EFF / MDOT_CP
_NTU = -_math.log(max(1e-9, 1.0 - _EPS))
H_LOCAL = _NTU * MDOT_CP / A_FOOT

N_BANDS = 30                    # streamwise air-march resolution
RELAX = 0.5                     # under-relaxation on the sink-temperature field
MAX_ITER = 15
TOL_K = 0.02                    # GPU Tj convergence (K)

OUT = HERE.parent / "ThermalSimExpansion9" / "thermal_runs" / "vc_1000fpm" / "airflow_direction"
JSON = OUT / "airflow_direction_results.json"


# ---------------------------------------------------------------------------
def build_case_mesh():
    """Build the combined vapor-chamber case + mesh ONCE (geometry is identical
    for both flow directions; only the film sink temperatures change)."""
    D.GPU_POWER_W = 300.0
    D.FPGA_POWER_W = 50.0
    S.MAX_CELL = MAX_CELL_MM * MM
    case = VC.combined_case_vc(
        target_z_mm=TARGET_Z_MM, base_k=BASE_K, base_h_mm=BASE_H_MM,
        footprint=VC.base_footprint(FOOT_L_MM, FOOT_W_MM),
        base_target_z_mm=BASE_TARGET_Z_MM, top_h=H_INLET, name="airdir")
    mesh = P.build_mesh(case)
    mesh["top_faces"] = VC.base_top_faces(mesh)
    if not mesh["top_faces"]:
        raise RuntimeError("no spreader-top faces for the film")
    return case, mesh


def face_geometry(mesh):
    """Per top-face: streamwise centroid x (m), face area (m2), band index."""
    node_of = {e[0]: e for elist in mesh["elems_by_part"].values() for e in elist}
    coord = {n[0]: n for n in mesh["nodes"]}
    faces = mesh["top_faces"]
    fx = {}
    for e in faces:
        el = node_of[e]
        fx[e] = sum(coord[el[i]][1] for i in (5, 6, 7, 8)) / 4.0
    xmin = min(fx.values())
    xmax = max(fx.values())
    span = xmax - xmin
    band = {}
    for e in faces:
        b = int((fx[e] - xmin) / span * N_BANDS)
        band[e] = min(N_BANDS - 1, max(0, b))
    band_x = [xmin + (b + 0.5) * span / N_BANDS for b in range(N_BANDS)]
    return node_of, fx, band, xmin, xmax, band_x


def set_film_h(case, h):
    for f in case["films"]:
        if f["at"] == "zmax":
            f["h"] = float(h)


def solve(case, mesh, sink_rise, name):
    """Write the deck with the given per-face film sink temperatures (rise K),
    run CalculiX, return the nodal temperature-rise field."""
    case["film_sink_rise"] = {"zmax": sink_rise}
    OUT.mkdir(parents=True, exist_ok=True)
    deck = P.write_deck(case, mesh)
    (OUT / (name + ".inp")).write_text(deck)
    log = subprocess.run([CCX, name], capture_output=True, text=True, cwd=str(OUT))
    (OUT / (name + "_ccx.txt")).write_text(log.stdout + "\n--ERR--\n" + log.stderr)
    frd = OUT / (name + ".frd")
    if not frd.exists():
        print(log.stdout[-1500:])
        raise RuntimeError("CCX failed for %s" % name)
    return parse_frd_temps(frd)


def chip_tj(mesh, temps):
    gpu = max(temps[n] for n in D._src_nodes(mesh, want_fpga=False))
    fpga = max(temps[n] for n in D._src_nodes(mesh, want_fpga=True))
    return gpu, fpga


def face_heat(temps, node_of, area, sink_rise, faces, hfilm):
    """Convected heat per face q = h*A*(T_surf - T_air), rise coordinates."""
    q = {}
    for e in faces:
        el = node_of[e]
        tavg = sum(temps[el[i]] for i in (5, 6, 7, 8)) / 4.0
        q[e] = hfilm * area[e] * (tavg - sink_rise.get(e, 0.0))
    return q


def march_air(qface, band, faces, forward):
    """1-D air energy balance -> per-face air-temperature rise (K) and outlet rise.

    Bands are ordered along the flow.  Air enters a band at the temperature it
    left the previous band; the band's representative (mean) air rise is the
    entering value plus half of its own heat pickup.  forward=True marches from
    low x (band 0) to high x; forward=False reverses (inlet at high x).
    """
    q_band = [0.0] * N_BANDS
    for e in faces:
        q_band[band[e]] += qface[e]
    order = range(N_BANDS) if forward else range(N_BANDS - 1, -1, -1)
    enter = 0.0
    band_mean = [0.0] * N_BANDS
    for b in order:
        d = q_band[b] / MDOT_CP
        band_mean[b] = enter + 0.5 * d
        enter += d
    sink = {e: band_mean[band[e]] for e in faces}
    return sink, enter, band_mean  # enter == total outlet rise


def band_surface_rise(temps, node_of, band, faces):
    """Mean base-top surface temperature rise per streamwise band (K)."""
    acc = [0.0] * N_BANDS
    cnt = [0] * N_BANDS
    for e in faces:
        el = node_of[e]
        tavg = sum(temps[el[i]] for i in (5, 6, 7, 8)) / 4.0
        acc[band[e]] += tavg
        cnt[band[e]] += 1
    return [acc[b] / cnt[b] if cnt[b] else float("nan") for b in range(N_BANDS)]


def run_direction(case, mesh, geom, forward, label):
    node_of, fx, band, xmin, xmax, band_x = geom
    faces = mesh["top_faces"]
    area = mesh["cell_area"]
    set_film_h(case, H_LOCAL)
    sink = {e: 0.0 for e in faces}
    prev_gpu = None
    hist = []
    band_mean = [0.0] * N_BANDS
    temps = None
    for it in range(MAX_ITER):
        temps = solve(case, mesh, sink, "airdir_%s" % label)
        gpu, fpga = chip_tj(mesh, temps)
        q = face_heat(temps, node_of, area, sink, faces, H_LOCAL)
        new_sink, outlet, band_mean = march_air(q, band, faces, forward)
        hist.append(dict(it=it, gpu=gpu, fpga=fpga, outlet_rise=outlet))
        print("  [%s] it=%2d  GPU=%.2fK (%.1fC)  FPGA=%.2fK (%.1fC)  air_out=+%.1fK"
              % (label, it, gpu, gpu + AMBIENT_C, fpga, fpga + AMBIENT_C, outlet))
        if prev_gpu is not None and abs(gpu - prev_gpu) < TOL_K:
            break
        prev_gpu = gpu
        sink = {e: (1 - RELAX) * sink[e] + RELAX * new_sink[e] for e in faces}
    surf = band_surface_rise(temps, node_of, band, faces)
    return dict(label=label, forward=forward,
                GPU_rise_K=gpu, GPU_Tj_C=gpu + AMBIENT_C,
                FPGA_rise_K=fpga, FPGA_Tj_C=fpga + AMBIENT_C,
                air_outlet_rise_K=outlet, iters=len(hist), history=hist,
                profile=dict(x_mm=[x * 1e3 for x in band_x],
                             air_rise_K=band_mean, surf_rise_K=surf))


def run():
    case, mesh = build_case_mesh()
    geom = face_geometry(mesh)
    _, fx, _, xmin, xmax, _ = geom
    fpga_x, gpu_x = 0.036727, 0.111727
    print("sink footprint x: %.1f .. %.1f mm   FPGA@%.1f  GPU@%.1f  (flow along X)"
          % (xmin * 1e3, xmax * 1e3, fpga_x * 1e3, gpu_x * 1e3))
    print("m_dot*cp = %.3f W/K   ->  ~%.0f W warms air ~%.0f K across the sink"
          % (MDOT_CP, 340.0, 340.0 / MDOT_CP))
    print("air-side effectiveness eps=%.3f  NTU=%.2f  ->  H_inlet=%.0f (uniform-amb) "
          "H_local=%.0f W/m2K (marching)\n" % (_EPS, _NTU, H_INLET, H_LOCAL))

    # 0) no-preheat baseline (uniform ambient, INLET-referenced h) -- must
    #    reproduce the graph point (this is model A: G_eff embeds air warming).
    print("baseline (uniform ambient, inlet-referenced h -> the graph):")
    set_film_h(case, H_INLET)
    t0 = solve(case, mesh, {e: 0.0 for e in mesh["top_faces"]}, "airdir_base")
    g0, f0 = chip_tj(mesh, t0)
    print("  GPU=%.2fK (%.1fC)  FPGA=%.2fK (%.1fC)\n"
          % (g0, g0 + AMBIENT_C, f0, f0 + AMBIENT_C))
    base = dict(label="no_preheat", GPU_rise_K=g0, GPU_Tj_C=g0 + AMBIENT_C,
                FPGA_rise_K=f0, FPGA_Tj_C=f0 + AMBIENT_C, air_outlet_rise_K=0.0)

    # 1) both directions with streamwise preheat
    print("+X  (inlet at low x  -> FPGA upstream, GPU downstream):")
    fwd = run_direction(case, mesh, geom, True, "fpga_up")
    print("\n-X  (inlet at high x -> GPU upstream, FPGA downstream):")
    rev = run_direction(case, mesh, geom, False, "gpu_up")

    out = dict(design=dict(h_inlet=H_INLET, h_local=H_LOCAL, base_k=BASE_K,
                           base_h_mm=BASE_H_MM, footprint_mm=[FOOT_L_MM, FOOT_W_MM],
                           n_fins=58, mdot_cp_WperK=MDOT_CP, effectiveness=_EPS,
                           NTU=_NTU, ambient_C=AMBIENT_C),
               baseline=base,
               fpga_upstream=fwd, gpu_upstream=rev)
    OUT.mkdir(parents=True, exist_ok=True)
    JSON.write_text(json.dumps(out, indent=2))
    print("\nwrote", JSON)
    summarize(out)
    plot(out)


def summarize(out):
    b, a, g = out["baseline"], out["fpga_upstream"], out["gpu_upstream"]
    print("\n" + "=" * 70)
    print("%-26s %10s %10s %12s" % ("case", "GPU Tj C", "FPGA Tj C", "air out +K"))
    print("-" * 70)
    for r in (b, a, g):
        print("%-26s %10.1f %10.1f %12.1f"
              % (r["label"], r["GPU_Tj_C"], r["FPGA_Tj_C"],
                 r.get("air_outlet_rise_K", 0.0)))
    print("-" * 70)
    print("GPU  Tj:  FPGA-up %.1fC   vs   GPU-up %.1fC   ->  GPU-up is %+.1f C"
          % (a["GPU_Tj_C"], g["GPU_Tj_C"], g["GPU_Tj_C"] - a["GPU_Tj_C"]))
    print("FPGA Tj:  FPGA-up %.1fC   vs   GPU-up %.1fC   ->  GPU-up is %+.1f C"
          % (a["FPGA_Tj_C"], g["FPGA_Tj_C"], g["FPGA_Tj_C"] - a["FPGA_Tj_C"]))
    print("=" * 70)


def plot(out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    a, g = out["fpga_upstream"], out["gpu_upstream"]
    amb = out["design"]["ambient_C"]
    mcp = out["design"]["mdot_cp_WperK"]
    FPGA_X, GPU_X = 36.727, 111.727

    C_FWD, C_REV = "#2471a3", "#c0392b"    # +X (FPGA up) blue ; -X (GPU up) red
    C_OPT, C_GPU, C_FPGA = "#1e7d34", "#b9770e", "#1e8449"

    pa, pg = a["profile"], g["profile"]
    x = pa["x_mm"]
    air_a = [r + amb for r in pa["air_rise_K"]]
    air_g = [r + amb for r in pg["air_rise_K"]]
    srf_a = [r + amb for r in pa["surf_rise_K"]]
    srf_g = [r + amb for r in pg["surf_rise_K"]]

    fig, axs = plt.subplots(2, 1, figsize=(11, 10.4), sharex=True,
                            layout="constrained")

    # ---------- Panel A: streamwise AIR temperature for each direction --------
    ax = axs[0]
    ax.plot(x, air_a, "-o", color=C_FWD, lw=2.2, ms=5,
            label="+X  flow  (inlet at left):  FPGA upstream -> GPU downstream")
    ax.plot(x, air_g, "-s", color=C_REV, lw=2.2, ms=5,
            label="-X  flow  (inlet at right): GPU upstream -> FPGA downstream")
    ax.set_ylabel("local air temperature  T_air  (deg C)")
    ax.grid(alpha=0.25)
    ax.margins(x=0.03)
    ax.legend(loc="upper center", fontsize=9, framealpha=0.9)

    secy = ax.secondary_yaxis("right",
                              functions=(lambda c: c - amb, lambda r: r + amb))
    secy.set_ylabel("air-temperature rise above inlet  (K)")

    for cx, nm, cc in ((FPGA_X, "FPGA", C_FPGA), (GPU_X, "GPU", C_GPU)):
        ax.axvline(cx, color=cc, ls=":", lw=1.6, alpha=0.8)
    ax.text(0.5, 0.05,
            "the same air stream warms ~%.0f K crossing the sink "
            "($\\dot m c_p$ = %.1f W/K);\nthe DOWNSTREAM chip breathes that "
            "pre-heated air -- so direction swaps which chip drinks fresh 25 C air"
            % (a["air_outlet_rise_K"], mcp), transform=ax.transAxes,
            fontsize=8.7, style="italic", color="#555555", va="bottom",
            ha="center", bbox=dict(boxstyle="round,pad=0.4", fc="#eef6fb",
                                   ec="#9cc3de"))

    # ---------- Panel B: sink-surface temperature + chip junctions -----------
    bx = axs[1]
    bx.plot(x, srf_a, "-o", color=C_FWD, lw=2.0, ms=4, alpha=0.9,
            label="sink-surface T  (+X  FPGA upstream)")
    bx.plot(x, srf_g, "-s", color=C_REV, lw=2.0, ms=4, alpha=0.9,
            label="sink-surface T  (-X  GPU upstream)")
    bx.set_ylim(62, 92)

    pts = [(FPGA_X, a["FPGA_Tj_C"], C_FWD, "o"), (GPU_X, a["GPU_Tj_C"], C_FWD, "o"),
           (FPGA_X, g["FPGA_Tj_C"], C_REV, "s"), (GPU_X, g["GPU_Tj_C"], C_REV, "s")]
    for cx, ty, cc, mk in pts:
        bx.plot([cx], [ty], mk, color=cc, ms=13, mec="black", mew=0.7, zorder=5)

    bx.annotate("FPGA Tj\n%.1f C  upstream (+X)\n%.1f C  downstream (-X)"
                % (a["FPGA_Tj_C"], g["FPGA_Tj_C"]), xy=(FPGA_X, a["FPGA_Tj_C"]),
                xytext=(FPGA_X + 6, 79), fontsize=8.3, color="#333333",
                va="center", ha="left",
                arrowprops=dict(arrowstyle="->", color="#888888", lw=1.0),
                bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=C_FPGA))
    bx.annotate("GPU Tj\n%.1f C  downstream (+X)\n%.1f C  upstream (-X)"
                % (a["GPU_Tj_C"], g["GPU_Tj_C"]), xy=(GPU_X, a["GPU_Tj_C"]),
                xytext=(GPU_X + 6, 88.5), fontsize=8.3, color="#333333",
                va="center", ha="left",
                arrowprops=dict(arrowstyle="->", color="#888888", lw=1.0),
                bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=C_GPU))

    for cx, nm, cc in ((FPGA_X, "FPGA (50 W)", C_FPGA), (GPU_X, "GPU (300 W)", C_GPU)):
        bx.axvline(cx, color=cc, ls=":", lw=1.6, alpha=0.8)
        bx.annotate(nm, (cx, 62), xytext=(0, 3),
                    textcoords="offset points", ha="center", va="bottom",
                    fontsize=8.5, color=cc, fontweight="bold")

    bx.set_ylabel("temperature  (deg C)")
    bx.set_xlabel("position along the flow  x  (mm)")
    bx.grid(alpha=0.25)
    bx.margins(x=0.03)
    bx.legend(loc="lower right", fontsize=9, framealpha=0.9)

    dgpu = g["GPU_Tj_C"] - a["GPU_Tj_C"]
    dfpga = a["FPGA_Tj_C"] - g["FPGA_Tj_C"]
    bx.text(0.015, 0.97,
            "each chip is COOLEST when it sits UPSTREAM (fresh air):\n"
            "  GPU  Tj  shifts only %.1f C with direction\n"
            "  FPGA Tj  shifts %.1f C with direction\n"
            "the k=8000 vapor chamber spreads heat between the chips,\n"
            "so the near-flat sink surface makes direction almost irrelevant"
            % (abs(dgpu), abs(dfpga)), transform=bx.transAxes, ha="left",
            va="top", fontsize=8.8, color=C_OPT,
            bbox=dict(boxstyle="round,pad=0.5", fc="#eafaf1", ec=C_OPT))

    fig.suptitle("Airflow DIRECTION across the 58-fin vapor-chamber sink  —  "
                 "300 W GPU + 50 W FPGA, 400 LFM\n"
                 "streamwise air preheat resolved (1-D $\\dot m c_p$ balance "
                 "coupled to the CalculiX conduction solve)",
                 fontsize=11.5, fontweight="bold")
    out_png = OUT / "airflow_direction.png"
    fig.savefig(out_png, dpi=150)
    print("wrote", out_png)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "run":
        run()
    elif mode == "plot":
        plot(json.load(open(JSON)))
    else:
        raise SystemExit("modes: run | plot")
