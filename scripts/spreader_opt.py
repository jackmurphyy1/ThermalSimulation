#!/usr/bin/env python3
"""Parametric steady-state FE study of an anisotropic graphite heat spreader.

Geometry (structured C3D8 hex mesh, SI units = metres):

        concentrated chip flux  Q  over Ls x Ls  (top face)
        ┌───────────────────────────────────┐  z = t_hs + t_g
        │        graphite spreader          │  orthotropic  kxy , kz
        ├───────────────────────────────────┤  z = t_hs
        │        aluminium heatsink         │  isotropic    k_hs
        └───────────────────────────────────┘  z = 0
        convection h to ambient over the whole bottom face (L x L)

Heat enters as a surface flux on a small central Ls x Ls patch on the TOP of
the graphite, spreads laterally (kxy) while paying a through-plane penalty (kz),
passes into the heatsink and leaves through back-face convection over the full
L x L area.  With a concentrated source and a THIN heatsink the graphite is the
dominant spreader, so there is an optimal thickness: too thin -> heat has not
spread; too thick -> the low kz adds series resistance.

All quantities SI: length m, k W/mK, h W/m2K, flux W/m2, power W, T in degC
(ambient = 0 so nodal T == temperature rise).

CLI: emits one CSV result row for a single parameter set.
"""
import argparse
import os
import subprocess
import sys

CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"


def build_deck(p):
    """Return (deck_text, meta) for parameter dict p."""
    L = p["L"]; N = p["N"]
    t_hs = p["t_hs"]; nz_hs = p["nz_hs"]
    t_g = p["t_g"]; nz_g = p["nz_g"]
    dx = L / N

    # z-levels (bottom heatsink -> top graphite)
    zlev = [0.0]
    for k in range(nz_hs):
        zlev.append(t_hs * (k + 1) / nz_hs)
    for k in range(nz_g):
        zlev.append(t_hs + t_g * (k + 1) / nz_g)
    nz = len(zlev) - 1  # total element layers

    def nid(i, j, k):
        return 1 + i + j * (N + 1) + k * (N + 1) * (N + 1)

    def eid(i, j, k):
        return 1 + i + j * N + k * N * N

    # nodes
    node_lines = []
    for k in range(nz + 1):
        z = zlev[k]
        for j in range(N + 1):
            y = j * dx
            for i in range(N + 1):
                node_lines.append(f"{nid(i,j,k)}, {i*dx:.8g}, {y:.8g}, {z:.8g}")

    # elements + material split
    el_lines = []
    hs_ids = []
    gr_ids = []
    for k in range(nz):
        is_gr = k >= nz_hs
        for j in range(N):
            for i in range(N):
                e = eid(i, j, k)
                c = (nid(i, j, k), nid(i+1, j, k), nid(i+1, j+1, k), nid(i, j+1, k),
                     nid(i, j, k+1), nid(i+1, j, k+1), nid(i+1, j+1, k+1), nid(i, j+1, k+1))
                el_lines.append(f"{e}, " + ", ".join(str(x) for x in c))
                (gr_ids if is_gr else hs_ids).append(e)

    # chip footprint: central Ls x Ls on the TOP face (k = nz-1, face S2)
    nchip = max(1, round(p["Ls"] / dx))
    lo = (N - nchip) // 2
    hi = lo + nchip
    chip_area = (nchip * dx) ** 2
    qflux = p["Q"] / chip_area                      # W/m2 into top face
    ktop = nz - 1
    dflux_lines = []
    for j in range(lo, hi):
        for i in range(lo, hi):
            dflux_lines.append(f"{eid(i,j,ktop)}, S2, {qflux:.8g}")

    # convection: bottom face (k=0, face S1) over whole area
    film_lines = []
    for j in range(N):
        for i in range(N):
            film_lines.append(f"{eid(i,j,0)}, F1, {p['Tamb']:.8g}, {p['h']:.8g}")

    out = []
    out.append("** parametric graphite-spreader study (SI, metres)")
    out.append("*NODE, NSET=Nall")
    out.extend(node_lines)
    out.append("*ELEMENT, TYPE=C3D8, ELSET=Eall")
    out.extend(el_lines)
    out.append("*ELSET, ELSET=EHS")
    out.extend(",".join(map(str, hs_ids[i:i+8])) for i in range(0, len(hs_ids), 8))
    if gr_ids:
        out.append("*ELSET, ELSET=EGR")
        out.extend(",".join(map(str, gr_ids[i:i+8])) for i in range(0, len(gr_ids), 8))
    out.append("*MATERIAL, NAME=alu")
    out.append("*CONDUCTIVITY")
    out.append(f"{p['k_hs']:.8g}")
    out.append("*SOLID SECTION, ELSET=EHS, MATERIAL=alu")
    if gr_ids:
        out.append("*MATERIAL, NAME=graphite")
        out.append("*CONDUCTIVITY, TYPE=ORTHO")
        out.append(f"{p['kxy']:.8g},{p['kxy']:.8g},{p['kz']:.8g}")
        out.append("*SOLID SECTION, ELSET=EGR, MATERIAL=graphite")
    out.append("*INITIAL CONDITIONS, TYPE=TEMPERATURE")
    out.append(f"Nall, {p['Tamb']:.8g}")
    out.append("*STEP")
    out.append("*HEAT TRANSFER, STEADY STATE")
    out.append("*DFLUX")
    out.extend(dflux_lines)
    out.append("*FILM")
    out.extend(film_lines)
    out.append("*NODE FILE")
    out.append("NT")
    out.append("*END STEP")

    meta = dict(nz=nz, dx=dx, nchip=nchip, chip_area=chip_area, qflux=qflux,
                film_face_area=dx * dx, N=N, nid=nid, eid=eid, zlev=zlev)
    return "\n".join(out) + "\n", meta


def parse_frd_temps(frd):
    T = {}
    with open(frd) as fh:
        intmp = False
        for ln in fh:
            s = ln.rstrip("\n")
            if s.startswith(" -4") and "NDTEMP" in s:
                intmp = True; continue
            if intmp:
                if s.startswith(" -3"):
                    intmp = False; continue
                if s.startswith(" -1"):
                    T[int(s[3:13])] = float(s[13:25])
    return T


def solve(p, workdir):
    os.makedirs(workdir, exist_ok=True)
    deck, meta = build_deck(p)
    with open(os.path.join(workdir, "case.inp"), "w") as fh:
        fh.write(deck)
    env = dict(os.environ, OMP_NUM_THREADS=str(p.get("threads", 4)))
    r = subprocess.run([CCX, "-i", "case"], cwd=workdir, env=env,
                       capture_output=True, text=True)
    frd = os.path.join(workdir, "case.frd")
    if not os.path.exists(frd) or os.path.getsize(frd) == 0:
        return {"ok": False, "err": r.stdout[-500:] + r.stderr[-500:]}
    T = parse_frd_temps(frd)
    if not T:
        return {"ok": False, "err": "no temps in frd"}
    Tmax = max(T.values())
    Tmin = min(T.values())
    # energy balance: convective loss over bottom faces
    N = meta["N"]; nid = meta["nid"]; A = meta["film_face_area"]
    Qout = 0.0
    for j in range(N):
        for i in range(N):
            ns = [nid(i, j, 0), nid(i+1, j, 0), nid(i+1, j+1, 0), nid(i, j+1, 0)]
            tavg = sum(T[n] for n in ns) / 4.0
            Qout += p["h"] * A * (tavg - p["Tamb"])
    return {"ok": True, "Tmax": Tmax, "Tmin": Tmin, "Qin": p["Q"],
            "Qout": Qout, "nz": meta["nz"], "nchip": meta["nchip"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--L", type=float, default=0.050)      # m
    ap.add_argument("--Ls", type=float, default=0.005)     # chip side m
    ap.add_argument("--t_hs", type=float, default=0.002)   # heatsink thickness m
    ap.add_argument("--t_g", type=float, default=0.0002)   # graphite thickness m
    ap.add_argument("--N", type=int, default=40)
    ap.add_argument("--nz_hs", type=int, default=3)
    ap.add_argument("--nz_g", type=int, default=4)
    ap.add_argument("--kxy", type=float, default=1500.0)
    ap.add_argument("--kz", type=float, default=10.0)
    ap.add_argument("--k_hs", type=float, default=237.0)
    ap.add_argument("--h", type=float, default=2000.0)
    ap.add_argument("--Q", type=float, default=30.0)
    ap.add_argument("--Tamb", type=float, default=0.0)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--workdir", default="/tmp/spr/case")
    ap.add_argument("--tag", default="")
    ap.add_argument("--csv", default="")
    args = ap.parse_args()
    p = dict(L=args.L, Ls=args.Ls, t_hs=args.t_hs, t_g=args.t_g, N=args.N,
             nz_hs=args.nz_hs, nz_g=(0 if args.t_g <= 0 else args.nz_g),
             kxy=args.kxy, kz=args.kz, k_hs=args.k_hs, h=args.h, Q=args.Q,
             Tamb=args.Tamb, threads=args.threads)
    res = solve(p, args.workdir)
    if not res["ok"]:
        print("FAIL:", res["err"], file=sys.stderr); sys.exit(1)
    row = (f"{args.tag},{args.L*1000:.3f},{args.Ls*1000:.3f},{args.t_hs*1000:.3f},"
           f"{args.t_g*1000:.4f},{args.kxy:.0f},{args.kz:.1f},{args.k_hs:.0f},"
           f"{args.h:.0f},{args.Q:.2f},{res['Tmax']:.4f},{res['Tmin']:.4f},"
           f"{res['Qin']:.4f},{res['Qout']:.4f}")
    print(row)
    if args.csv:
        newfile = not os.path.exists(args.csv)
        with open(args.csv, "a") as fh:
            if newfile:
                fh.write("tag,L_mm,Ls_mm,t_hs_mm,t_g_mm,kxy,kz,k_hs,h,Q,"
                         "Tmax,Tmin,Qin,Qout\n")
            fh.write(row + "\n")


if __name__ == "__main__":
    main()
