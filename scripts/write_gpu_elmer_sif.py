"""Write a steady-state Heat Equation SIF for the GPU stack, matching an Elmer
mesh produced by ElmerGrid (reads mesh.names so body/boundary IDs always match).

Physics:
* one Body/Material per material group (isotropic k, or an orthotropic tensor
  for the pyrolytic graphite sheet),
* a volumetric heat source P/V on the chosen heat region (silicon), realised as
  Density = 1 so Elmer's "Heat Source" (W/kg * Density) is numerically W/m^3,
* a convection (Robin) BC h*(T - T_amb) on the block_top boundary -- the sole
  heat sink (matches the h3500 configs: convective ground, no Dirichlet).

Outputs a VTU (ResultOutputSolver) and min/max Temperature (SaveScalars).
All quantities SI; mesh coordinates are already in metres.
"""

import argparse
import json
from pathlib import Path


def parse_names(mesh_names: Path):
    bodies, boundaries = {}, {}
    section = None
    for line in mesh_names.read_text().splitlines():
        s = line.strip()
        if s.startswith("! ----- names for bodies"):
            section = "b"
        elif s.startswith("! ----- names for boundaries"):
            section = "d"
        elif s.startswith("$") and "=" in s:
            name, val = s[1:].split("=")
            (bodies if section == "b" else boundaries)[name.strip()] = int(val)
    return bodies, boundaries


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesh-dir", required=True)
    ap.add_argument("--meta", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--power", type=float, default=300.0)
    ap.add_argument("--h", type=float, default=3500.0)
    ap.add_argument("--ambient-k", type=float, default=273.15)
    ap.add_argument("--heat-region", default="silicon")
    ap.add_argument("--boundary", default="block_top")
    ap.add_argument("--gap-boundary", default=None,
                    help="internal discontinuous boundary to model as a thin resistive "
                         "layer (Heat Gap), e.g. graphite_interface")
    ap.add_argument("--gap-k", type=float, default=None,
                    help="through-plane conductivity of the virtual layer (W/m/K)")
    ap.add_argument("--gap-thickness", type=float, default=None,
                    help="thickness of the virtual layer (m)")
    args = ap.parse_args()

    meta = json.loads(Path(args.meta).read_text())
    bodies, boundaries = parse_names(Path(args.mesh_dir) / "mesh.names")
    material_k = meta["material_k"]

    v_heat = meta["body_volume_m3"][args.heat_region]
    q_vol = args.power / v_heat
    heat_id = bodies[args.heat_region]
    bnd_id = boundaries[args.boundary]

    L = []
    L.append("! GPU-stack steady-state Heat Equation (SI, metres).")
    L.append("! Auto-generated; body/boundary IDs read from mesh.names.")
    L.append("")
    L.append("Header")
    L.append('  Mesh DB "." "mesh"')
    L.append("End")
    L.append("")
    L.append("Simulation")
    L.append("  Coordinate System = Cartesian")
    L.append("  Simulation Type = Steady State")
    L.append("  Steady State Max Iterations = 1")
    L.append("  Output Intervals = 1")
    L.append('  Post File = "case.vtu"')
    L.append("End")
    L.append("")
    L.append("Constants")
    L.append("End")
    L.append("")

    for name, bid in sorted(bodies.items(), key=lambda kv: kv[1]):
        L.append("Body %d  ! %s" % (bid, name))
        L.append("  Equation = 1")
        L.append("  Material = %d" % bid)
        if bid == heat_id:
            L.append("  Body Force = 1")
        L.append("End")
        L.append("")

    L.append("Solver 1")
    L.append("  Equation = Heat Equation")
    L.append("  Variable = Temperature")
    L.append('  Procedure = "HeatSolve" "HeatSolver"')
    L.append("  Steady State Convergence Tolerance = 1.0e-7")
    L.append("  Nonlinear System Max Iterations = 1")
    L.append("  Linear System Solver = Iterative")
    L.append("  Linear System Iterative Method = BiCGStabL")
    L.append("  Linear System Max Iterations = 1000")
    L.append("  Linear System Convergence Tolerance = 1.0e-9")
    L.append("  Linear System Preconditioning = ILU1")
    L.append("  Linear System Residual Output = 20")
    L.append("End")
    L.append("")
    L.append("Solver 2")
    L.append('  Equation = "SaveScalars"')
    L.append('  Procedure = "SaveData" "SaveScalars"')
    L.append('  Filename = "scalars.dat"')
    L.append("  Variable 1 = Temperature")
    L.append("  Operator 1 = max")
    L.append("  Operator 2 = min")
    L.append("  Operator 3 = mean")
    L.append("End")
    L.append("")
    L.append("Equation 1")
    L.append("  Active Solvers(2) = 1 2")
    L.append("End")
    L.append("")

    for name, bid in sorted(bodies.items(), key=lambda kv: kv[1]):
        kind, val = material_k[name]
        L.append("Material %d  ! %s" % (bid, name))
        L.append("  Density = 1.0")
        if kind == "iso":
            L.append("  Heat Conductivity = %.6g" % float(val))
        else:
            kx, ky, kz = val
            L.append("  Heat Conductivity(3,3) = %.6g 0 0 0 %.6g 0 0 0 %.6g"
                     % (kx, ky, kz))
        L.append("End")
        L.append("")

    L.append("Body Force 1  ! volumetric heat on %s" % args.heat_region)
    L.append("  Heat Source = %.9g" % q_vol)
    L.append("End")
    L.append("")

    L.append("Boundary Condition 1  ! convection on %s" % args.boundary)
    L.append("  Target Boundaries(1) = %d" % bnd_id)
    L.append("  Heat Transfer Coefficient = %.6g" % args.h)
    L.append("  External Temperature = %.6g" % args.ambient_k)
    L.append("End")
    L.append("")

    gap_info = None
    if args.gap_boundary:
        if args.gap_k is None or args.gap_thickness is None:
            raise SystemExit("--gap-boundary requires --gap-k and --gap-thickness")
        if args.gap_boundary not in boundaries:
            raise SystemExit("gap boundary %r not in mesh.names (%s)"
                             % (args.gap_boundary, sorted(boundaries)))
        gap_id = boundaries[args.gap_boundary]
        gap_cond = args.gap_k / args.gap_thickness  # W/m^2/K conductance = k/t
        # Thin resistive layer modelled as a discontinuous "Heat Gap": the flux across
        # the doubled-node interface is q = (k/t) * (T_a - T_b); no volume is meshed.
        L.append("Boundary Condition 2  ! virtual %s layer (Heat Gap, R=t/k)" % args.gap_boundary)
        L.append("  Target Boundaries(1) = %d" % gap_id)
        L.append("  Heat Gap = Logical True")
        L.append("  Heat Transfer Coefficient = %.9g" % gap_cond)
        L.append("End")
        L.append("")
        gap_info = (args.gap_boundary, gap_id, gap_cond)

    Path(args.output).write_text("\n".join(L) + "\n")
    print("SIF -> %s" % args.output)
    print("  heat region=%s body=%d  V=%.6e m^3  q=%.6g W/m^3"
          % (args.heat_region, heat_id, v_heat, q_vol))
    print("  convection boundary=%s id=%d  h=%g  T_amb=%g K"
          % (args.boundary, bnd_id, args.h, args.ambient_k))
    if gap_info:
        print("  heat gap boundary=%s id=%d  conductance=k/t=%.6g/%.6g=%.6g W/m^2/K (R=%.3e m^2K/W)"
              % (gap_info[0], gap_info[1], args.gap_k, args.gap_thickness,
                 gap_info[2], 1.0 / gap_info[2]))


main()
