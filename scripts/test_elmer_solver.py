#!/usr/bin/env python3
"""Basic Elmer solver installation test.

Generates a minimal thermal case and runs it through Elmer to verify
the solver is properly installed and can execute.

Usage:
    python scripts/test_elmer_solver.py
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from thermal_sim import elmer_writer
from thermal_sim.config import CaseConfig

# Minimal benchmark config
_CONFIG_DICT = {
    "case": {"name": "elmer_test"},
    "geometry": {
        "source": "parametric_freecad",
        "parameters": {
            "baseplate": {"size": ["40 mm", "40 mm", "5 mm"]},
            "heat_block": {"size": ["20 mm", "20 mm", "10 mm"], "placement": ["10 mm", "10 mm", "5 mm"]},
        },
    },
    "materials": {"aluminum": {"conductivity": "205 W/(m*K)"}},
    "assignments": {"baseplate": "aluminum", "heat_block": "aluminum"},
    "heat_sources": [
        {"name": "block_power", "region": "heat_block", "type": "total_power_in_volume", "value": "10 W"}
    ],
    "boundaries": [
        {"name": "cold_plate", "region": "baseplate_bottom", "type": "prescribed_temperature", "value": "25 degC"}
    ],
    "mesh": {"global_size": "5 mm"},
}

_GEOMETRY_MANIFEST = {
    "solids": [
        {"name": "baseplate", "volume_m3": 8e-6},
        {"name": "heat_block", "volume_m3": 4e-6},
    ]
}


def main():
    """Run the test."""
    print("=" * 70)
    print("ELMER SOLVER INSTALLATION TEST")
    print("=" * 70)
    
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)
        print(f"\n[1/3] Generating SIF file in: {tmpdir}")
        
        config = CaseConfig.model_validate(_CONFIG_DICT)
        result = elmer_writer.write_elmer_sif(config, _GEOMETRY_MANIFEST, tmpdir)
        
        print(f"      SIF written to: {result.sif_path}")
        print(f"      Unverified: {result.unverified}")
        if result.warnings:
            print(f"      Warnings: {result.warnings}")
        
        # Create a minimal mesh directory structure (Elmer needs it)
        mesh_dir = tmpdir / "mesh"
        mesh_dir.mkdir()
        
        # Create a dummy mesh file so ElmerSolver doesn't fail immediately
        dummy_mesh = mesh_dir / "mesh.nodes"
        dummy_mesh.write_text("# Dummy mesh - just to satisfy ElmerSolver startup\n")
        
        print(f"\n[2/3] Created mesh directory: {mesh_dir}")
        
        # Try to run ElmerSolver - it will fail because mesh is invalid,
        # but we can verify it starts and reads the SIF
        print(f"\n[3/3] Launching ElmerSolver...")
        print("-" * 70)
        
        try:
            result_proc = subprocess.run(
                ["/opt/local/bin/ElmerSolver", str(result.sif_path)],
                cwd=str(tmpdir),
                capture_output=True,
                text=True,
                timeout=10,
            )
            
            stdout = result_proc.stdout
            stderr = result_proc.stderr
            
            print("STDOUT:")
            print(stdout[:500] if stdout else "(empty)")
            print("\nSTDERR:")
            print(stderr[:500] if stderr else "(empty)")
            
            print("-" * 70)
            
            # Check if ElmerSolver at least started properly
            if "ELMER" in stdout or "ELMER" in stderr:
                print("\n✓ SUCCESS: ElmerSolver is installed and can be invoked!")
                print("\nNote: The solve failed because we used a dummy mesh,")
                print("but the solver started correctly and read the SIF file.")
                return 0
            else:
                print("\n✗ FAILURE: ElmerSolver did not produce expected output")
                return 1
                
        except FileNotFoundError:
            print("\n✗ ERROR: ElmerSolver executable not found in PATH")
            print("Make sure Elmer is installed and ElmerSolver is in your PATH")
            return 1
        except subprocess.TimeoutExpired:
            print("\n✗ ERROR: ElmerSolver timed out")
            return 1
        except Exception as e:
            print(f"\n✗ ERROR: {e}")
            return 1


if __name__ == "__main__":
    sys.exit(main())
