#!/usr/bin/env python3
"""Calibrated air-side conductance model for a plate-fin heat sink in forced air.

The CalculiX solid model (solve_gpu_fpga_dualchip.py) needs ONE number for the
top boundary: an effective film coefficient ``h_top_equiv`` (W/m2K) referenced to
the base-top area, that reproduces the real finned-array + airflow behaviour.

We do NOT re-invent CFD.  Instead we use the classic effectiveness-NTU picture of
a finned duct and CALIBRATE its one free parameter to the converged Elmer air-CFD
already in the repo (ThermalSimExpansion8/elmer_runs/finned_5mph):

    50 Al fins, 0.8 mm thick, 0.8 mm gap, 30 mm tall, 210 mm long, on the
    210x80 mm base, 5 mph (2.2352 m/s) air, duct height 60 mm:
        Q = 286.3 W at wall-to-inlet dT = 50 K
        -> G_eff = Q/dT = 5.726 W/K,  h_top_equiv = G_eff/A_top = 341 W/m2K
        -> airflow ceiling Qmax = 628.8 W  (ceiling fraction 0.455)

Physics captured, all anchored to that point:
  * Airflow heat-capacity rate  C  = rho*U*A_front*cp   (A_front = W * duct_H).
    This is the HARD ceiling: G_eff < C always (you cannot reject more than the
    air can carry away).  C scales linearly with U and frontal area.
  * Intrinsic wall conductance  UA = h_ch * eta_fin * A_wet.
      - h_ch  developing-laminar channel h, h_ch = h_ch0*(U/U0)^0.5*(g0/g)^0.5
      - eta_fin = tanh(mH)/(mH),  m = sqrt(2 h_ch/(k_fin*t))   (fin efficiency)
      - A_wet = N * 2 * H * L   (two faces per fin)
  * Effectiveness  eps = 1 - exp(-UA/C);  G_eff = eps * C.
  * h_top_equiv = G_eff / (L * W).

Calibration solves for h_ch0 so the model reproduces G_eff = 5.726 W/K at the
reference geometry and 2.2352 m/s.  Everything else is standard textbook scaling.

Run:  .venv/bin/python scripts/finned_h_model.py            # calib + 1000 fpm sweep
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict

# ---- air properties (match the Elmer CFD material card) --------------------
RHO = 1.164        # kg/m3
CP = 1007.0        # J/kgK
K_AIR = 0.0265     # W/mK
MU = 1.9e-5        # Pa.s
K_AL = 201.0       # W/mK  fin conductivity (Al 6063); use 390 for copper fins

FPM_TO_MS = 0.3048 / 60.0    # 1 ft/min -> m/s   (1000 fpm = 5.08 m/s)

# ---- reference anchor point (Elmer finned_5mph, converged) -----------------
U0 = 2.2352        # m/s  (5 mph)
W0 = 0.080         # base width (span across fins)
H0 = 0.030         # fin height
L0 = 0.210         # base / fin length along flow
T0 = 0.0008        # fin thickness
G0 = 0.0008        # channel gap
BASE_T0 = 0.027    # base block height
CLR0 = 0.003       # fin-tip -> ceiling clearance
DUCTH0 = BASE_T0 + H0 + CLR0    # 0.060 m  (frontal air column height, CFD conv.)
G_EFF_REF = 5.7263             # W/K  (Q/dT from the CFD)


def _n_fins(W, pitch):
    return max(1, int(math.floor(W / pitch + 1e-9)))


def _a_wet(W, H, L, pitch):
    return _n_fins(W, pitch) * 2.0 * H * L


def _calibrate_h_ch0():
    """Back out the local channel h at the reference point from the CFD G_eff."""
    a_front0 = W0 * DUCTH0
    c0 = RHO * U0 * a_front0 * CP
    # invert G_eff = C*(1-exp(-UA/C)) for UA
    frac = G_EFF_REF / c0
    if not 0.0 < frac < 1.0:
        raise ValueError("reference G_eff exceeds airflow ceiling")
    ua0 = -c0 * math.log(1.0 - frac)
    a_wet0 = _a_wet(W0, H0, L0, T0 + G0)
    # UA0 = h_ch0 * eta0 * A_wet0 ; eta0 depends on h_ch0 -> fixed-point solve
    h = ua0 / a_wet0
    for _ in range(60):
        m = math.sqrt(2.0 * h / (K_AL * T0))
        eta = math.tanh(m * H0) / (m * H0)
        h = ua0 / (eta * a_wet0)
    return h, c0, ua0


H_CH0, C0_REF, UA0_REF = _calibrate_h_ch0()


@dataclass
class FinResult:
    U_ms: float
    W_m: float
    fin_H_m: float
    L_m: float
    pitch_m: float
    fin_t_m: float
    k_fin: float
    base_t_m: float
    n_fins: int
    Dh_m: float
    Re_Dh: float
    h_channel: float
    fin_eff: float
    A_wet_m2: float
    A_front_m2: float
    A_top_m2: float
    C_WperK: float          # airflow heat-capacity ceiling rate
    UA_WperK: float         # intrinsic wall conductance
    NTU: float
    effectiveness: float
    G_eff_WperK: float      # effective base-to-inlet conductance
    h_top_equiv: float      # W/m2K referenced to base top
    ceiling_frac_at_337W: float
    film_dT_at_337W: float  # base-to-air drop rejecting 337 W through the top
    warnings: list


def finned(U, W, fin_H, L=0.210, pitch=0.0016, fin_t=0.0008, k_fin=K_AL,
           base_t=0.008, clearance=0.005):
    warn = []
    gap = pitch - fin_t
    if gap <= 0:
        raise ValueError("fin thicker than pitch")
    if gap < 5e-4:
        warn.append("gap %.2f mm < 0.5 mm: manufacturability/fouling risk" % (gap * 1e3))
    if fin_t < 4e-4:
        warn.append("fin %.2f mm < 0.4 mm: fragile / low efficiency" % (fin_t * 1e3))

    duct_H = base_t + fin_H + clearance
    a_front = W * duct_H
    C = RHO * U * a_front * CP

    Dh = 2.0 * gap                                   # wide parallel-plate channel
    Re = RHO * U * Dh / MU
    if Re > 2300:
        warn.append("Re_Dh=%.0f turbulent: laminar h-scaling underestimates h" % Re)

    # developing-laminar channel h, anchored at (U0, g0); ~U^0.5, ~gap^-0.5
    h_ch = H_CH0 * math.sqrt(U / U0) * math.sqrt(G0 / gap)

    m = math.sqrt(2.0 * h_ch / (k_fin * fin_t))
    eta = math.tanh(m * fin_H) / (m * fin_H)

    a_wet = _a_wet(W, fin_H, L, pitch)
    UA = h_ch * eta * a_wet
    NTU = UA / C
    eps = 1.0 - math.exp(-NTU)
    G_eff = eps * C

    a_top = L * W
    h_top = G_eff / a_top

    q_top = 337.0
    ceil_frac = q_top / (C * (q_top / G_eff)) if G_eff else 1.0  # = G_eff/C = eps
    film_dT = q_top / G_eff

    return FinResult(
        U_ms=U, W_m=W, fin_H_m=fin_H, L_m=L, pitch_m=pitch, fin_t_m=fin_t,
        k_fin=k_fin, base_t_m=base_t, n_fins=_n_fins(W, pitch), Dh_m=Dh, Re_Dh=Re,
        h_channel=h_ch, fin_eff=eta, A_wet_m2=a_wet, A_front_m2=a_front,
        A_top_m2=a_top, C_WperK=C, UA_WperK=UA, NTU=NTU, effectiveness=eps,
        G_eff_WperK=G_eff, h_top_equiv=h_top, ceiling_frac_at_337W=eps,
        film_dT_at_337W=film_dT, warnings=warn)


def _check_calibration():
    r = finned(U0, W0, H0, L=L0, pitch=T0 + G0, fin_t=T0, base_t=BASE_T0,
               clearance=CLR0)
    err = abs(r.G_eff_WperK - G_EFF_REF) / G_EFF_REF
    return r, err


def main():
    print("=== calibration ===")
    print("h_ch0 = %.3f W/m2K, C0 = %.3f W/K, UA0 = %.3f W/K" %
          (H_CH0, C0_REF, UA0_REF))
    r, err = _check_calibration()
    print("reproduce anchor: G_eff = %.4f W/K (target %.4f), h_top=%.1f, err=%.2e"
          % (r.G_eff_WperK, G_EFF_REF, r.h_top_equiv, err))
    assert err < 1e-6, "calibration failed to reproduce the CFD anchor"

    U = 1000.0 * FPM_TO_MS
    print("\n=== 1000 ft/min = %.3f m/s : fin-array sweep ===" % U)
    print("base L=210 mm, copper fins k=390, pitch/height/span sweep")
    print("%-26s %5s %5s %6s %6s %7s %7s %7s" %
          ("design", "Nfin", "eta", "C", "Geff", "h_top", "eps", "filmdT"))
    designs = []
    for W in (0.080, 0.110):
        for H in (0.030, 0.040):
            for pitch in (0.0016, 0.0012):
                r = finned(U, W, H, L=0.210, pitch=pitch, fin_t=pitch / 2.0,
                           k_fin=390.0, base_t=0.006, clearance=0.004)
                tag = "W%dmm H%dmm p%.1f" % (W * 1e3, H * 1e3, pitch * 1e3)
                designs.append((tag, r))
                print("%-26s %5d %5.2f %6.1f %6.2f %7.0f %7.2f %7.1f" %
                      (tag, r.n_fins, r.fin_eff, r.C_WperK, r.G_eff_WperK,
                       r.h_top_equiv, r.effectiveness, r.film_dT_at_337W))
    return designs


if __name__ == "__main__":
    main()
