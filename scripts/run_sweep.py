"""Generate + solve the power-sweep decks for a convection case.

For each Q in the sweep, copy the base thermal.inp scaling ONLY the 8 die DFLUX
qvol values by Q/300 (base deck is 300 W), then run ccx. Keeps every inp/frd/log
under runs/<case>/sweep/Q<Q>/.

Usage:
    .venv/bin/python scripts/run_sweep.py runs/<case>/case/thermal.inp \
        --sweep 275,300,325,350,375 --base 300
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from thermal_sim import solver  # noqa: E402

DFLUX_RE = re.compile(r"^(E_die_\d+,BF,)([0-9.eE+-]+)\s*$")


def make_deck(base_inp: Path, out_inp: Path, scale: float):
    out_inp.parent.mkdir(parents=True, exist_ok=True)
    n_scaled = 0
    with open(base_inp) as fin, open(out_inp, "w") as fout:
        in_dflux = False
        for line in fin:
            s = line.strip()
            if s.upper().startswith("*DFLUX"):
                in_dflux = True
                fout.write(line)
                continue
            if in_dflux:
                m = DFLUX_RE.match(s)
                if m:
                    val = float(m.group(2)) * scale
                    fout.write(f"{m.group(1)}{val:.10f}\n")
                    n_scaled += 1
                    in_dflux = False
                    continue
                in_dflux = False
            fout.write(line)
    return n_scaled


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base_inp", type=Path)
    ap.add_argument("--sweep", default="275,300,325,350,375")
    ap.add_argument("--base", type=float, default=300.0)
    ap.add_argument("--timeout", type=float, default=5400.0)
    args = ap.parse_args()

    base_inp = args.base_inp
    case_root = base_inp.parent.parent  # runs/<case>
    sweep_root = case_root / "sweep"
    qs = [float(x) for x in args.sweep.split(",")]

    for q in qs:
        scale = q / args.base
        qdir = sweep_root / f"Q{int(q)}"
        out_inp = qdir / "thermal.inp"
        n = make_deck(base_inp, out_inp, scale)
        assert n == 8, f"expected 8 DFLUX lines scaled, got {n}"
        print(f"[Q={q:g}] scale={scale:.10f} deck -> {out_inp}", flush=True)
        res = solver.run_ccx(inp_path=out_inp, timeout_s=args.timeout)
        print(f"[Q={q:g}] ok={res.ok} rc={res.returncode} t={res.runtime_s:.1f}s "
              f"converged={res.converged} frd={res.frd_path}", flush=True)
        if not res.ok:
            for e in res.errors:
                print("  ERROR:", e, file=sys.stderr)
            sys.exit(2)


if __name__ == "__main__":
    main()
