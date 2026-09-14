#!/usr/bin/env python3
"""Thermal-resistance stack-up for the Expansion5 (stiffener + TIM) model.

Two views of "the resistance through each material":

  (A) ANALYTICAL 1-D:  conduction  R = L / (k * A)
                       contact      R = 1 / (h_c * A)
                       convection   R = 1 / (h_film * A)
      using each layer's own footprint area A. This is the ideal
      resistance-network stack-up (no spreading penalty).

  (B) FE-EXTRACTED effective resistance: from the SOLVED temperature field
      of the normal case (h_top = 1200), take the die-column average
      temperature on the bottom and top plane of every material layer,
      dT_layer = T_bottom - T_top, and divide by the heat actually flowing
      through that leg (Q_up = top-film watts for layers ABOVE the die,
      Q_down = bottom-film watts for layers BELOW it). This automatically
      includes lateral spreading and the parallel steel-ring / bottom paths.

The two together show where the junction-to-ambient budget is really spent.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import solve_splitdies_powersweep as S          # noqa: E402
from solve_stack_case import MM                 # noqa: E402
import solve_pcb1_stiffener as ST               # noqa: E402

AMB = 25.0
HXY_MM, TZ_MM = 1.7, 0.24                        # converged C6 mesh
RUN = (HERE.parent / "ThermalSimExpansion5" / "thermal_runs" /
       "hconv_sweep" / "hsweep_T02_normal")
FRD = RUN / "hsweep_T02_normal.frd"
OUT = HERE.parent / "ThermalSimExpansion5" / "thermal_runs" / "resistance"


def area(region):
    x0, x1, y0, y1 = region
    return (x1 - x0) * (y1 - y0)


def regions_area(regions):
    return sum(area(r) for r in regions)


# ---------------------------------------------------------------------------
# (A) analytical resistance network
def analytical():
    A_pcb = area(ST.PCB1)
    A_sub = area(ST.SUBSTRATE)
    A_die = regions_area(ST.DIES)
    A_win = area(ST.WINDOW)
    A_ring = regions_area(ST.RING_FRAME)
    A_spr = area(ST.SPREADER)
    A_hs = area(ST.HEATSINK)

    L = 0.001
    rows = []
    # (name, kind, L_mm, k or h, A, area_label)
    rows.append(("die silicon (half, junction->top)", "cond",
                 0.425, ST.K_SILICON, A_die, "die"))
    rows.append(("TIM gap-fill (0.95 mm, over dies)", "cond",
                 0.95, ST.K_TIM, A_win, "window"))
    rows.append(("  [parallel] steel ring (1.4 mm)", "cond",
                 1.4, ST.K_STEEL, A_ring, "ring frame"))
    rows.append(("graphene spreader (through-z)", "cond",
                 1.5, ST.K_GRAPHENE_Z, A_spr, "spreader"))
    rows.append(("Al-6063 heat sink (through-z)", "cond",
                 3.0, ST.K_AL6063, A_hs, "heatsink"))
    rows.append(("ceramic substrate (down path)", "cond",
                 0.4, ST.K_CERAMIC, A_sub, "substrate"))
    rows.append(("PCB (through-z, down path)", "cond",
                 1.5, ST.K_PCB_Z, A_pcb, "pcb"))
    # contacts
    rows.append(("contact: die -> substrate", "cont", None, 10000.0, A_die, "die"))
    rows.append(("contact: substrate -> PCB", "cont", None, 20000.0, A_sub, "substrate"))
    rows.append(("contact: spreader -> heat sink", "cont", None, 20000.0, A_spr, "spreader"))
    # films
    rows.append(("convection: heat-sink top film", "film", None, 1200.0, A_hs, "heatsink"))
    rows.append(("convection: PCB bottom film", "film", None, 15.0, A_pcb, "pcb"))

    out = []
    for name, kind, Lmm, kv, A, alab in rows:
        if kind == "cond":
            R = (Lmm * L) / (kv * A)
            detail = "L=%.3f mm  k=%.1f  A=%.2e m^2" % (Lmm, kv, A)
        else:
            R = 1.0 / (kv * A)
            unit = "h_c" if kind == "cont" else "h_film"
            detail = "%s=%.0f  A=%.2e m^2" % (unit, kv, A)
        out.append(dict(name=name, kind=kind, R=R, detail=detail, A_label=alab))
    return out


# ---------------------------------------------------------------------------
# (B) FE-extracted per-material dT along the die column
def fe_extract():
    S.MAX_CELL = HXY_MM * MM
    case = ST.case_stiffener(ST.POWER_W, TZ_MM)
    mesh = ST.build_mesh(case)
    temps = ST.parse_frd_temps(FRD)          # node -> rise above ambient [K]
    if not temps:
        raise SystemExit("no temps parsed from %s" % FRD)

    nodes = mesh["nodes"]

    # per-layer bottom/top z from the sublayer table
    bounds = {}          # layer_name -> [zmin, zmax]
    order = []
    for (Lr, z0, z1) in mesh["sub"]:
        nm = Lr["name"]
        if nm not in bounds:
            bounds[nm] = [z0, z1]
            order.append((nm, Lr["kind"]))
        else:
            bounds[nm][0] = min(bounds[nm][0], z0)
            bounds[nm][1] = max(bounds[nm][1], z1)

    def col_avg(z, regions, ztol=1e-7):
        vals = [temps[n] for (n, x, y, zz) in nodes
                if abs(zz - z) < ztol and S._in_regions(x, y, regions)]
        return sum(vals) / len(vals) if vals else None

    # die-column reference: evaluate EVERY plane over the die footprint so the
    # profile is a single consistent vertical line directly over the dies
    # (the window/spreader/heatsink all contain the die footprint, so nodes
    # exist there at every z). This avoids mixing hot die-core with cool
    # window-edge TIM in the same average.
    DIE = ST.DIES
    WIN = [ST.WINDOW]

    # junction rise = hottest die node
    src = set()
    for key, meta in mesh["part_meta"].items():
        if meta.get("power"):
            for e in mesh["elems_by_part"][key]:
                src.update(e[1:])
    Tj_rise = max(temps[n] for n in src)

    res = json.loads((RUN / "result.json").read_text())
    Q_up = res["per_film_W"]["zmax"]
    Q_down = res["per_film_W"]["zmin"]

    # planes of interest (die column, ALL over the die footprint), bottom -> top
    planes = [
        ("PCB bottom", bounds["pcb"][0], DIE),
        ("PCB top / substrate base", bounds["pcb"][1], DIE),
        ("substrate top / die base", bounds["substrate"][1], DIE),
        ("die top (Z~2.75)", bounds["band_mid"][1], DIE),
        ("TIM top / graphene base (Z~3.7)", bounds["band_gap"][1], DIE),
        ("spreader top", bounds["spreader"][1], DIE),
        ("heat-sink top", bounds["heatsink"][1], DIE),
    ]
    plane_T = []
    for label, z, reg in planes:
        t = col_avg(z, reg)
        plane_T.append((label, z, t))

    return dict(Tj_rise=Tj_rise, Q_up=Q_up, Q_down=Q_down,
                plane_T=plane_T, bounds=bounds)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    A = analytical()
    fe = fe_extract()

    print("=" * 74)
    print("(A) ANALYTICAL 1-D RESISTANCE NETWORK   R = L/(kA)  or  1/(hA)")
    print("=" * 74)
    print("%-38s %10s   %s" % ("layer", "R [K/W]", "detail"))
    up_series, down_series = 0.0, 0.0
    for r in A:
        print("%-38s %10.4f   %s" % (r["name"], r["R"], r["detail"]))
    # dominant UP path (die->ambient via top), TIM branch (ignore ring parallel here)
    up_names = ["die silicon (half, junction->top)",
                "TIM gap-fill (0.95 mm, over dies)",
                "graphene spreader (through-z)",
                "contact: spreader -> heat sink",
                "Al-6063 heat sink (through-z)",
                "convection: heat-sink top film"]
    Rmap = {r["name"]: r["R"] for r in A}
    up_series = sum(Rmap[n] for n in up_names)
    # parallel ring||TIM correction for the gap span
    R_tim_gap = Rmap["TIM gap-fill (0.95 mm, over dies)"]
    R_ring = Rmap["  [parallel] steel ring (1.4 mm)"]
    R_par = 1.0 / (1.0 / R_tim_gap + 1.0 / R_ring)
    up_series_par = up_series - R_tim_gap + R_par
    down_names = ["die silicon (half, junction->top)",
                  "contact: die -> substrate",
                  "ceramic substrate (down path)",
                  "contact: substrate -> PCB",
                  "PCB (through-z, down path)",
                  "convection: PCB bottom film"]
    down_series = sum(Rmap[n] for n in down_names)

    print("-" * 74)
    print("UP path (TIM branch only)      R_up   = %.4f K/W" % up_series)
    print("UP path (TIM || steel ring)    R_up*  = %.4f K/W" % up_series_par)
    print("DOWN path (through PCB)         R_down = %.4f K/W" % down_series)
    R_net = 1.0 / (1.0 / up_series_par + 1.0 / down_series)
    print("Parallel up||down              R_net  = %.4f K/W" % R_net)
    print("Predicted Tj = %.1f + %.0f W * %.4f = %.2f C"
          % (AMB, ST.POWER_W, R_net, AMB + ST.POWER_W * R_net))

    print()
    print("=" * 74)
    print("(B) FE-EXTRACTED dT PER MATERIAL   (normal case, h_top=1200)")
    print("=" * 74)
    print("Junction rise Tj = %.2f K  ->  Tj = %.2f C" %
          (fe["Tj_rise"], AMB + fe["Tj_rise"]))
    print("Heat split: UP (top film) = %.1f W, DOWN (bottom film) = %.1f W"
          % (fe["Q_up"], fe["Q_down"]))
    print()
    pts = fe["plane_T"]
    print("%-32s %10s %10s" % ("plane (die column)", "z [mm]", "T [C]"))
    for label, z, t in pts:
        ts = "n/a" if t is None else "%.2f" % (AMB + t)
        print("%-32s %10.3f %10s" % (label, z / MM, ts))

    # per-material effective R from consecutive plane drops (up path above die)
    print()
    print("Effective per-material resistance (dT / Q through that leg):")
    Tmap = {label: t for label, z, t in pts}
    up_legs = [
        ("die silicon (junction peak -> die top)", "__JUNCTION__", "die top (Z~2.75)", fe["Q_up"]),
        ("bulk TIM gap-fill (die top -> 3.7)", "die top (Z~2.75)", "TIM top / graphene base (Z~3.7)", fe["Q_up"]),
        ("graphene spreader (3.7 -> top)", "TIM top / graphene base (Z~3.7)", "spreader top", fe["Q_up"]),
        ("heat sink + iface (spr top -> hs top)", "spreader top", "heat-sink top", fe["Q_up"]),
        ("top convection film (hs top -> amb)", "heat-sink top", None, fe["Q_up"]),
    ]
    leg_rows = []
    for name, a, b, Q in up_legs:
        Ta = fe["Tj_rise"] if a == "__JUNCTION__" else Tmap.get(a)
        Tb = 0.0 if b is None else Tmap.get(b)
        if Ta is None or Tb is None:
            continue
        dT = Ta - Tb
        Reff = dT / Q
        leg_rows.append((name, dT, Reff))
        print("  %-40s dT=%7.2f K   R_eff=%.4f K/W" % (name, dT, Reff))

    # write a compact JSON
    (OUT / "resistance_summary.json").write_text(json.dumps(dict(
        analytical={r["name"]: r["R"] for r in A},
        R_up=up_series, R_up_parallel=up_series_par,
        R_down=down_series, R_net=R_net,
        Tj_pred_C=AMB + ST.POWER_W * R_net,
        fe=dict(Tj_C=AMB + fe["Tj_rise"], Q_up=fe["Q_up"], Q_down=fe["Q_down"],
                planes=[(l, z / MM, None if t is None else AMB + t)
                        for l, z, t in pts],
                up_legs=[(n, dT, R) for n, dT, R in leg_rows]),
    ), indent=2))
    print("\nWROTE", OUT / "resistance_summary.json")
    make_plot(leg_rows, pts, fe)


def make_plot(leg_rows, pts, fe):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = [n for n, _, _ in leg_rows]
    Reff = [R for _, _, R in leg_rows]
    dTs = [d for _, d, _ in leg_rows]
    short = ["die Si", "bulk TIM", "graphene", "heatsink+iface", "top film"]
    colors = ["#7f8c8d", "#c0392b", "#2980b9", "#27ae60", "#e67e22"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4))

    y = range(len(short))
    ax1.barh(list(y), Reff, color=colors)
    ax1.set_yticks(list(y))
    ax1.set_yticklabels(short)
    ax1.invert_yaxis()
    ax1.set_xlabel("effective resistance  R = dT / Q_up   [K/W]")
    ax1.set_title("Junction->ambient resistance per material (FE, h=1200)")
    for i, (r, d) in enumerate(zip(Reff, dTs)):
        ax1.text(r + 0.002, i, "%.3f K/W  (dT %.1f K)" % (r, d),
                 va="center", fontsize=9)
    ax1.margins(x=0.28)
    ax1.grid(axis="x", alpha=0.3)

    # vertical temperature profile up the die column
    zs = [z / MM for _, z, _ in pts]
    Ts = [None if t is None else AMB + t for _, _, t in pts]
    ax2.plot(Ts, zs, "o-", color="#c0392b", lw=2, ms=6)
    ax2.axhline(2.75, ls=":", color="gray", lw=1)
    ax2.set_ylabel("height z  [mm]")
    ax2.set_xlabel("temperature  [degC]")
    ax2.set_title("Die-column vertical temperature profile @ 300 W")
    for (label, z, t), T in zip(pts, Ts):
        if T is not None:
            ax2.annotate(label.split(" (")[0], (T, z / MM),
                         textcoords="offset points", xytext=(6, 0),
                         fontsize=7.5, va="center")
    ax2.grid(True, alpha=0.3)

    fig.suptitle("Expansion5 thermal-resistance stack-up  (Tj=%.1f C, "
                 "Q_up=%.0f W / Q_down=%.0f W)"
                 % (AMB + fe["Tj_rise"], fe["Q_up"], fe["Q_down"]),
                 fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    out = OUT / "resistance_plot.png"
    fig.savefig(out, dpi=140)
    print("WROTE", out)


if __name__ == "__main__":
    main()
