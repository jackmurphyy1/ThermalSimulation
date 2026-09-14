#!/usr/bin/env python3
"""Main-heatsink convective conductance vs fin FILL FACTOR at 1200 LFM.

Fill factor  phi = N * FIN_T / W_base      (FIN_T = 0.40 mm, W_base = 115 mm)

Merges the original density sweep (fill 16-44.5%) with the high-fill extension
(fill 50-90%, DIRECT/UMFPACK solver) and the rigorously-meshable solid-block
limit (fill -> ~100%).  Points with air gaps below the ~0.1 mm continuum-mesh
floor are flagged as under-resolved.
"""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path("/Users/jackmurphy/Desktop/FreeCAD/ThermalSimulation")
RUN  = ROOT / "ThermalSimExpansion11/thermal_runs/fin_density_highfill_1200lfm"
ORIG = ROOT / "ThermalSimExpansion11/thermal_runs/fin_density_sweep_1200lfm/fin_density_summary.json"

FIN_T = 0.40e-3
W     = 0.115
fill  = lambda N: N * FIN_T / W * 100.0

# --- gather data ------------------------------------------------------------
orig = json.load(open(ORIG))
pts = [(fill(r["n_fins"]), r["G_eff"], r["gap_mm"], r["n_fins"]) for r in orig]

hi = json.load(open(RUN / "fin_density_highfill.json"))
for r in hi:
    pts.append((r["fill_factor"] * 100.0, r["G_eff"], r["gap_mm"], r["n_fins"]))

pts.sort()
# reliable = gap >= 0.11 mm (>= ~4 cells across the channel, monotonic branch)
GAP_FLOOR = 0.11
rel  = [p for p in pts if p[2] >= GAP_FLOOR]
unre = [p for p in pts if p[2] <  GAP_FLOOR]

solid = json.load(open(RUN / "solid_limit.json"))
G_solid = solid["G_eff"]
FILL_SOLID = 99.0                      # ~4 um gaps: physically the solid block

peak = max(rel, key=lambda p: p[1])    # (fill, G, gap, N)

# --- plot -------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(10.5, 6.4))

rx = [p[0] for p in rel]; ry = [p[1] for p in rel]
ax.plot(rx, ry, "-o", color="#1f5fbf", lw=2.2, ms=6.5, zorder=5,
        label="CFD (resolved, gap \u2265 0.11 mm)")

# peak marker
ax.plot(peak[0], peak[1], "o", ms=13, mfc="none", mec="#c81e1e", mew=2.4, zorder=7,
        label="peak  %.1f W/K  @  %.0f%% fill  (%d fins)" % (peak[1], peak[0], peak[3]))

# under-resolved transition (hollow, faint)
ux = [p[0] for p in unre]; uy = [p[1] for p in unre]
ax.plot(ux, uy, "o", ms=6.5, mfc="none", mec="#9a9a9a", mew=1.4, zorder=4,
        label="CFD under-resolved (gap < 0.1 mm)")

# solid-block / bypass limit
ax.plot(FILL_SOLID, G_solid, "*", ms=20, color="#0a8f3c", mec="#065c26",
        mew=1.2, zorder=8,
        label="solid-block limit  %.1f W/K  @  99%% fill" % G_solid)

# dashed connector across the unresolvable region: last reliable -> solid limit
last = rel[-1]
ax.plot([last[0], FILL_SOLID], [last[1], G_solid], "--", color="#8a8a8a",
        lw=1.6, zorder=3)

# shade the CFD-unresolvable band
ax.axvspan(fill_min_unres := last[0], FILL_SOLID, color="#f0f0f0", zorder=0)
ax.text(0.5 * (last[0] + FILL_SOLID), 3.2, "sub-0.1 mm gaps\n(CFD-unresolvable)",
        ha="center", va="bottom", fontsize=8.5, color="#8a8a8a", style="italic")

ax.set_xlabel("Fin fill factor   \u03c6 = N\u00b7t / W    (t = 0.40 mm,  W = 115 mm)   [%]",
              fontsize=11.5)
ax.set_ylabel("Effective convective conductance  $G_{eff}$   [W/K]", fontsize=11.5)
ax.set_title("Main heatsink \u2014 cooling conductance vs fin fill factor  (1200 LFM, 6.10 m/s)",
             fontsize=13, pad=12)
ax.set_xlim(0, 102)
ax.set_ylim(0, 26)
ax.grid(True, alpha=0.3)
ax.legend(loc="lower center", fontsize=9.5, framealpha=0.92, ncol=1)

# secondary axis: fin count
def f2N(f): return f / 100.0 * W / FIN_T
def N2f(N): return N * FIN_T / W * 100.0
sec = ax.secondary_xaxis("top", functions=(f2N, N2f))
sec.set_xlabel("number of fins  N", fontsize=10)

fig.tight_layout()
out = RUN / "fin_density_vs_fillfactor_1200lfm.png"
fig.savefig(out, dpi=150)
print("wrote", out)
print("peak  : %.2f W/K @ %.1f%% fill (%d fins)" % (peak[1], peak[0], peak[3]))
print("solid : %.2f W/K @ ~99%% fill" % G_solid)
