"""Tests for the CalculiX solver runner.

The log-scanning, executable discovery, and ``.sta`` completion helpers are
pure and tested directly. A single integration test actually invokes ``ccx`` on
a written benchmark deck when both the solver and a coarse deck are available.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from thermal_sim import solver

PROJECT_ROOT = Path(__file__).resolve().parents[1]

_GOOD_LOG = """
 STEP 1
 *INFO reading *GAP CONDUCTANCE: nonlinear geometric effects are turned on
 *WARNING in calinput: no conductivity constants were assigned
 Job finished
"""

_DIVERGED_LOG = """
 STEP 1
 *ERROR: increment size too small
 job did not converge
"""


def test_scan_log_clean_run_reports_finished_no_errors():
    result = solver.scan_log(_GOOD_LOG)
    assert result["job_finished"] is True
    assert result["errors"] == []
    assert any("no conductivity" in w for w in result["warnings"])


def test_scan_log_flags_error_and_nonconvergence():
    result = solver.scan_log(_DIVERGED_LOG)
    assert result["job_finished"] is False
    assert any("*ERROR" in e for e in result["errors"])


def test_scan_log_ignores_per_iteration_no_convergence():
    # ccx prints "no convergence" every Newton iteration that has not yet
    # converged; a run that later prints "Job finished" must not be flagged.
    text = (
        " iteration 1\n no convergence\n"
        " iteration 2\n convergence\n Job finished\n"
    )
    result = solver.scan_log(text)
    assert result["job_finished"] is True
    assert result["errors"] == []


def test_find_ccx_explicit_missing_raises(tmp_path):
    missing = tmp_path / "nope_ccx"
    with pytest.raises(FileNotFoundError):
        solver.find_ccx_executable(missing)


def test_find_ccx_explicit_present_returns(tmp_path):
    fake = tmp_path / "ccx"
    fake.write_text("#!/bin/sh\n")
    assert solver.find_ccx_executable(fake) == fake


def test_step_completed_true_and_false(tmp_path):
    sta = tmp_path / "job.sta"
    sta.write_text(
        "SUMMARY OF JOB INFORMATION\n"
        "  STEP INC ATT ITRS TOT TIME STEP TIME INC TIME\n"
        "     1   1   1    2  0.100E+01 0.100E+01 0.100E+01\n"
    )
    assert solver._step_completed(sta) is True

    empty = tmp_path / "empty.sta"
    empty.write_text("SUMMARY OF JOB INFORMATION\n")
    assert solver._step_completed(empty) is False
    assert solver._step_completed(None) is False


def _ccx_available() -> bool:
    try:
        solver.find_ccx_executable()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.integration
def test_run_ccx_on_coarse_deck():
    deck = PROJECT_ROOT / "runs/benchmark_two_block/solve_coarse/thermal_coarse.inp"
    if not deck.is_file():
        pytest.skip("coarse benchmark deck not generated")
    if not _ccx_available():
        pytest.skip("ccx executable not available")

    result = solver.run_ccx(deck, timeout_s=600.0)
    assert result.ok, f"solver failed: errors={result.errors}"
    assert result.dat_path is not None and result.dat_path.is_file()
    assert result.frd_path is not None and result.frd_path.is_file()
    assert result.job_finished and result.converged
    assert result.log_path.is_file()
