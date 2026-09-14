#!/usr/bin/env python3
"""Write an Elmer .sif for forced-air convection over the combined block.

GOAL: extract the AIR-SIDE convective coefficient h(5 mph) so it can be
compared with the h = 1200 W/m^2K assumed by the CalculiX film. h is a
property of the flow + geometry (independent of dT for constant properties),
so we use the robust FIXED-WALL-TEMPERATURE method:

  * transient Navier-Stokes in the AIR (BDF2 - unconditionally stable, resolves
    the unsteady separated wake behind the tall bluff block; a STEADY laminar
    solve limit-cycles because Re_L~29000 with 60% duct blockage gives vortex
    shedding),
  * air-side heat with the block wetted surface held at a fixed T and the inlet
    at ambient,
  * SaveScalars integrates the interface heat flux Q and area A each timestep;
    time-average the quasi-steady tail -> h = Q / (A * (T_wall - T_inlet)).

The solid block carries no heat equation here (its conduction + slow thermal
mass are irrelevant to the air-side h and are already modelled in CalculiX).

Mesh bodies/boundaries (ElmerGrid mesh.names):
  bodies    : air=1  block=2
  boundaries: inlet=1 outlet=2 walls=3 block_base=4 interface=5
"""
import sys

# air @ ~40 C
AIR = dict(rho=1.164, mu=1.90e-5, cp=1007.0, k=0.0265)

# analytic wetted area of the block (top + 4 sides; base sits on the floor):
#   top 210x80 + 2*(210x27) + 2*(80x27)  [mm^2]
A_WET_M2 = (0.210 * 0.080 + 2 * 0.210 * 0.027 + 2 * 0.080 * 0.027)
AMB_K = 298.15          # 25 C inlet
TWALL_K = 348.15        # 75 C fixed block-surface temperature (dT = 50 K)


def sif(meshdir, u_mph=5.0, dt=0.005, nsteps=200,
        amb_K=AMB_K, twall_K=TWALL_K):
    u = u_mph * 0.44704
    return f"""! Forced-air convection over the Expansion8 combined block
! {u_mph:.1f} mph = {u:.4f} m/s | fixed-wall-T method for air-side h
! wetted area A = {A_WET_M2:.6f} m^2, dT = {twall_K-amb_K:.1f} K
Header
  Mesh DB "." "{meshdir}"
End

Simulation
  Coordinate System = Cartesian 3D
  Simulation Type = Transient
  Timestepping Method = BDF
  BDF Order = 2
  Timestep Intervals(1) = {nsteps}
  Timestep Sizes(1) = {dt}
  Output Intervals(1) = {nsteps}
  Steady State Max Iterations = 1
  Post File = "case.vtu"
End

Constants
End

Body 1
  Name = "air"
  Equation = 1
  Material = 1
  Initial Condition = 1
End

Initial Condition 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Pressure = 0.0
  Temperature = {amb_K}
End

Material 1
  Name = "air"
  Density = {AIR['rho']}
  Viscosity = {AIR['mu']}
  Heat Capacity = {AIR['cp']}
  Heat Conductivity = {AIR['k']}
End

! ---- flow (air only), transient ----
Solver 1
  Equation = "Navier-Stokes"
  Procedure = "FlowSolve" "FlowSolver"
  Variable = Flow Solution[Velocity:3 Pressure:1]
  Stabilization Method = Stabilized
  Nonlinear System Max Iterations = 3
  Nonlinear System Convergence Tolerance = 1.0e-4
  Nonlinear System Newton After Iterations = 1000
  Nonlinear System Relaxation Factor = 0.7
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStabl
  BiCGstabl polynomial degree = 2
  Linear System Preconditioning = ILU0
  Linear System Max Iterations = 500
  Linear System Convergence Tolerance = 1.0e-6
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 1.0e-4
End

! ---- air-side heat, transient ----
Solver 2
  Equation = "Heat Equation"
  Procedure = "HeatSolve" "HeatSolver"
  Variable = Temperature
  Stabilize = True
  Bubbles = False
  Nonlinear System Max Iterations = 1
  Linear System Solver = Iterative
  Linear System Iterative Method = BiCGStab
  Linear System Preconditioning = ILU1
  Linear System Max Iterations = 500
  Linear System Convergence Tolerance = 1.0e-8
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 1.0e-5
End

! integrate wall heat flux + area over the interface every timestep
Solver 3
  Equation = "SaveScalars"
  Procedure = "SaveData" "SaveScalars"
  Filename = "scalars.dat"
  Variable 1 = "Temperature"
  Operator 1 = "diffusive flux"
  Coefficient 1 = "Heat Conductivity"
  Operator 2 = "area"
End

Equation 1
  Name = "air flow + heat"
  Active Solvers(2) = 1 2
  Convection = "Computed"
End

Boundary Condition 1
  Name = "inlet"
  Target Boundaries(1) = 1
  Velocity 1 = {u:.6f}
  Velocity 2 = 0.0
  Velocity 3 = 0.0
  Temperature = {amb_K}
End

Boundary Condition 2
  Name = "outlet"
  Target Boundaries(1) = 2
  Pressure = 0.0
End

Boundary Condition 3
  Name = "walls"
  Target Boundaries(1) = 3
  Noslip Wall BC = True
End

! block wetted surface: no-slip for flow + fixed temperature for h extraction
Boundary Condition 4
  Name = "interface"
  Target Boundaries(1) = 4
  Noslip Wall BC = True
  Temperature = {twall_K}
  Save Scalars = True
End
"""


if __name__ == "__main__":
    meshdir = sys.argv[1] if len(sys.argv) > 1 else "elmermesh"
    u = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    dt = float(sys.argv[3]) if len(sys.argv) > 3 else 0.005
    n = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    out = sys.argv[5] if len(sys.argv) > 5 else "case.sif"
    with open(out, "w") as f:
        f.write(sif(meshdir, u, dt, n))
    print("WROTE %s  u=%.1f mph  dt=%.4f  nsteps=%d  A_wet=%.6f m^2"
          % (out, u, dt, n, A_WET_M2))
