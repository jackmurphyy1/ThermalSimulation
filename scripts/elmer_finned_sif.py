#!/usr/bin/env python3
"""Elmer .sif for the PLATE-FIN heat-sink unit cell (fixed-wall-T method).

Single-pitch air-only unit cell (see elmer_finned_mesh.py). Same robust method
as the bare-block run - transient BDF2 Navier-Stokes + stabilized (SUPG) heat in
the AIR, block+fin wetted surface held at a fixed T, inlet at ambient - but now
with SYMMETRY planes at the two Y edges so one pitch stands in for the whole
50-fin array. SaveScalars integrates the interface wall heat flux Q and area A
per timestep -> h = Q / (A * dT); total sink heat = N_fin * Q_unitcell.

Mesh boundary tags: inlet=1 outlet=2 symmetry=3 walls=4 interface=5
"""
import sys

AIR = dict(rho=1.164, mu=1.90e-5, cp=1007.0, k=0.0265)
AMB_K = 298.15          # 25 C inlet
TWALL_K = 348.15        # 75 C fixed block+fin surface (dT = 50 K)


def sif(meshdir, u_mph=5.0, dt=0.005, nsteps=150, amb_K=AMB_K, twall_K=TWALL_K):
    u = u_mph * 0.44704
    return f"""! Plate-fin heat-sink unit cell, forced air {u_mph:.1f} mph = {u:.4f} m/s
! fixed-wall-T method for air-side h; symmetry planes -> infinite fin array
! dT = {twall_K-amb_K:.1f} K ; total sink Q = N_fin * (this unit-cell Q)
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
  Linear System Max Iterations = 800
  Linear System Convergence Tolerance = 1.0e-6
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 1.0e-4
End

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
  Linear System Max Iterations = 800
  Linear System Convergence Tolerance = 1.0e-8
  Linear System Residual Output = 0
  Steady State Convergence Tolerance = 1.0e-5
End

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

! Y-edge planes: symmetry (mirror) -> zero normal (Y) velocity, zero shear,
! zero heat flux. One pitch then represents the full periodic fin array.
Boundary Condition 3
  Name = "symmetry"
  Target Boundaries(1) = 3
  Velocity 2 = 0.0
End

Boundary Condition 4
  Name = "walls"
  Target Boundaries(1) = 4
  Noslip Wall BC = True
End

! block + fin wetted surface: no-slip + fixed temperature for h extraction
Boundary Condition 5
  Name = "interface"
  Target Boundaries(1) = 5
  Noslip Wall BC = True
  Temperature = {twall_K}
  Save Scalars = True
End
"""


if __name__ == "__main__":
    meshdir = sys.argv[1] if len(sys.argv) > 1 else "elmermesh"
    u = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    dt = float(sys.argv[3]) if len(sys.argv) > 3 else 0.005
    n = int(sys.argv[4]) if len(sys.argv) > 4 else 150
    out = sys.argv[5] if len(sys.argv) > 5 else "case.sif"
    with open(out, "w") as f:
        f.write(sif(meshdir, u, dt, n))
    print("WROTE %s  u=%.1f mph  dt=%.4f  nsteps=%d" % (out, u, dt, n))
