#!/usr/bin/env python3
"""Re -> h -> fin-efficiency trade-off for the cage aluminium-6063 plate-fin
sink, built from ACTUAL Elmer CFD unit-cell solves (not textbook correlations).

Each point on this graph comes from a steady laminar Navier-Stokes + energy
solve of ONE cage fin pitch (fin + gap + tip clearance), with the full velocity
field resolved at every mesh node, a fixed 75 C wetted wall and 25 C inlet.  The
data live in:
    ThermalSimExpansion10/thermal_runs/cage_speed_sweep/speed_sweep_results.json
    ThermalSimExpansion10/thermal_runs/cage_speed_sweep/cage_cfd_extra_speeds.json
covering 4.5, 10, 20, 30, 40, 50 mph  (channel Re ~ 455 .. 5000).

From each solve we recover the ACTUAL surface convection coefficient
    h_surf = Q_pitch / (A_wet * dT_lm)
with Q_pitch the advected-enthalpy heat pickup (m_dot*cp*dT), A_wet the wetted
fin+base area per pitch, dT_lm the log-mean air-to-wall temperature difference.
The straight-fin efficiency then follows from the real h:
    eta = tanh(mLc)/(mLc),  m = sqrt(2 h_surf/(k_fin t)),  Lc = H + t/2.

Result: faster fan air is genuinely turbulent-regime by ~30 mph (Re>2300) and
buys more h, but the fin efficiency drops because the base is stripped of heat
faster than aluminium conduction can feed the tip.

NOTE: the CFD is steady LAMINAR, so the Re>2300 points (30 mph+) are a
CONSERVATIVE lower bound on h -- real turbulent mixing would raise h further and
push eta DOWN even more, i.e. the trend shown here is if anything understated.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SWEEP = ROOT / "ThermalSimExpansion10" / "thermal_runs" / "cage_speed_sweep"

# ---- cage aluminium-6063 plate-fin geometry (solve_expansion10_cage.py) -----
K_FIN = 201.0        # aluminium 6063 (K_CAGE = P.K_AL6063 in the cage solve)
FIN_T = 0.0005       # 0.5 mm
FIN_H = 0.01605      # 16.05 mm
FIN_L = 0.080        # 80 mm (flow length)
PITCH = 0.002        # 2.0 mm
GAP = PITCH - FIN_T  # 1.5 mm channel gap
LC = FIN_H + FIN_T / 2.0                   # corrected fin length
DH = 2.0 * GAP * FIN_H / (GAP + FIN_H)     # fin-channel hydraulic diameter

# ---- CFD boundary conditions (fin_density_sweep.py) -------------------------
DT_WALL = 50.0       # 75 C wall - 25 C inlet
T_WALL = 75.0
T_IN = 25.0
N_FINS = 47
RE_TRANS = 2300.0    # duct laminar -> turbulent transition


def wetted_area_per_pitch():
    """A_wet per fin pitch [m2]: read from a CFD scalars.dat (BC5 'area'),
    fall back to the geometric value if unavailable."""
    for tag in ("cage_anchor400LFM", "cage_10mph"):
        f = SWEEP / "cfd" / tag / "scalars.dat"
        if f.exists():
            for ln in f.read_text().splitlines():
                p = ln.split()
                if len(p) >= 4:
                    try:
                        return float(p[3])            # col 4 = area over BC5
                    except ValueError:
                        pass
    # geometric fallback: 2 fin sides + tip + exposed base per pitch
    return (2 * FIN_H + FIN_T + GAP) * FIN_L


def fin_efficiency(h):
    m = math.sqrt(2.0 * h / (K_FIN * FIN_T))
    return math.tanh(m * LC) / (m * LC)


def load_cfd_points():
    """Return sorted list of dicts: Re, h_surf, eta, h_top, label, mph."""
    A_wet = wetted_area_per_pitch()
    pts = {}

    def add(label, mph, Re, G_eff, dT_air, h_top):
        Q = G_eff * DT_WALL / N_FINS                 # enthalpy heat per pitch [W]
        # log-mean air->wall dT (inlet 25C -> outlet, against 75C wall)
        dT_lm = dT_air / math.log((T_WALL - T_IN) / (T_WALL - T_IN - dT_air))
        h_surf = Q / (A_wet * dT_lm)
        pts[label] = dict(label=label, mph=mph, Re=Re, h_surf=h_surf,
                          eta=fin_efficiency(h_surf), h_top=h_top, Q_pitch=Q,
                          dT_lm=dT_lm, dT_air=dT_air)

    main_f = SWEEP / "speed_sweep_results.json"
    if main_f.exists():
        for x in json.loads(main_f.read_text()):
            c = x["cage_cfd"]
            add(x["label"], x["mph"], x["Re_channel"]["cage"], c["G_eff"],
                c["air_warming_K"], c["h_top"])

    extra_f = SWEEP / "cage_cfd_extra_speeds.json"
    if extra_f.exists():
        for x in json.loads(extra_f.read_text()):
            add(x["label"], x["mph"], x["Re_cage"], x["G_eff"],
                x["air_warming_K"], x["h_top"])

    return sorted(pts.values(), key=lambda p: p["Re"]), A_wet


def main():
    pts, A_wet = load_cfd_points()
    Re = np.array([p["Re"] for p in pts])
    h = np.array([p["h_surf"] for p in pts])
    eta = np.array([p["eta"] for p in pts])

    # power-law fit h_surf = a*Re^b THROUGH the CFD points (for a guide curve)
    b, loga = np.polyfit(np.log(Re), np.log(h), 1)
    a = math.exp(loga)
    Re_fit = np.logspace(math.log10(Re.min() * 0.9),
                         math.log10(Re.max() * 1.08), 400)
    h_fit = a * Re_fit ** b
    eta_fit = np.array([fin_efficiency(hi) for hi in h_fit])

    fig, ax_h = plt.subplots(figsize=(10.6, 6.4))
    ax_e = ax_h.twinx()
    h_lim = h.max() * 1.18

    # transition band
    ax_h.axvspan(RE_TRANS, Re.max() * 1.08, color="0.88", alpha=0.6, zorder=0)
    ax_h.axvline(RE_TRANS, color="0.45", ls="--", lw=1.2, zorder=1)
    ax_h.text(RE_TRANS * 1.03, h_lim * 0.30,
              "laminar $\\rightarrow$ turbulent\n(Re$_{D_h}\\approx$ 2300)",
              va="top", ha="left", fontsize=9, color="0.3")

    # guide fits
    ax_h.plot(Re_fit, h_fit, color="#c0392b", lw=1.6, alpha=0.5,
              label="h $\\propto$ Re$^{%.2f}$ (fit to CFD)" % b)
    ax_e.plot(Re_fit, eta_fit, color="#2471a3", lw=1.6, alpha=0.5)

    # ACTUAL CFD points
    lh, = ax_h.plot(Re, h, "o", color="#c0392b", ms=9, mec="k", mew=0.6,
                    zorder=6, label="CFD surface $h$  (W/m$^2$K)")
    le, = ax_e.plot(Re, eta, "s", color="#2471a3", ms=9, mec="k", mew=0.6,
                    zorder=6, label="CFD fin efficiency  $\\eta$")

    stagger = {Re[2], Re[4]}
    for p in pts:
        lbl = "4.5 mph\n(400 LFM)" if p["label"].startswith("anchor") \
            else p["label"].replace("mph", " mph")
        dy = -30 if p["Re"] in stagger else 12
        ax_h.annotate(lbl, (p["Re"], p["h_surf"]), textcoords="offset points",
                      xytext=(0, dy), ha="center", fontsize=8, color="0.2")

    ax_h.set_xlabel("channel Reynolds number  Re$_{D_h}$  (log scale)",
                    fontsize=11)
    ax_h.set_ylabel("surface film coefficient  h  (W/m$^2$K)",
                    color="#c0392b", fontsize=11)
    ax_e.set_ylabel("fin efficiency  $\\eta = \\tanh(mL_c)/mL_c$",
                    color="#2471a3", fontsize=11)
    ax_h.tick_params(axis="y", colors="#c0392b")
    ax_e.tick_params(axis="y", colors="#2471a3")
    ax_h.set_xscale("log")
    ax_h.set_xlim(Re.min() * 0.85, Re.max() * 1.12)
    ax_h.set_xticks([500, 1000, 2000, 3000, 4000, 5000])
    ax_h.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax_h.set_ylim(0, h_lim)
    ax_e.set_ylim(0.60, 0.92)
    ax_h.grid(True, which="both", alpha=0.25)

    ax_h.set_title(
        "Cage Al-6063 plate-fin sink (ACTUAL Elmer CFD): higher Re raises h, "
        "lowers fin efficiency\n"
        "6 unit-cell NS+energy solves, 4.5-50 mph; "
        "t=0.5 mm, H=16.05 mm, pitch=2.0 mm, $D_h$=%.2f mm, k=201 W/mK"
        % (DH * 1e3),
        fontsize=10.5)
    ax_h.legend(handles=[lh, le], loc="center left", framealpha=0.95,
                fontsize=9.5)

    fig.tight_layout()
    out = SWEEP / "re_h_efficiency.png"
    fig.savefig(out, dpi=150)
    print("wrote", out)

    # console table
    print("\n  Wetted area per pitch A_wet = %.4e m2   (h fit: h=%.2f*Re^%.3f)"
          % (A_wet, a, b))
    print("\n  %-12s %6s %8s %9s %8s  %s" %
          ("case", "Re", "h_top", "h_surf", "eta", "regime"))
    for p in pts:
        print("  %-12s %6.0f %8.1f %9.1f %8.3f  %s" %
              (p["label"], p["Re"], p["h_top"], p["h_surf"], p["eta"],
               "laminar" if p["Re"] < RE_TRANS else "turbulent (lam. model)"))


if __name__ == "__main__":
    main()
