#!/usr/bin/env python3
"""Two combined M12+M13 figures, differing ONLY in how the 0 mm (no-graphene)
point is modeled:

  SMOOTH        (m12_m13_combined_SMOOTH.png)
      0 mm keeps the graphene->heatsink glue (h=20000) in series with the chip
      TIM, squeezed to the die footprint. This is the mathematical t->0 limit of
      the same stack, so it connects continuously to the 0.1 mm point (no jump).

  DISCONTINUITY (m12_m13_combined_DISCONTINUITY.png)
      0 mm is the physically real "graphene removed" build: chip -> TIM -> Al,
      with NO graphene->heatsink glue (there is no graphene to glue). Adding even
      a 0.1 mm sheet inserts that extra glue joint, so the curve JUMPS up from
      the no-graphene point. The dotted connector marks that this is a different
      stack.

Both read the same graphene sweep data; only the 0 mm point differs. Every point
is a real CalculiX solve (two-bond points reuse cached m1?zero_* solves).
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import solve_stack_case as ssc  # noqa: E402

MM = ssc.MM
M12_JSON = ROOT / "runs/fcstd_stack_fe/_m12_sweep/m12_sweep_3to15_results.json"
M13_JSON = ROOT / "runs/fcstd_stack_fe/_m13_sweep/m13_sweep_3to15_results.json"
M12_ZERO1 = ROOT / "runs/fcstd_stack_fe/_m12_nospreader/m12_nospreader_results.json"
M13_ZERO1 = ROOT / "runs/fcstd_stack_fe/_m13_nospreader/m13_nospreader_results.json"
PLOTS = ROOT / "runs/fcstd_stack_fe/_m12_sweep/plots"
M12_ZERO_DIR = ROOT / "runs/fcstd_stack_fe/_m12_nospreader"
M13_ZERO_DIR = ROOT / "runs/fcstd_stack_fe/_m13_nospreader"


def load_sweep(path, key):
    d = json.load(open(path))
    return d["spreader_t_mm"], d["heatsink_t_mm"], {float(k): v for k, v in d[key].items()}


def load_zero1(path, key):
    d = json.load(open(path))
    return {float(k): v for k, v in d[key].items()}


# --- two-bond (smooth) 0 mm: keep the glue, squeezed to the die footprint ------
def _find(case, name):
    return next(L for L in case["layers"] if L["name"] == name)


def _solve(case, out_dir, src_layer):
    mesh = ssc.build_mesh(case)
    snodes = set()
    for e in mesh["elems_by_layer"][src_layer]:
        snodes.update(e[1:])
    frd = out_dir / (case["name"] + ".frd")
    temps = ssc.parse_frd_temps(frd) if frd.exists() else {}
    if not temps or not all(n in temps for n in snodes):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / (case["name"] + ".inp")).write_text(ssc.write_deck(case, mesh))
        subprocess.run([ssc.CCX, case["name"]], capture_output=True, text=True, cwd=str(out_dir))
        temps = ssc.parse_frd_temps(frd)
    return max(temps[n] for n in snodes)


def m12_twobond(hs_mm):
    m = ssc.case_m12()
    die = copy.deepcopy(_find(m, "die"))
    iface = copy.deepcopy(_find(m, "die_to_spreader"))
    bond = copy.deepcopy(_find(m, "bond_spreader_heatsink"))
    bond["hx"], bond["hy"] = die["hx"], die["hy"]
    hs = copy.deepcopy(_find(m, "heatsink"))
    hs["t"] = hs_mm * MM
    hs["nz"] = min(30, max(4, round(hs_mm / 0.15)))
    tag = "hs%03d" % round(hs_mm * 100)
    case = dict(name="m12zero_%s" % tag, fcstd=m["fcstd"], dx=1.0 * MM,
                layers=[die, iface, bond, hs], films=[dict(at="zmax", h=2000.0)],
                ambient_C=25.0, source_W=20.0)
    return _solve(case, M12_ZERO_DIR / case["name"], "die")


def m13_twobond(hs_mm):
    m = ssc.case_m13()
    pcb = copy.deepcopy(_find(m, "pcb"))
    g2p = copy.deepcopy(_find(m, "gpu_to_pcb"))
    gpu = copy.deepcopy(_find(m, "gpu"))
    iface = copy.deepcopy(_find(m, "gpu_to_spreader"))
    bond = copy.deepcopy(_find(m, "spreader_to_heatsink"))
    bond["hx"], bond["hy"] = gpu["hx"], gpu["hy"]
    hs = copy.deepcopy(_find(m, "heatsink"))
    hs["t"] = hs_mm * MM
    hs["nz"] = min(30, max(4, round(hs_mm / 0.15)))
    tag = "hs%03d" % round(hs_mm * 100)
    case = dict(name="m13zero_%s" % tag, fcstd=m["fcstd"], dx=m["dx"],
                layers=[pcb, g2p, gpu, iface, bond, hs],
                films=[dict(at="zmax", h=1200.0), dict(at="zmin", h=15.0)],
                ambient_C=25.0, source_W=300.0)
    return _solve(case, M13_ZERO_DIR / case["name"], "gpu")


def make_figure(mode, sp, hs_list, d12, d13, z12, z13, out_png):
    smooth = (mode == "smooth")
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(15, 7))
    n = len(hs_list)

    def draw(ax, data, zero, cmap, marker, title):
        for idx, hs in enumerate(hs_list):
            c = cmap(0.62 * idx / (n - 1))
            if smooth:
                xs = [0.0] + list(sp)
                y = [zero[hs]] + list(data[hs])
                ax.plot(xs, y, marker + "-", color=c, lw=1.6, ms=4,
                        label="hs %2.0f mm (opt %.2f=%.1f K)"
                              % (hs, xs[min(range(len(y)), key=lambda i: y[i])], min(y)))
            else:
                xs = list(sp)
                y = list(data[hs])
                ax.plot(xs, y, marker + "-", color=c, lw=1.6, ms=4,
                        label="hs %2.0f mm (opt %.2f=%.1f K)"
                              % (hs, ([0.0] + xs)[min(range(len(y) + 1),
                                 key=lambda i: ([zero[hs]] + y)[i])], min([zero[hs]] + y)))
                ax.plot([0.0, xs[0]], [zero[hs], y[0]], ":", color=c, lw=1.0, zorder=2)
                ax.plot(0.0, zero[hs], "D", color=c, ms=4, zorder=6,
                        markeredgecolor="k", markeredgewidth=0.3)
            oi = min(range(len(y)), key=lambda i: y[i])
            ax.plot(xs[oi], y[oi], "*", color=c, ms=12, zorder=6,
                    markeredgecolor="k", markeredgewidth=0.3)
            ax.annotate("%.0f" % hs, xy=(list(sp)[-1], list(data[hs])[-1]),
                        xytext=(2.5, 0), textcoords="offset points",
                        fontsize=4.5, color=c, va="center", ha="left", clip_on=False)
        ax.set_xlabel("Graphene spreader thickness (mm)", fontsize=11)
        ax.set_ylabel("Chip temperature rise  \u0394T  (K)", fontsize=11)
        ax.set_xlim(left=-0.15, right=sp[-1] + 0.22)
        ax.set_title(title, fontsize=11)
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=6.5, ncol=2, loc="upper center")

    if smooth:
        subL = "(x=0 = t\u21920 limit: chip TIM + glue h=20000 kept \u2014 continuous)"
        subR = subL
    else:
        subL = "(\u25c6 x=0 = NO graphene: die\u2192TIM\u2192Al, glue removed \u2014 dotted = the jump)"
        subR = "(\u25c6 x=0 = NO graphene: gpu\u2192TIM\u2192Al, glue removed \u2014 dotted = the jump)"

    draw(axL, d12, z12, plt.cm.viridis, "o",
         "M12 low-power (Si die, 20 W)  \u2014  thermal_graphene_spreader.FCStd\n" + subL)
    draw(axR, d13, z13, plt.cm.plasma, "s",
         "M13 GPU (300 W)  \u2014  thermal_hypercard_gpu.FCStd\n" + subR)

    tag = "smooth (0 mm keeps the glue joint)" if smooth else "discontinuity (0 mm = graphene removed)"
    fig.suptitle("Chip \u0394T vs graphene spreader thickness \u2014 heatsink base 3\u201328 mm   \u2605 opt   \u2014   " + tag,
                 fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("saved", out_png)


def main():
    sp12, hs12, d12 = load_sweep(M12_JSON, "m12")
    sp13, hs13, d13 = load_sweep(M13_JSON, "m13")
    assert sp12 == sp13 and hs12 == hs13
    sp = sp12

    z12_single = load_zero1(M12_ZERO1, "m12_die_on_al")
    z13_single = load_zero1(M13_ZERO1, "m13_die_on_al")

    print("solving/reusing two-bond (smooth) 0 mm points ...")
    z12_two = {hs: m12_twobond(hs) for hs in hs12}
    z13_two = {hs: m13_twobond(hs) for hs in hs13}

    make_figure("smooth", sp, hs12, d12, d13, z12_two, z13_two,
                PLOTS / "m12_m13_combined_SMOOTH.png")
    make_figure("disc", sp, hs12, d12, d13, z12_single, z13_single,
                PLOTS / "m12_m13_combined_DISCONTINUITY.png")


if __name__ == "__main__":
    main()
